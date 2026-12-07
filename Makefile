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

# What is real and what is stubbed (docs/running-locally.md). Choose per block, or start from a PRESET and override single blocks:
#   make dev ROUTER=laya|modal|stub  EMBEDDER=modal|bge|fake  WRITER=modal|stub  SAFETY=stub|local|prompt_guard_2
#   make dev PRESET=hosted   router, embedder and writer on Modal, safety guard in this process
#   make dev PRESET=offline  router, embedder and safety guard in this process, stub writer (no credentials, no network after the downloads)
#   make dev PRESET=ui       stub router, writer and safety (embedder as in .env)
# Unset blocks keep what .env or the defaults say. `make stack` prints the result and what each choice needs.
ifneq ($(PRESET),)
$(if $(filter hosted offline ui,$(PRESET)),,$(error PRESET must be hosted, offline or ui))
endif
ifeq ($(PRESET),hosted)
ROUTER ?= modal
EMBEDDER ?= modal
WRITER ?= modal
SAFETY ?= local
endif
ifeq ($(PRESET),offline)
ROUTER ?= laya
EMBEDDER ?= bge
WRITER ?= stub
SAFETY ?= local
endif
ifeq ($(PRESET),ui)
ROUTER ?= stub
WRITER ?= stub
SAFETY ?= stub
endif
ifneq ($(ROUTER),)
$(if $(filter laya modal stub,$(ROUTER)),,$(error ROUTER must be laya, modal or stub))
export ORCH_BACKEND := $(ROUTER)
endif
ifneq ($(EMBEDDER),)
$(if $(filter modal bge fake,$(EMBEDDER)),,$(error EMBEDDER must be modal, bge or fake))
export RAG_EMBEDDER := $(EMBEDDER)
endif
ifneq ($(WRITER),)
$(if $(filter modal stub,$(WRITER)),,$(error WRITER must be modal or stub))
export LIGHTWEIGHT_BACKEND := $(WRITER)
endif
ifneq ($(SAFETY),)
SAFETY_KIND := $(if $(filter local,$(SAFETY)),horizon_small,$(SAFETY))
$(if $(filter stub horizon_small prompt_guard_2,$(SAFETY_KIND)),,$(error SAFETY must be stub, local (horizon_small) or prompt_guard_2))
export SAFETY_SCORER := $(SAFETY_KIND)
ifneq ($(SAFETY_KIND),stub)
export SAFETY_TIMEOUT_MS ?= 2000  # CPU: the guard takes 20-350 ms per request; the committed 300 ms is for a GPU
endif
endif

.PHONY: help stack safety-model setup kb data data-push update-check update e2e backend-check ui-check dev stub backend backend-stub frontend model install test check-kb

help:
	@echo "make setup         one-off: .venv + pinned Python deps (requirements-lock.txt) + npm ci"
	@echo "make kb            one-off: build the knowledge base (downloads bge-m3, about 2.5 min)"
	@echo "make data          fetch the datasets and the built knowledge base from Hugging Face (pinned in .env)"
	@echo "make data-push     upload them to Hugging Face and pin the new revisions in .env (needs a write token)"
	@echo "make update-check   report which pinned Hugging Face assets have a newer revision"
	@echo "make update         same, and rewrite every reference to the latest revision (the GitHub workflow update-assets does this)"
	@echo "make e2e Q=\"...\"   one question through the whole hosted flow; prints answer, citations and the link of each hosted part"
	@echo "make backend-check Q=\"...\"   one question through the backend hosted on Modal (BACKEND_URL, NAVISIO_API_KEY in .env)"
	@echo "make ui-check Q=\"...\"        one question through the UI hosted on Modal; also checks the key is not in the page (UI_URL in .env)"
	@echo "make dev           backend + UI, Ctrl-C stops both. Choose what is real or stubbed: ROUTER= EMBEDDER= WRITER= SAFETY= or PRESET=hosted|offline|ui (see below)"
	@echo "make stub          same, with the stub router (no model needed)"
	@echo "make stack         print which blocks are real or stubbed, where they run and what is missing (also printed by dev / backend)"
	@echo "make safety-model  one-off: download the safety guard (about 560 MB) and the Qwen tokenizer, for SAFETY=local"
	@echo "make backend       only the API on :8000   (backend-stub: stub router); tau tuner at /tuner"
	@echo "make frontend      only the UI on :3000 (builds first)"
	@echo "make model         one-off: copy (or download from Hugging Face) the router checkpoint to $(MODEL)"
	@echo "make install       npm ci for the UI"
	@echo "make test          Python tests + UI tests"
	@echo "Examples: make dev PRESET=hosted | make dev PRESET=offline WRITER=modal | make dev ROUTER=stub SAFETY=local"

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

# One question through the backend hosted on Modal (mlops/serve_backend.py), with the key, as the UI asks it: make backend-check Q="..."
backend-check:
	@test -n "$(Q)" || { echo 'usage: make backend-check Q="your question"'; exit 1; }
	$(PY) mlops/backend_check.py "$(Q)"

# The same through the UI hosted on Modal (mlops/serve_ui.py), as the browser asks it: make ui-check Q="..."
ui-check:
	@test -n "$(Q)" || { echo 'usage: make ui-check Q="your question"'; exit 1; }
	$(PY) mlops/ui_check.py "$(Q)"

# Real router + real knowledge base + UI. Stops early if the weights are missing (make model) or the KB is (make kb).
dev:
	@$(MAKE) --no-print-directory stack
	@$(MAKE) check-kb
	@$(MAKE) -j2 backend frontend STACK_CHECKED=1

# Which blocks are real or stubbed with the current choices (ROUTER=, EMBEDDER=, WRITER=, SAFETY=, PRESET=, .env); fails when a chosen backend lacks its URL, key or weights.
stack:
	@ORCH_MODEL_DIR="$(MODEL)" $(PY) mlops/stack.py status

# One-off: the safety guard (Horizon-Labs/prompt-injection-guard-small, 560 MB) and the Qwen tokenizer into the Hugging Face cache, for SAFETY=local.
safety-model:
	$(PY) mlops/stack.py fetch-safety

# Same as dev, but the router is a stub (no weights needed): good for UI work and a first look.
stub:
	@$(MAKE) ROUTER=stub dev

# API only, on :8000. NAVISIO_TUNER=1 also serves the tau tuning page at /tuner (dev only). ORCH_MODEL_DIR = router weights folder.
backend: check-kb
	@test -n "$(STACK_CHECKED)" || $(MAKE) --no-print-directory stack
	NAVISIO_API_KEY= NAVISIO_TUNER=1 ORCH_MODEL_DIR="$(MODEL)" $(PY) -m uvicorn api.app:app --port 8000  # the key is for the Modal deployment

backend-stub:
	@$(MAKE) ROUTER=stub backend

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
