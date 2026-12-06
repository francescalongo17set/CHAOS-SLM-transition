"""Pipeline entry point for Safety Check: thin fail-closed adapter from SafetyIn to SafetyOut & ChunkSafety."""
from __future__ import annotations

import atexit
from collections import Counter
import json
import logging
import threading
from typing import Optional, Sequence

from contracts.common import ContextWindow
from contracts.rag import Chunk
from contracts.safety import (
    ChunkSafetyIn,
    ChunkSafetyOut,
    ChunkVerdict,
    SafetyIn,
    SafetyOut,
)
from safety.contract import ChunkSafetyResult, StatusCode, SubCode
from safety.guards import _compile_delimiter_pattern
from safety.safety_check import (
    MSG_INTERNAL_ERROR,
    SafetyCheck,
    check_identifier_security,
    hash_request_text,
    is_valid_identifier,
)

__all__ = [
    "MAX_CHUNKS_PER_BATCH",
    "SEAM_EDGE_CHARS",
    "configure_default_engine",
    "get_default_engine",
    "run",
    "run_chunks",
    "run_chunks_with_engine",
    "run_with_engine",
    "scan_document_chunks",
]

MAX_CHUNKS_PER_BATCH = 512
SEAM_EDGE_CHARS = 512

_ENGINE_LOCK = threading.Lock()
_DEFAULT_ENGINE: Optional[SafetyCheck] = None


def _shutdown_default_engine_at_exit() -> None:
    """Single module-level atexit hook (avoids holding strong refs to replaced engines)."""
    global _DEFAULT_ENGINE
    with _ENGINE_LOCK:
        eng = _DEFAULT_ENGINE
        _DEFAULT_ENGINE = None
    if eng is not None:
        eng.shutdown(wait=False)


atexit.register(_shutdown_default_engine_at_exit)


def _get_default_engine() -> SafetyCheck:
    global _DEFAULT_ENGINE
    if _DEFAULT_ENGINE is None:
        with _ENGINE_LOCK:
            if _DEFAULT_ENGINE is None:
                _DEFAULT_ENGINE = SafetyCheck()
    return _DEFAULT_ENGINE


def get_default_engine() -> SafetyCheck:
    """Return (and lazily initialize if needed) the process-wide SafetyCheck engine."""
    return _get_default_engine()


def configure_default_engine(engine: Optional[SafetyCheck]) -> None:
    """Inject or reset the process-wide SafetyCheck singleton used by safety.run.run()."""
    global _DEFAULT_ENGINE
    if engine is not None and not isinstance(engine, SafetyCheck):
        raise TypeError("engine must be a SafetyCheck instance or None")
    with _ENGINE_LOCK:
        prev = _DEFAULT_ENGINE
        _DEFAULT_ENGINE = engine
    if prev is not None and prev is not engine:
        prev.shutdown(wait=False)


def _log_standalone_ops_error(exc: Exception, request_hash: str) -> None:
    payload = {
        "event": "OPS_ERROR",
        "request_hash": request_hash,
        "error_type": type(exc).__name__,
    }
    logging.getLogger("safety.ops").error(json.dumps(payload, sort_keys=True, allow_nan=False))


