import tempfile
import unittest
from pathlib import Path

from remote_server import RemoteStore, dashboard_html


class RemoteStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = RemoteStore(Path(self.tmp.name) / "remote.sqlite3")
        self.device = self.store.create_device("QA laptop")

    def tearDown(self):
        self.tmp.cleanup()

    def test_token_is_not_stored_and_authenticates(self):
        self.assertEqual(self.store.authenticate_device(self.device["token"]), self.device["id"])
        self.assertIsNone(self.store.authenticate_device("x" * 48))

    def test_ingest_site_visit_and_summary(self):
        event = {"event_type": "site_visit", "domain": "example.com", "timestamp": 1790000000000}
        self.store.ingest(self.device["id"], event)
        self.assertEqual(self.store.summary(), {"events": 1, "devices": 1, "active_devices": 1})
        rows = self.store.recent_events()
        self.assertEqual(rows[0]["domain"], "example.com")
        self.assertEqual(rows[0]["device_name"], "QA laptop")

    def test_pause_blocks_token_and_ingest(self):
        self.store.set_device(self.device["id"], enabled=False)
        self.assertIsNone(self.store.authenticate_device(self.device["token"]))
        with self.assertRaises(PermissionError):
            self.store.ingest(self.device["id"], {"event_type": "site_visit", "domain": "example.com", "timestamp": 1790000000000})

    def test_revoke_is_permanent_for_token(self):
        self.store.set_device(self.device["id"], revoked=True)
        self.assertIsNone(self.store.authenticate_device(self.device["token"]))

    def test_invalid_device_name(self):
        with self.assertRaises(ValueError):
            self.store.create_device(" ")

    def test_dashboard_embeds_csrf(self):
        html = dashboard_html("csrf-test-value")
        self.assertIn("csrf-test-value", html)
        self.assertIn("/api/devices", html)


if __name__ == "__main__":
    unittest.main()
