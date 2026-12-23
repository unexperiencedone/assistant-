"""Talking over Nova: what counts as an interruption, and what happens after one.

The failure that matters most is Nova cutting itself off for nothing, so the false-alarm
path (carry on from the sentence that was cut, and don't be cut again) is tested as
closely as the interruption itself.
"""

import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from assistant.audio import tts
from assistant.audio.microphone import MicrophoneListener
from assistant.audio.vad import FRAME, SpeechRun
from assistant import host  # noqa: F401  (makes this system's package importable)
from nova_linux.audio import _PipeStream

SILENT = b"\0" * (FRAME * 2)


class TestWhatCountsAsSpeech(unittest.TestCase):
    def test_a_quarter_second_of_speech_interrupts(self):
        run = SpeechRun(needed_ms=250)
        heard = [run.hear(0.9, 500.0) for _ in range(8)]
        self.assertEqual(heard, [False] * 7 + [True])

    def test_a_click_does_not(self):
        run = SpeechRun(needed_ms=250)
        self.assertFalse(any(run.hear(0.9, 500.0) for _ in range(3)))
        self.assertFalse(any(run.hear(0.1, 500.0) for _ in range(3)))
        self.assertEqual(run.run, 0)

    def test_a_gap_between_syllables_does_not_start_over(self):
        run = SpeechRun(needed_ms=250)
        for _ in range(6):
            run.hear(0.9, 500.0)
        run.hear(0.2, 500.0)                       # one quiet frame mid-word
        self.assertTrue(any(run.hear(0.9, 500.0) for _ in range(4)))

    def test_speech_too_faint_to_be_at_the_laptop_is_ignored(self):
        run = SpeechRun(needed_ms=250)
        self.assertFalse(any(run.hear(0.95, 20.0) for _ in range(30)))


class TestCarryingOn(unittest.TestCase):
    TEXT = "The build passed. Two tests were skipped. I pushed the branch."

    def test_nothing_spoken_yet_means_the_whole_line(self):
        self.assertEqual(tts.unsaid_part(self.TEXT, 0), self.TEXT)

    def test_it_restarts_at_the_sentence_it_was_cut_in(self):
        self.assertEqual(tts.unsaid_part(self.TEXT, 2.0), "Two tests were skipped. I pushed the branch.")

    def test_cut_at_the_very_end_leaves_nothing(self):
        self.assertEqual(tts.unsaid_part(self.TEXT, 60), "")


class _SlowSpeaker(tts.Speaker):
    """Speaks by waiting, so a line can be interrupted mid-way."""

    def __init__(self):
        self.spoken = []
        super().__init__(SimpleNamespace(), mock.Mock())

    def _open(self):
        pass

    def _speak(self, text):
        self.spoken.append(text)
        self._interrupt.wait(5)

    def _record(self, checked):
        pass


class TestTheSpeaker(unittest.TestCase):
    def test_interrupt_then_resume_says_the_rest(self):
        speaker = _SlowSpeaker()
        speaker._queue.put(("First sentence here. Second sentence here.", None))
        speaker._queue.put(("A queued line.", None))
        deadline = time.time() + 2
        while not speaker.spoken and time.time() < deadline:
            time.sleep(0.01)
        unsaid = speaker.interrupt()
        self.assertEqual([entry[0] for entry in unsaid],
                         ["First sentence here. Second sentence here.", "A queued line."])
        speaker.wait_idle(2)
        self.assertFalse(speaker.is_busy)
        self.assertTrue(speaker.resume())
        deadline = time.time() + 2
        while len(speaker.spoken) < 2 and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(speaker.spoken[1], "First sentence here. Second sentence here.")
        self.assertFalse(speaker.resume())          # nothing is carried on twice
        speaker.stop()


class TestTheStream(unittest.TestCase):
    def test_audio_handed_back_is_read_first(self):
        stream = _PipeStream(mock.Mock(stdout=None), 2)
        stream.unread(b"abcdef")
        self.assertEqual(stream.read(2), b"abcd")
        self.assertEqual(stream.discard(), 2)


class _Monitor:
    def __init__(self):
        self.closed = False

    def discard(self):
        return 0

    def read(self, _frames):
        return SILENT

    def close(self):
        self.closed = True


