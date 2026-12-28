"""Loopback Live API, no credentials, Google requests or microphones."""
import base64
import json
import sys
import tempfile
from pathlib import Path
from threading import Event, Thread
import time
import unittest
from unittest.mock import Mock, patch

import engine
import gemini_live as live

sys.path.append(str(live.RUNTIME / "usr/lib/python3/dist-packages"))
from websockets.sync.client import connect
from websockets.sync.server import serve
from websockets.exceptions import ConnectionClosed

PROJECT = "cadence-test"
PREFS = dict(provider="live", live_project=PROJECT, clean=True, auto=False, words="Ada, Cadence")


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.audio_received = Event()
        self.closed = Event()
        self.prefs = self.enterContext(patch("preferences.load", return_value=PREFS))
        self.enterContext(patch("gemini_live.token", return_value="fake-token"))
        self.server = self.enterContext(serve(self.handle, "127.0.0.1", 0))
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.open = self.enterContext(patch("websockets.sync.client.connect", side_effect=self.redirect))

    def redirect(self, url, **options):
        self.url = url
        return connect(f"ws://127.0.0.1:{self.server.socket.getsockname()[1]}", proxy=None, **options)

    def handle(self, socket):
        self.headers = socket.request.headers
        try:
            first = json.loads(socket.recv(timeout=3))
            self.events.append(first)
            socket.send('{"setupComplete":{}}')
            for message in socket:
                data = json.loads(message)["realtimeInput"]
                self.events.append(data)
                if "audio" in data and not self.audio_received.is_set():
                    socket.send(b'{"serverContent":{"interimInputTranscription":{"text":"Friday?"}}}')
                    self.audio_received.set()
                if "activityEnd" in data:
                    if first["setup"]["inputAudioTranscription"]["mode"] == "SMART":
                        socket.send('{"serverContent":{"inputTranscription":{"text":"Friday."}}}')
                    else:
                        socket.send('{"serverContent":{"inputTranscription":{"text":"Change red"}}}')
                        socket.send('{"serverContent":{"inputTranscription":{"text":" to blue."},"turnComplete":true}}')
        except ConnectionClosed:
            pass
        finally:
            self.closed.set()

    def test_verification_uses_oauth_without_audio(self):
        live.verify(PROJECT, "eu")
        self.assertTrue(self.closed.wait(2))
        self.assertEqual(len(self.events), 1)
        self.assertIn("/locations/eu/", self.events[0]["setup"]["model"])
        self.assertNotIn("customVocabulary", self.events[0]["setup"]["inputAudioTranscription"])
        self.assertEqual(self.headers["Authorization"], "Bearer fake-token")
        self.assertEqual(self.headers["x-goog-user-project"], PROJECT)
        self.assertNotIn("x-goog-api-key", self.headers)
        self.assertEqual(self.url, "wss://aiplatform.eu.rep.googleapis.com/ws/google.cloud.aiplatform.v1.LlmBidiService/BidiGenerateContent")

    def test_live_interim_and_final(self):
        stream = live.LiveSession(PREFS, False)
        self.addCleanup(stream.cancel)
        pcm = bytes(range(256)) * 82
        stream.feed(pcm[:16000])
        self.assertTrue(self.audio_received.wait(3))
        deadline = time.monotonic() + 2
        while not stream.preview and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(stream.preview, "Friday?")
        self.assertFalse(stream.result.done())
        stream.feed(pcm, final=True)
        self.assertEqual(stream.result.result(3), "Friday.")
        config = self.events[0]["setup"]
        self.assertEqual(config["inputAudioTranscription"], dict(
            languageCodes=["en-US"], customVocabulary=["Ada", "Cadence"], mode="SMART"))
        self.assertTrue(config["realtimeInputConfig"]["automaticActivityDetection"]["disabled"])
        self.assertEqual(self.events[1], {"activityStart": {}})
        self.assertEqual(self.events[-1], {"activityEnd": {}})
        actual = b"".join(base64.b64decode(item["audio"]["data"]) for item in self.events[2:-1])
        self.assertEqual(actual, pcm)

    def test_edit_uses_verbatim_and_keeps_draft_local(self):
        stream = live.LiveSession(dict(PREFS, auto=True, context={"text": "A red bag."}), True)
        stream.feed(bytes(17000), final=True)
        self.assertEqual(stream.result.result(3), "Change red to blue.")
        text, _, _ = engine.process(b"", "edit", "A red bag.", provider="live", prepared=stream)
        self.assertEqual(text, "A blue bag.")
        config = self.events[0]["setup"]["inputAudioTranscription"]
        self.assertEqual(config["mode"], "VERBATIM")
        self.assertEqual(config["languageCodes"], [])
        self.assertNotIn("A red bag", json.dumps(self.events))

    def test_cancel_before_minimum(self):
        stream = live.LiveSession(PREFS, False)
        stream.feed(bytes(15998))
        stream.cancel()
        with self.assertRaises(live.LiveError):
            stream.result.result(3)
        self.assertFalse(self.audio_received.is_set())

    def test_provider_change_stops_stream(self):
        stream = live.LiveSession(PREFS, False)
        stream.feed(bytes(16000))
        self.assertTrue(self.audio_received.wait(3))
        self.prefs.return_value = {"provider": "local"}
        stream.feed(bytes(20000), final=True)
        with self.assertRaises(live.LiveError):
            stream.result.result(3)
        self.assertTrue(self.closed.wait(2))
        self.assertNotIn({"activityEnd": {}}, self.events)

    def test_handshake_failure_falls_back_without_other_cloud(self):
        self.open.side_effect = OSError("secret in network failure")
        stream = live.LiveSession(PREFS, False)
        with patch("engine.transcribe", return_value="Local"), patch("gemini.dictate") as api:
            text, _, warning = engine.process(b"", "quick", provider="live", prepared=stream, clean=False)
        self.assertEqual(text, "Local")
        self.assertNotIn("secret", warning)
        self.open.assert_called_once()
        api.assert_not_called()

    def test_invalid_config_never_connects(self):
        for project, region in [("bad/project", "us"), (PROJECT, "other")]:
            with self.assertRaises(live.LiveError):
                live.verify(project, region)
        self.open.assert_not_called()


class IdentityTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("gemini_live.PROFILE", Path(folder)))
        self.enterContext(patch("gemini_live.ADC", Path(folder) / "adc"))
        self.enterContext(patch("gemini_live._cached", None))
        live.ADC.touch()

    def test_sleep_and_transient_refresh_failure(self):
        with patch("gemini_live.gcloud", side_effect=[
                "old", live._RefreshUnavailable(), "new"]) as cli, patch("time.sleep"), \
                patch("time.time", return_value=123) as clock:
            self.assertEqual(live.token(), "old")
            clock.return_value += 3600
            self.assertEqual(live.token(), "new")
            self.assertEqual(cli.call_count, 3)
            self.assertTrue(all(call.args == ("print-access-token",) for call in cli.call_args_list))

    def test_revoked_grant_asks_once_without_cli_details(self):
        with patch("gemini_live.subprocess.Popen") as start:
            proc = start.return_value.__enter__.return_value
            proc.returncode = 1
            proc.communicate.return_value = b"", b"invalid_grant: private account"
            with self.assertRaises(live.LiveError) as error:
                live.token()
            self.assertEqual(str(error.exception), live.RECONNECT)
            start.assert_called_once()

    def test_auth_rejection_refreshes_only_before_audio(self):
        from contextlib import nullcontext
        from websockets.exceptions import InvalidStatus
        for failure in ("http", "setup", "stream", "forbidden", "twice"):
            live._clear_token()
            ws = Mock()
            denied = '{"error":{"code":401}}'
            ready = '{"setupComplete":{}}'
            ws.recv.side_effect = {"setup": [denied, ready], "twice": [denied, denied],
                                   "stream": [ready, denied], "http": [ready],
                                   "forbidden": ['{"error":{"code":403}}']}[failure]
            attempts = [nullcontext(ws), nullcontext(ws)]
            if failure == "http":
                attempts[0] = InvalidStatus(Mock(status_code=401))
            with self.subTest(failure=failure), patch("gemini_live.gcloud", side_effect=["first", "second"]) as cli, \
                    patch("websockets.sync.client.connect", side_effect=attempts) as opened:
                if failure == "stream":
                    with self.assertRaises(live.LiveError), live.ready_socket(PROJECT, "us", {}) as sock:
                        live.receive(sock, 1)
                elif failure in ("forbidden", "twice"):
                    with self.assertRaises(live.LiveError):
                        live.verify(PROJECT, "us")
                else:
                    live.verify(PROJECT, "us")
                count = 1 if failure in ("stream", "forbidden") else 2
                self.assertEqual(cli.call_count, count)
                self.assertEqual(opened.call_count, count)
                if count == 2:
                    self.assertEqual(opened.call_args.kwargs["additional_headers"]["Authorization"], "Bearer second")

    def test_cache_requires_cadence_profile(self):
        live.ADC.unlink()
        with patch("gemini_live.gcloud", return_value="test") as cli:
            with self.assertRaises(live.LiveError):
                live.token()
            live.ADC.touch()
            self.assertEqual(live.token(), "test")
            self.assertEqual(live.token(), "test")
            cli.assert_called_once_with("print-access-token")
            live.ADC.unlink()
            with self.assertRaises(live.LiveError):
                live.token()

    def test_expiring_token_refreshes_in_background(self):
        done = Event()

        def fake_gcloud(action):
            if done.is_set():
                return "fresh"
            if fake_gcloud.calls == 0:
                fake_gcloud.calls += 1
                return "initial"
            done.set()
            return "fresh"

        fake_gcloud.calls = 0
        with patch("gemini_live.gcloud", side_effect=fake_gcloud) as cli, \
                patch("time.time", return_value=1000.0) as wall, \
                patch("time.monotonic", return_value=500.0) as mono:
            self.assertEqual(live.token(), "initial")
            # Advance into the 5-minute pre-refresh lead window.
            wall.return_value += live.TOKEN_TTL - live.TOKEN_REFRESH_LEAD + 10
            mono.return_value += live.TOKEN_TTL - live.TOKEN_REFRESH_LEAD + 10
            # Returns the still-valid token immediately while pre-refreshing.
            self.assertEqual(live.token(), "initial")
            self.assertTrue(done.wait(2))
            deadline = time.monotonic() + 2
            while live._refreshing and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(live.token(), "fresh")
            self.assertEqual(cli.call_count, 2)

    def test_clear_token_discards_stale_background_refresh(self):
        entered = Event()
        release = Event()

        def slow_gcloud(action):
            entered.set()
            release.wait(2)
            return "stale"

        with patch("gemini_live.gcloud", side_effect=slow_gcloud):
            live.prewarm_token()
            self.assertTrue(entered.wait(2))
            live._clear_token()
            release.set()
            deadline = time.monotonic() + 2
            while live._refreshing and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertIsNone(live._cached)
