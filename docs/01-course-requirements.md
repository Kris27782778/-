# 課程規則重點

課程：AI Language Model System Integration（Fall 2026）
授課：Guan-Yun Wang（162944@mail.fju.edu.tw）
原始檔案：期末專題規則 `Final_report_20260903.pdf`、期中指引 `docs/reference/Midterm Report Guideline_20261016.pdf`（中文翻譯版在同一資料夾）、TronClass 期末發表會與繳交規範公告（2026-11，取代 `Final_report_20260903.pdf` 中的期末繳交形式）

## 課程核心

- 重點是**系統層級設計**與**可信賴的 AI**，不是單純包一層 LLM。
- 要用 **MCP（Model Context Protocol）** 與 **Context Management** 建立可靠、安全、可擴展的企業級系統。
- 以「雙歷程理論」區分兩個階段：
  - **System 1**：快速、直覺的原型（單一 LLM、基本 prompt、簡單 RAG）
  - **System 2**：用 MCP、多代理、驗證機制重構
- 團隊 3～5 人。

## 六階段開發流程

1. **需求分析**：痛點、使用者、工具鏈（API、資料庫）、AI 介入點
2. **System 1 原型**：記錄幻覺、安全風險、上下文遺失等錯誤
3. **System 2 重構**：
   - 把資料庫、外部 API、驗證工具包成 MCP Server
   - 設計專責的驗證或稽核 Agent
   - 邊界案例測試與防護機制
4. **反思日誌**：原始錯誤 → MCP／Agent 驗證機制 → 重構後結果
5. **系統整合**：前端 + MCP Server／Client + Agent Coordinator + 資料庫
6. **口頭答辯與 Demo**

## 期中報告

### 定位

概念驗證（PoC）檢查點。不用做出完整產品，重點是展現批判性思考：**找出 AI 的缺陷與幻覺，說明為什麼基本 LLM 架構不夠，再提出 MCP 與多代理的重構規劃。**

### 簡報（英文，8 分鐘 + 3 分鐘 Q&A，每位組員都要上台）

| 段落 | 時間 | 內容 |
|---|---|---|
| 01 Domain & Problem | 1.5 分 | 領域、目標使用者、痛點、系統 KPI |
| 02 System 1 Demo | 2.5 分 | 現場或影片展示完整操作流程 |
| 03 Flaw Diagnosis | 2 分 | 至少 2 個具體錯誤案例與失敗紀錄 |
| 04 MCP Architecture | 2 分 | System 2 重構藍圖 |

### 繳交

- 簡報（PPTX 或 PDF）
- AI Verification Log v1.0（記錄 System 1 的輸出與錯誤）

### 評分

| 項目 | 比例 | 重點 |
|---|---|---|
| Problem Definition | 25% | 痛點與 KPI 是否清楚 |
| System 1 Prototype | 25% | PoC 能否實際運作、Demo 是否完整 |
| AI Flaw Diagnosis | 25% | 是否深入測試幻覺與 LLM 限制 |
| System 2 Architecture | 15% | MCP Server／Tools 架構是否清楚 |
| Delivery & Defense | 10% | 時間掌握、Q&A |

### 指引中的其他重點

- System 1 可用 OpenAI API、Claude API、基本 prompt、簡單 RAG、基本工具與資料庫，**不需要 MCP**。
- 老師允許用 AI 協助完成快速原型。
- 老師**建議**用 Gradio 或 Streamlit，避免 React／Vue。本專題決定改用 Next.js + FastAPI（見 [04-midterm-plan.md](04-midterm-plan.md) 的說明）。
- 錯誤類型參考：Hallucination、Logic error、Prompt injection、Context loss。
- 建議用邊界案例測試：測試 → 找到錯誤 → 記錄問題 → 規劃 MCP 架構。
- 期中只需提出 System 2 的完整規劃，不用實作。

## 期末（發表會 2026-12-18，最終繳交 2027-01-07）

期末專題佔總成績 30%，另有同儕互評佔 20%。**所有繳交物都用英文撰寫。** 形式改為「A3 海報＋現場擺攤 Live Demo」，**不用錄 Demo 影片**，2027-01-07 也不用再上台報告。

### 時程

| 日期 | 事項 |
|---|---|
| 2026-12-13（日）23:59 | 上傳 A3 海報 PDF 至 TronClass（助教統一印刷，逾期自行印製）；GitHub repo **必須已設為 Public**，確保海報 QR Code 能開啟 |
| 2026-12-18（五，第 14 週） | Poster & Live Demo Fair，外部評審現場評分 |
| 2026-12-25、2027-01-01 | 國定假日，依評審與老師建議除錯、優化 |
| 2027-01-07（四）23:59 | 組長上傳最終簡報與公開 GitHub 網址至 TronClass |

