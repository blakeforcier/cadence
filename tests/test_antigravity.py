"""No live CLI, credentials or network required."""
import base64
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import antigravity_acp as acp
import engine
import preferences


def response(number, **result):
    return {"id": number, "result": result}


def update(text, kind="agent_message_chunk", session="test"):
    return {"method": "session/update", "params": {"sessionId": session, "update": {
        "sessionUpdate": kind, "content": {"type": "text", "text": text}}}}


class AntigravityTests(unittest.TestCase):
    def setUp(self):
        self.audio = engine.wav_bytes(bytes(16000))
        self.login = self.enterContext(patch("antigravity_acp.check_login", return_value="/fake/agy"))
        self.spawn = self.enterContext(patch("asyncio.create_subprocess_exec"))
        self.proc = MagicMock()
        self.proc.communicate = AsyncMock()
        self.proc.stdin.drain = AsyncMock()
        self.spawn.return_value = self.proc
        self.api = self.enterContext(patch("gemini.dictate", side_effect=AssertionError("API used")))
        self.start = [
            response(1, agentCapabilities={"promptCapabilities": {"audio": True}}),
            response(2, sessionId="test", configOptions=[
                {"id": "mode", "currentValue": "default"},
                {"id": "model", "currentValue": "other", "options": [{"value": "gemini-helium"}]}]),
            response(3)]

    def replies(self, *events):
        self.proc.stdout.readline = AsyncMock(side_effect=[
            *(json.dumps(e).encode() + b"\n" for e in events), b""])

    def sent(self):
        return [json.loads(call.args[0]) for call in self.proc.stdin.write.call_args_list]

    def test_audio_and_streamed_transcript(self):
        self.replies(*self.start, update("ignored", "agent_thought_chunk"),
                     update("ignored", session="foreign"),
                     update('```json\n{"transcript":"um hello",'), update('"final_text":"Hello!"}\n```'),
                     response(4, stopReason="end_turn"))
        with patch.dict(os.environ, {"GEMINI_API_KEY": "dummy", "GOOGLE_API_KEY": "dummy"}):
            result = engine.process(self.audio, "quick", provider="antigravity", words="Cadence")
        self.assertEqual(result, ("Hello!", "um hello", None))
        self.assertNotIn("GEMINI_API_KEY", self.spawn.call_args.kwargs["env"])
        self.assertNotIn("GOOGLE_API_KEY", self.spawn.call_args.kwargs["env"])
        self.assertIn("--sandbox", self.spawn.call_args.args)
        messages = self.sent()
        self.assertEqual([m["method"] for m in messages],
                         ["initialize", "session/new", "session/set_config_option", "session/prompt"])
        self.assertEqual(messages[2]["params"]["value"], "gemini-helium")
        instruction, audio = messages[3]["params"]["prompt"]
        self.assertIn("Cadence", instruction["text"])
        self.assertEqual(audio["mimeType"], "audio/wav")
        self.assertEqual(base64.b64decode(audio["data"]), self.audio)
        self.proc.stdin.close.assert_called_once()
        self.assertFalse(Path(messages[1]["params"]["cwd"]).exists())

    def test_prepared_session_waits_for_release(self):
        self.replies(*self.start, update('{"transcript":"Hello"}'), response(4, stopReason="end_turn"))
        ready = threading.Event()
        prepare = acp.Session.prepare

        async def started(session, directory):
            await prepare(session, directory)
            ready.set()

        with patch.object(acp.Session, "prepare", started):
            session = engine.prepare("antigravity")
            self.assertTrue(ready.wait(3))
            self.assertNotIn("session/prompt", str(self.sent()))
            result = engine.process(self.audio, "quick", clean=False,
                                    provider="antigravity", prepared=session)
        self.assertEqual(result, ("Hello", "Hello", None))
        self.assertEqual(self.sent()[-1]["method"], "session/prompt")
        self.spawn.assert_called_once()

    def test_cancelled_warm_session_sends_no_prompt(self):
        self.replies(*self.start)
        started = threading.Event()
        self.proc.stdin.write.side_effect = lambda _: started.set()
        session = engine.prepare("antigravity")
        self.assertTrue(started.wait(3))
        session.cancel()
        self.assertIsNone(session._reply.result(timeout=3))
        self.assertNotIn("session/prompt", str(self.sent()))
        self.proc.stdin.close.assert_called_once()

    def test_unsupported_cli_never_receives_audio(self):
        self.replies(response(1, agentCapabilities={}))
        with self.assertRaisesRegex(acp.AntigravityError, "agy update"):
            acp.dictate(self.audio, "en", True, "")
        self.assertEqual(len(self.sent()), 1)

    def test_permission_rejected(self):
        self.replies(*self.start, {"id": 99, "method": "session/request_permission", "params": {}})
        with self.assertRaisesRegex(acp.AntigravityError, "tool request"):
            acp.dictate(self.audio, "en", True, "")
        self.assertEqual(self.sent()[-1]["result"]["outcome"]["outcome"], "cancelled")

    def test_voice_edit_draft_never_sent(self):
        self.replies(*self.start, update('{"transcript":"Shorten it"}'), response(4, stopReason="end_turn"))
        with patch("engine.revise", return_value="Done") as revise:
            engine.process(self.audio, "edit", "Private draft", provider="antigravity")
        revise.assert_called_once_with("Private draft", "Shorten it", "")
        self.assertNotIn("Private draft", str(self.sent()))

    def test_invalid_and_incomplete_replies_fall_back_locally(self):
        for events in [[], [update("private message"), response(4, stopReason="end_turn")],
                       [update('{"transcript":"partial"}'), response(4, stopReason="cancelled")],
                       [update("", "tool_call")], [{"id": 4, "error": {"code": 429}}]]:
            self.replies(*self.start, *events)
            with patch("engine.transcribe", return_value="Offline"):
                text, _, warning = engine.process(self.audio, "quick", provider="antigravity", clean=False)
            self.assertEqual(text, "Offline")
            self.assertIn("on device", warning)
            self.assertNotIn("private message", warning)

    def test_expired_login_cannot_launch_acp(self):
        self.login.side_effect = acp.AntigravityError(acp.LOGIN)
        with patch("engine.transcribe", return_value="Offline"):
            _, _, warning = engine.process(self.audio, "quick", clean=False, provider="antigravity")
        self.assertIn("agy login", warning)
        self.spawn.assert_not_called()

    def test_local_default_never_starts_cli(self):
        with patch("engine.transcribe", return_value="Offline"):
            engine.process(self.audio, "quick", clean=False)
        self.login.assert_not_called()
        self.spawn.assert_not_called()


class ConfigurationTests(unittest.TestCase):
    def test_legacy_preference_and_invalid_input(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                preferences, "CONFIG", Path(directory) / "settings.json"):
            for saved, expected in [({}, "local"), ({"gemini": True}, "gemini"),
                                    ({"gemini": "true"}, "local"),
                                    ({"gemini": True, "provider": "unknown"}, "local"),
                                    ({"provider": "antigravity"}, "antigravity")]:
                preferences.save(saved)
                self.assertEqual(preferences.load()["provider"], expected)
                self.assertNotIn("gemini", preferences.load())

    @patch("antigravity_acp.executable", return_value="/fake/agy")
    @patch("subprocess.run")
    def test_google_oauth_required(self, run, _executable):
        status = run.return_value
        status.returncode, status.stdout, status.stderr = 0, b"API key", b""
        with self.assertRaisesRegex(acp.AntigravityError, "agy login"):
            acp.check_login()
        status.stdout = b"Signed in (Google OAuth)"
        self.assertEqual(acp.check_login(), "/fake/agy")
        self.assertEqual(run.call_args.args[0], ["/fake/agy", "login", "--status"])
