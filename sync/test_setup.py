"""Offline tests. All installation paths, devices and launchctl are simulated."""
import contextlib
import io
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import manage
import settings as cfg


class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "Mac Test"
        overrides = mock.patch.multiple(cfg, STATE=root, ISOLATED=True,
            RUNTIME=root/"runtime", VENV=root/"venv", CONFIG=root/"config.json",
            LIB=root/"字幕库", LOCK=root/".running", PLIST=root/"launch"/"test.plist")
        overrides.start()
        self.addCleanup(overrides.stop)
        output = contextlib.redirect_stdout(io.StringIO())
        self.log = output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        cfg.prepare()
        self.data = dict(tv="10.1.2.3", apple="10.1.2.4", name="测试设备", fingerprint="ab"*32)

    def test_config(self):
        cfg.save(dict(self.data, pin="12345678", secret="ignored"))
        self.assertEqual(cfg.load(), self.data)
        self.assertNotIn("ignored", cfg.CONFIG.read_text())
        self.assertEqual(cfg.CONFIG.stat().st_mode & 0o777, 0o600)
        for change in (dict(tv="127.0.0.1"), dict(apple="203.0.113.1"), dict(tv=""),
                       dict(name="\n"), dict(apple=self.data["tv"]), dict(fingerprint="ab")):
            with self.assertRaises(cfg.SetupError):
                cfg.save(dict(self.data, **change))
        self.assertEqual(cfg.load(), self.data)

    def test_confirm_before_pin(self):
        fake = mock.Mock()
        fp, tv = self.data["fingerprint"], self.data["tv"]
        fake.fingerprint.return_value = fp
        identity = {"fingerprint": fp, "paired": False}
        fake.House.return_value.req.return_value = identity
        with mock.patch.dict(sys.modules, house=fake), mock.patch.object(manage, "getpass", return_value="12345678") as pin:
            with mock.patch("builtins.input", return_value=""), self.assertRaises(cfg.SetupError):
                manage.authorize(tv, None)
            pin.assert_not_called()
            fake.enroll.assert_not_called()
            with mock.patch("builtins.input", return_value=fp[-8:].upper()):
                self.assertEqual(manage.authorize(tv, None), fp)
            fake.enroll.assert_called_once_with(tv, fp, "12345678")
            self.assertNotIn("12345678", self.log.getvalue())
            self.assertEqual(manage.display_fingerprint(fp).splitlines(), [" ".join([fp[:8]]*4)]*2)
            identity["paired"] = True
            with self.assertRaises(cfg.SetupError):
                manage.authorize(tv, "cd"*32)
            self.assertEqual(manage.authorize(tv, fp), fp)
            fake.enroll.assert_called_with(tv, fp, None)
            # The TV may have accepted pairing just before a lost response.
            with mock.patch("builtins.input", return_value=fp[-8:]):
                self.assertEqual(manage.authorize(tv, None), fp)
            fake.enroll.assert_called_with(tv, fp, None)
            pin.assert_called_once()

    def test_setup_retry_and_launch(self):
        fake = mock.Mock(pair=mock.AsyncMock(side_effect=[cfg.SetupError(), None]))
        data = self.data
        fields = [data["tv"], data["apple"], data["name"], "", "", ""]
        with mock.patch.dict(sys.modules, pair_apple=fake), mock.patch("builtins.input", side_effect=fields), \
             mock.patch.object(manage, "authorize", return_value=data["fingerprint"]) as authorize, \
             mock.patch.object(manage, "launch", side_effect=[False, False, True, True, True]) as launch:
            with self.assertRaises(cfg.SetupError):
                manage.setup()
            launch.assert_not_called()
            self.assertEqual(cfg.load(), data)
            manage.setup()
            authorize.assert_called_with(data["tv"], data["fingerprint"])
            fake.pair.assert_awaited_with(data["apple"], data["name"])
            self.assertTrue((cfg.RUNTIME/"service.py").is_file())
            self.assertFalse(list(cfg.RUNTIME.glob("test_*.py")))
            launch.assert_called_with("bootstrap", manage.DOMAIN, str(cfg.PLIST))
            agent = plistlib.loads(cfg.PLIST.read_bytes())
            self.assertEqual(agent["Label"], cfg.LABEL)
            self.assertEqual(agent["ProgramArguments"][-1], str(cfg.RUNTIME/"service.py"))
            self.assertNotIn(data["fingerprint"], str(agent))
            self.assertNotIn(data["name"], str(agent))
            manage.stop()
            launch.assert_called_with("bootout", manage.TARGET)
            self.assertFalse(cfg.PLIST.exists())
            self.assertTrue(cfg.CONFIG.is_file())

    def test_isolated_management(self):
        with mock.patch.object(manage, "launch") as launch:
            for cmd in ("setup", "start", "stop", "uninstall", "run", "status"):
                with self.assertRaises(cfg.SetupError):
                    manage.main(cmd)
            launch.assert_not_called()
