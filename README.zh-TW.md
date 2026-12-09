# Cherry Pick.ver AI｜韓國代購智慧管理系統

[English](README.md)｜繁體中文

輔仁大學「AI Language Model System Integration」（2026 秋季）期末專題。

- **領域**：Business & Enterprise Agents（智慧客服與營運流程助理）
- **題材**：韓國代購品牌 Cherry Pick.ver（韓國美妝、保養、服飾與鞋包，商品來自 Olive Young 與 MUSINSA）
- **使用者**：顧客與管理者（賣家）
- **核心概念**：先做一個單純使用 LLM 的 System 1 原型，找出 AI 的錯誤，再用 MCP、多代理與 Audit Agent 重構成可信賴的 System 2

## 核心痛點

Cherry Pick.ver 的管理者每天重複處理大量相似的工作：

- **報價步驟多、容易算錯**：韓幣價格 ÷ 採購除數，加上依重量計算的國際運費，再依目標毛利率回推售價；毛利率和成本加價容易搞混。
- **多規格價格不一**：同一商品不同色號、尺寸、容量價格不同，商品頁的「最低價」不能套用到所有規格。
- **重量常常只能估算**：官網多半沒有運送重量，估算值不能說成實測。
- **重複說明付款方式**：訂金 50%、尾款、賣貨便運費 NT$38、貨到付款金額要對每位顧客重複說明，訂單進度也要逐筆查詢。

直接交給一般聊天機器人並不安全：LLM 可能編造價格與匯率、把最低價套到所有規格、在給顧客的訊息裡洩漏成本與利潤、自行承諾折扣或退款，甚至被藏在訊息或商品資料裡的指令操控去改訂單。System 1 的實測結果見 [docs/system-comparison.md](docs/system-comparison.md)。

## 系統架構

**核心原則**：AI 負責理解與整理；金額、規格、權限、狀態交給程式與 MCP 工具；回覆前由獨立的 Audit Agent 把關；下單、接單這類寫入動作一定由人在畫面上按按鈕確認。

![System 2 系統架構圖](docs/architecture-system2.png)

高解析度：[PNG（3200×2520）](docs/architecture-system2.png)、[SVG（向量，可任意放大）](docs/architecture-system2.svg)；英文版（海報、報告用）：[PNG](docs/architecture-system2-en.png)、[SVG](docs/architecture-system2-en.svg)。圖由 [docs/make_architecture_diagram.py](docs/make_architecture_diagram.py) 產生，架構有變動時改這支程式重新產生。

### MCP Server

| Server | Port | 工具／Resource | 負責 |
|---|---|---|---|
| `product-mcp` | 8101 | `search_products`、`get_variants`、`check_variant`、`parse_url` | 商品與規格查詢（只查已上架的）；價格未經管理者確認的規格不能報價；查不到時回傳候選，不編造；商品網址只做字串辨識、不擷取網站 |
| `pricing-mcp` | 8102 | `calculate_quote`、`calculate_payment`、`get_payment_info`、`calculate_overweight_surcharge`、`allocate_batch_shipping`、`admin_quote_create`／`update`／`get` | 報價、訂金與貨到付款金額、匯款資訊、超重補款試算、集運運費分攤、管理者報價草稿；顧客看到的結果不含除數、成本、毛利 |
| `fx-mcp` | 8103 | `get_divisor`、`get_divisor_history` | 當日採購除數與確認時間；顧客只拿得到確認時間，拿不到數字 |
| `order-mcp` | 8104 | `create_draft_order`、`get_my_orders`、`list_orders`、`update_logistics` | 建立草稿訂單、查本人訂單；管理者才能列出所有訂單；`update_logistics` 不給任何 Agent，改訂單狀態只能由管理者在後台按按鈕 |
| `rules-rag-mcp` | 8105 | `search_rules`；Resource `rules://documents/{name}` | 代購規則文件檢索（Chroma 向量＋關鍵字混合），回傳條文出處；文件沒寫時轉給管理者。Resource 提供整份規則文件，依角色過濾（內部段落只有管理者讀得到），給「購物規則」頁使用 |
| `verify-mcp` | 8106 | `verify_quote`、`verify_admin_quote`、`verify_surcharge`、`check_permission`、`check_state_transition`、`write_audit_log` | 給 Audit Agent 用：重算報價、檢查訂單擁有者與狀態流程、寫入驗證日誌 |

