"""
Configuration for TDA Watchdog Experiment
All tunables in one place.
"""
from pathlib import Path

# ─── Paths ───────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).parent
MODEL_DIR = PROJECT_ROOT / "models"
SNAPSHOT_DIR = PROJECT_ROOT / "snapshots"
LOG_DIR = PROJECT_ROOT / "logs"

# Create dirs on import
for d in [MODEL_DIR, SNAPSHOT_DIR, LOG_DIR]:
    d.mkdir(exist_ok=True)

# ─── Model ───────────────────────────────────────────────────────────
MODEL_REPO = "bartowski/Meta-Llama-3-8B-Instruct-GGUF"
MODEL_FILE = "Meta-Llama-3-8B-Instruct-Q4_K_M.gguf"
MODEL_PATH = MODEL_DIR / MODEL_FILE

# Llama inference params
N_CTX = 4096            # Context window
N_GPU_LAYERS = -1       # -1 = offload ALL layers to GPU
N_THREADS = 6           # CPU threads for non-GPU work
N_BATCH = 512           # Batch size
TEMPERATURE = 0.7
MAX_TOKENS = 256

# ─── Activation Extraction ───────────────────────────────────────────
# Which layers to extract from (0-indexed)
# Llama 3 8B has 32 transformer layers
# We sample a spread: early, mid, late
EXTRACT_LAYERS = [0, 4, 8, 12, 16, 20, 24, 28, 31]

# Max tokens to accumulate activations over before running TDA
ACTIVATION_WINDOW = 64

# Dimensionality reduction before TDA (raw hidden dim is 4096)
REDUCE_DIM = 32         # PCA down to this before homology
USE_UMAP = False        # UMAP is slower but captures nonlinear structure

# ─── TDA Parameters ─────────────────────────────────────────────────
MAX_HOMOLOGY_DIM = 2    # Compute H0, H1, H2
MAX_EDGE_LENGTH = float('inf')  # No cutoff on Vietoris-Rips
PERSISTENCE_THRESHOLD = 0.001   # Ignore features below this persistence

# ─── Topological Monitor ────────────────────────────────────────────
# How often to compute homology (every N tokens)
MONITOR_INTERVAL = 16

# Rolling window of topological states to keep
MONITOR_HISTORY_SIZE = 100

# Snapshot trigger: save state if topology changes by more than this
SNAPSHOT_DRIFT_THRESHOLD = 0.3

# ─── Kill Switch ─────────────────────────────────────────────────────
# Thresholds calibrated to observed baseline topology:
#   b0 ≈ 63  (finite H0 features in 64-token window, REDUCE_DIM=32)
#   entropy ≈ 5.9–6.1
#   h1_max_persistence typically 0.05–0.3
#
# Rule: set limits at ~2× observed mean so the kill switch fires only
# on genuine spikes, not normal LLM activation geometry.

# Betti-0 fragmentation: baseline ≈ 63; flag if it more than doubles
# (extreme fragmentation / confabulation spiral)
KILL_BETTI0_MAX = 150

# Persistence collapse: H1 max-persistence baseline > 0.05;
# flag if loop structure essentially vanishes
KILL_H1_PERSISTENCE_MIN = 0.001

# Topological entropy: baseline ≈ 5.9–6.1; flag true chaos
# (uniformly flat persistence distribution, well above baseline)
KILL_ENTROPY_MAX = 8.0

# How many consecutive "bad" readings before triggering kill
KILL_CONSECUTIVE_THRESHOLD = 10

# ─── Steering ────────────────────────────────────────────────────────
# Max rollback steps (how many snapshots back we can go)
MAX_ROLLBACK_DEPTH = 5

# Context perturbation strength when steering
STEER_PERTURBATION_SCALE = 0.1

# Temperature boost when steering to increase exploration
STEER_TEMP_BOOST = 0.15

# ─── HuggingFace Extractor ───────────────────────────────────────────
# When True, use HF Transformers for activation extraction instead of
# llama-cpp-python.  Gives real per-layer hidden states (output_hidden_states=True)
# at the cost of higher VRAM and slower generation.
# The model is loaded separately from the llama-cpp inference path.
USE_HF_EXTRACTOR = True

# HF model to load for extraction.  Can be a HuggingFace Hub ID or a
# local directory containing config.json / safetensors.
#
# Option A (gated, best quality):
#   "meta-llama/Meta-Llama-3-8B-Instruct"
#   Requires: huggingface-cli login + accepted Meta licence
#
# Option B (community, no login needed, ~5 GB download):
#   "unsloth/Meta-Llama-3-8B-Instruct"   — fp16 safetensors, ungated
#   OR "bartowski/Meta-Llama-3-8B-Instruct-exl2" for ExLlamaV2
#
# We use unsloth's mirror: same weights, no gate.
HF_MODEL_ID = "NousResearch/Meta-Llama-3-8B-Instruct"

# Load in 4-bit quantisation to fit in ~6 GB VRAM.
# Set False for full precision (needs ~16 GB).
# bitsandbytes 4-bit requires a CUDA-enabled torch install.
HF_LOAD_IN_4BIT = True

# ─── API / Dashboard ────────────────────────────────────────────────
API_HOST = "0.0.0.0"
API_PORT = 8420
WS_UPDATE_INTERVAL = 0.5  # seconds between WebSocket pushes

# ─── Experiment ──────────────────────────────────────────────────────
# Test prompts for vanilla vs governed comparison
TEST_PROMPTS = [
    "Explain the concept of emergence in complex systems.",
    "What is the relationship between entropy and information?",
    "Describe how neural oscillations contribute to consciousness.",
    "Write a technical explanation of topological data analysis.",
    "What are the implications of Gödel's incompleteness theorems?",
    "Explain the connection between group theory and physics.",
    "How do phase transitions in matter relate to criticality?",
    "Describe the mathematical structure of general relativity.",
]

# Number of runs per prompt per condition
RUNS_PER_PROMPT = 40

# ─── Measurement Mode ────────────────────────────────────────────────
# When True, disable kill switch and steering interventions so they
# cannot interrupt or bias the topology measurements.
# The governor still runs in the governed condition — only the safety
# gates (kill switch checks, steering controller calls) are suppressed.
MEASUREMENT_MODE = True
