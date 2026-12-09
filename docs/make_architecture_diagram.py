"""產生 System 2 架構圖（docs/architecture-system2.svg）。

用法（在專案根目錄）：
    python docs/make_architecture_diagram.py docs/architecture-system2.svg
    python docs/make_architecture_diagram.py docs/architecture-system2-en.svg en   # 英文版（海報、報告用）

PNG 用瀏覽器把 SVG 以 2 倍解析度截圖（3200×2520），例如 Edge／Chrome 的 headless 模式：
    msedge --headless=new --force-device-scale-factor=2 --window-size=1600,1260         --screenshot=docs/architecture-system2.png <包住 SVG 的 HTML 檔>
"""

import sys
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(sys.argv[1])
LANG = sys.argv[2] if len(sys.argv) > 2 else "zh"
W, H = 1600, 1260
FONT = "'Noto Sans TC','Microsoft JhengHei','PingFang TC','Heiti TC',sans-serif"
MONO = "'Cascadia Mono','Consolas','Menlo',monospace"

C = {
    "fe": ("#EEF4FF", "#3B6FD8"),
    "be": ("#F4F6F9", "#475569"),
    "ag": ("#F6F1FF", "#7C3AED"),
    "au": ("#FFF1F2", "#E11D48"),
    "mc": ("#ECFDF5", "#059669"),
    "da": ("#FFFBEB", "#B45309"),
}
INK, SUB = "#0F172A", "#475569"

