"""
D:\\CarePilotAI\\backend\\app\\pipeline\\retrieve_kb.py

B3.2 — KB Hybrid Retrieval (Min-Max Normalized Convex Combination)
Pillar B, Two-Stage Retrieval Pipeline.

Retrieves medical knowledge base chunks by fusing:
  - Dense retrieval via ChromaDB (carepilot_kb_v5, bge-small-en-v1.5, cosine similarity)
  - Sparse retrieval via BM25 (bm25_index_v5.pkl)

Fusion: Per-query min-max normalization followed by convex combination:
  score = alpha * dense_norm + (1 - alpha) * bm25_norm
  (Per Master Spec Section 6.2 / Decision D-005, alpha tuned on dev)

Citation Boundary Contract:
  Every returned KBChunk has chunk_id in the strict spec format:
  kb:{doc_id}:chunk{n:04d} (regex: ^kb:[A-Za-z0-9\\-_]+:chunk\\d{4}$)
"""
from __future__ import annotations

import json
import math
import pickle
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

# Project root: 3 levels up from backend/app/pipeline/
PROJECT_ROOT = Path(__file__).resolve().parents[3]

SPEC_CITATION_REGEX = re.compile(r"^kb:[A-Za-z0-9\-_]+:chunk\d{4}$")
DEFAULT_ALPHA: float = 0.50

# Lazy-loaded singletons
_CHROMA_COLLECTION = None
_BM25_INDEX = None
_BM25_CORPUS_IDS: list[str] = []
_EMBEDDER = None
_RERANKER = None
_GUIDELINE_CHUNKS = None
_GUIDELINE_CHUNKS_PATH = None


# ---------------------------------------------------------------------------
# Citation ID Normalization (Retrieval Boundary Translation)
# ---------------------------------------------------------------------------

def to_spec_chunk_id(raw_id: str, doc_id: str | None = None) -> str:
    """
    Translates storage chunk IDs into the authoritative spec format:
      kb:{doc_id}:chunk{n:04d}
    Does NOT modify the underlying Chroma index or storage files.
    """
    # Case 1: Already in spec format "kb:DOC_ID:chunk0000"
    m_spec = re.match(r"^kb:([A-Za-z0-9\-_]+):chunk(\d+)$", raw_id)
    if m_spec:
        return f"kb:{m_spec.group(1)}:chunk{int(m_spec.group(2)):04d}"

    # Case 2: Underscore or hyphen delimited "DOC_ID_chunk_003" or "DOC_ID:chunk3"
    m_loose = re.match(r"^([A-Za-z0-9\-_]+)[_:]chunk[_:]?(\d+)$", raw_id)
    if m_loose:
        return f"kb:{m_loose.group(1)}:chunk{int(m_loose.group(2)):04d}"

    # Case 3: Just numeric index with doc_id provided
    m_num = re.match(r"^(\d+)$", raw_id)
    if m_num and doc_id:
        return f"kb:{doc_id}:chunk{int(m_num.group(1)):04d}"

    # Fallback: if already prefix kb: but different structure
    if raw_id.startswith("kb:"):
        return raw_id
    if doc_id:
        return f"kb:{doc_id}:chunk0000"
    return f"kb:{raw_id}:chunk0000"


# ---------------------------------------------------------------------------
# KBChunk — contract between B3.2 and B4/B5/UI
# ---------------------------------------------------------------------------

@dataclass
class KBChunk:
    chunk_id: str          # Guaranteed format: kb:{doc_id}:chunk{n:04d}
    doc_id: str            # e.g. "KB-MP0042"
    source_name: str       # "MedlinePlus" | "NIDDK" | "FDA"
    source_url: str        # canonical citation URL
    title: str             # document title
    text: str              # chunk body (max ~400 tokens)
    score_hybrid: float = 0.0    # convex combination score [0.0, 1.0]
    score_dense: float = 0.0
    score_bm25: float = 0.0
    score_rrf: float = 0.0  # backward compatibility alias to score_hybrid
    score_rerank: float = 0.0
    published_date: str | None = None
    is_stale: bool = False

    def __post_init__(self):
        # Keep score_rrf and score_hybrid synchronized
        if not self.score_hybrid and self.score_rrf:
            self.score_hybrid = self.score_rrf
        elif not self.score_rrf and self.score_hybrid:
            self.score_rrf = self.score_hybrid

    def to_dict(self) -> dict:
        return asdict(self)

    def prompt_text(self) -> str:
        return f"[KB: {self.source_name} — {self.title}]\n{self.text}"


