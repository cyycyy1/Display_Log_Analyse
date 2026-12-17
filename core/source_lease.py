from pathlib import Path
import os
import shutil
import stat
import threading


class _LeaseHold:
    def __init__(self, lease):
        self._lease = lease

    def release(self):
        lease, self._lease = self._lease, None
        if lease is not None:
            lease._release_hold()

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _tb):
        self.release()


class ManagedSourceLease:
    """持有临时日志目录，直到会话和所有读取者都释放引用。"""

    def __init__(self, status=None):
        self._status = status or (lambda _message: None)
        self._roots = []
        self._owner_released = False
        self._holds = 0
        self._cleaned = False
        self._lock = threading.Lock()

    @property
    def roots(self):
        with self._lock:
            return tuple(self._roots)

    def add_root(self, root):
        path = Path(root)
        with self._lock:
            if self._owner_released or self._cleaned:
                raise RuntimeError("cannot add a root to a released source lease")
            if path not in self._roots:
                self._roots.append(path)
        return path

    def acquire(self):
        with self._lock:
            if self._owner_released or self._cleaned:
                raise RuntimeError("source lease has already been released")
            self._holds += 1
        return _LeaseHold(self)

    def release(self):
        roots = None
        with self._lock:
            if not self._owner_released:
                self._owner_released = True
            roots = self._take_cleanup_roots_locked()
        self._cleanup(roots)

    def _release_hold(self):
        roots = None
        with self._lock:
            if self._holds:
                self._holds -= 1
            roots = self._take_cleanup_roots_locked()
        self._cleanup(roots)

    def _take_cleanup_roots_locked(self):
        if self._cleaned or not self._owner_released or self._holds:
            return None
        self._cleaned = True
        roots = list(reversed(self._roots))
        self._roots.clear()
        return roots

    def _cleanup(self, roots):
        if roots is None:
            return
        errors = []
        for root in roots:
            if not root.exists():
                continue
            try:
                def onerror(func, path, _exc_info):
                    os.chmod(path, stat.S_IWRITE)
                    func(path)
                shutil.rmtree(root, onerror=onerror)
            except Exception as exc:
                errors.append(f"{root}: {exc}")
        if errors:
            try:
                self._status("警告: 分析临时目录清理失败：" + "；".join(errors))
            except Exception:
                pass