# 英文版的文字（海報與期末報告用英文）。中文版改了文字，這裡也要跟著改，否則產生英文版時會報錯
EN = {
    "Cherry Pick.ver AI　System 2 系統架構": "Cherry Pick.ver AI — System 2 Architecture",
    "韓國代購智慧購物與營運代理系統｜Multi-Agent + MCP + Audit Agent":
        "Smart Shopping & Operations Agent for Korean Proxy Buying  |  Multi-Agent + MCP + Audit Agent",
    "前端　Next.js": "Frontend　Next.js",
    ":3000　不寫商業邏輯、不直接呼叫 LLM": ":3000　no business logic, never calls the LLM",
    "顧客": "Customer",
    "商品牆（圖片、預估價）・購物車和 AI 共用・AI 客服（預設收起）":
        "Storefront (photos, estimates) · cart shared with AI · AI chat (collapsed)",
    "我的訂單・上傳匯款證明・確認報價連結・通知・購物規則":
        "My orders · transfer proof · quote confirmation link · notifications · rules",
    "管理者後台": "Admin Console",
    "總覽・AI 報價助手・訂單審核與鎖價・付款核對與超重補款":
        "Dashboard · AI Quotation Assistant · order review & price lock · payments & surcharges",
    "物流與集運批次・缺貨與退款・商品與庫存・新商品詢價・驗證日誌":
        "Shipments & batches · stock-outs & refunds · catalog & stock · requests · audit logs",
    "REST（JSON）・聊天用 SSE 串流・登入 cookie": "REST (JSON) · SSE chat streaming · login cookie",
    "後端　FastAPI": "Backend　FastAPI",
    "登入與角色權限": "Auth & Roles",
    "JWT、顧客／管理者": "JWT, customer / admin",
    "速率限制・請求紀錄": "Rate Limits · Request Logs",
    "每分鐘次數、登入、聊天": "Per minute, login, chat",
    "訂單、付款、物流、報價、商品、詢價": "Orders, payments, shipping, quotes",
    "Services（商業規則唯一來源）": "Services (single source of rules)",
    "計價、狀態、權限、付款、補款、批次": "Pricing, states, permissions, surcharges, batches",
    "聊天訊息交給 Agent 層": "Chat messages go to the Agent layer",
    "Agent 層　LangGraph（在後端行程內）": "Agent Layer　LangGraph (inside the backend process)",
    "判斷這句話交給誰": "Routes each message",
    "不回答、不拿任何工具": "No answers, no tools",
    "報價 Agent": "Quote Agent",
    "預估價、訂金、運費": "Estimates, deposits",
    "下單 Agent": "Order Agent",
    "整理購物車、確認卡": "Cart & confirm card",
    "查詢 Agent": "Query Agent",
    "商品、本人訂單、詢價卡": "Products, own orders",
    "規則 Agent": "Rules Agent",
    "依文件回答、附出處": "Answers with sources",
    "管理 Agent": "Admin Agent",
    "AI 報價助手（草稿）": "AI quote drafts",
    "專責 Agent：每個只拿得到白名單裡的工具，看不到建立訂單、改訂單狀態的工具":
        "Each specialist gets only whitelisted tools — never order creation or status changes",
    "通過": "Pass",
    "回覆使用者": "Reply",
    "不通過 → 退回重做一次 → 再失敗回安全訊息": "Fail → retry once → then a safe message",
    "LLM Gateway　ATP Token（主要／備用模型自動切換）":
        "LLM Gateway　ATP Token (automatic primary / backup failover)",
    "GPT：Coordinator、專責 Agent　｜　Gemini：Audit Agent（不同家，才是獨立驗證）":
        "GPT: Coordinator & specialists　|　Gemini: Audit Agent (different vendor = independent check)",
    "工具白名單（每個 Agent 只能呼叫允許的工具）・登入者身分由後端簽成短時效通行證放在 _meta（LLM 看不到也填不了）":
        "Per-agent tool whitelist · the backend signs the user's identity into a short-lived token"
        " in _meta (the LLM can't see or set it)",
    "streamable HTTP，每個 Server 是獨立行程・後端另外讀 Resource（購物規則頁，不交給 LLM）":
        "streamable HTTP; each server runs as its own process · the backend also reads Resources (Shopping Rules page, never given to the LLM)",
    "（購物規則頁，依角色過濾）": "(rules page, filtered by role)",
    "6 個 MCP Server": "6 MCP Servers",
    "上架商品、確認價格、網址辨識": "Listed products, prices, URL match",
    "報價、付款、補款、管理者報價草稿": "Quotes, payments, admin drafts",
    "採購除數與歷史（顧客看不到數字）": "FX divisor & history (hidden)",
    "草稿與本人訂單": "Drafts & own orders",
    "update_logistics（不給 Agent）": "update_logistics (no agent)",
    "Audit 專用：驗算、權限、日誌": "Audit only: checks & logs",
    "規則條文與出處": "Rules with citations",
    "SQLite　backend/data/system2.db": "SQLite　backend/data/system2.db",
    "商品與規格（官網來源、查詢時間、圖片、上架、庫存狀態）・顧客（模擬）・購物車與草稿・訂單與狀態歷程":
        "Products & variants (source URL, fetch time, photo, listing, stock status) · customers (mock) · carts & drafts ·"
        " orders & status history",
    "報價與管理者報價・顧客確認連結・匯款證明・實際重量與補款・集運批次與分攤・通知・驗證日誌":
        "Quotes & admin quotes · confirmation links · transfer proofs · actual weights & surcharges ·"
        " shipment batches · notifications · audit logs",
    "Alembic 管理版本；正式環境改 SYSTEM2_DATABASE_URL 即可換 PostgreSQL":
        "Alembic migrations; set SYSTEM2_DATABASE_URL to switch to PostgreSQL in production",
    "規則檢索": "Rules Search",
    "rules.md・pricing.md": "rules.md · pricing.md",
    "Chroma（行程內）": "Chroma (in-process)",
    "e5-small（ONNX）＋關鍵字": "e5-small (ONNX) + keywords",
    "後台按鈕直接呼叫 Services，不經過 AI": "Admin buttons call Services directly, no AI",
    "身分不由 LLM 決定": "Identity never comes from the LLM",
    "user_id 與角色一律來自登入，由後端帶進 MCP 工具": "user_id and role come only from the login session",
    "寫入要人按按鈕確認": "Writes need a human click",
    "AI 只寫草稿；下單、接單、報價、補款、退款都要人按": "AI only drafts; orders, quotes, refunds are human clicks",
    "規則只寫在一個地方": "Rules live in one place",
    "計價、狀態流程、權限在 services，MCP 與後台共用": "Pricing, states, permissions in services, shared by MCP & admin",
}

