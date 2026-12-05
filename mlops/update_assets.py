"""Check every pinned Hugging Face asset for a newer revision and, with --write, move every reference to it.

    python mlops/update_assets.py            report only: pinned vs latest, changes nothing
    python mlops/update_assets.py --write    also rewrite the pin and every other reference, then verify

No model is involved. Per asset: read the pin from its one canonical line, ask the Hub for the repo's latest commit, then replace the old
commit SHA (full, and its 8-character short form) and, where the asset has a weights file, the old sha256 (full, and the `abcd1234...ef0123`
form) with the new ones in every git-tracked text file. Afterwards `git grep` must find none of the old values outside the history folders
(`runs/`, `runs-local/`), or the script exits 1. The values come from the Hub's own metadata, never typed in.
Assets with auto=False (the writer base, the embedder) are reported but never changed: moving them invalidates the trained adapter or the
knowledge-base vectors, so that is a decision, not a refresh.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HISTORY = ("/runs/", "/runs-local/")  # records of finished runs: they keep the values they were produced with
SHA = "[0-9a-f]{40}"
# (name, hub repo, type, file holding the pin, regex whose group 1 is the pin, weights file whose sha256 is also pinned, auto)
ASSETS = [
    ("router", "antoniop-dev/laya-ft-multilingual-a", "model", "mlops/serve_router.py", rf'^REV = "({SHA})"', "model.safetensors", True),
    ("writer-adapter", "aexomir/qwen-3.5-4b-lora-b", "model", "mlops/serve_modal.py", rf'^ADAPTER_REV = "({SHA})"', "adapter_model.safetensors", True),
    ("writer-base", "unsloth/Qwen3.5-4B", "model", "mlops/serve_modal.py", rf'^BASE_REV = "({SHA})"', None, False),
    ("embedder", "BAAI/bge-m3", "model", "rag/config.py", rf'"revision": "({SHA})"', None, False),
    ("data-kb", "aexomir/navisio-kb", "dataset", ".env.example", rf"^DATA_KB_REV=({SHA})", None, True),
    ("data-router", "aexomir/navisio-router-data", "dataset", ".env.example", rf"^DATA_ROUTER_REV=({SHA})", None, True),
    ("data-writer", "aexomir/navisio-writer-data", "dataset", ".env.example", rf"^DATA_WRITER_REV=({SHA})", None, True),
    ("data-golden", "aexomir/navisio-golden-eval", "dataset", ".env.example", rf"^DATA_GOLDEN_REV=({SHA})", None, True),
]


def read_pin(root: Path, file: str, rx: str) -> str:
    found = re.findall(rx, (root / file).read_text(), re.M)
    if len(found) != 1:  # none = the pin moved, several = ambiguous: either way do not guess
        sys.exit(f"{file}: expected exactly one match of {rx}, found {len(found)}")
    return found[0]


def short_sha256(s: str) -> str:
    return f"{s[:8]}...{s[-6:]}"


def variants(old: str, new: str, kind: str) -> list[tuple[str, str]]:
    """Every spelling of one value that this repo uses, as (old, new) pairs."""
    if kind == "sha256":
        return [(old, new), (short_sha256(old), short_sha256(new))]
    return [(old, new), (old[:8], new[:8])]


def text_files(root: Path):
    for name in subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout.splitlines():
        if not any(h in "/" + name for h in HISTORY):
            try:
                yield name, (root / name).read_text()
            except (UnicodeDecodeError, FileNotFoundError):
                continue  # binary file, or listed but deleted in the working tree


def replace_everywhere(root: Path, pairs: list[tuple[str, str]]) -> dict[str, int]:
    """Apply every (old, new) to every tracked text file. A hex value only matches when it is not part of a longer hex run."""
    changed = {}
    for name, text in text_files(root):
        out, n = text, 0
        for old, new in pairs:
            out, k = re.subn(rf"(?<![0-9a-f]){re.escape(old)}(?![0-9a-f])", new, out)
            n += k
        if n:
            (root / name).write_text(out)
            changed[name] = n
    return changed


def leftovers(root: Path, olds: list[str]) -> list[str]:
    return sorted({name for name, text in text_files(root) for old in olds if re.search(rf"(?<![0-9a-f]){re.escape(old)}(?![0-9a-f])", text)})


def main() -> None:
    write = "--write" in sys.argv[1:]
    sys.path.insert(0, str(ROOT / "mlops"))
    import transfer_data as data  # noqa: E402
    from huggingface_hub import HfApi  # noqa: E402

    data.load_env()  # HF_TOKEN for the private repos; in CI it is already in the environment
    api = HfApi()
    rows, pairs, olds, latest = [], [], [], {}
    for name, repo, kind, file, rx, weights, auto in ASSETS:
        old = read_pin(ROOT, file, rx)
        info = getattr(api, f"{kind}_info")
        new = latest[name] = info(repo).sha
        state = "up to date" if old == new else ("UPDATE" if auto else "NEWER, not updated (manual)")
        rows.append((name, repo, old[:8], new[:8], state))
        if old == new or not auto:
            continue
        pairs += variants(old, new, "sha")
        olds.append(old)
        if weights:  # the Hub reports each LFS file's sha256 at a given commit: no download needed
            def digest(rev):
                hit = [s.lfs.sha256 for s in info(repo, revision=rev, files_metadata=True).siblings if s.rfilename == weights and s.lfs]
                return hit[0] if hit else sys.exit(f"{name}: {weights} is not an LFS file at {repo}@{rev[:8]}: cannot read its sha256")
            o256, n256 = digest(old), digest(new)
            if o256 != n256:
                pairs += variants(o256, n256, "sha256")
                olds.append(o256)
    print("| asset | repo | pinned | latest | state |\n|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(r) + " |")
    if not pairs or not write:
        print("\nnothing changed" if not write else "\nnothing to update")
        return
    changed = replace_everywhere(ROOT, pairs)
    print("\nrewritten:\n" + "\n".join(f"- {f}: {n} replacement(s)" for f, n in sorted(changed.items())))
    left = leftovers(ROOT, olds + [o[:8] for o in olds if len(o) == 40])
    if left:
        sys.exit(f"old values still present in: {left}")
    for name, _, _, file, rx, _, auto in ASSETS:  # every auto pin now reads as the latest commit
        if auto and (pin := read_pin(ROOT, file, rx)) != latest[name]:
            sys.exit(f"{name}: {file} holds {pin}, not the latest commit {latest[name]}")
    print("verified: no old value left in tracked files, every auto pin is at the latest commit")


if __name__ == "__main__":
    main()
