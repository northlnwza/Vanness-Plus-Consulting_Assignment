"""Dashboard for reviewing interview summaries and sending them to LINE."""

from collections import defaultdict
from contextlib import closing, contextmanager, nullcontext
from datetime import timedelta
import hmac
import json
import os
from pathlib import Path
from secrets import compare_digest, token_urlsafe
import sqlite3
from threading import Lock
from uuid import UUID, uuid4

from flask import Flask, g, jsonify, request, session
import httpx
import psycopg
from pydantic import TypeAdapter

from .delivery import LineClient, PreviewChanged, Routes, build_digests, preview_version
from .extraction import Extraction
from .mailbox import Mail, read_files, read_mailpit
from .store import Store
from .workflow import Reading, configured_agent, dispatch, ingest, line_config, line_routes


DEMO_INBOX = Path(__file__).resolve().parents[1] / "examples" / "inbox"
GEMINI_INBOX = DEMO_INBOX.with_name("gemini-inbox")
MAIL_TEXT_LIMIT = 60_000
DEMO_SOURCE_LIMIT = 16_000
UPLOAD_TYPES = {".eml", ".txt"}
DEMO_RESULTS = TypeAdapter(dict[str, Extraction | None])


def dashboard_link_token(password: str) -> str:
    return hmac.digest(password.encode(), b"interview-assistant/dashboard-link/v1", "sha256").hex()


def masked_recipient(recipient: str) -> str:
    return f"{recipient[0]}…{recipient[-4:]}" if len(recipient) > 5 else ""


def source_preview(source, limit: int = MAIL_TEXT_LIMIT) -> dict:
    body = source["body"]
    return dict(source) | {"body": body[:limit], "truncated": len(body) > limit}


def source_header(mail: Mail) -> dict:
    return {"id": mail.identifier, "subject": mail.subject, "sender": mail.sender, "available": True}


