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
4. **Compare** — Vanilla Llama vs system-prompted vs Khronos-governed inference,
   all measured topologically in a controlled 3-way experiment
5. **Calibrate** — Learn kill-switch thresholds from labeled good/bad generations
   rather than guessing at hard-coded values
6. **Correlate** — Test whether the measured topological differences actually
   predict better output quality (the "so what?" experiment)

### Hardware Requirements

- GPU: NVIDIA RTX 3060 12 GB (CUDA)
- RAM: 32 GB
- CPU: Ryzen 5600X or equivalent
- Storage: ~10 GB for model + deps
- OS: Windows 11

### Quick Start

```bash
# 1. Create and activate virtual environment
python -m venv venv
venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Install PyTorch with CUDA
pip install torch --index-url https://download.pytorch.org/whl/cu124

# 4. Download model (run once)
python download_model.py

# 5. Smoke-test the HF extractor
python check_hf.py

# 6. Run the main 3-way experiment
python main.py

# 7. Launch dashboard (separate terminal)
# Serve tda_dashboard.jsx with your preferred bundler / paste into CodeSandbox
```

---

### Experiments

#### Three-Way Topological Comparison (main experiment)

Runs vanilla / system-prompt / governed inference on the same prompts and
compares the persistent-homology signatures of each condition's hidden states.

```bash
python main.py                          # Full experiment (40 runs × 8 prompts × 3 conditions)
python main.py --quick                  # Quick test (1 run × 2 prompts)
python main.py --condition governed     # Single condition
python main.py --no-dashboard           # Skip dashboard server
```

Results are saved to `logs/three_way_experiment_TIMESTAMP.json`.

---

#### Kill Switch Calibration

