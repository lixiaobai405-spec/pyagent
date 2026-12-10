"""Advisory file locks shared by task stores and workflow runs."""

from contextlib import contextmanager
import errno
import os
import time

if os.name == "nt":
    import msvcrt
else:
    import fcntl


def lock_file(handle, *, blocking: bool = True) -> None:
    if os.name != "nt":
        flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        fcntl.flock(handle.fileno(), flags)
        return
    while True:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError as exc:
            if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                raise
            if not blocking:
                raise BlockingIOError("file is already locked") from exc
            time.sleep(0.05)


def unlock_file(handle) -> None:
    if os.name == "nt":
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def file_lock(path, *, blocking: bool = True, create: bool = True):
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = path.open("a+b" if create else "rb")
    except FileNotFoundError:
        if create:
            raise
        # An older or imported journal can lack an accompanying lock file.
        yield
        return
    with handle:
        lock_file(handle, blocking=blocking)
        try:
            yield
        finally:
            unlock_file(handle)

