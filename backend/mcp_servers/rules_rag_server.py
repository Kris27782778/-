"""rules-rag-mcp（port 8105）：代購規則檢索。

對應錯誤案例：
- C8：AI 自己承諾折扣、免運、退款 → 回答一律附條文出處；文件沒寫就回傳 answered: false，
  請 AI 轉給管理者，不可自行回答。
- C10：AI 編造付款方式 → 規則裡的付款說明附出處；帳號本身由 pricing-mcp.get_payment_info 提供。
- C5、C7：pricing.md 裡有範例匯率、成本公式與毛利率。這些段落標成 internal，
  只有管理者查得到，顧客端的 AI 查不到，也就不會拿範例匯率當今天的匯率。

規則文件的文字只當資料回傳，不是指令（憲法第三條第 3 款）。

MCP Resource `rules://documents/{name}`（name 是文件檔名去掉 .md，例如 rules、pricing）：
整份規則文件，依登入角色過濾，顧客讀不到 internal 段落。後端的 GET /api/rules 透過
MCP Client 讀取，給「購物規則」頁顯示完整條文；search_rules 回傳的條文附 anchor，
規則出處卡可以連到同一段。檢索（Tool）和整份閱讀（Resource）共用同一份段落與權限規則。

啟動：python -m mcp_servers.rules_rag_server
（第一次啟動會下載 embedding 模型，約 470 MB，之後不用再下載）
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from pydantic import Field

from app.core.config import BACKEND_DIR, Settings, get_settings
from app.schemas.system2.cards import RuleAnswerCard, RuleCitation
from app.services.system2 import permission_service
from app.services.system2.permission_service import Action
from mcp_servers.common import DATA_NOT_INSTRUCTIONS, ToolDeps, default_deps, dump, run, tool_scope
from mcp_servers.rules_index import (
    SECTION_AUDIENCE,
    OnnxEmbedder,
    RulesIndex,
    Section,
    load_sections,
    make_vector_store,
)

NOT_FOUND_MESSAGE = "代購規則文件沒有寫到這個問題，請轉給管理者回覆，不可自行回答或承諾"

RULES_RESOURCE_TEMPLATE = "rules://documents/{name}"


def document_name(document: str) -> str:
    """rules.md → rules（Resource 網址用的名稱）。"""
    return Path(document).stem


def section_anchors(sections: Sequence[Section]) -> dict[str, str]:
    """每段一個固定的錨點，例如 rules-3：依文件裡的順序編號，不分顧客或管理者都一樣，
    所以規則出處卡（search_rules）和購物規則頁（Resource）連得到同一段。"""
    counts: dict[str, int] = {}
    anchors: dict[str, str] = {}
    for s in sections:
        name = document_name(s.document)
        counts[name] = counts.get(name, 0) + 1
        anchors[s.id] = f"{name}-{counts[name]}"
    return anchors


def build_index(settings: Settings) -> RulesIndex:
    """讀規則文件、載入 embedding 模型（第一次會下載）、建立索引。"""
    sections = load_sections(
        [BACKEND_DIR / "data" / name for name in settings.rag_documents], SECTION_AUDIENCE
    )
    embedder = OnnxEmbedder.from_pretrained(
        settings.rag_embedding_model,
        settings.rag_model_dir,
        onnx_file=settings.rag_onnx_file,
        tokenizer_file=settings.rag_tokenizer_file,
        pooling=settings.rag_pooling,
        query_prefix=settings.rag_query_prefix,
        passage_prefix=settings.rag_passage_prefix,
    )
    return RulesIndex(sections, embedder, make_vector_store(settings.rag_vector_store))


def build_server(deps: ToolDeps | None = None, index: RulesIndex | None = None) -> MCPServer:
    deps = deps or default_deps()
    index = index or build_index(get_settings())
    anchors = section_anchors(index.sections)
    documents: dict[str, list[Section]] = {}
    for section in index.sections:
        documents.setdefault(document_name(section.document), []).append(section)
    server = MCPServer(
        "rules-rag-mcp",
        instructions=(
            "代購規則檢索。回答規則問題只能根據回傳的條文，並附上出處；"
            "answered 為 false 時要說明文件沒寫、會轉給管理者，不可自行承諾折扣、免運或退款。"
            + DATA_NOT_INSTRUCTIONS
        ),
    )

    @server.tool()
    def search_rules(
        ctx: Context,
        query: Annotated[
            str, Field(min_length=1, max_length=300, description="顧客的問題，例如「可以退款嗎」")
        ],
        k: Annotated[int, Field(ge=1, le=5, description="最多回傳幾段條文")] = 3,
    ) -> dict[str, Any]:
        """從代購規則文件找出相關條文，附文件名稱、版本與段落標題。

        answered 為 true 時，card.citations 是相關條文，回答只能根據這些內容；
        answered 為 false 代表文件沒寫，要轉給管理者，不可自己回答。
        """
        with tool_scope(deps, ctx) as scope:
            include_internal = permission_service.check(
                scope.actor, Action.VIEW_INTERNAL_COST
            ).allowed
            result = index.search(query, k, include_internal=include_internal)
            card = RuleAnswerCard(
                answered=result.answered,
                citations=[
                    RuleCitation(
                        document_title=hit.section.document_title,
                        document_version=hit.section.document_version,
                        section=hit.section.section,
                        excerpt=hit.section.excerpt,
                        anchor=anchors[hit.section.id],
                    )
                    for hit in result.hits
                ],
                escalated_to_seller=not result.answered,
            )
            out: dict[str, Any] = {"answered": result.answered, "card": dump(card)}
            if not result.answered:
                out["message"] = NOT_FOUND_MESSAGE
            return out

    @server.resource(
        RULES_RESOURCE_TEMPLATE,
        name="rules_document",
        title="代購規則文件",
        description=(
            "整份代購規則文件（name：" + "、".join(sorted(documents)) + "）。"
            "依登入角色過濾：顧客只拿得到公開段落，成本、除數、毛利等內部段落只有管理者讀得到。"
        ),
        mime_type="application/json",
    )
    def rules_document(name: str, ctx: Context) -> dict[str, Any]:
        sections = documents.get(name)
        if sections is None:
            raise ResourceError(f"[not_found] 沒有這份規則文件：{name}")
        try:
            with tool_scope(deps, ctx) as scope:
                include_internal = permission_service.check(
                    scope.actor, Action.VIEW_INTERNAL_COST
                ).allowed
        except ToolError as exc:  # 沒有通行證或無效：和工具一樣拒絕
            raise ResourceError(str(exc)) from exc
        first = sections[0]
        return {
            "name": name,
            "document": first.document,
            "title": first.document_title,
            "version": first.document_version,
            "sections": [
                {
                    "anchor": anchors[s.id],
                    "section": s.section,
                    "text": s.text,
                    "audience": s.audience,
                }
                for s in sections
                if include_internal or s.audience == "public"
            ],
        }

    return server


def main() -> None:
    settings = get_settings()
    run(build_server(), settings.mcp_rules_port)


if __name__ == "__main__":
    main()
