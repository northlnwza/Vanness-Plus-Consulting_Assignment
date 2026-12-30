from contextlib import closing, nullcontext, redirect_stderr
from io import BytesIO, StringIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from interview_assistant.delivery import DeliveryError, Routes
from interview_assistant.extraction import GeminiExtractor, ModelRow, extract
from interview_assistant.mailbox import Mail
from interview_assistant.store import Store
from interview_assistant.web import DEMO_INBOX, create_app


class DashboardTests(unittest.TestCase):
    def test_new_demo_round_can_send_a_subset_of_a_previously_sent_batch(self):
        every_email = ["<ai-engineer-30@example.test>", "<ai-engineer-31@example.test>",
                       "<sales-marketing-30@example.test>"]
        subset = every_email[1:]
        settings = {"LINE_CHANNEL_ACCESS_TOKEN": "test-token", "LINE_RECIPIENT_ID": "U" + "a" * 32}
        with (
            TemporaryDirectory() as temporary,
            patch.dict("os.environ", settings, clear=True),
            patch("interview_assistant.web.LineClient.push", autospec=True) as push,
        ):
            client = create_app(Path(temporary) / "queue.sqlite3").test_client()
            headers = {"X-Dashboard-Token": client.get("/api/state?originals=1").get_json()["token"]}

            def preview(email_ids, round_id=None, pending=None):
                data = {"source": "selected", "email_id": email_ids}
                if round_id is not None:
                    data["demo_round"] = round_id
                if pending is not None:
                    data["pending_ids"] = json.dumps(pending)
                response = client.post("/api/import", data=data, headers=headers)
                self.assertEqual(response.status_code, 200, response.get_json())
                return response.get_json()["state"]

            def send(state):
                return client.post("/api/send", headers=headers, json={
                    key: state[key] for key in ("preview_version", "email_ids", "demo_round")
                })

            legacy = preview(every_email)
            self.assertEqual(send(legacy).get_json()["sent"], 2)
            self.assertFalse(preview(subset)["can_send"])

            full_round = preview(every_email, "")
            self.assertTrue(full_round["can_send"])
            self.assertEqual(send(full_round).get_json()["sent"], 2)
            same_round = preview(subset, full_round["demo_round"], [])
            self.assertFalse(same_round["can_send"])
            self.assertEqual(same_round["sent_appointments"], 2)

            next_round = preview(subset, "")
            self.assertNotEqual(next_round["demo_round"], full_round["demo_round"])
            self.assertTrue(next_round["can_send"])
            self.assertEqual(next_round["sent_appointments"], 0)
            self.assertEqual({item["status"] for item in next_round["messages"]}, {"ready"})
            self.assertEqual(next_round["appointments"], 2)
            self.assertNotIn("Candidate A", "\n".join(item["text"] for item in next_round["messages"]))
            self.assertFalse(client.get("/api/state").get_json()["state"]["can_send"])

            wrong_round = next_round | {"demo_round": full_round["demo_round"]}
            self.assertEqual(send(wrong_round).status_code, 409)
            self.assertEqual(push.call_count, 4)
            confirmed = send(next_round).get_json()
            self.assertEqual(confirmed["sent"], 2)
            self.assertEqual(confirmed["state"]["sent_appointments"], 2)
            self.assertEqual(send(next_round).status_code, 409)
            self.assertEqual(push.call_count, 6)

    def test_queue_reads_only_new_emails_and_previews_the_entire_selection(self):
        first_ids = ["<ai-engineer-30@example.test>", "<sales-marketing-30@example.test>",
                     "<gemini-thai-invitation@example.test>"]
        new_ids = ["<ai-engineer-31@example.test>", "<backend-engineer-31@example.test>"]
        all_ids = first_ids + new_ids
        agent = Mock(spec=GeminiExtractor)
        agent.extract.side_effect = lambda body: [ModelRow(
            candidate_name="คุณพิมพ์ชนก ศรีสกุล", position="AI Engineer",
            date_text="๑๒ ส.ค. ๒๕๖๙", time_text="๐๙:๓๐ น.", source_quote=body.strip(),
        )]
        settings = {"LINE_CHANNEL_ACCESS_TOKEN": "test-token", "LINE_RECIPIENT_ID": "U" + "a" * 32}
        with (
            TemporaryDirectory() as temporary,
            patch.dict("os.environ", settings, clear=True),
            patch("interview_assistant.web.configured_agent", side_effect=lambda: nullcontext(agent)) as configure,
            patch("interview_assistant.workflow.extract", wraps=extract) as read,
            patch("interview_assistant.web.LineClient.push", autospec=True) as push,
        ):
            client = create_app(Path(temporary) / "queue.sqlite3").test_client()
            headers = {"X-Dashboard-Token": client.get("/api/state?originals=1").get_json()["token"]}

            def process(scope, pending):
                response = client.post("/api/import", headers=headers, data={
                    "source": "selected", "email_id": scope, "pending_ids": json.dumps(pending),
                })
                self.assertEqual(response.status_code, 200, response.get_json())
                return response.get_json()

            initial = process(first_ids, first_ids)
            self.assertEqual(initial["state"]["appointments"], 3)
            self.assertEqual(initial["result"]["gemini_calls"], 1)
            self.assertEqual(read.call_count, 3)

            result = process(all_ids, new_ids)
            self.assertEqual([reading["id"] for reading in result["readings"]], new_ids)
            self.assertEqual(result["result"]["gemini_calls"], 0)
            self.assertEqual(read.call_count, 5)
            agent.extract.assert_called_once()
            self.assertEqual(result["state"]["appointments"], 5)
            self.assertEqual(result["state"]["email_ids"], all_ids)

            remaining = all_ids[1:]
            refreshed = process(remaining, [])
            self.assertEqual(refreshed["readings"], [])
            self.assertEqual(refreshed["state"]["appointments"], 4)
            self.assertEqual(read.call_count, 5)
            self.assertEqual(configure.call_count, 2)
            approved = {"preview_version": refreshed["state"]["preview_version"], "email_ids": remaining}
            sent = client.post("/api/send", json=approved, headers=headers).get_json()
            self.assertEqual(sent["sent"], 3)
            self.assertEqual(sent["state"]["appointments"], 4)
            self.assertNotIn("Candidate A", "\n".join(call.args[1].text for call in push.call_args_list))

    def test_selection_traces_fallback_and_sends_only_the_selected_messages(self):
        settings = {"LINE_CHANNEL_ACCESS_TOKEN": "test-token", "LINE_RECIPIENT_ID": "U" + "a" * 32}
        agent = Mock(spec=GeminiExtractor)
        agent.extract.side_effect = lambda body: [ModelRow(
            candidate_name="คุณพิมพ์ชนก ศรีสกุล", position="AI Engineer",
            date_text="๑๒ ส.ค. ๒๕๖๙", time_text="๐๙:๓๐ น.", source_quote=body.strip(),
        )]
        selected = ["<ai-engineer-30@example.test>", "<gemini-thai-invitation@example.test>"]
        unselected = "<ai-engineer-31@example.test>"
        with (
            TemporaryDirectory() as temporary,
            patch.dict("os.environ", settings, clear=True),
            patch("interview_assistant.web.configured_agent", side_effect=lambda: nullcontext(agent)),
            patch("interview_assistant.web.LineClient.push", autospec=True) as push,
        ):
            client = create_app(Path(temporary) / "web.sqlite3").test_client()
            headers = {"X-Dashboard-Token": client.get("/api/state?originals=1").get_json()["token"]}
            original = client.post("/api/import", data={"source": "selected", "email_id": unselected}, headers=headers)
            self.assertEqual(original.status_code, 200)
            agent.extract.assert_not_called()

            response = client.post("/api/import", data={"source": "selected", "email_id": selected}, headers=headers)
            self.assertEqual(response.status_code, 200)
            data = response.get_json()
            self.assertEqual([item["method"] for item in data["readings"]], ["labeled_text", "ai"])
            self.assertEqual(data["result"]["gemini_calls"], 1)
            self.assertIn("12", data["readings"][1]["appointments"][0]["starts_at"])
            self.assertIn("สัมภาษณ์", data["readings"][1]["appointments"][0]["source_quote"])
            self.assertEqual(data["state"]["email_ids"], selected)
            self.assertNotIn("Candidate B", data["state"]["messages"][0]["text"])
            push.assert_not_called()

            reread = client.post("/api/import", data={"source": "selected", "email_id": selected}, headers=headers).get_json()
            self.assertEqual(reread["result"]["duplicates"], 2)
            self.assertEqual(reread["result"]["gemini_calls"], 1)
            self.assertEqual(reread["state"]["appointments"], 2)
            self.assertEqual(agent.extract.call_count, 2)

            approval = {"preview_version": reread["state"]["preview_version"], "email_ids": selected}
            widened = approval | {"email_ids": [*selected, unselected]}
            self.assertEqual(client.post("/api/send", json=widened, headers=headers).status_code, 409)
            push.assert_not_called()
            sent = client.post("/api/send", json=approval, headers=headers).get_json()
            self.assertEqual(sent["sent"], 1)
            self.assertEqual(push.call_args.args[1].text, reread["state"]["messages"][0]["text"])
            self.assertEqual(client.get("/api/state").get_json()["state"]["waiting"], 1)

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
            self.assertEqual((state["emails"], state["appointments"], state["waiting"]), (25, 33, 12))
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
            self.assertEqual((result["sent"], result["state"]["waiting"]), (12, 0))
            self.assertTrue(all(item["status"] == "sent" for item in result["state"]["messages"]))
            sent = [call.args[1] for call in push.call_args_list]
            self.assertEqual([item.text for item in sent], [item["text"] for item in state["messages"]])
            self.assertTrue(all(item.recipient == settings["LINE_RECIPIENT_ID"] for item in sent))
            self.assertEqual(
                [item["source_ids"] for item in result["state"]["messages"]],
                [sorted(item["source_ids"]) for item in state["messages"]],
            )

            self.assertEqual(client.post("/api/send", json=approved, headers=headers).status_code, 409)
            self.assertEqual(push.call_count, 12)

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
                email_id = data["state"]["messages"][0]["source_ids"][0]
                source = client.get("/api/source", query_string={"id": email_id}).get_json()["source"]
                self.assertIn("AI Engineer", source["subject"])
                self.assertIn("Candidate A", source["body"])

    def test_reimport_backfills_original_for_a_database_from_before_source_storage(self):
        raw = (DEMO_INBOX / "03-ai-engineer-jul30.eml").read_bytes().replace(
            b"Message-ID: <ai-engineer-30@example.test>", b"Message-ID: <legacy-upload@example.test>",
        )
        with TemporaryDirectory() as temporary, patch.dict("os.environ", {}, clear=True):
            database = Path(temporary) / "web.sqlite3"
            client = create_app(database).test_client()
            headers = {"X-Dashboard-Token": client.get("/api/state").get_json()["token"]}

            def upload():
                return client.post("/api/import", headers=headers, data={
                    "source": "upload", "emails": (BytesIO(raw), "interview.eml"),
                }).get_json()

            first = upload()
            email_id = first["state"]["messages"][0]["source_ids"][0]
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute("DROP TABLE email_sources")
            self.assertFalse(client.get("/api/state").get_json()["state"]["sources"][0]["available"])
            self.assertEqual(client.get("/api/source", query_string={"id": email_id}).status_code, 404)
            reimported = upload()
            self.assertEqual(reimported["result"]["duplicates"], 1)
            self.assertEqual(reimported["state"]["appointments"], 1)
            self.assertEqual(client.get("/api/source", query_string={"id": email_id}).status_code, 200)

    def test_dashboard_restores_legacy_demo_source_and_keeps_delivery_history(self):
        mail = Mail.parse((DEMO_INBOX / "03-ai-engineer-jul30.eml").read_bytes())
        with TemporaryDirectory() as temporary, patch.dict("os.environ", {}, clear=True):
            database = Path(temporary) / "web.sqlite3"
            with closing(Store(database)) as store:
                store.record(mail.identifier, extract(mail))
                _, deliveries = store.queue(Routes({}, "U" + "a" * 32))
                store.mark_sent(deliveries[0].retry_key)
                history = store.delivery_history()
                self.assertIsNone(store.source(mail.identifier))

            client = create_app(database).test_client()
            state = client.get("/api/state").get_json()["state"]
            self.assertEqual((state["emails"], state["appointments"], state["sent"], state["waiting"]), (1, 1, 1, 0))
            self.assertTrue(state["sources"][0]["available"])
            self.assertEqual(state["sources"][0]["subject"], mail.subject)
            source = client.get("/api/source", query_string={"id": mail.identifier}).get_json()["source"]
            self.assertEqual(source["body"], mail.display_body())
            with closing(Store(database)) as store:
                self.assertEqual(store.delivery_history(), history)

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
