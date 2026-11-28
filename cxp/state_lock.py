"""Exclusive state ownership for the single-writer broker.

Use a local filesystem. The lock file is deliberately never unlinked: deleting
it while a process holds it could permit a second independent lock.
"""
import os
from pathlib import Path


class StateLock:
    def __init__(self, path):
        self.file = None
        if str(path) == ':memory:':
            return
        self.path = Path(str(Path(path).resolve()) + '.lock')
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        f = os.fdopen(fd, 'r+b', buffering=0)
        try:
            if os.name == 'nt':
                import msvcrt
                # Windows supports locking a byte beyond EOF.
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            elif os.name == 'posix':
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                raise RuntimeError('No supported state locking on this OS')
        except OSError as exc:
            f.close()
            raise RuntimeError('Broker state already in use or lock unavailable; stop the other broker') from exc
        except BaseException:
            f.close()
            raise
        self.file = f

    def close(self):
        if self.file is not None:
            f, self.file = self.file, None
            f.close()  # OS releases lock, including after process death.
