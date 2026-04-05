"""
One-time model download script.
Downloads Llama 3 8B Instruct GGUF (Q4_K_M quantization) from HuggingFace.
"""
from huggingface_hub import hf_hub_download
from config import MODEL_REPO, MODEL_FILE, MODEL_DIR, MODEL_PATH


def download_model():
    if MODEL_PATH.exists():
        size_gb = MODEL_PATH.stat().st_size / (1024**3)
        print(f"[OK] Model already exists: {MODEL_PATH} ({size_gb:.1f} GB)")
        return

    print(f"[DOWNLOAD] Fetching {MODEL_FILE} from {MODEL_REPO}...")
    print(f"[DOWNLOAD] This is ~4.5 GB, may take a while on first run.")

    path = hf_hub_download(
        repo_id=MODEL_REPO,
        filename=MODEL_FILE,
        local_dir=str(MODEL_DIR),
        local_dir_use_symlinks=False,
    )

    print(f"[OK] Model downloaded to: {path}")


if __name__ == "__main__":
    download_model()
