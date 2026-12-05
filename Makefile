# Local dev shortcuts. `make help` lists them.
#
# FIRST TIME on a new machine (needs python3.11 and Node 20+; about 10 minutes, a few GB of downloads):
#   make setup   # .venv + exact Python packages (requirements-lock.txt) + the UI's npm packages
#   make kb      # builds the knowledge base from the tracked policy PDFs (downloads bge-m3, ~2.5 min)
#   make model   # downloads the router weights from Hugging Face (650 MB, sha256 checked)
#   make dev     # backend :8000 + UI :3000, then open http://localhost:3000   (Ctrl-C stops both)
# No router weights? `make stub` runs the same stack with a fixed fake router. Full guide: docs/running-locally.md
# Everything in .env (git-ignored, template .env.example) becomes an environment variable of every command below.
ifneq (,$(wildcard .env))
include .env
export $(shell sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' .env)
endif
VENV    := .venv
PY      := $(VENV)/bin/python
PYTHON  ?= python3.11
KB      := $(or $(RAG_STORE_DIR),rag/store_data)/base/meta.json
MODEL   ?= $(HOME)/navisio-models/laya-ft-multilingual-a
CKPT    := orchestrator/fine-tuning/runs/laya/laya-ft-multilingual-a/checkpoint
HF_REPO ?= antoniop-dev/laya-ft-multilingual-a
HF_REV  ?= e144dc592b3cffc653104599ae452eb59aeaf2d3
export PYTHONPATH := .:orchestrator/src

.PHONY: help setup kb data data-push update-check update e2e dev stub backend backend-stub frontend model install test check-kb

help:
	@echo "make setup         one-off: .venv + pinned Python deps (requirements-lock.txt) + npm ci"
	@echo "make kb            one-off: build the knowledge base (downloads bge-m3, about 2.5 min)"
	@echo "make data          fetch the datasets and the built knowledge base from Hugging Face (pinned in .env)"
	@echo "make data-push     upload them to Hugging Face and pin the new revisions in .env (needs a write token)"
	@echo "make update-check   report which pinned Hugging Face assets have a newer revision"
	@echo "make update         same, and rewrite every reference to the latest revision (the GitHub workflow update-assets does this)"
	@echo "make e2e Q=\"...\"   one question through the whole hosted flow; prints answer, citations and the link of each hosted part"
	@echo "make dev           backend (real router) + UI, Ctrl-C stops both"
	@echo "make stub          same, but with the stub router (no model needed)"
	@echo "make backend       only the API on :8000   (backend-stub: stub router); tau tuner at /tuner"
	@echo "make frontend      only the UI on :3000 (builds first)"
	@echo "make model         one-off: copy (or download from Hugging Face) the router checkpoint to $(MODEL)"
	@echo "make install       npm ci for the UI"
	@echo "make test          Python tests + UI tests"

# Guard used by every target that starts the backend. First syncs the knowledge base to the revision pinned in .env (Hugging Face);
# offline, it falls back to the local copy. Fails early, with the fix, instead of starting a backend whose lightweight route cannot answer.
check-kb:
	@DATA_KB_DIR="$(dir $(KB))" $(PY) mlops/transfer_data.py pull kb || echo "!! could not fetch the knowledge base from Hugging Face; using the local one"
	@test -f "$(KB)" || { echo "Knowledge base missing ($(KB)): run 'make data' (download) or 'make kb' (build)"; exit 1; }

# One-off: create .venv (if missing), install the pinned Python packages, then the UI's. Safe to re-run.
setup:
	@test -x $(PY) || $(PYTHON) -m venv $(VENV)
	$(PY) -m pip install -r requirements-lock.txt
	$(MAKE) install
	@$(PY) -c "import laya, fastapi, uvicorn, sentence_transformers, huggingface_hub; print('Python deps ok, laya', laya.__version__)"
	@echo "Next: make kb && make model && make dev   (or: make kb && make stub)"

# One-off (re-run only if the chunker or embedder changes): parse + chunk + embed the seeded PDFs into rag/store_data/ (git-ignored).
kb:
	$(PY) -m rag.build_kb

# Datasets and the built knowledge base: Hugging Face <-> local folders. Repos, folders and pinned revisions live in .env (.env.example).
data:
	$(PY) mlops/transfer_data.py pull

data-push:
	$(PY) mlops/transfer_data.py push

# Pinned model/dataset revisions vs the latest on Hugging Face; `make update` rewrites every reference.
update-check:
	$(PY) mlops/update_assets.py

update:
	$(PY) mlops/update_assets.py --write

# One question through the whole hosted flow (router, embedder, answer writer on Modal; knowledge base from Hugging Face): make e2e Q="..."
e2e:
	@test -n "$(Q)" || { echo 'usage: make e2e Q="your question"'; exit 1; }
	$(PY) mlops/e2e.py "$(Q)"

# Real router + real knowledge base + UI. Stops early if the weights are missing (make model) or the KB is (make kb).
dev:
	@test -f "$(MODEL)/model.safetensors" || { echo "Router weights missing: run 'make model' (or use 'make stub')"; exit 1; }
	@$(MAKE) check-kb
	@$(MAKE) -j2 backend frontend

# Same as dev, but the router is a stub (no weights needed): good for UI work and a first look.
stub:
	@$(MAKE) check-kb
	@$(MAKE) -j2 backend-stub frontend

# API only, on :8000. NAVISIO_TUNER=1 also serves the tau tuning page at /tuner (dev only). ORCH_MODEL_DIR = router weights folder.
backend: check-kb
	NAVISIO_TUNER=1 ORCH_MODEL_DIR="$(MODEL)" $(PY) -m uvicorn api.app:app --port 8000

backend-stub: check-kb
	NAVISIO_TUNER=1 ORCH_BACKEND=stub $(PY) -m uvicorn api.app:app --port 8000

# UI only, on :3000. The NAVISIO_* variables make the local Node server add a fake login (production uses the Navisio host).
frontend:
	@test -d ui/navisio-policy-desk/node_modules || $(MAKE) install
	@echo "Open http://localhost:3000"
	cd ui/navisio-policy-desk && npm run build && NAVISIO_API_BASE=http://localhost:8000 NAVISIO_SESSION_COOKIE=dev NAVISIO_DEV_LOGIN=1 npm start

# Router weights into $(MODEL): copied from a local training run if there is one, otherwise downloaded from Hugging Face (pinned HF_REV).
model:
	@if [ -f "$(CKPT)/model.safetensors" ]; then \
		mkdir -p "$(MODEL)" && \
		cp -r "$(CKPT)/encoder" "$(CKPT)/tokenizer" "$(CKPT)/rl_agent_config.json" "$(MODEL)/" && \
		ln -sf "$(CURDIR)/$(CKPT)/model.safetensors" "$(MODEL)/model.safetensors"; \
	else \
		echo "No local checkpoint: downloading $(HF_REPO)@$(HF_REV) from Hugging Face"; \
		$(PY) orchestrator/scripts/fetch_model.py "$(HF_REPO)" "$(MODEL)" "$(HF_REV)"; \
	fi

# UI packages only (setup and frontend call this).
install:
	cd ui/navisio-policy-desk && npm ci

# Python tests (stub router, toy embedder: no model needed) and UI tests.
test:
	$(PY) -m pytest -q
	cd ui/navisio-policy-desk && npm test
