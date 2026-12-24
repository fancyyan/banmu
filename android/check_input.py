"""Read-only external input check for TVs exposing Android TV input sessions."""
import argparse
import os
import re
import subprocess


def input_report(inputs, hdmi, window):
    # Device presence, cable state and the active CEC source are not reliably
    # the source on screen. Resolve the actual session against the hardware map.
    sessions = re.findall(r"(?m)^\s*inputId:\s*([^\s]+)", inputs)
    devices = dict(re.findall(r"TvInputHardwareInfo \{id=(\d+),[^{}]*?hdmi_port=(\d+)", inputs))
    apple_ports = set(re.findall(r"(?im)^.*?display_name:\s*Apple TV\s+power_status:[^\n]*?port_id:\s*(\d+)", hdmi))
    if len(sessions) != 1 or len(apple_ports) != 1 or "ExternalSourceActivity" not in window:
        return None, None
    active = re.search(r"(?i)hdmi[^/ ]*/HW(\d+)$", sessions[0])
    return devices.get(active[1]) if active else None, next(iter(apple_ports))


def main():
    p = argparse.ArgumentParser(description="只读核对当前输入会话和 Apple TV 接口")
    p.add_argument("-s", "--serial", required=True)
    p.add_argument("-P", "--port", default=os.getenv("ANDROID_ADB_SERVER_PORT", "5037"), type=int)
    args = p.parse_args()

    def dump(service):
        return subprocess.check_output(
            ["adb", "-P", str(args.port), "-s", args.serial, "shell", "dumpsys", service],
            text=True, errors="replace", timeout=10)

    try:
        window = "\n".join(line for line in dump("window").splitlines() if "mCurrentFocus=" in line)
        active, target = input_report(dump("tv_input"), dump("hdmi_control"), window)
    except (OSError, subprocess.SubprocessError):
        active = target = None
    if not active or not target or "0" in (active, target):
        print("无法确认当前信号源，保持原状")
        return 2
    print(f"当前输入 HDMI {active}，Apple TV 接口 HDMI {target}")
    return 0 if active == target else 1


if __name__ == "__main__":
    raise SystemExit(main())
