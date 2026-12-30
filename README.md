# Interview Email Assistant

Extract interview appointments from emails, group them by role, sort them by date and time, and send summaries through LINE.

## Dashboard

1. Add sample emails to the queue. Open any email to read its source.
2. Select **Process** to read new arrivals and update the LINE preview. Select a result to see its extraction method and any review items.
3. Select **Send to LINE** when the preview is ready. Use **New round** to rehearse with another selection.

Use **Email source** to upload `.eml` or UTF-8 `.txt` files, paste an email, or read Mailpit. [Open the dashboard](https://vanness-plus-consulting-assignment.vercel.app/)

Pasted text and `.txt` files accept an optional `Subject:` line. Here is a sample email body.

```text
Candidate: Sample Candidate
Position: AI Engineer
Date: 7 Aug 2026
Time: 10:30
```

## Run locally

Use Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --frozen
uv run --frozen python -m interview_assistant serve --port 3000
```

Open `http://127.0.0.1:3000`. In Codex Cloud, use the HTTP preview for port 3000. The dashboard stores results in `.state/web-interviews.sqlite3` by default. Use `--env-file .env` with `uv run` to load local settings from a file. [Example environment file](.env.example)

Run the sample inbox in the terminal to preview summaries.

```sh
uv run --frozen python -m interview_assistant run --database :memory:
```

## Deploy to Vercel

Import the GitHub repository with the Flask preset and set `main` as the production branch. Vercel uses `app.py` and deploys new commits to that branch. On Hobby, use a Git author email associated with the GitHub account linked to Vercel. [Vercel Git integration](https://vercel.com/docs/git/vercel-for-github)

Connect PostgreSQL and set the following production environment variables before redeploying.

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string. `POSTGRES_URL` is also supported. |
| `DASHBOARD_PASSWORD` | Random secret used to generate a private dashboard link. |
| `LINE_CHANNEL_ACCESS_TOKEN` | LINE Messaging API channel access token. |
| `LINE_RECIPIENT_ID` | LINE user or group ID. |
| `GEMINI_API_KEY` | Optional key for extracting appointments from free-form email. |
| `MAILPIT_URL` | Optional Mailpit URL reachable from Vercel. |

Open the link saved as `DASHBOARD_ACCESS_LINK` if the project already has one. The private session lasts eight hours and enables Gemini and LINE delivery. Add `?preview=1` to the dashboard URL for a read-only LINE preview.

Generate a private link after setting or rotating the dashboard password. Share it with authorized operators.

```sh
uv run --frozen python -c '
from getpass import getpass
from interview_assistant.web import dashboard_link_token

url = input("Production URL ").rstrip("/")
token = dashboard_link_token(getpass("DASHBOARD_PASSWORD "))
print(f"{url}/#access={token}")
'
```

## Extraction and demo inputs

The subject pattern `Interview Appointment for <role> on <date>` identifies appointment emails. Python reads HTML tables and labelled fields. For free-form messages, Gemini extracts appointment details and a source quote, then Python validates the fields against the email. Incomplete or unsupported rows appear for review. The parser supports English and Thai dates and uses Bangkok time by default.

Choose **Free-form** in the dashboard to try the Gemini samples. Set `GEMINI_API_KEY` and optionally override `GEMINI_MODEL` (default `gemini-3.1-flash-lite`). [Google AI Studio](https://aistudio.google.com/api-keys)

```sh
uv run --frozen python -m interview_assistant run --eml-dir examples/ai-inbox --database :memory:
```

To try the same workflow with a test inbox, start Mailpit and seed it over SMTP.

```sh
docker compose up -d mailpit
uv run --frozen python -m interview_assistant seed-mailpit
uv run --frozen python -m interview_assistant run --mailpit http://127.0.0.1:8025 --database .state/mailpit-demo.sqlite3
```

## LINE setup

1. Create a LINE Official Account and enable Messaging API. [LINE Official Account Manager](https://manager.line.biz/)
2. Issue a channel access token on the Messaging API tab and set `LINE_CHANNEL_ACCESS_TOKEN`. [LINE Developers Console](https://developers.line.biz/console/)
3. Add the account as a friend. Copy your user ID from **Basic settings** into `LINE_RECIPIENT_ID`. [Getting LINE user IDs](https://developers.line.biz/en/docs/messaging-api/getting-user-ids/)

Verify the account and recipient before sending a test digest.

```sh
uv run --frozen python -m interview_assistant line-check
uv run --frozen python -m interview_assistant run --database .state/line-demo.sqlite3 --send
```

For a group, enable group chats for the bot and get `source.groupId` from a webhook event. Set it as `LINE_RECIPIENT_ID`, or use `LINE_GROUP_ID` with `LINE_RECIPIENT_ID` unset. Set `LINE_ROLE_ROUTES` to a JSON object for role-specific recipients. [LINE group chats](https://developers.line.biz/en/docs/messaging-api/group-chats/)

To send summaries from Mailpit, add `--send` to the Mailpit command. Scheduled runs should use the same persistent database. The database tracks imported emails and delivery history. Retries reuse the same LINE retry key within 24 hours. Sample emails get a separate delivery history for each dashboard rehearsal.

## Tests

```sh
uv run --frozen python -m unittest discover -s tests -v
```

The tests cover extraction, sorting, recipient routing, duplicate prevention, and retries. Gemini and LINE responses are mocked.