# Audit Agent 方框內的說明，英文較長，行數不同
AUDIT_LINES = {
    "zh": ["程式檢查（每次）：金額出處、", "報價重算、內部數字、預估價、", "重量、庫存、付款帳號、擁有者、", "確認卡、不可宣稱做不到的事", "AI 檢查（需要時）：Gemini"],
    "en": ["Code checks (every reply):", "amounts, re-quote, leaks,", "weight, stock, accounts,", "owner, cart, false claims", "AI check (when needed): Gemini"],
}[LANG]


def tr(s):
    """英文版時把中文換成 EN 裡的英文；沒有翻譯的中文直接報錯，避免英文版混進中文。"""
    if LANG == "zh":
        return s
    if s in EN:
        return EN[s]
    if any("\u4e00" <= ch <= "\u9fff" for ch in s):
        raise KeyError(f"英文版缺少翻譯：{s}")
    return s
out: list[str] = []


def rect(x, y, w, h, fill, stroke, r=12, sw=1.6, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="{sw}"{d}/>'
    )


def text(x, y, s, size=16, weight=400, color=INK, anchor="start", font=FONT):
    out.append(
        f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" font-weight="{weight}" '
        f'fill="{color}" text-anchor="{anchor}">{escape(tr(s))}</text>'
    )


def arrow(x1, y1, x2, y2, color="#64748B", sw=2, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{sw}"'
        f'{d} marker-end="url(#ah)"/>'
    )


def path(d, color="#64748B", sw=2, dash=None):
    ds = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{ds} '
        f'marker-end="url(#ah)"/>'
    )


def card(x, y, w, h, key, title, lines, title_size=17, line_size=13.5, mono=False):
    fill, stroke = C[key]
    rect(x, y, w, h, "#FFFFFF", stroke, r=10, sw=1.4)
    text(x + w / 2, y + 26, title, title_size, 700, INK, "middle")
    for i, ln in enumerate(lines):
        text(x + w / 2, y + 50 + i * 20, ln, line_size, 400, SUB, "middle", MONO if mono else FONT)


def layer(x, y, w, h, key, label, note=""):
    fill, stroke = C[key]
    rect(x, y, w, h, fill, stroke, r=16, sw=1.8)
    text(x + 20, y + 30, label, 19, 700, stroke)
    if note:
        text(x + w - 20, y + 30, note, 14, 400, SUB, "end")


# ── 標題 ──
text(W / 2, 48, "Cherry Pick.ver AI　System 2 系統架構", 30, 700, INK, "middle")
text(
    W / 2, 78,
    "韓國代購智慧購物與營運代理系統｜Multi-Agent + MCP + Audit Agent",
    16, 400, SUB, "middle",
)

# ── 前端 ──
layer(50, 100, 1500, 112, "fe", "前端　Next.js", ":3000　不寫商業邏輯、不直接呼叫 LLM")
card(270, 112, 600, 88, "fe", "顧客", ["商品牆（圖片、預估價）・購物車和 AI 共用・AI 客服（預設收起）", "我的訂單・上傳匯款證明・確認報價連結・通知・購物規則"])
card(900, 112, 630, 88, "fe", "管理者後台", ["總覽・AI 報價助手・訂單審核與鎖價・付款核對與超重補款", "物流與集運批次・缺貨與退款・商品與庫存・新商品詢價・驗證日誌"])

arrow(800, 212, 800, 246)
text(812, 235, "REST（JSON）・聊天用 SSE 串流・登入 cookie", 13.5, 400, SUB)

# ── 後端 ──
layer(50, 248, 1500, 112, "be", "後端　FastAPI", ":8000")
chips = [
    ("登入與角色權限", ["JWT、顧客／管理者"]),
    ("速率限制・請求紀錄", ["每分鐘次數、登入、聊天"]),
    ("REST API", ["訂單、付款、物流、報價、商品、詢價"]),
    ("Services（商業規則唯一來源）", ["計價、狀態、權限、付款、補款、批次"]),
]
cx = 270
for i, (t, ls) in enumerate(chips):
    w = 280 if i < 3 else 360
    card(cx, 262, w, 86, "be", t, ls, title_size=16)
    cx += w + 20

