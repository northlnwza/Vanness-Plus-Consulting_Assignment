from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from google import genai
from google.genai import types
import httpx

from interview_assistant.__main__ import check_line, dispatch, ingest
from interview_assistant.delivery import LineClient, Routes
from interview_assistant.extraction import GeminiExtractor, extract
from interview_assistant.mailbox import Mail, read_files
from interview_assistant.store import Store


FIXTURES = Path(__file__).resolve().parents[1] / "examples"


class InterviewWorkflowTests(unittest.TestCase):
    def test_digests_route_and_sort_then_replay_after_reopening_the_database(self):
        pushes = []

        def receive(request):
            self.assertEqual(str(request.url), "https://api.line.me/v2/bot/message/push")
            self.assertEqual(request.headers["Authorization"], "Bearer test-token")
            pushes.append(json.loads(request.content))
            return httpx.Response(200, json={})

        routes = Routes.parse('{"AI ENGINEER": "engineering", "Sales & Marketing Trainee": "sales"}', "demo")
        with TemporaryDirectory() as temporary, httpx.Client(transport=httpx.MockTransport(receive)) as http:
            path = Path(temporary) / "state.sqlite3"
            line = LineClient(http, "test-token")
            with closing(Store(path)) as store:
                stats = ingest(store, read_files(FIXTURES / "inbox"), None)
                self.assertEqual((stats.processed, stats.ignored), (24, 1))
                self.assertEqual(stats.methods, {"html_table": 20, "labeled_text": 13})
                self.assertEqual(dispatch(store, routes, line), (12, 0))
            with closing(Store(path)) as store:
                stats = ingest(store, read_files(FIXTURES / "inbox"), None)
                self.assertEqual(stats.duplicates, 25)
                self.assertEqual(dispatch(store, routes, line), (0, 0))

        self.assertEqual(len(pushes), 12)
        digests = {}
        for push in pushes:
            heading, timezone, *appointments = push["messages"][0]["text"].splitlines()
            self.assertEqual(timezone, "Bangkok time (UTC+7)")
            position = heading.removeprefix("Interview schedule | ")
            digests[position] = (push["to"], appointments)
        self.assertEqual(
            {position: (recipient, len(appointments)) for position, (recipient, appointments) in digests.items()},
            {
                "AI Engineer": ("engineering", 4),
                "AI Engineer Trainee": ("demo", 4),
                "Backend Engineer": ("demo", 4),
                "Cloud Support Engineer": ("demo", 1),
                "Data Engineer": ("demo", 5),
                "DevOps Engineer": ("demo", 3),
                "Machine Learning Engineer": ("demo", 2),
                "Mobile Developer": ("demo", 1),
                "Product Manager": ("demo", 2),
                "QA Engineer": ("demo", 2),
                "Sales & Marketing Trainee": ("sales", 2),
                "UX/UI Designer": ("demo", 3),
            },
        )
        self.assertEqual(digests["AI Engineer"][1], [
            "• 30/07/2026 09:30 — Candidate A",
            "• 31/07/2026 14:00 — Candidate B",
            "• 03/08/2026 10:00 — Candidate O",
            "• 03/08/2026 14:30 — Candidate N",
        ])
        self.assertEqual(digests["Data Engineer"][1], [
            "• 29/07/2026 11:30 — Candidate I",
            "• 31/07/2026 09:00 — Candidate H",
            "• 31/07/2026 15:00 — Candidate G",
            "• 03/08/2026 11:30 — Candidate S",
            "• 03/08/2026 15:00 — Candidate R",
        ])

    def test_timeout_keeps_the_same_line_retry_key(self):
        attempts = []

        def receive(request):
            attempts.append(request.headers["X-Line-Retry-Key"])
            if len(attempts) == 1:
                raise httpx.ReadTimeout("Simulated lost response", request=request)
            if attempts[-1] == attempts[0]:
                return httpx.Response(409, headers={"X-Line-Accepted-Request-Id": "accepted"})
            return httpx.Response(200, json={})

        routes = Routes.parse("{}", "test-group")
        mails = list(read_files(FIXTURES / "inbox"))
        with (
            closing(Store(Path(":memory:"))) as store,
            httpx.Client(transport=httpx.MockTransport(receive)) as http,
            redirect_stderr(StringIO()),
        ):
            ingest(store, [mails[0]], None)
            line = LineClient(http, "test-token")
            self.assertEqual(dispatch(store, routes, line), (0, 1))
            self.assertEqual(len(store.pending_deliveries()), 1)
            self.assertEqual(dispatch(store, routes, line), (1, 0))
            self.assertEqual(dispatch(store, routes, line), (0, 0))
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])

    def test_missing_time_and_different_position_are_reviewed(self):
        mail = Mail(
            "<mixed@example.test>",
            "Interview Appointment for AI Engineer on 30th Jul, 2026",
            """
            <table>
              <tr><th>ชื่อผู้สมัคร</th><th>ตำแหน่ง</th><th>วันที่</th><th>เวลา</th></tr>
              <tr><td>Valid Candidate</td><td>AI Engineer</td><td>30 ก.ค. 2569</td><td>๙.๓๐ น.</td></tr>
              <tr><td>Missing Time</td><td>AI Engineer</td><td>30 ก.ค. 2569</td><td></td></tr>
              <tr><td>Wrong Role</td><td>AI Engineer Trainee</td><td>30 ก.ค. 2569</td><td>10:15</td></tr>
            </table>
            """,
            "",
        )
        with closing(Store(Path(":memory:"))) as store:
            stats = ingest(store, [mail], None)
            self.assertEqual(stats.methods, {"html_table": 1})
            self.assertEqual(len(store.unqueued()), 1)
            self.assertEqual(store.unqueued()[0].starts_at.isoformat(), "2026-07-30T09:30:00+07:00")
            reasons = [review["reason"] for review in store.pending_reviews()]
        self.assertEqual(
            reasons,
            ["Row 2: Missing interview date or time", "Row 3: Position differs from the email subject"],
        )

    def test_free_form_mail_uses_gemini_structured_output_and_validates_evidence(self):
        mail = next(read_files(FIXTURES / "ai-inbox"))
        row = {
            "candidate_name": "Candidate D",
            "position": "AI Engineer",
            "date_text": "30 Jul 2026",
            "time_text": "13:15",
            "source_quote": mail.text.strip(),
        }

        def respond(request):
            request_body = json.loads(request.content)
            self.assertEqual(request.url.host, "generativelanguage.googleapis.com")
            self.assertEqual(request.url.path, "/v1beta/models/gemini-3.1-flash-lite:generateContent")
            self.assertEqual(request.headers["x-goog-api-key"], "test-key")
            config = request_body["generationConfig"]
            self.assertEqual(config["responseMimeType"], "application/json")
            self.assertIn("interviews", config["responseJsonSchema"]["properties"])
            self.assertEqual(request_body["contents"][0]["parts"][0]["text"].strip(), row["source_quote"])
            hallucinated = row | {"candidate_name": "Candidate Z"}
            return httpx.Response(200, json={
                "candidates": [{
                    "finishReason": "STOP",
                    "content": {
                        "role": "model",
                        "parts": [{"text": json.dumps({"interviews": [row, hallucinated]})}],
                    },
                }],
            })

        with (
            closing(Store(Path(":memory:"))) as store,
            httpx.Client(transport=httpx.MockTransport(respond)) as http,
            genai.Client(
                api_key="test-key", vertexai=False, http_options=types.HttpOptions(httpx_client=http),
            ) as client,
            redirect_stderr(StringIO()),
        ):
            self.assertEqual(ingest(store, [mail], None).deferred, 1)
            self.assertFalse(store.has_email(mail.identifier))
            stats = ingest(store, [mail], GeminiExtractor(client, "gemini-3.1-flash-lite"))
            self.assertEqual(stats.methods, {"ai": 1})
            self.assertEqual([row.name for row in store.unqueued()], ["Candidate D"])
            self.assertIn("could not be verified", store.pending_reviews()[0]["reason"])

    def test_incomplete_gemini_response_leaves_mail_for_the_next_round(self):
        mail = next(read_files(FIXTURES / "ai-inbox"))

        def respond(request):
            return httpx.Response(200, json={
                "candidates": [{
                    "finishReason": "MAX_TOKENS",
                    "content": {
                        "role": "model",
                        "parts": [{"text": '{"interviews": []}'}],
                    },
                }],
            })

        with (
            closing(Store(Path(":memory:"))) as store,
            httpx.Client(transport=httpx.MockTransport(respond)) as http,
            genai.Client(
                api_key="test-key", vertexai=False, http_options=types.HttpOptions(httpx_client=http),
            ) as client,
            redirect_stderr(StringIO()),
        ):
            stats = ingest(store, [mail], GeminiExtractor(client, "gemini-3.1-flash-lite"))
            self.assertEqual(stats.deferred, 1)
            self.assertFalse(store.has_email(mail.identifier))

    def test_line_setup_checks_bot_user_and_group_using_get(self):
        calls = []
        user_id = "U" + "a" * 32
        group_id = "C" + "b" * 32

        def receive(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.host, "api.line.me")
            self.assertEqual(request.headers["Authorization"], "Bearer test-token")
            calls.append(request.url.path)
            return httpx.Response(200, json={})

        settings = {
            "LINE_CHANNEL_ACCESS_TOKEN": "test-token",
            "LINE_RECIPIENT_ID": user_id,
            "LINE_GROUP_ID": "C" + "c" * 32,
            "LINE_ROLE_ROUTES": json.dumps({"AI Engineer": group_id}),
        }
        output = StringIO()
        with (
            patch.dict("os.environ", settings, clear=True),
            patch("interview_assistant.__main__.httpx.Client",
                  return_value=httpx.Client(transport=httpx.MockTransport(receive))),
            redirect_stdout(output),
        ):
            self.assertEqual(check_line(), 0)
        self.assertEqual(calls, ["/v2/bot/info", f"/v2/bot/group/{group_id}/summary", f"/v2/bot/profile/{user_id}"])
        self.assertIn("line_recipients_verified=2", output.getvalue())

    def test_non_appointment_email_is_ignored(self):
        mail = Mail("<unrelated@example.test>", "Weekly engineering update", "", "No appointments here.")
        self.assertFalse(extract(mail).relevant)


if __name__ == "__main__":
    unittest.main()
