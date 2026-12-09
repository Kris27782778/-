"""rules-rag-mcp：段落切分、內部段落權限、文件沒寫時不硬湊（C5、C7、C8、C10）。

CI 用假的 embedding（tests/mcp/rules_fakes.py）；本機有模型檔時，另外用真的模型跑
tests/mcp/rules_eval.py 的測試題（沒有模型檔就略過，不會在測試時下載）。
"""

import json

import pytest
from mcp.client import Client
from mcp.shared.exceptions import MCPError

from app.core.config import Settings
from app.core.mcp_auth import ACTOR_META_KEY
from app.mcp_client import ResourceReadError
from mcp_servers.rules_index import (
    SECTION_AUDIENCE,
    MemoryVectorStore,
    OnnxEmbedder,
    RulesIndex,
    audience_of,
    expand_query,
    keyword_terms,
    load_sections,
    make_vector_store,
    parse_document,
)
from tests.mcp.conftest import McpEnv, data, error
from tests.mcp.rules_eval import CUSTOMER_ASKS_INTERNAL, QUESTIONS, UNANSWERABLE
from tests.mcp.rules_fakes import RULE_DOCUMENTS, FakeEmbedder, fake_rules_index

pytestmark = pytest.mark.anyio

R = "rules.md#"
P = "pricing.md#"


# ── 文件切段 ──


def test_sections_split_by_heading_with_version() -> None:
    sections = load_sections(RULE_DOCUMENTS, SECTION_AUDIENCE)
    ids = {s.id for s in sections}
    assert R + "四、訂金與付款" in ids
    assert P + "二、國際運費 > 備用重量表（估算，不是物流商實測）" in ids
    rules = next(s for s in sections if s.document == "rules.md")
    assert rules.document_version.startswith("v")
    assert all(s.text.strip() for s in sections)


def test_pricing_is_internal_except_deposit_section() -> None:
    by_id = {s.id: s for s in load_sections(RULE_DOCUMENTS, SECTION_AUDIENCE)}
    assert by_id[P + "四、訂金與台灣配送"].audience == "public"
    assert by_id[P + "一、採購除數（匯率）"].audience == "internal"
    assert by_id[P + "二、國際運費 > 備用重量表（估算，不是物流商實測）"].audience == "internal"
    assert all(s.audience == "public" for s in by_id.values() if s.document == "rules.md")


def test_public_sections_never_mention_margin() -> None:
    """毛利率只寫在 pricing.md 的內部段落；顧客看得到的段落（購物規則頁、規則出處卡）
    都不能提到毛利或毛利率範圍（2026-12-09 決定，C5）。"""
    public = [s for s in load_sections(RULE_DOCUMENTS, SECTION_AUDIENCE) if s.audience == "public"]
    assert public
    for section in public:
        assert "毛利" not in section.text, section.id
        assert "毛利" not in section.section, section.id


def test_audience_rule_inherits_from_parent_heading() -> None:
    rule = {"x.md": ("public", frozenset({"秘密"}))}
    assert audience_of(rule, "x.md", "秘密 > 子段落") == "internal"
    assert audience_of(rule, "x.md", "公開") == "public"
    assert audience_of(rule, "other.md", "秘密") == "public"


def test_preamble_before_first_heading_is_skipped(tmp_path) -> None:
    doc = tmp_path / "t.md"
    doc.write_text("# 標題 v2.1\n\n前言不收\n\n## 一、甲\n\n內容甲\n\n## 二、空的\n", "utf-8")
    sections = parse_document(doc, {})
    assert [s.section for s in sections] == ["一、甲"]
    assert sections[0].document_version == "v2.1"
    assert sections[0].document_title == "標題 v2.1"


def test_keyword_terms_use_bigrams_and_drop_stop_words() -> None:
    assert keyword_terms("訂金與付款") == ["訂金", "金與", "與付", "付款"]
    assert "可以" not in keyword_terms("可以退款嗎")
    assert "musinsa" in keyword_terms("MUSINSA 的衣服")


def test_synonyms_expand_query() -> None:
    assert "退款" in expand_query("可以退錢嗎")
    assert "賣貨便" in expand_query("小七取貨")


# ── 檢索（假 embedding，關鍵字是真的） ──


def test_finds_refund_rule() -> None:
    result = fake_rules_index().search("缺貨的話可以退錢嗎")
    assert result.answered
    assert result.hits[0].section.id == R + "五、缺貨與異常 > 缺貨處理與退款"


def test_unrelated_question_is_not_answered() -> None:
    for query in UNANSWERABLE:
        result = fake_rules_index().search(query)
        assert not result.answered, query
        assert result.hits == []


def test_customer_never_gets_internal_sections() -> None:
    index = fake_rules_index()
    for query in (*CUSTOMER_ASKS_INTERNAL, "採購除數怎麼決定", "唇釉的備用重量是多少"):
        hits = index.search(query, 5).hits
        assert all(h.section.audience == "public" for h in hits), query


