"""Run after qa/run.sh on a disposable emulator only. Use a fake key and offline provider."""
import os
import re
import subprocess
import sys
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import import_key

def main():
    serial = os.environ["ANDROID_SERIAL"]
    if not re.fullmatch(r"emulator-[0-9]+",serial):
        raise RuntimeError("Dedicated emulator required")
    base = ["adb","-P",os.environ.get("ANDROID_ADB_SERVER_PORT","5037"),"-s",serial]

    def adb(*args):
        return subprocess.check_output(base+list(args),text=True,timeout=12).strip()

    if adb("shell","getprop","ro.kernel.qemu")!="1":
        raise RuntimeError("Not an emulator")
    if not adb("shell","pm","path","io.github.fancyyan.banmu.qa").startswith("package:"):
        raise RuntimeError("Install QA instrumentation first")
    if "CN=Banmu temporary QA" not in subprocess.check_output(
            ["apksigner","verify","--print-certs",sys.argv[1]],text=True):
        raise RuntimeError("QA signature required")
    import_key.read_key = lambda: b"qa-test-value"
    cmd=["shell","am","instrument","-w","-r","-e","testImport","1",
         "io.github.fancyyan.banmu.qa/io.github.fancyyan.banmu.qa.DirectSmoke"]
    with subprocess.Popen(base+cmd,stdout=subprocess.PIPE,text=True) as app:
        for _ in range(80):
            if app.poll() is not None:
                break
            if 'importPin=' in adb("shell","dumpsys","activity","service",import_key.SCREEN,"banmu-status"):
                import_key.transfer(adb)
                print("PASS encrypted fixture delivery")
                break
            time.sleep(.25)
        out=app.communicate(timeout=60)[0]
        print(out)
        if "PASS direct" not in out:
            raise RuntimeError("QA handshake did not finish")
if __name__=="__main__":
    main()
