#!/usr/bin/env python3
"""docx → document_parse 适配器（DOC 生产端 P1）。

解析「材料数据说明文档」docx（模板由 seed_doc_template.py 生成），映射为 MatEval
消费端契约 `metadata.document_parse`（见 backend app/common/docx_parse.py），
并可直报 MatEval 数据快照 API。缺字段如实留空——消费端按 0 分项计，不补默认值。

用法（宿主直跑）：

    # 检查：只输出解析结果与缺项披露
    python mateval/scripts/doc_parse_adapter.py --docx 说明文档.docx

    # 上报：随数据快照写入（dataset_id 必填）
    python mateval/scripts/doc_parse_adapter.py --docx 说明文档.docx \
        --dataset-id urn:mat:ds:... --mateval-url http://127.0.0.1:8040 \
        --internal-token mateval-deploy-internal-token-01

退出码：0 成功；1 参数/网络错误；2 解析结果为空（文档完全不含模板结构，
需要 --allow-empty 才允许上报空产物）。
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "mateval" / "backend"))

from app.common.docx_parse import BASIC_LABELS, CONTENT_SECTIONS, parse_document_parse  # noqa: E402

DEFAULT_MATEVAL = "http://127.0.0.1:8040"


def _disclosure(document_parse: dict) -> list[str]:
    """人读的缺项披露：basic/content 各字段申报情况。"""
    lines: list[str] = []
    basic = document_parse.get("basic") or {}
    content = document_parse.get("content") or {}
    declared = {v: k for k, v in BASIC_LABELS.items()}
    lines.append("basic（DOC-01，6 项）:")
    for key in ("title", "material_system", "process", "test_standard", "version", "owner"):
        state = "✓ 已填" if basic.get(key) else "✗ 未填"
        label = declared.get(key, key)
        lines.append(f"  {state}  {label} → {key}")
    lines.append("content（DOC-02，4 章节）:")
    for key in ("composition", "process", "performance", "conclusion"):
        state = "✓ 已填" if content.get(key) else "✗ 未填"
        lines.append(f"  {state}  {key}")
    return lines


def report_snapshot(
    mateval_url: str,
    internal_token: str,
    dataset_id: str,
    document_parse: dict,
    *,
    modality: str = "mixed",
    allow_empty: bool = False,
    timeout: float = 30.0,
) -> dict:
    """把 document_parse 随数据快照上报（append-only，绑定当前指纹）。"""
    if not document_parse and not allow_empty:
        raise SystemExit("解析结果为空（文档不含模板结构）；确认文档后加 --allow-empty 才可上报空产物")
    payload = {
        "dataset_id": dataset_id,
        "modality": modality,
        "records": [{"text": "材料数据说明文档"}],
        "metadata": {"document_parse": document_parse, "producer": "doc-engine"},
    }
    req = urllib.request.Request(
        mateval_url.rstrip("/") + "/api/v1/data/snapshots",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Internal-Auth": internal_token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"上报失败：HTTP {exc.code} {detail}") from exc
    return body


def main() -> int:
    parser = argparse.ArgumentParser(description="docx → document_parse 适配器")
    parser.add_argument("--docx", type=Path, required=True, help="说明文档 docx 路径")
    parser.add_argument("--dataset-id", default=None, help="MatEval 数据集 ID（提供则上报快照）")
    parser.add_argument("--mateval-url", default=DEFAULT_MATEVAL, help="MatEval 后端地址（缺省 %(default)s）")
    parser.add_argument("--internal-token", default=None, help="X-Internal-Auth 服务令牌（上报必填）")
    parser.add_argument("--modality", default="mixed", help="快照 modality（缺省 %(default)s）")
    parser.add_argument("--allow-empty", action="store_true", help="允许上报空解析产物")
    parser.add_argument("--out", type=Path, default=None, help="解析结果另存 JSON（可选）")
    args = parser.parse_args()

    if not args.docx.exists():
        print(f"FAIL  文件不存在：{args.docx}", file=sys.stderr)
        return 1
    document_parse = parse_document_parse(args.docx.read_bytes())
    print("\n".join(_disclosure(document_parse)))

    if args.out is not None:
        args.out.write_text(json.dumps(document_parse, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nOK    解析结果已写入 {args.out}")

    if args.dataset_id:
        if not args.internal_token:
            print("FAIL  上报需要 --internal-token（X-Internal-Auth）", file=sys.stderr)
            return 1
        body = report_snapshot(
            args.mateval_url,
            args.internal_token,
            args.dataset_id,
            document_parse,
            modality=args.modality,
            allow_empty=args.allow_empty,
        )
        data = body.get("data") or {}
        print(f"\nOK    快照已上报：{data.get('snapshot_id')}（dataset={args.dataset_id}）")
        print("      重跑评价任务后 DOC-01/02 即按本产物计分。")
    elif not args.out:
        print("\n" + json.dumps(document_parse, ensure_ascii=False, indent=2))

    if not document_parse:
        print("\nWARN  解析结果为空：未识别到任何模板字段/章节", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
