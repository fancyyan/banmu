"""Local management for the optional OpenSubtitles.com consumer key."""
from getpass import getpass, GetPassWarning
import sys
import warnings

from os_provider import ACCOUNT, SERVICE, ProviderError, verify, vault

USAGE = "用法  opensubtitles [set | status | check | remove]（请勿把密钥写在命令里）"


def run(action):
    if action not in ("set", "status", "check", "remove"):
        raise ProviderError(USAGE)
    store = vault()
    if action == "set":
        print("伴幕 · OpenSubtitles.com")
        print("申请入口 https://www.opensubtitles.com/en/consumers")
        print("仅需 API Key。会先搜索一个固定的公开电影编号进行验证，不下载字幕。")
        if not sys.stdin.isatty():
            raise ProviderError("请在本机终端中输入，无法安全隐藏时不会读取。")
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            key = getpass("粘贴 API Key 后按回车（输入不可见，直接回车取消）  ").strip()
        if not key:
            print("已取消，未更改配置。")
            return
        verify(key)
        store.set_password(SERVICE, ACCOUNT, key)
        if store.get_password(SERVICE, ACCOUNT) != key:
            raise ProviderError("无法确认钥匙串已保存。请检查当前用户的钥匙串权限。")
        print("验证通过，已存入登录钥匙串。伴幕下次查找新字幕时自动使用，无需重新配对。")
        return

    saved = store.get_password(SERVICE, ACCOUNT)
    if not saved:
        if action == "check":
            raise ProviderError("还未设置 OpenSubtitles.com API Key。")
        print("未配置 OpenSubtitles.com，继续使用原字幕源。")
    elif action == "status":
        print("已在登录钥匙串中配置 OpenSubtitles.com。使用 check 可联网验证。")
    elif action == "check":
        verify(saved)
        print("OpenSubtitles.com 搜索验证通过。没有下载文件。")
    else:
        store.delete_password(SERVICE, ACCOUNT)
        print("本机 API Key 已移除。下次查找使用原字幕源。")


def main(args):
    try:
        if len(args) > 1:
            raise ProviderError(USAGE)
        run(args[0] if args else "set")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\n已取消。")
    except GetPassWarning:
        print("无法隐藏输入，已停止。")
    except ProviderError as exc:
        print(str(exc))
    except Exception:
        # Keychain errors can include contextual information. Never echo them.
        print("无法完成操作，请检查当前用户的登录钥匙串和访问权限。")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
