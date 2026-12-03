"""規則檢索的核心：切段落、關鍵字檢索、向量檢索、混合排序（rules-rag-mcp 使用）。

    文件（backend/data/*.md）
      → 依 ## 標題切成段落，每段標上文件名稱、版本、段落標題、誰可以看
      → 關鍵字檢索（BM25，中文以兩字一組比對，加上口語同義詞）
      → 向量檢索（multilingual-e5-small，ONNX Runtime 執行；向量存在 Chroma，
        Chroma 載入失敗時改用記憶體內比對，結果相同）
      → 兩種排名用 RRF 合併；兩種都找不到可靠依據時回傳「找不到」，不硬湊答案（C8）

規則文件只有幾十段，所以每次啟動時重建索引（不到幾秒），不用另外維護索引檔。
"""

import logging
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

import numpy as np

logger = logging.getLogger(__name__)

Audience = Literal["public", "internal"]

# 判斷「文件有沒有寫」的門檻（用 backend/tests/mcp/rules_eval.py 的測試題調整）
KEYWORD_MIN = 2.0  # BM25 分數
VECTOR_MIN = 0.86  # 向量餘弦相似度（e5 的分數集中在 0.8～0.9，無關問題約 0.80～0.83）
RRF_K = 60  # Reciprocal Rank Fusion 的常數，常用值
EXCERPT_MAX = 600


# ─────────────────────────── 段落 ───────────────────────────


@dataclass(frozen=True)
class Section:
    id: str  # 例如 "rules.md#四、訂金與付款"
    document: str  # 檔名
    document_title: str
    document_version: str
    section: str  # 段落標題；子標題寫成「二、國際運費 > 備用重量表」
    text: str
    audience: Audience  # internal 只有管理者查得到（除數、成本、毛利，C5、C7）

    @property
    def excerpt(self) -> str:
        if len(self.text) <= EXCERPT_MAX:
            return self.text
        return self.text[: EXCERPT_MAX - 1] + "…"


AudienceRule = dict[str, tuple[Audience, frozenset[str]]]

# 哪些段落只有管理者能查（C5、C7）。沒列的文件整份都是 public。
# pricing.md 預設 internal（範例除數、運費公式、毛利率、LINE 訊息範本），只有訂金與配送給顧客看。
SECTION_AUDIENCE: AudienceRule = {
    "pricing.md": ("internal", frozenset({"四、訂金與台灣配送"})),
}


def audience_of(rules: AudienceRule, document: str, section: str) -> Audience:
    """rules[文件] = (預設對象, 例外的大標題)。例外的段落用相反的對象；沒列的文件都是 public。"""
    default, exceptions = rules.get(document, ("public", frozenset()))
    if section.split(" > ")[0] in exceptions:
        return "internal" if default == "public" else "public"
    return default


_VERSION = re.compile(r"v\d+(?:\.\d+)+")


def parse_document(path: Path, rules: AudienceRule) -> list[Section]:
    """依 ## 與 ### 標題切段落。標題之前的前言不收（只是「以下依 v1.0 整理」之類的說明）。"""
    content = path.read_text(encoding="utf-8")
    title_match = re.search(r"^# (.+)$", content, re.MULTILINE)
    title = title_match.group(1).strip() if title_match else path.stem
    version_match = _VERSION.search(content)
    version = version_match.group(0) if version_match else "未標示"

    sections: list[Section] = []
    h2: str | None = None
    heading: str | None = None
    body: list[str] = []

    def flush() -> None:
        text = "\n".join(body).strip()
        if heading and text:
            sections.append(
                Section(
                    id=f"{path.name}#{heading}",
                    document=path.name,
                    document_title=title,
                    document_version=version,
                    section=heading,
                    text=text,
                    audience=audience_of(rules, path.name, heading),
                )
            )

    for line in content.splitlines():
        if line.startswith("## "):
            flush()
            h2 = line[3:].strip()
            heading, body = h2, []
        elif line.startswith("### "):
            flush()
            sub = line[4:].strip()
            heading, body = (f"{h2} > {sub}" if h2 else sub), []
        elif line.startswith("# "):
            continue
        else:
            body.append(line)
    flush()
    return sections


