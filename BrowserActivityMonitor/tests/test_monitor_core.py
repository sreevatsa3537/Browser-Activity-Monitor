import unittest
from monitor_core import validate_event, domain_from_url
from database import EventDatabase
import tempfile
from pathlib import Path


class EventValidationTests(unittest.TestCase):
    def test_accepts_site_visit(self):
        event = validate_event({
            "event_type": "site_visit",
            "domain": "example.com",
            "timestamp": 1700000000000,
            "url": "https://example.com/private?token=secret"
        })
        self.assertEqual(event["domain"], "example.com")
        self.assertNotIn("url", event)

    def test_rejects_url_in_domain_field(self):
        with self.assertRaises(ValueError):
            validate_event({
                "event_type": "site_visit",
                "domain": "https://example.com/path",
                "timestamp": 1700000000000
            })

    def test_accepts_keyboard_test(self):
        event = validate_event({
            "event_type": "keyboard_test",
            "key": "Enter",
            "tag": "INPUT",
            "field_type": "text",
            "domain": "example.com",
            "timestamp": 1700000000000,
            "value": "not persisted"
        })
        self.assertEqual(event["key"], "Enter")
        self.assertNotIn("value", event)

    def test_rejects_password_type(self):
        with self.assertRaises(ValueError):
            validate_event({
                "event_type": "keyboard_test",
                "key": "a",
                "tag": "INPUT",
                "field_type": "password",
                "domain": "example.com",
                "timestamp": 1700000000000
            })

    def test_rejects_bad_timestamp(self):
        with self.assertRaises(ValueError):
            validate_event({
                "event_type": "site_visit",
                "domain": "example.com",
                "timestamp": True
            })


class DomainTests(unittest.TestCase):
    def test_extracts_hostname_only(self):
        self.assertEqual(
            domain_from_url("https://www.example.com/path?q=secret"),
            "www.example.com"
        )

    def test_rejects_non_web_url(self):
        self.assertIsNone(domain_from_url("chrome://settings"))


class DatabaseTests(unittest.TestCase):
    def test_insert_and_read_site_visit(self):
        with tempfile.TemporaryDirectory() as folder:
            db = EventDatabase(Path(folder) / "test.sqlite3")
            db.insert_event({
                "event_type": "site_visit",
                "domain": "example.com",
                "timestamp": 1700000000000
            })
            rows = db.recent_events()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["domain"], "example.com")
            self.assertEqual(rows[0]["event_type"], "site_visit")

    def test_clear_database(self):
        with tempfile.TemporaryDirectory() as folder:
            db = EventDatabase(Path(folder) / "test.sqlite3")
            db.insert_event({
                "event_type": "site_visit",
                "domain": "example.com",
                "timestamp": 1700000000000
            })
            db.clear()
            self.assertEqual(db.count(), 0)


if __name__ == "__main__":
    unittest.main()
