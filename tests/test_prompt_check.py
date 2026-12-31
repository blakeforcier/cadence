"""Linux-only tests for the local Unreal Assistant focus channel."""
import os
import socket
import sys
import threading
import unittest

from prompt_check import assistant


@unittest.skipUnless(sys.platform == "linux", "Linux abstract sockets")
class AssistantFocusTests(unittest.TestCase):
    def probe(self, reply, pid=None):
        pid = os.getpid() if pid is None else pid
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as server:
            server.bind(f"\0cadence-assistant-{pid}")
            server.listen(1)
            server.settimeout(1)

            def respond():
                with server.accept()[0] as client:
                    if reply:
                        client.sendall(reply)

            worker = threading.Thread(target=respond)
            worker.start()
            try:
                return assistant(pid)
            finally:
                worker.join(1)

    def test_accepts_only_a_complete_focus_token(self):
        token = b"1234ABCD" * 4
        self.assertEqual(self.probe(token), [os.getpid(), token.decode()])
        for invalid in (b"", b"x" * 32, token + b"0", token[:-1]):
            self.assertIsNone(self.probe(invalid))

    def test_wrong_process_and_unloaded_plugin(self):
        self.assertIsNone(self.probe(b"", 0))
        self.assertEqual(assistant(os.getpid()), "unavailable")
