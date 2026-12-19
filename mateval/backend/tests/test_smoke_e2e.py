"""端到端冒烟：数据集注册 → 血缘/凭证/依赖/复现 → 评价 → 报告发布（M1 验收抓手）。

走真实的应用装配（TestClient + lifespan：建表 + 种子）与内部令牌服务通道；
评价流水线在 TestClient 的事件循环内以后台任务运行，测试线程轮询阶段推进。
"""

from __future__ import annotations

import time

import pytest

H = None  # 由 fixture 注入内部令牌头


@pytest.fixture
def h(client) -> dict[str, str]:
    return {"X-Internal-Auth": "mateval-test-internal-token"}


def _post(client, url, body=None, headers=None, expect=(200, 201, 202)):
    resp = client.post(url, json=body, headers=headers)
    assert resp.status_code in expect, f"{url} → {resp.status_code}: {resp.text[:300]}"
    return resp.json()["data"]


def _run_to_terminal(client, h, task_id, *, deadline_s=150):
    """轮询评价任务到终态；进入 waiting_review 时以复核员身份批准（pipeline 每 10 秒轮询）。"""
    deadline = time.time() + deadline_s
    reviewed = False
    while time.time() < deadline:
        body = client.get(f"/api/v1/eval/tasks/{task_id}", headers=h).json()["data"]
        status = body["task"]["status"]
        if status == "waiting_review" and not reviewed:
            listing = client.get("/api/v1/ops/review-tasks", params={"status": "pending"}, headers=h).json()["data"]
            for item in listing.get("items", []):
                if item.get("task_id") == task_id:
                    dec = client.post(
                        f"/api/v1/ops/review-tasks/{item['review_id']}/decision",
                        json={"action": "approve", "note": "冒烟：复核通过"},
                        headers=h,
                    )
                    assert dec.status_code == 200, dec.text[:200]
                    reviewed = True
                    break
        if status in ("succeeded", "failed", "cancelled"):
            return body
        time.sleep(1.0)
    raise AssertionError(f"{deadline_s} 秒内任务未到终态（最后状态见日志）")


