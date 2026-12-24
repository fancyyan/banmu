import importlib.util
from pathlib import Path
from unittest import TestCase

spec = importlib.util.spec_from_file_location("check_input", Path(__file__).resolve().parents[1] / "check_input.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)
hardware = "TvInputHardwareInfo {id=5, type=9, hdmi_port=1}\nTvInputHardwareInfo {id=6, type=9, hdmi_port=2}\n"
session = "  inputId: com.vendor/.hdmi.HDMIInputService/HW"
hdmi = "mActiveSource: (0x04, 0x1000)\n CEC: display_name: Apple TV power_status: 0 physical_address: 0x1000 port_id: 1\n"
player = "mCurrentFocus=Window{app.ExternalSourceActivity}"


class InputCheck(TestCase):
    def test_session_overrides_cec(self):
        for device, port in (("5", "1"), ("6", "2")):
            self.assertEqual(check.input_report(hardware+session+device, hdmi, player), (port, "1"))

    def test_missing_or_ambiguous(self):
        for data, names, focus in ((hardware, hdmi, player), (hardware+session+"5", "", player),
                (hardware+session+"5", hdmi, "Home"), (hardware+session+"5\n"+session+"6", hdmi, player)):
            self.assertEqual(check.input_report(data, names, focus), (None, None))
