#!/usr/bin/env python3
"""通过 eai-doc-engine 生成「材料数据说明文档」模板 docx（DOC 生产端 P1）。

模板结构单一事实源是 ``mateval/backend/app/common/docx_parse.py`` 的
``TEMPLATE_MARKDOWN``；本脚本把它经 doc-engine 的 `doc_insert_markdown`
一次成文并保存。引擎不改（已验证资产），生成结果可再编辑（Word/WPS/引擎）。

用法（宿主直跑，doc-engine 端口 18910）：

    python mateval/scripts/seed_doc_template.py --out mateval/deploy/doc-template/材料数据说明文档模板.docx
    python mateval/scripts/seed_doc_template.py --engine-url http://127.0.0.1:18910 --out path.docx
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "mateval" / "backend"))

from app.common.docx_parse import TEMPLATE_MARKDOWN  # noqa: E402

DEFAULT_ENGINE = "http://127.0.0.1:18910"
DEFAULT_OUT = REPO_ROOT / "mateval" / "deploy" / "doc-template" / "材料数据说明文档模板.docx"


def rpc(base: str, method: str, params: dict | None = None) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
    req = urllib.request.Request(base.rstrip("/") + "/mcp", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def call(base: str, name: str, args: dict) -> dict:
    result = rpc(base, "tools/call", {"name": name, "arguments": args})
    if result.get("result", {}).get("isError"):
        raise RuntimeError(f"{name} 失败：{json.dumps(result, ensure_ascii=False)[:400]}")
    return result.get("result", {}).get("structuredContent") or {}


def main() -> int:
    parser = argparse.ArgumentParser(description="生成材料数据说明文档模板 docx")
    parser.add_argument("--engine-url", default=DEFAULT_ENGINE, help="doc-engine MCP 地址（缺省 %(default)s）")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="输出 docx 路径")
    parser.add_argument("--container", default="eai-flow-docengine", help="doc-engine 容器名（docker cp 取回用）")
    parser.add_argument("--in-container-path", default=None, help="引擎侧保存路径（缺省 = /data/模板_<时间戳>.docx）")
    args = parser.parse_args()

    import time

    in_container = args.in_container_path or f"/data/mateval-doc-template-{int(time.time())}.docx"

    try:
        rpc(args.engine_url, "initialize", {"protocolVersion": "2024-11-05"})
    except Exception as exc:  # noqa: BLE001 —— 连不上引擎要给出可操作的提示
        print(f"FAIL  doc-engine 不可达（{args.engine_url}）：{exc}", file=sys.stderr)
        print("提示：确认容器在跑（docker ps | findstr docengine），或用 --engine-url 指定地址", file=sys.stderr)
        return 1

    file_id = call(args.engine_url, "create_doc", {})["file_id"]
    inserted = call(
        args.engine_url, "doc_insert_markdown", {"file_id": file_id, "idx": 0, "markdown": TEMPLATE_MARKDOWN}
    )
    saved = call(args.engine_url, "save_file", {"file_id": file_id, "file_path": in_container})
    engine_path = saved.get("saved") or in_container

    args.out.parent.mkdir(parents=True, exist_ok=True)
    import subprocess

    subprocess.run(
        ["docker", "cp", f"{args.container}:{engine_path}", str(args.out)],
        check=True,
    )
    print(f"OK    模板已生成：{args.out}")
    print(f"      引擎内路径 {engine_path}（file_id={file_id}，插入 {inserted.get('inserted')} 段）")
    print("      撰写：把各「字段：」后的值与四个章节正文填好，再用 doc_parse_adapter.py 上报。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