### 邀請專家

- Pei-Lo Hung（臺大數位人文研究中心研究員）
- Yu-Ting Kao（臺大工業工程學研究所助理教授）
- Xi-An Chen（Google 資深 AI 工程師）

### A3 海報（12/13 截止）

- 格式：A3 直式（29.7 × 42.0 cm），300 dpi 以上，PDF（內嵌字型）。檔名 `[Group_XX]_ProjectTitle_Poster.pdf`。
- 以圖表為主，避免過多文字。內容三區：
  1. **Problem & Core Pain Points**：專題名稱、組別編號、組員姓名、痛點、目標使用者、KPI。
  2. **MCP System Architecture Diagram**（海報主體）：MCP Client、各 MCP Server（Tools／Resources）、外部 API／資料庫、多代理協同與驗證流程。
  3. **System Highlights & QR Code**：核心 UI 截圖、成效亮點、公開 GitHub repo 的 QR Code（印刷前測試連結）。

### 12/18 現場擺攤

- 每組約 3～5 分鐘，**必須事先寫好並計時演練講稿**，不可臨場發揮。建議節奏：1 分鐘痛點 → 1.5 分鐘 MCP 架構 → 1.5～2 分鐘 Live Demo。
- **全員參與**：每位組員負責解說與操作自己開發的模組或海報區塊，評審會與每位組員問答。
- 自備筆電（充飽電）與手機熱點，系統要能現場 Live Demo。LLM API 額度與網路要準備備案。
- 分單數組、雙數組兩梯次輪流顧攤與觀摩，並進行同儕互評。
- 現場要記錄評審、老師與同儕的回饋，作為最終簡報「優化成果」的依據。

### 最終繳交（2027-01-07 截止）

**1. 系統最終介紹與優化簡報**（`[Group_XX]_ProjectTitle_FinalSlides.pdf` 或 `.pptx`，建議 8～10 頁），必備五區：

1. 封面與組員分工貢獻表：專題名稱、組員姓名、GitHub 網址、分工與貢獻比例。
2. 最終版 MCP 系統架構：MCP Client、Servers、Tools／Resources 與多代理架構圖，標註與 12/18 版本相比的調整。
3. **12/18 發表會後的系統優化成果（評分核心）**：整理現場回饋與發現的問題，用 Before vs. After 截圖或 Log 說明如何改進。
4. AI 查核與驗證亮點：從 `VERIFICATION_LOG.md` 摘要 2～3 個「System 1 缺陷 → System 2 MCP 查核修正」案例。
5. 核心操作畫面與團隊反思：最終 UI 操作流程截圖、KPI 達成檢核、開發反思。

**2. 公開 GitHub Repository**（須與海報 QR Code 一致）：

- 原始碼與架構圖：完整可執行的 MCP Server／Client 程式碼與高解析度架構圖。公告寫 `src/` 與 `docs/`；本專題目前是 `backend/`、`frontend/`、`docs/`，結構是否調整待組內決定，不調整就在 README 說明。
- **嚴禁上傳 `.env` 或 API 金鑰**，用 `.env.example` 替代（憲法第三條第 4 款）。公開前要檢查 git 歷史與 `backend/data/*.db`。
- `README.md`：專題簡介與核心痛點、MCP 模組架構、安裝與執行步驟、組員分工貢獻表。
- `VERIFICATION_LOG.md`（repo 根目錄）：至少 3 個 System 1 缺陷案例（幻覺、邏輯錯誤或資安風險），附「System 1 錯誤輸出 → System 2 MCP／Agent 驗證後正確輸出」對照與開發反思。現有紀錄在 `docs/verification-log-cherrypick.md`，期末要整理成這個檔案。

### 評分（原始期末規則 `Final_report_20260903.pdf`）

| 項目 | 比例 | 重點 |
|---|---|---|
| MCP 系統整合與功能 | 30% | 架構完整度、MCP 實作品質、多代理／API／資料庫整合 |
| AI 驗證流程（System 2） | 30% | 驗證防護的嚴謹度、錯誤修正的詳細紀錄 |
| 創新與問題解決 | 20% | 用模組化、可擴展的設計解決真實痛點 |
| 口頭報告與答辯 | 20% | 架構說明清楚、能成熟回應安全性與模型限制的問題 |

### 禁止事項

**不可重複使用以前 Prompt／LLM 課程的專題**，否則不及格。專題必須展現本課程的 MCP 系統整合與驗證機制。
