package io.github.fancyyan.banmu.qa;

import android.app.Activity;
import android.app.Instrumentation;
import android.os.Bundle;
import android.util.Base64;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/**
 * Offline smoke test for a separate, same-signature instrumentation APK. Do not
 * add this directory to the app source sets. No player, secrets or network.
 */
public final class Smoke extends Instrumentation {
    private boolean playing, loaded;
    private long pos;
    private int panels;

    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        start();
    }

    /** Include values greater than 127 to exercise signed Java byte conversion. */
    public byte[] echo(byte[] data) {
        if (!Arrays.equals(data, new byte[] {0, 1, 127, -128, -1})) {
            throw new IllegalArgumentException();
        }
        return data.clone();
    }

    /** Implements the same request signature as the production Java bridge. */
    public synchronized String request(String command, byte[] data) throws Exception {
        if ("srt".equals(command)) {
            String text = new String(data, StandardCharsets.UTF_8);
            if (!text.contains("字幕测试") || !text.contains("00:00:48,000")) {
                throw new IllegalStateException();
            }
            loaded = true;
            playing = false;
            pos = 0;
        } else if ("play".equals(command)) {
            if (!loaded) throw new IllegalStateException();
            playing = true;
        } else if ("pause".equals(command)) {
            playing = false;
        } else if (command.startsWith("seek:")) {
            pos = Long.parseLong(command.substring(5));
        } else if (command.startsWith("panel:")) {
            byte[] bytes = Base64.decode(command.substring(6), Base64.DEFAULT);
            JSONObject info = new JSONObject(new String(bytes, StandardCharsets.UTF_8));
            if (!"Fixture.srt".equals(info.getString("film"))) throw new IllegalStateException();
            panels++;
        } else if (!"inbox".equals(command) && !"status".equals(command)) {
            throw new IllegalArgumentException();
        }
        return new JSONObject().put("ok", true).put("auto", true).put("home", false)
                .put("playing", playing).put("loaded", loaded).put("label", "Fixture")
                .put("pos", pos).put("end", loaded ? 48000 : 0).put("panels", panels).toString();
    }

    // No assert statements in Python: packaged interpreters may run with -O.
    private static final String PROGRAM =
            "import asyncio, os, sys, tempfile\n" +
            "def check(ok):\n" +
            "    if not ok: raise AssertionError()\n" +
            "def offline(event, args):\n" +
            "    if event in ('socket.connect', 'socket.bind', 'socket.sendto', 'socket.getaddrinfo'):\n" +
            "        raise PermissionError()\n" +
            "sys.addaudithook(offline)\n" +
            "os.environ['PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION'] = 'python'\n" +
            "with tempfile.TemporaryDirectory(dir=cache, prefix='banmu-smoke-') as home:\n" +
            "    os.environ['BANMU_HOME'] = home\n" +
            "    import pyatv, banmu_tv\n" +
            "    banmu_tv._load(home)\n" +
            "    import settings, headless, subtitles, certifi, ssl\n" +
            "    import zeroconf, ifaddr, miniaudio, aiohttp, requests\n" +
            "    check(any(addr.ips for addr in ifaddr.get_adapters()))\n" +
            "    from google.protobuf.internal import api_implementation\n" +
            "    from pyatv.conf import AppleTV, ManualService\n" +
            "    from pyatv.const import Protocol\n" +
            "    from pyatv.storage.memory_storage import MemoryStorage\n" +
            "    from ipaddress import IPv4Address\n" +
            "    from types import SimpleNamespace\n" +
            "    from cryptography.hazmat.primitives import hashes\n" +
            "    from pyatv.support.chacha20 import Chacha20Cipher8byteNonce\n" +
            "    cipher = Chacha20Cipher8byteNonce(bytes(32), bytes(32))\n" +
            "    check(cipher.decrypt(cipher.encrypt(b'fixture')) == b'fixture')\n" +
            "    from opencc import OpenCC\n" +
            "    check(settings.ISOLATED and str(settings.STATE) == home)\n" +
            "    check(api_implementation.Type() == 'python')\n" +
            "    check(ssl.create_default_context(cafile=certifi.where()).get_ca_certs())\n" +
            "    check(OpenCC('t2s').convert('字幕測試') == '字幕测试')\n" +
            "    h = hashes.Hash(hashes.SHA256())\n" +
            "    h.update(b'fixture')\n" +
            "    check(len(h.finalize()) == 32)\n" +
            "    payload = bytes((0, 1, 127, 128, 255))\n" +
            "    check(bytes(bridge.echo(payload)) == payload)\n" +
            "    raw = ''.join(f'{i+1}\\n00:00:{5*i:02},000 --> 00:00:{5*i+3:02},000\\n字幕測試\\n\\n' for i in range(10))\n" +
            "    (settings.LIB / 'Fixture.srt').write_bytes(subtitles.prepare(raw.encode(), {}, 50))\n" +
            "    async def exercise():\n" +
            "        storage = MemoryStorage()\n" +
            "        tv = AppleTV(IPv4Address('192.0.2.1'), 'Offline')\n" +
            "        tv.add_service(ManualService('fixture', Protocol.AirPlay, 7000, {}))\n" +
            "        check(tv.set_credentials(Protocol.AirPlay, 'unit-test'))\n" +
            "        cfg = await storage.get_settings(tv)\n" +
            "        check(cfg.protocols.airplay.identifier == 'fixture')\n" +
            "        link = banmu_tv._Local(SimpleNamespace(bridge=bridge, live=True))\n" +
            "        session = headless.Session(link)\n" +
            "        session.jobs.online = False\n" +
            "        sample = dict(app='Max', title='Fixture', asset='fixture', duration=50)\n" +
            "        try:\n" +
            "            for state, sec in [('Playing', 5), ('Paused', 6), ('Playing', 30), ('Playing', 10)]:\n" +
            "                await session.step(dict(sample, state=state, position=sec))\n" +
            "                info = link('status')\n" +
            "                check(info['playing'] == (state == 'Playing') and info['pos'] == sec * 1000)\n" +
            "                check(info['loaded'] and info['panels'] > 0)\n" +
            "        finally:\n" +
            "            await session.close()\n" +
            "        check(not link('status')['playing'])\n" +
            "    asyncio.run(exercise())\n";

    // Avoid raw exception messages and paths, including platform-generated ones.
    private static final String RUN =
            "try:\n" +
            "    exec(compile(program, 'banmu_smoke.py', 'exec'), globals())\n" +
            "    result = 'PASS pyatv MemoryStorage OpenCC crypto CA Java-bytes SRT play/pause/seek'\n" +
            "except BaseException as exc:\n" +
            "    result = 'FAIL ' + type(exc).__module__ + '.' + type(exc).__name__\n" +
            "    tb = exc.__traceback__\n" +
            "    while tb is not None:\n" +
            "        result += ' ' + str(tb.tb_frame.f_globals.get('__name__', 'smoke')) + ':' + str(tb.tb_lineno)\n" +
            "        tb = tb.tb_next\n";

    @Override public void onStart() {
        Bundle report = new Bundle();
        String result;
        try {
            if (!Python.isStarted()) Python.start(new AndroidPlatform(getTargetContext()));
            PyObject builtins = Python.getInstance().getModule("builtins");
            PyObject scope = builtins.callAttr("dict");
            scope.callAttr("__setitem__", "cache", getTargetContext().getCacheDir().getAbsolutePath());
            scope.callAttr("__setitem__", "bridge", this);
            scope.callAttr("__setitem__", "program", PROGRAM);
            builtins.callAttr("exec", RUN, scope);
            result = scope.callAttr("__getitem__", "result").toString();
        } catch (Throwable e) {
            StringBuilder trace = new StringBuilder("FAIL ").append(e.getClass().getName());
            for (StackTraceElement f : e.getStackTrace()) {
                trace.append(' ').append(f.getClassName()).append(':').append(f.getLineNumber());
            }
            result = trace.toString();
        }
        report.putString(REPORT_KEY_STREAMRESULT, "\n" + result + "\n");
        finish(result.startsWith("PASS ") ? Activity.RESULT_OK : Activity.RESULT_CANCELED, report);
    }
}
