"""Download the router checkpoint from the Hugging Face Hub and verify its sha256.

Usage: python orchestrator/scripts/fetch_model.py REPO_ID DEST [REVISION]
"""
import sys
from pathlib import Path

from huggingface_hub import snapshot_download

from orch.model import WEIGHTS_SHA256, _sha256


def main(repo: str, dest: str, revision: str = "main") -> None:
    dest_dir = Path(dest)
    snapshot_download(repo, revision=revision, local_dir=dest_dir)
    weights = dest_dir / "model.safetensors"
    if not weights.is_file():
        sys.exit(f"{repo}@{revision} has no model.safetensors")
    if _sha256(weights) != WEIGHTS_SHA256:
        sys.exit(f"sha256 mismatch for {weights}: not laya-ft-multilingual-a")
    print(f"Router weights ready in {dest_dir} (sha256 ok)")


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    main(*sys.argv[1:])