def _listener(probabilities, busy_after_interrupt=0):
    mic = MicrophoneListener.__new__(MicrophoneListener)
    mic.settings = SimpleNamespace(barge_in=True, barge_in_ms=250)
    mic.bus = mock.Mock()
    mic.muted = threading.Event()
    mic._stop = threading.Event()
    mic._barge_off = False
    mic._monitor = _Monitor()
    mic._vad = mock.Mock()
    mic._vad.probability.side_effect = probabilities
    state = {"busy": True, "left": busy_after_interrupt}

    class _Speaker:
        @property
        def is_busy(self):
            if state["busy"] is False and state["left"] > 0:
                state["left"] -= 1
                return True
            return state["busy"]

        def interrupt(self):
            state["busy"] = False
            return []

        resume = mock.Mock(return_value=True)

    mic.speaker = _Speaker()
    return mic, state


class TestWatchingWhileNovaTalks(unittest.TestCase):
    def test_speech_cuts_nova_off_and_keeps_the_words(self):
        mic, state = _listener([0.9] * 20, busy_after_interrupt=2)
        with mock.patch("assistant.audio.vad.rms", return_value=500.0):
            audio = mic._watch_for_interruption()
        self.assertFalse(state["busy"])
        self.assertEqual(len(audio), (8 + 2) * len(SILENT))   # the run, plus what came while Nova went quiet

    def test_nova_finishing_is_not_an_interruption(self):
        mic, state = _listener([0.0] * 5)
        calls = {"n": 0}

        def probability(_frame):
            calls["n"] += 1
            if calls["n"] == 3:
                state["busy"] = False
            return 0.0

        mic._vad.probability.side_effect = probability
        with mock.patch("assistant.audio.vad.rms", return_value=500.0):
            self.assertIsNone(mic._watch_for_interruption())

    def test_a_reply_already_interrupted_for_nothing_runs_to_its_end(self):
        mic, _state = _listener([0.9] * 20)
        mic._false_alarm("not your voice")
        mic.speaker.resume.assert_called_once()
        self.assertTrue(mic._barge_off)
        self.assertIsNone(mic._watch_for_interruption())

    def test_a_broken_stream_turns_barge_in_off_rather_than_the_microphone(self):
        mic, _state = _listener([0.9] * 20)
        monitor = mic._monitor
        monitor.read = mock.Mock(side_effect=OSError("pw-record stalled"))
        self.assertIsNone(mic._watch_for_interruption())
        self.assertTrue(monitor.closed)
        self.assertIsNone(mic._monitor)


if __name__ == "__main__":
    unittest.main()


class TestBeingToldToStop(unittest.TestCase):
    """The first live try: "Ok, stop now!" scored 0.28 and Nova started talking again."""

    def test_the_ways_people_say_stop(self):
        from assistant.intents import match_intent

        for said in ("stop", "Ok, stop now!", "okay stop", "Nova, stop", "stop talking", "that's enough", "bas", "hold on"):
            intent = match_intent(said)
            self.assertIsNotNone(intent, said)
            self.assertEqual(intent.name, "stop_speaking", said)
        for said in ("stop the music", "stop the task", "stop recording"):
            intent = match_intent(said)
            self.assertFalse(intent is not None and intent.name == "stop_speaking", said)

    def test_stop_from_an_unrecognised_voice_still_silences_nova(self):
        mic, _state = _listener([])
        mic.speaker.stop = mock.Mock()
        mic._false_alarm("not your voice (0.28 < 0.40)", "Ok, stop now!")
        mic.speaker.stop.assert_called_once()
        mic.speaker.resume.assert_not_called()
        self.assertFalse(mic._barge_off)

    def test_anything_else_from_an_unrecognised_voice_does_not(self):
        mic, _state = _listener([])
        mic.speaker.stop = mock.Mock()
        mic.speaker.resume.reset_mock()
        mic._false_alarm("not your voice (0.28 < 0.40)", "open the bank website")
        mic.speaker.stop.assert_not_called()
        mic.speaker.resume.assert_called_once()


class TestLearningTheVoiceAgain(unittest.TestCase):
    def test_said_as_a_statement_it_is_still_the_command(self):
        from assistant.intents import match_intent

        for said in ("learn my voice", "Okay, now I'll re-learn my voice", "relearn my voice",
                     "update my voice"):
            intent = match_intent(said)
            self.assertIsNotNone(intent, said)
            self.assertEqual(intent.name, "voice_enrol", said)
