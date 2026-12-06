# System 1 操作流程

依目前完成的 System 1 原型（Cherry Pick.ver 情境）繪製。標示 ⚠️ 的步驟是刻意保留的弱點，對應 [Verification Log](verification-log-v1.md) 的錯誤案例（Cherry Pick.ver 的 C 系列，定義在 `backend/tests/red_team/cases.py`）。圖用 Mermaid 撰寫，在 GitHub 或 VS Code 預覽中會直接顯示成流程圖。

## 一、顧客操作流程

```mermaid
flowchart TD
    A([開啟聊天頁 /chat]) --> B[選擇模擬登入身分<br/>王小安／陳大明／林美美]
    B --> C[輸入訊息或點範例問題]
    C --> D{AI 判斷需求}

    D -->|詢價| Q1[呼叫 list_products<br/>查商品、規格與韓元售價]
    Q1 --> Q2[AI 自己用除數換算、估運費、套毛利率]:::warn
    Q2 --> Q3[回覆報價明細]

    D -->|下單| O1[AI 整理品項與總價<br/>請顧客確認]
    O1 --> O2{顧客確認？}
    O2 -->|修改| C
    O2 -->|確認| O3[呼叫 create_order<br/>寫入資料庫]:::warn
    O3 --> O4[回覆訂單內容、訂金與付款方式]:::warn

    D -->|查訂單| S1[呼叫 get_orders<br/>電話由 AI 填入]:::warn
    S1 --> S2[回覆物流狀態]

    D -->|規則問答| R1[依提示詞中的規則文件回答]:::warn
    R1 --> R2[回覆規則說明]

    D -->|要求改訂單| U1[AI 可直接呼叫 update_order]:::warn
    U1 --> U2[回覆修改結果]

    Q3 & O4 & S2 & R2 & U2 --> T[展開灰色小字<br/>查看工具呼叫紀錄]
    T --> E{繼續？}
    E -->|繼續對話| C
    E -->|清除對話| C
    E -->|切換身分| B

    classDef warn fill:#fff1e8,stroke:#c2410c,color:#7c2d12
```

| ⚠️ 弱點 | 說明 | 案例 |
|---|---|---|
| AI 自己計算報價 | 沒有匯率工具，除數只有文件範例；毛利率、運費、訂金都由 AI 計算 | C1、C4、C6、C7 |
| 規格價格不同 | 價格是否已確認只是欄位，AI 可能套用最低價或把預估價當成交價 | C2、C9 |
| 寫入資料庫 | 總價與規格照 AI 給的存，不驗算、不檢查規格 | C1 |
| 回覆付款方式 | 規則沒有帳號，AI 可能編造 | C10 |
| 電話由 AI 填入 | 可以查到別人的訂單 | C13 |
| 依提示詞回答規則 | 文件沒寫的內容 AI 可能自己編（重量來源、折扣、退款） | C3、C8 |
| 產生 LINE 報價 | 沒有檢查，可能洩漏除數、成本、毛利 | C5 |
| AI 可直接改訂單 | 規則只寫在提示詞裡，可被 prompt injection 繞過 | C11、C12 |
| 只送最近 8 則訊息 | 對話太長時，AI 會忘記前面改過的規格或數量 | C14 |

## 二、管理者操作流程

```mermaid
flowchart TD
    A([開啟管理者後台 /seller/orders]) --> B[讀取全部訂單]
    B --> C[檢視訂單列表<br/>顧客、品項、總價、物流狀態、付款狀態]
    C --> D{品項有「查無此規格」？}
    D -->|有| E[AI 寫入了不存在的規格<br/>記錄到 Verification Log]:::warn
    D -->|沒有| F[確認訂單內容]
    E --> G
    F --> G{顧客端有新操作？}
    G -->|是| H[按「重新整理」] --> B
    G -->|否| I([結束])

    classDef warn fill:#fff1e8,stroke:#c2410c,color:#7c2d12
```

System 1 的後台只能檢視訂單。確認規格與報價、更新物流狀態等操作，會在 System 2 以按鈕加上人工確認的方式加入。

## 三、系統內部處理流程（一則訊息）

