# Contributing

## Where your work goes

Find your system in [`docs/pipeline.md`](docs/pipeline.md) and work inside its folder.

## Rules

1. One entry point per system: `run(XIn) -> XOut`.
2. Schemas live only in `contracts/`. Changing one means updating its example in `contracts/examples/` and telling the owners of the systems that use it.
3. Systems never import each other (or `pipeline/`). Only `pipeline/` composes them. A test enforces this. Shared libraries (`rag/`) are the exception: any system may import them, and they import no system.
4. Never commit secrets or model weights.
5. Dependencies: add them to `requirements.txt` (or `rag/` / `api/requirements.txt`) and refresh `requirements-lock.txt` in the same PR.

## How a change goes live

Open a pull request into `main`; never push to `main` directly. The `tests` workflow runs on the pull request; once it is green, merge it, and the `deploy` workflow redeploys on Modal only the apps your change touches, checks them and rolls back one that fails. New models and datasets on Hugging Face arrive as a daily `update-assets` pull request. What stays manual (a new router model's training run, an embedder change, a knowledge base rebuild) is in [`docs/operations.md`](docs/operations.md#cicd-githubworkflows).

## Test and run

From the repository root, set up once (`.venv`, exact pinned packages in `requirements-lock.txt`, UI packages):

```bash
make setup
```

```bash
make test        # or: .venv/bin/python -m pytest -q
```

```bash
python -m pipeline.run "your question"
```

The tests use a stub router and a toy embedder, so they need no model. The slow tests (`pytest -m slow`) load the real router and embedder. To run the backend and the UI (`make kb`, `make model`, `make dev`), see [`docs/running-locally.md`](docs/running-locally.md).

`orchestrator/baselines/` and `orchestrator/fine-tuning/` keep their own environments and tests.
