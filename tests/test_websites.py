import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import preferences
import websites
import writing


class WebsiteTests(unittest.TestCase):
    def test_normalize_host_without_activity_or_account_details(self):
        for value in ("Mail.Google.com", "MAIL.GOOGLE.COM.", "mail.google.com:443/mail/u/3",
                      "https://mail.google.com/mail/u/0/?key=private#inbox"):
            self.assertEqual(websites.hostname(value), "mail.google.com")
        self.assertEqual(websites.hostname("https://café.example/"), "xn--caf-dma.example")
        self.assertEqual(websites.hostname("mail.google.com", require_url=True), "")

    def test_reject_ambiguous_input(self):
        for value in ("", "https://", "chrome://settings", "file:///tmp/file", "my mail.com",
                      "https://mail.google.com@outside.test", "https://mail.google.com:bad",
                      "*.google.com", "foo..test", "https://[broken", None, 2):
            self.assertEqual(websites.hostname(value), "", value)

    def test_exact_host_before_browser_before_default(self):
        settings = {"style": {"tone": "Concise"},
                    "app_styles": {"google-chrome.desktop": {"tone": "Casual"}},
                    "site_styles": {"mail.google.com": {"tone": "Formal"},
                                    "messages.google.com": {"tone": "Personal"}}}
        for host, expected in [("mail.google.com", "Formal"), ("messages.google.com", "Personal"),
                               ("mail.google.com.example", "Casual"), ("other.mail.google.com", "Casual"),
                               ("", "Casual")]:
            self.assertEqual(writing.resolve(settings, "google-chrome.desktop", host)["tone"], expected)
        self.assertEqual(writing.resolve(settings)["tone"], "Concise")

    def test_settings_recovery(self):
        with TemporaryDirectory() as folder, patch("preferences.CONFIG", Path(folder) / "prefs"):
            preferences.CONFIG.write_text(json.dumps({"site_styles": {
                "https://mail.google.com/private": {"tone": "Formal"},
                "broken domain": {"tone": "Personal"}, "messages.google.com": 0}}))
            rules = preferences.load()["site_styles"]
            self.assertEqual(list(rules), ["mail.google.com"])
            self.assertEqual(rules["mail.google.com"]["tone"], "Formal")
            preferences.save({"site_styles": ["wrong"]})
            self.assertEqual(preferences.load()["site_styles"], {})

    def test_unavailable_browser(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("site", 0.65)):
            self.assertEqual(websites.lookup(72), "")
        self.assertEqual(websites.browser_pid({"appId": "other.desktop", "pid": 72}), 0)
        self.assertEqual(websites.browser_pid({"appId": "google-chrome.desktop"}), 0)
