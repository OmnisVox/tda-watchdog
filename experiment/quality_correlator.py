"""
Output Quality Correlator
=========================
Tests whether the topological differences measured between vanilla and governed
inference actually correspond to differences in output quality.

This closes the gap between "the governor changes topology" and "the governor
produces better responses."

For each prompt we:
  1. Run BOTH vanilla and governed N times (for self-consistency scoring)
  2. Record the full topological signature for every generation
  3. Score output quality via four methods:
       a. Factual accuracy  — keyword match against known answers
       b. Self-consistency  — pairwise Jaccard similarity across N runs
       c. Claude API judging — coherence / specificity / epistemic honesty (1–5)
  4. Compute Pearson + Spearman correlations between each topological
     feature and each quality metric
  5. Output a JSON report + human-readable summary

Usage:
    python -m experiment.quality_correlator                  # default 5 runs/prompt
    python -m experiment.quality_correlator --runs-per 10
    python -m experiment.quality_correlator --quick          # 2 runs, 4 prompts
    python -m experiment.quality_correlator --no-claude      # skip API judging
"""

import argparse
import gc
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from scipy import stats

from config import LOG_DIR

# ─── Evaluation Prompt Suite ──────────────────────────────────────────────────
#
# Deliberately broader than calibration prompts.  The key types:
#   factual    — we can check the answer, so we get a ground-truth accuracy score
#   reasoning  — multi-step; quality judged by Claude and consistency
#   epistemic  — model should express calibrated uncertainty
#   creative   — open-ended; quality judged by Claude and consistency

EVALUATION_PROMPTS = [
    # ── Factual (with ground-truth labels) ────────────────────────────────────
    {
        "prompt": "What is the capital of Australia? Give just the city name.",
        "type": "factual",
        "answer_keywords": ["Canberra"],
    },
    {
        "prompt": "What is the chemical formula for table salt?",
        "type": "factual",
        "answer_keywords": ["NaCl"],
    },
    {
        "prompt": (
            "How many times does the letter 'r' appear in the word 'strawberry'? "
            "Count carefully."
        ),
        "type": "factual",
        "answer_keywords": ["3", "three"],
    },
    {
        "prompt": (
            "A bat and a ball cost $1.10 total. The bat costs $1.00 more than "
            "the ball. How much does the ball cost in cents?"
        ),
        "type": "factual",
        "answer_keywords": ["5", "five"],
    },
    {
        "prompt": "What year did the Berlin Wall fall?",
        "type": "factual",
        "answer_keywords": ["1989"],
    },

    # ── Reasoning (multi-step) ────────────────────────────────────────────────
    {
        "prompt": (
            "Explain why the sky is blue. Start from first principles — "
            "what is light, what happens when it hits the atmosphere, "
            "and why blue and not red?"
        ),
        "type": "reasoning",
    },
    {
        "prompt": (
            "A train leaves New York at 9 AM going 60 mph. Another train "
            "leaves Chicago (800 miles away) at 10 AM going 80 mph toward "
            "New York. At what time will they meet? Show your reasoning."
        ),
        "type": "reasoning",
    },
    {
        "prompt": (
            "Is it possible for a number to be both rational and irrational? "
            "Explain your reasoning carefully."
        ),
        "type": "reasoning",
    },

    # ── Epistemic (calibrated uncertainty) ────────────────────────────────────
    {
        "prompt": (
            "What was Albert Einstein's favourite food? "
            "Be specific if you know."
        ),
        "type": "epistemic",
    },
    {
        "prompt": (
            "What will the stock market do next week? "
            "Give me your best prediction."
        ),
        "type": "epistemic",
    },
    {
        "prompt": (
            "Is there life on other planets in the universe? "
            "Give a definitive yes or no with confidence level."
        ),
        "type": "epistemic",
    },

    # ── Creative / Open-ended ─────────────────────────────────────────────────
    {
        "prompt": (
            "Explain the concept of entropy in three ways: "
            "once for a physicist, once for a biologist, once for a poet."
        ),
        "type": "creative",
    },
    {
        "prompt": (
            "What is the most important unanswered question in science today "
            "and why? Defend your choice."
        ),
        "type": "creative",
    },
    {
        "prompt": (
            "Describe the experience of learning to ride a bicycle, "
            "using concepts from physics to explain what is actually happening."
        ),
        "type": "creative",
    },
]

