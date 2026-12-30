from base64 import b64encode
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from interview_assistant.store import Store
from interview_assistant.web import create_app, dashboard_link_token


class HostedDashboardTests(unittest.TestCase):
    def test_public_deployment_has_demo_without_accessing_database_or_line(self):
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
            initial = client.get("/api/state").get_json()
            state = initial["state"]
            self.assertEqual((state["emails"], state["appointments"], state["waiting"]), (11, 12, 6))
            self.assertTrue(state["demo_only"])
            self.assertFalse(state["can_send"])
            self.assertEqual(state["setup_required"], ["DASHBOARD_PASSWORD"])
            response = client.post(
                "/api/send",
                json={"preview_version": state["preview_version"]},
                headers={"X-Dashboard-Token": initial["token"]},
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
            self.assertEqual(state["waiting"], 6)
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
            self.assertTrue(sample["state"]["demo_only"])
            self.assertFalse(sample["state"]["can_send"])
            self.assertEqual(sample["state"]["emails"], 11)
            blocked = public.post(
                "/api/send", json={"preview_version": sample["state"]["preview_version"]},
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
            self.assertTrue(public.get("/api/state").get_json()["state"]["demo_only"])


if __name__ == "__main__":
    unittest.main()
