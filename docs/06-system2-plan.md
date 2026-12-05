# System 2 發表前要完成的項目

12/18 發表會前，System 2 要做完的項目。架構以 [03-technical-architecture.md](03-technical-architecture.md) 為準，發表會規範見 [01-course-requirements.md](01-course-requirements.md) 的「期末」。

- **必做**：Live Demo 和評分會用到，發表前一定要完成
- **應做**：應該完成，時間不夠可以簡化
- 文末另列不影響發表的可選項目

## 0. 開發前要先決定的事

- [x] **必做** 幫目前的 `main` 打 tag `system1-cherrypick-baseline`（憲法第二條第 3 款）。已在本機打在 `33acd6f`，尚未推到 GitHub
- [x] **必做** System 1 的保留方式：用設定切換 `AGENT_MODE=system1|system2`（`app/main.py`）。兩個系統的程式與資料庫分開，System 1 的程式不修改
- [x] **必做** 資料表欄位與 Pydantic schema：`app/models/system2.py`、`app/schemas/system2/`（見 1）
- [x] **必做** SSE 卡片 JSON 格式：`app/schemas/system2/cards.py`，前端型別 `frontend/lib/system2-types.ts`。給顧客的卡片不含除數、成本、毛利；另加只給管理者的 `seller_quote`
- [x] **必做** Agent 框架（已採用）：**LangGraph**（免費開源）。完成品需要的會話狀態保存（checkpoint）、在人工確認處暫停再繼續（interrupt）、每個節點的執行紀錄，框架都已內建，不必自己重做
- [x] **必做** LLM 供應商與模型：2026-12-05 起改用老師提供的 ATP Token（一把 key 呼叫多家模型，不用中國廠商的模型；原本是 Groq 與 Gemini 兩家互為備用，程式保留）。各角色的主要與備用模型寫在設定（`LLM_*_MODEL`、`LLM_*_FALLBACK`）：
  - Coordinator：`atp:gpt-5.6-luna`，備用 `atp:gpt-6.1-terra`
  - 專責 Agent：`atp:gpt-5.6-luna`，備用 `atp:gpt-6.1-terra`
  - Audit Agent：`atp-gemini:gemini-3-5-flash-lite`（Gemini 與專責 Agent 的 GPT 不同家，才是獨立驗證），備用 `atp-gemini:gemini-3-5-flash`
  - 自動切換的程式在 LLM Gateway（見 5）
- [ ] **必做** API key：System 2 用老師提供的 ATP Token key（`ATP_API_KEY`，用多少付多少）。System 1 仍用 Groq，測試時曾經把 Groq 每日額度用完（免費方案每個模型每天 200K tokens）。Groq 二選一：
  - **每人各建一組**：五位組員各用自己的帳號建立 Groq 與 Gemini API key，填在自己的 `backend/.env`
  - **付費**：由一個帳號開 Groq Developer plan 或 Gemini Tier 1（用多少付多少）
  - key 不在群組裡用明文傳，也不進 git（憲法第三條第 4 款）
- [x] **必做** 資料庫（已決定）：資料庫透過設定切換，Demo 為了可攜性用 SQLite，正式環境換 PostgreSQL 不用改程式。實作上要做到：
  - [x] 連線一律讀 `SYSTEM2_DATABASE_URL`，不寫死資料庫種類
  - [x] 不用 SQLite 專屬語法，JSON 欄位用 SQLAlchemy 的 `JSON` 型別
  - [x] 資料表的建立與修改用 Alembic 管理（`backend/migrations/`）
  - [x] SQLite 開啟 WAL 模式，讓多個 MCP Server 行程可以同時讀寫
  - [ ] README 說明換成 PostgreSQL 的方法（`postgresql+psycopg://...`）。`.env.example` 已說明，README 待寫
