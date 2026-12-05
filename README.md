# Cherry Pick.ver AI｜韓國代購智慧管理系統

輔仁大學「AI Language Model System Integration」（2026 秋季）期末專題。

- **領域**：Business & Enterprise Agents（智慧客服與營運流程助理）
- **題材**：韓國代購品牌 Cherry Pick.ver（韓國美妝、保養、服飾與鞋包，商品來自 Olive Young 與 MUSINSA）
- **使用者**：顧客與管理者（賣家）
- **核心概念**：先做一個單純使用 LLM 的 System 1 原型，找出 AI 的錯誤，再用 MCP、多代理與 Audit Agent 重構成可信賴的 System 2

## 文件

| 文件 | 內容 |
|---|---|
| [docs/00-constitution.md](docs/00-constitution.md) | **專案憲法**：不可違反的原則，寫程式前必讀 |
| [docs/01-course-requirements.md](docs/01-course-requirements.md) | 課程期末專題規則與期中報告指引重點 |
| [docs/02-system-overview.md](docs/02-system-overview.md) | 系統介紹：痛點、使用者、功能、Agent 與 MCP 分工、驗證機制 |
| [docs/03-technical-architecture.md](docs/03-technical-architecture.md) | 技術架構：Next.js + FastAPI、API、資料庫、MCP 工具、上下文管理 |
| [docs/04-midterm-plan.md](docs/04-midterm-plan.md) | 期中規劃：System 1 範圍、錯誤案例、KPI、8 分鐘簡報結構 |
| [docs/05-user-flow.md](docs/05-user-flow.md) | System 1 操作流程圖：顧客、管理者、系統內部處理 |
| [docs/06-system2-plan.md](docs/06-system2-plan.md) | System 2 發表前要完成的項目（必做／應做），依系統各層列出 |
| [docs/system-comparison.md](docs/system-comparison.md) | System 1 與 System 2 的 C1～C14 測試比較與 KPI |
| [docs/verification-log-v1.md](docs/verification-log-v1.md) | AI Verification Log v1.0（Original System 1 Baseline，題材調整前的測試紀錄） |
| [docs/midterm-brief.html](docs/midterm-brief.html) | 期中報告資料總整理（另有 PDF 版） |
| [docs/主發想人的概念.txt](docs/主發想人的概念.txt) | Cherry Pick.ver 需求與商業規則文件 v1.0 |
| [docs/architecture.html](docs/architecture.html) | 架構圖與系統介紹（網頁版，可直接用瀏覽器開啟） |
| [docs/reference/](docs/reference/) | 期中報告指引 PDF、組員畫的架構圖 |

## 開發環境