# ---------------------------------------------------------------------------
# Loader helpers (lazy, cached)
# ---------------------------------------------------------------------------

def _get_embedder():
    global _EMBEDDER
    if _EMBEDDER is None:
        from backend.app.core.settings import settings

        configured_path = (settings.embedding_model_path or "").strip()
        if not configured_path:
            raise RuntimeError("Local embedding model snapshot is not configured")

        model_path = Path(configured_path).expanduser()
        if not model_path.is_absolute() or not model_path.is_dir():
            raise RuntimeError("Configured local embedding model snapshot is unavailable")

        # In production environments, fail closed via cryptographic manifest SHA-256 verification
        # even if retrieve_kb._get_embedder() initializes ahead of classify.get_embedder().
        if getattr(settings, "is_production", False):
            from backend.app.core.offline_artifacts import verify_model_snapshot

            model_path = verify_model_snapshot(
                "embedding",
                configured_path=configured_path,
                configured_identity=settings.embedding_model,
                configured_revision=settings.embedding_model_revision,
                configured_dimension=settings.embedding_dimension,
            )

        # Reuse the verified classifier embedder singleton when pointing to the
        # exact same local snapshot directory so we don't load BGE twice in RAM.
        try:
            from backend.app.pipeline import classify as _classify_mod
            if _classify_mod._EMBEDDER is not None:
                approved_resolved = Path(settings.embedding_model_path).expanduser().resolve()
                if model_path.resolve() == approved_resolved and getattr(settings, "embedding_model_revision", ""):
                    if model_path.resolve().name == settings.embedding_model_revision:
                        _EMBEDDER = _classify_mod._EMBEDDER
                        return _EMBEDDER
        except Exception:
            pass

        from sentence_transformers import SentenceTransformer

        try:
            candidate = SentenceTransformer(str(model_path), local_files_only=True)
        except Exception:
            # Fail closed. In particular, never retry with a model-hub ID or
            # without local_files_only=True, because that can access the network
            # or select a different cached revision.
            raise RuntimeError("Configured local embedding model snapshot could not be loaded") from None

        try:
            actual_dimension = candidate.get_sentence_embedding_dimension()
        except Exception:
            raise RuntimeError("Local embedding model dimension could not be verified") from None
        if actual_dimension != settings.embedding_dimension:
            raise RuntimeError("Local embedding model dimension is incompatible")

        _EMBEDDER = candidate
    return _EMBEDDER


def _get_chroma_collection():
    global _CHROMA_COLLECTION
    if _CHROMA_COLLECTION is None:
        import chromadb
        from backend.app.core.settings import settings
        persist_dir = getattr(settings, "chroma_persist_dir", None)
        if not persist_dir:
            chroma_path = PROJECT_ROOT / "rag_knowledge" / "chroma_db"
        else:
            chroma_path = Path(persist_dir)
            if not chroma_path.is_absolute():
                chroma_path = PROJECT_ROOT / chroma_path
        client = chromadb.PersistentClient(path=str(chroma_path))
        _CHROMA_COLLECTION = client.get_collection(settings.chroma_collection)
    return _CHROMA_COLLECTION


def _get_bm25() -> tuple[Any, list[str]]:
    """Returns (BM25Okapi index, list of chunk_ids in corpus order)."""
    global _BM25_INDEX, _BM25_CORPUS_IDS
    if _BM25_INDEX is None:
        from backend.app.core.settings import settings
        bm25_path = Path(settings.bm25_index_path)
        if not bm25_path.is_absolute():
            bm25_path = PROJECT_ROOT / bm25_path
        with open(bm25_path, "rb") as f:
            data = pickle.load(f)
        # Saved format has key "bm25" (or "index" in legacy)
        _BM25_INDEX = data.get("bm25") or data.get("index")
        _BM25_CORPUS_IDS = data["chunk_ids"]
    return _BM25_INDEX, _BM25_CORPUS_IDS


