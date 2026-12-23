# Banmu · 伴幕

**Chinese subtitles over an Apple TV HDMI input.** Keep watching HBO Max on Apple TV with its usual remote. An Android TV draws the subtitles. An optional Mac companion reads playback metadata and keeps the subtitle clock in sync.

[Release and checksums](https://github.com/fancyyan/banmu/releases/tag/v0.3.0) · [Chinese guide](SETUP.md) · [Source](../README.md)

## Test the display first

Install [Banmu-0.3.0.apk](https://github.com/fancyyan/banmu/releases/download/v0.3.0/Banmu-0.3.0.apk) **on the television receiving HDMI**. A separate Android box on another input cannot draw over Apple TV. The minimum Android version is 6.0. Some TVs suppress overlays on HDMI or protected video.

1. Open 伴幕 and select **允许显示悬浮窗** to grant permission to draw over other apps.
2. Select **运行 90 秒 HDMI 测试**, switch the TV input to Apple TV, then play a film. The test captions should change every five seconds.
3. If switching inputs kills the test, try **开启局域网遥控** on a trusted home network. Open the displayed HTTP URL in a browser, enter the eight-digit web code, select **载入测试**, switch to HDMI, then select **开始** in the browser. Close web control on the TV when done. If captions only appear on the TV home screen, check display compatibility before setting up the Mac.

## Set up automatic following

Keep all three devices on the same private IPv4 subnet. Install [uv](https://docs.astral.sh/uv/) or Python 3.12 on the Mac. Download [the matching ZIP](https://github.com/fancyyan/banmu/releases/download/v0.3.0/banmu-0.3.0.zip) and extract it into Downloads. On Android TV, choose **开启自动跟随**. Run these commands on the Mac.

```bash
cd ~/Downloads/banmu-0.3.0
./banmu setup
./banmu status
```

The interface is in Chinese. Enter the Android TV IPv4 address, the Apple TV IPv4 address and the exact Apple TV name, in that order. Omit schemes and ports. Compare the entire fingerprint with the Android TV screen. Only if all groups match, type the last eight hex characters and then the eight-digit **Mac** pairing code. Switch to Apple TV when prompted, press Return on the Mac and enter the four-digit code from Apple TV. Allow local network and login Keychain access for the installation.

The Mac runs a per-user login service. Keep it awake, signed in and on the network. Play a title in HBO Max on Apple TV. The Mac looks for a local SRT, then tries online sources when it can identify the title. For manual selection, open 伴幕 on the TV, choose **搜索电影或剧集** and enter a movie title with year or a series title with `S01E02`. Use **选择结果** to resolve multiple matches.

- **Early subtitles** — press **−1 秒**. **Late subtitles** — press **+1 秒**. Adjustments change the subtitle clock.
- **Local files** — place a UTF-8 SRT up to 4 MiB in `~/Library/Application Support/BanmuPublic/字幕库` and select **选择已下载的字幕**. You can also disable automatic following and load an SRT from USB without a Mac. Manual playback uses an independent clock.
- **Stop or remove** — `./banmu stop` suspends the service and `./banmu start` restores it. `./banmu uninstall` removes the service and runtime but preserves the library, settings and Keychain items. Hold the first left-hand button on the TV and choose **解除 Mac 配对** to revoke the pairing. Select **全部关闭** to close the overlay and listeners.

## Limits and privacy

Experimental. Playback metadata can be incomplete. Timing correction compares external English SDH tracks, Chinese cue start times and observed jumps near the opening. With insufficient evidence the original timing is kept. Banmu does not read the player's English captions, record media or need HBO credentials. Downloaded subtitles may be unofficial or unavailable.

Searches may send titles or public identifiers and season/episode numbers to Cinemeta, The Subtitle DB and OpenSubtitles v3. The Mac connection uses a pinned TV certificate. Optional web control uses plain HTTP and can expose codes, file names and subtitle text on your LAN. Close it when finished. Never forward either port to the public internet.

Independent project under the [MIT License](../LICENSE). Only an original test track is included. Use content you are entitled to access. See [security notes](../SECURITY.md) and [build instructions](DEVELOPMENT.md) in Chinese.
