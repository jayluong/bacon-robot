"""The self-hosted voice engine: cue filtering, WAV handling and the fallback order."""

import asyncio
import io
import os
import unittest
import wave
from unittest import mock

import httpx

from stackchan_mcp.tts import get_registry
from stackchan_mcp.tts.openai_speech import OpenAISpeechEngine, prepare, wav_to_device_pcm


def wav(rate=44100, seconds=0.1, channels=1):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(rate * seconds) * channels)
    return buf.getvalue()


class Cues(unittest.TestCase):
    def test_words_mode_keeps_listed_single_words_only(self):
        self.assertEqual(prepare("[Giggling] Hehe. [dramatic, then deadpan] Robot down.", "words"),
                         "[giggling] Hehe. Robot down.")

    def test_free_mode_passes_directions_as_written(self):
        self.assertEqual(prepare("[dramatic, then deadpan] Man down!", "free"), "[dramatic, then deadpan] Man down!")

    def test_strip_mode_removes_every_cue_and_emoji(self):
        self.assertEqual(prepare("🤩 [excited] Buckle up!", "strip"), "Buckle up!")

    def test_mood_emoji_becomes_a_cue_when_cues_are_allowed(self):
        self.assertEqual(prepare("🤩 Buckle up, big day.", "words"), "[excited] Buckle up, big day.")
        self.assertEqual(prepare("😢 [sighs] Oh well.", "words"), "[sighs] Oh well.")   # its own cue wins


class Audio(unittest.TestCase):
    def test_wav_is_resampled_to_16k_mono(self):
        pcm = wav_to_device_pcm(wav(44100, 0.5, channels=2))
        self.assertAlmostEqual(len(pcm) / 2 / 16000, 0.5, places=2)


class Fallback(unittest.TestCase):
    def setUp(self):
        env = {"STACKCHAN_SPEECH_URL": "http://gw.test", "STACKCHAN_SPEECH_KEY": "k",
               "STACKCHAN_SPEECH_VOICES": "tts-expressive,tts-default", "STACKCHAN_SPEECH_FIRST_AUDIO_S": "1"}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.seen = []

    def engine(self, answer):
        def handler(request):
            import json
            body = json.loads(request.content)
            self.seen.append((body["model"], body["input"], body["response_format"]))
            return answer(body["model"])
        return OpenAISpeechEngine(transport=httpx.MockTransport(handler))

    def test_expressive_answers_with_its_cue(self):
        e = self.engine(lambda m: httpx.Response(200, content=wav()))
        pcm = asyncio.run(e.synthesize("😎 [laughs] Back on my feet."))
        self.assertTrue(pcm)
        self.assertEqual(self.seen, [("tts-expressive", "[laughs] Back on my feet.", "wav")])

    def test_a_failing_voice_falls_to_the_next_without_cues(self):
        e = self.engine(lambda m: httpx.Response(503) if m == "tts-expressive" else httpx.Response(200, content=wav()))
        asyncio.run(e.synthesize("😎 [laughs] Back on my feet."))
        self.assertEqual([s[:2] for s in self.seen], [("tts-expressive", "[laughs] Back on my feet."),
                                                      ("tts-default", "Back on my feet.")])

    def test_a_timed_out_voice_is_skipped_for_the_next_lines(self):
        def answer(m):
            if m == "tts-expressive":
                raise httpx.ReadTimeout("slow")
            return httpx.Response(200, content=wav())
        e = self.engine(answer)
        asyncio.run(e.synthesize("One."))
        asyncio.run(e.synthesize("Two."))
        self.assertEqual([s[0] for s in self.seen], ["tts-expressive", "tts-default", "tts-default"])

    def test_a_gateway_engine_in_the_list_gets_plain_text(self):
        other = mock.AsyncMock(return_value=b"\x00\x00")
        fake = mock.Mock(name="cloud", synthesize=other)
        fake.name = "cloudvoice"
        get_registry()._engines["cloudvoice"] = fake
        self.addCleanup(get_registry()._engines.pop, "cloudvoice")
        os.environ["STACKCHAN_SPEECH_VOICES"] = "tts-expressive,cloudvoice"
        e = self.engine(lambda m: httpx.Response(500))
        asyncio.run(e.synthesize("🤩 [excited] Hi!", speaker_name="owner"))
        other.assert_awaited_once_with("Hi!", speaker_name="owner")

    def test_nothing_answers(self):
        e = self.engine(lambda m: httpx.Response(500))
        with self.assertRaises(RuntimeError):
            asyncio.run(e.synthesize("Hello."))


if __name__ == "__main__":
    unittest.main()
