from base64 import b64encode
from contextlib import closing, redirect_stderr
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from interview_assistant.extraction import extract
from interview_assistant.store import Store
from interview_assistant.web import DEMO_INBOX, create_app, dashboard_link_token


class HostedDashboardTests(unittest.TestCase):
    def test_public_queue_reuses_results_across_requests(self):
        unreadable = "<gemini-thai-invitation@example.test>"
        first_ids = ["<ai-engineer-30@example.test>", "<sales-marketing-30@example.test>", unreadable]
        new_ids = ["<ai-engineer-31@example.test>", "<backend-engineer-31@example.test>"]
        with (
            patch("interview_assistant.web.configured_agent", side_effect=AssertionError("Public Gemini call")),
            patch("interview_assistant.workflow.extract", wraps=extract) as read,
            redirect_stderr(StringIO()),
        ):
            def public_request(scope, pending, saved):
                client = create_app(Path(":memory:"), hosted=True).test_client()
                return client.post("/api/import", headers={"X-Dashboard-Token": "public-demo"}, data={
                    "source": "selected", "email_id": scope, "pending_ids": json.dumps(pending),
                    "demo_results": json.dumps(saved),
                })

            initial = public_request(first_ids, first_ids, {}).get_json()
            self.assertEqual(initial["state"]["appointments"], 2)
            self.assertIsNone(initial["demo_results"][unreadable])

            scope = first_ids + new_ids
            response = public_request(scope, new_ids, initial["demo_results"])
            self.assertEqual(response.status_code, 200)
            result = response.get_json()
            self.assertEqual([reading["id"] for reading in result["readings"]], new_ids)
            self.assertEqual(result["state"]["appointments"], 4)
            self.assertEqual(result["state"]["emails"], 5)
            self.assertFalse(result["state"]["can_send"])
            self.assertEqual(read.call_count, 5)

            unrelated = public_request(first_ids, new_ids, initial["demo_results"])
            self.assertEqual(unrelated.status_code, 400)
            self.assertEqual(read.call_count, 5)

    def test_public_deployment_shows_originals_until_explicit_import(self):
        settings = {
            "LINE_CHANNEL_ACCESS_TOKEN": "test-token",
            "LINE_RECIPIENT_ID": "U" + "a" * 32,
        }
        with patch.dict("os.environ", settings, clear=True):
            client = create_app(
                Path(":memory:"), hosted=True, database_url="postgresql://unused.invalid/unused",
            ).test_client()
            for url in ("/", "/assets/dashboard.css", "/assets/dashboard.js"):
                with closing(client.get(url)) as asset:
                    self.assertEqual(asset.status_code, 200)
            with (
                patch("interview_assistant.web.Store", side_effect=AssertionError("Early database access")),
                patch("interview_assistant.web.ingest", side_effect=AssertionError("Early extraction")),
            ):
                initial = client.get("/api/state").get_json()
                self.assertNotIn("state", initial)
                sources = initial["inbox"]["sources"]
                self.assertEqual(len(sources), 30)
                self.assertEqual(sum(item["free_form"] for item in sources), 5)
                self.assertNotIn("status", sources[0])
                self.assertTrue(initial["inbox"]["demo_only"])
                source = client.get("/api/source", query_string={"id": sources[0]["id"]}).get_json()["source"]
                self.assertIn("Candidate B", source["body"])

            headers = {"X-Dashboard-Token": initial["token"]}
            response = client.post("/api/import", data={"source": "demo"}, headers=headers)
            self.assertEqual(response.status_code, 200)
            state = response.get_json()["state"]
            self.assertEqual((state["emails"], state["appointments"], state["waiting"]), (25, 33, 12))
            self.assertTrue(state["demo_only"])
            self.assertFalse(state["can_send"])
            self.assertEqual(state["setup_required"], ["DASHBOARD_PASSWORD"])
            response = client.post(
                "/api/send",
                json={"preview_version": state["preview_version"]},
                headers=headers,
            )
            self.assertEqual(response.status_code, 409)

    def test_private_dashboard_authentication_and_action_token_across_instances(self):
        password = "test-dashboard-password"
        authorization = "Basic " + b64encode(f"demo:{password}".encode()).decode()
        headers = {"Authorization": authorization}
        with TemporaryDirectory() as temporary, patch.dict("os.environ", {}, clear=True):
            database = Path(temporary) / "preview.sqlite3"
            first = create_app(database, dashboard_password=password).test_client()
            second = create_app(database, dashboard_password=password).test_client()
            response = first.get("/api/state")
            self.assertEqual(response.status_code, 401)
            self.assertIn("Basic", response.headers["WWW-Authenticate"])
            initial = first.get("/api/state", headers=headers).get_json()
            response = second.post(
                "/api/import",
                data={"source": "demo"},
                headers=headers | {"X-Dashboard-Token": initial["token"]},
            )
            self.assertEqual(response.status_code, 200)
            state = response.get_json()["state"]
            self.assertEqual(state["waiting"], 12)
            self.assertEqual(state["setup_required"], ["LINE_CHANNEL_ACCESS_TOKEN", "LINE_RECIPIENT_ID"])

    def test_hosted_dashboard_uses_private_link_for_live_access(self):
        password = "test-dashboard-password"
        settings = {
            "LINE_CHANNEL_ACCESS_TOKEN": "test-token",
            "LINE_RECIPIENT_ID": "U" + "a" * 32,
        }
        with TemporaryDirectory() as temporary, patch.dict("os.environ", settings, clear=True), patch(
            "interview_assistant.web.Store", side_effect=lambda path, **kwargs: Store(path),
        ):
            app = create_app(
                Path(temporary) / "test.sqlite3", hosted=True, dashboard_password=password,
                database_url="postgresql://unused.invalid/unused",
            )
            app.config.update(SERVER_NAME="dashboard.test", PREFERRED_URL_SCHEME="https")
            public = app.test_client()
            private = app.test_client()
            with closing(public.get("/")) as page:
                self.assertEqual(page.status_code, 200)
                self.assertNotIn("WWW-Authenticate", page.headers)
            sample = public.get("/api/state").get_json()
            self.assertTrue(sample["inbox"]["demo_only"])
            self.assertEqual(len(sample["inbox"]["sources"]), 30)
            blocked = public.post(
                "/api/send", json={},
                headers={"X-Dashboard-Token": sample["token"]},
            )
            self.assertEqual(blocked.status_code, 409)

            invalid = private.post("/api/access", json={"access": "invalid"})
            self.assertEqual(invalid.status_code, 403)
            self.assertNotIn("Set-Cookie", invalid.headers)
            access = private.post("/api/access", json={"access": dashboard_link_token(password)})
            self.assertEqual(access.status_code, 204)
            self.assertIn("Secure", access.headers["Set-Cookie"])
            self.assertIn("HttpOnly", access.headers["Set-Cookie"])

            live = private.get("/api/state").get_json()
            self.assertFalse(live["state"]["demo_only"])
            self.assertEqual(live["state"]["emails"], 0)
            rejected = private.post(
                "/api/import", data={"source": "demo"}, headers={"X-Dashboard-Token": sample["token"]},
            )
            self.assertEqual(rejected.status_code, 403)
            imported = private.post(
                "/api/import", data={"source": "demo"}, headers={"X-Dashboard-Token": live["token"]},
            )
            self.assertEqual(imported.status_code, 200)
            self.assertTrue(imported.get_json()["state"]["can_send"])
            self.assertTrue(public.get("/api/state").get_json()["inbox"]["demo_only"])
            pasted = private.post("/api/import", headers={"X-Dashboard-Token": live["token"]}, data={
                "source": "text", "subject": "Private interview",
                "text": "Candidate: Private Person\nPosition: Test Role\nDate: 2026-08-09\nTime: 09:00",
            }).get_json()
            private_email = next(item for item in pasted["state"]["sources"] if item["subject"] == "Private interview")
            query = {"id": private_email["id"]}
            self.assertIn("Private Person", private.get("/api/source", query_string=query).get_json()["source"]["body"])
            self.assertEqual(public.get("/api/source", query_string=query).status_code, 404)

            original_view = private.get("/api/state?originals=1").get_json()
            self.assertNotIn("state", original_view)
            self.assertEqual(len(original_view["inbox"]["sources"]), 30)
            demo_view = private.get("/api/state?preview=1").get_json()
            self.assertTrue(demo_view["inbox"]["demo_only"])
            self.assertEqual(demo_view["token"], sample["token"])
            demo = private.post("/api/import?preview=1", data={"source": "demo"}, headers={
                "X-Dashboard-Token": demo_view["token"],
            }).get_json()
            self.assertEqual(demo["result"]["duplicates"], 0)
            self.assertEqual(demo["state"]["appointments"], 33)
            self.assertFalse(demo["state"]["can_send"])
            self.assertEqual(private.get("/api/state").get_json()["state"]["appointments"], 34)

            private.delete_cookie(app.config["SESSION_COOKIE_NAME"], domain="dashboard.test")
            expired = private.post(
                "/api/send", json={"preview_version": pasted["state"]["preview_version"]},
                headers={"X-Dashboard-Token": live["token"]},
            )
            self.assertEqual(expired.status_code, 409)
            self.assertTrue(expired.get_json()["access_required"])

    def test_public_upload_and_paste_preview_only_the_submitted_emails(self):
        text = "ชื่อผู้สมัคร: ผู้สมัครทดสอบ\nตำแหน่ง: Test Role\nวันที่: ๙ ส.ค. ๒๕๖๙\nเวลา: 09:00"
        mail = (DEMO_INBOX / "03-ai-engineer-jul30.eml").read_bytes()
        with patch("interview_assistant.web.configured_agent", side_effect=AssertionError("Public Gemini call")):
            client = create_app(
                Path(":memory:"), hosted=True, database_url="postgresql://unused.invalid/unused",
            ).test_client()
            headers = {"X-Dashboard-Token": client.get("/api/state").get_json()["token"]}
            upload = client.post("/api/import", headers=headers, data={
                "source": "upload", "emails": [(BytesIO(mail), "email.eml"), (BytesIO(text.encode()), "email.txt")],
            }).get_json()
            self.assertEqual(upload["state"]["appointments"], 2)
            self.assertEqual(upload["state"]["emails"], 2)
            self.assertFalse(upload["state"]["can_send"])

            pasted = client.post("/api/import", headers=headers, data={"source": "text", "text": text}).get_json()
            self.assertEqual(pasted["state"]["appointments"], 1)
            email_id = pasted["state"]["messages"][0]["source_ids"][0]
            self.assertEqual(pasted["source_previews"][email_id]["body"], text)
            self.assertEqual(client.get("/api/source", query_string={"id": email_id}).status_code, 404)
            self.assertEqual(len(client.get("/api/state").get_json()["inbox"]["sources"]), 30)


if __name__ == "__main__":
    unittest.main()
