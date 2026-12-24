package io.github.fancyyan.banmu;

import android.content.Context;
import android.net.wifi.WifiManager;
import android.os.Handler;
import android.os.Looper;
import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.io.File;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** One embedded interpreter per process. Network and key operations never run on the UI thread. */
public final class DirectController extends Direct {
    private static final ExecutorService runtime =
            Executors.newSingleThreadExecutor(r -> new Thread(r,"BanmuPython"));
    // Accessed exclusively by the runtime queue.
    private static PyObject module;
    private static Bridge running;
    private final Screen screen;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final TvCredentials secrets;
    private final File directory;
    private volatile Bridge active;
    private KeyImport importer;
    private WifiManager.MulticastLock lock;
    private final Runnable release = this::releaseMulticast;

    DirectController(Screen service) {
        screen = service;
        secrets = new TvCredentials(service.getApplicationContext());
        directory = new File(service.getFilesDir(), "standalone");
    }

    private void listenMulticast() {
        // Only hold the Wi-Fi multicast lock during discovery and reconnection.
        main.removeCallbacks(release);
        try {
            if (lock == null) {
                WifiManager wifi = (WifiManager)screen.getApplicationContext()
                        .getSystemService(Context.WIFI_SERVICE);
                if (wifi == null) return;
                lock = wifi.createMulticastLock("Banmu:AppleTV");
                lock.setReferenceCounted(false);
            }
            if (!lock.isHeld()) lock.acquire();
            main.postDelayed(release, 30000);
        } catch (RuntimeException ignored) { /* unicast IP entry is still available */ }
    }

    private void releaseMulticast() {
        main.removeCallbacks(release);
        try { if (lock != null && lock.isHeld()) lock.release(); }
        catch (RuntimeException ignored) {}
    }

    public final class Bridge {
        public String home(){ return directory.getAbsolutePath(); }

        public String request(String command, byte[] data) {
            if (active != this || command == null) return "{\"ok\":false}";
            return screen.directRequest(command, data);
        }

        public String load(String slot) throws Exception {
            if (active != this) return "";
            return secrets.read(slot);
        }

        public boolean save(String slot, String value) {
            if (active != this) return false;
            try { return secrets.write(slot, value, () -> active == this); }
            catch (Exception ignored) { return false; }
        }

        public void event(String type, String text) {
            if (active != this) return;
            main.post(() -> {
                if (active != this) return;
                if ("state".equals(type)) listenMulticast();
                else if (!"key".equals(type)) releaseMulticast();
                screen.directEvent(type, text);
            });
        }
    }

    @Override void start() {
        if (active != null) return;
        Bridge session = new Bridge();
        active = session;
        screen.directEvent("state", "正在启动电视上的 Python 和 Apple TV 服务…");
        runtime.execute(() -> {
            if (active != session) return;
            try {
                if (!directory.isDirectory() && !directory.mkdirs())
                    throw new IllegalStateException("No private storage");
                if (!Python.isStarted()) Python.start(new AndroidPlatform(screen.getApplicationContext()));
                Python py = Python.getInstance();
                PyObject environment = py.getModule("os").get("environ");
                environment.callAttr("__setitem__", "BANMU_HOME", session.home());
                environment.callAttr("__setitem__", "PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python");
                if (module == null) module = py.getModule("banmu_tv");
                if (active != session) return;
                running = session;
                module.callAttr("start", session);
            } catch (RuntimeException | LinkageError error) {
                session.event("error","直连组件启动失败，请检查存储空间并重新开启 · "
                        + error.getClass().getSimpleName());
            }
        });
    }

    @Override void stop() {
        cancelImport();
        Bridge session = active;
        active = null;
        releaseMulticast();
        if (session == null) return;
        runtime.execute(() -> {
            if (running != session) return;
            running = null;
            try { module.callAttr("stop"); }
            catch (RuntimeException ignored) {}
        });
    }

    private void submit(String command, String argument) {
        Bridge session = active;
        if (session == null) return;
        runtime.execute(() -> {
            if (active != session || running != session) return;
            try {
                if (argument == null) module.callAttr(command);
                else module.callAttr(command, argument);
            } catch (RuntimeException error) {
                session.event("error", "操作失败，请关闭后重新开启直连");
            }
        });
    }

    @Override void destroy(){ stop(); }
    @Override void discover(){ submit("discover",null); }
    @Override void pair(String address){ submit("pair",address); }
    @Override void pin(String digits){ submit("pin",digits); }
    @Override void cancel(){ submit("cancel",null); }
    @Override void forget(){ submit("forget",null); }
    @Override void setKey(String key){ cancelImport();submit("set_key",key); }
    @Override String importPin(){return importer==null?"":importer.pin();}
    @Override boolean importing(){return importer!=null;}
    @Override void cancelImport(){
        if(importer!=null)importer.close();
        importer=null;
    }
    @Override void importKey(){
        cancelImport();
        Bridge session=active;
        if(session==null)return;
        KeyImport[] attempt=new KeyImport[1];
        attempt[0]=new KeyImport(value -> main.post(()->{
            if(active!=session || importer!=attempt[0])return;
            screen.announce("正在验证 OpenSubtitles.com");
            setKey(value);
        }),message -> main.post(()->{
            if(active!=session || importer!=attempt[0])return;
            cancelImport();
            screen.announce("本次导入已结束，原密钥保留。可从设置重新导入");
        }));
        importer=attempt[0];
        screen.announce("请在已授权的 Mac 上运行导入工具 · 90 秒内有效");
        importer.start();
    }
    @Override boolean hasKey(){ return secrets.has("key"); }
    @Override boolean paired(){ return secrets.has("pair"); }
}