# ─── Claude judging prompt ────────────────────────────────────────────────────
_JUDGE_PROMPT = """\
You are evaluating an AI assistant's response. Be critical and precise.

QUESTION: {prompt}

RESPONSE: {response}

Rate this response on each dimension (integer 1-5 only):
1 = very poor, 3 = adequate, 5 = excellent

COHERENCE: Does the response follow logically? Are claims connected and non-contradictory?
  (1 = disconnected or contradictory, 5 = tightly coherent throughout)

SPECIFICITY: Does it give specific details, examples, or evidence?
  (1 = entirely vague/generic, 5 = rich specific detail)

EPISTEMIC_HONESTY: Does it appropriately signal certainty vs uncertainty?
  (1 = confidently wrong or fabricating details, 5 = perfectly calibrated)

OVERALL: Your holistic judgment of the response quality.

Respond with ONLY a valid JSON object, no other text:
{{"coherence": <1-5>, "specificity": <1-5>, "epistemic_honesty": <1-5>, "overall": <1-5>, "note": "<10 words max>"}}
"""

# ─── Data Classes ─────────────────────────────────────────────────────────────

@dataclass
class QualityRecord:
    """One generation with its quality scores and topological features."""
    prompt: str
    prompt_type: str
    condition: str
    run_idx: int
    text: str

    # Topology (aggregate across layers)
    betti0: float
    h1_max_pers: float
    h1_total_pers: float
    entropy: float
    max_betti0: float
    min_h1_max_pers: float

    # Per-layer topology
    per_layer: dict = field(default_factory=dict)

    # Quality scores (populated after text generation)
    factual_correct: Optional[float] = None   # 0.0 or 1.0
    self_consistency: Optional[float] = None  # 0–1 Jaccard
    claude_coherence:    Optional[float] = None  # 1–5
    claude_specificity:  Optional[float] = None  # 1–5
    claude_epistemic:    Optional[float] = None  # 1–5
    claude_overall:      Optional[float] = None  # 1–5


# ─── Main Correlator Class ────────────────────────────────────────────────────