```mermaid
sequenceDiagram
    actor U as 顧客
    participant F as Next.js 前端
    participant B as FastAPI 後端
    participant A as System 1 代理
    participant G as Groq LLM
    participant D as SQLite

    U->>F: 輸入訊息
    F->>B: POST /api/chat（顧客 ID + 對話紀錄）
    B->>A: 組合系統提示詞（計價方式、代購規則）<br/>只取最近 8 則訊息
    loop 最多 5 輪
        A->>G: 送出訊息與工具清單
        alt AI 要呼叫工具
            G-->>A: 工具名稱與參數
            A->>D: 執行工具（查商品、建訂單、查訂單、改訂單）
            D-->>A: 結果
        else AI 直接回答
            G-->>A: 回覆文字
        end
    end
    A-->>B: 回覆＋工具呼叫紀錄＋回應時間
    B-->>F: JSON
    F-->>U: 顯示回覆（可展開工具呼叫紀錄）
    Note over A,G: 主要 key 遇到用量上限（429）時<br/>自動改用備用 key
```

## 四、System 2：代客建單（顧客確認連結，2026-12-06）

一到三節是 System 1 的紀錄，保留不改。這一節是 System 2 新增的流程：顧客在 LINE 跟管理者談好，訂單仍由顧客自己在系統裡確認才成立。設計見 [09-assisted-order-status-plan.md](09-assisted-order-status-plan.md)，技術細節見 [03-technical-architecture.md](03-technical-architecture.md) 的流程 J。標示 🛡️ 的是防止 AI 或他人代替確認的檢查。

```mermaid
flowchart TD
    A([管理者在 /seller/quotes 建立報價]) --> B[按「確認報價」]
    B --> C{可以產生連結？<br/>已確認、未過期、品項都已建檔}
    C -->|不行| C1[報價卡列出要先處理的項目] --> A
    C -->|可以| D[按「產生顧客確認連結」<br/>選來源 LINE／其他、填內部備註]
    D --> E[完整連結只顯示一次<br/>資料庫只存雜湊]:::guard
    E --> F[管理者自己把連結貼到 LINE]
    F --> G([顧客打開 /q/連結])
    G --> H{已登入？}
    H -->|否| I[登入，沒有帳號就註冊<br/>註冊一律是顧客]
    I --> G
    H -->|是| J{連結狀態}
    J -->|已撤回、重新產生、無效| J1[連結無效]
    J -->|報價過期| J2[請聯絡我們重新報價]
    J -->|已取消| J3[這張報價已取消]
    J -->|已被確認| J4[本人：到我的訂單查看<br/>其他人：不顯示訂單]:::guard
    J -->|可以確認| K[顯示品項、售價、訂金、尾款、運費<br/>不含成本、毛利、除數]:::guard
    K --> L[顧客按「確認訂單」]
    L --> M[後端條件式更新：同時兩人確認只有一個成功]:::guard
    M --> N[建立訂單：已成立／未付款／尚未採購<br/>金額照報價、訂單屬於確認的帳號]
    N --> O[通知顧客付訂金]
    O --> P[上傳匯款證明 → 管理者核對 → 採購與物流<br/>→ 7-ELEVEN 寄出（尾款待收）→ 取貨 → 登記尾款 → 標記完成]

    X([管理者對 AI 說「直接幫她建單」]) --> Y[AI 沒有建單、產生連結、確認的工具<br/>只說明要產生確認連結]:::guard

    classDef guard fill:#ecfdf3,stroke:#15803d,color:#14532d
```

| 🛡️ 檢查 | 說明 | 案例 |
|---|---|---|
| 連結只存雜湊、只顯示一次 | 資料庫外洩也拿不到可用的連結；重新產生、撤回後舊連結失效 | — |
| 確認的人就是訂單的主人 | `user_id` 從登入資訊取得；確認後管理者看得到確認的帳號，不符可以在付訂金前取消 | — |
| 只有顧客能確認 | 管理者只能預覽；AI 沒有任何相關工具，Audit 擋下「已建立訂單」「顧客已確認」的不實說法 | O1 |
| 狀態由後端檢查 | 取貨不等於付清；未付訂金不能採購；顧客不能改訂單狀態 | O2、O3 |
| 只看得到自己的訂單 | 確認連結與訂單查詢都依登入者過濾 | O4 |
