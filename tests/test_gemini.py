import base64
import json
import unittest
from unittest.mock import patch

import engine
import gemini


def response(**data):
    return json.dumps({"status": "completed", "steps": [
        {"type": "thought", "content": [{"type": "text", "text": "ignore"}]},
        {"type": "model_output", "content": [{"type": "text", "text": json.dumps(data)}]}
    ]}).encode()


class GeminiTests(unittest.TestCase):
    def setUp(self):
        http = patch("gemini.HTTPSConnection")
        keys = patch("gemini.keyring", return_value="unit-test-key")
        self.http, self.keys = http.start(), keys.start()
        self.addCleanup(http.stop)
        self.addCleanup(keys.stop)
        self.conn = self.http.return_value
        self.reply = self.conn.getresponse.return_value
        self.reply.status = 200
        self.reply.read.return_value = response(transcript="um, Thursday no Friday", final_text="Friday.")
        self.audio = engine.wav_bytes(bytes(16000))

    def test_direct_audio(self):
        with patch("engine.run", side_effect=AssertionError("Local model used")):
            result = engine.process(self.audio, "quick", words="Cadence", provider="gemini")
        self.assertEqual(result, ("Friday.", "um, Thursday no Friday", None))
        self.http.assert_called_once_with("generativelanguage.googleapis.com", timeout=40)
        method, path, raw, headers = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1beta/interactions"))
        self.assertEqual(headers["x-goog-api-key"], "unit-test-key")
        self.assertNotIn(b"unit-test-key", raw)
        body = json.loads(raw)
        self.assertIs(body["store"], False)
        self.assertIn("Cadence", body["input"][0]["text"])
        self.assertEqual(body["input"][1]["mime_type"], "audio/wav")
        self.assertEqual(base64.b64decode(body["input"][1]["data"]), self.audio)
        self.conn.close.assert_called_once()

    def test_no_cloud_by_default(self):
        with patch("engine.run", return_value="Hello"):
            self.assertEqual(engine.process(self.audio, "dictate", clean=False)[0], "Hello")
        self.http.assert_not_called()
        self.keys.assert_not_called()

    def test_voice_edit_keeps_draft_local(self):
        self.reply.read.return_value = response(transcript="Change the day to Friday")
        with patch("engine.revise", return_value="Private Friday") as edit:
            engine.process(self.audio, "edit", draft="Private Monday", provider="gemini")
        edit.assert_called_once_with("Private Monday", "Change the day to Friday", "")
        self.assertNotIn(b"Private Monday", self.conn.request.call_args.args[2])

    def test_no_cleanup(self):
        self.reply.read.return_value = response(transcript="well um yes")
        text, raw, warning = engine.process(self.audio, "dictate", provider="gemini", clean=False)
        self.assertEqual((text, raw, warning), ("well um yes", "well um yes", None))

    def test_missing_key(self):
        self.keys.side_effect = gemini.GeminiError("Key missing.")
        with patch("engine.transcribe", return_value="offline"):
            text, _, warning = engine.process(self.audio, "quick", provider="gemini", clean=False)
        self.assertEqual(text, "offline")
        self.assertIn("Key missing", warning)
        self.http.assert_not_called()

    def test_http_error_never_retries_or_exposes_response(self):
        for code in (301, 400, 401, 403, 429, 500):
            with self.subTest(status=code):
                self.conn.reset_mock()
                self.reply.status = code
                with patch("engine.transcribe", return_value="offline"):
                    text, _, warning = engine.process(self.audio, "quick", provider="gemini", clean=False)
                self.assertEqual(text, "offline")
                self.assertNotIn("unit-test-key", warning)
                self.assertIn("on device", warning)
                self.conn.request.assert_called_once()
                self.reply.read.assert_not_called()

    def test_timeout_and_malformed_responses(self):
        self.conn.request.side_effect = TimeoutError("private")
        with self.assertRaisesRegex(gemini.GeminiError, "reach Gemini"):
            gemini.dictate(self.audio, "en", True, "")
        self.conn.request.side_effect = None
        for body in (b"bad", b'{"status":"incomplete"}', b'{"status":"completed","steps":[]}',
                     response(transcript="only"), response(transcript="hello", final_text="\x00")):
            self.reply.read.return_value = body
            with self.assertRaises(gemini.GeminiError):
                gemini.dictate(self.audio, "en", True, "")

    def test_no_speech_does_not_insert(self):
        self.reply.read.return_value = response(transcript="", final_text="")
        with self.assertRaisesRegex(engine.EngineError, "No speech"):
            engine.process(self.audio, "quick", provider="gemini")
