#!/usr/bin/env python3
"""One-way OpenSubtitles API key import to a user-selected TV over authorized ADB."""
import argparse
import hashlib
import hmac
import os
import re
import socket
import subprocess
import sys
import time

PACKAGE = "io.github.fancyyan.banmu.direct"
SCREEN = PACKAGE + "/io.github.fancyyan.banmu.Screen"


class ImportFailure(Exception):
    """Only fixed user-facing messages are allowed here."""


def read_key():
    from keyring.backends.macOS import Keyring

    value = Keyring().get_password("io.github.fancyyan.banmu.opensubtitles", "api-key")
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,256}", value):
        raise ImportFailure("Mac 登录钥匙串中没有可用的 OpenSubtitles.com API Key。")
    return value.encode("ascii")


def seal(der, pin):
    if not hmac.compare_digest(hashlib.sha256(der).hexdigest(), pin):
        raise ImportFailure("电视公钥指纹不匹配，已停止。")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    public = serialization.load_der_public_key(der)
    if not isinstance(public, rsa.RSAPublicKey) or public.key_size != 2048:
        raise ImportFailure("电视公钥格式不正确，已停止。")
    # 256-byte RSA-OAEP key wrap, 12-byte nonce, encrypted key and 16-byte GCM tag.
    key = AESGCM.generate_key(bit_length=256)
    wrapped = public.encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                               algorithm=hashes.SHA256(), label=None))
    nonce = os.urandom(12)
    return wrapped + nonce + AESGCM(key).encrypt(nonce, read_key(), None)


def receive(conn, length, deadline):
    data = bytearray()
    while len(data) < length:
        conn.settimeout(max(0.0, deadline - time.monotonic()))
        chunk = conn.recv(length - len(data))
        if not chunk:
            raise ImportFailure("电视已关闭导入，请在电视上重新开启。")
        data.extend(chunk)
    return bytes(data)


def transfer(adb):
    if not adb("shell", "pm", "path", PACKAGE).startswith("package:"):
        raise ImportFailure("所选电视未找到伴幕直连。")
    status = adb("shell", "dumpsys", "activity", "service", SCREEN, "banmu-status")
    pins = re.findall(r"(?<!\S)importPin=([a-f0-9]{64})(?!\S)", status)
    if len(pins) != 1:
        raise ImportFailure("请在所选电视开启从 Mac 导入，等几秒再重试。")
    pin = pins[0]
    port = adb("forward", "tcp:0", "localabstract:" + PACKAGE + ".import." + pin)
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise ImportFailure("无法建立临时 ADB 转发。")
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=5) as conn:
            deadline = time.monotonic() + 8
            size = int.from_bytes(receive(conn, 2, deadline), "big")
            if not 256 <= size <= 512:
                raise ImportFailure("电视公钥长度不正确，已停止。")
            frame = seal(receive(conn, size, deadline), pin)
            conn.settimeout(5)
            conn.sendall(len(frame).to_bytes(2, "big") + frame)
            if receive(conn, 1, time.monotonic() + 5) != b"\x01":
                raise ImportFailure("电视未确认接收，请检查电视。")
    finally:
        try:
            adb("forward", "--remove", "tcp:" + port)
        except Exception:
            raise ImportFailure("无法移除临时 ADB 转发，请检查 ADB 连接和电视导入状态。") from None


class Options(argparse.ArgumentParser):
    def error(self, message):
        # Never repeat unexpected arguments, even when the CLI was used incorrectly.
        super().error("请指定 --serial 及可选的 --adb-port，切勿在命令行输入密钥。")


def main():
    parser = Options(description="从 Mac 登录钥匙串向已授权的电视加密导入 OpenSubtitles.com API Key。")
    parser.add_argument("--serial", required=True, help="已授权的电视 ADB 序列号")
    parser.add_argument("--adb-port", type=int, default=5037, help="本地 ADB 服务端口")
    args = parser.parse_args()
    if not 1 <= args.adb_port <= 65535 or not args.serial.strip():
        parser.error("")
    if sys.platform != "darwin" or "BANMU_HOME" in os.environ:
        print("仅在正常的 macOS 用户环境中导入。", file=sys.stderr)
        return 1

    def adb(*command):
        result = subprocess.run(
            ["adb", "-H", "127.0.0.1", "-P", str(args.adb_port), "-s", args.serial, *command],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=12, check=True)
        return result.stdout.decode("utf-8", "replace").strip()

    try:
        transfer(adb)
    except ImportFailure as exc:
        print(str(exc), file=sys.stderr)
    except KeyboardInterrupt:
        print("已取消导入。", file=sys.stderr)
    except ImportError:
        print("请使用已安装 keyring 和 cryptography 的 Mac Python 环境。", file=sys.stderr)
    except Exception:
        print("导入未能确认，请检查 ADB 连接、电视导入状态和 Mac 登录钥匙串权限。", file=sys.stderr)
    else:
        print("电视已收到密钥，验证和保存结果请看电视。")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
