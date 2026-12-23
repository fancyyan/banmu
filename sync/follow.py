"""Foreground entry point, sharing the launch agent's single-instance lock."""
import asyncio
import fcntl
import settings


def run():
    import service
    settings.load()
    with settings.LOCK.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise settings.SetupError("已有同步进程，请先运行 ./banmu stop") from None
    print("伴幕正在前台同步。按 Ctrl-C 停止，另开终端运行 ./banmu status 查看状态。")
    asyncio.run(service.main())


if __name__ == "__main__":
    run()
