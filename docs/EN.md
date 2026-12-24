# Banmu · 伴幕

Watch HBO Max on Apple TV with Chinese subtitles. **Banmu Direct v0.4.0-beta6** runs on the Android TV that receives the HDMI signal and displays subtitles over the video. It uses the bundled Python runtime and pyatv to follow the title, episode and playback position. Keep using your Apple TV remote for playback. No Mac or phone is required.

[Download the Direct APK](https://github.com/fancyyan/banmu/releases/download/v0.4.0-beta6/Banmu-Direct-0.4.0-beta6.apk) · [Prerelease notes and checksums](https://github.com/fancyyan/banmu/releases/tag/v0.4.0-beta6) · [中文使用指南](ANDROID.md) · [项目首页](../README.md)

**Upgrading from an earlier Direct release?** Install the new APK over the existing app to keep your pairing, subtitles and timing settings. Both APKs must be signed with the same key. Reopen **伴幕直连** and check for **Apple TV 已连接**. To use the web remote again, enable it on the TV, refresh the page on your phone and enter the new eight-digit code.

## Check your TV and pair it

You need an ARM television running Android 8.0 or later, permission to draw over other apps, and a trusted local network shared with Apple TV. A separate Android box on another input cannot draw over Apple TV. The interface is in Chinese.

1. Install `Banmu-Direct-0.4.0-beta6.apk` on the TV and open **伴幕直连**. If the classic app is running, select **全部关闭** in that app first. The two editions keep separate pairings, subtitle libraries and timing records.
2. Select **允许显示悬浮窗** to allow overlays. Before pairing, run **运行 90 秒 HDMI 测试**, switch to the Apple TV input and play a film. Look for Chinese text changing every five seconds. Some TVs block overlays on HDMI or protected video.
3. Return to Banmu, select **开启 Apple TV 直连** and choose your Apple TV. If discovery fails, use **手动输入 Apple TV 地址** to enter its IPv4 address.
4. Choose **稍后输入** and switch to HDMI to read the four-digit Apple TV PIN. Within three minutes, return to Banmu, select **输入 Apple TV 验证码** and pair. Once you see **Apple TV 已连接**, switch back to HDMI and start playback.

## Find the right subtitles

Banmu checks local files first, then searches online for Chinese subtitles. Once loaded, subtitles follow pauses, seeks and episode changes.

When several films share a title, beta6 checks their IMDb IDs and release years and compares their runtimes with the duration reported by Apple TV. Even with five or more films to check, Banmu continues automatically if only one film fits.

If runtimes are too close or key details are missing, choose the correct year under **选择结果** on the TV or from the list near the top of the phone remote. **已记住本片字幕** confirms Banmu saved your choice.

If the title is missing, select **搜索电影或剧集** on the TV or use the search box under **查找中文字幕** on the phone. Enter the film title and year or the show name and episode number, such as `S02E06`. To use a saved file, select **选择已下载的字幕** on the TV or **选用字幕库中的 SRT** on the phone.

## Adjust timing while watching

In Banmu, select **开启局域网遥控** and return to HDMI. Open the displayed address on a phone on the same network. Enter the **eight-digit web code** shown on the TV. The remote closes after about four hours. Reopening it generates a new code.

**自动跟随** shows the playback position and duration reported by Apple TV, even while Banmu searches for subtitles. Adjusting subtitle timing leaves playback and the displayed progress unchanged. The page shows `--:--` when progress is unavailable and clears the previous title’s times and subtitle details when you switch titles.

Once the current subtitles are ready, **字幕校时** moves to the top and shows the total offset confirmed by the TV.

| What you see | What to tap |
| --- | --- |
| Subtitles appear before the speaker starts | Left, blue **字幕早了**. Tap **延后 1 秒** to delay them. |
| Subtitles appear after the speaker starts | Right, green **字幕晚了**. Tap **提前 1 秒** to advance them. |

Use 5-second steps for larger gaps and 0.5-second steps to fine-tune. **已保存** means the TV has saved this correction for the current version. **本次播放** means it applies to this session. Font size and vertical position are just below the timing controls.

## Optional tools

- **OpenSubtitles.com**. Add your own [API key](https://www.opensubtitles.com/en/consumers) under **设置与配对**. Without a key, Banmu can still try The Subtitle DB and OpenSubtitles v3 via Stremio. Third-party subtitles may be unofficial, unavailable or timed for another cut.
- **iPhone dialogue matching**. Import [Banmu-Listen-3.shortcut](https://github.com/fancyyan/banmu/releases/download/v0.4.0-beta6/Banmu-Listen-3.shortcut) and enter the TV address and current web code on your phone. Tap it as clear English dialogue starts and keep playback running. It records 12 seconds and uses iOS transcription, which may require a network connection. The TV receives text and relative timing only. Recognition and matching can fail. Use the manual controls if needed. [Shortcut guide in Chinese](../ios/README.md)
- **Classic edition**. [v0.3.0](https://github.com/fancyyan/banmu/releases/tag/v0.3.0) supports Android 6.0 and later. Automatic following uses a Mac companion. Manual SRT playback works on the TV alone. [Classic setup in Chinese](SETUP.md)

## Limits and privacy

This is a prerelease. To support both ARM variants, the bundled cryptography package is 42.0.8, below the 44.0.1 minimum declared by pyatv. Device compatibility varies. See the [third-party notices](../THIRD_PARTY_NOTICES.md).

Banmu cannot read the player's captions or capture HDMI audio or video. It compares external reference tracks and, for episodes, observed jumps near the opening. If evidence is insufficient, it keeps the current timing. Playback metadata varies by app version and title.

Searches may send titles, release years, episode numbers and public IDs to third-party services. Banmu does not need HBO Max credentials. The optional web remote uses unencrypted HTTP. Use it only on a trusted network, never forward its port to the internet, and close it on the TV when finished. Keep configured shortcuts private.

This is an independent [MIT-licensed project](../LICENSE). Use only media and subtitles you have permission to access. See the [security notes](../SECURITY.md) and [build instructions](DEVELOPMENT.md#android-direct) in Chinese.