def selected_email_ids(value, *, allow_empty: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > 30 or (not value and not allow_empty) or any(
        not isinstance(item, str) or not item or "\x00" in item or len(item) > 998 for item in value
    ):
        raise ValueError("เลือกอีเมลตัวอย่าง 1–30 ฉบับ")
    return tuple(dict.fromkeys(value))


def parse_demo_round(value) -> UUID:
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError("Use a valid demo round ID")
    round_id = UUID(value)
    if round_id.version != 4:
        raise ValueError("Use a valid demo round ID")
    return round_id


def reading_payload(reading: Reading) -> dict:
    result = reading.extraction
    return {
        "id": reading.email_id,
        "method": result.method if result else None,
        "relevant": result.relevant if result else None,
        "appointments": [
            {"name": item.name, "position": item.position,
             "starts_at": item.starts_at.isoformat(timespec="minutes"), "source_quote": item.source_quote}
            for item in result.interviews
        ] if result else [],
        "reviews": result.reviews if result else [],
        "error": reading.error,
        "gemini_calls": reading.gemini_calls,
        "already_saved": reading.already_saved,
    }


def dashboard_state(
    store: Store, routes: Routes, *, line_configured: bool, email_ids: tuple[str, ...] | None = None,
) -> dict:
    drafts = list(build_digests(store.unqueued(email_ids)))
    history = store.delivery_history(email_ids)
    pending = [delivery for delivery, _ in history if delivery.sent_at is None]
    scope = set(email_ids) if email_ids is not None else None
    sources = [dict(row) | {"available": bool(row["available"])} for row in store.sources()
               if scope is None or row["id"] in scope]
    sources_by_row = {}
    sources_by_delivery = defaultdict(set)
    pending_keys = {item.retry_key for item in pending}
    sent_appointments = 0
    other_pending_appointments = 0
    for row in store.interview_sources():
        email_id = row["email_id"]
        sources_by_row[row["id"]] = email_id
        if row["delivery_id"]:
            sources_by_delivery[row["delivery_id"]].add(email_id)
            if scope is None or email_id in scope:
                if row["sent_at"]:
                    sent_appointments += 1
                elif row["delivery_id"] not in pending_keys:
                    other_pending_appointments += 1
    messages = []
    for item in drafts:
        messages.append({
            "id": f"draft-{item.row_ids[0]}",
            "position": item.position,
            "text": item.text,
            "appointments": len(item.row_ids),
            "status": "ready",
            "recipient": masked_recipient(routes.recipient(item.position_key)),
            "source_ids": list(dict.fromkeys(sources_by_row[row_id] for row_id in item.row_ids)),
        })
    for item, count in history:
        messages.append({
            "id": item.retry_key,
            "position": item.position,
            "text": item.text,
            "appointments": count,
            "status": "sent" if item.sent_at else "queued",
            "recipient": masked_recipient(item.recipient),
            "source_ids": sorted(sources_by_delivery[item.retry_key]),
        })
    messages.sort(key=lambda item: item["position"].casefold())

    draft_targets = [routes.recipient(item.position_key) for item in drafts]
    pending_targets_match = all(
        item.recipient == routes.recipient(item.position_key) for item in pending
    )
    destinations_ready = all(draft_targets) and pending_targets_match
    waiting_count = len(drafts) + len(pending)
    sent_count = len(history) - len(pending)
    return {
        "messages": messages,
        "reviews": [dict(row) for row in store.pending_reviews() if scope is None or row["email_id"] in scope],
        "sources": sources,
        "emails": len(sources),
        "appointments": sum(message["appointments"] for message in messages),
        "positions": len({message["position"] for message in messages}),
        "waiting": waiting_count,
        "sent": sent_count,
        "sent_appointments": sent_appointments,
        "other_pending_appointments": other_pending_appointments,
        "line_configured": line_configured,
        "destinations_ready": destinations_ready,
        "can_send": bool(waiting_count and line_configured and destinations_ready),
        "preview_version": preview_version(drafts, pending, routes),
        "email_ids": email_ids,
    }


def create_app(
    database: Path,
    *,
    mailpit_url: str | None = "http://127.0.0.1:8025",
    demo_inbox: Path = DEMO_INBOX,
    gemini_inbox: Path = GEMINI_INBOX,
    database_url: str | None = None,
    dashboard_password: str = "",
    hosted: bool = False,
) -> Flask:
    app = Flask(__name__, static_folder="web_assets", static_url_path="/assets")
    app.json.ensure_ascii = False
    limit_mb = 4 if hosted else 8
    app.config["MAX_CONTENT_LENGTH"] = limit_mb * 1024 * 1024
    link_token = dashboard_link_token(dashboard_password) if hosted and dashboard_password else None
    if link_token:
        app.config.update(
            SECRET_KEY=hmac.digest(
                dashboard_password.encode(), b"interview-assistant/dashboard-session/v1", "sha256",
            ),
            SESSION_COOKIE_NAME="__Host-interview_access",
            SESSION_COOKIE_SECURE=True,
            SESSION_COOKIE_SAMESITE="Lax",
            SESSION_REFRESH_EACH_REQUEST=False,
            PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        )
    if dashboard_password:
        write_token = hmac.digest(
            dashboard_password.encode(), b"interview-assistant/dashboard-csrf/v1", "sha256",
        ).hex()
    else:
        write_token = token_urlsafe(24)
    lock = Lock()

    def example_catalog() -> dict[str, tuple[Mail, bool]]:
        return {mail.identifier: (mail, prose) for directory, prose in ((demo_inbox, False), (gemini_inbox, True))
                for mail in read_files(directory)}

    @contextmanager
    def open_store(demo_round: UUID | None = None):
        if g.demo_only:
            with closing(Store(Path(":memory:"))) as store:
                yield store
        else:
            with closing(Store(database, database_url=database_url, demo_round=demo_round)) as store:
                yield store

    def state(store: Store, email_ids: tuple[str, ...] | None = None) -> dict:
        required = []
        if hosted and not database_url:
            required.append("DATABASE_URL")
        if hosted and not dashboard_password:
            required.append("DASHBOARD_PASSWORD")
        if not os.getenv("LINE_CHANNEL_ACCESS_TOKEN", "").strip():
            required.append("LINE_CHANNEL_ACCESS_TOKEN")
        invalid_routes = False
        try:
            routes = line_routes()
        except ValueError:
            routes = Routes({}, "")
            invalid_routes = True
        if not invalid_routes and not (routes.default or routes.by_position):
            required.append("LINE_RECIPIENT_ID")
        return dashboard_state(
            store, Routes({}, "") if g.demo_only else routes,
            line_configured=not g.demo_only and not required and not invalid_routes,
            email_ids=email_ids,
        ) | {
            "demo_only": g.demo_only,
            "demo_round": str(store.demo_round) if store.demo_round else None,
            "hosted": hosted,
            "mailpit_available": bool(mailpit_url) and not g.demo_only,
            "setup_required": required,
            "invalid_line_routes": invalid_routes,
        }

    @app.before_request
    def protect_actions():
        auth = request.authorization
        basic_access = (
            dashboard_password and auth and auth.type == "basic" and auth.username == "demo"
            and compare_digest((auth.password or "").encode(), dashboard_password.encode())
        )
        if not hosted and dashboard_password and not basic_access:
            return (
                jsonify(error="กรอกชื่อผู้ใช้ demo และรหัสผ่านแดชบอร์ด"),
                401,
                {"WWW-Authenticate": 'Basic realm="Interview Assistant", charset="UTF-8"'},
            )
        live_access = database_url and link_token and (basic_access or session.get("dashboard_access"))
        g.demo_only = hosted and (not live_access or request.args.get("preview") == "1")
        g.write_token = "public-demo" if g.demo_only else write_token
        if request.method == "POST" and request.endpoint != "activate_access":
            if g.demo_only and request.endpoint == "send":
                return jsonify(error="เปิดลิงก์ส่วนตัวเพื่อส่ง LINE", access_required=True), 409
            if not compare_digest(request.headers.get("X-Dashboard-Token", "").encode(), g.write_token.encode()):
                return jsonify(error="กรุณาโหลดหน้าเดโมใหม่ก่อนดำเนินการ"), 403

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(413)
    def upload_too_large(_error):
        return jsonify(error=f"ไฟล์อีเมลรวมกันได้ไม่เกิน {limit_mb} MB ต่อรอบ"), 413

    @app.errorhandler(psycopg.Error)
    @app.errorhandler(sqlite3.Error)
    def database_unavailable(error):
        app.logger.warning("Dashboard database request failed (%s)", type(error).__name__)
        return jsonify(error="เชื่อมต่อฐานข้อมูลไม่สำเร็จ กรุณาลองใหม่"), 503

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.post("/api/access")
    def activate_access():
        if not link_token or not database_url:
            return jsonify(error="ตั้งค่าแดชบอร์ดและฐานข้อมูลก่อนเปิดลิงก์ส่วนตัว"), 409
        payload = request.get_json(silent=True)
        token = payload.get("access") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not compare_digest(token.encode(), link_token.encode()):
            return jsonify(error="ลิงก์ส่วนตัวใช้ไม่ได้ กรุณาคัดลอกลิงก์ล่าสุดจาก Vercel"), 403
        session.clear()
        session["dashboard_access"] = True
        session.permanent = True
        return "", 204

    @app.get("/api/state")
    def get_state():
        if g.demo_only or request.args.get("originals") == "1":
            return jsonify(inbox={
                "sources": [source_header(mail) | {"free_form": prose} for mail, prose in example_catalog().values()],
                "demo_only": g.demo_only,
                "mailpit_available": bool(mailpit_url) and not g.demo_only,
                "gemini_available": not g.demo_only and bool(os.getenv("GEMINI_API_KEY", "").strip()),
            }, token=g.write_token)
        with lock, open_store() as store:
            store.restore_missing_sources(read_files(demo_inbox))
            return jsonify(state=state(store), token=g.write_token)

    @app.get("/api/source")
    def get_source():
        email_id = request.args.get("id", "")
        if not email_id or "\x00" in email_id:
            return jsonify(error="เลือกอีเมลต้นทางก่อนเปิดดู"), 400
        if g.demo_only or request.args.get("originals") == "1":
            example = example_catalog().get(email_id)
            if example is None:
                return jsonify(error="ไม่พบอีเมลต้นฉบับในชุดเดโม"), 404
            mail, _ = example
            return jsonify(source=source_preview(source_header(mail) | {"body": mail.display_body()}))
        with open_store() as store:
            source = store.source(email_id)
            if source is None:
                store.restore_missing_sources(read_files(demo_inbox))
                source = store.source(email_id)
            if source is None:
                return jsonify(error="นำเข้าอีเมลต้นทางอีกครั้งเพื่อเปิดอ่าน"), 404
            return jsonify(source=source_preview(source))

    @app.post("/api/import")
    def import_email():
        source = request.form.get("source")
        if source not in {"demo", "selected", "mailpit", "upload", "text"}:
            return jsonify(error="เลือกแหล่งอีเมลก่อนประมวลผล"), 400
        if source == "mailpit" and (g.demo_only or not mailpit_url):
            return jsonify(error="เปิดลิงก์ส่วนตัวและตั้ง MAILPIT_URL ก่อนอ่านจาก Mailpit"), 409

        messages = []
        email_ids = None
        demo_round = None
        previous_ids = ()
        demo_results = {}
        if source == "upload":
            uploaded = request.files.getlist("emails")
            if not 1 <= len(uploaded) <= 30 or any(
                Path(item.filename or "").suffix.lower() not in UPLOAD_TYPES for item in uploaded
            ):
                return jsonify(error="เลือกไฟล์ .eml หรือ .txt จำนวน 1–30 ไฟล์"), 400
            try:
                for item in uploaded:
                    raw = item.read()
                    if Path(item.filename or "").suffix.lower() == ".txt":
                        messages.append(Mail.from_text(raw.decode("utf-8-sig")))
                    else:
                        messages.append(Mail.parse(raw))
            except (OSError, ValueError):
                return jsonify(error="เปิดไฟล์ไม่ได้ ตรวจว่าเป็นอีเมล .eml หรือข้อความ .txt แบบ UTF-8"), 400
        elif source == "text":
            text = request.form.get("text", "")
            if not text.strip() or len(text) > MAIL_TEXT_LIMIT:
                return jsonify(error=f"วางข้อความอีเมล 1–{MAIL_TEXT_LIMIT:,} ตัวอักษร"), 400
            try:
                messages.append(Mail.from_text(text, request.form.get("subject", "")))
            except ValueError:
                return jsonify(error="วางเนื้อหาอีเมลในช่องข้อความ"), 400
        elif source == "demo":
            messages = read_files(demo_inbox)
        elif source == "selected":
            try:
                email_ids = selected_email_ids(request.form.getlist("email_id"))
                catalog = example_catalog()
                pending_json = request.form.get("pending_ids")
                pending_ids = email_ids if pending_json is None else selected_email_ids(
                    json.loads(pending_json), allow_empty=True,
                )
                if not set(pending_ids).issubset(email_ids) or any(email_id not in catalog for email_id in email_ids):
                    raise ValueError("Pending emails must belong to the selected examples")
                messages = [catalog[email_id][0] for email_id in pending_ids]
                previous_ids = tuple(email_id for email_id in email_ids if email_id not in pending_ids)
                round_value = request.form.get("demo_round")
                if not g.demo_only and round_value is not None:
                    demo_round = parse_demo_round(round_value) if round_value else uuid4()
                if g.demo_only and previous_ids:
                    # Public previews have a fresh in-memory store on every request.
                    demo_results = DEMO_RESULTS.validate_json(request.form.get("demo_results", "{}"))
                    if set(demo_results) != set(previous_ids):
                        raise ValueError("Public preview needs the results for the previously read examples")
            except ValueError:
                return jsonify(error="ตรวจรายการอีเมลและผลที่อ่านไว้ในกอง แล้วลองอีกครั้ง"), 400

        guard = nullcontext() if g.demo_only else lock
        agent_context = configured_agent() if not g.demo_only and (messages or source == "mailpit") else nullcontext()
        readings = []
        with guard, open_store(demo_round) as store, agent_context as agent:
            try:
                if g.demo_only and source == "selected":
                    for email_id, extraction in demo_results.items():
                        store.remember_source(catalog[email_id][0])
                        if extraction is not None:
                            store.record(email_id, extraction)
                elif previous_ids and not set(previous_ids).issubset(row["id"] for row in store.sources()):
                    return jsonify(error="ไม่พบผลเดิมของอีเมลบางฉบับ กรุณาเริ่มรอบใหม่"), 409
                if source == "mailpit":
                    with httpx.Client(base_url=mailpit_url, timeout=10) as inbox:
                        result = ingest(store, read_mailpit(inbox), agent, readings=readings)
                else:
                    result = ingest(store, messages, agent, readings=readings, reread=source == "selected")
            except httpx.HTTPError:
                return jsonify(error="อ่าน Mailpit ไม่สำเร็จ ตรวจว่าเปิดกล่องทดสอบแล้ว"), 502
            except (OSError, ValueError):
                return jsonify(error="อ่านอีเมลชุดนี้ไม่สำเร็จ ตรวจรูปแบบไฟล์แล้วลองอีกครั้ง"), 400
            response = {
                "state": state(store, email_ids),
                "readings": [reading_payload(reading) for reading in readings],
                "result": {
                    "processed": result.processed,
                    "duplicates": result.duplicates,
                    "ignored": result.ignored,
                    "deferred": result.deferred,
                    "gemini_calls": sum(reading.gemini_calls for reading in readings),
                },
            }
            if g.demo_only:
                if source == "selected":
                    response["demo_results"] = DEMO_RESULTS.dump_python({
                        reading.email_id: reading.extraction for reading in readings
                    }, mode="json")
                elif source in {"upload", "text"}:
                    response["source_previews"] = {
                        item["id"]: source_preview(store.source(item["id"]), DEMO_SOURCE_LIMIT)
                        for item in response["state"]["sources"]
                    }
            return jsonify(response)

    @app.post("/api/send")
    def send():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not isinstance(payload.get("preview_version"), str):
            return jsonify(error="เปิดตัวอย่างสรุปล่าสุดก่อนส่ง"), 400
        try:
            email_ids = selected_email_ids(payload["email_ids"]) if payload.get("email_ids") is not None else None
            round_value = payload.get("demo_round")
            demo_round = parse_demo_round(round_value) if round_value is not None else None
            if demo_round and email_ids is None:
                raise ValueError("Select the emails for this demo round")
        except ValueError:
            return jsonify(error="เลือกอีเมลใหม่ก่อนส่ง"), 400

        with lock, open_store(demo_round) as store:
            current = state(store, email_ids)
            if payload["preview_version"] != current["preview_version"]:
                return jsonify(error="รายการสรุปเปลี่ยนแล้ว ตรวจตัวอย่างล่าสุดก่อนส่ง", state=current), 409
            if not current["can_send"]:
                return jsonify(error="ตรวจสถานะปลายทาง LINE และรายการรอส่ง", state=current), 409

            token, routes = line_config()
            errors = []
            try:
                with httpx.Client(timeout=15) as client:
                    sent, failed = dispatch(
                        store, routes, LineClient(client, token), payload["preview_version"],
                        errors=errors, email_ids=email_ids,
                    )
            except PreviewChanged:
                return jsonify(error="รายการสรุปเปลี่ยนแล้ว ตรวจตัวอย่างล่าสุดก่อนส่ง", state=state(store, email_ids)), 409
            return jsonify(state=state(store, email_ids), sent=sent, failed=failed, errors=errors)

    return app
