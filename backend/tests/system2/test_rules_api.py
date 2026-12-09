"""購物規則頁 GET /api/rules：透過 MCP Client 讀 rules-rag-mcp 的 Resource。"""

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.mcp_client import McpToolbox
from mcp_servers import rules_rag_server
from mcp_servers.common import ToolDeps
from tests.mcp.rules_fakes import fake_rules_index
from tests.system2.conftest import Api

SECRET = "mcp-test-secret-only-for-pytest-0000"


def client_with_rules(api: Api, username: str):
    client = api.client(username, mcp_internal_secret=SECRET)
    deps = ToolDeps(
        session_factory=lambda: Session(bind=api.engine, expire_on_commit=False), secret=SECRET
    )
    client.app.state.mcp_toolbox = McpToolbox(
        Settings(_env_file=None, mcp_internal_secret=SECRET),
        servers={"rules": rules_rag_server.build_server(deps, index=fake_rules_index())},
    )
    return client


def test_rules_requires_login(api: Api) -> None:
    assert api.client().get("/api/rules").status_code == 401


def test_customer_sees_public_sections_only(api: Api) -> None:
    res = client_with_rules(api, "customer1").get("/api/rules")
    assert res.status_code == 200, res.text
    docs = {d["name"]: d for d in res.json()["documents"]}
    assert set(docs) == {"rules", "pricing"}
    assert len(docs["rules"]["sections"]) > 5
    assert [s["section"] for s in docs["pricing"]["sections"]] == ["四、訂金與台灣配送"]
    assert all(s["audience"] == "public" for d in docs.values() for s in d["sections"])


def test_seller_also_sees_internal_sections(api: Api) -> None:
    res = client_with_rules(api, "admin").get("/api/rules")
    pricing = next(d for d in res.json()["documents"] if d["name"] == "pricing")
    assert any(s["audience"] == "internal" for s in pricing["sections"])


def test_rules_server_down_returns_503(api: Api) -> None:
    client = api.client("customer1", mcp_internal_secret=SECRET)
    client.app.state.mcp_toolbox = McpToolbox(
        Settings(_env_file=None, mcp_internal_secret=SECRET, mcp_rules_port=1),
    )
    res = client.get("/api/rules")
    assert res.status_code == 503
    assert res.json()["code"] == "rules_unavailable"
