"""
Quick sanity check for the HuggingFace extractor path.
Run before committing to a full experiment:

    python check_hf.py

Verifies:
  - torch + CUDA visible
  - transformers / bitsandbytes importable
  - Model downloads / loads (4-bit)
  - A single short prompt extracts per-layer activations
  - Layer vectors are genuinely distinct (not all identical)
"""
import sys
import numpy as np


def check_torch():
    print("[1/5] Checking torch + CUDA...")
    try:
        import torch
        print(f"      torch {torch.__version__}")
        if torch.cuda.is_available():
            name = torch.cuda.get_device_name(0)
            vram = torch.cuda.get_device_properties(0).total_memory / 1024**3
            print(f"      CUDA OK: {name} ({vram:.1f} GB)")
            return True
        else:
            print("      WARNING: CUDA not available — HF extractor will run on CPU (slow!)")
            return False
    except ImportError:
        print("      ERROR: torch not installed")
        print("      pip install torch --index-url https://download.pytorch.org/whl/cu124")
        return False


def check_deps():
    print("[2/5] Checking transformers + bitsandbytes...")
    ok = True
    for pkg in ("transformers", "bitsandbytes", "accelerate"):
        try:
            mod = __import__(pkg)
            ver = getattr(mod, "__version__", "?")
            print(f"      {pkg} {ver} OK")
        except ImportError:
            print(f"      ERROR: {pkg} not installed")
            ok = False
    return ok


def check_model_load():
    print("[3/5] Loading model (4-bit)...")
    from config import HF_MODEL_ID, HF_LOAD_IN_4BIT
    try:
        from core.hf_extractor import HFActivationExtractor
        extractor = HFActivationExtractor()
        extractor.load_model()
        print(f"      Model loaded: {extractor._n_layers} layers, "
              f"hidden_dim={extractor._hidden_dim}")
        return extractor
    except Exception as e:
        print(f"      ERROR: {e}")
        return None


def check_extraction(extractor):
    print("[4/5] Running short extraction...")
    try:
        result = extractor.generate_with_extraction(
            prompt="What is 2 + 2?",
            max_tokens=20,
            temperature=0.0,
        )
        print(f"      Generated: '{result['text'].strip()[:60]}'")
        print(f"      Tokens: {len(result['tokens'])}, "
              f"Snapshots: {result['n_extracted']}, "
              f"Time: {result['duration']:.2f}s")
        return True
    except Exception as e:
        print(f"      ERROR: {e}")
        import traceback; traceback.print_exc()
        return False


def check_layer_distinctness(extractor):
    print("[5/5] Verifying per-layer vectors are distinct...")
    clouds = extractor.get_reduced_clouds()
    if not clouds:
        print("      ERROR: No activation clouds produced")
        return False

    from config import EXTRACT_LAYERS
    layer_keys = sorted(clouds.keys())
    print(f"      Layers with data: {layer_keys}")

    # Compare first two layers
    if len(layer_keys) >= 2:
        a = clouds[layer_keys[0]]
        b = clouds[layer_keys[1]]
        # Mean cosine similarity between corresponding token vectors
        sims = []
        n = min(a.shape[0], b.shape[0])
        for i in range(n):
            va, vb = a[i], b[i]
            na, nb = np.linalg.norm(va), np.linalg.norm(vb)
            if na > 1e-10 and nb > 1e-10:
                sims.append(float(np.dot(va, vb) / (na * nb)))
        mean_sim = np.mean(sims) if sims else 1.0
        print(f"      Layer {layer_keys[0]} vs Layer {layer_keys[1]}: "
              f"mean cosine similarity = {mean_sim:.4f}")

        if abs(mean_sim) > 0.999:
            print("      WARNING: Layers are nearly identical — "
                  "still using final-layer embeddings?")
            return False
        else:
            print("      PASS: Layers are genuinely distinct")
            return True
    else:
        print(f"      Only one layer available, can't compare")
        return True


def main():
    print("=" * 55)
    print("HF EXTRACTOR SANITY CHECK")
    print("=" * 55)

    cuda_ok = check_torch()
    deps_ok = check_deps()

    if not deps_ok:
        print("\n[ABORT] Missing dependencies — install them first")
        sys.exit(1)

    extractor = check_model_load()
    if extractor is None:
        print("\n[ABORT] Model failed to load")
        sys.exit(1)

    extract_ok = check_extraction(extractor)
    if not extract_ok:
        print("\n[ABORT] Extraction failed")
        sys.exit(1)

    distinct_ok = check_layer_distinctness(extractor)

    print("\n" + "=" * 55)
    if cuda_ok and deps_ok and extract_ok and distinct_ok:
        print("ALL CHECKS PASSED")
        print("Set USE_HF_EXTRACTOR = True in config.py to enable.")
    else:
        print("SOME CHECKS FAILED — review output above")
    print("=" * 55)


if __name__ == "__main__":
    main()
