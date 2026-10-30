# CLAUDE.md

輔仁大學「AI Language Model System Integration」期末專題：韓國代購智慧購物與營運代理系統。完整背景見 `README.md` 與 `docs/`。

**寫任何程式或文件之前，必須先讀並遵守 [docs/00-constitution.md](docs/00-constitution.md)（專案憲法）。** 憲法與其他文件或要求衝突時，以憲法為準；若使用者的要求違反憲法，先指出衝突的條文，再請使用者決定是否修訂憲法。

## 已定的決策

- 領域：Business & Enterprise Agents；題材是韓國代購品牌 Cherry Pick.ver（美妝、服飾，商品來自 Olive Young 與 MUSINSA），使用者分為顧客與管理者。2026-10-24 由 K-pop 周邊改來，理由：真實品牌的痛點與商業規則比虛構情境具體。K-pop 版 System 1 保留在 git tag `system1-kpop-baseline`，測試紀錄保留為 Original System 1 Baseline。商業規則見 `docs/主發想人的概念.txt` 的「商業規則文件 v1.0」。
- 系統定位（2026-10-30）：一個系統、兩種權限（顧客、管理者）。顧客跟 AI 對話（可說商品名稱或貼商品網址），確定後按「確認下單」；訂單要經管理者確認報價才成立。流程見 `docs/02-system-overview.md` 的「系統定位」。**期中不做網址解析**（2026-10-30 決定，與 `docs/主發想人的概念.txt` 的期中優先清單第 2 項不同）；System 1 的商品只來自資料庫裡人工建立的資料，網址解析放在 System 2 的 `product-mcp`。
- 技術：前端 Next.js（TypeScript），後端 Python FastAPI（RESTful）。老師建議 Streamlit／Gradio，但組內決定用 Next.js + FastAPI。
- System 1（期中）刻意做成單一 LLM 加基本工具加 SQLite，不加 MCP、多代理、驗證或權限檢查，用來展示 AI 的錯誤。
- System 2（期末）依 `docs/03-technical-architecture.md` 重構：Coordinator、專責 Agent、Audit Agent、6 個 MCP Server。
- 錯誤來自系統架構，不是模型訓練；本專題不訓練或微調模型。
- 顧客、訂單全部用模擬資料，不處理真實金流；商品可用官網公開型錄資訊，但要記錄來源網址與查詢時間（憲法第三條第 6 款）。

## 撰寫慣例

- 和使用者溝通、文件使用繁體中文；簡報與期末報告使用英文。
- 商業規則（計價、狀態流程、權限）只寫在後端 services 或 MCP Server，前端不寫商業邏輯。
- `user_id` 與角色一律從登入資訊取得，不讓 LLM 填寫（System 2）。
- LLM API key 只放在後端 `.env`，不進版本控制。