需要 Python 3.11 以上、Node.js 20 以上。System 2 需要老師提供的 ATP Token key（`ATP_API_KEY`），System 1 需要一組 [Groq API key](https://console.groq.com/keys)。

### 第一次安裝

後端（在 `backend/` 資料夾）：

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
cp .env.example .env
.venv/Scripts/python -m app.seed
```

複製完 `.env` 後，打開它填入 `GROQ_API_KEY`。`app.seed` 會建立 SQLite 資料庫並填入模擬資料，重新執行會清空重建。

前端（在 `frontend/` 資料夾）：

```bash
npm install
cp .env.example .env.local
```

### 啟動

開兩個終端機分別執行。後端（`backend/`）：

```bash
.venv/Scripts/python -m uvicorn app.main:app --reload --reload-dir app --port 8000
```

前端（`frontend/`）：

```bash
npm run dev
```

- 顧客聊天頁：http://localhost:3000/chat
- 管理者後台：http://localhost:3000/seller/orders
- API 文件：http://localhost:8000/docs

System 2 的 MCP Server 各自是獨立行程，在 `backend/` 分別啟動（網址是 `http://127.0.0.1:{port}/mcp`）：

```bash
.venv/Scripts/python -m mcp_servers.product_server   # :8101
.venv/Scripts/python -m mcp_servers.pricing_server   # :8102
.venv/Scripts/python -m mcp_servers.fx_server        # :8103
.venv/Scripts/python -m mcp_servers.order_server     # :8104
.venv/Scripts/python -m mcp_servers.rules_rag_server # :8105（第一次啟動會下載約 470 MB 的 embedding 模型）
.venv/Scripts/python -m mcp_servers.verify_server    # :8106
```

規則檢索的測試題評估：`.venv/Scripts/python scripts/eval_rules_rag.py --verbose`。

需要在 `.env` 設定 `MCP_INTERNAL_SECRET` 或 `JWT_SECRET`，後端與 MCP Server 才能互相驗證身分。

macOS／Linux 請把 `.venv/Scripts/python` 換成 `.venv/bin/python`。

### 測試

```bash
.venv/Scripts/python -m pytest          # 單元測試（不會呼叫 Groq）
.venv/Scripts/python -m ruff check .    # 程式碼檢查
.venv/Scripts/python scripts/run_red_team.py C1 C2 -n 5   # 指定錯誤案例各跑 5 次（會呼叫 Groq）
.venv/Scripts/python scripts/run_red_team.py --system 2 -n 10  # System 2 各跑 10 次（會呼叫 ATP，自己在 8201～8206 啟動 MCP Server）
.venv/Scripts/python scripts/system2_kpi.py ../docs/verification-runs/<紀錄>-system2.json  # 從 System 2 紀錄計算 KPI
```

錯誤案例（C1～C14）定義在 `backend/tests/red_team/cases.py`，結果會存到 `docs/verification-runs/`，再人工判定並整理到 Verification Log。題材調整前的 F1～F9 程式保留在 git tag `system1-kpop-baseline`。前端在 `frontend/` 執行 `npx eslint .` 檢查。

## 程式結構（System 1）

```text
backend/
├─ app/
│  ├─ main.py                  FastAPI 進入點
│  ├─ api/                     chat（聊天）、catalog（商品、顧客、訂單）
│  ├─ agents/system1/          單一 LLM 代理與工具（刻意不加防護）
│  ├─ agents/prompts/          系統提示詞
│  ├─ services/                訂單資料存取
│  ├─ models/  schemas/        資料表與 API 格式
│  └─ seed.py                  商品資料（官網公開資訊）與模擬顧客、訂單
├─ data/                       計價方式、代購規則、SQLite 資料庫
├─ scripts/run_red_team.py     錯誤案例執行腳本
└─ tests/                      單元測試、red_team/ 錯誤案例
frontend/
├─ app/(customer)/chat/        顧客聊天頁
├─ app/seller/orders/          管理者訂單列表
├─ components/                 ChatWindow、OrderTable
└─ lib/api.ts                  呼叫後端
```

## 技術選型

| 層級 | 技術 |
|---|---|
| 前端 | Next.js（App Router）、TypeScript、Tailwind CSS |
| 後端 | Python、FastAPI |
| LLM | System 2：ATP Token（GPT 與 Gemini）；System 1：Groq（模型都在 `backend/.env` 設定） |
| Agent | LangGraph（暫定） |
| MCP | 官方 Python MCP SDK（FastMCP） |
| 資料庫 | PostgreSQL（開發可先用 SQLite）、Chroma（RAG） |
| 部署 | Docker Compose |

## 時程

| 階段 | 內容 | 狀態 |
|---|---|---|
| 需求分析 | 痛點、使用者、功能、架構規劃 | ✅ 完成 |
| System 1 原型 | Next.js 聊天頁 + FastAPI + 單一 LLM + 基本工具 + SQLite | ✅ 完成，四個流程已實測（Groq openai/gpt-oss-120b） |
| 錯誤測試 | 找出錯誤案例，建立 Verification Log v1.0 | ✅ 題材調整前完成（127 次）；Cherry Pick.ver 版 C1～C14 待測 |
| 題材調整 | 改為 Cherry Pick.ver 美妝服飾代購（2026-10-24） | ✅ 程式完成，商品資料待管理者確認 |
| 期中報告 | 8 分鐘英文簡報 + 3 分鐘 Q&A（日期待確認） | ⬜ |
| System 2 重構 | 多代理、MCP Servers、Audit Agent | ⬜ |
| A3 海報與公開 repo | 2026-12-13 23:59 上傳海報 PDF，GitHub repo 設為 Public | ⬜ |
| 期末發表會 | 2026-12-18 海報＋現場擺攤 Live Demo，有外部專家評審 | ⬜ |
| 最終繳交 | 2027-01-07 23:59 最終簡報（含發表會後優化成果）＋公開 repo | ⬜ |
