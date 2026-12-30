"""Read RFC 822 email and plain text from the supported sources."""

from collections.abc import Iterator
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from hashlib import sha256
from pathlib import Path
from smtplib import SMTP
from urllib.parse import quote

from bs4 import BeautifulSoup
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
    sender: str = ""
    is_text: bool = False

    @classmethod
    def parse(cls, raw: bytes) -> "Mail":
        message = BytesParser(policy=policy.default).parsebytes(raw)
        identifier = str(message.get("Message-ID", "")).replace("\x00", "").strip()
        if not identifier:
            identifier = "sha256:" + sha256(raw).hexdigest()
        html_part = message.get_body(preferencelist=("html",))
        text_part = message.get_body(preferencelist=("plain",))
        return cls(
            identifier=identifier,
            subject=str(message.get("Subject", "")),
            html=body_content(html_part),
            text=body_content(text_part),
            sender=str(message.get("From", "")),
        )

    @classmethod
    def from_text(cls, text: str, subject: str = "") -> "Mail":
        body = text.replace("\r\n", "\n").replace("\r", "\n").strip().removeprefix("\ufeff").strip()
        first_line, _, remainder = body.partition("\n")
        label, separator, value = first_line.partition(":")
        if separator and label.strip().casefold() in {"subject", "หัวข้อ", "หัวเรื่อง"}:
            subject = subject.strip() or value.strip()
            body = remainder.strip()
        if not body:
            raise ValueError("Empty email text")
        subject = subject.strip()
        identifier = "text:" + sha256(f"{len(subject)}:{subject}{body}".encode()).hexdigest()
        return cls(identifier, subject, "", body, is_text=True)

    def display_body(self) -> str:
        if self.text.strip() or not self.html:
            return self.text
        document = BeautifulSoup(self.html, "html.parser")
        for element in document.select("script, style, template"):
            if element.parent is not None:
                element.decompose()
        for row in document.find_all("tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            if cells and not row.find("table"):
                row.replace_with(" | ".join(cell.get_text(" ", strip=True) for cell in cells))
        return document.get_text("\n", strip=True)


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
