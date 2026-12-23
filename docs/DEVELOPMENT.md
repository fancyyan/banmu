# 开发与验证

[使用指南](SETUP.md) · [数据流与安全](../SECURITY.md) · [回到首页](../README.md)

## 目录与职责

| 源文件 | 职责 |
|---|---|
| `src/io/github/fancyyan/banmu/Home.java`、`Screen.java` | 电视遥控器界面、前台服务、字幕悬浮窗和生命周期 |
| `Track.java`、`Clock.java` | 解析 SRT、处理重叠字幕、驱动字幕时钟 |
| `HouseLink.java`、`Remote.java`、`assets/remote.html` | 持久配对通道与可选的临时网页遥控 |
| `banmu`、`sync/manage.py`、`sync/service.py` | 安装、卸载、当前用户的 launchd 服务与重连 |
| `sync/apple.py`、`sync/headless.py`、`sync/engine.py` | 播放信息、换片状态和字幕时钟校正 |
| `sync/catalog.py`、`download.py`、`finder.py`、`subtitles.py` | 本地匹配、在线检索、字幕筛选和格式转换 |
| `sync/autotime.py` | 识别前情与片头差异，决定是否应用本集的延迟 |

## Mac 同步器

在仓库根目录运行 `./banmu test`。需要 uv 或 Python 3.12。初次准备临时环境可能联网，测试本身使用模拟设备、合成时间轴和临时字幕库。不会注册登录服务。`./banmu help` 可以单独查看命令。

同步器使用 [pyatv](https://github.com/postlund/pyatv) 读取播放信息。播放端未给出足够稳定的标识时，不按总时长单独猜片名。换片后重建会话中的时钟状态。每次轮询间隔约 0.6 秒，进度精度受播放端限制。正常播放时超过 1.5 秒的漂移会触发重定位。暂停、后退和手动调整会主动重定位。

```text
字幕时钟 = 播放进度 + 当前手动微调量 − 本集自动延迟量
```

<a id="timing"></a>

## 为什么跳过片头有时能校准

播放端只报告跳转前后的进度。假设某一集的中文文件从主题音乐开始，播放器版本却在音乐前加了 80 秒前情。单纯让两个时钟都指向第 5 分钟，中文就会早约 80 秒。

1. 针对有季集编号和公开影片编号的下载文件，尝试获取同集长短两个版本的外部英文 SDH（含声音提示的听障字幕）。查找主题音乐标记，匹配至少 45 对分散在全片的唯一对白，确认两个版本有稳定时间差。
2. 比较中文和两个英文版本的字幕出现时间，判断中文更接近哪一版。不会把中文发去翻译，也不读取 HBO Max 播放器的字幕轨。
3. 记录本集开头的明显前跳。通用路径要求两次符合条件的跳转，以及两个英文版本一致的主题曲起止证据。已知版本可使用 `PROFILES` 中的季级参数辅助验证。当前只有一个季级配置。
4. 只接受大于零、小于 300 秒的延迟。未达到条件就沿用原时间轴。某些节目没有明确标记，插播、删减、变速或不同剪辑也可能造成误差。算法不修复全片变速。

手动绑定的版本优先。有效的短时恢复记录须匹配同一字幕文件、修改时间和片长。只在当前播放会话中应用计算结果，不改写 SRT。

## 从源码构建电视端

使用 JDK 17、Android SDK Platform 35、Build Tools 35.0.0 和 `zip`。请按实际环境设置 `JAVA_HOME` 和 `ANDROID_HOME`。构建脚本接受三个绝对路径，最后一个需要是尚未创建的目录。

```bash
export JAVA_HOME="$(/usr/libexec/java_home -v 17)"
export ANDROID_HOME="$HOME/Library/Android/sdk"
work="$(mktemp -d)"
./build.sh "$ANDROID_HOME/platforms/android-35/android.jar" \
  "$ANDROID_HOME/build-tools/35.0.0" "$work/out"
echo "$work/out/Banmu.apk"
```

脚本先运行 ClockTest、TrackTest、RemoteTest 和 IntegrationTest，再用 aapt2、javac、d8、zipalign 与 apksigner 生成并验证 APK。最低 API 23，目标 API 35。默认在 `~/.android/banmu-debug.p12` 生成本地调试用签名，不能用来更新公开发行包。

自行发行时在仓库外准备专用签名密钥，使用环境变量 `BANMU_KEYSTORE`、`BANMU_STORE_PASS` 和可选的 `BANMU_ALIAS`（默认 `banmu`）。请通过自己的密钥管理工具提供密码。勿提交私钥、密码、签名中间文件或实际字幕库。

## 实机检查清单

模拟测试没有覆盖厂商 HDMI 合成、Android Keystore、Apple TV 首次验证码、macOS 系统权限以及开机恢复。改动这些路径后，请在自己的设备上验证。

- [ ] 90 秒测试文字在 HDMI 正片可见，位置和字号可调。
- [ ] 初次配对时指纹一致，重启服务后可重连，主动解除配对后旧连接失效。
- [ ] 同一部影片暂停、继续、快进、后退后，字幕重新对齐。
- [ ] 从一集切到下一集，旧字幕及时隐藏。上一集延迟完成的检索不会覆盖当前字幕。
- [ ] 跳过片头与中途续播分别验证。没有参考证据时不会复制上一集的延迟量。
- [ ] 「全部关闭」后字幕消失，局域网端口关闭。卸载 Mac 程序后用户字幕仍在。

反馈请附上可复现步骤和合成的简短 SRT，避免提交实际影片对白、个人目录或设备数据。
