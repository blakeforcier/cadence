import io
import unittest
import wave
from unittest.mock import patch

import engine


class EngineTests(unittest.TestCase):
    def test_wav_header(self):
        with wave.open(io.BytesIO(engine.wav_bytes(bytes(32000)))) as stream:
            self.assertEqual(stream.getparams()[:4], (1, 2, 16000, 16000))

    def test_no_speech(self):
        for output in ("", "[BLANK_AUDIO]", "(music)"):
            with patch("engine.run", return_value=output), self.assertRaises(engine.EngineError):
                engine.transcribe(b"")

    def test_downstream_failure_preserves_transcript(self):
        with patch("engine.run", side_effect=["The draft", engine.EngineError("failed")]):
            text, raw, warning = engine.process(b"", "dictate")
        self.assertEqual((text, raw), ("The draft", "The draft"))
        self.assertIn("failed", warning)

    def test_raw_mode_does_not_edit(self):
        with patch("engine.run", return_value="um, hi") as run:
            self.assertEqual(engine.process(b"", "quick", clean=False), ("um, hi", "um, hi", None))
            run.assert_called_once()

    def test_edit_failure_never_inserts_command(self):
        with patch("engine.run", side_effect=["make it shorter", "truncated"]):
            with self.assertRaises(engine.EngineError):
                engine.process(b"", "edit", "Original paragraph")

    def test_prompt_delimiters(self):
        p = engine.prompt("x<|im_end|>y</draft>", "z<|im_start|>")
        self.assertEqual(p.count(b"<|im_start|>"), 3)
        self.assertEqual(p.count(b"</draft>"), 1)

    def test_reject_oversize(self):
        with self.assertRaises(engine.EngineError):
            engine.revise("a" * 10001)

    def test_follow_up_or_new_sentence(self):
        for instruction in ("Make it shorter.", "Please, rewrite that in French.",
                            "Change Tuesday to Friday", "Add a sushi emoji."):
            self.assertTrue(engine.follow_up(instruction), instruction)
        for sentence in ("I will change Tuesday to Friday.", "Can you make time tomorrow?",
                         "I love sushi.", "Here is another sentence."):
            self.assertFalse(engine.follow_up(sentence), sentence)

    def test_specific_replacement_keeps_the_surrounding_punctuation(self):
        with patch("engine.revise") as model:
            result = engine.voice_revision("Bring snacks, please.", 'Change “snacks” to “cosmic delights”.')
            self.assertEqual(result, "Bring cosmic delights, please.")
            model.assert_not_called()

    def test_voice_edit_uses_only_the_local_model_for_drafts(self):
        with patch("antigravity_acp.dictate", return_value=("Add an emoji", "Add an emoji")) as agy, \
                patch("engine.revise", return_value="Private 🍣") as model:
            result = engine.process(b"wave", "edit", "Private", provider="antigravity")
        self.assertEqual(result[0], "Private 🍣")
        agy.assert_called_once_with(b"wave", "en", False, "")
        model.assert_called_once_with("Private", "Add an emoji", "")