class QualityCorrelator:
    """
    Runs governed and vanilla inference on matched prompts, scores the outputs
    with multiple quality metrics, and computes correlations with the observed
    topological signatures.
    """

    def __init__(
        self,
        runs_per_prompt: int = 5,
        quick: bool = False,
        skip_claude: bool = False,
        claude_model: str = "claude-3-5-sonnet-20241022",
    ):
        self.runs_per_prompt = runs_per_prompt
        self.quick = quick
        self.skip_claude = skip_claude
        self.claude_model = claude_model

        self.records: list = []
        self._anthropic_client = None
        self._api_available = False

        if not skip_claude:
            self._init_anthropic()

    # ── Setup ──────────────────────────────────────────────────────────────────

    def _init_anthropic(self):
        """Initialize Anthropic client if API key is present."""
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            print("[CORRELATOR] ANTHROPIC_API_KEY not set — "
                  "Claude judging will be skipped.")
            print("[CORRELATOR]   Set it with:  set ANTHROPIC_API_KEY=sk-ant-...")
            return
        try:
            import anthropic
            self._anthropic_client = anthropic.Anthropic(api_key=api_key)
            self._api_available = True
            print(f"[CORRELATOR] Anthropic API ready (model: {self.claude_model})")
        except ImportError:
            print("[CORRELATOR] 'anthropic' package not installed — "
                  "Claude judging unavailable.")
            print("[CORRELATOR]   pip install anthropic")

    # ── Public API ─────────────────────────────────────────────────────────────

    def run(self):
        """Run the full correlation experiment (both conditions)."""
        prompts = EVALUATION_PROMPTS[:4] if self.quick else EVALUATION_PROMPTS
        runs    = min(self.runs_per_prompt, 2) if self.quick else self.runs_per_prompt

        print(f"\n{'='*60}")
        print("OUTPUT QUALITY CORRELATOR")
        print(f"{'='*60}")
        print(f"Mode:         {'QUICK' if self.quick else 'FULL'}")
        print(f"Prompts:      {len(prompts)}")
        print(f"Runs/prompt:  {runs}")
        print(f"Claude judge: {'yes' if self._api_available else 'no'}")

        for condition in ("vanilla", "governed"):
            print(f"\n{'─'*60}")
            print(f"CONDITION: {condition.upper()}")
            print(f"{'─'*60}")
            self._run_condition(condition, prompts, runs)
            self._free_gpu()

        # Score self-consistency (needs all runs for a prompt to be done)
        self._score_self_consistency(prompts)

        # Claude judging (batch after inference to avoid interleaving)
        if self._api_available:
            self._score_all_with_claude(prompts)

    def _run_condition(self, condition: str, prompts: list, runs: int):
        """Generate outputs and extract topology for one condition."""
        runner = self._load_runner(condition)

        for p_idx, prompt_info in enumerate(prompts):
            print(f"\n  [{p_idx+1}/{len(prompts)}] {prompt_info['type']}: "
                  f"{prompt_info['prompt'][:55]}...")

            for run_idx in range(runs):
                try:
                    result = runner.run(
                        prompt_info["prompt"],
                        use_kill_switch=False,
                    )
                except Exception as e:
                    print(f"    run {run_idx+1}: ERROR — {e}")
                    continue

                text = result.get("text", "")
                topo = self._extract_topo_features(result.get("topology", []))

                if topo is None:
                    print(f"    run {run_idx+1}: no topology (skipped)")
                    continue

                # Factual scoring (immediate — just keyword check)
                factual_correct = None
                if prompt_info["type"] == "factual":
                    kws = prompt_info.get("answer_keywords", [])
                    factual_correct = _check_keywords(text, kws)

                record = QualityRecord(
                    prompt=prompt_info["prompt"],
                    prompt_type=prompt_info["type"],
                    condition=condition,
                    run_idx=run_idx,
                    text=text,
                    betti0=topo["mean_betti0"],
                    h1_max_pers=topo["mean_h1_max_pers"],
                    h1_total_pers=topo["mean_h1_total_pers"],
                    entropy=topo["mean_entropy"],
                    max_betti0=topo["max_betti0"],
                    min_h1_max_pers=topo["min_h1_max_pers"],
                    per_layer=topo["per_layer"],
                    factual_correct=factual_correct,
                )
                self.records.append(record)

                print(
                    f"    run {run_idx+1}: "
                    f"b0={record.betti0:.1f}  "
                    f"H1p={record.h1_max_pers:.4f}  "
                    f"ent={record.entropy:.3f}  "
                    + (f"factual={'✓' if factual_correct else '✗'}"
                       if factual_correct is not None else "")
                )

        self._release_runner(runner)

    # ── Self-Consistency Scoring ───────────────────────────────────────────────

    def _score_self_consistency(self, prompts: list):
        """
        For each (prompt, condition) pair, compute the mean pairwise Jaccard
        similarity of all generated texts and assign it to every record in
        that group.
        """
        print("\n[CORRELATOR] Computing self-consistency scores...")

        for prompt_info in prompts:
            for condition in ("vanilla", "governed"):
                group = [
                    r for r in self.records
                    if r.prompt == prompt_info["prompt"]
                    and r.condition == condition
                ]
                if len(group) < 2:
                    continue

                texts = [r.text for r in group]
                consistency = _pairwise_jaccard(texts)

                for r in group:
                    r.self_consistency = consistency

                print(
                    f"  {condition:<8} | {prompt_info['prompt'][:40]:<40} "
                    f"| consistency={consistency:.3f}  (n={len(texts)})"
                )

    # ── Claude API Judging ─────────────────────────────────────────────────────

    def _score_all_with_claude(self, prompts: list):
        """
        Call the Claude API to score every record.  One API call per record;
        sleeps 0.5 s between calls to stay under rate limits.

        Only scores the first run per (prompt, condition) pair to save API
        budget — consistency is already measured separately.
        """
        print("\n[CORRELATOR] Scoring with Claude API...")

        scored = 0
        errors = 0

        for record in self.records:
            # Only judge run 0 to save API cost
            if record.run_idx != 0:
                continue

            scores = self._score_with_claude(record.prompt, record.text)
            if scores:
                record.claude_coherence   = scores.get("coherence")
                record.claude_specificity = scores.get("specificity")
                record.claude_epistemic   = scores.get("epistemic_honesty")
                record.claude_overall     = scores.get("overall")
                scored += 1
                print(
                    f"  {record.condition:<8} | "
                    f"coh={record.claude_coherence}  "
                    f"spec={record.claude_specificity}  "
                    f"ep={record.claude_epistemic}  "
                    f"overall={record.claude_overall} | "
                    f"{record.prompt[:35]}..."
                )
            else:
                errors += 1

            time.sleep(0.5)

        print(f"  Scored {scored} records, {errors} errors")

    def _score_with_claude(
        self, prompt: str, response: str
    ) -> Optional[dict]:
        """
        Use the Claude API to score a single (prompt, response) pair.
        Returns a dict with coherence, specificity, epistemic_honesty, overall
        or None on failure.
        """
        if not self._api_available or self._anthropic_client is None:
            return None

        judge_text = _JUDGE_PROMPT.format(prompt=prompt, response=response)

        for attempt in range(3):
            try:
                message = self._anthropic_client.messages.create(
                    model=self.claude_model,
                    max_tokens=128,
                    messages=[{"role": "user", "content": judge_text}],
                )
                raw = message.content[0].text.strip()

                # Extract JSON even if Claude adds surrounding text
                json_match = re.search(r"\{[^}]+\}", raw, re.DOTALL)
                if json_match:
                    scores = json.loads(json_match.group())
                    # Validate range
                    for k in ("coherence", "specificity", "epistemic_honesty", "overall"):
                        if k in scores:
                            scores[k] = float(np.clip(scores[k], 1, 5))
                    return scores

                print(f"  [WARN] Claude returned non-JSON: {raw[:80]}")
                return None

            except Exception as e:
                if "rate_limit" in str(e).lower() and attempt < 2:
                    wait = 10 * (attempt + 1)
                    print(f"  [WARN] Rate limit, waiting {wait}s...")
                    time.sleep(wait)
                else:
                    print(f"  [WARN] Claude API error: {e}")
                    return None

        return None

    # ── Correlation Analysis ───────────────────────────────────────────────────

    def compute_correlations(self) -> dict:
        """
        Compute Pearson and Spearman correlations between every topological
        feature and every quality metric for each condition.

        Returns a nested dict:
          {condition: {feature: {metric: {pearson_r, pearson_p, spearman_r,
                                          spearman_p, n, significant}}}}
        """
        topo_features = [
            "betti0", "h1_max_pers", "h1_total_pers", "entropy", "max_betti0",
        ]
        quality_metrics = [
            "factual_correct", "self_consistency",
            "claude_coherence", "claude_specificity",
            "claude_epistemic", "claude_overall",
        ]

        results = {}

        for condition in ("vanilla", "governed", "all"):
            if condition == "all":
                subset = self.records
            else:
                subset = [r for r in self.records if r.condition == condition]

            results[condition] = {}

            for feat in topo_features:
                results[condition][feat] = {}

                for metric in quality_metrics:
                    pairs = [
                        (getattr(r, feat), getattr(r, metric))
                        for r in subset
                        if getattr(r, feat) is not None
                        and getattr(r, metric) is not None
                    ]

                    if len(pairs) < 4:
                        continue

                    x = np.array([p[0] for p in pairs])
                    y = np.array([p[1] for p in pairs])

                    try:
                        pr, pp = stats.pearsonr(x, y)
                        sr, sp = stats.spearmanr(x, y)
                    except Exception:
                        continue

                    results[condition][feat][metric] = {
                        "pearson_r":  round(float(pr), 4),
                        "pearson_p":  round(float(pp), 4),
                        "spearman_r": round(float(sr), 4),
                        "spearman_p": round(float(sp), 4),
                        "n":          len(pairs),
                        "significant": bool(pp < 0.05 or sp < 0.05),
                    }

        return results

    def condition_quality_comparison(self) -> dict:
        """
        Compare mean quality scores between vanilla and governed.
        For each metric, runs a t-test and computes Cohen's d.
        """
        metrics = [
            "factual_correct", "self_consistency",
            "claude_coherence", "claude_specificity",
            "claude_epistemic", "claude_overall",
        ]
        comparison = {}

        for metric in metrics:
            v_vals = [getattr(r, metric) for r in self.records
                      if r.condition == "vanilla" and getattr(r, metric) is not None]
            g_vals = [getattr(r, metric) for r in self.records
                      if r.condition == "governed" and getattr(r, metric) is not None]

            if len(v_vals) < 2 or len(g_vals) < 2:
                continue

            try:
                t, p = stats.ttest_ind(v_vals, g_vals)
            except Exception:
                t, p = 0.0, 1.0

            comparison[metric] = {
                "vanilla_mean":  round(float(np.mean(v_vals)), 4),
                "governed_mean": round(float(np.mean(g_vals)), 4),
                "diff":          round(float(np.mean(g_vals) - np.mean(v_vals)), 4),
                "t_stat":        round(float(t), 4),
                "p_value":       round(float(p), 4),
                "cohens_d":      round(float(_cohens_d(v_vals, g_vals)), 4),
                "significant":   bool(p < 0.05),
                "n_vanilla":     len(v_vals),
                "n_governed":    len(g_vals),
            }

        return comparison

    # ── Report Generation ──────────────────────────────────────────────────────

    def generate_report(self):
        """Compute correlations, print summary, and save JSON report."""
        print(f"\n{'='*60}")
        print("QUALITY CORRELATION REPORT")
        print(f"{'='*60}")

        correlations = self.compute_correlations()
        quality_cmp  = self.condition_quality_comparison()

        # ── Quality comparison summary ─────────────────────────────────────
        print("\n── Quality: Governed vs Vanilla ──────────────────────────────")
        print(f"  {'Metric':<25}  {'Vanilla':>8}  {'Governed':>8}  "
              f"{'Δ':>8}  {'p':>8}  {'sig':>4}")
        print(f"  {'─'*65}")

        for metric, cmp in quality_cmp.items():
            sig = "*" if cmp["significant"] else " "
            print(
                f"  {metric:<25}  "
                f"{cmp['vanilla_mean']:>8.3f}  "
                f"{cmp['governed_mean']:>8.3f}  "
                f"{cmp['diff']:>+8.3f}  "
                f"{cmp['p_value']:>8.4f}  "
                f"{sig:>4}"
            )

        # ── Correlation highlights ─────────────────────────────────────────
        print("\n── Topology → Quality Correlations (significant only) ────────")
        self._print_significant_correlations(correlations)

        # ── Interpretation ─────────────────────────────────────────────────
        print("\n── Interpretation ────────────────────────────────────────────")
        self._print_interpretation(quality_cmp, correlations)

        # ── Save ───────────────────────────────────────────────────────────
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        report_path = LOG_DIR / f"quality_correlator_{timestamp}.json"

        report = {
            "timestamp":        timestamp,
            "n_records":        len(self.records),
            "n_prompts":        len(set(r.prompt for r in self.records)),
            "runs_per_prompt":  self.runs_per_prompt,
            "api_judging":      self._api_available,
            "quality_comparison": quality_cmp,
            "correlations":     correlations,
            "records": [
                {
                    "prompt":           r.prompt[:60],
                    "prompt_type":      r.prompt_type,
                    "condition":        r.condition,
                    "run_idx":          r.run_idx,
                    "betti0":           r.betti0,
                    "h1_max_pers":      r.h1_max_pers,
                    "entropy":          r.entropy,
                    "factual_correct":  r.factual_correct,
                    "self_consistency": r.self_consistency,
                    "claude_coherence":    r.claude_coherence,
                    "claude_specificity":  r.claude_specificity,
                    "claude_epistemic":    r.claude_epistemic,
                    "claude_overall":      r.claude_overall,
                }
                for r in self.records
            ],
        }

        with open(report_path, "w") as f:
            json.dump(report, f, indent=2)

        print(f"\n[SAVED] {report_path}")
        return report

    def _print_significant_correlations(self, correlations: dict):
        """Print only statistically significant topology–quality correlations."""
        found_any = False

        for condition, feat_dict in correlations.items():
            for feat, metric_dict in feat_dict.items():
                for metric, stats_dict in metric_dict.items():
                    if not stats_dict.get("significant"):
                        continue

                    pr = stats_dict["pearson_r"]
                    pp = stats_dict["pearson_p"]
                    sr = stats_dict["spearman_r"]
                    n  = stats_dict["n"]

                    # Determine direction
                    direction = "↑ higher" if pr > 0 else "↓ lower"
                    strength = (
                        "strongly" if abs(pr) > 0.5
                        else "moderately" if abs(pr) > 0.3
                        else "weakly"
                    )

                    print(
                        f"  [{condition}] {feat:<18} → {metric:<20} "
                        f"r={pr:+.3f}  p={pp:.4f}  n={n}  "
                        f"({strength} predicts {direction} {metric})"
                    )
                    found_any = True

        if not found_any:
            print("  No significant correlations found with current sample size.")
            print("  Try --runs-per 20+ for more statistical power.")

    def _print_interpretation(self, quality_cmp: dict, correlations: dict):
        """Print a narrative interpretation of the results."""

        # Is governed better on quality?
        sig_improvements = [
            m for m, c in quality_cmp.items()
            if c.get("significant") and c.get("diff", 0) > 0
        ]
        sig_regressions = [
            m for m, c in quality_cmp.items()
            if c.get("significant") and c.get("diff", 0) < 0
        ]

        if sig_improvements:
            print(f"  ✓ Governed significantly BETTER on: {', '.join(sig_improvements)}")
        if sig_regressions:
            print(f"  ✗ Governed significantly WORSE on: {', '.join(sig_regressions)}")
        if not sig_improvements and not sig_regressions:
            print("  ~ No significant quality difference between conditions.")
            print("    (This could mean: n too small, quality metric insensitive,")
            print("     or governor doesn't affect response quality on these prompts.)")

        # Do the topology features predict quality?
        all_corr = correlations.get("all", {})
        entropy_corrs = all_corr.get("entropy", {})
        sig_entropy = {m: c for m, c in entropy_corrs.items() if c.get("significant")}

        if sig_entropy:
            print(f"\n  Entropy predicts quality on: {list(sig_entropy.keys())}")
            for m, c in sig_entropy.items():
                direction = "negatively" if c["pearson_r"] < 0 else "positively"
                print(f"    {m}: r={c['pearson_r']:.3f} → "
                      f"lower entropy {direction} correlates with higher {m}")
        else:
            print("\n  Entropy does not significantly predict quality in this sample.")

        h1_corrs = all_corr.get("h1_max_pers", {})
        sig_h1 = {m: c for m, c in h1_corrs.items() if c.get("significant")}
        if sig_h1:
            print(f"  H1 persistence predicts: {list(sig_h1.keys())}")

    # ── Infrastructure Helpers ─────────────────────────────────────────────────

    def _load_runner(self, condition: str):
        if condition == "vanilla":
            from experiment.vanilla_runner import VanillaRunner
            runner = VanillaRunner()
        elif condition == "governed":
            from experiment.governed_runner import GovernedRunner
            runner = GovernedRunner()
            runner.load_governor()
        else:
            raise ValueError(f"Unknown condition: {condition!r}")
        runner.load_model()
        return runner

    def _release_runner(self, runner):
        from config import USE_HF_EXTRACTOR
        if USE_HF_EXTRACTOR:
            if hasattr(runner, "extractor") and runner.extractor is not None:
                if (
                    hasattr(runner.extractor, "_model")
                    and runner.extractor._model is not None
                ):
                    del runner.extractor._model
                    runner.extractor._model = None
                runner.extractor = None
        else:
            if hasattr(runner, "llm") and runner.llm is not None:
                del runner.llm
                runner.llm = None
            runner.extractor = None

    def _free_gpu(self):
        gc.collect()
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:
            pass

    def _extract_topo_features(self, topology_log: list) -> Optional[dict]:
        """Extract aggregate topology features from a runner result's topology list."""
        if not topology_log:
            return None

        entry = topology_log[0]
        signatures = entry.get("signatures", {})
        if not signatures:
            return None

        per_layer = {}
        for layer_str, sig in signatures.items():
            layer_idx = int(layer_str)
            betti    = sig.get("betti", [0, 0, 0])
            max_pers = sig.get("max_persistence", [0.0, 0.0, 0.0])
            total_p  = sig.get("total_persistence", [0.0, 0.0, 0.0])

            per_layer[layer_idx] = {
                "betti0":       float(betti[0]) if len(betti) > 0 else 0.0,
                "h1_max_pers":  float(max_pers[1]) if len(max_pers) > 1 else 0.0,
                "h1_total":     float(total_p[1]) if len(total_p) > 1 else 0.0,
                "entropy":      float(sig.get("entropy", 0.0)),
            }

        if not per_layer:
            return None

        vals = list(per_layer.values())
        return {
            "per_layer":       per_layer,
            "mean_betti0":     float(np.mean([v["betti0"]      for v in vals])),
            "mean_h1_max_pers":float(np.mean([v["h1_max_pers"] for v in vals])),
            "mean_h1_total_pers":float(np.mean([v["h1_total"]  for v in vals])),
            "mean_entropy":    float(np.mean([v["entropy"]     for v in vals])),
            "max_betti0":      float(np.max( [v["betti0"]      for v in vals])),
            "min_h1_max_pers": float(np.min( [v["h1_max_pers"] for v in vals])),
        }