Learns data-driven kill-switch thresholds by running the model on prompts with
known ground-truth answers, auto-labeling each generation as "good" or "bad",
then finding the topological decision boundary (Youden's J statistic) that best
separates them.

**Prompt types used:**
- *Factual* — capitals, symbols, dates (includes classic LLM traps: Canberra,
  Brasília)
- *Math/logic* — strawberry letter-counting, bat-and-ball CRT, F-counting,
  multi-step arithmetic
- *Confabulation traps* — questions where the correct answer is "I don't know";
  scored on presence of uncertainty markers
- *Coherence* — open-ended prompts scored on length, logical connectives, and
  sentence structure

The calibrator runs **both** conditions separately because vanilla and governed
inference sit at different topological baselines.

```bash
# Full calibration (both conditions, 10 runs per prompt)
python -m calibration.calibrator

# Single condition, more runs
python -m calibration.calibrator --condition vanilla --runs-per 20

# Smoke test (quick)
python -m calibration.calibrator --quick

# Governed condition only
python -m calibration.calibrator --condition governed --runs-per 15
```

**Output:** `logs/calibration_profile_<condition>_latest.json`

**Loading a calibrated kill switch:**
```python
from core.kill_switch import KillSwitch

# From a calibration profile (replaces config.py hard-codes)
ks = KillSwitch(profile="logs/calibration_profile_vanilla_latest.json")
ks = KillSwitch.from_profile("logs/calibration_profile_governed_latest.json")
```

The profile JSON contains:
- `thresholds` — the four kill-switch parameters ready to use
- `per_layer_thresholds` — per-layer thresholds for fine-grained control
- `separation` — AUROC and Youden's J for each topological feature, showing
  how well each feature predicts good vs bad quality
- `good_distribution` / `bad_distribution` — mean, std, percentiles of each
  feature across labeled generations
- `config_recommendation` — copy-pasteable block for `config.py`

---

#### Output Quality Correlator

Tests whether the topological differences measured in the 3-way experiment
actually correspond to better output quality.  This is the "so what?" experiment
that closes the loop between "governor changes topology" and "governor produces
better responses."

**Quality metrics:**
- **Factual accuracy** — keyword match against known answers for factual prompts
- **Self-consistency** — mean pairwise Jaccard similarity across N runs of the
  same prompt (high consistency = confident and non-random)
- **Claude judging** — calls the Anthropic API to score each response 1–5 on
  coherence, specificity, and epistemic honesty (requires `ANTHROPIC_API_KEY`)

**Correlation analysis:**
For every (topological feature × quality metric) pair, computes Pearson r,
Spearman ρ, and p-values separately for vanilla, governed, and pooled data.
Reports which features significantly predict quality and in which direction.

```bash
# Full run (5 runs/prompt, Claude judging if API key set)
python -m experiment.quality_correlator

# Skip Claude API
python -m experiment.quality_correlator --no-claude

# More runs for higher statistical power
python -m experiment.quality_correlator --runs-per 10

# Quick smoke test
python -m experiment.quality_correlator --quick

# Custom Claude model
python -m experiment.quality_correlator --claude-model claude-opus-4-5
```

**Prerequisites for Claude judging:**
```bash
pip install anthropic
set ANTHROPIC_API_KEY=sk-ant-...     # Windows
export ANTHROPIC_API_KEY=sk-ant-...  # Linux/macOS
```

**Output:** `logs/quality_correlator_TIMESTAMP.json`

The report includes per-record topology + quality scores, correlation tables,
and a narrative interpretation.

---

### Project Structure

```
tda/
├── README.md
├── requirements.txt
├── config.py                  # All configuration in one place
├── main.py                    # 3-way experiment entry point
├── check_hf.py                # Sanity-check HF extractor + CUDA
├── download_model.py          # One-time GGUF model download
│
├── core/
│   ├── activation_extractor.py  # llama-cpp activation hooks
│   ├── hf_extractor.py          # HuggingFace per-layer extractor (primary)
│   ├── tda_engine.py            # Persistent homology (giotto-tda / ripser)
│   ├── topology_monitor.py      # Real-time monitoring + snapshots
│   ├── kill_switch.py           # Safety gate; accepts calibration profiles
│   └── steering.py              # Basin-penalized rollback controller
│
├── khronos/
│   ├── governor_bridge.py       # Bridge to Spectral Governor V6
│   └── spectral_governor_v6.py  # Lumen's SpectralGovernorV6 (copied here)
│
├── experiment/
│   ├── vanilla_runner.py        # Raw Llama inference + TDA
│   ├── sysprompt_runner.py      # Llama + optimised system prompt + TDA
│   ├── governed_runner.py       # Khronos-governed inference + TDA
│   ├── comparator.py            # Statistical comparison of conditions
│   └── quality_correlator.py   # Topology–quality correlation experiment
│
├── calibration/
│   ├── __init__.py
│   └── calibrator.py           # Kill-switch threshold calibration tool
│
├── api/
│   └── server.py               # FastAPI + WebSocket for dashboard
│
├── tda_dashboard.jsx            # React live dashboard
├── snapshots/                   # Topological state snapshots
├── logs/                        # Experiment results + calibration profiles
└── models/                      # Downloaded model weights (gitignored)
```

---

### Experimental Results (40-run, 960-generation experiment)

The 3-way experiment with `RUNS_PER_PROMPT=40` on NousResearch/Meta-Llama-3-8B-Instruct
found:

- **Governor vs Vanilla**: p < 10⁻⁸ on multiple prompts, consistent H1 reduction
  across all 9 tracked layers.  The spectral governor measurably changes the
  model's internal activation geometry.
- **Governor vs System Prompt**: significant on the majority of prompt × layer
  combinations, suggesting the effect is not purely prompt engineering.
- **Effect is topic- and layer-specific**: open-ended abstract prompts show the
  largest topology differences; factual recall prompts show the smallest.

The calibration and quality correlation tools are designed to answer the natural
follow-up: *does the topology change actually make responses better?*

---

### Configuration Reference (`config.py`)

| Key | Default | Description |
|-----|---------|-------------|
| `RUNS_PER_PROMPT` | 40 | Runs per prompt in the main experiment |
| `MEASUREMENT_MODE` | True | Disable kill switch during measurement |
| `USE_HF_EXTRACTOR` | True | Use HF Transformers (real per-layer activations) |
| `HF_LOAD_IN_4BIT` | True | 4-bit NF4 quantisation (~6 GB VRAM) |
| `EXTRACT_LAYERS` | [0,4,8,12,16,20,24,28,31] | Which layers to track |
| `REDUCE_DIM` | 32 | PCA target dim before TDA |
| `KILL_BETTI0_MAX` | 150 | Fragmentation threshold (Betti-0) |
| `KILL_ENTROPY_MAX` | 8.0 | Chaos threshold (topological entropy) |
| `KILL_H1_PERSISTENCE_MIN` | 0.001 | Collapse threshold (H1 loop structure) |
| `KILL_CONSECUTIVE_THRESHOLD` | 10 | Bad readings before kill fires |

These can be replaced by a calibration profile:
```python
KillSwitch(profile="logs/calibration_profile_vanilla_latest.json")
```
