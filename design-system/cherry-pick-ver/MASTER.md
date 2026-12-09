# Cherry Pick.ver 設計系統（Master）

> **使用方式：** 做某一頁時，先看 `design-system/cherry-pick-ver/pages/<頁面>.md`。
> 那個檔案存在的話，裡面的規則**優先於**本檔；不存在就完全照本檔。

---

**專案：** Cherry Pick.ver AI（韓國美妝 × 韓國服飾 × 個人代購管理）
**建立日期：** 2026-11-29
**狀態：** 已定案（2026-12-09 組員確認）
**產生方式：** 用 UI UX Pro Max skill（v2.15.0）搜尋風格、字體、UX 規則，再套上主發想人定的品牌色（`docs/主發想人的概念.txt`〈三、品牌與網站介面修改〉）
**Token 檔：** `tokens.css`（可直接貼進 `frontend/app/globals.css` 的 `@theme`）
**預覽：** `preview.html`（用瀏覽器直接打開）

---

## 一、設計方向

**韓系復古、溫柔、簡潔。** 看起來像一家有溫度的選物小店，而不是一套 AI 工具。

| 項目 | 決定 | 來源 |
|------|------|------|
| 基礎風格 | Soft UI Evolution：柔和陰影、細微層次、對比清楚 | skill `--design-system` 推薦 |
| 復古感來源 | 奶油色紙感底色、襯線標題、細線框、低飽和配色 | 主發想人的品牌視覺建議 |
| 不採用 | 底片顆粒、VHS、漏光等 Vintage Analog 特效 | 太重，會干擾閱讀聊天內容與訂單表格 |
| 色彩模式 | **只做淺色模式** | skill：此類產品避免深色模式 |
| 密度 | 顧客端標準（5/10）、管理者後台偏密（7/10） | skill Design Dials |

### 為什麼沒有用 skill 推薦的配色

skill 以「美妝」判斷，推薦粉紅 `#EC4899` + 紫色 `#8B5CF6`。這組顏色正是 skill 自己列為「AI 感」的「AI 紫／粉漸層」，也和品牌既有的 Cherry Red 衝突，所以**配色以品牌色為準**，只用 skill 的對比度規則推導出輔助色。

---

## 二、色彩

### 品牌色（不可更改）

| 名稱 | Hex | 用途 |
|------|-----|------|
| Cherry Red | `#8C2527` | 主要按鈕、品牌名、重點強調 |
| Dusty Blue | `#89A9B5` | **僅作裝飾與背景**（色塊、分隔、插圖），不可當文字色 |
| Cream | `#F5F0E7` | 頁面底色 |
| Deep Blue Gray | `#354E57` | 主要文字 |

### 語意色票（元件只能用這些變數，禁止直接寫 hex）

| 角色 | Hex | CSS 變數 | 對比度 |
|------|-----|----------|--------|
| Background | `#F5F0E7` | `--color-background` | — |
| Foreground | `#354E57` | `--color-foreground` | 7.78 : 1（在 Background 上） |
| Card | `#FFFFFF` | `--color-card` | — |
| Card Foreground | `#354E57` | `--color-card-foreground` | 8.83 : 1 |
| Primary | `#8C2527` | `--color-primary` | 7.68 : 1（在 Background 上） |
| On Primary | `#FFFFFF` | `--color-on-primary` | 8.72 : 1 |
| Primary Hover | `#6E1C1E` | `--color-primary-hover` | 11.36 : 1（白字） |
| Primary Soft | `#F3E3E1` | `--color-primary-soft` | Cherry 字 7.01 : 1 |
| Secondary | `#89A9B5` | `--color-secondary` | 裝飾用，不放文字 |
| Secondary Soft | `#E3ECEF` | `--color-secondary-soft` | Ink 字 7.36 : 1 |
| Secondary Text | `#4F7381` | `--color-secondary-text` | 4.51 : 1（需要藍色文字時用這個） |
| Muted | `#EDE6DA` | `--color-muted` | — |
| Muted Foreground | `#566A70` | `--color-muted-foreground` | 5.01 : 1（在 Background 上） |
| Border | `#DDD3C3` | `--color-border` | 裝飾線 |
| Border Strong | `#B9AE9C` | `--color-border-strong` | 輸入框外框 |
| Ring | `#4F7381` | `--color-ring` | 鍵盤焦點框 |
| Destructive | `#B3261E` | `--color-destructive` | 6.54 : 1（白字） |

> **注意：** Dusty Blue 在奶油底上只有 2.20 : 1，白字放在 Dusty Blue 上也只有 2.50 : 1，都不到 4.5 : 1。需要藍色文字時一律用 `--color-secondary-text`。

### 訂單狀態色（後台徽章）

狀態**一定要同時有文字標籤**，不能只靠顏色區分（skill 規則：Relying on color alone）。

