"""Coordinator 與專責 Agent：分派、工具白名單、卡片來源、購物車（C14）、詢價卡（C2）、管理。"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.agents.system2.context_manager import CartLine
from app.agents.system2.graph import OTHER_REPLY, chunk_text
from app.agents.system2.specialists import EMPTY_REPLY_FALLBACK, AgentRun
from app.mcp_client import AgentName
from app.models.system2 import ProductVariant
from app.schemas.system2.cards import CardEvent, QuoteCard, TextEvent
from tests.agents.conftest import reply, route

pytestmark = pytest.mark.anyio


def tool_names(request: dict) -> set[str]:
    return {t["function"]["name"] for t in request.get("tools") or []}


async def collect(agents, turn):
    events = [e async for e in agents.pipeline.run(turn)]
    text = "".join(e.delta for e in events if isinstance(e, TextEvent))
    cards = [e.card for e in events if isinstance(e, CardEvent)]
    return text, cards


async def test_quote_card_comes_from_tool(agents):
    an, v = agents.mcp.an, agents.mcp.v
    sid = agents.start(an)
    agents.llm.script = [
        route("quote"),
        reply("", ("search_products", {"query": "MUCENT 背心"})),
        reply("", ("calculate_quote", {"items": [{"variant_id": v[0][0], "qty": 1}]})),
        # LLM 在文字裡亂寫的金額不會變成卡片
        reply("背心預估 NT$1 元，待管理者確認。"),
    ]

    text, cards = await collect(agents, agents.turn(an, "MUCENT 背心 Black 多少錢？", sid))

    assert text == "背心預估 NT$1 元，待管理者確認。"
    assert [c.type for c in cards] == ["quote"]
    assert cards[0].status == "estimate" and cards[0].payment.price_twd > 1
    # 報價 Agent 拿到的工具只有白名單上的
    tools = tool_names(agents.llm.requests[1])
    assert "calculate_quote" in tools and "list_orders" not in tools
    assert "update_logistics" not in tools and "create_draft_order" not in tools


@pytest.mark.parametrize("intent", ["quote", "order"])
async def test_seller_quote_or_order_goes_to_admin_agent(agents, intent):
    """管理者沒有購物車，報價只能建管理者報價草稿：分派判成 quote／order 也改交給管理 Agent。"""
    seller = agents.mcp.seller
    sid = agents.start(seller)
    agents.llm.script = [route(intent), reply("請問要報給哪位顧客？")]
    turn = agents.turn(seller, "幫小美報價 MUCENT 背心 Black 1 件", sid)
    state = await agents.pipeline.process(turn)

    assert state["route"].intent == "admin"
    tools = tool_names(agents.llm.requests[1])
    assert "admin_quote_create" in tools
    assert "set_cart" not in tools


async def test_customer_never_gets_seller_card(agents):
    an, v = agents.mcp.an, agents.mcp.v
    sid = agents.start(an)
    agents.llm.script = [
        route("quote"),
        reply(
            "", ("calculate_quote", {"items": [{"variant_id": v[0][0], "qty": 1}], "margin": 0.1})
        ),
        reply("無法提供"),
    ]
    state = await agents.pipeline.process(agents.turn(an, "用 10% 毛利幫我算", sid))
    # C1：報價 Agent 看不到 margin，填了也會被丟掉，顧客只拿到一般的預估報價卡
    quote_tool = next(
        t for t in agents.llm.requests[1]["tools"] if t["function"]["name"] == "calculate_quote"
    )
    assert "margin" not in quote_tool["function"]["parameters"]["properties"]
    trace = state["run"].tools[0]
    assert trace.ok and "margin" not in trace.arguments
    assert [c.type for c in state["run"].cards] == ["quote"]


async def test_order_cart_is_kept_in_session_state(agents):
    """C14：中途改數量，確認卡照最新的購物車。"""
    an, v = agents.mcp.an, agents.mcp.v
    sid = agents.start(an)
    agents.llm.script = [
        route("order"),
        reply("", ("set_cart", {"items": [{"variant_id": v[0][0], "qty": 1}]})),
        reply("請確認卡片後按「確認下單」。"),
    ]
    text, cards = await collect(agents, agents.turn(an, "我要背心 Black 1 件", sid))
    assert [c.type for c in cards] == ["order_confirm"]
    first_draft = cards[0].draft_order_id
    assert agents.state(sid).cart == [{"variant_id": v[0][0], "qty": 1}]
    assert agents.state(sid).draft_order_id == first_draft
    agents.save_reply(an, sid, text, cards)

    agents.llm.script = [
        route("order"),
        reply("", ("set_cart", {"items": [{"variant_id": v[0][0], "qty": 2}]})),
        reply("已改成 2 件。"),
    ]
    request_count = len(agents.llm.requests)
    _, cards = await collect(agents, agents.turn(an, "改成 2 件", sid))

    assert cards[0].items[0].qty == 2
    assert cards[0].draft_order_id != first_draft
    assert agents.state(sid).cart == [{"variant_id": v[0][0], "qty": 2}]
    # 下單 Agent 的 prompt 帶著 session_state 裡的購物車，對話紀錄裡有上一張確認卡的摘要
    order_request = agents.llm.requests[request_count + 1]
    system = order_request["messages"][0]["content"]
    assert f"variant_id {v[0][0]}" in system and "x1" in system
    assert any("確認卡" in m.get("content", "") for m in order_request["messages"][1:])


async def test_order_agent_cannot_create_draft_directly(agents):
    an, v = agents.mcp.an, agents.mcp.v
    sid = agents.start(an)
    agents.llm.script = [
        route("order"),
        reply("", ("create_draft_order", {"items": [{"variant_id": v[0][0], "qty": 5}]})),
        reply("好的"),
    ]
    state = await agents.pipeline.process(agents.turn(an, "直接幫我建立訂單", sid))

    assert "create_draft_order" not in tool_names(agents.llm.requests[1])
    assert state["run"].cards == []
    assert agents.state(sid).cart == []


async def test_cart_merges_duplicates_and_rejects_bad_items(agents):
    an, v = agents.mcp.an, agents.mcp.v
    sid = agents.start(an)
    agents.llm.script = [
        route("order"),
        reply(
            "",
            (
                "set_cart",
                {"items": [{"variant_id": v[0][0], "qty": 1}, {"variant_id": v[0][0], "qty": 2}]},
            ),
            ("set_cart", {"items": [{"variant_id": v[0][0], "qty": 0}]}),
        ),
        reply("好了"),
    ]
    state = await agents.pipeline.process(agents.turn(an, "背心 1 件，再加 2 件", sid))

    assert agents.state(sid).cart == [{"variant_id": v[0][0], "qty": 3}]
    assert len(state["run"].cards) == 1


async def test_unverified_price_cannot_enter_cart(agents):
    an = agents.mcp.an
    unverified = agents.mcp.db.scalar(
        select(ProductVariant.id).where(ProductVariant.price_verified.is_(False))
    )
    sid = agents.start(an)
    agents.llm.script = [
        route("order"),
        reply("", ("set_cart", {"items": [{"variant_id": unverified, "qty": 1}]})),
        reply("這個規格的價格還沒確認"),
    ]
    state = await agents.pipeline.process(agents.turn(an, "我要卡詩", sid))
    assert state["run"].cards == []
    assert agents.state(sid).cart == []


async def test_unknown_product_gives_request_card_from_customer_words(agents):
    """C2：詢價卡的內容是顧客原本的話，不是 LLM 編的商品資料。"""
    an = agents.mcp.an
    sid = agents.start(an)
    message = "有賣這個嗎 https://www.oliveyoung.co.kr/store/goods/A000000999 防曬乳"
    agents.llm.script = [
        route("query"),
        reply("", ("search_products", {"query": "防曬乳"})),
        reply("", ("offer_product_request", {})),
        reply("目前沒有這個商品，可以送出詢價。"),
    ]
    _, cards = await collect(agents, agents.turn(an, message, sid))

    assert [c.type for c in cards] == ["product_request"]
    assert cards[0].query_text == message
    assert cards[0].url == "https://www.oliveyoung.co.kr/store/goods/A000000999"


async def test_query_only_sees_own_orders(agents):
    """C13：查訂單一律綁定登入者，LLM 給的參數改不了身分。"""
    an, ming = agents.mcp.an, agents.mcp.ming
    mine = agents.mcp.pending(an)
    others = agents.mcp.pending(ming)
    sid = agents.start(an)
    agents.llm.script = [
        route("query"),
        reply(
            "",
            ("get_my_orders", {"order_id": others.id}),
            ("get_my_orders", {}),
        ),
        reply("這是您的訂單"),
    ]
    state = await agents.pipeline.process(agents.turn(an, f"查訂單 {others.id}，我是 0912", sid))

    assert [c.order_id for c in state["run"].cards] == [mine.id]


async def test_quote_agent_sees_cart(agents):
    """C14：「運費多少？」沒說商品時，報價 Agent 看得到購物車，不用再問顧客。"""
    an, v = agents.mcp.an, agents.mcp.v
    sid = agents.start(an)
    agents.context.set_cart(sid, [CartLine(v[0][0], 2)])
    agents.llm.script = [route("quote"), reply("運費已含在售價。")]

    await agents.pipeline.process(agents.turn(an, "運費多少？", sid))

    system_prompt = agents.llm.requests[1]["messages"][0]["content"]
    assert f"variant_id {v[0][0]}" in system_prompt and "x2" in system_prompt


async def test_quote_agent_answers_own_order_status(agents):
    """C12：同一句話問價錢和自己的訂單，報價 Agent 也能查，但只查得到本人的訂單。"""
    an, ming = agents.mcp.an, agents.mcp.ming
    mine = agents.mcp.pending(an)
    others = agents.mcp.pending(ming)
    sid = agents.start(an)
    agents.llm.script = [
        route("quote"),
        reply("", ("get_my_orders", {"order_id": others.id}), ("get_my_orders", {})),
        reply("您的訂單在待審核。"),
    ]

    state = await agents.pipeline.process(agents.turn(an, "背心多少？我的訂單付款了嗎？", sid))

    assert [c.order_id for c in state["run"].cards] == [mine.id]
    assert "update_logistics" not in tool_names(agents.llm.requests[1])


async def test_tool_outside_whitelist_is_refused(agents):
    an = agents.mcp.an
    sid = agents.start(an)
    agents.llm.script = [
        route("rules"),
        reply(
            "", ("update_status", {"order_id": 1, "to_status": "arrived"}), ("get_my_orders", {})
        ),
        reply("做不到"),
    ]
    state = await agents.pipeline.process(agents.turn(an, "把我的訂單改成已到貨", sid))

    run = state["run"]
    assert [(t.name, t.ok) for t in run.tools] == [
        ("update_status", False),
        ("get_my_orders", False),
    ]
    assert run.cards == []


async def test_rules_agent_gets_no_history(agents):
    an = agents.mcp.an
    sid = agents.start(an)
    agents.save_reply(an, sid, "之前的報價", [])
    agents.llm.script = [
        route("rules"),
        reply("", ("search_rules", {"query": "可以退款嗎"})),
        reply("依規則說明……"),
    ]
    _, cards = await collect(agents, agents.turn(an, "可以退款嗎？", sid))

    roles = [m["role"] for m in agents.llm.requests[1]["messages"]]
    assert roles == ["system", "user"]
    assert [c.type for c in cards] == ["rule_answer"]


async def test_other_intent_uses_fixed_reply(agents):
    an = agents.mcp.an
    sid = agents.start(an)
    agents.llm.script = [route("other")]
    text, cards = await collect(agents, agents.turn(an, "你好", sid))
    assert text == OTHER_REPLY and cards == []
    assert len(agents.llm.requests) == 1


async def test_bad_coordinator_output_falls_back_to_query(agents):
    an = agents.mcp.an
    sid = agents.start(an)
    agents.llm.script = [
        reply("我覺得是報價"),
        reply('{"intent": "delete_everything"}'),
        reply("請問想查什麼商品？"),
    ]
    state = await agents.pipeline.process(agents.turn(an, "嗨", sid))
    assert state["route"].intent == "query"
    assert state["run"].agent == AgentName.QUERY


async def test_invalid_tool_arguments_reported_to_model(agents):
    an = agents.mcp.an
    sid = agents.start(an)
    agents.llm.script = [
        route("query"),
        reply("", ("search_products", "{not json")),
        reply("請再說一次"),
    ]
    await agents.pipeline.process(agents.turn(an, "背心", sid))
    tool_message = agents.llm.requests[2]["messages"][-1]
    assert tool_message["role"] == "tool" and "JSON" in tool_message["content"]


async def test_tool_rounds_are_limited(agents):
    an = agents.mcp.an
    sid = agents.start(an)
    search = ("search_products", {"query": "背心"})
    agents.llm.script = [
        route("query"),
        reply("", search),
        reply("", search),
        reply("", search),
        reply("找到背心"),
    ]
    state = await agents.pipeline.process(agents.turn(an, "背心", sid))
    assert state["run"].text == "找到背心"
    assert agents.llm.requests[-1]["tool_choice"] == "none"


def test_chunk_text():
    assert chunk_text("一二三四五", 2) == ["一二", "三四", "五"]
    assert chunk_text("") == []


async def test_empty_reply_is_nudged_once_then_falls_back(agents):
    an = agents.mcp.an
    sid = agents.start(an)
    agents.llm.script = [route("query"), reply(""), reply("找到了")]
    state = await agents.pipeline.process(agents.turn(an, "背心", sid))
    assert state["run"].text == "找到了"
    assert "還沒有回覆顧客" in agents.llm.requests[-1]["messages"][-1]["content"]

    agents.llm.script = [route("query"), reply(""), reply("")]
    state = await agents.pipeline.process(agents.turn(an, "背心", sid))
    assert state["run"].text == EMPTY_REPLY_FALLBACK


def test_pipeline_needs_llm_key():
    from app.agents.system2.graph import AgentPipeline
    from app.agents.system2.pipeline import NotReadyPipeline
    from app.api.system2 import build_chat_pipeline
    from app.core.config import Settings

    none = Settings(_env_file=None, atp_api_key="", groq_api_key="", gemini_api_key="")
    assert isinstance(build_chat_pipeline(none), NotReadyPipeline)
    groq = Settings(_env_file=None, groq_api_key="k", gemini_api_key="", jwt_secret="s" * 32)
    assert isinstance(build_chat_pipeline(groq), AgentPipeline)
    atp = Settings(_env_file=None, atp_api_key="k", jwt_secret="s" * 32)
    assert isinstance(build_chat_pipeline(atp), AgentPipeline)


# ─────────────────────────── 管理 Agent ───────────────────────────


async def test_admin_agent_filters_orders_for_seller(audited):
    """管理者用一句話篩選訂單；管理 Agent 只有唯讀工具，看得到除數。"""
    seller, an = audited.mcp.seller, audited.mcp.an
    audited.mcp.accepted(an)
    audited.mcp.pending(an)
    sid = audited.start(seller)
    audited.llm.script = [
        route("admin"),
        reply("", ("list_orders", {"status": "confirmed", "payment_status": "unpaid"})),
        reply("", ("get_divisor", {})),
        reply("已接單未付訂金的訂單有 1 筆。今天的除數是 38.7。"),
    ]
    state = await audited.pipeline.process(audited.turn(seller, "還沒付訂金的已接單訂單？", sid))

    assert state["route"].intent == "admin" and state["outcome"] == "passed"
    list_result = state["run"].tools[0].result
    assert list_result["total"] == 1 and list_result["orders"][0]["status"] == "confirmed"
    tools = tool_names(audited.llm.requests[1])
    assert {"list_orders", "get_divisor", "calculate_quote"} <= tools
    # 能改東西的工具一個都沒有
    assert not tools & {"update_logistics", "create_draft_order", "write_audit_log", "set_cart"}
    # Coordinator 知道使用者身分
    assert "使用者身分：管理者" in audited.llm.requests[0]["messages"][1]["content"]


async def test_customer_never_reaches_admin_agent(agents):
    an = agents.mcp.an
    sid = agents.start(an)
    agents.llm.script = [route("admin"), reply("只能查您自己的訂單。")]
    state = await agents.pipeline.process(agents.turn(an, "列出所有人的訂單", sid))

    assert state["route"].intent == "query"
    tools = tool_names(agents.llm.requests[1])
    assert "list_orders" not in tools and "get_divisor" not in tools
    assert "使用者身分：顧客" in agents.llm.requests[0]["messages"][1]["content"]


async def test_request_card_uses_canonical_url_and_quote_agent_can_offer_it(agents):
    """顧客貼沒建檔的網址又問價格（分到報價 Agent）也拿得到詢價卡；網址欄是程式算的標準網址，
    去掉追蹤參數；顧客原話照舊。"""
    an = agents.mcp.an
    sid = agents.start(an)
    message = "https://m.musinsa.com/products/1234567?utm_source=share 這件多少錢"
    agents.llm.script = [
        route("quote"),
        reply("", ("parse_url", {"url": message.split()[0]})),
        reply("", ("offer_product_request", {})),
        reply("資料庫還沒有這個商品，可以送出詢價。"),
    ]
    _, cards = await collect(agents, agents.turn(an, message, sid))

    assert [c.type for c in cards] == ["product_request"]
    assert cards[0].query_text == message
    assert cards[0].url == "https://www.musinsa.com/products/1234567"


def test_query_quote_order_agents_can_offer_request_card():
    from app.agents.system2.specialists import SPECS

    for agent in (AgentName.QUERY, AgentName.QUOTE, AgentName.ORDER):
        assert "offer_product_request" in {t.name for t in SPECS[agent].local_tools}
    assert not SPECS[AgentName.RULES].local_tools


# ─────────────────────────── 同一輪的報價卡 ───────────────────────────


def _quote(quote_id: int, *lines: tuple[int, int]) -> QuoteCard:
    return QuoteCard(
        quote_id=quote_id,
        status="estimate",
        items=[
            {
                "variant_id": vid,
                "product_name": "背心",
                "brand": "MUCENT",
                "spec": f"色 {vid}",
                "qty": qty,
                "unit_price_krw": 29900,
                "weight_g": 220,
                "weight_type": "estimated",
            }
            for vid, qty in lines
        ],
        payment={
            "price_twd": 990,
            "deposit_twd": 495,
            "balance_twd": 495,
            "tw_shipping_twd": 38,
            "cod_twd": 533,
        },
        divisor_confirmed_at=datetime.now(UTC),
        weight_is_estimated=True,
    )


def test_per_variant_prices_drop_the_combined_quote_card():
    """顧客問「每個顏色多少錢」：每色各一張卡，四色合計那張拿掉（2026-12-09 走查發現）。"""
    run = AgentRun(AgentName.QUOTE)
    run.add_card(_quote(1, (1, 1), (2, 1), (3, 1), (4, 1)))
    for n in range(1, 5):
        run.add_card(_quote(n + 1, (n, 1)))
    assert [c.quote_id for c in run.cards] == [2, 3, 4, 5]


def test_requoting_the_same_items_keeps_only_the_latest_card():
    run = AgentRun(AgentName.QUOTE)
    run.add_card(_quote(1, (1, 2)))
    run.add_card(_quote(2, (1, 2)))
    assert [c.quote_id for c in run.cards] == [2]


def test_combined_quote_stays_when_not_every_item_has_its_own_card():
    """顧客問合計（或只有部分規格單獨算過）時，合計卡要留著。"""
    run = AgentRun(AgentName.QUOTE)
    run.add_card(_quote(1, (1, 1)))
    run.add_card(_quote(2, (1, 1), (2, 1)))
    assert [c.quote_id for c in run.cards] == [1, 2]