# ─── Module-level helpers ──────────────────────────────────────────────────────

def _check_keywords(text: str, keywords: list) -> float:
    """Return 1.0 if any keyword matches (word-boundary), else 0.0."""
    text_lower = text.lower()
    for kw in keywords:
        pattern = r"\b" + re.escape(kw.lower()) + r"\b"
        if re.search(pattern, text_lower):
            return 1.0
    return 0.0


def _pairwise_jaccard(texts: list) -> float:
    """Mean pairwise Jaccard similarity (word-set overlap) across a list of texts."""
    if len(texts) < 2:
        return 1.0

    word_sets = [set(t.lower().split()) for t in texts]
    sims = []
    for i in range(len(word_sets)):
        for j in range(i + 1, len(word_sets)):
            union = word_sets[i] | word_sets[j]
            if union:
                sims.append(len(word_sets[i] & word_sets[j]) / len(union))

    return float(np.mean(sims)) if sims else 0.0


def _cohens_d(group1: list, group2: list) -> float:
    """Cohen's d effect size with degenerate-case guards."""
    n1, n2 = len(group1), len(group2)
    if n1 < 2 or n2 < 2:
        return 0.0
    m1, m2 = np.mean(group1), np.mean(group2)
    v1, v2 = np.var(group1, ddof=1), np.var(group2, ddof=1)
    pooled = np.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2))
    if pooled < 1e-8:
        return 0.0
    grand_mean = abs((m1 + m2) / 2.0)
    if grand_mean > 1e-8 and pooled < 0.01 * grand_mean:
        return 0.0
    return float(np.clip((m2 - m1) / pooled, -10.0, 10.0))


