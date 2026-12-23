"""Verify that the Apple TV connection can be re-established without a PIN."""
import apple


async def pair(host, name):
    try:
        tv, _ = await apple.connect(host, name, no_pair=True)
    except Exception:
        print("请切换至 Apple TV 所在 HDMI 输入，准备好后按回车。")
        input()
        tv, _ = await apple.connect(host, name, fresh=True)
        await apple.close(tv)
        tv, _ = await apple.connect(host, name, no_pair=True)
    await apple.close(tv)
    print("Apple TV 已配对，已验证免输码重连。")
