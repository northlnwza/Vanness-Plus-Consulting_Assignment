"""Shared email ingestion and LINE delivery operations."""

from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import os
import sys

from google import genai
from google.genai import types

from .delivery import DeliveryError, LineClient, Routes
from .extraction import Extraction, ExtractionDeferred, GeminiExtractor, extract
from .mailbox import Mail
from .store import Store


@dataclass
class Ingestion:
    processed: int = 0
    duplicates: int = 0
    ignored: int = 0
    deferred: int = 0
    methods: Counter[str] = field(default_factory=Counter)


@dataclass(frozen=True)
class Reading:
    email_id: str
    extraction: Extraction | None = None
    error: str | None = None
    gemini_calls: int = 0
    already_saved: bool = False


@contextmanager
def configured_agent() -> Iterator[GeminiExtractor | None]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        yield None
        return
    with genai.Client(
        api_key=api_key,
        vertexai=False,
        http_options=types.HttpOptions(
            timeout=30_000,
            retry_options=types.HttpRetryOptions(attempts=2),
        ),
    ) as client:
        model = os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.1-flash-lite"
        yield GeminiExtractor(client, model)


def ingest(
    store: Store,
    messages: Iterable[Mail],
    agent: GeminiExtractor | None,
    *,
    readings: list[Reading] | None = None,
    reread: bool = False,
) -> Ingestion:
    stats = Ingestion()
    for mail in messages:
        store.remember_source(mail)
        already_saved = store.has_email(mail.identifier)
        if already_saved and not reread:
            stats.duplicates += 1
            if readings is not None:
                readings.append(Reading(mail.identifier, already_saved=True))
            continue
        try:
            extraction = extract(mail, agent)
        except ExtractionDeferred as exc:
            print(f"Deferred {mail.identifier}: {exc}", file=sys.stderr)
            stats.deferred += 1
            if readings is not None:
                readings.append(Reading(mail.identifier, error=str(exc), gemini_calls=int(agent is not None),
                                        already_saved=already_saved))
            continue
        added = not already_saved and store.record(mail.identifier, extraction)
        if not added:
            stats.duplicates += 1
        elif extraction.relevant:
            stats.processed += 1
            stats.methods.update(item.method for item in extraction.interviews)
        else:
            stats.ignored += 1
        if readings is not None:
            readings.append(Reading(mail.identifier, extraction, gemini_calls=int(extraction.method == "ai"),
                                    already_saved=not added))
    return stats


def line_config() -> tuple[str, Routes]:
    token = os.getenv("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
    if not token:
        raise ValueError("Set LINE_CHANNEL_ACCESS_TOKEN")
    return token, line_routes()


def line_routes() -> Routes:
    recipient = os.getenv("LINE_RECIPIENT_ID", "").strip() or os.getenv("LINE_GROUP_ID", "")
    return Routes.parse(os.getenv("LINE_ROLE_ROUTES", "{}"), recipient)


def dispatch(
    store: Store,
    routes: Routes,
    line: LineClient,
    expected_preview: str | None = None,
    *,
    errors: list[str] | None = None,
    email_ids: tuple[str, ...] | None = None,
) -> tuple[int, int]:
    def report(message: str) -> None:
        print(message, file=sys.stderr)
        if errors is not None:
            errors.append(message)

    missing_routes, deliveries = store.queue(routes, expected_preview, email_ids=email_ids)
    for position in sorted(missing_routes):
        report(f"Missing LINE destination for {position}")
    sent, failed = 0, len(missing_routes)
    for delivery in deliveries:
        if routes.recipient(delivery.position_key) != delivery.recipient:
            report(f"Queued destination changed for {delivery.position}")
            failed += 1
            continue
        attempt = store.begin_attempt(delivery.retry_key)
        if attempt is None or attempt.first_attempt_at is None:
            continue
        if datetime.now(timezone.utc) - attempt.first_attempt_at >= timedelta(hours=24):
            report(f"Review expired LINE retry for {delivery.position}")
            failed += 1
            continue
        try:
            line.push(attempt)
        except DeliveryError as exc:
            report(f"{delivery.position}: {exc}")
            failed += 1
        else:
            store.mark_sent(attempt.retry_key)
            sent += 1
    return sent, failed
