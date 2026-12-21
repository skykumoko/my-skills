"""String helpers shared across the pipeline. Mirrors the proven logic in the
ainiee-cache-fix skill (apostrophe normalization + Latin-only boundaries)."""
import errno
import os
import re
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

_APOS = {"'": "'", "ʼ": "'", "＇": "'", "’": "'"}
_CJK = re.compile(r"[一-鿿]")


def backup_file(path: str, *, keep: int = 20) -> str:
    """Create a collision-safe backup and retain only the newest copies."""
    dst = f"{path}.bak.{time.strftime('%Y%m%d_%H%M%S')}_{time.time_ns() % 1_000_000_000:09d}"
    shutil.copy2(path, dst)
    backups = sorted(Path(path).parent.glob(Path(path).name + ".bak.*"), key=lambda p: p.stat().st_mtime_ns)
    for old in backups[:-keep]:
        old.unlink()
    return dst


@contextmanager
def exclusive_file_lock(path: str):
    """Serialize cache writers across processes on POSIX and Windows."""
    lock_path = f"{path}.lock"
    with open(lock_path, "a+b") as handle:
        if os.name == "nt":
            if handle.seek(0, os.SEEK_END) == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in {errno.EACCES, errno.EAGAIN}:
                        raise
                    time.sleep(0.05)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def normalize_apostrophes(text: str) -> str:
    for src, dst in _APOS.items():
        text = text.replace(src, dst)
    return text


def latin_boundary_search(term: str, text: str):
    """Find `term` not flanked by Latin letters. Correct in mixed CJK/Latin text
    where \\b is unreliable (CJK counts as a word char under Unicode)."""
    t = normalize_apostrophes(term)
    h = normalize_apostrophes(text)
    return re.search(rf"(?<![A-Za-z]){re.escape(t)}(?![A-Za-z])", h)


def has_cjk(text: str) -> bool:
    return bool(_CJK.search(text or ""))