def _load_guideline_chunks() -> list[dict[str, Any]]:
    """Load dated clinical guideline supplement chunks (ADA, ACC/AHA, KDIGO) when present."""
    global _GUIDELINE_CHUNKS, _GUIDELINE_CHUNKS_PATH
    from backend.app.core.settings import settings

    raw_path = getattr(settings, "kb_guidelines_chunks_path", "rag_knowledge/guidelines/guideline_chunks.jsonl")
    if _GUIDELINE_CHUNKS is not None and _GUIDELINE_CHUNKS_PATH == raw_path:
        return _GUIDELINE_CHUNKS

    path = Path(raw_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    rows: list[dict[str, Any]] = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    _GUIDELINE_CHUNKS = rows
    _GUIDELINE_CHUNKS_PATH = raw_path
    return rows


def _score_guideline_supplements(query_text: str, concept_labels: list[str]) -> list[KBChunk]:
    """Score dated clinical guideline supplement chunks lexically for candidate pool inclusion."""
    rows = _load_guideline_chunks()
    if not rows:
        return []
    q_tokens = {
        tok for tok in re.findall(r"[a-z0-9]+", f"{query_text} {' '.join(concept_labels)}".lower())
        if len(tok) >= 3
    }
    if not q_tokens:
        return []

    scored: list[KBChunk] = []
    for row in rows:
        haystack = f"{row.get('title', '')} {row.get('topic', '')} {row.get('text', '')}".lower()
        doc_tokens = set(re.findall(r"[a-z0-9]+", haystack))
        overlap = len(q_tokens & doc_tokens)
        if overlap < 2:
            continue
        lexical_score = min(1.0, overlap / max(len(q_tokens), 4))
        scored.append(
            KBChunk(
                chunk_id=to_spec_chunk_id(str(row.get("chunk_id") or row.get("doc_id") or "guideline"), doc_id=str(row.get("doc_id") or "")),
                doc_id=str(row.get("doc_id") or ""),
                source_name=str(row.get("source_name") or "Guideline"),
                source_url=str(row.get("source_url") or ""),
                title=str(row.get("title") or ""),
                text=str(row.get("text") or ""),
                score_hybrid=round(0.4 + 0.5 * lexical_score, 6),
                score_dense=0.0,
                score_bm25=round(lexical_score, 6),
                score_rrf=round(0.4 + 0.5 * lexical_score, 6),
                published_date=row.get("published_date"),
            )
        )
    scored.sort(key=lambda c: c.score_hybrid, reverse=True)
    return scored[:4]


def _get_reranker():
    """Return pinned local CrossEncoder reranker when configured/available, else None."""
    global _RERANKER
    if _RERANKER is not None:
        return _RERANKER

    from backend.app.core.settings import settings

    backend = (getattr(settings, "kb_rerank_backend", "auto") or "auto").strip().lower()
    if backend == "hybrid_rescore":
        return None

    configured_path = (getattr(settings, "kb_reranker_model_path", "") or "").strip()
    if not configured_path:
        if backend == "cross_encoder":
            raise RuntimeError("KB_RERANKER_MODEL_PATH is required when KB_RERANK_BACKEND=cross_encoder")
        return None

    model_path = Path(configured_path).expanduser()
    if not model_path.is_absolute() or not model_path.is_dir():
        if backend == "cross_encoder":
            raise RuntimeError("Configured KB reranker snapshot directory is unavailable")
        return None

    from sentence_transformers import CrossEncoder

    try:
        _RERANKER = CrossEncoder(str(model_path), local_files_only=True)
    except Exception:
        if backend == "cross_encoder":
            raise RuntimeError("Configured KB reranker snapshot could not be loaded") from None
        return None
    return _RERANKER


def rerank_kb_candidates(
    query_text: str,
    concept_labels: list[str],
    candidates: list[KBChunk],
    top_n: int,
) -> list[KBChunk]:
    """Second-stage reranker over top-15 hybrid candidates before selecting top_n chunks."""
    from backend.app.core.settings import settings

    if not candidates or not getattr(settings, "kb_rerank_enabled", True):
        return candidates[:top_n]

    reranker = _get_reranker()
    rerank_query = f"{query_text} {' '.join(concept_labels[:5])}".strip()
    if reranker is not None:
        pairs = [(rerank_query, c.text) for c in candidates]
        raw_scores = reranker.predict(pairs)
        for chunk, raw_val in zip(candidates, raw_scores):
            val = float(raw_val[0] if hasattr(raw_val, "__len__") else raw_val)
            sig = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, val))))
            chunk.score_rerank = round(sig, 6)
    else:
        q_tokens = {
            tok for tok in re.findall(r"[a-z0-9]+", rerank_query.lower())
            if len(tok) >= 3
        }
        for chunk in candidates:
            title_tokens = set(re.findall(r"[a-z0-9]+", (chunk.title or "").lower()))
            body_tokens = set(re.findall(r"[a-z0-9]+", (chunk.text or "").lower()))
            title_cov = (len(q_tokens & title_tokens) / max(len(q_tokens), 1)) if q_tokens else 0.0
            body_cov = (len(q_tokens & body_tokens) / max(len(q_tokens), 1)) if q_tokens else 0.0
            freshness_bonus = 0.06 if (chunk.published_date and not chunk.is_stale) else (-0.03 if chunk.is_stale else 0.0)
            rescore = 0.55 * chunk.score_hybrid + 0.25 * body_cov + 0.20 * title_cov + freshness_bonus
            chunk.score_rerank = round(max(0.0, min(1.0, rescore)), 6)

    candidates.sort(key=lambda c: (c.score_rerank, c.score_hybrid), reverse=True)
    return candidates[:top_n]


