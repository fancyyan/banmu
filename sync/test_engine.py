"""No real files, media, accounts or sockets."""
import io
from pathlib import Path
import unittest
from unittest.mock import patch

from engine import Engine, Sample


class TV:
    def __init__(self):
        self.calls = []
        self.s = dict(playing=False, pos=0, end=0, loaded=False, label="")

    def __call__(self, cmd):
        self.calls.append(cmd)
        if isinstance(cmd, bytes):
            self.s.update(playing=False, pos=0, end=105500, loaded=True, label="局域网 SRT")
        elif cmd == "play":
            if self.s["pos"] >= self.s["end"]:
                raise AssertionError("Clock.play would wrap back to zero")
            self.s["playing"] = True
        elif cmd == "pause":
            self.s["playing"] = False
        elif cmd.startswith("seek:"):
            target = int(cmd.split(":")[1])
            assert 0 <= target <= self.s["end"]
            self.s["pos"] = target
            if target == self.s["end"]:
                self.s["playing"] = False
        elif cmd != "status":
            raise AssertionError(cmd)
        return self.s.copy()

    def actions(self):
        out = [c for c in self.calls if c != "status"]
        self.calls.clear()
        return out


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tv = TV()
        self.e = Engine(self.tv)
        self.path = Path("a.srt")
        self.now = 0
        clock = patch("engine.monotonic", side_effect=lambda: self.now)
        files = patch.object(Path, "open", autospec=True,
                             side_effect=lambda path, mode: io.BytesIO(path.name.encode()))
        clock.start()
        files.start()
        self.addCleanup(clock.stop)
        self.addCleanup(files.stop)

    def tick(self, position, state="Playing", title="example", path=None):
        message = self.e.tick(Sample("app", title, state, position, 120), path or self.path)
        self.assertNotIn(title, message)
        return self.tv.actions()

    def test_follow(self):
        self.assertEqual(self.tick(5), [b"a.srt", "seek:5000", "play"])
        self.tv.s["pos"] = 5600
        self.assertEqual(self.tick(6), [])
        self.assertEqual(self.tick(27), ["seek:27000"])
        self.assertEqual(self.tick(26), ["seek:26000"])
        self.assertEqual(self.tick(28, "Paused"), ["pause", "seek:28000"])
        self.assertEqual(self.tick(28, "Paused"), [])
        self.assertEqual(self.tick(35, "Paused"), ["seek:35000"])
        self.assertEqual(self.tick(35), ["play"])
        self.e.close()
        self.e.close()
        self.assertEqual(self.tv.actions(), ["pause"])

    def test_change_track_and_title(self):
        self.tick(10)
        self.assertEqual(self.e.adjust(250), 250)
        self.assertEqual(self.tick(11), ["seek:11250"])
        self.assertEqual(self.tick(11, title="other"), ["pause", "seek:11000", "play"])
        self.assertEqual(self.tick(2, path=Path("b.srt")),
                         ["pause", b"b.srt", "seek:2000", "play"])
        self.e.tick(Sample("app", "unknown", "Playing", 5), None)
        self.assertEqual(self.tv.actions(), ["pause"])

    def test_missing_observation(self):
        self.assertEqual(self.tick(None), [])
        self.tick(0)
        self.e.tick(None, None)
        self.assertEqual(self.tv.actions(), ["pause"])
        for state in ["Idle", "Loading", "Stopped", "Seeking"]:
            self.assertEqual(self.tick(12, state), [])
        self.assertEqual(self.tick(2), ["seek:2000", "play"])
        self.assertEqual(self.tick(None), ["pause"])
        self.assertEqual(self.tick(-1), [])

    def test_stalled_position(self):
        self.tick(4)
        self.now = 1
        self.assertEqual(self.tick(4), [])
        self.now = 4
        self.assertEqual(self.tick(4), ["pause"])
        self.now = 8
        self.assertEqual(self.tick(4), [])
        self.assertEqual(self.tick(5), ["seek:5000", "play"])

    def test_end_and_rewind(self):
        self.tick(104)
        self.tv.s.update(pos=105500, playing=False)
        self.assertEqual(self.tick(105), [])
        self.assertEqual(self.tick(106), [])
        self.assertEqual(self.tick(20), ["seek:20000", "play"])
        self.assertEqual(self.tick(110), ["pause", "seek:105500"])
        self.assertEqual(self.tick(111), [])
        self.tick(None, "Idle")
        self.assertEqual(self.tick(0), ["seek:0", "play"])

    def test_negative_delay(self):
        self.e.adjust(-1500)
        self.assertEqual(self.tick(0), [b"a.srt"])
        self.assertEqual(self.tick(2), ["seek:500", "play"])

    def test_do_not_stop_another_player(self):
        self.tv.s.update(loaded=True, end=100, playing=True)
        self.assertEqual(self.tick(5), [])
        self.e.close()
        self.assertEqual(self.tv.actions(), [])
        self.tv.s["playing"] = False
        self.tick(5)
        self.tv.s["label"] = "本地 SRT"
        self.e.close()
        self.assertEqual(self.tv.actions(), [])

    def test_retry_after_remote_failure(self):
        self.tick(9)
        with patch.object(self.e, "remote", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                self.e.tick(None, None)
        self.e.close()
        self.assertEqual(self.tv.actions(), ["pause"])


if __name__ == "__main__":
    unittest.main()
