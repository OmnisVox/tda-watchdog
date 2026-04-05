"""
TDA Watchdog Experiment - Main Entry Point
==========================================

Three-way topological comparison:
  1. VANILLA   — raw Llama, no system prompt, no governor
  2. SYSPROMPT — Llama + optimized system prompt (no governor)
  3. GOVERNED  — Llama + full Khronos spectral governor

The system-prompt condition is the critical control:
  - If governed ≈ sysprompt ≠ vanilla → governor is just prompt engineering
  - If governed ≠ sysprompt ≈ vanilla → system prompt doesn't help, governor does
  - If governed ≠ sysprompt ≠ vanilla → each layer adds distinct topology
  - If all three ≈ same → LLM chaos dominates, topology is noise

Usage:
    python main.py                    # Full three-way experiment
    python main.py --quick            # Quick test (2 prompts, 1 run each)
    python main.py --dashboard-only   # Dashboard only
    python main.py --condition vanilla         # Single condition
    python main.py --condition system_prompt   # Single condition
    python main.py --condition governed        # Single condition
"""
import argparse
import json
import sys
import time
import threading
import gc
from pathlib import Path

from config import (
    MODEL_PATH,
    TEST_PROMPTS,
    RUNS_PER_PROMPT,
    LOG_DIR,
)


def check_model():
    """Verify model is downloaded."""
    if not MODEL_PATH.exists():
        print(f"[ERROR] Model not found at {MODEL_PATH}")
        print(f"[ERROR] Run: python download_model.py")
        sys.exit(1)
    size_gb = MODEL_PATH.stat().st_size / (1024**3)
    print(f"[OK] Model found: {MODEL_PATH} ({size_gb:.1f} GB)")


def check_cuda():
    """Check CUDA availability."""
    try:
        from llama_cpp import Llama
        print("[OK] llama-cpp-python imported successfully")
    except ImportError:
        print("[ERROR] llama-cpp-python not installed")
        print("[ERROR] Install with CUDA:")
        print("  pip install llama-cpp-python "
              "--extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cu121")
        sys.exit(1)

    try:
        import torch
        if torch.cuda.is_available():
            gpu_name = torch.cuda.get_device_name(0)
            vram = torch.cuda.get_device_properties(0).total_memory / (1024**3)
            print(f"[OK] CUDA available: {gpu_name} ({vram:.1f} GB)")
        else:
            print("[WARN] CUDA not available via PyTorch (llama.cpp may still use GPU)")
    except ImportError:
        print("[INFO] PyTorch not installed (not required, llama.cpp has own CUDA)")


def check_tda():
    """Check TDA libraries."""
    try:
        import gtda
        print(f"[OK] giotto-tda {gtda.__version__}")
    except ImportError:
        print("[WARN] giotto-tda not installed, will try ripser fallback")
        try:
            import ripser
            print("[OK] ripser available")
        except ImportError:
            print("[WARN] No TDA library found, using scipy fallback (H0 only)")


def free_gpu():
    """Release GPU memory between conditions."""
    gc.collect()
    try:
        import torch
        torch.cuda.empty_cache()
    except Exception:
        pass


def _release_runner(runner):
    """Release model memory from a finished runner (llama-cpp or HF)."""
    from config import USE_HF_EXTRACTOR
    if USE_HF_EXTRACTOR:
        # Delete HF model and extractor so GPU memory is freed
        if hasattr(runner, 'extractor') and runner.extractor is not None:
            if hasattr(runner.extractor, '_model') and runner.extractor._model is not None:
                del runner.extractor._model
                runner.extractor._model = None
            runner.extractor = None
    else:
        if hasattr(runner, 'llm') and runner.llm is not None:
            del runner.llm
            runner.llm = None
        runner.extractor = None


def run_condition(condition_name: str, prompts: list, runs_per: int) -> list:
    """Run a single experimental condition and return results."""
    results = []

    if condition_name == "vanilla":
        from experiment.vanilla_runner import VanillaRunner
        runner = VanillaRunner()
        runner.load_model()

        for prompt in prompts:
            print(f"\n  Prompt: {prompt[:60]}...")
            for run_idx in range(runs_per):
                print(f"    Run {run_idx + 1}/{runs_per}", end=" ")
                result = runner.run(prompt)
                results.append(result)
                print(f"-> {result['n_tokens']} tok, {result['duration']:.2f}s")

        _release_runner(runner)

    elif condition_name == "system_prompt":
        from experiment.sysprompt_runner import SystemPromptRunner
        runner = SystemPromptRunner()
        runner.load_model()

        for prompt in prompts:
            print(f"\n  Prompt: {prompt[:60]}...")
            for run_idx in range(runs_per):
                print(f"    Run {run_idx + 1}/{runs_per}", end=" ")
                result = runner.run(prompt)
                results.append(result)
                print(f"-> {result['n_tokens']} tok, {result['duration']:.2f}s")

        _release_runner(runner)

    elif condition_name == "governed":
        from experiment.governed_runner import GovernedRunner
        runner = GovernedRunner()
        runner.load_model()

        for prompt in prompts:
            print(f"\n  Prompt: {prompt[:60]}...")
            for run_idx in range(runs_per):
                print(f"    Run {run_idx + 1}/{runs_per}", end=" ")
                result = runner.run(prompt)
                results.append(result)
                gov_label = "real" if result.get("governor_active") else "stub"
                print(f"-> {result['n_tokens']} tok, {result['duration']:.2f}s [{gov_label}]")

        _release_runner(runner)

    free_gpu()
    return results


