# 伴幕直连版第三方软件说明

适用版本为 Android 直连版 `0.4.0-beta6`。伴幕原创代码采用 MIT 许可。随 APK 分发的解释器、库、数据和适配代码分别适用各自的许可。以下文件保留上游的许可文本和署名。

## 运行环境与主要依赖

| 组件 | 在伴幕中的用途 | 许可与署名 | 上游版本 |
| --- | --- | --- | --- |
| CPython 3.11.17 | 电视本机运行 Python，Chaquopy 构建目标为 `3.11.17-0` | [PSF 许可及历史许可](third_party/licenses/CPython-3.11.17.txt) | [CPython v3.11.17](https://github.com/python/cpython/tree/v3.11.17) |
| Chaquopy 17.2.0 | Android 与 Python 运行环境集成 | [MIT](third_party/licenses/Chaquopy-17.2.0.txt) | [Chaquopy 17.2.0](https://github.com/chaquo/chaquopy/tree/17.2.0) |
| pyatv 0.18.0 | Apple TV 配对和播放状态 | [MIT](third_party/licenses/pyatv-0.18.0.md) | [pyatv 0.18.0](https://pypi.org/project/pyatv/0.18.0/) |
| Subveil 0.6.0 的 Pydantic 适配代码 | 为 pyatv 提供部分设置接口 | [MIT](third_party/licenses/Subveil-0.6.0.txt) | [上游适配代码](https://github.com/Kgym-Hina/Subveil/tree/v0.6.0/android/python/pydantic) |
| zeroconf 0.146.0 | 在局域网中发现设备 | [LGPL-2.1-or-later](third_party/licenses/zeroconf-0.146.0.txt) | [同版本源码包](https://files.pythonhosted.org/packages/92/ac/d4c67df0649c77f343e4976ef0a00e19a6e5c3342a6eaa6e64d7b853224f/zeroconf-0.146.0.tar.gz) |
| certifi 2026.11.20 | HTTPS 根证书集合 | [证书数据声明](third_party/licenses/certifi-2026.11.20.txt) · [MPL 2.0](third_party/licenses/MPL-2.0.txt) | [同版本源码包](https://files.pythonhosted.org/packages/51/33/4cd27639502f010084bcef7a2036391dd637439901341ce1a530f36f6e51/certifi-2026.11.20.tar.gz) |

CPython 与 Chaquopy 许可分别取自 [CPython LICENSE](https://github.com/python/cpython/blob/v3.11.17/LICENSE) 和 [Chaquopy LICENSE.txt](https://github.com/chaquo/chaquopy/blob/17.2.0/LICENSE.txt)。MPL 2.0 全文取自 [Mozilla](https://www.mozilla.org/media/MPL/2.0/index.txt)。其余四个文件直接取自此版通用 APK。

## 在安装包中查看其他依赖

可用 ZIP 工具打开 APK。伴幕和主要组件的许可文本在 `assets/licenses/` 中。Subveil 的声明在 `assets/NOTICE-Subveil.txt`。再用 ZIP 工具打开 `assets/chaquopy/requirements-common.imy`，各 Python 包的 `*.dist-info/METADATA` 中列有名称、版本和项目资料。许可与声明文件包括以下条目。

- `pyatv-0.18.0.dist-info/licenses/LICENSE.md`
- `zeroconf-0.146.0.dist-info/licenses/COPYING`
- `certifi-2026.11.20.dist-info/licenses/LICENSE`
- `opencc_python_reimplemented-0.1.7.dist-info/LICENSE.txt` 和 `opencc/NOTICE.txt`
- `requests-2.34.2.dist-info/licenses/LICENSE` 和 `requests-2.34.2.dist-info/licenses/NOTICE`
- `cryptography-42.0.8.dist-info/LICENSE`、`LICENSE.APACHE` 和 `LICENSE.BSD`

## 源码与重新构建

在伴幕源码包中，`android/requirements.txt` 和 `android/build.gradle.kts` 列出直连版构建所用依赖。`android/prepare.py` 从 zeroconf 源码用 `SKIP_CYTHON=1` 构建纯 Python wheel。要替换该库，可以将自己构建的兼容 wheel 放入 `android/build/wheels/` 并在这两个构建文件中同步更新版本号。按 `docs/DEVELOPMENT.md` 中的 Android 构建步骤重新打包，使用自己的签名密钥签署测试包。