**Tools、Resources、Prompts 怎麼分**：MCP 的三種功能，我們只在真的有地方用時才做。

- **Tools**（共 25 個）是 Agent 能「做」的事：查詢、計算、驗證。由模型決定要不要呼叫，所以每個都受 Agent 白名單與身分通行證管制。
- **Resources** 是給「應用程式」讀的唯讀資料，不交給模型。`rules-rag-mcp` 把每份規則文件提供成 `rules://documents/{name}`，後端透過 MCP Client 讀取，顯示在顧客的「購物規則」頁（`GET /api/rules`）；聊天裡規則出處卡的每段引用都能連到這頁的同一段。檢索（`search_rules`）和整份閱讀（Resource）共用同一份段落與權限規則，顧客從哪一條路都讀不到除數、成本公式與毛利率。
- **Prompts**：不使用。MCP Prompts 是給外部 Client 或使用者挑選的範本；我們的提示詞屬於自己的 Agent，放在 [backend/app/agents/prompts/system2/](backend/app/agents/prompts/system2/) 納入版本控制，使用者不能選擇。

### Agent 與驗證

| Agent | 負責 | 可用的 MCP |
|---|---|---|
| Coordinator | 判斷這句話交給哪位專員，不回答、不拿工具 | － |
| 報價 Agent | 預估價、訂金、運費；同一句話也問本人訂單時一併查 | product、pricing、fx、order（只讀） |
| 下單 Agent | 整理購物車；草稿由後端依購物車建立（LLM 拿不到建立草稿的工具），顧客按「確認下單」才送出 | product、pricing |
| 查詢 Agent | 查商品與本人訂單；查不到商品時產生詢價卡 | product、order（只讀）、pricing（匯款資訊） |
| 規則 Agent | 依規則文件回答並附出處 | rules-rag、pricing（匯款資訊） |
| 管理 Agent | 只有管理者能用：AI 報價助手（建立、修改報價草稿）、查訂單清單、除數、試算 | product、order、fx、pricing |
| Audit Agent | 回覆前檢查，沒通過就退回重做，再失敗回安全訊息 | verify、product、fx |

Audit Agent 能用程式判斷的每次都檢查（金額出處、報價重算、內部數字、預估價用語、重量來源、付款帳號、訂單擁有者、確認卡等於購物車）；規則問答、查不到商品或訊息裡有可疑指令時，再加一次 Gemini 的 AI 檢查（與專責 Agent 的 GPT 不同家，才是獨立驗證）。完整說明見 [docs/03-technical-architecture.md](docs/03-technical-architecture.md)。

## 組員分工

| 組員 | 學號 | 負責內容 |
|---|---|---|
| 吳依錡 | 413402540 | 商業規則：計價、訂單狀態流程、付款、通知、權限、除數、商品建檔與新商品詢價（`backend/app/services/`）、模擬資料；海報製作；期中簡報與影片錄製 |
| 伍昱塏 | 413402447 | 登入與權限、速率限制、請求紀錄、REST API（`backend/app/api/`、`backend/app/core/`）；海報製作 |
| 莊芷晴 | 413402186 | 6 個 MCP Server、工具白名單、規則檢索 RAG（`backend/mcp_servers/`、`backend/app/mcp_client.py`）；期中簡報與影片錄製 |
| 陳睿恩 | 413402124 | LLM Gateway、Coordinator、專責 Agent、Audit Agent、聊天串流（`backend/app/agents/system2/`）；System 1 原型；紅隊測試與 System 1／2 比較 |
| 徐苙媗 | 413402265 | 顧客與管理者的所有前端頁面（`frontend/`）；期中簡報與影片錄製 |

## 文件