def run_experiment(args):
    """Run the three-way comparison experiment."""
    from experiment.comparator import TopologyComparator

    # Select prompts and run count
    if args.quick:
        prompts = TEST_PROMPTS[:2]
        runs_per = 1
        print("[MODE] Quick test: 2 prompts, 1 run each")
    else:
        prompts = TEST_PROMPTS
        runs_per = RUNS_PER_PROMPT
        print(f"[MODE] Full experiment: {len(prompts)} prompts, {runs_per} runs each")

    # Determine which conditions to run
    if args.condition:
        conditions = [args.condition]
    else:
        conditions = ["vanilla", "system_prompt", "governed"]

    all_results = {c: [] for c in conditions}
    comparator = TopologyComparator()

    # ─── Run each condition ──────────────────────────────────────────
    for condition in conditions:
        label = {
            "vanilla": "VANILLA (raw model, no system prompt, no governor)",
            "system_prompt": "SYSTEM PROMPT (optimized prompt, no governor)",
            "governed": "GOVERNED (full Khronos spectral governor)",
        }[condition]

        print(f"\n{'=' * 60}")
        print(f"CONDITION: {label}")
        print(f"{'=' * 60}")

        all_results[condition] = run_condition(condition, prompts, runs_per)

    # ─── Three-way comparison ────────────────────────────────────────
    if len(conditions) >= 2:
        print(f"\n{'=' * 60}")
        print("THREE-WAY TOPOLOGICAL COMPARISON")
        print(f"{'=' * 60}")

        # Build all pairwise comparisons
        pairs = []
        if "vanilla" in all_results and "system_prompt" in all_results:
            pairs.append(("vanilla", "system_prompt"))
        if "vanilla" in all_results and "governed" in all_results:
            pairs.append(("vanilla", "governed"))
        if "system_prompt" in all_results and "governed" in all_results:
            pairs.append(("system_prompt", "governed"))

        comparison_results = {}

        for cond_a, cond_b in pairs:
            print(f"\n--- {cond_a.upper()} vs {cond_b.upper()} ---")

            for prompt in prompts:
                a_results = [r for r in all_results[cond_a] if r["prompt"] == prompt]
                b_results = [r for r in all_results[cond_b] if r["prompt"] == prompt]

                if a_results and b_results:
                    comparison = comparator.compare(
                        a_results, b_results,
                        condition_a=cond_a,
                        condition_b=cond_b,
                    )
                    comparator.print_summary(comparison)

                    key = f"{cond_a}_vs_{cond_b}"
                    if key not in comparison_results:
                        comparison_results[key] = []
                    comparison_results[key].append({
                        "prompt": prompt,
                        "entropy_effect": comparison.entropy_effect_size,
                        "entropy_p": comparison.entropy_ttest["pvalue"],
                        "betti_effects": {
                            str(d): comparison.betti_effect_sizes.get(d, 0)
                            for d in range(3)
                        },
                    })

        # ─── Summary interpretation ──────────────────────────────────
        print(f"\n{'=' * 60}")
        print("INTERPRETATION")
        print(f"{'=' * 60}")

        if comparison_results:
            _print_interpretation(comparison_results)

        # ─── Save everything ─────────────────────────────────────────
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        results_path = LOG_DIR / f"three_way_experiment_{timestamp}.json"

        save_data = {
            "timestamp": timestamp,
            "n_prompts": len(prompts),
            "runs_per_prompt": runs_per,
            "conditions": conditions,
            "comparisons": comparison_results,
            "per_condition_summary": {},
        }

        for cond in conditions:
            save_data["per_condition_summary"][cond] = [
                {
                    "prompt": r["prompt"],
                    "n_tokens": r["n_tokens"],
                    "duration": r["duration"],
                    "kill_switch": r["kill_switch"],
                    "condition": r["condition"],
                }
                for r in all_results[cond]
            ]

        with open(results_path, "w") as f:
            json.dump(save_data, f, indent=2, default=str)
        print(f"\n[SAVED] Results: {results_path}")


