from contextlib import redirect_stderr
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from interview_assistant.delivery import DeliveryError
from interview_assistant.web import DEMO_INBOX, create_app


class DashboardTests(unittest.TestCase):
    def test_final_sends_only_the_reviewed_batch_and_rejects_replay(self):
        settings = {"LINE_CHANNEL_ACCESS_TOKEN": "test-token", "LINE_RECIPIENT_ID": "U" + "a" * 32}
        with (
            TemporaryDirectory() as temporary,
            patch.dict("os.environ", settings, clear=True),
            patch("interview_assistant.web.LineClient.push", autospec=True) as push,
        ):
            client = create_app(Path(temporary) / "web.sqlite3").test_client()
            first = client.get("/api/state").get_json()
            headers = {"X-Dashboard-Token": first["token"]}
            self.assertEqual(client.post("/api/import", data={"source": "demo"}).status_code, 403)
            response = client.post("/api/import", data={"source": "demo"}, headers=headers)
            self.assertEqual(response.status_code, 200)
            state = response.get_json()["state"]
            self.assertEqual((state["emails"], state["appointments"], state["waiting"]), (11, 12, 6))
            self.assertTrue(state["can_send"])
            self.assertNotIn(settings["LINE_CHANNEL_ACCESS_TOKEN"], response.get_data(as_text=True))
            self.assertNotIn(settings["LINE_RECIPIENT_ID"], response.get_data(as_text=True))
            push.assert_not_called()

            stale = {"preview_version": first["state"]["preview_version"]}
            self.assertEqual(client.post("/api/send", json=stale, headers=headers).status_code, 409)
            push.assert_not_called()

            approved = {"preview_version": state["preview_version"]}
            response = client.post("/api/send", json=approved, headers=headers)
            self.assertEqual(response.status_code, 200)
            result = response.get_json()
            self.assertEqual((result["sent"], result["state"]["waiting"]), (6, 0))
            self.assertTrue(all(item["status"] == "sent" for item in result["state"]["messages"]))
            sent = [call.args[1] for call in push.call_args_list]
            self.assertEqual([item.text for item in sent], [item["text"] for item in state["messages"]])
            self.assertTrue(all(item.recipient == settings["LINE_RECIPIENT_ID"] for item in sent))

            self.assertEqual(client.post("/api/send", json=approved, headers=headers).status_code, 409)
            self.assertEqual(push.call_count, 6)

    def test_upload_reuses_email_deduplication_and_can_preview_without_line(self):
        raw = (DEMO_INBOX / "03-ai-engineer-jul30.eml").read_bytes()
        with TemporaryDirectory() as temporary, patch.dict("os.environ", {}, clear=True):
            client = create_app(Path(temporary) / "web.sqlite3").test_client()
            headers = {"X-Dashboard-Token": client.get("/api/state").get_json()["token"]}
            for expected_duplicates in (0, 1):
                response = client.post("/api/import", headers=headers, data={
                    "source": "upload",
                    "emails": (BytesIO(raw), "interview.eml"),
                })
                self.assertEqual(response.status_code, 200)
                data = response.get_json()
                self.assertEqual(data["result"]["duplicates"], expected_duplicates)
                self.assertEqual(data["state"]["appointments"], 1)
                self.assertFalse(data["state"]["can_send"])
                self.assertIn("Candidate A", data["state"]["messages"][0]["text"])

    def test_line_error_explains_failed_send_and_keeps_message_queued(self):
        raw = (DEMO_INBOX / "03-ai-engineer-jul30.eml").read_bytes()
        settings = {"LINE_CHANNEL_ACCESS_TOKEN": "test-token", "LINE_RECIPIENT_ID": "U" + "a" * 32}
        with (
            TemporaryDirectory() as temporary,
            patch.dict("os.environ", settings, clear=True),
            patch("interview_assistant.web.LineClient.push", side_effect=DeliveryError("LINE returned HTTP 401")),
            redirect_stderr(StringIO()),
        ):
            client = create_app(Path(temporary) / "web.sqlite3").test_client()
            headers = {"X-Dashboard-Token": client.get("/api/state").get_json()["token"]}
            imported = client.post("/api/import", headers=headers, data={
                "source": "upload",
                "emails": (BytesIO(raw), "interview.eml"),
            }).get_json()
            result = client.post(
                "/api/send", headers=headers, json={"preview_version": imported["state"]["preview_version"]},
            ).get_json()
            self.assertEqual((result["sent"], result["failed"]), (0, 1))
            self.assertEqual(result["errors"], ["AI Engineer: LINE returned HTTP 401"])
            self.assertEqual(result["state"]["waiting"], 1)


if __name__ == "__main__":
    unittest.main()
