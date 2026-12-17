"""Hold an advisory process lock on an open file until the operation ends."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import errno
from typing import BinaryIO


@contextmanager
def exclusive_file_lock(handle: BinaryIO) -> Iterator[None]:
    try:
        import fcntl
    except ImportError:
        fcntl = None
    if fcntl is not None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        return

    try:
        import msvcrt
    except ImportError:
        yield
        return

    handle.seek(0)
    while True:
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            break
        except OSError as error:
            if error.errno not in {errno.EACCES, errno.EDEADLK}:
                raise
    try:
        yield
    finally:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
