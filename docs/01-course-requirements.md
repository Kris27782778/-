# 課程規則重點

課程：AI Language Model System Integration（Fall 2026）
授課：Guan-Yun Wang（162944@mail.fju.edu.tw）
原始檔案：期末專題規則 `Final_report_20260903.pdf`、期中指引 `docs/reference/Midterm Report Guideline_20261016.pdf`（中文翻譯版在同一資料夾）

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

## 期末報告（2026-12-18）

### 邀請專家

- Pei-Lo Hung（臺大數位人文研究中心研究員）
- Yu-Ting Kao（臺大工業工程學研究所助理教授）
- Xi-An Chen（Google 資深 AI 工程師）

### 繳交

- 可執行的原型：GitHub repo 連結與 3～5 分鐘 Demo 影片
- 期末報告：MCP 系統架構圖、Agent 流程圖、上下文管理規格
- Verification Log 與 Reflection Journal：記錄幻覺修正與 MCP 重構過程
- 口頭報告與現場答辯

### 評分

| 項目 | 比例 | 重點 |
|---|---|---|
| MCP 系統整合與功能 | 30% | 架構完整度、MCP 實作品質、多代理／API／資料庫整合 |
| AI 驗證流程（System 2） | 30% | 驗證防護的嚴謹度、錯誤修正的詳細紀錄 |
| 創新與問題解決 | 20% | 用模組化、可擴展的設計解決真實痛點 |
| 口頭報告與答辯 | 20% | 架構說明清楚、能成熟回應安全性與模型限制的問題 |

### 禁止事項

**不可重複使用以前 Prompt／LLM 課程的專題**，否則不及格。