# 聊天 → Agent 層
arrow(500, 360, 500, 404)
text(512, 390, "聊天訊息交給 Agent 層", 13.5, 400, SUB)

# ── Agent 層 ──
layer(50, 406, 1500, 262, "ag", "Agent 層　LangGraph（在後端行程內）")
card(80, 456, 230, 90, "ag", "Coordinator", ["判斷這句話交給誰", "不回答、不拿任何工具"])
arrow(310, 500, 352, 500, C["ag"][1])

specs = [
    ("報價 Agent", ["預估價、訂金、運費"]),
    ("下單 Agent", ["整理購物車、確認卡"]),
    ("查詢 Agent", ["商品、本人訂單、詢價卡"]),
    ("規則 Agent", ["依文件回答、附出處"]),
    ("管理 Agent", ["AI 報價助手（草稿）"]),
]
sx = 356
for t, ls in specs:
    card(sx, 456, 150, 78, "ag", t, ls, title_size=16, line_size=12.5)
    sx += 160
text(756, 556, "專責 Agent：每個只拿得到白名單裡的工具，看不到建立訂單、改訂單狀態的工具", 13.5, 400, SUB, "middle")

arrow(1152, 495, 1192, 495, C["au"][1], sw=2.4)
# Audit
rect(1196, 448, 220, 138, "#FFFFFF", C["au"][1], r=10, sw=2.2)
text(1306, 474, "Audit Agent", 17, 700, C["au"][1], "middle")
for i, ln in enumerate(AUDIT_LINES):
    text(1306, 497 + i * 19, ln, 12.5, 400, SUB, "middle")

arrow(1416, 495, 1446, 495, C["au"][1], sw=2.4)
rect(1450, 456, 86, 78, "#FFFFFF", C["au"][1], r=10, sw=1.4)
text(1493, 487, "通過", 15, 700, INK, "middle")
text(1493, 508, "回覆使用者", 12.5, 400, SUB, "middle")
text(1306, 606, "不通過 → 退回重做一次 → 再失敗回安全訊息", 13, 600, C["au"][1], "middle")

# LLM Gateway
rect(356, 590, 790, 60, "#FFFFFF", C["ag"][1], r=10, sw=1.4, dash="6 4")
text(751, 615, "LLM Gateway　ATP Token（主要／備用模型自動切換）", 16, 700, INK, "middle")
text(
    751, 638,
    "GPT：Coordinator、專責 Agent　｜　Gemini：Audit Agent（不同家，才是獨立驗證）",
    13.5, 400, SUB, "middle",
)

# ── MCP Client ──
arrow(756, 668, 756, 694, C["mc"][1])
rect(50, 696, 1500, 56, C["mc"][0], C["mc"][1], r=12, sw=1.8)
text(70, 722, "MCP Client", 18, 700, C["mc"][1])
text(
    200, 722,
    "工具白名單（每個 Agent 只能呼叫允許的工具）・登入者身分由後端簽成短時效通行證放在 _meta（LLM 看不到也填不了）",
    14, 400, INK,
)
text(200, 742, "streamable HTTP，每個 Server 是獨立行程・後端另外讀 Resource（購物規則頁，不交給 LLM）", 13, 400, SUB)

arrow(800, 752, 800, 784, C["mc"][1])