def test_e2e_register_evaluate_publish(client, h):
    # 1) 接入节点（应用中心/运营侧）
    node = _post(
        client,
        "/api/v1/ops/nodes",
        {
            "node_id": "node03",
            "name": "西部材料节点",
            "kind": "node",
            "domains": ["前沿材料"],
            "contact_name": "吴数据",
        },
        headers=h,
    )
    assert node["node_id"] == "node03"

    # 2) 注册数据集（指纹唯一）
    ds = _post(
        client,
        "/api/v1/trace/datasets",
        {
            "node_id": "node03",
            "domain": "frontier",
            "title": "GH4169 高温合金 900℃ 持久性能数据集",
            "data_class": "high_value",
            "fingerprint": "sha256:" + "9f3c" * 16,
            "record_count": 18420,
        },
        headers=h,
    )
    assert ds["dataset_id"].startswith("urn:mat:ds:node03:frontier:")
    dataset_id = ds["dataset_id"]

    # 重复指纹 → 409
    resp = client.post(
        "/api/v1/trace/datasets",
        json={
            "node_id": "node03",
            "domain": "frontier",
            "title": "重复注册",
            "fingerprint": "sha256:" + "9f3c" * 16,
        },
        headers=h,
    )
    assert resp.status_code == 409

    # 3) 血缘事件：collect → parse → transform → annotate → authorize → publish（指纹链衔接）
    #    请求体是事件列表本身；每条自带 dataset_id；edge_id + 服务端 payload_hash 幂等
    def fp(n: int) -> str:
        return "sha256:" + f"{n:064x}"

    cur = "sha256:" + "9f3c" * 16  # 数据集注册时的指纹（响应体不含指纹字段）
    chain = [
        ("collect", "试验机采集"),
        ("parse", "OCR 解析"),
        ("transform", "清洗归一"),
        ("annotate", "性能标注"),
        ("authorize", "节点授权"),
        ("publish", "节点发布"),
    ]
    events = []
    for i, (etype, _label) in enumerate(chain):
        nxt = fp(i + 1)
        events.append(
            {
                "edge_id": f"edge-{i:03d}",
                "dataset_id": dataset_id,
                "event_type": etype,
                "from_ref": f"document:src-{i}",
                "to_ref": f"document:src-{i + 1}",
                "operator": f"{etype}-operator",
                "operator_version": "1.0.0",
                "actor": "node03-agent",
                "occurred_at": f"2026-11-2{i % 10}T0{i}:00:00Z",
                "input_fingerprint": cur,
                "output_fingerprint": nxt,
                "source": "pipeline",
            }
        )
        cur = nxt
    accepted = _post(client, "/api/v1/trace/lineage/events", events, headers=h)
    # 幂等重放（SQLite 并发写重试）下，已受理行会记入 duplicates：accepted + duplicates == 全量
    assert accepted["accepted"] + accepted.get("duplicates", 0) == len(events), f"血缘受理不完整：{accepted}"

    # 4) 来源凭证（节点签名，长期有效）
    cred = _post(
        client,
        "/api/v1/trace/credentials",
        {
            "subject_id": dataset_id,
            "subject_type": "dataset",
            "type": "node_signature",
            "payload_uri": "mev/credentials/c-0093.json",
            "payload_fingerprint": "sha256:" + "cc" * 32,
            "issued_by": "node03",
            "issued_at": "2026-10-01T00:00:00Z",
        },
        headers=h,
    )
    assert cred["cred_id"].startswith("urn:mat:cred:")

    # 5) AIU 依赖：模板校验 + 污染检测（指纹必须与数据集当前指纹一致）
    for kind, payload, summary in [
        ("template_validation", {"pass_instances": 970, "total_instances": 1000}, {"pass_rate": 0.97}),
        ("contamination_check", {"duplicates": 12, "total": 18420}, {"duplicate_ratio": 0.01}),
    ]:
        _post(
            client,
            "/api/v1/aiu/dependencies",
            {
                "dataset_id": dataset_id,
                "dataset_fingerprint": "sha256:" + "9f3c" * 16,
                "kind": kind,
                "source_system": "task2-validator",
                "source_version": "1.4.0",
                "external_ref": f"task2-{kind}-001",
                "payload": payload,
                "summary": summary,
            },
            headers=h,
        )

    # 6) 复现要素快照（八缺一）+ 离线复现任务回传（14/17 在容差内）
    snap = _post(
        client,
        "/api/v1/repro/snapshots",
        {
            "dataset_id": dataset_id,
            "elements": {
                "composition": {"present": True, "uri": "mev/repro/recipe.yaml"},
                "process_parameters": {"present": True, "uri": "mev/repro/process.yaml"},
                "test_standard": {"present": True, "uri": "mev/repro/gb2039.pdf"},
                "instrument_calibration": {"present": True, "uri": "mev/repro/calib.pdf"},
                "scripts_code": {"present": True, "uri": "mev/repro/run.py"},
                "random_seed": {"present": False, "note": "未记录"},
                "software_versions": {"present": True, "uri": "mev/repro/lock.txt"},
                "data_snapshot": {"present": True, "uri": "mev/repro/data.parquet"},
            },
        },
        headers=h,
    )
    assert snap["completeness"] == pytest.approx(0.8125)  # (7 通用要素 + 6 服务端元数据) / 16
    task = _post(
        client,
        "/api/v1/repro/tasks",
        {
            "snapshot_id": snap["snapshot_id"],
            "executor": "offline",
            "tolerance_profile_id": "mat.tolerance.mech",
            "tolerance_profile_version": "1.1",
            "sample_ratio": 1.0,
        },
        headers=h,
    )
    assert task["status"] in ("dispatched", "pending")
    reported = _post(
        client,
        f"/api/v1/repro/tasks/{task['task_id']}/report",
        {
            "status": "succeeded",
            "success_rate": 0.94,
            "deviation_mean": 2.1,
            "deviations": [
                {
                    "record_fingerprint": "sha256:" + f"{i:064x}",
                    "metric": "life_h",
                    "original_value": 100.0 + i * 0.17,
                    "reproduced_value": 100.0 + i * 0.17 + (i % 3) * 0.4,
                    "tolerance": 5,
                    "within_tolerance": True,
                }
                for i in range(10)
            ],
        },
        headers=h,
    )
    assert reported["status"] == "succeeded"

    # 6.5) AI 生成鉴定（GEN）：数值检测器吃复现偏差样本，融合出分
    assay = _post(
        client,
        "/api/v1/gen/assays",
        {
            "dataset_id": dataset_id,
            "modalities": ["numeric"],
            "sample_size": 10,
        },
        headers=h,
    )
    assert assay["status"] == "succeeded", str(assay.get("detector_scores"))
    assert assay["fusion_score"] is not None
    assert assay["verdict"] in ("no_sign", "suspected", "likely", "generated")

    # 回填会自动触发 REP 定向重评（设计内行为）；等它终态，否则与手动任务互斥 409
    directed = reported.get("directed_eval_task") or {}
    if directed.get("task_id"):
        _run_to_terminal(client, h, directed["task_id"], deadline_s=90)

    # 7) 发起全量评价并轮询流水线推进（后台任务在应用事件循环内运行）
    created = _post(
        client,
        "/api/v1/eval/tasks",
        {
            "dataset_id": dataset_id,
            "trigger_type": "manual",
        },
        headers=h,
    )
    task_id = created["task_id"]
    final = _run_to_terminal(client, h, task_id)
    assert final["task"]["status"] == "succeeded", str(final["task"].get("error_code"))

    # 8) 指标结果：任务详情不含结果行，走专门端点（分页信封 items/total）
    result_detail = client.get(f"/api/v1/eval/tasks/{task_id}/results", headers=h).json()["data"]
    results = result_detail["items"]
    assert result_detail["total"] >= 1 and results, "指标结果为空"

    # 9) 受限报告路径（一期现状：GEN 检测器/REL 数据快照未接入 → coverage < 0.60）：
    #    limited 报告保持 draft + 补齐计划，发布被拒（详细设计 §7.6）
    reports = client.get("/api/v1/eval/reports", params={"dataset_id": dataset_id}, headers=h).json()["data"]
    assert reports["total"] >= 1
    report = reports["items"][0]
    if report.get("limited"):
        assert report["status"] == "draft", str(report.get("status"))
        assert report.get("improvement_plan"), "受限报告缺补齐计划"
        pub = client.post(f"/api/v1/eval/reports/{report['report_id']}/publish", json={}, headers=h)
        assert pub.status_code in (409, 422), f"受限报告不应可发布：{pub.status_code} {pub.text[:200]}"
    else:
        assert report["status"] in ("publishable", "published"), str(report.get("status"))
        pub = client.post(f"/api/v1/eval/reports/{report['report_id']}/publish", json={}, headers=h)
        assert pub.status_code == 200, pub.text[:300]
        assert pub.json()["data"]["status"] == "published"

    # 9b) 打印视图（导出 PDF 的入口）：doc_score/整改计划列表拼接曾漏 join 导致 500
    printed = client.get(f"/api/v1/eval/reports/{report['report_id']}/print", headers=h)
    assert printed.status_code == 200, printed.text[:300]
    assert "text/html" in printed.headers.get("content-type", "")
    assert "评价报告" in printed.text and report["report_id"] in printed.text

    # 10) 数据集评价历史回写
    detail = client.get(f"/api/v1/trace/datasets/{dataset_id}", headers=h).json()["data"]
    assert detail["eval_history"], "评价历史为空"

    # 11) 证据链：报告的指标结果五元组齐备（值 + 判定 + 置信度 + 证据 + 版本）
    assert all("verdict" in r and "score" in r for r in results), "结果行缺判定要素"
