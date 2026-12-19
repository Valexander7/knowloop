"""Stage UTF-8 files together and roll back ordinary write failures."""

from __future__ import annotations

import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path


class StoreError(Exception):
    """An invalid store or an unsafe edit."""


@contextmanager
def writer_lock(home: Path):
    """Serialize CLI writers sharing a home. The OS releases locks on exit."""
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (home / ".knowloop.lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise StoreError("Cannot lock this store. Retry after other writers finish.") from exc
        yield


def snapshot(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _stage(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            if path.exists():
                tmp.chmod(stat.S_IMODE(path.stat().st_mode))
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    return tmp


class Edits:
    """Keep originals in memory for rollback. No cross-file crash guarantee."""

    def __init__(self):
        self.changes = {}

    def add(self, path: Path, original: bytes | None, text: str):
        path = path.resolve()
        if path in self.changes:
            raise StoreError(f"Multiple edits target {path}")
        self.changes[path] = (original, text.encode("utf-8"))

    def commit(self):
        staged = {}
        applied = []
        try:
            for path, (before, after) in self.changes.items():
                if before != after:
                    staged[path] = _stage(path, after)
            for path, tmp in staged.items():
                before, after = self.changes[path]
                if snapshot(path) != before:
                    raise StoreError(f"File changed during edit: {path}. Retry.")
                os.replace(tmp, path)
                applied.append(path)
                if snapshot(path) != after:
                    raise StoreError(f"Readback mismatch: {path}")
        except BaseException as exc:
            failed = []
            for path in reversed(applied):
                before, after = self.changes[path]
                try:
                    if snapshot(path) != after:
                        failed.append(str(path))
                    elif before is None:
                        path.unlink()
                    else:
                        os.replace(_stage(path, before), path)
                except OSError:
                    failed.append(str(path))
            if failed:
                raise StoreError("Check these files after incomplete rollback: " + ", ".join(failed)) from exc
            raise
        finally:
            for tmp in staged.values():
                tmp.unlink(missing_ok=True)
