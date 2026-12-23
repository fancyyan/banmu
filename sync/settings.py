"""Local per-user state. Importing this module never opens a file."""
import ipaddress
import json
import os
import re
import tempfile
from pathlib import Path

LABEL = "io.github.fancyyan.banmu"
ISOLATED = "BANMU_HOME" in os.environ
STATE = (Path(os.environ["BANMU_HOME"]).expanduser().absolute() if ISOLATED
         else Path.home() / "Library/Application Support/BanmuPublic")
LIB = STATE / "字幕库"
CONFIG = STATE / "config.json"
LOCK = STATE / ".running"
RUNTIME = STATE / "runtime"
VENV = STATE / "venv"
PLIST = (STATE if ISOLATED else Path.home() / "Library/LaunchAgents") / (LABEL + ".plist")
NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


class SetupError(Exception):
    pass


def prepare():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    LIB.mkdir(mode=0o700, exist_ok=True)


def lan(value):
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError:
        raise SetupError("请输入有效的家庭局域网 IPv4 地址") from None
    if not any(ip in net for net in NETWORKS):
        raise SetupError("请使用家庭局域网地址")
    return str(ip)


def validate(data):
    if not isinstance(data, dict):
        raise SetupError("设备配置无效，请重新运行 ./banmu setup")
    tv, apple = lan(data.get("tv")), lan(data.get("apple"))
    if tv == apple:
        raise SetupError("两台设备不能使用同一个地址")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or not name.isprintable() or len(name) > 128:
        raise SetupError("请填写 Apple TV 的显示名称")
    fp = data.get("fingerprint")
    if not isinstance(fp, str) or not re.fullmatch("[0-9a-f]{64}", fp):
        raise SetupError("电视指纹无效")
    return dict(tv=tv, apple=apple, name=name.strip(), fingerprint=fp)


def load():
    try:
        return validate(json.loads(CONFIG.read_text(encoding="utf8")))
    except (OSError, ValueError):
        raise SetupError("请先运行 ./banmu setup 完成配对") from None


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def save(data):
    write(CONFIG, (json.dumps(validate(data), ensure_ascii=False, indent=2) + "\n").encode())