# ---------------------------------------------------------------------------
# Min-Max Normalized Convex Combination Fusion
# ---------------------------------------------------------------------------

def _min_max_convex_fuse(
    dense_scores: dict[str, float],
    sparse_scores: dict[str, float],
    alpha: float = 0.5,
) -> list[tuple[str, float, float, float]]:
    """
    Min-max normalizes dense and sparse scores per query, then computes
    the convex combination:
      score = alpha * dense_norm + (1 - alpha) * bm25_norm

    Candidates appearing only in one modality receive 0.0 for the other.

    Returns:
      List of (chunk_id, hybrid_score, dense_norm, sparse_norm) sorted descending.
    """
    all_chunk_ids = set(dense_scores.keys()) | set(sparse_scores.keys())
    if not all_chunk_ids:
        return []

    # Normalize dense scores
    dense_norm: dict[str, float] = {}
    if dense_scores:
        d_vals = list(dense_scores.values())
        min_d, max_d = min(d_vals), max(d_vals)
        d_span = max_d - min_d
        for cid, score in dense_scores.items():
            dense_norm[cid] = (score - min_d) / d_span if d_span > 1e-9 else 1.0

    # Normalize sparse BM25 scores
    sparse_norm: dict[str, float] = {}
    if sparse_scores:
        s_vals = list(sparse_scores.values())
        min_s, max_s = min(s_vals), max(s_vals)
        s_span = max_s - min_s
        for cid, score in sparse_scores.items():
            sparse_norm[cid] = (score - min_s) / s_span if s_span > 1e-9 else 1.0

    # Convex combination
    fused: list[tuple[str, float, float, float]] = []
    for cid in all_chunk_ids:
        dn = dense_norm.get(cid, 0.0)
        sn = sparse_norm.get(cid, 0.0)
        hybrid = alpha * dn + (1.0 - alpha) * sn
        fused.append((cid, hybrid, dn, sn))

    fused.sort(key=lambda x: x[1], reverse=True)
    return fused


# ---------------------------------------------------------------------------
# Main retrieval entry point
# ---------------------------------------------------------------------------

