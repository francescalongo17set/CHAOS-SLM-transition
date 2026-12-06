"""Publish the datasets to the Hugging Face Hub and fetch them back, pinned to a commit.

    python mlops/transfer_data.py push [name ...]   upload the folder to a private dataset repo, write DATA_<NAME>_REV into .env
    python mlops/transfer_data.py pull [name ...]   download the pinned revision into the folder

Every value (repos, folders, revisions, token) comes from .env, see .env.example. No names = all of DATA_NAMES.
"""
import os
import sys
from pathlib import Path

from huggingface_hub import HfApi, snapshot_download

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"


def load_env() -> None:
    """Fill os.environ from .env (real environment variables win). No python-dotenv: this is all we need.
    The *_REV pins in the committed .env.example are the default, so a fresh clone fetches the same revisions."""
    for path, only_pins in ((ENV, False), (ROOT / ".env.example", True)):
        if not path.is_file():
            continue
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            key, value = key.strip(), value.strip().strip("\"'")
            if sep and not key.startswith("#") and (not only_pins or (key.endswith("_REV") and value)):
                os.environ.setdefault(key, value)


def set_env(key: str, value: str) -> None:
    lines = ENV.read_text().splitlines() if ENV.is_file() else []
    new = f"{key}={value}"
    hit = [i for i, line in enumerate(lines) if line.partition("=")[0].strip() == key]
    if hit:
        lines[hit[0]] = new
    else:
        lines.append(new)
    ENV.write_text("\n".join(lines) + "\n")


def need(key: str) -> str:
    value = os.environ.get(key, "")
    if not value:
        sys.exit(f"{key} is not set: add it to .env (see .env.example)")
    return value


def spec(name: str) -> dict:
    k = f"DATA_{name.upper()}_"
    ignore = [g.strip() for g in os.environ.get(k + "IGNORE", "").split(",") if g.strip()]
    return {"repo": need(k + "REPO"), "dir": ROOT / need(k + "DIR"), "ignore": ignore + [".cache/*"], "key": k + "REV"}


def push(name: str) -> None:
    s = spec(name)
    if not s["dir"].is_dir():
        sys.exit(f"{s['dir']} does not exist")
    api = HfApi()
    api.create_repo(s["repo"], repo_type="dataset", private=True, exist_ok=True)
    info = api.upload_folder(repo_id=s["repo"], repo_type="dataset", folder_path=s["dir"], ignore_patterns=s["ignore"])
    set_env(s["key"], info.oid)
    print(f"{name}: {s['dir']} -> {s['repo']}@{info.oid}  ({s['key']} written to .env)")


def pull(name: str) -> None:
    s = spec(name)
    rev = need(s["key"])
    snapshot_download(s["repo"], repo_type="dataset", revision=rev, local_dir=s["dir"], ignore_patterns=s["ignore"])
    print(f"{name}: {s['repo']}@{rev[:8]} -> {s['dir']}")


if __name__ == "__main__":
    load_env()
    if len(sys.argv) < 2 or sys.argv[1] not in ("push", "pull"):
        sys.exit(__doc__)
    names = sys.argv[2:] or need("DATA_NAMES").split(",")
    for n in names:
        (push if sys.argv[1] == "push" else pull)(n.strip())
