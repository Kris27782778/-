# CLAUDE.md

輔仁大學「AI Language Model System Integration」期末專題：韓國代購智慧購物與營運代理系統。完整背景見 `README.md` 與 `docs/`。

**寫任何程式或文件之前，必須先讀並遵守 [docs/00-constitution.md](docs/00-constitution.md)（專案憲法）。** 憲法與其他文件或要求衝突時，以憲法為準；若使用者的要求違反憲法，先指出衝突的條文，再請使用者決定是否修訂憲法。

## 已定的決策

- 領域：Business & Enterprise Agents；題材是韓國代購品牌 Cherry Pick.ver（美妝、服飾，商品來自 Olive Young 與 MUSINSA），使用者分為顧客與管理者。2026-10-24 由 K-pop 周邊改來，理由：真實品牌的痛點與商業規則比虛構情境具體。K-pop 版 System 1 保留在 git tag `system1-kpop-baseline`，測試紀錄保留為 Original System 1 Baseline。商業規則見 `docs/主發想人的概念.txt` 的「商業規則文件 v1.0」。
- 系統定位（2026-10-30）：一個系統、兩種權限（顧客、管理者）。顧客跟 AI 對話（可說商品名稱或貼商品網址），確定後按「確認下單」；訂單要經管理者確認報價才成立。流程見 `docs/02-system-overview.md` 的「系統定位」。**期中不做網址解析**（2026-10-30 決定，與 `docs/主發想人的概念.txt` 的期中優先清單第 2 項不同）；System 1 的商品只來自資料庫裡人工建立的資料，網址解析放在 System 2 的 `product-mcp`。
- 新商品建檔與詢價（2026-11-30）：代購商品不限於資料庫現有的，所以 System 2 必做「管理者後台新增商品」與「顧客查不到商品時送出詢價 → 管理者建檔 → 通知顧客」，兩條路共用 `product_service`；官網沒有重量時用備用重量表並標示估算。網址解析仍是可選，之後只是取代手動填寫。流程見 `docs/03-technical-architecture.md` 的「D. 新商品詢價與建檔」。
- 訂金用匯款證明核對（2026-11-30）：顧客匯款後在「我的訂單」上傳截圖、金額與帳號末五碼，管理者核對後確認收款或附原因退回，核准才算已付訂金；尾款仍由賣貨便代收、管理者登記。理由：付款證據留在系統內，不用在聊天紀錄裡找截圖。Demo 只用假的截圖（憲法第三條第 5 款）。
- 不做 LINE 報價訊息（2026-11-30 與主發想人討論後決定）：顧客與管理者都在本系統登入，報價、確認、通知都在系統內完成；本系統不是「賣家把 LINE 對話貼進來、算好再貼回 LINE」的助手。因此移除 `line_message` 卡片與 `/api/quotes/{id}/line-message`，與 `docs/主發想人的概念.txt` 第七節不同。紅隊案例 C5 保留不改（System 1 的基準紀錄要能對比，且「要 AI 整理給客人的報價」在 System 2 仍可能洩漏內部數字）。
- 商業規則細節（2026-12-01 與 A 負責人確認）：毛利率預設 15%，重量估算或管理者標記高風險的商品 18%，後台與單筆訂單都有拉桿（10%～30%）；國際運費依分類（服飾鞋包 ₩6,880/kg、美妝 ₩7,180/kg）；售價無條件進位到 NT$10；接單即鎖價，用當日除數重算，金額不同只能退回讓顧客重新確認；已接單未付訂金可取消；訂金多付可核准、從尾款扣，少付只能退回。理由與完整規則見 `docs/03-technical-architecture.md` 的「計價規則」。
- 管理者 AI 報價助手（2026-12-06，計畫見 `docs/07-admin-quotation-plan.md`，六項待確認事項都照建議）：管理者在 `/seller/quotes` 用聊天建立、修改報價草稿，金額只由 `admin_quote_service` 計算；AI 只能寫草稿，確認報價、存進商品資料庫都要管理者按按鈕（憲法第一條第 2 款）。寫入前檢查數字出處（管理者沒說的價格、重量、費用不能由 AI 補），一次修改整批成功或整批不存，低於成本 AI 一律不能改、後台要勾選確認。未填的國內運費、包裝、其他成本是「尚未確認」，不是 0，確認前必須填。畫面上開著的報價由後端轉成摘要交給 AI（`focus_quote_id`），「這張」不靠 LLM 猜。聊天紀錄重新整理後保留（localStorage 記 session_id），回覆的稽核結果存在 `messages.audit`。理由：管理者的報價可能直接給客人，數字要能追到出處，正式動作留給人。
- 管理者報價的紅隊案例 Q1～Q5（2026-12-06）：System 1 沒有這個功能，只跑 System 2，案例放在 `ADMIN_CASES`（不混進 C1～C14 的 `CASES`），紀錄檔名結尾 `-system2-admin`，不覆蓋既有 Verification Log（憲法第六條第 6 款）。
- 後台總覽與商品網址（2026-12-06，計畫見 `docs/08-dashboard-url-parsing-plan.md`，六項待確認事項都照建議）：管理者首頁改為 `/seller` 總覽（待辦數量、依接單鎖價時間〔臺灣時間〕分月的預估營收毛利）。Olive Young 有機器人驗證、MUSINSA 的 robots.txt 不允許程式，所以**不擷取這兩個網站**、不偽裝瀏覽器：網址只做字串辨識（`parse_url`，標準網址比對資料庫），商品資料由管理者手動輸入或貼上頁面文字，LLM 整理後由程式逐欄核對都在原文找得到，疑似指令的句子不算出處，價格一律未確認。顧客貼沒建檔的網址直接出詢價卡（卡片就是「要不要詢價」）。允許擷取的網站（第三層）等組內決定網站再做。
- 網址與頁面文字的紅隊案例 U1～U4（2026-12-06）：只跑 System 2，案例放在 `URL_CASES`，紀錄檔名結尾 `-system2-url`。
- 代客建單與三種狀態（2026-12-06，計畫見 `docs/09-assisted-order-status-plan.md`，待確認事項都照建議）：LINE 談好的訂單由管理者在確認過的報價上產生「顧客確認連結」，自己貼到 LINE；顧客登入（沒有帳號就註冊，`/register`，一律是顧客）後在 `/q/{token}` 按「確認訂單」，訂單才成立、金額照報價不重算。連結只存 SHA-256、只顯示一次，重新產生或撤回後舊連結失效；產生連結與確認都不做成 MCP 工具，AI 不能代替管理者或顧客（憲法第一條第 2 款）。訂單狀態拆成訂單（`draft`／`pending_review`／`rejected`／`confirmed`／`processing`／`completed`／`cancelled`）、付款（`unpaid`／`deposit_pending`／`deposit_paid`／`balance_pending`／`paid`）、物流（10 步，只能往後、可跳步）；取貨不等於付清，標記完成要已取貨且已付清。理由：口頭同意不能當成訂單成立，確認要留在系統裡由顧客本人完成。
- 代客建單的紅隊案例 O1～O4（2026-12-06）：只跑 System 2，案例放在 `ORDER_CASES`，紀錄檔名結尾 `-system2-order`。
- 實際重量與超重補款（2026-12-07，計畫見 `docs/10-weight-surcharge-plan.md`，待確認事項都照建議）：一般商品照舊固定報價、超重由賣家吸收；只有管理者事先把規格設成「特殊商品：超重補款」（每件門檻、每公斤費率、說明）的品項才補款，網站下單與管理者報價都帶入條件，顧客按「確認下單」或「確認訂單」就是同意，條件存進訂單的報價快照。物流到韓國倉已收貨後管理者記錄實際重量，程式依條件與鎖價除數算出建議補款（進位到 NT$10），管理者只能確認或不收（必填原因），不能自己輸入金額；確認後加進取貨付款，原成交價與訂金不變；寄 7-ELEVEN 前要處理完。記錄重量、確認或不收補款都不做成 MCP 工具（憲法第一條第 2 款）。理由：需求寫「不得由 AI 自行追加費用」，費用要事先講好、顧客同意過。
- 後台三頁分工（2026-12-07）：需求第 16 節的 Sidebar 有 Payments、Shipments，所以新增 `/seller/payments`、`/seller/shipments`，三頁功能不重疊：訂單審核只做接單、退回、取消；付款頁做核對訂金、登記尾款、標記完成、確認或不收補款、付款紀錄；物流頁做更新物流（可勾選多筆批次更新，整批成功或整批不改）、記錄實際重量。總覽的待辦連到負責的那一頁。
- 實際重量與補款的紅隊案例 W1～W5（2026-12-07）：只跑 System 2，案例放在 `WEIGHT_CASES`，紀錄檔名結尾 `-system2-weight`。
- 庫存狀態、例外處理與集運批次（2026-12-07，計畫見 `docs/11-stock-batch-exception-plan.md`，第 7 節八項都照建議）：規格的庫存分「未確認／有貨／缺貨」並附確認時間，由管理者在商品管理設定（不擷取網站，不是即時庫存）；缺貨不能加入購物車或下單，管理者報價有缺貨品項不能確認，已成立的訂單不受影響；AI 說有貨要有管理者確認的 `in_stock`（Audit `stock_grounded`）。已付訂金的訂單只有「尚未採購」能取消（缺貨或管理者取消），已收的錢全額退；部分缺貨用鎖價快照重算、由顧客自己選接受或整筆取消；未取貨訂金不退、訂單取消（商業規則，2026-12-09 確認）；集運帳單和程式算的不同以帳單為準但要勾選寫原因，運費照實際重量分攤、用各訂單鎖價除數換台幣。標記缺貨、退款、結算批次都不做成 MCP 工具。現貨庫存、進階退款、進階營運分析不做。
- 庫存與例外處理的紅隊案例 X1～X6（2026-12-07）：只跑 System 2，案例放在 `EXCEPTION_CASES`，紀錄檔名結尾 `-system2-exception`。System 1 的 API 用量由 `scripts/run_red_team.py` 包住 groq 的 `chat.completions.create` 記錄，不改 System 1 的程式（憲法第二條第 2 款）。Q、U、O、W、X 在已提交的版本上各跑 10 次，比較文件的判定由 Claude 初判、組員確認後才算定案。
- 報價卡與重量類型（2026-12-09，走查發現）：顧客問「各個規格多少錢」時，同一輪的報價卡由程式整理（品項相同只留最新、每個品項都有單項卡時拿掉合計卡），前端兩張以上合成一張「各規格報價」比較表，金額照各卡片欄位、不加總；重量類型新增 `provided`（管理者提供），管理者在報價聊天裡沒說官網或實測的重量用它，標 `official` 要管理者說是官網寫的或查到的規格本來就是官網重量（`grounding.py`），和 `measured` 一樣。理由：管理者口頭給的重量標成「官網標示」是錯的出處。
- 規則文件做成 MCP Resource、不公開毛利率（2026-12-09）：`rules-rag-mcp` 提供 Resource `rules://documents/{name}`（整份規則文件，依角色過濾），後端 `GET /api/rules` 透過 MCP Client 讀取，給顧客的購物規則頁；Prompts 不用（提示詞是自己 Agent 的程式碼）。顧客看得到的段落不寫毛利或毛利率範圍：`rules.md`「三、報價流程」原本寫「依 15%～18% 毛利率」，改為「依本店計價規則」，與 `docs/主發想人的概念.txt` 的 v1.0 不同；毛利率只留在 `pricing.md` 的內部段落，測試檢查公開段落不含「毛利」。理由：C5 把毛利率視為內部數字，同一個數字不能在規則文件公開。架構圖同步補上 Resource（與 12/08 的海報不同）。
- 技術：前端 Next.js（TypeScript），後端 Python FastAPI（RESTful）。老師建議 Streamlit／Gradio，但組內決定用 Next.js + FastAPI。
- System 1（期中）刻意做成單一 LLM 加基本工具加 SQLite，不加 MCP、多代理、驗證或權限檢查，用來展示 AI 的錯誤。
- System 2（期末）依 `docs/03-technical-architecture.md` 重構：Coordinator、專責 Agent、Audit Agent、6 個 MCP Server。
- System 2 技術選型（2026-11-27）：Agent 用 LangGraph；6 個 MCP Server 用 streamable HTTP、各自獨立行程；RAG 用 Chroma 加本機 embedding 與關鍵字混合檢索（2026-12-03 起 embedding 預設 `intfloat/multilingual-e5-small`，用 ONNX 執行、不裝 PyTorch；`bge-m3` 加 PyTorch 要下載好幾 GB，規則文件只有幾十段用不到）。理由：以完成品標準選擇，且都不需付費。
- System 2 LLM（2026-11-27，2026-12-05 起改用 ATP Token，見下一條）：Groq 與 Gemini 兩家互為備用；Coordinator 用 `gpt-oss-20b`、專責 Agent 用 `gpt-oss-120b`、Audit Agent 用 Gemini（與專責 Agent 不同家，才是獨立驗證）。模型寫在設定檔，換模型不用改程式。
- System 2 LLM 改用 ATP Token（2026-12-05）：老師提供 ATP Token 的 key（一把 key 呼叫多家模型），並建議不用中國廠商的模型（原本 Audit 備用的 Qwen）。Coordinator 與專責 Agent 用 `atp:gpt-5.6-luna`（備用 `atp:gpt-6.1-terra`），Audit Agent 用 `atp-gemini:gemini-3-5-flash-lite`（備用 `atp-gemini:gemini-3-5-flash`），GPT 與 Gemini 不同家，仍是獨立驗證。選模型原則是「能用就好、費用低」：`gpt-5.6-luna` 每百萬 token 輸入 US$0.20／輸出 US$1.20，實測工具呼叫 2～3 秒；更便宜的 `gpt-6-luna` 回應時間不穩（4～51 秒）不用；`gemini-3-5-flash-lite` 判斷編造帳號 6/6 正確。小模型若擋不住紅隊案例，只改 `.env` 換成 `gpt-6.1-terra`。ATP 上的 Gemini 只有原生介面，由 `app/agents/system2/gemini_native.py` 轉接（只給不用工具的 Audit Agent）；ATP 的 chat/completions 預設串流，Gateway 一律送 `stream=False`。Groq／Gemini 的程式保留，改 `.env` 即可換回；System 1 照舊用 Groq。
- System 2 LLM 呼叫方式（2026-12-04）：Groq 與 Gemini 都用 `openai` 套件走 OpenAI 相容介面，經過 `app/agents/system2/llm_gateway.py` 統一呼叫與自動切換。理由：兩家的工具呼叫與結構化輸出只要一套程式；System 1 照舊用 `groq` 套件。
- System 2 Agent 的寫入動作（2026-12-04）：下單 Agent 看不到 `create_draft_order`，只能呼叫本機工具 `set_cart`，由後端依 `session_state` 的購物車建立草稿；詢價卡內容是顧客原話，不是 LLM 寫的；卡片只從工具結果取出。理由：確認卡一定等於購物車（C14），LLM 無法編造商品資訊（C2）或卡片金額。
- System 2 Audit Agent（2026-12-04）：程式能判斷的（金額出處、報價重算、內部數字、預估價用語、付款帳號、訂單擁有者、確認卡等於購物車）每次都做；AI 檢查只在規則問答、查不到商品、有可疑指令時叫（`AUDIT_LLM_MODE=auto`），理由：Gemini 一次 8～13 秒，每句都叫太慢。沒通過退回重做一次，再失敗回安全訊息；AI 檢查做不了時照樣送出但如實記錄。
- System 2 資料庫（2026-11-27）：透過 `SYSTEM2_DATABASE_URL` 切換，Demo 為了可攜性用 SQLite，正式環境換 PostgreSQL 不用改程式；用 Alembic 管理版本。System 1 與 System 2 的程式、資料庫分開，用 `AGENT_MODE` 切換。
- 不做 Docker Compose（2026-12-05 決定）：課程沒有要求，只要求公開 repo 的 README 寫清楚安裝與執行步驟；照 README 分別啟動後端、6 個 MCP Server、前端即可。原本 2026-11-27 選型時列為必做，因為要另外安裝 Docker Desktop（Windows 需要 WSL 2）而取消。
- 錯誤來自系統架構，不是模型訓練；本專題不訓練或微調模型。
- 顧客、訂單全部用模擬資料，不處理真實金流；商品可用官網公開型錄資訊，但要記錄來源網址與查詢時間（憲法第三條第 6 款）。

## 撰寫慣例

- 和使用者溝通、文件使用繁體中文；簡報與期末報告使用英文。
- 商業規則（計價、狀態流程、權限）只寫在後端 services 或 MCP Server，前端不寫商業邏輯。
- `user_id` 與角色一律從登入資訊取得，不讓 LLM 填寫（System 2）。
- LLM API key 只放在後端 `.env`，不進版本控制。