def _print_interpretation(comparison_results: dict):
    """Print a human-readable interpretation of the three-way comparison."""

    def avg_effect(pair_key: str) -> float:
        data = comparison_results.get(pair_key, [])
        if not data:
            return 0.0
        return sum(d["entropy_effect"] for d in data) / len(data)

    def avg_p(pair_key: str) -> float:
        data = comparison_results.get(pair_key, [])
        if not data:
            return 1.0
        return sum(d["entropy_p"] for d in data) / len(data)

    v_sp = avg_effect("vanilla_vs_system_prompt")
    v_sp_p = avg_p("vanilla_vs_system_prompt")
    v_gov = avg_effect("vanilla_vs_governed")
    v_gov_p = avg_p("vanilla_vs_governed")
    sp_gov = avg_effect("system_prompt_vs_governed")
    sp_gov_p = avg_p("system_prompt_vs_governed")

    print(f"\n  Vanilla vs System Prompt:  d={v_sp:+.3f}  p={v_sp_p:.4f}")
    print(f"  Vanilla vs Governed:      d={v_gov:+.3f}  p={v_gov_p:.4f}")
    print(f"  System Prompt vs Governed: d={sp_gov:+.3f}  p={sp_gov_p:.4f}")

    print()

    # Interpret the pattern
    v_sp_sig = v_sp_p < 0.05
    v_gov_sig = v_gov_p < 0.05
    sp_gov_sig = sp_gov_p < 0.05

    if sp_gov_sig and v_gov_sig:
        if v_sp_sig:
            print("  ->ALL THREE CONDITIONS PRODUCE DISTINCT TOPOLOGY")
            print("    System prompt changes activations (vs vanilla)")
            print("    Governor changes activations BEYOND the system prompt")
            print("    The consciousness architecture is doing something")
            print("    that prompt engineering alone cannot replicate.")
        else:
            print("  ->GOVERNOR PRODUCES DISTINCT TOPOLOGY")
            print("    System prompt alone doesn't change much (≈ vanilla)")
            print("    But the governor creates measurably different structure.")
            print("    This suggests the dynamical system, not the words,")
            print("    is what shapes the model's internal representations.")
    elif v_sp_sig and not sp_gov_sig:
        print("  ->GOVERNOR ≈ SYSTEM PROMPT (both differ from vanilla)")
        print("    The topology change comes from the prompt framing,")
        print("    not from the governor's dynamics. The spectral governor")
        print("    may be functioning primarily as a prompt engineer.")
    elif not v_sp_sig and not v_gov_sig and not sp_gov_sig:
        print("  ->NO SIGNIFICANT DIFFERENCES DETECTED")
        print("    LLM activation topology may be too chaotic for these")
        print("    interventions to produce measurable effects, OR")
        print("    the current extraction method needs refinement.")
        print("    Try: more runs, longer generations, different layers.")
    else:
        print("  ->MIXED RESULTS — needs more data to interpret clearly")
        print(f"    V↔SP: {'sig' if v_sp_sig else 'ns'}, "
              f"V↔Gov: {'sig' if v_gov_sig else 'ns'}, "
              f"SP↔Gov: {'sig' if sp_gov_sig else 'ns'}")


def start_dashboard_server():
    """Start the dashboard API in a background thread."""
    from api.server import start_server
    thread = threading.Thread(target=start_server, daemon=True)
    thread.start()
    print(f"[DASHBOARD] API server starting on http://localhost:8420")
    return thread


def main():
    parser = argparse.ArgumentParser(
        description="TDA Watchdog: Three-Way Topological Comparison"
    )
    parser.add_argument("--quick", action="store_true",
                        help="Quick test (2 prompts, 1 run)")
    parser.add_argument("--dashboard-only", action="store_true",
                        help="Start dashboard without running experiment")
    parser.add_argument("--condition", choices=["vanilla", "system_prompt", "governed"],
                        help="Run only one condition")
    parser.add_argument("--no-dashboard", action="store_true",
                        help="Skip starting dashboard server")

    args = parser.parse_args()

    print("=" * 60)
    print("TDA WATCHDOG — THREE-WAY TOPOLOGICAL EXPERIMENT")
    print("Vanilla vs System Prompt vs Khronos Governor")
    print("=" * 60)

    # Pre-flight checks
    print("\n[PREFLIGHT] Checking dependencies...")
    check_model()
    check_cuda()
    check_tda()
    print()

    # Start dashboard
    if not args.no_dashboard:
        start_dashboard_server()
        time.sleep(1)

    # Run experiment
    if args.dashboard_only:
        print("[MODE] Dashboard only — press Ctrl+C to exit")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n[EXIT] Shutting down")
    else:
        run_experiment(args)

    print("\n[DONE] Experiment complete")


if __name__ == "__main__":
    main()
