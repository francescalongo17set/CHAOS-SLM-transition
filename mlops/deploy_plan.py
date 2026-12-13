"""Which Modal apps a merge into main redeploys (deploy.yml):  python mlops/deploy_plan.py BEFORE AFTER

An app is redeployed only when a file it is built from changes: the add_local_* lines of its serve_*.py. Tests are in no image.
.env.example counts only for the backend, and only its DATA_KB_* lines (the knowledge base baked into the backend image);
its other pins are training and evaluation data, which no app uses.
Prints one `app=true|false` line per app, the format of $GITHUB_OUTPUT.
"""
import fnmatch
import subprocess
import sys

BUILT_FROM = {  # `*` also matches across folders
    "router": ["mlops/serve_router.py", "orchestrator/src/orch/*"],
    "embedder": ["mlops/serve_embedder.py", "rag/config.py", "rag/embedding/*"],
    "writer": ["mlops/serve_modal.py"],
    "backend": ["mlops/serve_backend.py", "mlops/stack.py", "mlops/transfer_data.py",
                "api/*", "pipeline/*", "rag/*", "safety/*", "contracts/*", "quick_reply/*", "clarification/*", "agentic/*",
                "verification/*", "lightweight/__init__.py", "lightweight/src/*", "lightweight/fine-tuning/common/prompt.py",
                "orchestrator/src/orch/*", "data-generation/data/final_v2/calibration/calibration_set.csv"],
    "ui": ["mlops/serve_ui.py", "mlops/transfer_data.py", "ui/navisio-policy-desk/*"],
}


def is_test(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return "/tests/" in "/" + path or name.startswith("test_") or ".test." in name


def plan(changed: list[str], env_example_diff: str) -> dict[str, bool]:
    files = [f for f in changed if not is_test(f)]
    out = {app: any(fnmatch.fnmatch(f, p) for f in files for p in patterns) for app, patterns in BUILT_FROM.items()}
    kb_pin_moved = any(line[1:].startswith("DATA_KB_") for line in env_example_diff.splitlines() if line[:1] in "+-" and line[:3] not in ("+++", "---"))
    out["backend"] = out["backend"] or kb_pin_moved
    return out


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    before, after = sys.argv[1:]
    changed = git("diff", "--name-only", before, after).splitlines()
    for app, deploy in plan(changed, git("diff", before, after, "--", ".env.example")).items():
        print(f"{app}={str(deploy).lower()}")
