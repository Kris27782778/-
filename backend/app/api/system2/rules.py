"""購物規則頁（GET /api/rules）：透過 MCP Client 讀取 rules-rag-mcp 的 Resource。

規則文件的段落與權限（哪些段落只有管理者看得到）只寫在 rules-rag-mcp，這裡不另外讀檔案，
顧客在聊天看到的條文出處和這一頁是同一份資料（憲法第四條第 2 款）。
"""

from pathlib import Path

from fastapi import APIRouter, Request

from app.api.system2.deps import AppSettings, CurrentUser
from app.mcp_client import McpToolbox, ResourceReadError
from app.schemas.system2.domain import RulesDocumentOut, RulesOut
from app.services.system2.errors import BusinessError

router = APIRouter(prefix="/api/rules", tags=["rules"])


class RulesUnavailable(BusinessError):
    """rules-rag-mcp 沒有啟動或拒絕讀取。"""

    http_status = 503
    code = "rules_unavailable"


def toolbox_of(request: Request, settings: AppSettings) -> McpToolbox:
    """測試可以把 app.state.mcp_toolbox 換成連到測試用 MCP Server 的版本。"""
    toolbox = getattr(request.app.state, "mcp_toolbox", None)
    return toolbox if isinstance(toolbox, McpToolbox) else McpToolbox(settings)


@router.get("", response_model=RulesOut)
async def read_rules(request: Request, user: CurrentUser, settings: AppSettings) -> RulesOut:
    toolbox = toolbox_of(request, settings)
    documents = []
    for filename in settings.rag_documents:
        uri = f"rules://documents/{Path(filename).stem}"
        try:
            data = await toolbox.read_resource(uri, actor=user)
        except ResourceReadError as exc:
            raise RulesUnavailable(f"規則文件暫時讀不到：{exc}") from exc
        except Exception as exc:  # 連不上 rules-rag-mcp（沒啟動、網路錯誤）
            raise RulesUnavailable("規則文件暫時讀不到，請確認 rules-rag-mcp 已啟動") from exc
        document = RulesDocumentOut.model_validate(data)
        if document.sections:  # 顧客看不到任何段落的文件就不列
            documents.append(document)
    return RulesOut(documents=documents)