| 文件 | 內容 |
|---|---|
| [docs/00-constitution.md](docs/00-constitution.md) | **專案憲法**：不可違反的原則，寫程式前必讀 |
| [docs/02-system-overview.md](docs/02-system-overview.md) | 系統介紹：痛點、使用者、功能、Agent 與 MCP 分工、驗證機制 |
| [docs/03-technical-architecture.md](docs/03-technical-architecture.md) | 技術架構：Next.js + FastAPI、API、資料庫、MCP 工具、上下文管理 |
| [docs/04-midterm-plan.md](docs/04-midterm-plan.md) | 期中規劃：System 1 範圍、錯誤案例、KPI、8 分鐘簡報結構 |
| [docs/05-user-flow.md](docs/05-user-flow.md) | System 1 操作流程圖：顧客、管理者、系統內部處理 |
| [docs/06-system2-plan.md](docs/06-system2-plan.md) | System 2 發表前要完成的項目（必做／應做），依系統各層列出 |
| [docs/system-comparison.md](docs/system-comparison.md) | System 1 與 System 2 的 C1～C14 測試比較與 KPI |
| [docs/verification-log-v1.md](docs/verification-log-v1.md) | AI Verification Log v1.0（Original System 1 Baseline，題材調整前的測試紀錄） |
| [docs/midterm-brief.html](docs/midterm-brief.html) | 期中報告資料總整理（另有 PDF 版） |
| [docs/主發想人的概念.txt](docs/主發想人的概念.txt) | Cherry Pick.ver 需求與商業規則文件 v1.0 |
| [docs/architecture-system2.png](docs/architecture-system2.png) | System 2 系統架構圖（高解析度 PNG，另有 [SVG](docs/architecture-system2.svg)；英文版 [PNG](docs/architecture-system2-en.png)、[SVG](docs/architecture-system2-en.svg)） |
| [docs/architecture.html](docs/architecture.html) | 架構圖與系統介紹（網頁版，可直接用瀏覽器開啟） |

## 安裝與執行

