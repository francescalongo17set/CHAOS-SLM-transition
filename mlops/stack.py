"""Which parts of the stack are real and which are stubbed, and what each choice needs.

    python mlops/stack.py status          (make stack; also printed by make dev / stub / backend)
    python mlops/stack.py fetch-safety    (make safety-model: downloads the safety guard and the Qwen tokenizer)

`status` reads the same environment the backend will see (ORCH_BACKEND, RAG_EMBEDDER, LIGHTWEIGHT_BACKEND, the SAFETY_* switches,
.env) and exits 1 when a chosen backend lacks its URL, key or weights. Choose with `make dev ROUTER=... EMBEDDER=... WRITER=...
SAFETY=...` or `PRESET=hosted|offline|ui` (docs/running-locally.md).
"""
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "orchestrator" / "src"), str(ROOT / "mlops")]

DEFAULT_ROUTER_DIR = Path.home() / "navisio-models" / "laya-ft-multilingual-a"  # the Makefile's MODEL


@dataclass
class Row:
    block: str
    backend: str
    real: bool
    where: str
    missing: list[str] = field(default_factory=list)  # blocks start-up: the chosen backend cannot work without these
    note: str = ""


def _unset(env: Mapping[str, str], *names: str) -> list[str]:
    return [f"{n} not set" for n in names if not env.get(n)]


def _router(env: Mapping[str, str]) -> Row:
    backend = env.get("ORCH_BACKEND") or "laya"
    if backend == "stub":
        return Row("router", "stub", False, "this process", note="fixed fake prediction")
    if backend == "modal":
        return Row("router", "modal", True, "Modal", _unset(env, "ORCH_URL", "ORCH_API_KEY"))
    weights = Path(env.get("ORCH_MODEL_DIR") or DEFAULT_ROUTER_DIR) / "model.safetensors"
    return Row("router", backend, True, "this process", [] if weights.exists() else [f"weights missing ({weights.parent}): make model"])


def _embedder(env: Mapping[str, str]) -> Row:
    backend = env.get("RAG_EMBEDDER") or "modal"
    if backend == "fake":
        return Row("embedder", "fake", False, "this process", note="toy vectors: do not combine with the real knowledge base")
    if backend == "modal":
        return Row("embedder", "modal", True, "Modal", _unset(env, "EMBED_URL", "EMBED_API_KEY"))
    return Row("embedder", backend, True, "this process", note="bge-m3, downloaded on first use")


def _writer(env: Mapping[str, str]) -> Row:
    backend = env.get("LIGHTWEIGHT_BACKEND") or "modal"
    if backend == "stub":
        return Row("answer writer", "stub", False, "this process", note="placeholder text with the real retrieved sources")
    return Row("answer writer", backend, True, "Modal", _unset(env, "LIGHTWEIGHT_URL", "LIGHTWEIGHT_API_KEY"))


def _guard_cached(model: str, revision: Optional[str]) -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
        return isinstance(try_to_load_from_cache(model, "model.safetensors", revision=revision), str)
    except Exception:
        return False


def _safety() -> Row:
    from safety.config import ConfigError, load_config
    try:
        cfg = load_config()
    except ConfigError as exc:
        return Row("safety", "?", True, "this process", [f"invalid safety config: {exc}"])
    sc = cfg.scorer
    if sc.provider == "stub":
        return Row("safety", "stub", False, "this process",
                   note="guards, limits and rate limits are on; the semantic injection classifier is off")
    note = f"device {sc.device}, timeout {cfg.runtime.timeout_ms} ms"
    if not _guard_cached(sc.model_path, sc.revision):
        note += "; weights not cached yet: the first start downloads them (make safety-model)"
    return Row("safety", sc.provider, True, "this process", note=note)


def rows(env: Mapping[str, str] = os.environ) -> list[Row]:
    stubs = "no real implementation yet"
    return [_router(env), _embedder(env), _writer(env), _safety(),
            Row("quick reply", "stub", False, "this process", note=stubs),
            Row("agentic", "stub", False, "this process", note=stubs),
            Row("verification", "stub", False, "this process", note=stubs)]


def status(env: Mapping[str, str] = os.environ) -> int:
    table = rows(env)
    w = max(len(r.block) for r in table)
    print(f"{'block':<{w}}  {'backend':<15} {'':<5} {'runs on':<13} note")
    for r in table:
        print(f"{r.block:<{w}}  {r.backend:<15} {'real' if r.real else 'stub':<5} {r.where:<13} {r.note}")
    missing = [(r.block, m) for r in table for m in r.missing]
    for block, m in missing:
        print(f"!! {block}: {m}")
    if missing:
        print("Fill .env (see .env.example) or pick another backend, e.g. make dev ROUTER=stub WRITER=stub PRESET=ui")
    return 1 if missing else 0


def fetch_safety() -> int:
    from huggingface_hub import snapshot_download
    from safety.config import load_config
    cfg = load_config()
    path = snapshot_download(cfg.scorer.model_path, revision=cfg.scorer.revision,
                             allow_patterns=["*.json", "*.txt", "model.safetensors", "tokenizer*"])  # not the ONNX copies
    print(f"safety guard: {cfg.scorer.model_path} -> {path}")
    try:  # the token budget is counted with Qwen's tokenizer when it is cached; otherwise an approximation is used
        path = snapshot_download(cfg.limits.qwen_tokenizer_name, allow_patterns=["*.json", "*.txt"])
        print(f"tokenizer: {cfg.limits.qwen_tokenizer_name} -> {path}")
    except Exception as exc:
        print(f"!! tokenizer {cfg.limits.qwen_tokenizer_name} not downloaded ({type(exc).__name__}); token counting falls back to an approximation")
    return 0


if __name__ == "__main__":
    import transfer_data
    transfer_data.load_env()
    cmd = sys.argv[1] if len(sys.argv) == 2 else ""
    if cmd not in ("status", "fetch-safety"):
        sys.exit(__doc__)
    sys.exit(status() if cmd == "status" else fetch_safety())
