"""規則檢索測試用的假 embedding：CI 沒有模型檔，也不該在測試時下載 470 MB。

把兩字組雜湊到固定維度再正規化，結果固定、不需要任何模型。
相似度很少超過 VECTOR_MIN，所以用它的測試主要是在驗證關鍵字檢索、權限與「文件沒寫」。
"""

import hashlib
from collections.abc import Sequence
from functools import lru_cache

import numpy as np

from app.core.config import BACKEND_DIR
from mcp_servers.rules_index import (
    SECTION_AUDIENCE,
    MemoryVectorStore,
    RulesIndex,
    keyword_terms,
    load_sections,
)

RULE_DOCUMENTS = [BACKEND_DIR / "data" / "rules.md", BACKEND_DIR / "data" / "pricing.md"]


class FakeEmbedder:
    dim = 256

    def _embed(self, texts: Sequence[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for term in keyword_terms(text):
                bucket = int(hashlib.md5(term.encode()).hexdigest(), 16) % self.dim
                out[row, bucket] += 1.0
            norm = np.linalg.norm(out[row])
            if norm:
                out[row] /= norm
        return out

    def embed_queries(self, texts: Sequence[str]) -> np.ndarray:
        return self._embed(texts)

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        return self._embed(texts)


@lru_cache
def fake_rules_index() -> RulesIndex:
    return RulesIndex(
        load_sections(RULE_DOCUMENTS, SECTION_AUDIENCE), FakeEmbedder(), MemoryVectorStore()
    )
