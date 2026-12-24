package io.github.fancyyan.banmu.qa;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.provider.Settings;
import android.widget.TextView;
import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.io.File;
import org.json.JSONObject;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.concurrent.Callable;
import java.util.concurrent.FutureTask;

/** Only for a freshly installed, QA-signed target on a throwaway emulator. */
public final class DirectSmoke extends Instrumentation {
    private String stage = "preflight";
    private boolean transfer;
    private Activity activity;
    private Object screen, direct;
    private PyObject builtins, scope;
    private static final String PACKAGE = "io.github.fancyyan.banmu.direct";

    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        transfer = args!=null && "1".equals(args.getString("testImport"));
        start();
    }

    private static final String FIXTURE =
            "import sys, os\n" +
            "def offline(event, args):\n" +
            "    if event in ('socket.connect', 'socket.bind', 'socket.sendto', 'socket.getaddrinfo'):\n" +
            "        raise PermissionError()\n" +
            "sys.addaudithook(offline)\n" +
            "os.environ['BANMU_HOME'] = home\n" +
            "os.environ['PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION'] = 'python'\n" +
            "from types import SimpleNamespace as Obj\n" +
            "import banmu_tv as b\n" +
            "b._load(home)\n" +
            "for ep in [1]:\n" +
            "    with (b.settings.LIB / f'Demo S01E{ep:02}.srt').open('x', encoding='utf8') as f:\n" +
            "        f.write(f'1\\n00:00:00,100 --> 00:00:20,000\\n测试{ep}\\n\\n2\\n00:00:21,000 --> 00:00:45,000\\n跳转{ep}\\n')\n" +
            "import finder\n" +
            "downloads = []\n" +
            "def get(url, **kwargs):\n" +
            "    if url.endswith('/catalog/series/top/search=Demo.json'):\n" +
            "        return dict(metas=[dict(name='Demo', id='tt1234567', type='series', year=2022)])\n" +
            "    raise finder.LookupFailure('offline')\n" +
            "def api(key, *, params=None, file_id=None):\n" +
            "    if key != 'qa-test-value': raise AssertionError()\n" +
            "    if file_id == 73: return dict(link='fixture')\n" +
            "    if params.get('imdb_id') == 133093: return dict(data=[])\n" +
            "    if (params['parent_imdb_id'], params['season_number'], params['episode_number']) != (1234567,1,2): raise AssertionError()\n" +
            "    info = dict(feature_type='episode', parent_imdb_id=1234567, season_number=1, episode_number=2)\n" +
            "    row = dict(language='zh-cn', feature_details=info, files=[dict(file_id=73, file_name='Demo.S01E02.WEB')])\n" +
            "    return dict(data=[dict(attributes=row)])\n" +
            "def file(url):\n" +
            "    if url != 'fixture': raise AssertionError()\n" +
            "    downloads.append(2)\n" +
            "    def timestamp(t): return f'00:{t//60:02}:{t%60:02},000'\n" +
            "    return ''.join(f'{i+1}\\n{timestamp(i*20)} --> {timestamp(i*20+14)}\\n測試2\\n\\n' for i in range(12)).encode()\n" +
            "finder.get = get\n" +
            "b.os_provider._api, b.os_provider._file = api, file\n" +
            "calls = dict(pair=0, connect=0, stored=0)\n" +
            "playback = (1, 'Playing', 3)\n" +
            "class Device:\n" +
            "    address = '10.1.2.7'\n" +
            "    name = 'Test TV'\n" +
            "    def get_service(self, proto): return Obj(identifier='test-player')\n" +
            "    def set_credentials(self, proto, value):\n" +
            "        if value != 'offline-fixture': raise ValueError()\n" +
            "        calls['stored'] += 1\n" +
            "        return True\n" +
            "class Pair:\n" +
            "    service = Obj(credentials='offline-fixture')\n" +
            "    has_paired = False\n" +
            "    async def begin(self): pass\n" +
            "    def pin(self, digits): self.ok = digits == '0123'\n" +
            "    async def finish(self): self.has_paired = self.ok\n" +
            "    async def close(self): pass\n" +
            "async def scan(host=None): return [Device()]\n" +
            "async def pair(*args, **kwargs):\n" +
            "    calls['pair'] += 1\n" +
            "    return Pair()\n" +
            "async def playing():\n" +
            "    ep, state, pos = playback\n" +
            "    return Obj(title='Demo '+str(ep), series_name='Demo', season_number=1, episode_number=ep,\n" +
            "               position=pos, total_time=50 if ep==1 else 240, content_identifier='offline-'+str(ep), device_state=Obj(name=state))\n" +
            "async def connect(*args, **kwargs):\n" +
            "    calls['connect'] += 1\n" +
            "    app = Obj(identifier='com.wbd.stream', name='HBO Max')\n" +
            "    return Obj(metadata=Obj(app=app, playing=playing), close=lambda: [])\n" +
            "b._scan, b.pyatv.pair, b.pyatv.connect = scan, pair, connect\n" +
            "b.headless.INTERVAL = 0.15\n";

    private void exec(String source) { builtins.callAttr("exec", source, scope); }

    private static Object field(Object target, String name) throws Exception {
        Field f = target.getClass().getDeclaredField(name);
        f.setAccessible(true);
        return f.get(target);
    }

    private static void invoke(Object target, String name, Object... args) throws Exception {
        Class<?>[] types = new Class<?>[args.length];
        for (int i=0; i<args.length; i++) types[i] = args[i] instanceof Boolean ? boolean.class : String.class;
        Method method = target.getClass().getDeclaredMethod(name, types);
        method.setAccessible(true);
        method.invoke(target, args);
    }

    private void await(String step, Callable<Boolean> condition) throws Exception {
        stage = step;
        long limit = SystemClock.elapsedRealtime() + 12000;
        do {
            FutureTask<Boolean> task = new FutureTask<>(condition);
            runOnMainSync(task);
            if (task.get()) return;
            SystemClock.sleep(80);
        } while (SystemClock.elapsedRealtime() < limit);
        throw new IllegalStateException();
    }

    private boolean visible(String text) throws Exception {
        TextView tv = (TextView)field(screen, "overlay");
        return tv != null && tv.isAttachedToWindow() && tv.isShown()
                && text.contentEquals(tv.getText()) && (Boolean)field(field(screen,"clock"), "playing");
    }

    private void exercise() throws Exception {
        Context c = getTargetContext();
        File home = new File(c.getFilesDir(), "standalone");
        SharedPreferences vault = c.getSharedPreferences("direct_v1", Context.MODE_PRIVATE);
        SharedPreferences prefs = c.getSharedPreferences("automatic", Context.MODE_PRIVATE);
        if (!PACKAGE.equals(c.getPackageName())
                || !(Build.HARDWARE.contains("ranchu") || Build.HARDWARE.contains("goldfish"))
                || !Settings.canDrawOverlays(c) || vault.contains("pair") || vault.contains("key")
                || prefs.getBoolean("wanted",false) || prefs.getBoolean("directWanted",false)
                || (home.exists() && (home.list() == null || home.list().length != 0))) {
            throw new IllegalStateException();
        }
        stage = "fixture";
        if (!Python.isStarted()) Python.start(new AndroidPlatform(c));
        builtins = Python.getInstance().getModule("builtins");
        scope = builtins.callAttr("dict");
        scope.callAttr("__setitem__", "home", home.getAbsolutePath());
        exec(FIXTURE);
        stage = "activity";
        activity = startActivitySync(new Intent().setClassName(c, "io.github.fancyyan.banmu.Home")
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        await("service", () -> {
            screen = field(activity, "s");
            if (screen == null) return false;
            direct = field(screen, "direct");
            if (direct == null) throw new IllegalStateException();
            invoke(screen, "startAuto", true);
            invoke(screen, "home", false);
            return true;
        });
        await("ready", () -> ((String)field(screen,"directStatus")).contains("局域网 IP"));
        await("pair", () -> { invoke(direct, "pair", "10.1.2.7"); return true; });
        await("pin", () -> {
            if (!(Boolean)field(screen,"pinPending")) return false;
            invoke(screen, "clearPrompt");
            invoke(direct, "pin", "0123");
            return true;
        });
        await("stored", () -> vault.contains("pair") && !vault.contains("key")
                && prefs.getBoolean("directWanted", false) && (Boolean)field(screen,"directConnected"));
        await("first", () -> visible("测试1"));
        exec("playback = (1, 'Paused', 6)");
        await("pause", () -> field(screen, "overlay") == null && !(Boolean)field(field(screen,"clock"),"playing"));
        await("paused-media-clock", () -> {
            JSONObject panel=(JSONObject)field(screen,"panel");
            return panel.optBoolean("paused") && panel.optBoolean("trackActive")
                && panel.optLong("mediaPosMs")==6000 && panel.optLong("mediaDurationMs")==50000;
        });
        exec("playback = (1, 'Playing', 25)");
        await("seek", () -> visible("跳转1"));
        if(transfer){
            await("start-import", () -> { invoke(direct,"importKey"); return true; });
        }else{
            await("key", () -> { invoke(direct, "setKey", "qa-test-value"); return true; });
        }
        await("sealed", () -> vault.contains("key") && !vault.getString("key","").contains("qa-test-value")
                && !vault.getString("pair","").contains("offline-fixture"));
        exec("playback = (2, 'Playing', 3)");
        await("new-media-before-download", () -> {
            JSONObject panel=(JSONObject)field(screen,"panel");
            return !panel.optBoolean("trackActive") && panel.optLong("mediaPosMs")==3000
                && panel.optLong("mediaDurationMs")==240000 && !panel.has("offsetMs");
        });
        await("episode", () -> visible("测试2"));
        exec("if downloads != [2] or len(list(b.settings.LIB.glob('*.srt'))) != 2: raise AssertionError()");
        await("source", () -> "OpenSubtitles.com".equals(((JSONObject)field(screen,"panel")).optString("provider")));
        await("offset", () -> { invoke(screen, "enqueue", "offset:-1000"); return true; });
        await("saved", () -> {
            JSONObject panel=(JSONObject)field(screen,"panel");
            return panel.optBoolean("timingSaved") && panel.optInt("offsetMs")==-1000
                && panel.optBoolean("trackActive") && panel.optLong("mediaPosMs")==3000;
        });
        await("remove-key", () -> { invoke(direct, "setKey", ""); return true; });
        await("removed", () -> !vault.contains("key"));
        await("stop", () -> { invoke(screen, "stopAuto", true); return true; });
        await("hidden", () -> field(screen,"overlay") == null && !(Boolean)field(screen,"automatic"));
        await("restart", () -> { invoke(screen, "startAuto", true); invoke(screen, "home", false); return true; });
        await("restored", () -> visible("测试2"));
        await("verify-offset", () -> {
            JSONObject panel=(JSONObject)field(screen,"panel");
            return panel.optBoolean("timingSaved") && panel.optInt("offsetMs")==-1000;
        });
        exec("playback = (2, 'Paused', 4)");
        await("choose-dialogue", () -> {
            JSONObject panel=(JSONObject)field(screen,"panel");
            if(!panel.optBoolean("paused") || panel.optInt("positionMs")!=4000) return false;
            invoke(screen, "enqueue", "align:"+panel.getString("timingId")+":4000:0");
            return true;
        });
        await("aligned", () -> ((JSONObject)field(screen,"panel")).optInt("offsetMs")==-4000);
        await("reset", () -> { invoke(screen,"enqueue","resetTiming"); return true; });
        await("reset-complete", () -> {
            JSONObject panel=(JSONObject)field(screen,"panel");
            return !panel.optBoolean("timingSaved") && panel.optInt("offsetMs")==0;
        });
        stage = "mock-listen";
        exec("import time, catalog\n"+
             "def spoken(zh):\n"+
             "    def stamp(t): return f'00:{t//60:02}:{t%60:02},000'\n"+
             "    lines = []\n"+
             "    for i in range(72):\n"+
             "        t = i*3+3+(0 if i < 2 else ((i*i*43+i*71)%103)%3-1)\n"+
             "        text = '跟读测试' if zh else ('we found seven copper spoons inside the kitchen drawer' if i==1 else f'Our test room number {i}')\n"+
             "        lines.append(str(i+1)+'\\n'+stamp(t)+' --> '+stamp(t+2)+'\\n'+text+'\\n\\n')\n"+
             "    return ''.join(lines).encode()\n"+
             "example = b.settings.LIB / 'Example (2030) [tt1234567].zh-CN.srt'\n"+
             "example.write_bytes(spoken(True))\n"+
             "catalog.resolve = lambda *args: example\n"+
             "finder.opensubs = lambda f: [dict(lang='eng',subtitleFileName='Example.WEB.srt',url='english')]\n"+
             "finder.get = lambda address, **kw: spoken(False) if address=='english' else {}\n"+
             "began = time.monotonic()\n"+
             "async def movie(*args, **kwargs):\n"+
             "    return dict(state='Playing',app='com.wbd.stream',title='Example',asset='simulated',duration=240,position=26+int(time.monotonic()-began))\n"+
             "b.apple.read = movie\n");
        await("listen-ready", () -> ((JSONObject)field(screen,"panel")).optBoolean("canListen"));
        await("start-remote", () -> {invoke(screen,"home",true);invoke(screen,"toggleRemote");return true;});
        await("home-no-overlay", () -> field(screen,"remote")!=null && field(screen,"pairingHint")==null);
        await("return-to-hdmi", () -> {invoke(screen,"home",false);return true;});
        await("phone-ready", () -> field(screen,"remote")!=null && field(screen,"pairingHint")!=null);
        Method request=screen.getClass().getDeclaredMethod("request",int.class,String.class,byte[].class,boolean.class);
        request.setAccessible(true);
        int gen=(Integer)field(screen,"generation");
        JSONObject info=new JSONObject((String)request.invoke(screen,gen,"status",null,false));
        if(!info.optBoolean("canListen") || info.has("timingId") || info.has("pin"))
            throw new AssertionError();
        SystemClock.sleep(3200);
        String words="we%20found%20seven%20copper%20spoons%20inside%20the%20kitchen%20drawer";
        String spoken="speech:"+info.getString("listenId")+":5200:"+words;
        if(!new JSONObject((String)request.invoke(screen,gen,spoken,null,false)).getBoolean("ok"))
            throw new AssertionError();
        await("phone-aligned", () -> {
            JSONObject panel=(JSONObject)field(screen,"panel");
            return panel.optString("speechState").equals("matched") && panel.optBoolean("timingSaved")
               && Math.abs(panel.optInt("offsetMs")+20000)<1800 && field(screen,"pairingHint")==null
               && !panel.toString().contains("spoons");
        });
        if(new JSONObject((String)request.invoke(screen,gen,spoken,null,false)).getBoolean("ok"))
            throw new AssertionError();
        int before=((JSONObject)field(screen,"panel")).getInt("offsetMs");
        request.invoke(screen,gen,"offset:500",null,false);
        await("phone-manual", () -> ((JSONObject)field(screen,"panel")).optInt("offsetMs")==before+500);
        stage = "phone-media-clock";
        JSONObject current=new JSONObject((String)request.invoke(screen,gen,"status",null,false));
        if(!current.getBoolean("trackActive") || current.getLong("mediaDurationMs")!=240000
                || current.getLong("mediaPosMs")!=current.getLong("pos")
                || current.getLong("mediaPosMs")<26000 || current.getLong("end")!=240000)
            throw new AssertionError();
        exec("catalog.resolve = lambda *args: None\n"+
             "async def waiting(*args, **kwargs):\n"+
             "    return dict(state='Paused',app='com.wbd.stream',title='',asset='next',duration=7200,position=0)\n"+
             "b.apple.read = waiting\n");
        await("phone-next-movie", () -> ((JSONObject)field(screen,"panel")).optLong("mediaDurationMs")==7200000);
        JSONObject next=new JSONObject((String)request.invoke(screen,gen,"status",null,false));
        if(next.getBoolean("loaded") || next.getBoolean("trackActive") || !next.getBoolean("paused")
                || next.has("offsetMs") || next.has("provider") || next.getLong("mediaPosMs")!=0
                || next.getLong("end")!=7200000 || next.getLong("pos")!=0)
            throw new AssertionError();
        await("close-remote", () -> {invoke(screen,"toggleRemote"); return true;});
        stage = "counters";
        exec("if downloads != [2] or calls != dict(pair=1, connect=2, stored=2): raise AssertionError()");
        await("forget", () -> { invoke(screen, "forgetApple"); return true; });
        await("revoked", () -> !vault.contains("pair") && !prefs.getBoolean("directWanted",false));
    }

    @Override public void onStart() {
        String result;
        try {
            exercise();
            result = "PASS direct PIN Keystore overlay pause seek episode mock-download cache reconnect timing align reset phone-listen manual revoke";
        } catch (Throwable error) {
            StringBuilder s = new StringBuilder("FAIL direct ").append(stage);
            for (Throwable e = error; e != null; e = e.getCause()) {
                s.append(' ').append(e.getClass().getName());
                for (StackTraceElement f : e.getStackTrace())
                    s.append(' ').append(f.getClassName()).append(':').append(f.getLineNumber());
            }
            result = s.toString();
        } finally {
            if (activity != null) runOnMainSync(() -> {
                try { if (screen != null) invoke(screen, "stopAuto", true); }
                catch (Exception ignored) {}
                activity.finish();
            });
        }
        Bundle report = new Bundle();
        report.putString(REPORT_KEY_STREAMRESULT, "\n" + result + "\n");
        finish(result.startsWith("PASS ") ? Activity.RESULT_OK : Activity.RESULT_CANCELED, report);
    }
}