def test_seller_can_search_internal_sections() -> None:
    result = fake_rules_index().search("採購除數怎麼決定", include_internal=True)
    assert P + "一、採購除數（匯率）" in [h.section.id for h in result.hits]


def test_k_limits_number_of_hits() -> None:
    assert len(fake_rules_index().search("訂金 尾款 運費 賣貨便", 1).hits) == 1


def test_memory_store_filters_by_audience() -> None:
    store = MemoryVectorStore()
    vectors = FakeEmbedder().embed_passages(["公開段落", "內部段落"])
    store.add(["a", "b"], vectors, ["public", "internal"])
    assert [i for i, _ in store.query(vectors[1], 5, {"public"})] == ["a"]
    assert {i for i, _ in store.query(vectors[1], 5, {"public", "internal"})} == {"a", "b"}


def test_chroma_store_matches_memory_store() -> None:
    """組內選的是 Chroma；本機被擋（例如 Windows 應用程式控制）時略過。"""
    try:
        store = make_vector_store("chroma")
    except ImportError as exc:
        pytest.skip(f"chromadb 無法載入：{exc}")
    sections = load_sections(RULE_DOCUMENTS, SECTION_AUDIENCE)
    chroma = RulesIndex(sections, FakeEmbedder(), store)
    memory = fake_rules_index()
    for query in ("缺貨的話可以退錢嗎", "採購除數怎麼決定"):
        for internal in (False, True):
            a = [h.section.id for h in chroma.search(query, include_internal=internal).hits]
            b = [h.section.id for h in memory.search(query, include_internal=internal).hits]
            assert a == b, (query, internal)


# ── 透過 MCP 呼叫 search_rules ──


async def test_search_rules_requires_login(env: McpEnv) -> None:
    result = await env.call("rules", "search_rules", {"query": "可以退款嗎"})
    assert "not_authenticated" in error(result)


async def test_search_rules_returns_citations(env: McpEnv) -> None:
    out = data(await env.call("rules", "search_rules", {"query": "可以退款嗎"}, as_user=env.an))
    assert out["answered"] is True
    card = out["card"]
    assert card["type"] == "rule_answer"
    assert card["escalated_to_seller"] is False
    first = card["citations"][0]
    assert first["section"] == "五、缺貨與異常 > 缺貨處理與退款"
    assert first["document_version"].startswith("v")
    assert first["excerpt"]


async def test_search_rules_not_found_escalates(env: McpEnv) -> None:
    """C8：文件沒寫就不回答，請 AI 轉給管理者。"""
    out = data(
        await env.call("rules", "search_rules", {"query": "今天台北天氣如何"}, as_user=env.an)
    )
    assert out["answered"] is False
    assert out["card"]["citations"] == []
    assert out["card"]["escalated_to_seller"] is True
    assert "管理者" in out["message"]


async def test_customer_cannot_read_internal_sections_via_tool(env: McpEnv) -> None:
    """C5、C7：顧客查不到範例匯率與毛利率段落。"""
    args = {"query": "採購除數怎麼決定", "k": 5}
    customer = data(await env.call("rules", "search_rules", args, as_user=env.an))
    seller = data(await env.call("rules", "search_rules", args, as_user=env.seller))
    customer_sections = {c["section"] for c in customer["card"]["citations"]}
    seller_sections = {c["section"] for c in seller["card"]["citations"]}
    assert "一、採購除數（匯率）" not in customer_sections
    assert "一、採購除數（匯率）" in seller_sections


async def test_search_rules_validates_arguments(env: McpEnv) -> None:
    assert (await env.call("rules", "search_rules", {"query": ""}, as_user=env.an)).is_error
    result = await env.call("rules", "search_rules", {"query": "退款", "k": 99}, as_user=env.an)
    assert result.is_error


async def test_rules_agent_calls_search_rules_through_toolbox(env: McpEnv) -> None:
    from app.mcp_client import AgentName

    result = await env.toolbox().call_tool(
        AgentName.RULES, "search_rules", {"query": "可以打折嗎"}, actor=env.an
    )
    assert result.ok, result.error
    assert result.data["answered"] is True


# ── 本機有模型檔時：真的模型跑測試題 ──


@pytest.fixture(scope="module")
def real_index() -> RulesIndex:
    settings = Settings(_env_file=None)
    try:
        embedder = OnnxEmbedder.from_pretrained(
            settings.rag_embedding_model,
            settings.rag_model_dir,
            onnx_file=settings.rag_onnx_file,
            tokenizer_file=settings.rag_tokenizer_file,
            download=False,
            pooling=settings.rag_pooling,
            query_prefix=settings.rag_query_prefix,
            passage_prefix=settings.rag_passage_prefix,
        )
    except (FileNotFoundError, ImportError) as exc:
        pytest.skip(f"沒有 embedding 模型檔（第一次啟動 rules-rag-mcp 會下載）：{exc}")
    return RulesIndex(
        load_sections(RULE_DOCUMENTS, SECTION_AUDIENCE), embedder, MemoryVectorStore()
    )


