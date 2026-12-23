"""User-scoped macOS installation and lifecycle. No prompts in the agent."""
import asyncio
import fcntl
import os
import plistlib
import shutil
import subprocess
import sys
import warnings
from getpass import getpass, GetPassWarning
from pathlib import Path

import settings as cfg
from settings import SetupError

DOMAIN = f"gui/{os.getuid()}"
TARGET = DOMAIN + "/" + cfg.LABEL
SOURCE = Path(__file__).resolve().parent


def launch(*args):
    return subprocess.run(["/bin/launchctl", *args], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=30).returncode == 0


def loaded():
    return launch("print", TARGET)


def stop():
    if loaded() and not launch("bootout", TARGET) and loaded():
        raise SetupError("无法停止当前用户的伴幕服务，请确认登录状态")
    cfg.PLIST.unlink(missing_ok=True)


def agent():
    return {
        "Label": cfg.LABEL,
        "ProgramArguments": [str(cfg.VENV / "bin/python"), "-B", str(cfg.RUNTIME / "service.py")],
        "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10,
        "WorkingDirectory": str(cfg.RUNTIME),
        "EnvironmentVariables": {"PYTHONNOUSERSITE": "1"},
        "StandardOutPath": "/dev/null", "StandardErrorPath": "/dev/null",
    }


def deploy():
    # Keep the running program independent of Downloads, Desktop and the git clone.
    cfg.RUNTIME.mkdir(mode=0o700, exist_ok=True)
    for source in SOURCE.glob("*.py"):
        if not source.name.startswith("test_"):
            cfg.write(cfg.RUNTIME / source.name, source.read_bytes())


def start():
    cfg.load()
    if loaded():
        print("后台服务已经启动。")
        return
    if not (cfg.RUNTIME / "service.py").is_file():
        raise SetupError("未找到运行程序，请执行 ./banmu setup")
    cfg.PLIST.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    cfg.write(cfg.PLIST, plistlib.dumps(agent()))
    if not launch("bootstrap", DOMAIN, str(cfg.PLIST)):
        raise SetupError("登录服务注册失败，请检查系统设置中的登录项权限，稍后运行 ./banmu start")
    print("已注册伴幕登录服务。使用 ./banmu status 查看连接状态。")


def foreground_running():
    try:
        with cfg.LOCK.open("r") as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        pass
    return False


def show_status():
    active = loaded()
    print("登录服务已注册" if active else "登录服务未注册")
    foreground = not active and foreground_running()
    if foreground:
        print("前台同步正在运行")
    if active or foreground:
        try:
            raw = (cfg.STATE / ".agent-state").read_text().strip()
        except OSError:
            raw = ""
        key, _, reason = raw.partition("-")
        labels = {"tv": "连接安卓电视", "apple": "连接 Apple TV",
                  "watching": "已连接两台设备，等待或跟随播放",
                  "manual": "另一个同步进程正在运行", "pair": "需要配对",
                  "stopped": "服务已停止"}
        print(labels.get(key, "启动中") + ("，正在重试" if reason and key != "pair" else ""))
    print("字幕库", cfg.LIB)


def display_fingerprint(fp):
    groups = [fp[i:i+8] for i in range(0, 64, 8)]
    return " ".join(groups[:4]) + "\n" + " ".join(groups[4:])


def field(label, previous):
    value = input(label + (f" [{previous}]" if previous else "") + "  ").strip()
    return value or previous


def authorize(host, previous):
    import house
    fp = house.fingerprint(host)
    # No token is sent until the certificate is verified by a previous pairing
    # or the person looking at the TV. The probe sends no credentials.
    probe = house.House(host, fp, "0"*64)
    try:
        info = probe.req("/identity")
    finally:
        probe.close()
    if info.get("fingerprint") != fp:
        raise SetupError("电视证书与设备报告不一致")
    code = None
    paired = info.get("paired")
    if not isinstance(paired, bool):
        raise SetupError("电视配对状态无效")
    if paired and previous is not None and previous != fp:
        raise SetupError("电视已配对且指纹与本机记录不一致。请在电视端解除旧配对，再运行 setup")
    if not paired or previous != fp:
        print("请逐组核对电视上的 SHA-256 指纹：")
        print(display_fingerprint(fp))
        if input("全部一致请键入最后 8 个十六进制字符，不一致请回车退出  ").strip().lower() != fp[-8:]:
            raise SetupError("未确认指纹，已停止配对")
    if not paired:
        code = getpass("请输入安卓电视伴幕的 8 位数字配对码（输入时不显示）  ").strip()
    house.enroll(host, fp, code)
    return fp


def setup():
    import pair_apple
    old = cfg.load() if cfg.CONFIG.exists() else {}
    print("请在安卓电视打开伴幕，允许悬浮窗并开启自动跟随。两台设备需与 Mac 在同一家庭网络。")
    print("配对记录保存到登录钥匙串。本地缺少字幕时，会用片名或公开 IMDb 编号联网查找。")
    tv = cfg.lan(field("安卓电视 IPv4 地址", old.get("tv", "")))
    apple = cfg.lan(field("Apple TV IPv4 地址", old.get("apple", "")))
    name = field("Apple TV 显示名称", old.get("name", ""))
    data = cfg.validate(dict(tv=tv, apple=apple, name=name, fingerprint="0"*64))
    data["fingerprint"] = authorize(tv, old.get("fingerprint"))
    # Permit retrying setup after the second pairing was interrupted.
    cfg.save(data)
    asyncio.run(pair_apple.pair(apple, name))
    stop()
    deploy()
    start()


def main(cmd):
    if cfg.ISOLATED or sys.platform != "darwin":
        raise SetupError("设备管理仅支持标准 macOS 用户环境")
    os.umask(0o077)
    warnings.simplefilter("error", GetPassWarning)
    if cmd == "setup":
        cfg.prepare()
        setup()
    elif cmd == "start":
        start()
    elif cmd == "stop":
        stop()
        print("已停止后台同步和登录启动。")
    elif cmd == "status":
        show_status()
    elif cmd == "uninstall":
        stop()
        for directory in (cfg.RUNTIME, cfg.VENV):
            if directory.is_dir() and not directory.is_symlink():
                shutil.rmtree(directory)
        print("已移除登录服务与程序。保留了钥匙串配对、配置和字幕库。")
    elif cmd == "run":
        if loaded():
            raise SetupError("请先运行 ./banmu stop 再启动前台同步")
        import follow
        follow.run()
    elif cmd == "download":
        import download
        cfg.prepare()
        download.standalone()
    else:
        raise SetupError("请运行 ./banmu help")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("操作已取消。")
    except SetupError as exc:
        raise SystemExit(str(exc))
    except Exception as exc:
        from remote import Error
        if isinstance(exc, Error):
            raise SystemExit(str(exc))
        raise SystemExit("操作失败，请检查设备连接、登录钥匙串和配对状态。错误类型 " + type(exc).__name__)
