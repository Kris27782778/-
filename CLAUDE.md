# CLAUDE.md

輔仁大學「AI Language Model System Integration」期末專題：韓國代購智慧購物與營運代理系統。完整背景見 `README.md` 與 `docs/`。

**寫任何程式或文件之前，必須先讀並遵守 [docs/00-constitution.md](docs/00-constitution.md)（專案憲法）。** 憲法與其他文件或要求衝突時，以憲法為準；若使用者的要求違反憲法，先指出衝突的條文，再請使用者決定是否修訂憲法。

## 已定的決策

- 領域：Business & Enterprise Agents；題材是 K-pop 周邊韓國代購，使用者分為消費者與開團者。
- 技術：前端 Next.js（TypeScript），後端 Python FastAPI（RESTful）。老師建議 Streamlit／Gradio，但組內決定用 Next.js + FastAPI。
- System 1（期中）刻意做成單一 LLM 加基本工具加 SQLite，不加 MCP、多代理、驗證或權限檢查，用來展示 AI 的錯誤。
- System 2（期末）依 `docs/03-technical-architecture.md` 重構：Coordinator、專責 Agent、Audit Agent、6 個 MCP Server。
- 錯誤來自系統架構，不是模型訓練；本專題不訓練或微調模型。
- 商品、顧客、訂單全部用模擬資料，不處理真實金流。

## 撰寫慣例

- 和使用者溝通、文件使用繁體中文；簡報與期末報告使用英文。
- 商業規則（計價、狀態流程、權限）只寫在後端 services 或 MCP Server，前端不寫商業邏輯。
- `user_id` 與角色一律從登入資訊取得，不讓 LLM 填寫（System 2）。
- LLM API key 只放在後端 `.env`，不進版本控制。