def retrieve_kb(
    query_text: str,
    normalized_concepts: list[dict],
    top_n: int = 8,
    dense_top_k: int = 20,
    bm25_top_k: int = 20,
    alpha: float = 0.5,
    rrf_k: int = 60,  # retained for backwards parameter compatibility
) -> list[KBChunk]:
    """
    B3.2 KB hybrid retrieval via min-max convex combination.

    Args:
        query_text:          Raw patient query text
        normalized_concepts: Output of normalize_query_concepts()
        top_n:               Final chunks to return (default 8)
        dense_top_k:         ChromaDB candidate pool size (default 20, per spec)
        bm25_top_k:          BM25 candidate pool size (default 20, per spec)
        alpha:               Dense weight in convex combination (tuned on dev)
        rrf_k:               Unused legacy parameter

    Returns:
        List of KBChunk sorted by descending hybrid score, length <= top_n.
        Every chunk_id strictly conforms to 'kb:{doc_id}:chunk{n:04d}'.
    """
    from backend.app.core.settings import settings
    from backend.app.pipeline.kb_freshness import get_doc_freshness

    top_n = top_n or getattr(settings, "kb_final_top_n", 8)
    dense_top_k = dense_top_k or getattr(settings, "kb_dense_top_k", 15)
    bm25_top_k = bm25_top_k or getattr(settings, "kb_bm25_top_k", 15)
    candidate_pool_k = max(top_n, int(getattr(settings, "kb_rerank_candidate_k", 15) or 15))

    # ── Augment query with canonical concept labels for better recall ────────
    if isinstance(normalized_concepts, dict):
        normalized_concepts = normalized_concepts.get("resolved_concepts", [])
    concept_labels = [
        c.get("canonical_label", "")
        for c in (normalized_concepts or [])
        if isinstance(c, dict) and c.get("canonical_label")
    ]
    augmented_query = query_text
    if concept_labels:
        augmented_query = query_text + " " + " ".join(concept_labels[:5])

    # ── Dense retrieval (ChromaDB) ────────────────────────────────────────────
    embedder = _get_embedder()
    query_emb = embedder.encode([augmented_query], normalize_embeddings=True).tolist()[0]

    collection = _get_chroma_collection()
    dense_results = collection.query(
        query_embeddings=[query_emb],
        n_results=dense_top_k,
        include=["documents", "metadatas", "distances"],
    )
    dense_ids: list[str] = dense_results["ids"][0]
    dense_meta: list[dict] = dense_results["metadatas"][0]
    dense_docs: list[str] = dense_results["documents"][0]
    dense_dists: list[float] = dense_results["distances"][0]

    # Convert cosine distance to cosine similarity: sim = 1.0 - dist
    dense_scores: dict[str, float] = {
        cid: 1.0 - d for cid, d in zip(dense_ids, dense_dists)
    }

    # Metadata & document lookup
    meta_by_id: dict[str, dict] = {}
    doc_by_id: dict[str, str] = {}
    for cid, meta, doc in zip(dense_ids, dense_meta, dense_docs):
        meta_by_id[cid] = meta
        doc_by_id[cid] = doc

    # ── Sparse retrieval (BM25) ───────────────────────────────────────────────
    bm25, corpus_ids = _get_bm25()
    query_tokens = augmented_query.lower().split()
    bm25_scores_all = bm25.get_scores(query_tokens)

    # Top-k BM25 indices
    top_bm25_indices = sorted(
        range(len(bm25_scores_all)), key=lambda i: bm25_scores_all[i], reverse=True
    )[:bm25_top_k]

    sparse_scores: dict[str, float] = {
        corpus_ids[i]: float(bm25_scores_all[i]) for i in top_bm25_indices
    }

    # ── Min-Max Convex Fusion ─────────────────────────────────────────────────
    fused = _min_max_convex_fuse(dense_scores, sparse_scores, alpha=alpha)

    # ── Build candidate pool (top-15 hybrid + guideline supplements) ─────────
    top_fused = fused[:candidate_pool_k]
    missing_ids = [raw_id for raw_id, _, _, _ in top_fused if raw_id not in meta_by_id]
    if missing_ids:
        try:
            fetched = collection.get(ids=missing_ids, include=["documents", "metadatas"])
            for fid, fdoc, fmeta in zip(
                fetched.get("ids") or [],
                fetched.get("documents") or [],
                fetched.get("metadatas") or [],
            ):
                meta_by_id[fid] = fmeta or {}
                doc_by_id[fid] = fdoc or ""
        except Exception:
            pass

    candidates: list[KBChunk] = []
    seen_chunk_ids: set[str] = set()
    for raw_chunk_id, hybrid_score, dn, sn in top_fused:
        if raw_chunk_id not in meta_by_id:
            continue
        meta = meta_by_id[raw_chunk_id]
        text = doc_by_id.get(raw_chunk_id, "")

        doc_id = meta.get("doc_id", "")
        if not doc_id:
            m = re.match(r"^(?:kb:)?([A-Za-z0-9\-_]+)[_:]chunk", raw_chunk_id)
            doc_id = m.group(1) if m else raw_chunk_id

        normalized_chunk_id = to_spec_chunk_id(raw_chunk_id, doc_id=doc_id)
        if normalized_chunk_id in seen_chunk_ids:
            continue
        seen_chunk_ids.add(normalized_chunk_id)

        source_name = meta.get("source_name", "Unknown")
        freshness = get_doc_freshness(
            doc_id,
            source_name=source_name,
            retrieved_at=meta.get("retrieved_at"),
            published_date=meta.get("published_date"),
        )
        candidates.append(KBChunk(
            chunk_id=normalized_chunk_id,
            doc_id=doc_id,
            source_name=source_name,
            source_url=meta.get("source_url", ""),
            title=meta.get("title", ""),
            text=text,
            score_hybrid=round(hybrid_score, 6),
            score_dense=round(dn, 6),
            score_bm25=round(sn, 6),
            score_rrf=round(hybrid_score, 6),
            published_date=freshness.get("published_date"),
            is_stale=bool(freshness.get("is_stale", False)),
        ))

    for gchunk in _score_guideline_supplements(query_text, concept_labels):
        if gchunk.chunk_id not in seen_chunk_ids:
            seen_chunk_ids.add(gchunk.chunk_id)
            freshness = get_doc_freshness(
                gchunk.doc_id,
                source_name=gchunk.source_name,
                published_date=gchunk.published_date,
            )
            gchunk.is_stale = bool(freshness.get("is_stale", False))
            candidates.append(gchunk)

    return rerank_kb_candidates(query_text, concept_labels, candidates, top_n=top_n)
