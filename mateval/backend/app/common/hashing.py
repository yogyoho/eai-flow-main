"""规范化 JSON 与哈希（可复算的根基，详细设计 §7.1）。

canonical_json：键排序、无多余空白、ensure_ascii=False、UTF-8。
sha256_hex：sha256:<64hex>。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_hex(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_of(payload: Any) -> str:
    return sha256_hex(canonical_json(payload))


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()