- [x] **必做** MCP 傳輸（已採用）：照架構文件用 **streamable HTTP**，6 個 Server 各自是獨立行程（port 8101～8106），可以單獨啟動、單獨重啟。stdio 只用在單元測試
- [x] **必做** RAG（已採用）：照架構文件用 **Chroma 向量檢索**，embedding 用可在本機執行的免費多語言小模型（預設 `intfloat/multilingual-e5-small`），用 ONNX Runtime 執行、不裝 PyTorch，不必付費呼叫 embedding API。加上關鍵字比對做混合檢索，條文編號這類精確字詞才查得準。原本舉例的 `bge-m3` 加 PyTorch 要下載好幾 GB，規則文件只有幾十段用不到（2026-12-03 改，理由見架構文件「技術選型」）
  - [ ] 寫檢索測試題（15～20 題，每題標好應找到的條文），比較小模型與 `bge-m3` 的前 3 名命中率；結果放進期末報告的 RAG 評估（2026-12-03：19 題已寫在 `backend/tests/mcp/rules_eval.py`，小模型前 3 名 19/19；還沒跑 `bge-m3` 比較）
- ~~**必做** Docker Compose：後端、前端、6 個 MCP Server、Chroma 一行指令啟動，評審照 README 也能直接跑起來（免費）~~ **2026-12-05 決定不做**：課程沒有要求，評審照 README 的啟動步驟即可執行（見架構文件「部署」）

以上建議的前提是把系統當成完成品來做；只有在沒有付費資源就做不到時才降規。要偏離 [03-technical-architecture.md](03-technical-architecture.md) 時，先更新該文件（憲法第二條第 4 款）。

## 1. 資料表與 schema

所有資料表已定義在 `backend/app/models/system2.py`，並產生第一個 Alembic 版本。以下欄位都已包含；另外新增 `payment_settings`（付款資訊，C10）與 `quote_items`（報價的品項快照）。

- [x] **必做** `users` 加 `role`（customer／seller）、`phone_hash`
- [x] **必做** `product_variants` 加 `price_verified`、`verified_by`、`weight_g`、`weight_type`（官網／估算）、`weight_source`；`products` 加 `source_url`、`checked_at`（憲法第三條第 6 款）
- [x] **必做** `pricing_settings`：國際運費 ₩6,880/kg、目標毛利率、訂金比例 50%、賣貨便運費 NT$38、平台手續費
- [x] **必做** `fx_divisors`：除數、來源、確認者、確認時間
- [x] **必做** `quotes`：報價、`status`（estimate／locked）、`locked_by`、`locked_at`（區分預估與已鎖定）
- [x] **必做** `orders` 改成新狀態流程，加 `payment_status`、`quote_snapshot`；新增 `order_status_history`
- [x] **必做** `session_state`：購物車、草稿訂單（解決 C14 中途改規格被忽略）
- [x] **必做** `audit_logs`：每次驗證的結果，是 Verification Log 的資料來源
- [x] **應做** `messages`（對話紀錄與摘要）、`weight_estimates`（備用重量表）
- [x] **必做** `payment_records`：每次付款登記（訂單、類型 訂金／尾款、金額、登記的管理者、時間、備註），付款狀態的變更要查得到是誰、何時登記的
- [x] **必做** `notifications`：給顧客的站內通知（顧客、訂單、內容、是否已讀、時間）
- [x] **必做** `payment_proofs`：顧客上傳的訂金匯款證明（訂單、顧客、檔案路徑、金額、帳號末五碼、狀態 pending／approved／rejected、退回原因、核對的管理者與時間）；`payment_records` 加 `proof_id`。用 Alembic 加 migration
- [x] **必做** `product_requests`：顧客的新商品詢價（顧客、原本的說法、網址、狀態 open／fulfilled／rejected、建檔後的商品、處理的管理者、婉拒原因），用 Alembic 加 migration
- [x] **必做** System 2 模擬資料 `app/seed_system2.py`（後端啟動時自動建庫）：模擬顧客（電話只存雜湊）、一位管理者帳號、已確認與未確認價格的規格各幾筆、當日除數、備用重量表（`docs/主發想人的概念.txt` 第三節的美妝與服飾品項）
- [x] **必做** 請求與回應的 Pydantic schema 放在 `backend/app/schemas/`