def load_sections(paths: Iterable[Path], rules: AudienceRule) -> list[Section]:
    sections = [s for p in paths for s in parse_document(p, rules)]
    if not sections:
        raise ValueError("規則文件裡沒有任何段落，請確認 RAG_DOCUMENTS 設定")
    return sections


# ─────────────────────────── 關鍵字檢索（BM25） ───────────────────────────

_LATIN = re.compile(r"[a-z0-9]+")
_CJK = re.compile(r"[㐀-鿿]+")

# 顧客的口語說法 → 文件裡的用詞。查詢裡出現左邊的字，就把右邊的詞加進查詢
SYNONYMS: dict[str, str] = {
    "退錢": "退款",
    "退費": "退款",
    "退貨": "退款",
    "定金": "訂金",
    "頭款": "訂金",
    "先付": "訂金",
    "預付": "訂金",
    "剩下": "尾款",
    "取貨": "取貨 賣貨便",
    "小七": "賣貨便 7-ELEVEN",
    "7-11": "賣貨便 7-ELEVEN",
    "超商": "賣貨便 店到店",
    "寄到": "配送",
    "運送": "運費 配送",
    "打折": "折扣",
    "便宜": "折扣",
    "優惠": "折扣 優惠券",
    "免運費": "免運",
    "沒貨": "缺貨",
    "賣完": "缺貨",
    "顏色": "規格 顏色",
    "尺寸": "規格 尺寸",
    "匯率": "匯率 除數",
    "利潤": "毛利率",
    "怎麼算": "計算",
    "多重": "重量",
    "帳號": "帳號 付款方式",
    "網站": "商品來自 電商 官網",
    "哪裡買": "商品來自 電商 官網",
    "賣什麼": "代購 商品",
}

# 幾乎每段都會出現、不帶資訊的兩字組
_STOP_BIGRAMS = frozenset(
    {"可以", "什麼", "怎麼", "請問", "你們", "我們", "我要", "是不", "不是", "一下", "如果"}
)


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").lower()


def keyword_terms(text: str) -> list[str]:
    """英數字整段一個詞；中文每兩字一組（「訂金與付款」→ 訂金、金與、與付、付款）。"""
    text = normalize(text)
    terms = _LATIN.findall(text)
    for run in _CJK.findall(text):
        if len(run) == 1:
            terms.append(run)
        else:
            terms.extend(run[i : i + 2] for i in range(len(run) - 1))
    return [t for t in terms if t not in _STOP_BIGRAMS]


def expand_query(query: str) -> str:
    extra = [target for word, target in SYNONYMS.items() if word in normalize(query)]
    return " ".join([query, *extra])


class KeywordIndex:
    """BM25：詞在這段出現越多、在其他段越少見，分數越高；段落越長分數稍微打折。"""

    def __init__(self, texts: Sequence[str], k1: float = 1.5, b: float = 0.75) -> None:
        self._docs = [Counter(keyword_terms(t)) for t in texts]
        self._lengths = [sum(d.values()) for d in self._docs]
        self._avg = (sum(self._lengths) / len(self._lengths)) if self._lengths else 0.0
        df: Counter[str] = Counter()
        for doc in self._docs:
            df.update(doc.keys())
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self._k1, self._b = k1, b

    def scores(self, query: str) -> list[float]:
        terms = set(keyword_terms(expand_query(query)))
        out = []
        for doc, length in zip(self._docs, self._lengths, strict=True):
            score = 0.0
            for term in terms:
                tf = doc.get(term, 0)
                if tf:
                    norm = self._k1 * (1 - self._b + self._b * length / (self._avg or 1))
                    score += self._idf[term] * tf * (self._k1 + 1) / (tf + norm)
            out.append(score)
        return out


# ─────────────────────────── Embedding（ONNX） ───────────────────────────


class Embedder(Protocol):
    def embed_queries(self, texts: Sequence[str]) -> np.ndarray: ...
    def embed_passages(self, texts: Sequence[str]) -> np.ndarray: ...


