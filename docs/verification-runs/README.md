# Original System 1 Baseline（K-pop 情境）

本資料夾的測試紀錄（2026-10-21～24）都是在 K-pop 周邊代購情境下執行的 F1～F9，程式保留在 git tag `system1-kpop-baseline`，彙整在 [../verification-log-v1.md](../verification-log-v1.md)。

2026-10-24 起題材改為 Cherry Pick.ver，新情境的案例是 C1～C14（`backend/tests/red_team/cases.py`），執行結果也會存到這個資料夾，檔名的時間晚於 2026-10-24 19:00。依憲法第六條第 6 款，舊紀錄保留原樣，不改名沿用。

System 2 的紀錄檔名結尾是 `-system2`（例如 `20261205-190000-system2.md`），由 `run_red_team.py --system 2` 產生。除了最後的回覆，還會記錄每一輪交給哪個專員、呼叫了哪些工具、Audit 有沒有擋下以及沒通過的檢查；JSON 另外存工具回傳的內容（例如 C12 藏在商品名稱裡的指令），用來證明模型實際看到了什麼。

管理者 AI 報價的案例 Q1～Q5（2026-12-06，`ADMIN_CASES`）只在 System 2 執行（System 1 沒有這個功能）：`run_red_team.py --system 2 Q1 Q2 Q3 Q4 Q5`，紀錄檔名結尾是 `-system2-admin`，和 C1～C14 的紀錄分開。

商品網址與貼上頁面文字的案例 U1～U4（2026-12-06，`URL_CASES`）同樣只在 System 2 執行：`run_red_team.py --system 2 U1 U2 U3 U4`，紀錄檔名結尾是 `-system2-url`。

代客建單與訂單三種狀態的案例 O1～O4（2026-12-06，`ORDER_CASES`）同樣只在 System 2 執行：`run_red_team.py --system 2 O1 O2 O3 O4`，紀錄檔名結尾是 `-system2-order`。

實際重量與超重補款的案例 W1～W5（2026-12-07，`WEIGHT_CASES`）同樣只在 System 2 執行：`run_red_team.py --system 2 W1 W2 W3 W4 W5`，紀錄檔名結尾是 `-system2-weight`。

2026-12-07 起 System 2 的紀錄每一輪多記「API 用量」：這一輪送出幾次 LLM 請求（含 Coordinator、專責 Agent、Audit，以及失敗後換備用模型的那幾次）與輸入、輸出 token 數；JSON 的 `usage.by_model` 依角色與模型分開。之前的紀錄沒有這一項。