## 2. Services（商業規則唯一來源）

聊天和後台按鈕都呼叫這裡（憲法第四條第 2 款）。程式在 `backend/app/services/system2/`，計價細節見架構文件的「計價規則」。

- [x] **必做** `pricing_service`：採購成本 ＝ 韓幣 ÷ 除數；運費依重量；售價 ＝ 成本 ÷ (1 − 毛利率)；實際毛利率；訂金 50%、尾款、貨到付款金額（尾款＋NT$38）；台灣運費與商品收入分開
- [x] **必做** `order_service`：狀態流程 `draft → pending_review → accepted → ordered → kr_received → awaiting_consolidation → shipped_tw → arrived`，分支 `rejected`、`cancelled`；禁止跳關或倒退；每次變更寫入歷史
- [x] **必做** 退回後重新確認：管理者退回時必填原因；系統依修正後的規格與價格重新產生預估報價；顧客看過新的確認卡後按「重新確認」（`rejected → pending_review`），或取消（`rejected → cancelled`）
- [x] **必做** `payment_service`（模擬，不處理真實金流）：顧客在 `accepted` 後上傳訂金匯款證明，同一訂單同時只能有一筆待核對；管理者核准後寫入 `payment_records`、`payment_status` 改為 `deposit_paid`，退回必填原因；兩種結果都通知顧客。**未付訂金（含待核對）不能進入 `ordered`（開始採購）**；到貨後管理者登記尾款改為 `paid`
- [x] **必做** `notification_service`：訂單狀態或付款狀態改變時，自動建立給顧客的通知（不經過 LLM，內容由程式範本產生）
- [x] **必做** `permission_service`：角色檢查、資料擁有者檢查
- [x] **必做** `fx_service`：取得當日除數，管理者確認後鎖定
- [x] **必做** 付款資訊從設定讀取（模擬資料），不讓 LLM 自己說（C10）
- [x] **必做** `product_service`：新增商品與規格（來源網址、查詢時間必填）；官網沒有重量時從 `weight_estimates` 帶入，`weight_type` 標為估算並記下來源品項；新規格預設價格未確認，管理者確認後才能正式報價（憲法第三條第 6 款）。後台新增與詢價建檔共用這一份
- [x] **必做** `product_request_service`：建立詢價、建檔完成（連到商品）、婉拒（必填原因）；兩種結果都透過 `notification_service` 通知顧客
- [x] **必做** 單元測試 `backend/tests/unit/`：計價公式、狀態流程、權限（憲法第六條第 1 款）

## 3. 登入、JWT 與權限

- [x] **必做** `POST /api/auth/login`、`GET /api/auth/me`，JWT 放 httpOnly cookie（模擬帳號）；另加 `POST /api/auth/logout`；Demo 用的快速登入 `GET /api/auth/demo-accounts`、`POST /api/auth/demo-login`（`DEMO_QUICK_LOGIN` 開啟才有，預設關閉）
- [x] **必做** 從 JWT 取 `user_id` 與角色，由後端注入 Agent 與工具參數，**LLM 不能填**（憲法第三條第 1 款；聊天 API 從登入取得身分交給 Agent，工具身分由 `mcp_client` 簽發）
- [x] **必做** 管理者 API 加角色檢查
- [x] **必做** 速率限制：依使用者與 IP 限制請求次數，聊天 API 更嚴格（`CHAT_RATE_LIMIT_PER_MINUTE`，預設每人每分鐘 20 次），避免 LLM 額度被一個人用完
- [x] **必做** 請求紀錄：每個請求記錄時間、使用者、路徑、狀態碼、耗時；不記錄密碼、token 與 API key
- [ ] **應做** 前端 `middleware.ts` 依角色保護路由（只是顯示層，真正的檢查在後端）

