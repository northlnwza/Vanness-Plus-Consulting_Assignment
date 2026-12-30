from base64 import b64encode
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from interview_assistant.web import create_app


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


if __name__ == "__main__":
    unittest.main()
