"""Render sorted interview digests and deliver them through LINE."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from itertools import groupby
import json
import re

import httpx

from .extraction import position_key


@dataclass(frozen=True)
class ScheduledRow:
    row_id: int
    position_key: str
    position: str
    name: str
    starts_at: datetime


@dataclass(frozen=True)
class Digest:
    position_key: str
    position: str
    text: str
    row_ids: tuple[int, ...]


@dataclass(frozen=True)
class Delivery:
    retry_key: str
    position_key: str
    position: str
    recipient: str
    text: str
    first_attempt_at: datetime | None
    sent_at: datetime | None = None


def message_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def build_digests(rows: Iterable[ScheduledRow]) -> Iterator[Digest]:
    for key, records in groupby(rows, key=lambda row: row.position_key):
        appointments = list(records)
        position = appointments[0].position
        header = f"Interview schedule | {position}\nBangkok time (UTC+7)"
        lines, row_ids = [header], []
        length = message_length(header)
        for row in appointments:
            line = f"• {row.starts_at:%d/%m/%Y %H:%M} — {row.name}"
            line_length = 1 + message_length(line)
            if length + line_length > 5_000:
                yield Digest(key, position, "\n".join(lines), tuple(row_ids))
                lines, row_ids, length = [header], [], message_length(header)
            lines.append(line)
            row_ids.append(row.row_id)
            length += line_length
        yield Digest(key, position, "\n".join(lines), tuple(row_ids))


@dataclass(frozen=True)
class Routes:
    by_position: dict[str, str]
    default: str

    @classmethod
    def parse(cls, raw: str, default: str) -> "Routes":
        entries = json.loads(raw or "{}")
        if not isinstance(entries, dict):
            raise ValueError("LINE_ROLE_ROUTES must be a JSON object")
        routes = {}
        for position, recipient in entries.items():
            if not isinstance(recipient, str) or not position.strip() or not recipient.strip():
                raise ValueError("LINE_ROLE_ROUTES needs a position and a recipient for each entry")
            key = position_key(position)
            recipient = recipient.strip()
            if key in routes and routes[key] != recipient:
                raise ValueError("LINE_ROLE_ROUTES includes conflicting destinations for a position")
            routes[key] = recipient
        return cls(routes, default.strip())

    def recipient(self, key: str) -> str:
        return self.by_position.get(key, self.default)


def preview_version(digests: list[Digest], deliveries: list[Delivery], routes: Routes) -> str:
    new = [
        (item.row_ids, item.text, routes.recipient(item.position_key))
        for item in digests
    ]
    pending = [
        (item.retry_key, item.text, item.recipient, routes.recipient(item.position_key))
        for item in deliveries
    ]
    return sha256(json.dumps([new, pending], ensure_ascii=False).encode("utf-8")).hexdigest()


class PreviewChanged(Exception):
    """The reviewed messages no longer match the pending LINE batch."""


class DeliveryError(Exception):
    """LINE did not confirm delivery of a digest."""


class LineClient:
    def __init__(self, client: httpx.Client, token: str):
        self.client = client
        self.token = token

    def push(self, delivery: Delivery) -> None:
        try:
            response = self.client.post(
                "https://api.line.me/v2/bot/message/push",
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "X-Line-Retry-Key": delivery.retry_key,
                },
                json={
                    "to": delivery.recipient,
                    "messages": [{"type": "text", "text": delivery.text}],
                },
            )
        except httpx.RequestError as exc:
            raise DeliveryError(f"LINE request failed ({type(exc).__name__})") from exc
        previously_accepted = response.status_code == 409 and response.headers.get(
            "X-Line-Accepted-Request-Id"
        )
        if not response.is_success and not previously_accepted:
            raise DeliveryError(f"LINE returned HTTP {response.status_code}")

    def verify_bot(self) -> None:
        self._check("/info", "bot")

    def verify_recipient(self, recipient: str) -> None:
        if not re.fullmatch(r"[UC][0-9a-fA-F]{32}", recipient):
            raise DeliveryError("LINE setup check needs a user ID (U…) or group ID (C…)")
        if recipient.startswith("U"):
            self._check(f"/profile/{recipient}", "user")
        else:
            self._check(f"/group/{recipient}/summary", "group")

    def _check(self, path: str, resource: str) -> None:
        try:
            response = self.client.get(
                f"https://api.line.me/v2/bot{path}",
                headers={"Authorization": f"Bearer {self.token}"},
            )
        except httpx.RequestError as exc:
            raise DeliveryError(f"LINE {resource} check failed ({type(exc).__name__})") from exc
        if not response.is_success:
            raise DeliveryError(f"LINE {resource} check returned HTTP {response.status_code}")
