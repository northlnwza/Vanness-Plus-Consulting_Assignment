"""Read RFC 822 email from disk or a Mailpit inbox."""

from collections.abc import Iterator
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from hashlib import sha256
from pathlib import Path
from smtplib import SMTP
from urllib.parse import quote

import httpx


def body_content(part: EmailMessage | None) -> str:
    if part is None:
        return ""
    try:
        return part.get_content()
    except LookupError:
        return (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")


@dataclass(frozen=True)
class Mail:
    identifier: str
    subject: str
    html: str
    text: str

    @classmethod
    def parse(cls, raw: bytes) -> "Mail":
        message = BytesParser(policy=policy.default).parsebytes(raw)
        identifier = str(message.get("Message-ID", "")).strip()
        if not identifier:
            identifier = "sha256:" + sha256(raw).hexdigest()
        html_part = message.get_body(preferencelist=("html",))
        text_part = message.get_body(preferencelist=("plain",))
        return cls(
            identifier=identifier,
            subject=str(message.get("Subject", "")),
            html=body_content(html_part),
            text=body_content(text_part),
        )


def email_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        raise ValueError(f"Email directory does not exist: {directory}")
    return sorted(directory.glob("*.eml"))


def read_files(directory: Path) -> Iterator[Mail]:
    for path in email_files(directory):
        yield Mail.parse(path.read_bytes())


def read_mailpit(client: httpx.Client) -> Iterator[Mail]:
    offset = 0
    remaining = None
    seen = set()
    while remaining is None or remaining > 0:
        response = client.get("/api/v1/messages", params={"start": offset, "limit": 50})
        response.raise_for_status()
        page = response.json()
        messages = page["messages"]
        if not messages:
            break
        if remaining is None:
            remaining = page["total"]
        for entry in messages[:remaining]:
            list_id = entry["ID"]
            if list_id in seen:
                continue
            seen.add(list_id)
            raw = client.get(f"/api/v1/message/{quote(list_id, safe='')}/raw")
            raw.raise_for_status()
            yield Mail.parse(raw.content)
        offset += len(messages)
        remaining -= len(messages)


def seed_mailpit(directory: Path, host: str, port: int) -> int:
    paths = email_files(directory)
    if not paths:
        raise ValueError(f"No .eml files found in {directory}")
    with SMTP(host, port, timeout=10) as smtp:
        for path in paths:
            smtp.sendmail("demo-sender@example.test", ["demo-inbox@example.test"], path.read_bytes())
    return len(paths)
