import hashlib
import json
from pathlib import Path

from . import config


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _cache_path(path: Path) -> Path:
    return config.CACHE_DIR / f"{path.stem}-{file_hash(path)}.json"


def load(path: Path) -> dict | None:
    cache_path = _cache_path(path)
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    return None


def save(path: Path, extracted_json: dict, usage: dict) -> None:
    cache_path = _cache_path(path)
    cache_path.write_text(
        json.dumps({"extracted": extracted_json, "usage": usage}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