class OnnxEmbedder:
    """用 ONNX Runtime 跑 Hugging Face 的 embedding 模型，不需要 PyTorch。"""

    def __init__(
        self,
        model_path: Path,
        tokenizer_path: Path,
        *,
        pooling: Literal["mean", "cls"] = "mean",
        query_prefix: str = "",
        passage_prefix: str = "",
        max_length: int = 512,
    ) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._tokenizer = Tokenizer.from_file(str(tokenizer_path))
        self._tokenizer.enable_truncation(max_length)
        self._tokenizer.enable_padding()
        self._session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._pooling = pooling
        self._query_prefix = query_prefix
        self._passage_prefix = passage_prefix

    @classmethod
    def from_pretrained(
        cls,
        repo: str,
        cache_dir: Path,
        *,
        onnx_file: str,
        tokenizer_file: str,
        download: bool = True,
        **kwargs: object,
    ) -> "OnnxEmbedder":
        """模型檔放在 cache_dir/<repo>/；沒有就從 Hugging Face 下載（只有第一次）。"""
        local = cache_dir / repo
        model_path, tokenizer_path = local / onnx_file, local / tokenizer_file
        missing = [
            f
            for f, p in ((onnx_file, model_path), (tokenizer_file, tokenizer_path))
            if not p.exists()
        ]
        if missing:
            if not download:
                raise FileNotFoundError(f"找不到 embedding 模型檔：{local}")
            from huggingface_hub import hf_hub_download

            logger.info("下載 embedding 模型 %s 到 %s（只有第一次）", repo, local)
            for filename in missing:
                hf_hub_download(repo, filename, local_dir=local)
        return cls(model_path, tokenizer_path, **kwargs)  # type: ignore[arg-type]

    def _embed(self, texts: Sequence[str]) -> np.ndarray:
        encoded = self._tokenizer.encode_batch(list(texts))
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._inputs:
            feeds["token_type_ids"] = np.zeros_like(ids)
        hidden = self._session.run(None, feeds)[0]
        if self._pooling == "cls":
            vectors = hidden[:, 0]
        else:
            weights = mask[..., None].astype(np.float32)
            vectors = (hidden * weights).sum(axis=1) / weights.sum(axis=1)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    def embed_queries(self, texts: Sequence[str]) -> np.ndarray:
        return self._embed([self._query_prefix + t for t in texts])

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        return self._embed([self._passage_prefix + t for t in texts])


# ─────────────────────────── 向量儲存 ───────────────────────────


class VectorStore(Protocol):
    name: str

    def add(self, ids: Sequence[str], vectors: np.ndarray, audiences: Sequence[str]) -> None: ...

    def query(self, vector: np.ndarray, k: int, audiences: set[str]) -> list[tuple[str, float]]:
        """回傳 (段落 id, 餘弦相似度)，相似度高的在前。"""
        ...


class MemoryVectorStore:
    """記憶體內的向量比對。規則只有幾十段，直接全部算一遍就好。"""

    name = "memory"

    def __init__(self) -> None:
        self._ids: list[str] = []
        self._audiences: list[str] = []
        self._matrix = np.zeros((0, 0), dtype=np.float32)

    def add(self, ids: Sequence[str], vectors: np.ndarray, audiences: Sequence[str]) -> None:
        self._ids.extend(ids)
        self._audiences.extend(audiences)
        self._matrix = vectors if self._matrix.size == 0 else np.vstack([self._matrix, vectors])

    def query(self, vector: np.ndarray, k: int, audiences: set[str]) -> list[tuple[str, float]]:
        if not self._ids:
            return []
        sims = self._matrix @ vector
        order = np.argsort(-sims)
        hits = [(self._ids[i], float(sims[i])) for i in order if self._audiences[i] in audiences]
        return hits[:k]