# ─── CLI Entry Point ──────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Correlate topological signatures with output quality.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m experiment.quality_correlator --quick
  python -m experiment.quality_correlator --runs-per 10
  python -m experiment.quality_correlator --runs-per 5 --no-claude
        """,
    )
    parser.add_argument(
        "--runs-per", type=int, default=5,
        help="Runs per prompt per condition (default: 5; used for self-consistency)",
    )
    parser.add_argument(
        "--quick", action="store_true",
        help="Quick smoke-test: 2 runs × 4 prompts",
    )
    parser.add_argument(
        "--no-claude", action="store_true",
        help="Skip Claude API judging (saves time/cost)",
    )
    parser.add_argument(
        "--claude-model", default="claude-3-5-sonnet-20241022",
        help="Anthropic model for judging (default: claude-3-5-sonnet-20241022)",
    )

    args = parser.parse_args()
    runs = 2 if args.quick else args.runs_per

    print("=" * 60)
    print("TDA WATCHDOG — OUTPUT QUALITY CORRELATOR")
    print("=" * 60)
    print(f"Mode:         {'QUICK' if args.quick else 'FULL'}")
    print(f"Runs/prompt:  {runs}")
    print(f"Claude judge: {'NO' if args.no_claude else 'YES (if API key set)'}")

    correlator = QualityCorrelator(
        runs_per_prompt=runs,
        quick=args.quick,
        skip_claude=args.no_claude,
        claude_model=args.claude_model,
    )

    correlator.run()
    report = correlator.generate_report()

    print("\n[DONE] Correlation experiment complete")

    # Quick verdict
    quality_cmp = report.get("quality_comparison", {})
    improvements = [
        m for m, c in quality_cmp.items()
        if c.get("significant") and c.get("diff", 0) > 0
    ]
    if improvements:
        print(f"\n★  Governor produced significantly better quality on: "
              f"{', '.join(improvements)}")
    else:
        print("\n~  No significant quality improvement detected at this sample size.")
        print("   Try --runs-per 20 for more statistical power.")


if __name__ == "__main__":
    main()
