"""Run one ingestion round or seed a test Mailpit inbox."""

import argparse
from contextlib import ExitStack, closing
from pathlib import Path
from smtplib import SMTPException
import sqlite3
import sys

import httpx

from .delivery import DeliveryError, LineClient, build_digests
from .mailbox import read_files, read_mailpit, seed_mailpit
from .store import Store
from .workflow import Ingestion, configured_agent, dispatch, ingest, line_config


FIXTURES = Path("examples/inbox")


def report_ingestion(store: Store, result: Ingestion) -> None:
    reviews = store.pending_reviews()
    print(
        f"processed={result.processed} duplicates={result.duplicates} "
        f"ignored={result.ignored} deferred={result.deferred} needs_review={len(reviews)}"
    )
    for method, count in sorted(result.methods.items()):
        print(f"extraction_method={method} appointments={count}")
    for review in reviews:
        print(f"Review {review['email_id']}: {review['reason']}")


def preview(store: Store) -> None:
    texts = [delivery.text for delivery in store.pending_deliveries()]
    texts.extend(digest.text for digest in build_digests(store.unqueued()))
    print(f"preview_digests={len(texts)}")
    for text in texts:
        print()
        print(text)


def check_line() -> int:
    token, routes = line_config()
    recipients = set(routes.by_position.values())
    if routes.default:
        recipients.add(routes.default)
    with httpx.Client(timeout=15) as client:
        line = LineClient(client, token)
        line.verify_bot()
        print("line_bot=verified")
        for recipient in sorted(recipients):
            line.verify_recipient(recipient)
    print(f"line_recipients_verified={len(recipients)}")
    if not recipients:
        print("Set LINE_RECIPIENT_ID, LINE_GROUP_ID, or LINE_ROLE_ROUTES to check a recipient")
    return 0


def run_round(args: argparse.Namespace) -> int:
    line = None
    routes = None
    with ExitStack() as stack:
        if args.send:
            token, routes = line_config()
            if not routes.default and not routes.by_position:
                raise ValueError("Set LINE_RECIPIENT_ID, LINE_GROUP_ID, or LINE_ROLE_ROUTES to send digests")
            line = LineClient(stack.enter_context(httpx.Client(timeout=15)), token)

        agent = stack.enter_context(configured_agent())
        store = stack.enter_context(closing(Store(args.database)))
        if args.mailpit:
            inbox = stack.enter_context(httpx.Client(base_url=args.mailpit, timeout=15))
            messages = read_mailpit(inbox)
        else:
            messages = read_files(args.eml_dir)
        result = ingest(store, messages, agent)
        report_ingestion(store, result)
        if line is not None and routes is not None:
            sent, failed = dispatch(store, routes, line)
            print(f"sent_digests={sent} failed_digests={failed}")
            return 1 if failed or result.deferred else 0
        preview(store)
        return 1 if result.deferred else 0


def argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Read and summarize one batch of interview email")
    source = run.add_mutually_exclusive_group()
    source.add_argument("--eml-dir", type=Path, default=FIXTURES, help="Folder of .eml files")
    source.add_argument("--mailpit", metavar="URL", help="Read email from the Mailpit HTTP API")
    run.add_argument("--database", type=Path, default=Path(".state/interviews.sqlite3"))
    run.add_argument("--send", action="store_true", help="Deliver pending summaries through LINE")
    seed = commands.add_parser("seed-mailpit", help="Send fixture messages to the test SMTP inbox")
    seed.add_argument("--eml-dir", type=Path, default=FIXTURES)
    seed.add_argument("--host", default="127.0.0.1")
    seed.add_argument("--port", type=int, default=1025)
    commands.add_parser("line-check", help="Verify the LINE channel and configured recipients")
    serve = commands.add_parser("serve", help="Start the interactive interview dashboard")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=3000)
    serve.add_argument("--database", type=Path, default=Path(".state/web-interviews.sqlite3"))
    serve.add_argument("--mailpit", default="http://127.0.0.1:8025")
    return parser


def main() -> int:
    args = argument_parser().parse_args()
    try:
        if args.command == "seed-mailpit":
            count = seed_mailpit(args.eml_dir, args.host, args.port)
            print(f"seeded_messages={count}")
            return 0
        if args.command == "line-check":
            return check_line()
        if args.command == "serve":
            from .web import create_app

            create_app(args.database, mailpit_url=args.mailpit).run(
                host=args.host, port=args.port, debug=False, load_dotenv=False,
            )
            return 0
        return run_round(args)
    except httpx.HTTPStatusError as exc:
        print(f"Mailpit returned HTTP {exc.response.status_code}", file=sys.stderr)
    except httpx.RequestError as exc:
        print(f"Could not read Mailpit ({type(exc).__name__})", file=sys.stderr)
    except (ValueError, OSError, sqlite3.Error, SMTPException, DeliveryError) as exc:
        print(f"Run failed: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