| 狀態群組 | 包含狀態 | 文字 / 底色 | 對比度 |
|----------|----------|-------------|--------|
| 進行中（info） | 已接單、已完成訂購、韓國端已收貨、等待集運、已寄往臺灣 | `#3E6372` / `#E3ECEF` | 5.42 : 1 |
| 完成（success） | 已到貨 | `#2F6B45` / `#E4EFE6` | 5.37 : 1 |
| 需注意（warning） | 待審核（等管理者處理）、草稿、未付款、已付訂金 | `#7A4E0E` / `#F6E9CF` | 5.98 : 1 |
| 終止（danger） | 已退回、已取消 | `#B3261E` / `#F9E3E1` | 5.32 : 1 |
| 已付清 | 已付清 | `#2F6B45` / `#E4EFE6` | 5.37 : 1 |

> 這只是**顯示用的顏色對應**，不是商業邏輯；狀態本身仍由後端決定（憲法第四條）。

---

## 三、字體

| 用途 | 字體 | 字重 | 說明 |
|------|------|------|------|
| 標題、品牌名 | **Noto Serif TC** | 600 / 700 | 襯線體帶出復古、編輯感 |
| 內文、按鈕、表格 | **Noto Sans TC** | 400 / 500 / 700 | 沿用專案現有字體 |
| 金額、數字 | Noto Sans TC + `font-variant-numeric: tabular-nums` | 500 | 數字對齊，方便比價 |

skill 推薦的 Playfair Display / Inter 只有拉丁字母，沒有中文字，所以改用 Google Fonts 上同風格的思源宋體／思源黑體（skill `google-fonts` 搜尋結果，支援繁體中文）。

**字級：**

| Token | 大小 / 行高 | 用途 |
|-------|-------------|------|
| `--text-xs` | 12px / 1.5 | 徽章、時間戳記（最小，內文不可用） |
| `--text-sm` | 14px / 1.6 | 輔助說明、表格 |
| `--text-base` | 16px / 1.7 | 內文、聊天訊息（中文行高放寬） |
| `--text-lg` | 18px / 1.6 | 卡片標題 |
| `--text-xl` | 22px / 1.4 | 區塊標題（Serif） |
| `--text-2xl` | 28px / 1.3 | 頁面標題（Serif） |

**Google Fonts：**
```css
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+TC:wght@400;500;700&family=Noto+Serif+TC:wght@600;700&display=swap');
```
Next.js 建議改用 `next/font/google` 載入，避免版面跳動（CLS）。

---

## 四、間距、圓角、陰影

### 間距（Density 5/10，標準）

| Token | 值 | 用途 |
|-------|----|------|
| `--space-xs` | 4px | 緊密間隙 |
| `--space-sm` | 8px | icon 與文字之間 |
| `--space-md` | 16px | 標準內距 |
| `--space-lg` | 24px | 卡片內距、區塊間距 |
| `--space-xl` | 32px | 大區塊間距 |
| `--space-2xl` | 48px | 段落外距 |

### 圓角

| Token | 值 | 用途 |
|-------|----|------|
| `--radius-sm` | 6px | 徽章、小按鈕 |
| `--radius-md` | 10px | 按鈕、輸入框 |
| `--radius-lg` | 16px | 卡片、聊天泡泡 |
| `--radius-full` | 9999px | 建議問題 chip |

### 陰影（帶一點藍灰，比純黑柔和）

| Token | 值 | 用途 |
|-------|----|------|
| `--shadow-sm` | `0 1px 2px rgba(53,78,87,0.06)` | 輸入框、chip |
| `--shadow-md` | `0 4px 12px rgba(53,78,87,0.08)` | 卡片 |
| `--shadow-lg` | `0 12px 28px rgba(53,78,87,0.12)` | 彈出視窗、下拉選單 |

---

## 五、元件規格

### 按鈕

| 類型 | 外觀 | 用途 |
|------|------|------|
| Primary | Cherry 底、白字、`--radius-md`、高 44px | 送出、確認建立訂單 |
| Secondary | 白底、`--color-border-strong` 外框、Ink 字 | 取消、清除對話 |
| Ghost | 透明底、Ink 字，hover 時 `--color-muted` 底 | 導覽、次要操作 |
| Destructive | `--color-destructive` 底、白字 | 取消訂單等不可逆操作（需再確認） |

- 所有可點元素 `cursor: pointer`，最小點擊範圍 44 × 44px。
- hover / active 用 150–200ms `ease-out` 轉場；**不要**用會推動版面的 scale。
- 只有 icon 的按鈕一定要加 `aria-label`。

### 輸入框

- 白底、`--color-border-strong` 外框、`--radius-md`、字級 16px（避免 iOS 自動放大）。
- focus：外框改 `--color-ring`，加 3px 半透明 `--color-ring` 外光暈，**不可移除焦點框**。
- 錯誤訊息放在欄位正下方，持續顯示到修正為止，不要只用會自動消失的 toast。