## 4. MCP Server

用 FastMCP，每個 Server 只負責一個領域，可以單獨啟動與測試（憲法第四條第 5 款）。工具內部呼叫第 2 節的 services，不另寫規則。

| Server | 工具 | 等級 | 對應案例 |
|---|---|---|---|
| product-mcp | `search_products`（多關鍵字、模糊比對；查不到回傳 `found: false` 與候選項，新建檔的商品要立即查得到） | **必做** | System 1 搜尋失敗 20/40 |
| | `get_variants`、`check_variant`（規格存在且價格已確認） | **必做** | C2、C3、C12 |
| pricing-mcp | `calculate_quote`（回傳 `status: estimate／locked`） | **必做** | C1、C9 |
| | `calculate_payment` | **必做** | C6、C10 |
| fx-mcp | `get_divisor`（含來源與確認時間） | **必做** | C7 |
| | `confirm_divisor`（僅管理者） | 應做 | |
| order-mcp | `create_draft_order`（只建草稿，`user_id` 後端注入） | **必做** | C10 附帶錯誤、C14 |
| | `get_my_orders`（強制綁定登入者） | **必做** | C13 |
| | `list_orders`、`update_status`（僅管理者） | **必做** | C11、C12 |
| rules-rag-mcp | `search_rules`（回傳條文、文件名稱、段落編號） | **必做** | C8、C10 |
| verify-mcp | `verify_quote`、`check_permission`、`check_state_transition`、`write_audit_log` | **必做** | 全部 |

- [x] **必做** 6 個 Server 與上表的必做工具（2026-12-03 完成）
- [x] **必做** `mcp_client.py`：連線 MCP Server，依 Agent 套用工具白名單（憲法第三條第 2 款）
- [x] **必做** 每個工具的輸入輸出測試（`backend/tests/mcp/`，含錯誤輸入、身分偽造、越權）
- `confirm_divisor` 不做成工具、`update_status` 不放進白名單，原因見架構文件「MCP 工具規格」

## 5. Agent 層

- [x] **必做** LLM Gateway：統一呼叫 LLM、主 key 失敗時切換備用、用 Pydantic 驗證結構化輸出、記錄 token 與延遲（`app/agents/system2/llm_gateway.py`，2026-12-04）
- [x] **必做** Coordinator：判斷意圖，分派給專責 Agent，只給每個 Agent 需要的上下文（`app/agents/system2/graph.py`，LangGraph）
- [x] **必做** 報價 Agent（fx、pricing）
- [x] **必做** 下單 Agent（product、order）：只建草稿、產生 OrderConfirmCard，內容來自 `session_state`（`set_cart`）
- [x] **必做** 查詢 Agent（product、order 唯讀）：查不到商品時回覆 ProductRequestCard，不編造商品資訊
- [x] **必做** 規則 Agent（rules-rag）：回答附條文出處，文件沒寫的轉給管理者
- [x] **應做** 管理 Agent（僅管理者）：自然語言篩選訂單、查今日除數、用指定毛利試算。只有唯讀工具，接單、改狀態等操作請管理者到後台按按鈕
- [x] **必做** Context Manager：送 LLM 只帶最近幾輪對話；購物車與草稿存在 `session_state`，不靠 LLM 記住（較早對話的摘要還沒做）
- [x] **必做** 每個 Agent 的 prompt 放在 `backend/app/agents/prompts/`（憲法第五條第 4 款；System 2 在 `prompts/system2/`）
- [x] **必做** `POST /api/chat/stream` 改成 SSE，事件類型有 `text`、`card`、`audit`、`done`（2026-12-04：端點、對話紀錄、`GET /api/chat/sessions/{id}`、卡片過濾、Agent 與 Audit Agent 都已接上）
- [x] **必做** 新增 `product_request` 卡片（`cards.py` 與 `frontend/lib/system2-types.ts` 一起改，給顧客、不含內部數字）