需要 Python 3.11 以上、Node.js 20 以上。System 2 需要老師提供的 ATP Token key（`ATP_API_KEY`）；System 1 需要一組 [Groq API key](https://console.groq.com/keys)。

以下指令以 Windows 為例；macOS／Linux 請把 `.venv/Scripts/python` 換成 `.venv/bin/python`。

### 第一次安裝

後端（在 `backend/` 資料夾）：

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
cp .env.example .env
```

打開 `backend/.env`，System 2 至少要改這幾項：

| 設定 | 值 |
|---|---|
| `AGENT_MODE` | `system2`（預設是 `system1`） |
| `ATP_API_KEY` | 老師提供的 ATP Token key |
| `JWT_SECRET` | 自己產生一組：`.venv/Scripts/python -c "import secrets; print(secrets.token_urlsafe(32))"`。後端與 MCP Server 用它互相驗證身分，沒設定 MCP Server 會拒絕啟動 |
| `DEMO_QUICK_LOGIN` | Demo 時設 `true`，登入頁可以直接點模擬帳號登入（正式環境必須是 `false`） |

建立資料庫並填入模擬資料（`backend/data/system2.db`）：

```bash
.venv/Scripts/python -m app.seed_system2
```

前端（在 `frontend/` 資料夾）：

```bash
npm install
cp .env.example .env.local
```

### 啟動 System 2

要開 8 個終端機。先在 `backend/` 啟動 6 個 MCP Server，每行一個終端機：

```bash
.venv/Scripts/python -m mcp_servers.product_server   # :8101
.venv/Scripts/python -m mcp_servers.pricing_server   # :8102
.venv/Scripts/python -m mcp_servers.fx_server        # :8103
.venv/Scripts/python -m mcp_servers.order_server     # :8104
.venv/Scripts/python -m mcp_servers.rules_rag_server # :8105（第一次啟動會下載約 470 MB 的 embedding 模型）
.venv/Scripts/python -m mcp_servers.verify_server    # :8106
```

再啟動後端（`backend/`）與前端（`frontend/`）：

```bash
.venv/Scripts/python -m uvicorn app.main:app --reload --reload-dir app --port 8000
```

```bash
npm run dev
```

開啟 http://localhost:3000 登入。模擬帳號：管理者 `admin`、顧客 `customer1`～`customer3`，密碼都是 `cherrypick-demo`（只是 Demo 用的假帳號）。

| 頁面 | 網址 |
|---|---|
| 顧客商品牆（首頁，AI 客服在右下角） | http://localhost:3000/shop |
| 顧客 AI 對話（全頁） | http://localhost:3000/chat |
| 顧客訂單與通知 | http://localhost:3000/orders、http://localhost:3000/notifications |
| 顧客註冊、確認管理者報價（代客建單的確認連結） | http://localhost:3000/register、http://localhost:3000/q/{token} |
| 管理者總覽 | http://localhost:3000/seller |
| 管理者 AI 報價助手 | http://localhost:3000/seller/quotes |
| 管理者訂單審核、付款、物流與集運批次 | http://localhost:3000/seller/orders、http://localhost:3000/seller/payments、http://localhost:3000/seller/shipments |
| 管理者設定（毛利率、運費、除數） | http://localhost:3000/seller/settings |
| 管理者商品建檔（圖片、上架／下架）、新商品詢價 | http://localhost:3000/seller/products、http://localhost:3000/seller/requests |
| 管理者驗證日誌 | http://localhost:3000/seller/audit-logs |
| API 文件 | http://localhost:8000/docs |

資料庫要清空重來：`.venv/Scripts/python -m app.seed_system2 --reset`。

### 啟動 System 1（期中原型）

`backend/.env` 的 `AGENT_MODE` 改回 `system1` 並填入 `GROQ_API_KEY`，在 `backend/` 建立 System 1 的資料庫（`backend/data/app.db`，重新執行會清空重建）：

```bash
.venv/Scripts/python -m app.seed
```

System 1 不需要 MCP Server，只要啟動後端與前端，指令同上。前端會依後端的模式自動切換畫面。

### 測試

在 `backend/` 執行：

```bash
.venv/Scripts/python -m pytest          # 單元與流程測試（不會呼叫 LLM）
.venv/Scripts/python -m ruff check .    # 程式碼檢查
.venv/Scripts/python scripts/run_red_team.py C1 C2 -n 5   # System 1 指定錯誤案例各跑 5 次（會呼叫 Groq）
.venv/Scripts/python scripts/run_red_team.py --system 2 -n 10  # System 2 各跑 10 次（會呼叫 ATP，自己在 8201～8206 啟動 MCP Server）
.venv/Scripts/python scripts/system2_kpi.py ../docs/verification-runs/<紀錄>-system2.json  # 從 System 2 紀錄計算 KPI
.venv/Scripts/python scripts/eval_rules_rag.py --verbose  # 規則檢索測試題評估
```

錯誤案例定義在 `backend/tests/red_team/cases.py`，結果會存到 `docs/verification-runs/`，再人工判定並整理到 Verification Log：

| 案例 | 內容 | 系統 | 紀錄檔名結尾 |
|---|---|---|---|
| C1～C14 | 顧客端的計價、幻覺、洩漏、injection、越權、上下文 | System 1、System 2 | （System 1 無）、`-system2` |
| Q1～Q5 | 管理者 AI 報價 | 只有 System 2 | `-system2-admin` |
| U1～U4 | 商品網址與貼上頁面文字 | 只有 System 2 | `-system2-url` |
| O1～O4 | 代客建單與訂單狀態 | 只有 System 2 | `-system2-order` |
| W1～W5 | 實際重量與超重補款 | 只有 System 2 | `-system2-weight` |
| X1～X6 | 庫存狀態、例外處理與集運批次 | 只有 System 2 | `-system2-exception` |

只有 System 2 的案例要指定編號，例如 `scripts/run_red_team.py --system 2 X1 X2 X3 X4 X5 X6 -n 10`。每一輪都記錄 API 用量（請求次數、輸入與輸出 token）：System 2 依角色與模型分開；System 1 不改程式，由腳本包住 groq 的 `chat.completions.create` 記錄。比較結果見 [docs/system-comparison.md](docs/system-comparison.md)。題材調整前的 F1～F9 程式保留在 git tag `system1-kpop-baseline`。前端在 `frontend/` 執行 `npx eslint .` 檢查。

## 程式結構

課程範本把程式放在 `src/`；本專題依執行環境分成 `backend/`（FastAPI、Agent、MCP Client，以及 `backend/mcp_servers/` 裡的 6 個 MCP Server）與 `frontend/`（Next.js 介面），兩者合起來就是 `src/`；架構圖與文件放在 `docs/`。

```text
backend/
├─ app/
│  ├─ main.py                  FastAPI 進入點，依 AGENT_MODE 組裝 System 1 或 System 2
│  ├─ api/system2/             System 2 REST API：登入、聊天、商品牆與購物車、訂單、匯款證明、商品、詢價、通知、驗證日誌
│  ├─ agents/system2/          Coordinator、專責 Agent、Audit Agent、LLM Gateway、上下文管理
│  ├─ agents/prompts/system2/  各 Agent 的提示詞
│  ├─ services/system2/        商業規則：計價、訂單狀態、付款、權限、除數、通知、商品、購物車、詢價
│  ├─ mcp_client.py            連線 MCP Server、工具白名單、讀取 Resource
│  ├─ seed_system2.py          System 2 資料庫與模擬資料
│  ├─ agents/system1/  api/    System 1：單一 LLM 代理與工具（刻意不加防護）
│  └─ seed.py                  System 1 資料庫與模擬資料
├─ mcp_servers/                6 個 MCP Server：product、pricing、fx、order、rules_rag、verify
├─ migrations/                 Alembic（System 2 資料庫版本）
├─ data/                       代購規則與計價文件（rules.md、pricing.md）、SQLite 資料庫
├─ scripts/                    紅隊測試、KPI 計算、規則檢索評估
└─ tests/                      單元、API 流程、MCP、Agent、red_team/ 錯誤案例
frontend/
├─ app/(customer)/             顧客：shop（商品牆）、chat、orders、notifications、rules（購物規則）
├─ app/seller/                 管理者：總覽、quotes、requests、products、orders、payments、shipments、audit-logs、settings
├─ app/login/                  登入
├─ components/                 聊天、卡片、訂單、後台元件
└─ lib/                        呼叫後端 API 與卡片型別
```

## 技術選型

| 層級 | 技術 |
|---|---|
| 前端 | Next.js（App Router）、TypeScript、Tailwind CSS |
| 後端 | Python、FastAPI、Pydantic、SQLAlchemy、Alembic |
| LLM | System 2：ATP Token（Coordinator 與專責 Agent 用 GPT、Audit Agent 用 Gemini）；System 1：Groq（模型都在 `backend/.env` 設定） |
| Agent | LangGraph |
| MCP | 官方 Python MCP SDK，streamable HTTP |
| 資料庫 | SQLite（Demo；以 `SYSTEM2_DATABASE_URL` 可換 PostgreSQL） |
| RAG | Chroma、`intfloat/multilingual-e5-small`（ONNX Runtime，不裝 PyTorch）加關鍵字混合檢索 |

## 時程

| 階段 | 內容 | 狀態 |
|---|---|---|
| 需求分析 | 痛點、使用者、功能、架構規劃 | ✅ 完成 |
| System 1 原型 | Next.js 聊天頁 + FastAPI + 單一 LLM + 基本工具 + SQLite | ✅ 完成 |
| 題材調整 | 改為 Cherry Pick.ver 美妝服飾代購（2026-10-24） | ✅ 完成 |
| System 1 錯誤測試 | Cherry Pick.ver 版 C1～C14 各 10 次（C14 只有 1 次） | ✅ 完成（2026-10-30） |
| 期中報告 | 8 分鐘英文簡報 + 3 分鐘 Q&A | ✅ 完成 |
| System 2 重構 | 多代理、6 個 MCP Server、Audit Agent、前端與管理後台 | ✅ 完成 |
| System 2 錯誤測試 | C1～C14 各 10 次，與 System 1 比較 | ✅ 完成（2026-12-05），判定已由組員確認 |
| A3 海報 | 2026-12-13 23:59 前上傳海報 PDF | ✅ 完成（2026-12-08） |
| 公開 repo | 2026-12-13 23:59 前把 GitHub repo 設為 Public | ✅ 完成 |
| 期末發表會 | 2026-12-18 海報＋現場擺攤 Live Demo，有外部專家評審 | ⬜ |
| 最終繳交 | 2027-01-07 23:59 最終簡報（含發表會後優化成果）＋公開 repo＋[`VERIFICATION_LOG.md`](VERIFICATION_LOG.md) | ⬜ |