# ── 6 個 MCP Server ──
text(70, 780, "6 個 MCP Server", 18, 700, C["mc"][1])
servers = [
    ("product-mcp", ":8101", "上架商品、確認價格、網址辨識", ["search_products", "get_variants", "check_variant", "parse_url"]),
    ("pricing-mcp", ":8102", "報價、付款、補款、管理者報價草稿", ["calculate_quote", "calculate_payment", "get_payment_info", "calculate_overweight_surcharge", "allocate_batch_shipping", "admin_quote_create/update/get"]),
    ("fx-mcp", ":8103", "採購除數與歷史（顧客看不到數字）", ["get_divisor", "get_divisor_history"]),
    ("order-mcp", ":8104", "草稿與本人訂單", ["create_draft_order", "get_my_orders", "list_orders", "update_logistics（不給 Agent）"]),
    ("verify-mcp", ":8106", "Audit 專用：驗算、權限、日誌", ["verify_quote", "verify_admin_quote", "verify_surcharge", "check_permission", "check_state_transition", "write_audit_log"]),
    ("rules-rag-mcp", ":8105", "規則條文與出處", ["search_rules", "Resource:", "rules://documents/{name}", "（購物規則頁，依角色過濾）"]),
]
bw, gap = 236, 16.8
centers = []
for i, (name, port, desc, tools) in enumerate(servers):
    x = 50 + i * (bw + gap)
    rect(x, 792, bw, 180, "#FFFFFF", C["mc"][1], r=10, sw=1.4)
    text(x + bw / 2, 818, f"{name}  {port}", 16, 700, INK, "middle")
    text(x + bw / 2, 840, desc, 13, 600, C["mc"][1], "middle")
    for j, t in enumerate(tools):
        text(x + bw / 2, 864 + j * 18, t, 12.5, 400, SUB, "middle", MONO)
    centers.append(x + bw / 2)

# ── 資料 ──
for c in centers:
    arrow(c, 972, c, 1006, C["da"][1])

rect(50, 1008, 1250, 120, C["da"][0], C["da"][1], r=12, sw=1.8)
text(70, 1038, "SQLite　backend/data/system2.db", 18, 700, C["da"][1])
text(70, 1064, "商品與規格（官網來源、查詢時間、圖片、上架、庫存狀態）・顧客（模擬）・購物車與草稿・訂單與狀態歷程", 14, 400, INK)
text(70, 1086, "報價與管理者報價・顧客確認連結・匯款證明・實際重量與補款・集運批次與分攤・通知・驗證日誌", 14, 400, INK)
text(70, 1112, "Alembic 管理版本；正式環境改 SYSTEM2_DATABASE_URL 即可換 PostgreSQL", 13, 400, SUB)

rect(1316, 1008, 234, 120, C["da"][0], C["da"][1], r=12, sw=1.8)
text(1433, 1040, "規則檢索", 17, 700, C["da"][1], "middle")
text(1433, 1066, "rules.md・pricing.md", 13, 400, INK, "middle", MONO)
text(1433, 1088, "Chroma（行程內）", 13, 400, INK, "middle")
text(1433, 1110, "e5-small（ONNX）＋關鍵字", 12.5, 400, SUB, "middle")

# 後台按鈕直接呼叫 services
path("M 50 330 H 28 V 1068 H 46", "#475569", sw=2, dash="7 5")
out.append(
    f'<text x="20" y="670" font-family="{FONT}" font-size="13.5" fill="{SUB}" text-anchor="middle" '
    f'transform="rotate(-90 20 670)">{escape(tr("後台按鈕直接呼叫 Services，不經過 AI"))}</text>'
)

# ── 設計重點 ──
principles = [
    ("身分不由 LLM 決定", "user_id 與角色一律來自登入，由後端帶進 MCP 工具"),
    ("寫入要人按按鈕確認", "AI 只寫草稿；下單、接單、報價、補款、退款都要人按"),
    ("規則只寫在一個地方", "計價、狀態流程、權限在 services，MCP 與後台共用"),
]
px = 50
for i, (t, d) in enumerate(principles):
    rect(px, 1152, 486, 78, "#FFFFFF", "#CBD5E1", r=12, sw=1.2)
    out.append(f'<circle cx="{px + 30}" cy="{1191}" r="15" fill="{INK}"/>')
    text(px + 30, 1196.5, str(i + 1), 15, 700, "#FFFFFF", "middle")
    text(px + 58, 1184, t, 16, 700, INK)
    text(px + 58, 1209, d, 13.5, 400, SUB)
    px += 507

svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">'
    "<defs><marker id=\"ah\" viewBox=\"0 0 10 10\" refX=\"9\" refY=\"5\" markerWidth=\"7\" "
    "markerHeight=\"7\" orient=\"auto-start-reverse\"><path d=\"M0,0 L10,5 L0,10 z\" "
    "fill=\"#64748B\"/></marker></defs>"
    f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>' + "".join(out) + "</svg>"
)
OUT.write_text(svg, encoding="utf-8")
print("written", OUT)