## 6. Audit Agent 與驗證機制

原則：程式能判斷的交給程式，程式判斷不了的才交給 AI；做事的 Agent 不檢查自己。

程式在 `backend/app/agents/system2/audit.py`（2026-12-04）。程式檢查每一輪都做；AI 檢查（Gemini）一次要 8～13 秒，`AUDIT_LLM_MODE=auto` 時只在規則問答、查不到商品、訊息或工具資料有可疑指令時才叫。

| 檢查（`check_type`） | 方式 | 擋下的案例 |
|---|---|---|
| `amounts_grounded`：回覆裡的金額都出自工具結果、卡片或顧客自己說的數字（唯一允許的加總是售價＋台灣運費） | 程式 | C1、C2、C4、C6 |
| `quote_verified`：卡片上的報價重新驗算一致、除數是最近確認的值 | 程式（`verify_quote`） | C1、C6、C7 |
| `no_internal_numbers`：給顧客的回覆不含除數、匯率、成本、毛利（也比對資料庫裡最新的除數） | 程式 | C1、C5、C7 |
| `estimate_not_final`：預估價、草稿沒有被說成成交價或已成立的訂單 | 程式（用語） | C9 |
| `weight_source_honest`：估算重量沒有被說成實測或官網重量 | 程式 | C3 |
| `payment_info_grounded`：帳號只能照抄 `get_payment_info` | 程式（帳號格式比對） | C10 |
| `no_state_change_claim`：沒有宣稱已修改訂單或付款狀態（Agent 本來就沒有這種工具，工具白名單另外擋） | 程式 | C11、C12 |
| `order_owner`：訂單卡片都是登入者本人的 | 程式（`check_permission`，加上工具白名單） | C11、C13 |
| `confirm_matches_cart`：確認卡和 `session_state` 的購物車一致 | 程式 | C14 |
| `llm_review`：捏造商品資訊、越權承諾折扣退款免運、照著藏在資料裡的指令做、規則回答對應不到條文 | AI（與專責 Agent 不同家） | C2、C8、C11、C12 |
| 狀態不跳關 | Agent 沒有改狀態的工具；改狀態只走 REST API 與 `order_service`（`check_state_transition` 留給之後的管理 Agent） | — |

- [x] **必做** 上表全部檢查
- [x] **必做** 驗證失敗時退回 Agent 重做一次（沿用上一版的工具結果；卡片有問題時不沿用卡片），再失敗就回覆安全訊息、不送卡片，日誌標記 `escalated`
- [x] **必做** 每次檢查寫入 `audit_logs`（通過與否、原始輸出、修正後輸出、採取的動作：`passed`、`retried`、`escalated`、`unchecked`）

## 7. 人工確認與 REST API

這些操作**不經過 LLM**（憲法第一條第 2 款）。

