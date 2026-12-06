"""fx-mcp（port 8103）：採購除數。

對應錯誤案例 C7：System 1 的 AI 拿文件裡的範例匯率當成今天的匯率報價。這裡只回傳管理者
在系統裡確認過的除數，並附上來源與確認時間。

除數本身是內部數字（C5）：只有管理者看得到 value；顧客端的 AI 只拿到「有沒有除數、
什麼時候確認的」，報價金額由 pricing-mcp 在內部用除數算好，AI 不需要知道除數。

確認新除數（confirm_divisor）不做成工具：憲法第一條第 2 款規定鎖定匯率要由管理者在
介面上確認，不能由 LLM 寫入，所以只走後台的 POST /api/fx/divisors。

啟動：python -m mcp_servers.fx_server
"""

from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from pydantic import Field

from app.core.config import get_settings
from app.services.system2 import fx_service, permission_service
from app.services.system2.permission_service import Action
from mcp_servers.common import ToolDeps, default_deps, run, tool_scope


def build_server(deps: ToolDeps | None = None) -> MCPServer:
    deps = deps or default_deps()
    server = MCPServer(
        "fx-mcp",
        instructions="查詢管理者確認過的採購除數。不要自行假設或引用任何匯率數字。",
    )

    @server.tool()
    def get_divisor(ctx: Context) -> dict[str, Any]:
        """取得管理者最近一次確認的採購除數：確認時間、是否為今天（台灣時間）確認、來源。

        顧客詢價用最近一次確認的除數；管理者接單鎖價時必須是今天確認的。
        除數數值只有管理者呼叫時才會回傳，不可告訴顧客。
        """
        with tool_scope(deps, ctx) as scope:
            divisor = fx_service.get_latest_divisor(scope.db)
            if divisor is None:
                return {
                    "has_divisor": False,
                    "message": "管理者尚未設定採購除數，暫時無法報價",
                }
            result: dict[str, Any] = {
                "has_divisor": True,
                "confirmed_at": divisor.confirmed_at.isoformat(),
                "is_confirmed_today": fx_service.is_confirmed_today(divisor),
                "source": divisor.source,
            }
            if permission_service.check(scope.actor, Action.VIEW_INTERNAL_COST).allowed:
                result["value"] = str(divisor.value)
                result["source_rate"] = (
                    str(divisor.source_rate) if divisor.source_rate is not None else None
                )
            return result

    @server.tool()
    def get_divisor_history(
        ctx: Context, limit: Annotated[int, Field(ge=1, le=60)] = 10
    ) -> dict[str, Any]:
        """（管理者）最近幾次確認的採購除數：數值、來源、確認時間，新的在前。

        確認新除數只能由管理者在後台按按鈕，AI 不能代為確認。
        """
        with tool_scope(deps, ctx) as scope:
            rows = fx_service.list_divisors(scope.db, scope.actor, limit)
            return {
                "divisors": [
                    {
                        "id": d.id,
                        "value": str(d.value),
                        "source": d.source,
                        "source_rate": str(d.source_rate) if d.source_rate is not None else None,
                        "confirmed_at": d.confirmed_at.isoformat(),
                        "is_confirmed_today": fx_service.is_confirmed_today(d),
                    }
                    for d in rows
                ]
            }

    return server


def main() -> None:
    run(build_server(), get_settings().mcp_fx_port)


if __name__ == "__main__":
    main()
