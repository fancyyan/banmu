package io.github.fancyyan.banmu;

/** Optional in-process playback controller. The small Mac-only APK needs no Python runtime. */
abstract class Direct {
    static Direct create(Screen screen) {
        try {
            Class<?> type=Class.forName("io.github.fancyyan.banmu.DirectController");
            return (Direct)type.getDeclaredConstructor(Screen.class).newInstance(screen);
        } catch(ClassNotFoundException ignored) {
            return null; // Minimal build.
        } catch(ReflectiveOperationException | LinkageError | RuntimeException unavailable) {
            screen.note="本机直连初始化失败，请检查安装包和处理器版本";
            return null;
        }
    }
    abstract void start();
    abstract void stop();
    abstract void destroy();
    abstract void discover();
    abstract void pair(String address);
    abstract void pin(String digits);
    abstract void cancel();
    abstract void forget();
    abstract void setKey(String key);
    abstract boolean paired();
    abstract boolean hasKey();
    abstract void importKey();
    abstract String importPin();
    abstract boolean importing();
    abstract void cancelImport();
}