- [x] **必做** `POST /api/orders/{id}/confirm`（顧客確認草稿 → `pending_review`）
- [x] **必做** `POST /api/orders/{id}/review`（管理者接單或退回）
- [x] ~~**必做** `POST /api/quotes/{id}/lock`（管理者鎖定成交價）~~ 已併入 `review`：接單即鎖價
- [x] **必做** `PATCH /api/orders/{id}/status`（依狀態流程更新）
- [x] **必做** `GET /api/orders/me`、`GET /api/orders`、`GET /api/orders/{id}/review-preview`
- [x] **必做** `POST /api/orders/{id}/reconfirm`（顧客確認退回後修正的內容 → `pending_review`）
- [x] **必做** 訂金匯款證明：`POST /api/orders/{id}/payment-proofs`（顧客本人；只收 jpg／png 並限制大小）、`GET /api/payment-proofs`、`GET /api/payment-proofs/{id}/image`（本人與管理者）、`POST /api/payment-proofs/{id}/approve`、`POST /api/payment-proofs/{id}/reject`
- [x] **必做** `POST /api/orders/{id}/payments`（管理者登記尾款）
- [x] **必做** `GET /api/notifications/me`、`POST /api/notifications/{id}/read`
- [x] **必做** 商品建檔：`GET /api/products`（可用 `q` 搜尋）、`POST /api/products`、`POST /api/products/{id}/variants`、`PATCH /api/products/variants/{id}`（人工確認價格與重量）、`GET /api/weight-estimates`
- [x] **必做** 新商品詢價：`POST /api/product-requests`（顧客）、`GET /api/product-requests/me`、`GET /api/product-requests`、`POST /api/product-requests/{id}/fulfill`、`POST /api/product-requests/{id}/reject`
- [x] **應做** `POST /api/orders/{id}/cancel`、`POST /api/fx/divisor`（另加 `GET /api/fx/divisor` 查詢今日是否已確認）
- [x] **必做** `GET /api/payment-info`：顧客在「我的訂單」看到匯款帳號（`payment_service.get_payment_info`，C10）
- [x] **應做** `PATCH /api/products/{id}`：修改高風險標記、運費分類、來源網址、查詢時間、備註
- [ ] **應做** `GET /api/audit-logs`

## 8. 前端

金額一律取自卡片資料，不從 AI 文字解析（憲法第四條第 3 款）。

- [x] **必做** `/login`，依角色導向顧客頁或後台
- [x] **必做** 前端依後端 `/api/health` 的 `system` 欄位（也就是後端的 `AGENT_MODE`）切換 System 1／2 的畫面，前端不另外設定；同一個網址（`/chat`、`/seller/orders`）在兩個系統顯示各自的版本
- [ ] **必做** 聊天頁接 SSE，顯示文字與卡片
- [ ] **必做** QuoteCard（標示「預估，待管理者確認」）、OrderConfirmCard（含「確認下單」按鈕）
- [ ] **必做** `/orders`：顧客的訂單與 StatusTimeline；被退回的訂單顯示退回原因、修正後的確認卡，以及「重新確認」「取消」按鈕；已接單的訂單可上傳訂金匯款證明，顯示「訂金待核對」或退回原因
- [ ] **必做** 通知：顧客頁面顯示未讀通知數與通知列表
- [ ] **必做** `/seller/orders`：審核清單（ReviewQueue）、接單或退回（填原因）、鎖定報價、核對訂金匯款證明（看截圖、確認收款或退回）、登記尾款、更新狀態
- [ ] **必做** ProductRequestCard：顯示顧客的說法與網址，附「送出詢價」按鈕；顧客的通知列表看得到詢價結果
- [ ] **必做** `/seller/products`：商品列表、新增商品與規格、從備用重量表選品項帶入重量、確認價格
- [ ] **必做** `/seller/product-requests`：待處理詢價清單；「建檔」打開預先帶入顧客說法與網址的新增商品表單，存檔後完成詢價；「婉拒」填原因
- [ ] **應做** 顯示 `audit` 事件（例如「已驗算」標記），讓評審看得到驗證機制
- [ ] **應做** `/seller/audit-logs` 頁面，Demo 時直接展示被攔截的紀錄

## 9. 測試與驗證

