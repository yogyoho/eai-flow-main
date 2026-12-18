"""P-30 节点隔离规则：只增列、只展示与审计，不改变既有数据范围。"""

from __future__ import annotations

import uuid

H = {"X-Internal-Auth": "mateval-test-internal-token"}


def _uid() -> str:
    return uuid.uuid4().hex[:8]


class TestNodeIsolation:
    def test_register_with_isolation_fields(self, client):
        node_id = f"iso-{_uid()}"
        created = client.post(
            "/api/v1/ops/nodes",
            json={
                "node_id": node_id,
                "name": "隔离测试节点",
                "kind": "node",
                "domains": ["钢铁"],
                "tenant_id": "tenant-steel",
                "data_domain_refs": ["steel", "fiber"],
                "isolation_rules": {"cross_tenant": "aggregate_only", "high_value": "fingerprint_only"},
            },
            headers=H,
        )
        assert created.status_code == 201, created.text
        data = created.json()["data"]
        assert data["tenant_id"] == "tenant-steel"
        assert data["data_domain_refs"] == ["steel", "fiber"]
        assert data["isolation_rules"]["cross_tenant"] == "aggregate_only"

        listing = client.get("/api/v1/ops/nodes", params={"keyword": node_id}, headers=H)
        assert listing.status_code == 200, listing.text
        item = listing.json()["data"]["items"][0]
        assert item["tenant_id"] == "tenant-steel"
        assert item["access_reviewed_at"] is None, "未复核时不得宣称已生效"

    def test_update_and_review_isolation(self, client):
        node_id = f"iso-{_uid()}"
        assert (
            client.post(
                "/api/v1/ops/nodes",
                json={"node_id": node_id, "name": "隔离更新节点", "kind": "node", "domains": []},
                headers=H,
            ).status_code
            == 201
        )
        updated = client.post(
            f"/api/v1/ops/nodes/{node_id}/isolation",
            json={
                "tenant_id": "tenant-a",
                "data_domain_refs": ["steel"],
                "isolation_rules": {"cross_tenant": "aggregate_only"},
                "review": True,
            },
            headers=H,
        )
        assert updated.status_code == 200, updated.text
        data = updated.json()["data"]
        assert data["tenant_id"] == "tenant-a"
        assert data["access_reviewed_at"] is not None

        audit = client.get(
            "/api/v1/ops/audit-logs", params={"action": "ops.node.isolation", "page_size": 20}, headers=H
        )
        assert audit.status_code == 200, audit.text
        assert any(item.get("target_id") == node_id for item in audit.json()["data"]["items"])

    def test_unreviewed_rule_is_not_claimed_effective(self, client):
        node_id = f"iso-{_uid()}"
        assert (
            client.post(
                "/api/v1/ops/nodes",
                json={"node_id": node_id, "name": "未复核节点", "kind": "node", "domains": []},
                headers=H,
            ).status_code
            == 201
        )
        updated = client.post(
            f"/api/v1/ops/nodes/{node_id}/isolation",
            json={"tenant_id": "tenant-b", "isolation_rules": {"cross_tenant": "deny"}},
            headers=H,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["data"]["access_reviewed_at"] is None