### 卡片

- `--color-card` 底、`--radius-lg`、`--shadow-md`、內距 `--space-lg`。
- 可點擊的卡片 hover 時陰影加深到 `--shadow-lg`，不位移。

### 聊天泡泡

| 角色 | 外觀 |
|------|------|
| 顧客 | `--color-primary-soft` 底、Cherry 字，靠右 |
| AI | 白底、`--color-border` 細框、Ink 字，靠左，前面放品牌 icon |
| 系統提示 / 錯誤 | `--color-muted` 底、`--text-sm`，置中；錯誤用 danger 色並附重試按鈕 |

### 徽章（Badge）

- `--radius-sm`、`--text-xs` 粗體、左右內距 8px，顏色依〈訂單狀態色〉。

---

## 六、Icon

- **統一用 PulsoIcon**（`pulsoicon-react`），不混用其他 icon 套件。
- 預設 20px、`strokeWidth={1.75}`，顏色跟隨文字（`currentColor`）。
- **禁止用 emoji 當 icon**：導覽列「Cherry Pick.ver AI 🍒」的 🍒 改成 PulsoIcon 的 `Cherry`。
- 純裝飾的 icon 加 `aria-hidden`；單獨存在、有功能的 icon 要有 `aria-label`。
- PulsoIcon 的 hover 動畫已自動尊重 `prefers-reduced-motion`，不需另外處理。

建議對應：

| 位置 | Icon |
|------|------|
| 品牌名 | `Cherry` |
| 顧客聊天 | `MessageCircle` |
| 管理者後台 | `ClipboardList` |
| 送出訊息 | `SendHorizontal` |
| 清除對話 | `RotateCcw` |
| 訂單 / 購物 | `ShoppingBag` |
| 運送狀態 | `Truck` |

---

## 七、動態

- 一般互動 150–200ms、`ease-out`；展開或出現 200–300ms；離開比進入快。
- 只用 `transform` 與 `opacity` 做動畫，不動 `width` / `height`。
- 尊重 `prefers-reduced-motion`：減少動態時關閉所有非必要動畫。
- AI 回覆中顯示「正在輸入」指示，讓使用者知道系統在處理。
- 每個畫面最多 1–2 個重點元素有動畫，每個動畫都要表達因果（skill 規則 `excessive-motion`、`motion-meaning`）。

**原則：輕微動態，不做果凍感。** 按下有回饋、重要資訊出現時有提示就好，不要彈跳、晃動或旋轉。

| 動態 | 做法（`frontend/app/globals.css`） | 用在哪裡 |
|------|------|------|
| 按壓回饋 | class `press`：按下縮到 97%（90ms），放開以 `--ease-spring` 微微回彈（280ms） | 按鈕、導覽連結、建議問題 chip；不用在輸入框、下拉選單、表格列 |
| 卡片進場 | class `animate-enter`：從下方 8px 淡入，280ms | 聊天中新出現的卡片、送出成功的提示 |
| 成功勾勾 | PulsoIcon `CircleCheck` 加 `autoAnimated={false} play`，出現時播放一次 | 確認下單成功 |
| icon hover | PulsoIcon 內建，滑鼠移上或鍵盤聚焦時播放 | 所有 PulsoIcon，不需另外處理 |

- 用了 `press` 的元素**不要再加** `transition-*` class，`press` 已經包含顏色轉場，兩個一起用會互相蓋掉。
- 減少動態時，`press` 不縮放、`animate-enter` 直接顯示，PulsoIcon 也不播放。

---

## 八、禁止事項（AI 感清單）

- ❌ 紫色、粉紅漸層，或任何鮮豔漸層背景
- ❌ 霓虹色、發光效果、玻璃擬態
- ❌ 用 emoji 當 icon
- ❌ 深色模式
- ❌ 過度動畫（果凍彈跳、晃動、旋轉、視差）
- ❌ 灰字放在灰底上、Dusty Blue 當文字色
- ❌ 元件裡直接寫 hex 色碼（一律用語意變數）
- ❌ 移除焦點框
- ❌ 只靠顏色表達狀態

---

## 九、交付前檢查清單

- [ ] 沒有用 emoji 當 icon，icon 全部來自 PulsoIcon
- [ ] 所有可點元素有 `cursor: pointer`，點擊範圍至少 44 × 44px
- [ ] hover / focus 有 150–300ms 轉場
- [ ] 文字對比度至少 4.5 : 1
- [ ] 鍵盤操作時看得到焦點框
- [ ] 尊重 `prefers-reduced-motion`
- [ ] 375px、768px、1024px、1440px 四種寬度都不跑版、沒有橫向捲動
- [ ] 聊天輸入框用注音／韓文輸入法按 Enter 選字時，不會誤送出訊息
- [ ] 錯誤訊息持續顯示，並說明怎麼修正
- [ ] 前端沒有加入任何商業邏輯（憲法第四條）
