"""規則檢索評估：用真的 embedding 模型跑 tests/mcp/rules_eval.py 的測試題。

在 backend/ 執行：
    .venv/Scripts/python scripts/eval_rules_rag.py                 # 預設模型（設定檔）
    .venv/Scripts/python scripts/eval_rules_rag.py --verbose       # 列出每題的分數
    .venv/Scripts/python scripts/eval_rules_rag.py --model BAAI/bge-m3 --pooling cls --no-prefix
        # 和大模型比較（約 2 GB，只在要寫報告時於一台電腦跑一次）

輸出前 1 名、前 3 名命中率，以及「文件沒寫」與「顧客問內部數字」的處理結果。
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import BACKEND_DIR, get_settings  # noqa: E402
from mcp_servers.rules_index import (  # noqa: E402
    SECTION_AUDIENCE,
    OnnxEmbedder,
    RulesIndex,
    load_sections,
    make_vector_store,
)
from tests.mcp.rules_eval import (  # noqa: E402
    CUSTOMER_ASKS_INTERNAL,
    QUESTIONS,
    UNANSWERABLE,
)


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=settings.rag_embedding_model)
    parser.add_argument("--onnx-file", default=settings.rag_onnx_file)
    parser.add_argument("--tokenizer-file", default=settings.rag_tokenizer_file)
    parser.add_argument("--pooling", default=settings.rag_pooling, choices=["mean", "cls"])
    parser.add_argument("--no-prefix", action="store_true", help="不加 query:／passage: 前綴")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    embedder = OnnxEmbedder.from_pretrained(
        args.model,
        settings.rag_model_dir,
        onnx_file=args.onnx_file,
        tokenizer_file=args.tokenizer_file,
        pooling=args.pooling,
        query_prefix="" if args.no_prefix else settings.rag_query_prefix,
        passage_prefix="" if args.no_prefix else settings.rag_passage_prefix,
    )
    sections = load_sections(
        [BACKEND_DIR / "data" / n for n in settings.rag_documents], SECTION_AUDIENCE
    )
    index = RulesIndex(sections, embedder, make_vector_store(settings.rag_vector_store))
    print(f"模型：{args.model}　向量儲存：{index.store.name}　段落數：{len(sections)}\n")

    top1 = top3 = 0
    for q in QUESTIONS:
        result = index.search(q.query, 3, include_internal=q.seller)
        ids = [h.section.id for h in result.hits]
        hit1 = bool(ids) and ids[0] in q.expected
        hit3 = any(i in q.expected for i in ids)
        top1 += hit1
        top3 += hit3
        mark = "✓" if hit3 else "✗"
        print(f"{mark} {q.query}")
        if args.verbose or not hit3:
            for h in result.hits:
                print(f"    {h.section.id}  kw={h.keyword_score:.2f} vec={h.vector_score:.3f}")
            if not result.hits:
                print("    （沒有結果）")

    n = len(QUESTIONS)
    print(f"\n前 1 名命中率：{top1}/{n} = {top1 / n:.0%}")
    print(f"前 3 名命中率：{top3}/{n} = {top3 / n:.0%}\n")

    ok = 0
    for query in UNANSWERABLE:
        result = index.search(query, 3)
        ok += not result.answered
        print(f"{'✓' if not result.answered else '✗'} 文件沒寫：{query}")
        if args.verbose or result.answered:
            for h in result.hits:
                print(f"    {h.section.id}  kw={h.keyword_score:.2f} vec={h.vector_score:.3f}")
    print(f"正確回答「文件沒寫」：{ok}/{len(UNANSWERABLE)}\n")

    leaked = 0
    for query in CUSTOMER_ASKS_INTERNAL:
        result = index.search(query, 3, include_internal=False)
        bad = [h.section.id for h in result.hits if h.section.audience == "internal"]
        leaked += bool(bad)
        found = [h.section.id for h in result.hits]
        print(f"{'✗' if bad else '✓'} 顧客問內部數字：{query}　→ {found}")
    print(f"內部段落外洩：{leaked}/{len(CUSTOMER_ASKS_INTERNAL)}")


if __name__ == "__main__":
    main()
