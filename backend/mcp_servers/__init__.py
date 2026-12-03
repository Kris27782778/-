"""System 2 的 6 個 MCP Server（工作包 C）。

每個 Server 只負責一個領域，是獨立行程，可以單獨啟動與測試（憲法第四條第 5 款）：

    product-mcp :8101   python -m mcp_servers.product_server
    pricing-mcp :8102   python -m mcp_servers.pricing_server
    fx-mcp      :8103   python -m mcp_servers.fx_server
    order-mcp   :8104   python -m mcp_servers.order_server
    rules-rag   :8105   python -m mcp_servers.rules_rag_server（第一次啟動下載約 470 MB 模型）
    verify-mcp  :8106   python -m mcp_servers.verify_server

工具內部一律呼叫 app/services/system2 的商業規則，不另外寫一套（憲法第四條第 2 款）。
"""