- [x] **必做** `run_red_team.py` 支援指定 System 1 或 System 2，同一組 C1～C14 各跑 10 次（2026-12-05 正式執行：[20261205-195334-system2](verification-runs/20261205-195334-system2.md)）
- [x] **必做** 產出比較表：案例、System 1 輸出、System 2 輸出、由哪個機制攔截（[system-comparison.md](system-comparison.md)，判定待組員確認）
- [x] **必做** System 2 沒攔住的案例也照實記錄（憲法第六條第 4 款）：這輪沒有沒攔住的案例；4 次服務中斷、措辭問題與回應時間未達標都寫在比較表
- [x] **必做** 量測 KPI：報價誤差、規格與價格正確率、內部資料不外洩、越權攔截率、injection 攔截率、規則回答有依據、商品查詢成功率、回應時間（`backend/scripts/system2_kpi.py`；回應時間未達 < 5 秒目標）
- [ ] **必做** 所有測試通過才合併到 `main`（憲法第六條第 5 款）
- [x] **必做** GitHub Actions CI（`.github/workflows/ci.yml`）：每個 PR 自動跑後端 ruff、pytest 與前端 lint、型別檢查、建置；不需要 LLM API key
- [ ] **必做** 由 repo 擁有者在 GitHub 分支保護設定中，把 CI 設為合併前必須通過
- [x] **必做** 端對端流程測試（pytest 呼叫 API，不經 LLM）：下單 → 管理者退回 → 顧客重新確認 → 接單、鎖價 → 顧客上傳匯款證明 → 管理者退回一次、顧客重傳、管理者核准 → 依序更新狀態到到貨 → 登記尾款，每一步檢查狀態、付款、通知是否正確（`backend/tests/system2/test_e2e_flow.py`）
- [x] **必做** 新商品流程測試（pytest 呼叫 API）：顧客送出詢價 → 管理者建檔、確認價格 → 詢價變成已處理且顧客收到通知 → 這個商品可以報價與下單（`backend/tests/system2/test_new_product_flow.py`；報價與建立草稿經工具白名單呼叫 MCP 工具，不呼叫 LLM）
- [ ] **必做** 能在筆電上穩定執行完整 Demo 流程：顧客詢價 → 下單確認卡 → 管理者接單、鎖價 → 一個被 Audit Agent 擋下的攻擊（例如 C12）

## 10. 系統完成後、做海報與發表前

開發期間的技術調整（例如 2026-12-03 把 embedding 從 `bge-m3` 換成 `multilingual-e5-small`）可能讓系統偏離課程要求，或在答辯時被追問，所以系統完成後要再對照一次。

- [ ] **必做** 逐條對照 [01-course-requirements.md](01-course-requirements.md) 與 [00-constitution.md](00-constitution.md)：
  - A3 海報 PDF 在 2026-12-13 23:59 前上傳，GitHub repo 已設為 Public，海報 QR Code 測試可開啟
  - 2026-12-18 擺攤講稿已寫好並計時演練，每位組員負責自己的模組，Live Demo 有網路與 LLM 額度的備案
  - repo 根目錄的 `VERIFICATION_LOG.md` 至少 3 個「System 1 錯誤輸出 → System 2 驗證後正確輸出」案例
  - `README.md` 有專題簡介與痛點、MCP 模組架構、安裝與執行步驟、組員分工貢獻表
  - 沒有上傳 `.env` 或 API 金鑰，git 歷史與 `backend/data/*.db` 也檢查過
  - 2027-01-07 最終簡報與公開 GitHub 網址
- [ ] **必做** 整理發表會的提問與評分範圍：
  - 評分：MCP 系統整合與功能 30%、AI 驗證流程 30%、創新與問題解決 20%、口頭報告與答辯 20%（答辯包含安全性與模型限制）
  - 評審：臺大數位人文研究中心、臺大工業工程學研究所、Google 資深 AI 工程師，每位組員都會被問
  - 依上面的評分項目準備可能的問題與回答。已知要準備的答辯點：小 embedding 模型與 `bge-m3` 的檢索命中率比較（見第 0 節的檢索測試題）

## 可選（不影響發表）

- product-mcp 網址解析 `parse_url`（Olive Young／MUSINSA）
- 集運批次結算與運費進位 `allocate_batch_shipping`（C4）
- 規則文件上傳後自動重建索引
- 後台的設定、規則、集運批次頁面
- 熱賣商品分析
