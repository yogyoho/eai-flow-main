"""MatEval 只读 MCP 服务（二期设计 §6.4）。

独立进程，不直连数据库：用服务令牌调用 MatEval REST API，只暴露只读工具。
同时支持 stdio（MCP 默认）与 HTTP（`--http 8765`，POST /mcp，GET /health）。

环境变量：
- ``MATEVAL_API_BASE``      后端 API 基址，缺省 ``http://localhost:8040/api/v1``
- ``MATEVAL_INTERNAL_TOKEN`` 服务令牌（X-Internal-Auth）
- ``MATEVAL_MCP_TOKEN``     HTTP 模式要求的 Bearer（可选；留空则仅回环可用）
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

SERVER_INFO = {"name": "mateval", "version": "0.1.0"}
PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "mateval.query_dataset_trust",
        "description": "查询数据集当前生效评价报告的总分、等级、门控与发布时间。",
        "inputSchema": {
            "type": "object",
            "properties": {"dataset_id": {"type": "string"}},
            "required": ["dataset_id"],
        },
    },
    {
        "name": "mateval.list_datasets",
        "description": "列出可见数据集摘要，可按节点或领域过滤。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "node_id": {"type": "string"},
                "domain": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
        },
    },
    {
        "name": "mateval.get_report",
        "description": "获取评价报告摘要与证据链完整性。",
        "inputSchema": {
            "type": "object",
            "properties": {"report_id": {"type": "string"}},
            "required": ["report_id"],
        },
    },
    {
        "name": "mateval.query_reference_value",
        "description": "按领域、材料体系与性能查询标准参考值及来源。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "domain": {"type": "string"},
                "material_system": {"type": "string"},
                "property": {"type": "string"},
            },
            "required": ["domain", "material_system", "property"],
        },
    },
]


class ApiError(RuntimeError):
    pass


def _api_base() -> str:
    return os.environ.get("MATEVAL_API_BASE", "http://localhost:8040/api/v1").rstrip("/")


def _headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    token = os.environ.get("MATEVAL_INTERNAL_TOKEN", "")
    if token:
        headers["X-Internal-Auth"] = token
    return headers


def _request(method: str, path: str, *, params: dict[str, Any] | None = None, body: dict | None = None) -> Any:
    url = _api_base() + path
    if params:
        clean = {k: v for k, v in params.items() if v not in (None, "")}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=_headers(), method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 —— 固定内网基址
            payload = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")
        raise ApiError(f"MatEval API HTTP {exc.code}: {detail[:200]}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ApiError(f"MatEval API 不可达：{exc}") from exc
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


def tool_query_dataset_trust(args: dict[str, Any]) -> Any:
    dataset_id = str(args.get("dataset_id") or "").strip()
    if not dataset_id:
        raise ApiError("dataset_id 必填")
    page = _request("GET", "/eval/reports", params={"dataset_id": dataset_id, "status": "published"})
    items = (page or {}).get("items") or []
    effective = [r for r in items if not r.get("superseded_by")]
    if not effective:
        return {"dataset_id": dataset_id, "report": None, "message": "无生效报告"}
    report = effective[0]
    return {
        "dataset_id": dataset_id,
        "report_id": report.get("report_id"),
        "total_score": report.get("total_score"),
        "grade": report.get("grade"),
        "limited": report.get("limited"),
        "gate_hits": report.get("gate_hits") or [],
        "published_at": report.get("published_at"),
    }


def tool_list_datasets(args: dict[str, Any]) -> Any:
    limit = int(args.get("limit") or 20)
    page = _request(
        "GET",
        "/trace/datasets",
        params={"node_id": args.get("node_id"), "domain": args.get("domain"), "page_size": min(max(limit, 1), 100)},
    )
    return {
        "total": page.get("total"),
        "items": [
            {
                "dataset_id": item.get("dataset_id"),
                "title": item.get("title"),
                "node_id": item.get("node_id"),
                "domain": item.get("domain"),
                "status": item.get("status"),
            }
            for item in (page.get("items") or [])
        ],
    }


def tool_get_report(args: dict[str, Any]) -> Any:
    report_id = str(args.get("report_id") or "").strip()
    if not report_id:
        raise ApiError("report_id 必填")
    data = _request("GET", f"/eval/reports/{report_id}")
    return {
        "report_id": data.get("report_id"),
        "dataset_id": data.get("dataset_id"),
        "total_score": data.get("total_score"),
        "grade": data.get("grade"),
        "coverage": data.get("coverage"),
        "confidence": data.get("confidence"),
        "gate_hits": data.get("gate_hits") or [],
        "evidence_complete": data.get("evidence_complete"),
        "status": data.get("status"),
        "published_at": data.get("published_at"),
    }


def tool_query_reference_value(args: dict[str, Any]) -> Any:
    required = ("domain", "material_system", "property")
    if any(not str(args.get(k) or "").strip() for k in required):
        raise ApiError("domain / material_system / property 必填")
    data = _request(
        "POST",
        "/rel/reference-values/lookup",
        body={k: args[k] for k in required},
    )
    return data


HANDLERS = {
    "mateval.query_dataset_trust": tool_query_dataset_trust,
    "mateval.list_datasets": tool_list_datasets,
    "mateval.get_report": tool_get_report,
    "mateval.query_reference_value": tool_query_reference_value,
}


def handle_rpc(message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    req_id = message.get("id")
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = message.get("params") or {}
        name = str(params.get("name") or "")
        handler = HANDLERS.get(name)
        if handler is None:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"未知工具：{name}"},
            }
        try:
            result = handler(params.get("arguments") or {})
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "isError": False,
                },
            }
        except ApiError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": str(exc)}], "isError": True},
            }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"不支持的方法：{method}"},
    }


def serve_stdio() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle_rpc(message)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


class _Handler(BaseHTTPRequestHandler):
    def _authorized(self) -> bool:
        expected = os.environ.get("MATEVAL_MCP_TOKEN", "")
        if not expected:
            return self.client_address[0] in ("127.0.0.1", "::1")
        return self.headers.get("Authorization", "") == f"Bearer {expected}"

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"status": "ok", "server": SERVER_INFO})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/mcp":
            self._send(404, {"error": "not found"})
            return
        if not self._authorized():
            self._send(401, {"error": "unauthorized"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            message = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send(400, {"jsonrpc": "2.0", "error": {"code": -32700, "message": "parse error"}})
            return
        response = handle_rpc(message)
        self._send(200 if response is not None else 202, response or {})

    def _send(self, status: int, body: dict[str, Any]) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return


def serve_http(port: int) -> None:
    server = ThreadingHTTPServer(("0.0.0.0", port), _Handler)
    print(f"MatEval MCP HTTP 监听 :{port}（POST /mcp，GET /health）", file=sys.stderr)
    server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="MatEval read-only MCP server")
    parser.add_argument("--http", type=int, default=0, metavar="PORT", help="以 HTTP 模式监听端口")
    args = parser.parse_args()
    if args.http:
        serve_http(args.http)
    else:
        serve_stdio()


if __name__ == "__main__":
    main()
