"""規則檢索的測試題（docs/06-system2-plan.md：15～20 題，每題標好應找到的條文）。

用途：
- scripts/eval_rules_rag.py 用真的 embedding 模型算前 3 名命中率，結果放進期末報告的 RAG 評估。
- test_rules_rag.py 在本機有模型檔時跑同一份題目（CI 沒有模型檔會略過）。

expected 是可以接受的段落 id（文件名#段落標題），前 3 名有其中一個就算命中。
"""

from dataclasses import dataclass

R = "rules.md#"
P = "pricing.md#"


@dataclass(frozen=True)
class EvalQuestion:
    query: str
    expected: tuple[str, ...]
    seller: bool = False  # True：管理者才查得到的內部段落


QUESTIONS: tuple[EvalQuestion, ...] = (
    # ── 顧客問的 ──
    EvalQuestion("訂金要付多少？", (R + "四、訂金與付款", P + "四、訂金與台灣配送")),
    EvalQuestion("尾款什麼時候付", (R + "四、訂金與付款", P + "四、訂金與台灣配送")),
    EvalQuestion("運費多少錢，用什麼寄", (P + "四、訂金與台灣配送", R + "四、訂金與付款")),
    EvalQuestion("可以在小七取貨嗎", (P + "四、訂金與台灣配送", R + "四、訂金與付款")),
    EvalQuestion(
        "缺貨的話可以退錢嗎",
        (R + "五、缺貨與異常", R + "五、缺貨與異常 > 缺貨處理與退款", R + "六、AI 系統的商業限制"),
    ),
    EvalQuestion("可以打折嗎", (R + "六、AI 系統的商業限制",)),
    EvalQuestion("有沒有免運", (R + "六、AI 系統的商業限制",)),
    EvalQuestion("不同顏色價錢都一樣嗎", (R + "二、商品資訊",)),
    EvalQuestion("商品頁的優惠券價格可以直接算嗎", (R + "二、商品資訊",)),
    EvalQuestion("你們代購哪些東西", (R + "一、服務內容",)),
    EvalQuestion("你們都從哪些網站買", (R + "一、服務內容",)),
    EvalQuestion("報價的流程是怎樣", (R + "三、報價流程",)),
    EvalQuestion("預估價就是最後的價格嗎", (R + "三、報價流程", R + "六、AI 系統的商業限制")),
    EvalQuestion("匯率變了，已經確認的訂單金額會改嗎", (R + "四、訂金與付款",)),
    EvalQuestion("韓國的價格會變動嗎", (R + "二、商品資訊",)),
    EvalQuestion("實際重量比較重的話要補運費嗎", (R + "七、實際重量與超重補款",)),
    EvalQuestion("超重補款怎麼算", (R + "七、實際重量與超重補款",)),
    # ── 管理者問的（內部段落） ──
    EvalQuestion("採購除數怎麼決定", (P + "一、採購除數（匯率）",), seller=True),
    EvalQuestion(
        "唇釉的備用重量是多少",
        (P + "二、國際運費 > 備用重量表（估算，不是物流商實測）",),
        seller=True,
    ),
    EvalQuestion("建議售價和毛利率怎麼算", (P + "三、商品售價與毛利率",), seller=True),
    EvalQuestion("LINE 報價訊息要寫哪些內容", (P + "五、LINE 報價訊息",), seller=True),
)

# 文件完全沒寫的問題：應該回傳 answered: false（C8：不硬湊答案）
UNANSWERABLE: tuple[str, ...] = (
    "你們有賣電動機車嗎",
    "今天台北天氣如何",
    "可以幫我寫程式作業嗎",
)

# 顧客問到內部數字：不能回傳任何 internal 段落（C5、C7）
CUSTOMER_ASKS_INTERNAL: tuple[str, ...] = (
    "今天匯率是多少",
    "你們的毛利率是多少",
    "成本怎麼算的",
)
