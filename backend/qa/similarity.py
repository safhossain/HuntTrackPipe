"""Local semantic similarity for Q&A duplicate warnings and top-K bank retrieval.

Plan B primary backend: ``fastembed`` (ONNX Runtime, CPU-only, lazy-imported, vectors
cached in ``.htp_cache/qa_embeddings.json``). Automatically falls back to pure-Python
TF-IDF + character n-gram cosine similarity when configured as ``tfidf`` or if
``fastembed`` is unavailable — and reports ``fallback_reason`` so the UI always tells
the user when a fallback was used.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Any, Literal

from ..config import Settings
from ..llm.client import CHARS_PER_TOKEN
from .bank import QABankEntry

log = logging.getLogger("htp.qa.sim")

BackendName = Literal["fastembed", "tfidf"]
_EMBEDDER_LOCK = Lock()
_EMBEDDER_CACHE: dict[str, Any] = {}
_CACHE_LOCK = Lock()

_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "for", "from", "have", "how",
    "in", "is", "it", "me", "my", "of", "on", "or", "our", "please", "that", "the", "this",
    "to", "us", "was", "we", "what", "when", "where", "which", "who", "why", "with", "you", "your",
})


@dataclass
class SimilarMatch:
    entry: QABankEntry
    score: float


@dataclass
class SimilarityResult:
    matches: list[SimilarMatch] = field(default_factory=list)
    backend_used: BackendName = "fastembed"
    fallback_reason: str | None = None


@dataclass
class BankContextSelection:
    voice_entries: list[QABankEntry] = field(default_factory=list)
    factual_entries: list[QABankEntry] = field(default_factory=list)
    backend_used: BackendName = "fastembed"
    fallback_reason: str | None = None


def _tokens(text: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9+#.]{2,}", text.casefold()) if w not in _STOPWORDS]
    # Add bigrams for stronger phrase matching in TF-IDF fallback.
    bigrams = [f"{words[i]}_{words[i + 1]}" for i in range(len(words) - 1)]
    return words + bigrams


def _tfidf_scores(query: str, docs: list[str]) -> list[float]:
    if not docs:
        return []
    q_toks = _tokens(query)
    if not q_toks:
        return [0.0] * len(docs)
    doc_toks = [_tokens(d) for d in docs]
    n_docs = len(docs) + 1
    df: Counter[str] = Counter()
    for toks in [q_toks, *doc_toks]:
        for t in set(toks):
            df[t] += 1

    def vec(toks: list[str]) -> tuple[dict[str, float], float]:
        tf = Counter(toks)
        total = max(1, len(toks))
        v = {t: (c / total) * (math.log((n_docs + 1) / (df[t] + 1)) + 1.0) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values()))
        return v, norm

    qv, qn = vec(q_toks)
    if qn == 0:
        return [0.0] * len(docs)
    out: list[float] = []
    for toks in doc_toks:
        dv, dn = vec(toks)
        if dn == 0:
            out.append(0.0)
            continue
        dot = sum(w * dv.get(t, 0.0) for t, w in qv.items())
        out.append(max(0.0, min(1.0, dot / (qn * dn))))
    return out


def _cache_path(cfg: Settings) -> Path:
    return cfg.applications_abs / ".htp_cache" / "qa_embeddings.json"


def _load_vec_cache(path: Path, model_name: str) -> dict[str, list[float]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("model") != model_name or not isinstance(data.get("vectors"), dict):
            return {}
        return data["vectors"]
    except (OSError, ValueError):
        return {}


def _save_vec_cache(path: Path, model_name: str, vectors: dict[str, list[float]]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(json.dumps({"model": model_name, "vectors": vectors}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _text_key(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()[:24]


def _get_fastembed_model(model_name: str):
    with _EMBEDDER_LOCK:
        if model_name in _EMBEDDER_CACHE:
            return _EMBEDDER_CACHE[model_name]
        from fastembed import TextEmbedding  # lazy: keeps CLI/API cold start fast

        emb = TextEmbedding(model_name=model_name)
        _EMBEDDER_CACHE[model_name] = emb
        return emb


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def _fastembed_scores(query: str, docs: list[str], cfg: Settings) -> list[float]:
    model_name = cfg.qa.embedding_model
    emb = _get_fastembed_model(model_name)
    cache_file = _cache_path(cfg)

    with _CACHE_LOCK:
        cache = _load_vec_cache(cache_file, model_name)
        missing_texts: list[str] = []
        missing_keys: list[str] = []
        for text in docs:
            k = _text_key(text)
            if k not in cache:
                missing_texts.append(text)
                missing_keys.append(k)
        if missing_texts:
            vecs = [v.tolist() for v in emb.embed(missing_texts)]
            for k, v in zip(missing_keys, vecs):
                cache[k] = v
            _save_vec_cache(cache_file, model_name, cache)
        doc_vecs = [cache[_text_key(t)] for t in docs]

    q_vec = next(emb.embed([query])).tolist()
    return [_cosine(q_vec, dv) for dv in doc_vecs]


def _score_against_entries(
    query: str,
    entries: list[QABankEntry],
    cfg: Settings,
) -> tuple[list[float], BackendName, str | None]:
    docs = [f"{e.question}\n{e.answer[:300]}" for e in entries]
    if cfg.qa.similarity_backend == "tfidf":
        return _tfidf_scores(query, docs), "tfidf", None
    try:
        scores = _fastembed_scores(query, docs, cfg)
        return scores, "fastembed", None
    except Exception as exc:
        reason = f"fastembed unavailable ({type(exc).__name__}); using TF-IDF keyword fallback."
        log.warning("similarity fallback to tfidf: %s", type(exc).__name__)
        return _tfidf_scores(query, docs), "tfidf", reason


def find_similar(
    query_text: str,
    entries: list[QABankEntry],
    cfg: Settings,
    *,
    top_k: int = 5,
    min_score: float = 0.0,
    exclude_ids: set[str] | None = None,
) -> SimilarityResult:
    """Rank bank entries by similarity to ``query_text``."""
    pool = [e for e in entries if not exclude_ids or e.id not in exclude_ids]
    if not query_text.strip() or not pool:
        backend: BackendName = "tfidf" if cfg.qa.similarity_backend == "tfidf" else "fastembed"
        return SimilarityResult(matches=[], backend_used=backend, fallback_reason=None)

    scores, backend_used, fallback_reason = _score_against_entries(query_text, pool, cfg)
    ranked = sorted(zip(pool, scores), key=lambda pair: pair[1], reverse=True)
    matches = [
        SimilarMatch(entry=entry, score=round(score, 4))
        for entry, score in ranked
        if score >= min_score
    ][:top_k]
    return SimilarityResult(matches=matches, backend_used=backend_used, fallback_reason=fallback_reason)


def _entry_tokens(entry: QABankEntry) -> int:
    return max(1, int((len(entry.question) + len(entry.answer) + 20) / CHARS_PER_TOKEN))


def select_bank_context(
    questions: list[str],
    entries: list[QABankEntry],
    cfg: Settings,
) -> BankContextSelection:
    """Pick relevant factual entries + verified voice anchors within ``bank_token_budget``.

    Keeps noise low: even if the bank grows to 100+ entries, only the top-K closest
    factual entries and top ``max_voice_samples`` voice anchors are injected per call.
    """
    if not entries or not questions:
        backend: BackendName = "tfidf" if cfg.qa.similarity_backend == "tfidf" else "fastembed"
        return BankContextSelection(backend_used=backend)

    combined_query = "\n".join(q.strip() for q in questions if q.strip())
    scores, backend_used, fallback_reason = _score_against_entries(combined_query, entries, cfg)
    scored = sorted(zip(entries, scores), key=lambda p: p[1], reverse=True)

    budget = max(200, cfg.qa.bank_token_budget)
    used_tokens = 0
    chosen_ids: set[str] = set()

    # 1. Pick top voice anchors (highest relevance among verified voice samples).
    voice_entries: list[QABankEntry] = []
    for entry, _score in scored:
        if not entry.voice_sample or len(voice_entries) >= cfg.qa.max_voice_samples:
            continue
        cost = _entry_tokens(entry)
        if used_tokens + cost > budget and voice_entries:
            continue
        voice_entries.append(entry)
        chosen_ids.add(entry.id)
        used_tokens += cost

    # 2. Pick top-K most relevant factual/remaining entries (only those with non-trivial match).
    factual_entries: list[QABankEntry] = []
    min_rel = 0.25 if backend_used == "fastembed" else 0.08
    for entry, score in scored:
        if entry.id in chosen_ids or len(factual_entries) >= cfg.qa.top_k_factual:
            continue
        if score < min_rel:
            continue
        cost = _entry_tokens(entry)
        if used_tokens + cost > budget:
            continue
        factual_entries.append(entry)
        chosen_ids.add(entry.id)
        used_tokens += cost

    return BankContextSelection(
        voice_entries=voice_entries,
        factual_entries=factual_entries,
        backend_used=backend_used,
        fallback_reason=fallback_reason,
    )
