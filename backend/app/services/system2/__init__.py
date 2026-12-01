"""System 2 的商業規則（憲法第四條第 2 款：商業規則只有一份）。

後台按鈕（B 的 REST API）與 AI 對話（C 的 MCP 工具）都呼叫這裡，同一件事只有一種算法。
`app/services/` 根目錄的 order_service.py 是 System 1 的，刻意不加防護，不修改。

慣例：
- 會改變資料的函式第一個參數是 db，第二個是 actor（目前登入的使用者，由後端從 JWT 取得，
  不讓 LLM 填，憲法第三條第 1 款），函式結束前會 commit。
- 違反規則時丟出 errors.py 的例外，API 層依例外種類回傳 HTTP 狀態碼。
"""
