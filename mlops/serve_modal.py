"""Hosts the Lightweight answer writer on Modal: vLLM serving the base Qwen3.5-4B plus our LoRA adapter.

Deploy (from the repo root; the env var is needed because Modal dropped the old image builder):
    MODAL_IMAGE_BUILDER_VERSION=2025.06 .venv/bin/modal deploy mlops/serve_modal.py

Clients speak the OpenAI chat API at <url>/v1 with `Authorization: Bearer <VLLM_API_KEY>` and model="lightweight-writer".
Secrets on Modal: `huggingface` (HF_TOKEN, reads the private adapter repo) and `navisio-vllm-key` (VLLM_API_KEY).
Adapter and base are pinned to a revision; to roll out a new adapter, change ADAPTER_REV (run.json holds its sha256).
"""
import os
import subprocess

import modal

MINUTES = 60
PORT = 8000
GPU = "L4"  # 24 GB: 4B weights in 16 bit (about 9 GB) + KV cache for 4096 tokens

BASE = "unsloth/Qwen3.5-4B"  # the base named in the adapter's adapter_config.json
BASE_REV = "3764fa359b9082ea5a1e4a5e3ac3aaf6e9671636"
ADAPTER = "aexomir/qwen-3.5-4b-lora-b"  # private; adapter_model.safetensors sha256 2115c16d...8138f1 (run.json)
ADAPTER_REV = "b8e6615e4e0918d6ca67009fcc5ab5af9176a72c"
ADAPTER_NAME = "lightweight-writer"  # the `model` clients send to get base + adapter
ADAPTER_DIR = "/tmp/adapter"

image = (
    modal.Image.from_registry("nvidia/cuda:12.9.0-devel-ubuntu22.04", add_python="3.12")
    .entrypoint([])
    .uv_pip_install("vllm==0.34.0")
    .env({"HF_XET_HIGH_PERFORMANCE": "1"})
)
app = modal.App("navisio-lightweight-writer", image=image)
hf_cache = modal.Volume.from_name("huggingface-cache", create_if_missing=True)
vllm_cache = modal.Volume.from_name("vllm-cache", create_if_missing=True)


@app.cls(
    gpu=GPU,
    secrets=[modal.Secret.from_name("huggingface"), modal.Secret.from_name("navisio-vllm-key")],
    volumes={"/root/.cache/huggingface": hf_cache, "/root/.cache/vllm": vllm_cache},
    scaledown_window=5 * MINUTES,  # idle time before the GPU is released; shorter = cheaper, slower first call
    startup_timeout=10 * MINUTES,
    max_containers=1,  # the backend answers one request at a time anyway; this caps the cost
)
@modal.concurrent(max_inputs=8)
class Writer:
    @modal.enter()
    def start(self):
        from huggingface_hub import snapshot_download

        snapshot_download(ADAPTER, revision=ADAPTER_REV, local_dir=ADAPTER_DIR, token=os.environ["HF_TOKEN"],
                          allow_patterns=["adapter_config.json", "adapter_model.safetensors"])
        cmd = [
            "vllm", "serve", BASE, "--revision", BASE_REV, "--served-model-name", BASE,
            "--host", "0.0.0.0", "--port", str(PORT),
            "--max-model-len", "4096",  # the context the adapter was trained and evaluated with
            "--enable-lora", "--lora-modules", f"{ADAPTER_NAME}={ADAPTER_DIR}",
            "--default-chat-template-kwargs", '{"enable_thinking": false}',  # evaluation ran with thinking off
        ]  # the API key comes from VLLM_API_KEY in the secret
        self.proc = subprocess.Popen(cmd)

    @modal.web_server(port=PORT, startup_timeout=10 * MINUTES)
    def serve(self):
        pass  # vLLM is already listening on PORT

    @modal.exit()
    def stop(self):
        self.proc.terminate()
