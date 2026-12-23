"""All pairing tests use synthetic certificates, storage and HTTP responses."""
import base64
import hashlib
import io
import json
from contextlib import redirect_stdout
from unittest import TestCase
from unittest.mock import MagicMock, patch

import house

HOST = "10.0.0.7"
FP = hashlib.sha256(b"test certificate").hexdigest()
TOKEN = "ab" * 32
PIN = "01234567"


def reply(obj, status=200):
    response = MagicMock(status=status)
    response.read.return_value = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
    return response


class PairingTests(TestCase):
    def fake(self, name, **kwargs):
        mock = patch("house." + name, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    def setUp(self):
        self.socket = self.fake("socket.create_connection", side_effect=AssertionError("network"))
        self.factory = self.fake("urllib3.HTTPSConnectionPool")
        self.pool = self.factory.return_value
        self.store = self.fake("keyring").return_value
        self.store.get_password.return_value = None
        self.fake("settings.load", return_value={"fingerprint": FP})
        self.fake("secrets.token_hex", return_value=TOKEN)

    def identity_only(self):
        self.assertEqual(self.pool.urlopen.call_count, 1)
        call = self.pool.urlopen.call_args
        self.assertEqual(call.args, ("GET", "/identity"))
        self.assertIsNone(call.kwargs["body"])
        self.assertNotIn("Authorization", call.kwargs["headers"])
        self.assertNotIn("X-Pair", call.kwargs["headers"])
        self.assertFalse(call.kwargs["redirect"])
        self.assertFalse(call.kwargs["retries"])
        self.assertEqual(self.factory.call_args.kwargs["assert_fingerprint"], FP)
        self.store.set_password.assert_not_called()
        self.pool.close.assert_called_once()

    def test_fingerprint_reads_only_peer_certificate(self):
        self.socket.side_effect = None
        tls = self.fake("ssl.SSLContext").return_value.wrap_socket.return_value
        peer = tls.__enter__.return_value
        peer.getpeercert.return_value = b"test certificate"
        self.assertEqual(house.fingerprint(HOST), FP)
        self.assertEqual([c[0] for c in peer.method_calls], ["getpeercert"])
        self.factory.assert_not_called()
        self.store.get_password.assert_not_called()

    def test_tls_failure(self):
        error = house.urllib3.exceptions.SSLError
        self.pool.urlopen.side_effect = error("certificate mismatch")
        with self.assertRaises(error):
            house.enroll(HOST, FP, PIN)
        self.identity_only()

    def test_wrong_reported_fingerprint_with_saved_token(self):
        self.store.get_password.return_value = TOKEN
        self.pool.urlopen.return_value = reply(dict(fingerprint="00" * 32, paired=False))
        with self.assertRaises(house.Error):
            house.enroll(HOST, FP, PIN)
        self.identity_only()

    def test_existing_pairing_without_local_record(self):
        self.pool.urlopen.return_value = reply(dict(fingerprint=FP, paired=True))
        with self.assertRaises(house.Error):
            house.enroll(HOST, FP, PIN)
        self.identity_only()

    def test_invalid_pin(self):
        self.pool.urlopen.return_value = reply(dict(fingerprint=FP, paired=False))
        with self.assertRaises(house.Error):
            house.enroll(HOST, FP, "1234")
        self.identity_only()

    def test_keychain_write_failure_prevents_registration(self):
        self.pool.urlopen.return_value = reply(dict(fingerprint=FP, paired=False))
        self.store.set_password.side_effect = OSError("locked")
        with self.assertRaises(OSError):
            house.enroll(HOST, FP, PIN)
        self.store.set_password.assert_called_once_with(house.SERVICE, FP, TOKEN)
        self.assertEqual(self.pool.urlopen.call_count, 1)
        self.pool.close.assert_called_once()

    def test_pin_only_used_during_registration(self):
        self.pool.urlopen.side_effect = [
            reply(dict(fingerprint=FP, paired=False)), reply(dict(ok=True)),
            reply(dict(ok=True, auto=True))]
        with redirect_stdout(io.StringIO()) as output:
            house.enroll(HOST, FP, PIN)
        self.assertNotIn(TOKEN, output.getvalue())
        self.assertNotIn(PIN, output.getvalue())
        identity, register, status = self.pool.urlopen.call_args_list
        self.assertEqual(identity.args, ("GET", "/identity"))
        self.assertEqual(register.args, ("POST", "/pair"))
        self.assertEqual(register.kwargs["body"], TOKEN.encode())
        self.assertEqual(register.kwargs["headers"]["X-Pair"], PIN)
        self.assertNotIn("Authorization", register.kwargs["headers"])
        self.assertEqual(status.args, ("POST", "/control"))
        self.assertEqual(status.kwargs["body"], b"status")
        self.assertEqual(status.kwargs["headers"]["Authorization"], "Bearer " + TOKEN)
        self.assertNotIn("X-Pair", status.kwargs["headers"])
        self.pool.close.assert_called_once()

    def test_lost_pair_response_reuses_saved_token(self):
        def register(method, path, **kwargs):
            if path == "/identity":
                return reply(dict(fingerprint=FP, paired=False))
            self.assertEqual(path, "/pair")
            self.store.set_password.assert_called_once_with(house.SERVICE, FP, TOKEN)
            raise TimeoutError("lost reply")

        self.pool.urlopen.side_effect = register
        with self.assertRaises(TimeoutError):
            house.enroll(HOST, FP, PIN)
        self.pool.close.assert_called_once()
        self.store.get_password.return_value = TOKEN
        self.pool.reset_mock()
        self.pool.urlopen.side_effect = [
            reply(dict(fingerprint=FP, paired=True)), reply(dict(ok=True, auto=True))]
        with redirect_stdout(io.StringIO()):
            house.enroll(HOST, FP, "")
        self.assertEqual([c.args[1] for c in self.pool.urlopen.call_args_list],
                         ["/identity", "/control"])
        self.store.set_password.assert_called_once()

    def test_invalid_saved_credentials(self):
        for invalid in [None, "bad-token"]:
            self.store.get_password.return_value = invalid
            with self.assertRaises(house.Error):
                house.enrolled(HOST)
        self.factory.assert_not_called()

    def test_response_bounds_and_cleanup(self):
        tv = house.House(HOST, FP, TOKEN)
        for response, reason in [(reply({}, 403), house.Error),
                                 (reply(dict(ok=False)), house.Error),
                                 (reply(b"{"), ValueError),
                                 (reply(b'{"ok":true}'.ljust(65537)), house.Error)]:
            self.pool.urlopen.return_value = response
            with self.assertRaises(reason):
                tv("status")
            response.read.assert_called_once_with(65537, decode_content=False)
            response.close.assert_called_once()
            response.release_conn.assert_called_once()
        self.pool.urlopen.return_value = reply(b'{"ok":true}'.ljust(65536))
        self.assertTrue(tv("status")["ok"])

    def test_panel_bounds_keep_names_and_order(self):
        tv = house.House(HOST, FP, TOKEN)
        self.pool.urlopen.return_value = reply(dict(ok=True))
        for name in ["示例", "示例" * 55]:
            files = [f"{name}-{i}.srt" for i in range(110)]
            tv.panel(dict(sync="正在播放", files=files))
            body = self.pool.urlopen.call_args.kwargs["body"]
            self.assertLessEqual(len(body), 32768)
            self.assertTrue(body.startswith(b"panel:"))
            panel = json.loads(base64.b64decode(body[6:], validate=True))
            self.assertEqual(panel["sync"], "正在播放")
            count = len(panel["files"])
            self.assertTrue(0 < count <= 100)
            self.assertEqual(panel["files"], files[:count])
            self.assertEqual(len(files), 110)
        self.pool.urlopen.reset_mock()
        with self.assertRaises(house.Error):
            tv.panel(dict(sync="长" * 12000))
        self.pool.urlopen.assert_not_called()
