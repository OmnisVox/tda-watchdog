# Topological Watchdog for LLM Inference
## TDA-Based State Monitoring, Kill Switch & Steering for Local Llama

### What This Does

Hooks into a local Llama model's forward pass, extracts hidden-state activations
at every layer, runs persistent homology (TDA) on those activation point clouds
in real-time, and uses the topological signature to:

1. **Monitor** — Dashboard showing Betti numbers, persistence diagrams, 
   topological drift over time
2. **Kill Switch** — If homology signature enters a known-bad basin 
   (fragmentation, collapse), block output before user sees it
3. **Steer** — Instead of just killing, roll back to last known-good 
   topological snapshot and perturb context to escape local minima
4. **Compare** — Vanilla Llama vs Khronos-governed inference topological 
   signatures side by side

### Hardware Requirements

- GPU: NVIDIA RTX 3060 12GB (CUDA)
- RAM: 32GB
- CPU: Ryzen 5600X or equivalent
- Storage: ~10GB for model + deps
- OS: Windows 11

### Quick Start

```bash
# 1. Create and activate virtual environment
python -m venv venv
venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Install llama-cpp-python with CUDA support
pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu121

# 4. Download model (run once)
python download_model.py

# 5. Run the experiment
python main.py

# 6. Launch dashboard (separate terminal)
cd dashboard
npm install
npm run dev
```

### Project Structure

```
tda-experiment/
├── README.md
├── requirements.txt
├── download_model.py          # One-time model download
├── main.py                    # Entry point / experiment runner
├── config.py                  # All configuration in one place
│
├── core/
│   ├── __init__.py
│   ├── activation_extractor.py  # Hooks into Llama forward pass
│   ├── tda_engine.py            # Persistent homology computation
│   ├── topology_monitor.py      # Real-time monitoring + snapshots
│   ├── kill_switch.py           # Safety gate + rollback logic
│   └── steering.py              # Context perturbation to escape minima
│
├── khronos/
│   ├── __init__.py
│   └── governor_bridge.py       # Bridge to Spectral Governor V6
│
├── experiment/
│   ├── __init__.py
│   ├── vanilla_runner.py        # Baseline Llama inference
│   ├── governed_runner.py       # Khronos-governed inference
│   └── comparator.py            # Side-by-side topological comparison
│
├── api/
│   ├── __init__.py
│   └── server.py                # FastAPI server for dashboard
│
├── dashboard/                   # React dashboard (separate)
│   └── (built separately)
│
├── snapshots/                   # Topological state snapshots
├── logs/                        # Experiment logs
└── models/                      # Downloaded GGUF models
```
