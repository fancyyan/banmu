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

<a id="android-direct"></a>

## Android 直连测试版

原版轻量 APK 继续使用仓库根目录的构建脚本。独立版使用 `android/` 下的 Gradle 工程并复用原版的 Java 界面和资源。准备 JDK 17、Android SDK Platform 35、Build Tools 35.0.0 和 Python 3.11，设置 `JAVA_HOME`、`ANDROID_HOME`，在仓库根目录执行以下命令。

```bash
./android/build.sh
```

脚本生成并校验 `android/build/outputs/apk/release/BanmuDirect-release-unsigned.apk`。安装前需在本地用自己的 Android 签名密钥和 `apksigner` 签名。调试模拟器另有临时签名脚本。打包采用 [Chaquopy](https://chaquo.com/chaquopy/doc/current/android.html) 和 CPython 3.11，包含 armeabi-v7a 和 arm64-v8a。首次构建需要联网。脚本将纯 Python 版 zeroconf 构建到本地 wheel 目录，只拷贝指定的共享模块，检查 APK 内的嵌套归档和依赖，避免打包本地字幕、路径和凭据。

- `android/python/banmu_tv.py` 用单独的 asyncio 线程管理发现、配对和重连。每个会话通过进程内桥接复用 `sync/headless.py`。Android 的应用私有目录只有一个写入进程，所有下载线程共用锁，临时文件在同目录内重命名。Mac 仍使用硬链接。
- `DirectController.java` 负责 Python 启停和前后台消息，`TvCredentials.java` 管理 Android Keystore。直连模式使用独立的字幕库，不需要启动 Mac 服务。
- Android 依赖由 `android/requirements.txt` 单独固定。为兼容两种 ARM 架构，使用纯 Python protobuf 和 [Subveil 的 Pydantic 适配层](https://github.com/Kgym-Hina/Subveil/tree/v0.6.0/android/python/pydantic)，MIT 许可随 APK 打包。此适配层仅覆盖 pyatv 所需子集。当前 cryptography 42.0.8 低于 pyatv 0.18.0 声明的 44.0.1 下限，构建使用显式依赖列表和 `--no-deps`。升级前需重测两种架构上的协议和真实配对。
- 安装 `sync/requirements.txt` 后，在单独进程运行 `python -B -m unittest discover -s android/tests -v`。原版回归测试使用 `./banmu test`。
- 在干净的 ARM64 Android 模拟器上，将 `ANDROID_SERIAL` 设为该模拟器序列号，运行 `./android/qa/run.sh`。脚本会用临时测试签名安装应用和独立测试 APK，授予模拟器悬浮窗权限，验证内置运行时、模拟 PIN、Keystore、模拟字幕源、缓存、换集、跳转和重连。每次使用空白测试环境，不对实体设备执行。测试不会读取个人凭据，模拟数据不会进入生产 APK。真机验证步骤见[直连指南](ANDROID.md)。

通用直连版只使用公开构建配置，网页遥控由使用者在电视上主动开启。打包时会校验 [第三方组件许可](../THIRD_PARTY_NOTICES.md) 是否随 APK 一起分发。

### 手机遥控页面

准备好 Node.js、Playwright 和 Chromium 后，在仓库根目录运行 `node tests/remote.cjs`。测试用模拟电视响应检查配对、换片选版、进度缺失、暂停与跳转、手动微调和收起听写时清空输入。它不会连接真实电视。用 `BANMU_TEST_PREVIEW` 和 `BANMU_CHOICES_PREVIEW` 分别指定校时和选片预览的 PNG 路径。

直连网页通过 `mediaPosMs` 和 `mediaDurationMs` 显示播放器进度，仅在 `trackActive` 确认当前影片已关联字幕时启用校时。同步引擎通过内部接口单独读取 SRT 时钟。两套时间都以毫秒为单位，手动偏移只影响字幕时钟。换片或失去进度时，网页会清除旧版本的信息。

自动跟随时发送 `offset`，手动播放 SRT 时发送 `step`。正数提前字幕，负数延后字幕。自动跟随模式的调整在下一个同步周期处理，页面从电视返回的 `offsetMs` 和 `timingSaved` 读取实际偏移和保存状态。

### 电影版本比对与导入测试

`sync/movie_refs.py` 在播放循环外按 IMDb 编号读取公开英文参考，最多选两份 Max 和三份其他发行版。没有 Max 参照时不下载参考正文。`sync/movie_timing.py` 要求至少 45 个跨片独特对白锚点，检查四个时间段、整体覆盖、剪辑冲突和中文时间匹配。偏移范围为 ±120 秒。已校准、用户绑定、资料不足或存在歧义时跳过。参考字幕仅驻留内存。使用模拟数据的集成测试见 `sync/test_movie_refs.py`。

在空白专用模拟器上使用 `BANMU_QA_IMPORT=1 ./android/qa/run.sh` 可额外验证一次性传输。让 `BANMU_QA_PYTHON` 指向含 cryptography 的 Python 解释器。此测试使用固定假值、虚拟播放和模拟 API，禁止指定实体电视。

### 直连版校时回归

`sync/calibration.py` 按字幕和媒体版本存储有符号的总校时值，负数表示中文延后。加载已保存的偏移时会停用本次片头推算，避免重复叠加。按对白校时会在电视上验证字幕版本和暂停位置，过期选择由同步器再次拒绝。已授权调试的目标电视可用以下命令只读查看运行状态。

```bash
adb -s "$ANDROID_SERIAL" shell dumpsys activity service io.github.fancyyan.banmu.direct/io.github.fancyyan.banmu.Screen banmu-status
```

### 验证 HDMI 输入

调试时保持用户正在看的信号源。不要靠返回键、通用外接设备入口或轮流切换接口来找 Apple TV。支持 Android TV 输入会话的小米电视可以执行只读检查 `python3 -B android/check_input.py -s "$ANDROID_SERIAL"`。非默认调试端口可加 `-P`。脚本核对前台外部输入窗口、当前输入会话、硬件端口映射和 Apple TV 的 CEC 设备端口。返回 0 表示一致，1 表示不同，2 表示无法确认。该工具不切换信号源，也无法判断屏幕里是否正在播放 HBO Max。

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


### 直连版手机校时测试

手机网页用系统键盘听写，发送一个有效期只覆盖本段连续播放的随机标识、首词距提交的毫秒数和受限英文短句。Java 端补偿本地排队时间。暂停、跳转、换片、失联和手动微调均会让旧请求失效。同步器从当前字幕文件名解析影片或剧集编号，使用公开英文参考，不向字幕网站发送听写内容。无可用英文参考时保留现有设置。

`sync/speech_timing.py` 先验证中英文起始时间在各段的一致性，再匹配有辨识度的英文词序，并核实本句附近的中文起点。结果是绝对偏移，只接受正负两分钟以内。使用 `./banmu test` 验证匹配、冲突、取消和持久化。Android 模拟测试用虚构对白验证网页指令、浮窗关闭和微调。测试不调用真实手机麦克风。
