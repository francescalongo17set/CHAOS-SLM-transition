# Local dev shortcuts. `make help` lists them.
VENV    := .venv
PY      := $(VENV)/bin/python
MODEL   ?= $(HOME)/navisio-models/laya-ft-multilingual-a
CKPT    := orchestrator/fine-tuning/runs/laya/laya-ft-multilingual-a/checkpoint
HF_REPO ?= antoniop-dev/laya-ft-multilingual-a
HF_REV  ?= e144dc592b3cffc653104599ae452eb59aeaf2d3
export PYTHONPATH := .:orchestrator/src

.PHONY: help dev stub backend backend-stub frontend model install test

help:
	@echo "make dev           backend (real router) + UI, Ctrl-C stops both"
	@echo "make stub          same, but with the stub router (no model needed)"
	@echo "make backend       only the API on :8000   (backend-stub: stub router); tau tuner at /tuner"
	@echo "make frontend      only the UI on :3000 (builds first)"
	@echo "make model         one-off: copy (or download from Hugging Face) the router checkpoint to $(MODEL)"
	@echo "make install       npm ci for the UI"
	@echo "make test          Python tests + UI tests"

dev:
	@test -f "$(MODEL)/model.safetensors" || { echo "Router weights missing: run 'make model' (or use 'make stub')"; exit 1; }
	@$(MAKE) -j2 backend frontend

stub:
	@$(MAKE) -j2 backend-stub frontend

backend:
	NAVISIO_TUNER=1 ORCH_MODEL_DIR="$(MODEL)" $(PY) -m uvicorn api.app:app --port 8000

backend-stub:
	NAVISIO_TUNER=1 ORCH_BACKEND=stub $(PY) -m uvicorn api.app:app --port 8000

frontend:
	@test -d ui/navisio-policy-desk/node_modules || $(MAKE) install
	@echo "Open http://localhost:3000"
	cd ui/navisio-policy-desk && npm run build && NAVISIO_API_BASE=http://localhost:8000 NAVISIO_SESSION_COOKIE=dev NAVISIO_DEV_LOGIN=1 npm start

model:
	@if [ -f "$(CKPT)/model.safetensors" ]; then \
		mkdir -p "$(MODEL)" && \
		cp -r "$(CKPT)/encoder" "$(CKPT)/tokenizer" "$(CKPT)/rl_agent_config.json" "$(MODEL)/" && \
		ln -sf "$(CURDIR)/$(CKPT)/model.safetensors" "$(MODEL)/model.safetensors"; \
	else \
		echo "No local checkpoint: downloading $(HF_REPO)@$(HF_REV) from Hugging Face"; \
		$(PY) orchestrator/scripts/fetch_model.py "$(HF_REPO)" "$(MODEL)" "$(HF_REV)"; \
	fi

install:
	cd ui/navisio-policy-desk && npm ci

test:
	$(PY) -m pytest -q api
	cd ui/navisio-policy-desk && npm test