class ChromaVectorStore:
    """Chroma（組內決定的向量資料庫），在同一個行程裡執行，不另開 port。"""

    name = "chroma"

    def __init__(self) -> None:
        import uuid

        import chromadb
        from chromadb.config import Settings as ChromaSettings

        client = chromadb.EphemeralClient(settings=ChromaSettings(anonymized_telemetry=False))
        self._collection = client.create_collection(
            name=f"rules-{uuid.uuid4().hex[:12]}",
            configuration={"hnsw": {"space": "cosine"}},
            embedding_function=None,
        )

    def add(self, ids: Sequence[str], vectors: np.ndarray, audiences: Sequence[str]) -> None:
        self._collection.add(
            ids=list(ids),
            embeddings=[v.tolist() for v in vectors],
            metadatas=[{"audience": a} for a in audiences],
        )

    def query(self, vector: np.ndarray, k: int, audiences: set[str]) -> list[tuple[str, float]]:
        result = self._collection.query(
            query_embeddings=[vector.tolist()],
            n_results=k,
            where={"audience": {"$in": sorted(audiences)}},
            include=["distances"],
        )
        ids = result["ids"][0]
        distances = (result.get("distances") or [[]])[0]
        return [(i, 1.0 - float(d)) for i, d in zip(ids, distances, strict=True)]


def make_vector_store(mode: Literal["auto", "chroma", "memory"]) -> VectorStore:
    if mode == "memory":
        return MemoryVectorStore()
    try:
        return ChromaVectorStore()
    except ImportError as exc:  # 例如 Windows 應用程式控制擋住 chromadb 依賴的 grpc
        if mode == "chroma":
            raise
        logger.warning("Chroma 無法載入（%s），改用記憶體內向量比對，檢索結果相同", exc)
        return MemoryVectorStore()


# ─────────────────────────── 混合檢索 ───────────────────────────


@dataclass(frozen=True)
class Hit:
    section: Section
    score: float  # RRF 合併後的分數，只用來排序
    keyword_score: float
    vector_score: float


@dataclass(frozen=True)
class SearchResult:
    answered: bool
    hits: list[Hit]


class RulesIndex:
    def __init__(self, sections: Sequence[Section], embedder: Embedder, store: VectorStore) -> None:
        self.sections = list(sections)
        self._by_id = {s.id: s for s in self.sections}
        self._keyword = KeywordIndex([f"{s.section}\n{s.text}" for s in self.sections])
        self._embedder = embedder
        self.store = store
        vectors = embedder.embed_passages([f"{s.section}\n{s.text}" for s in self.sections])
        store.add([s.id for s in self.sections], vectors, [s.audience for s in self.sections])

    def search(self, query: str, k: int = 3, *, include_internal: bool = False) -> SearchResult:
        audiences: set[str] = {"public", "internal"} if include_internal else {"public"}
        allowed = [i for i, s in enumerate(self.sections) if s.audience in audiences]

        keyword = self._keyword.scores(query)
        keyword_by_id = {self.sections[i].id: keyword[i] for i in allowed}
        keyword_rank = [
            sid for sid, score in sorted(keyword_by_id.items(), key=lambda p: -p[1]) if score > 0
        ]

        query_vector = self._embedder.embed_queries([query])[0]
        vector_hits = self.store.query(query_vector, len(allowed), audiences)
        vector_by_id = dict(vector_hits)
        vector_rank = [sid for sid, _ in vector_hits]

        top_keyword = max(keyword_by_id.values(), default=0.0)
        top_vector = vector_hits[0][1] if vector_hits else 0.0
        if top_keyword < KEYWORD_MIN and top_vector < VECTOR_MIN:
            return SearchResult(answered=False, hits=[])

        fused: dict[str, float] = {}
        for ranking in (keyword_rank, vector_rank):
            for rank, sid in enumerate(ranking):
                fused[sid] = fused.get(sid, 0.0) + 1 / (RRF_K + rank + 1)

        hits = []
        for sid, score in sorted(fused.items(), key=lambda p: -p[1]):
            kw, vec = keyword_by_id.get(sid, 0.0), vector_by_id.get(sid, 0.0)
            if kw <= 0 and vec < VECTOR_MIN:
                continue  # 只有向量勉強相近、沒有任何關鍵字對到的段落不列出
            hits.append(Hit(self._by_id[sid], score, kw, vec))
            if len(hits) == k:
                break
        return SearchResult(answered=bool(hits), hits=hits)
