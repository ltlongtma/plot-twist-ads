import hashlib
import json
from pathlib import Path

_file_hashes: dict[tuple[str, int, int], str] = {}


def _file_sha1(path: Path) -> str:
    st = path.stat()
    memo = (str(path.resolve()), st.st_size, st.st_mtime_ns)
    if memo not in _file_hashes:
        h = hashlib.sha1()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _file_hashes[memo] = h.hexdigest()
    return _file_hashes[memo]


def _default(o):
    if isinstance(o, Path):
        return _file_sha1(o)
    raise TypeError(f"cannot hash {type(o).__name__} for a cache key")


def cache_key(*parts) -> str:
    """sha1 over the JSON of `parts`; a Path hashes as the sha1 of its bytes."""
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=_default).encode()).hexdigest()


def is_fresh(work: Path, step: str, key: str) -> bool:
    f = work / f"{step}.key"
    return f.is_file() and f.read_text() == key


def mark(work: Path, step: str, key: str) -> None:
    work.mkdir(parents=True, exist_ok=True)
    (work / f"{step}.key").write_text(key)