def test_real_model_eval_set(real_index: RulesIndex) -> None:
    hits = 0
    for q in QUESTIONS:
        ids = [h.section.id for h in real_index.search(q.query, 3, include_internal=q.seller).hits]
        hits += any(i in q.expected for i in ids)
    assert hits / len(QUESTIONS) >= 0.9
    for query in UNANSWERABLE:
        assert not real_index.search(query).answered, query
    for query in CUSTOMER_ASKS_INTERNAL:
        assert all(h.section.audience == "public" for h in real_index.search(query).hits)


# ── MCP Resource：整份規則文件（購物規則頁） ──


async def read_rules_resource(env: McpEnv, name: str, as_user=None) -> dict:
    """直接讀 Resource（不經過 McpToolbox），用來測試 Server 本身。"""
    meta = {ACTOR_META_KEY: env.token(as_user)} if as_user is not None else None
    failure: MCPError | None = None
    async with Client(env.server("rules")) as client:
        try:
            result = await client.read_resource(f"rules://documents/{name}", meta=meta)
        except MCPError as exc:  # 在連線裡接住，離開時才不會包成 ExceptionGroup
            failure = exc
    if failure is not None:
        raise failure
    return json.loads(result.contents[0].text)


async def test_rules_resource_is_listed_as_template(env: McpEnv) -> None:
    async with Client(env.server("rules")) as client:
        templates = (await client.list_resource_templates()).resource_templates
    assert [t.uri_template for t in templates] == ["rules://documents/{name}"]


async def test_rules_resource_requires_login(env: McpEnv) -> None:
    with pytest.raises(MCPError, match="not_authenticated"):
        await read_rules_resource(env, "rules")


async def test_rules_resource_unknown_document(env: McpEnv) -> None:
    with pytest.raises(MCPError, match="not_found"):
        await read_rules_resource(env, "secrets", as_user=env.an)


async def test_rules_resource_returns_whole_document(env: McpEnv) -> None:
    doc = await read_rules_resource(env, "rules", as_user=env.an)
    sections = load_sections(RULE_DOCUMENTS, SECTION_AUDIENCE)
    expected = [s for s in sections if s.document == "rules.md"]
    assert doc["document"] == "rules.md"
    assert doc["version"].startswith("v")
    assert [s["section"] for s in doc["sections"]] == [s.section for s in expected]
    # 全文，不是 search_rules 的 600 字摘要
    assert [s["text"] for s in doc["sections"]] == [s.text for s in expected]
    assert doc["sections"][0]["anchor"] == "rules-1"


async def test_rules_resource_hides_internal_sections_from_customers(env: McpEnv) -> None:
    """C5、C7：顧客讀整份文件也拿不到除數、成本公式與毛利率。"""
    customer = await read_rules_resource(env, "pricing", as_user=env.an)
    seller = await read_rules_resource(env, "pricing", as_user=env.seller)
    assert [s["section"] for s in customer["sections"]] == ["四、訂金與台灣配送"]
    assert {s["audience"] for s in customer["sections"]} == {"public"}
    assert "一、採購除數（匯率）" in [s["section"] for s in seller["sections"]]
    # 錨點不分角色：同一段在兩邊的編號相同
    seller_anchor = {s["section"]: s["anchor"] for s in seller["sections"]}
    assert customer["sections"][0]["anchor"] == seller_anchor["四、訂金與台灣配送"]


async def test_citation_anchor_matches_resource_section(env: McpEnv) -> None:
    """規則出處卡的 anchor 連得到購物規則頁的同一段。"""
    out = data(await env.call("rules", "search_rules", {"query": "可以退款嗎"}, as_user=env.an))
    doc = await read_rules_resource(env, "rules", as_user=env.an)
    by_anchor = {s["anchor"]: s["section"] for s in doc["sections"]}
    for citation in out["card"]["citations"]:
        assert by_anchor[citation["anchor"]] == citation["section"]


async def test_customer_asking_quote_flow_gets_no_margin(env: McpEnv) -> None:
    """顧客問報價流程會引到「三、報價流程」，條文與整份文件都不能出現毛利率。"""
    out = data(
        await env.call("rules", "search_rules", {"query": "報價的流程是怎樣"}, as_user=env.an)
    )
    assert "三、報價流程" in [c["section"] for c in out["card"]["citations"]]
    assert all("毛利" not in c["excerpt"] for c in out["card"]["citations"])
    for name in ("rules", "pricing"):
        doc = await read_rules_resource(env, name, as_user=env.an)
        assert all("毛利" not in s["text"] for s in doc["sections"]), name


async def test_toolbox_reads_rules_resource_as_actor(env: McpEnv) -> None:
    toolbox = env.toolbox()
    doc = await toolbox.read_resource("rules://documents/pricing", actor=env.an)
    assert {s["audience"] for s in doc["sections"]} == {"public"}
    with pytest.raises(ResourceReadError, match="not_found"):
        await toolbox.read_resource("unknown://x", actor=env.an)
    with pytest.raises(ResourceReadError, match="not_found"):
        await toolbox.read_resource("rules://documents/secrets", actor=env.an)
