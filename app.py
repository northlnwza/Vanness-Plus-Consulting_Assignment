"""WSGI entry point for the Vercel Flask runtime."""

import os
from pathlib import Path

from interview_assistant.web import create_app


app = create_app(
    Path(":memory:"),
    hosted=True,
    database_url=os.getenv("DATABASE_URL", "").strip() or os.getenv("POSTGRES_URL", "").strip() or None,
    dashboard_password=os.getenv("DASHBOARD_PASSWORD", ""),
    mailpit_url=os.getenv("MAILPIT_URL") or None,
)
