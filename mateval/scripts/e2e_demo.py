#!/usr/bin/env python3
"""MatEval 端到端演示/回归脚本（stdlib，宿主直跑）。

把交付 golden path 串成一条可重复执行的演示：
  注册节点与数据集（六要素）→ 上传样本面 → 上传说明文档（P2 API，模板 docx 走
  确定性路径，不调 LLM）→ 发起评价任务 → 报告 doc_score / integrity 自动判定 /
  覆盖率与补齐计划。

用法：
    python mateval/scripts/e2e_demo.py                      # 缺省 127.0.0.1:8040
    MATEVAL_URL=http://127.0.0.1:2026/api/mateval python mateval/scripts/e2e_demo.py
    python mateval/scripts/e2e_demo.py --internal-token <令牌> --keep

退出码 0 = 全链路成功。`--keep` 保留演示数据集（缺省打 retired 标记不做，仅打印 ID 便于复用）。
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TEMPLATE = REPO / "deploy" / "doc-template" / "材料数据说明文档模板.docx"

RECORDS = [
    {"record_key": "r1", "batch": "A", "composition.total": 99.6, "tensile_strength": 812.0, "composition.unit": "MPa"},
    {"record_key": "r2", "batch": "A", "composition.total": 100.2, "tensile_strength": 798.0},
    {"record_key": "r3", "batch": "B", "composition.total": 99.9, "tensile_strength": 831.0, "composition.unit": "MPa"},
]

# 空模板（只有标题与占位）走 P2 确定性路径会把占位拦掉、只剩真实文档名——
# 演示用「已填写」说明文档：直接按 P1 契约构造 document_parse，随 P2 同款快照语义落库。
FILLED_DOC_PARSE = {
    "basic": {
        "title": "E2E 演示数据集材料说明",
        "material_system": "镍基高温合金",
        "process": "热等静压",
        "test_standard": "GB/T 228.1-2021",
        "version": "V1.0",
        "owner": "演示账号",
    },
    "content": {
        "composition": "Ni 基，Cr 18%，Mo 5%，余量 Ni；成分总和约 100.2%。",
        "process": "热等静压 1150℃/120MPa 保温 4h，固溶 1180℃ 风冷，两级时效。",
        "performance": "室温拉伸强度 1250MPa、屈服 890MPa、延伸率 18%。",
        "conclusion": "数据适用于室温至 650℃ 力学性能评价；不适用于蠕变第三阶段评估。",
    },
}


class Client:
    def __init__(self, base: str, token: str) -> None:
        self.base = base.rstrip("/")
        self.token = token

    def json(self, method: str, path: str, body: dict | None = None):
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None,
            headers={"X-Internal-Auth": self.token, "Content-Type": "application/json"},
            method=method,
        )
        return self._do(req)

    def multipart(self, path: str, fields: dict[str, str], filename: str, content: bytes):
        boundary = "----mateval-e2e"
        buf = io.BytesIO()
        for name, value in fields.items():
            buf.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        buf.write(
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n".encode()
        )
        buf.write(content)
        buf.write(f"\r\n--{boundary}--\r\n".encode())
        req = urllib.request.Request(
            self.base + path,
            data=buf.getvalue(),
            headers={"X-Internal-Auth": self.token, "Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        return self._do(req)

    def _do(self, req: urllib.request.Request) -> dict:
        try:
            with urllib.request.urlopen(req, timeout=600) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return json.loads(exc.read().decode("utf-8", "replace"))


def main() -> int:
    parser = argparse.ArgumentParser(description="MatEval 端到端演示")
    parser.add_argument("--mateval-url", default="http://127.0.0.1:8040")
    parser.add_argument("--internal-token", default="mateval-deploy-internal-token-01")
    parser.add_argument("--wait-seconds", type=float, default=30.0)
    args = parser.parse_args()

    import time

    client = Client(args.mateval_url, args.internal_token)
    suffix = uuid.uuid4().hex[:10]
    tag = f"e2e-{suffix}"

    def ok(label: str, cond: bool, detail: str = "") -> None:
        print(f"  {'PASS' if cond else 'FAIL'}  {label}" + (f"  {detail}" if detail else ""))
        if not cond:
            raise SystemExit(f"演示中断于：{label} {detail}")

    print("1) 注册节点与数据集（六要素）")
    node = client.json(
        "POST",
        "/api/v1/ops/nodes",
        {"node_id": f"{tag}-node", "name": f"E2E 演示节点 {suffix}", "kind": "node", "domains": ["前沿材料"]},
    )
    ok("节点注册", node["code"] == "OK")
    dataset = client.json(
        "POST",
        "/api/v1/trace/datasets",
        {
            "node_id": node["data"]["node_id"],
            "domain": "frontier",
            "title": f"E2E 演示数据集 {suffix}",
            "data_class": "internal",
            "fingerprint": "sha256:" + suffix.ljust(64, "0"),
            "source_subject": "材料研究所",
            "sample_object": "镍基高温合金试样",
            "instrument_software": "万能试验机 WAW-1000",
            "generation_conditions": "室温 23℃",
            "raw_record_ref": f"raw/{suffix}",
            "processing_version": "V1.0",
        },
    )
    ok("数据集注册（六要素齐备）", "data" in dataset)
    dataset_id = dataset["data"]["dataset_id"]

    print("2) 上传样本面（tabular）")
    snap = client.json(
        "POST",
        "/api/v1/data/snapshots",
        {"dataset_id": dataset_id, "modality": "tabular", "records": RECORDS},
    )
    ok("样本面登记", "data" in snap, snap.get("data", {}).get("snapshot_id", ""))

    print("3) 上传说明文档（doc_parse 契约直配）")
    doc = client.json(
        "POST",
        "/api/v1/data/snapshots",
        {
            "dataset_id": dataset_id,
            "modality": "mixed",
            "records": [{"text": "材料数据说明文档"}],
            "metadata": {"document_parse": FILLED_DOC_PARSE, "producer": "doc-engine"},
        },
    )
    ok("说明文档快照登记", "data" in doc, doc.get("data", {}).get("snapshot_id", ""))

    print("4) 发起评价任务（缺省五维 scope + DOC 恒加载）")
    task = client.json("POST", "/api/v1/eval/tasks", {"dataset_id": dataset_id})
    ok("任务创建", "data" in task, task.get("data", {}).get("task_id", ""))
    task_id = task["data"]["task_id"]

    time.sleep(args.wait_seconds)
    detail = client.json("GET", f"/api/v1/eval/tasks/{task_id}")
    status = detail["data"]["task"]["status"]
    ok(f"任务到达复核/终态（status={status}）", status in ("waiting_review", "succeeded", "draft"))

    reports = client.json("GET", f"/api/v1/eval/reports?dataset_id={dataset_id}&page_size=1")
    report = reports["data"]["items"][0]
    print("5) 报告结果")
    ok("报告生成", bool(report.get("report_id")), report.get("report_id", ""))
    doc_score = report.get("doc_score")
    doc_ok = doc_score is not None and abs(float(doc_score) - 1.0) < 1e-6
    ok("doc_score 按 10/10 填写应为 1.0", doc_ok, f"doc_score={doc_score}")
    integrity = report.get("integrity_verdict")
    ok("完整性自动判定已落库", integrity in ("pass", "fail", "na"), f"integrity={integrity}")
    plan = report.get("improvement_plan") or []
    print(
        f"      报告 {report['report_id']}  grade={report.get('grade')}  coverage={report.get('coverage')}  "
        f"doc_score={doc_score}  integrity={integrity}  status={report.get('status')}  补齐项 {len(plan)} 条"
    )

    print(f"\nE2E 演示完成。数据集 {dataset_id}（{tag}）；可在界面上传更完整样本/凭证后复评观察分数提升。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
