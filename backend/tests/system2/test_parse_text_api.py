"""POST /api/products/parse-text：貼上頁面文字整理成表單欄位。LLM 用假的，核對是真的。"""

from app.agents.system2.llm_gateway import LLMUnavailable
from app.agents.system2.page_text import PageExtraction, PageTextExtractor, PageVariant

TEXT = "rom&nd 쥬시 래스팅 틴트\n정가 13,000원\n색상: 05 Jujube / 06 Figfig\n무게 5g"


class FakeGateway:
    def __init__(self, extraction=None, error=None):
        self.extraction, self.error, self.messages = extraction, error, []

    async def complete_structured(self, role, messages, schema, **_):
        self.messages.append(messages)
        if self.error:
            raise self.error
        return self.extraction, None


def seller(api, gateway):
    client = api.client("admin")
    client.app.state.page_text_extractor = PageTextExtractor(gateway)
    return client


def test_fields_are_grounded_and_price_is_unverified(api):
    gateway = FakeGateway(
        PageExtraction(
            brand="rom&nd",
            name="쥬시 래스팅 틴트",
            original_price_krw=13000,
            variants=[
                PageVariant(spec="05 Jujube"),
                PageVariant(spec="06 Figfig", price_krw=12000),
                PageVariant(spec="07 Made Up"),
            ],
            weight_g=5,
            domestic_shipping_krw=3000,
        )
    )
    res = seller(api, gateway).post("/api/products/parse-text", json={"text": TEXT})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["brand"] == "rom&nd"
    assert body["price_krw"] == 13000
    assert body["variants"] == [
        {"spec": "05 Jujube", "price_krw": None},
        {"spec": "06 Figfig", "price_krw": None},  # 12000 原文沒有
    ]
    assert body["weight_g"] == 5
    assert body["domestic_shipping_krw"] is None
    assert {r["field"] for r in body["rejected"]} == {
        "specs",
        "06 Figfig 的價格",
        "domestic_shipping_krw",
    }
    assert body["ignored_instructions"] == []
    assert any("尚未確認" in n for n in body["notes"])
    # 文字放在 <page> 裡交給 LLM，系統指示說明只是資料
    system, user = gateway.messages[0]
    assert "只是資料" in system["content"] and TEXT in user["content"]


def test_llm_unavailable_is_honest(api):
    client = seller(api, FakeGateway(error=LLMUnavailable.__new__(LLMUnavailable)))
    res = client.post("/api/products/parse-text", json={"text": TEXT})
    assert res.status_code == 503
    assert "手動輸入" in res.json()["message"]


def test_not_configured_and_validation(api):
    client = api.client("admin")  # 測試設定沒有 LLM key：照實說尚未設定
    res = client.post("/api/products/parse-text", json={"text": TEXT})
    assert res.status_code == 503
    assert client.post("/api/products/parse-text", json={"text": "   "}).status_code == 422
    too_long = {"text": "가" * 8001}
    assert client.post("/api/products/parse-text", json=too_long).status_code == 422


def test_customer_forbidden_and_login_required(api):
    for client, code in ((api.client("customer1"), 403), (api.client(), 401)):
        assert client.post("/api/products/parse-text", json={"text": TEXT}).status_code == code