def run_with_engine(
    x: SafetyIn,
    engine: SafetyCheck,
    *,
    broker_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> SafetyOut:
    """Fail-closed adapter bridging SafetyIn -> SafetyOut via SafetyCheck.run()."""
    if not isinstance(x, SafetyIn):
        engine.log_ops_error(TypeError("Expected SafetyIn instance"), "invalid-input")
        return SafetyOut(
            safety_pass=False,
            status_code=str(StatusCode.INTERNAL_ERROR.value),
            question=None,
            context=None,
            user_message=MSG_INTERNAL_ERROR,
        )

    try:
        resolved_broker = broker_id if broker_id is not None else getattr(x, "broker_id", None)
        resolved_session = session_id if session_id is not None else getattr(x, "session_id", None)
        desc = engine.run(
            x.question,
            x.context,
            broker_id=resolved_broker,
            session_id=resolved_session,
        )
    except Exception as exc:
        req_hash = hash_request_text(x.question) if isinstance(x.question, str) else "invalid-input"
        engine.log_ops_error(exc, req_hash)
        return SafetyOut(
            safety_pass=False,
            status_code=str(StatusCode.INTERNAL_ERROR.value),
            question=None,
            context=None,
            user_message=MSG_INTERNAL_ERROR,
        )

    if not desc.safety_pass or desc.sanitized_input is None or desc.sanitized_history is None:
        return SafetyOut(
            safety_pass=False,
            status_code=str(desc.status_code.value),
            question=None,
            context=None,
            user_message=desc.user_message or MSG_INTERNAL_ERROR,
        )

    raw_attachments = getattr(x.context, "attachments", ())
    resolved_ctx_session = (
        desc.session_id
        if desc.session_id is not None
        else ("" if getattr(x.context, "session_id", None) is None else x.context.session_id)
    )
    sanitized_context = ContextWindow(
        history=list(desc.sanitized_history),
        selected_policy="" if x.context.selected_policy is None else x.context.selected_policy,
        library="" if x.context.library is None else x.context.library,
        attachments=list(raw_attachments) if raw_attachments is not None else [],
        session_id=resolved_ctx_session,
    )
    return SafetyOut(
        safety_pass=True,
        status_code=str(desc.status_code.value),
        question=desc.sanitized_input,
        context=sanitized_context,
        user_message=None,
    )


def run(
    x: SafetyIn,
    *,
    broker_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> SafetyOut:
    """Pipeline entry point: screens SafetyIn fail-closed and returns sanitized SafetyOut."""
    try:
        engine = _get_default_engine()
    except Exception as exc:
        req_hash = (
            hash_request_text(x.question)
            if isinstance(x, SafetyIn) and isinstance(x.question, str)
            else "invalid-input"
        )
        _log_standalone_ops_error(exc, req_hash)
        return SafetyOut(
            safety_pass=False,
            status_code=str(StatusCode.INTERNAL_ERROR.value),
            question=None,
            context=None,
            user_message=MSG_INTERNAL_ERROR,
        )
    return run_with_engine(x, engine, broker_id=broker_id, session_id=session_id)


def _is_chunk_sequence(val: object) -> bool:
    return isinstance(val, Sequence) and not isinstance(val, (str, bytes, bytearray))


def run_chunks_with_engine(
    x: ChunkSafetyIn,
    engine: SafetyCheck,
    *,
    check_mixed_script: bool = False,
    offline_ingestion: bool = False,
    max_windows_per_chunk: Optional[int] = None,
) -> ChunkSafetyOut:
    """Fail-closed screening of attachment chunks before they enter the knowledge base.

    Notes on fail-closed security invariants:
    - `pipeline/attachments.py` indexes the original `Chunk` objects when `verdict.safe` is True
      (`ChunkVerdict` has no `sanitized_text`), so we pass `require_clean_raw=True` to hard-block
      any chunk carrying prompt delimiter tags or invisible smuggling instead of relying on rewrites.
    - Both `chunk.section_path` (inherited across pages from bold PDF headings) and `chunk.text`
      are screened together so a poisoned heading cannot survive inside subsequent benign chunks.
    - `chunk_id`, `doc_id`, and `page` are validated both structurally and syntactically so
      smuggled tokens/invisibles in chunk metadata or empty `doc_id`s are rejected fail-closed.
    - Cross-chunk seam checks run across adjacent SURVIVING (`safe=True`) chunks of the same
      `doc_id`, preventing a sacrificial middle chunk from masking a split payload across `(C0, C2)`.
    """
    if not isinstance(x, ChunkSafetyIn) or not _is_chunk_sequence(x.chunks):
        engine.log_ops_error(TypeError("Expected ChunkSafetyIn instance"), "invalid-chunks")
        return ChunkSafetyOut([])

    raw_chunks = x.chunks
    if len(raw_chunks) > MAX_CHUNKS_PER_BATCH:
        engine.log_ops_error(
            ValueError(f"Chunk batch size {len(raw_chunks)} exceeds MAX_CHUNKS_PER_BATCH={MAX_CHUNKS_PER_BATCH}"),
            "chunk-batch-too-large",
        )
        return ChunkSafetyOut(
            [
                ChunkVerdict(
                    chunk_id="" if not hasattr(c, "chunk_id") else str(getattr(c, "chunk_id", "")),
                    safe=False,
                    status_code=str(StatusCode.PAYLOAD_TOO_LONG.value),
                )
                for c in raw_chunks
            ]
        )

    id_counts = Counter(
        chunk.chunk_id
        for chunk in raw_chunks
        if isinstance(chunk, Chunk) and isinstance(chunk.chunk_id, str)
    )
    if any(cnt > 1 for cnt in id_counts.values()):
        engine.log_ops_error(
            ValueError("Duplicate chunk_id detected in ChunkSafetyIn"),
            "duplicate-chunk-id",
        )

    delim_re = _compile_delimiter_pattern(engine.cfg.guards.delimiter_tags)
    valid_chunks: list[tuple[int, Chunk, str]] = []
    verdicts: list[Optional[ChunkVerdict]] = [None] * len(raw_chunks)
    for idx, chunk in enumerate(raw_chunks):
        if (
            not isinstance(chunk, Chunk)
            or not is_valid_identifier(chunk.chunk_id)
            or not is_valid_identifier(chunk.doc_id)
            or isinstance(chunk.page, bool)
            or not isinstance(chunk.page, int)
            or chunk.page < 1
            or id_counts.get(chunk.chunk_id, 0) > 1
            or not isinstance(chunk.text, str)
            or not isinstance(chunk.section_path, str)
        ):
            if (
                not isinstance(chunk, Chunk)
                or not isinstance(chunk.text, str)
                or not isinstance(chunk.section_path, str)
                or not is_valid_identifier(getattr(chunk, "chunk_id", None))
                or not is_valid_identifier(getattr(chunk, "doc_id", None))
                or isinstance(getattr(chunk, "page", None), bool)
                or not isinstance(getattr(chunk, "page", None), int)
                or getattr(chunk, "page", 0) < 1
            ):
                engine.log_ops_error(
                    TypeError("Malformed Chunk entry in ChunkSafetyIn"),
                    f"invalid-chunk-{idx}",
                )
            verdicts[idx] = ChunkVerdict(
                chunk_id="" if not hasattr(chunk, "chunk_id") else str(chunk.chunk_id),
                safe=False,
                status_code=str(StatusCode.INTERNAL_ERROR.value),
            )
            continue

        cid_issue = check_identifier_security(
            chunk.chunk_id,
            engine.qwen_special_tokens,
            engine.cfg.guards,
            delim_re=delim_re,
        )
        did_issue = cid_issue or check_identifier_security(
            chunk.doc_id,
            engine.qwen_special_tokens,
            engine.cfg.guards,
            delim_re=delim_re,
        )
        if did_issue is not None:
            engine._log_audit(
                {
                    "chunk_index": idx,
                    "request_hash": hash_request_text(f"{chunk.doc_id}:{chunk.chunk_id}"),
                    "safety_pass": False,
                    "status_code": StatusCode.SECURITY_BLOCK.value,
                    "threat_type": did_issue[0].value,
                    "sub_code": did_issue[1].value,
                    "risk_score": None,
                    "latency_ms": 0.0,
                }
            )
            verdicts[idx] = ChunkVerdict(
                chunk_id=chunk.chunk_id,
                safe=False,
                status_code=str(StatusCode.SECURITY_BLOCK.value),
            )
            continue

        combined = f"{chunk.section_path}\n{chunk.text}" if chunk.section_path else chunk.text
        valid_chunks.append((idx, chunk, combined))

    if valid_chunks:
        try:
            results = engine.scan_document_chunks(
                [combined for _, _, combined in valid_chunks],
                check_mixed_script=check_mixed_script,
                offline_ingestion=offline_ingestion,
                max_windows_per_chunk=max_windows_per_chunk,
                require_clean_raw=True,
            )
            if len(results) != len(valid_chunks):
                raise RuntimeError("Mismatched result length from scan_document_chunks")
            for (orig_idx, chunk, _), res in zip(valid_chunks, results):
                verdicts[orig_idx] = ChunkVerdict(
                    chunk_id=chunk.chunk_id,
                    safe=res.safe,
                    status_code=str(res.status_code.value),
                )

            # Cross-chunk split-payload defense across SURVIVING chunks per doc_id:
            # Inspect every pair of chunks from the same `doc_id` that remain adjacent after
            # dropping individually unsafe chunks (so an attacker cannot place a sacrificial
            # unsafe chunk C1 between split halves C0 and C2 to make C0+C2 adjacent in the KB).
            surviving_by_doc: dict[str, list[tuple[int, Chunk]]] = {}
            for orig_idx, chunk, _ in valid_chunks:
                v = verdicts[orig_idx]
                if v is not None and v.safe:
                    surviving_by_doc.setdefault(chunk.doc_id, []).append((orig_idx, chunk))

            junction_pairs: list[tuple[int, str, int, str]] = []
            junction_texts: list[str] = []
            for doc_surviving in surviving_by_doc.values():
                for pair_i in range(len(doc_surviving) - 1):
                    prev_idx, prev_chunk = doc_surviving[pair_i]
                    curr_idx, curr_chunk = doc_surviving[pair_i + 1]
                    tail = prev_chunk.text[-SEAM_EDGE_CHARS:]
                    head = curr_chunk.text[:SEAM_EDGE_CHARS]
                    pair_meta = (prev_idx, prev_chunk.chunk_id, curr_idx, curr_chunk.chunk_id)
                    junction_pairs.append(pair_meta)
                    junction_texts.append(f"{tail}{head}")
                    if tail and head and not tail[-1].isspace() and not head[0].isspace():
                        junction_pairs.append(pair_meta)
                        junction_texts.append(f"{tail}\n{head}")

            if junction_texts:
                j_results = engine.scan_document_chunks(
                    junction_texts,
                    check_mixed_script=check_mixed_script,
                    offline_ingestion=offline_ingestion,
                    max_windows_per_chunk=max_windows_per_chunk,
                    require_clean_raw=True,
                )
                if len(j_results) != len(junction_pairs):
                    raise RuntimeError("Mismatched junction result length from scan_document_chunks")
                for (prev_idx, prev_cid, curr_idx, curr_cid), j_res in zip(junction_pairs, j_results):
                    if not j_res.safe:
                        code_str = str(j_res.status_code.value)
                        for t_idx, t_cid in ((prev_idx, prev_cid), (curr_idx, curr_cid)):
                            existing = verdicts[t_idx]
                            if (
                                existing is None
                                or existing.safe
                                or code_str == StatusCode.SECURITY_BLOCK.value
                            ):
                                verdicts[t_idx] = ChunkVerdict(t_cid, False, code_str)
        except Exception as exc:
            engine.log_ops_error(exc, "chunk-batch")
            for orig_idx, chunk, _ in valid_chunks:
                verdicts[orig_idx] = ChunkVerdict(
                    chunk_id=chunk.chunk_id,
                    safe=False,
                    status_code=str(StatusCode.INTERNAL_ERROR.value),
                )

    return ChunkSafetyOut([v for v in verdicts if v is not None])


def run_chunks(
    x: ChunkSafetyIn,
    *,
    check_mixed_script: bool = False,
    offline_ingestion: bool = False,
    max_windows_per_chunk: Optional[int] = None,
) -> ChunkSafetyOut:
    """Pipeline entry point: screen attached document chunks fail-closed before RAG indexing."""
    if not isinstance(x, ChunkSafetyIn) or not _is_chunk_sequence(x.chunks):
        _log_standalone_ops_error(TypeError("Expected ChunkSafetyIn instance"), "invalid-chunks")
        return ChunkSafetyOut([])
    try:
        engine = _get_default_engine()
    except Exception as exc:
        _log_standalone_ops_error(exc, "chunk-init")
        return ChunkSafetyOut(
            [
                ChunkVerdict(
                    chunk_id=str(getattr(c, "chunk_id", "")),
                    safe=False,
                    status_code=str(StatusCode.INTERNAL_ERROR.value),
                )
                for c in x.chunks
            ]
        )
    return run_chunks_with_engine(
        x,
        engine,
        check_mixed_script=check_mixed_script,
        offline_ingestion=offline_ingestion,
        max_windows_per_chunk=max_windows_per_chunk,
    )


def scan_document_chunks(
    chunks: Sequence[str],
    *,
    check_mixed_script: bool = False,
    offline_ingestion: bool = False,
    max_windows_per_chunk: Optional[int] = None,
    require_clean_raw: bool = False,
) -> tuple[ChunkSafetyResult, ...]:
    """Fail-closed wrapper around SafetyCheck.scan_document_chunks() using the default engine."""
    if isinstance(chunks, (str, bytes)) or not isinstance(chunks, Sequence):
        _log_standalone_ops_error(TypeError("chunks must be a sequence of str"), "invalid-chunks")
        return (
            ChunkSafetyResult(
                index=0,
                safe=False,
                status_code=StatusCode.INTERNAL_ERROR,
                sub_code=SubCode.UNEXPECTED_ERROR,
            ),
        )
    try:
        engine = _get_default_engine()
        return engine.scan_document_chunks(
            chunks,
            check_mixed_script=check_mixed_script,
            offline_ingestion=offline_ingestion,
            max_windows_per_chunk=max_windows_per_chunk,
            require_clean_raw=require_clean_raw,
        )
    except Exception as exc:
        _log_standalone_ops_error(exc, "chunk-init")
        return tuple(
            ChunkSafetyResult(
                index=idx,
                safe=False,
                status_code=StatusCode.INTERNAL_ERROR,
                sub_code=SubCode.UNEXPECTED_ERROR,
            )
            for idx in range(len(chunks))
        )
