"""
Topology Comparator
===================
Statistical comparison of topological signatures between
vanilla and governed inference conditions.

Key questions this answers:
1. Does Khronos governance produce different topology? (effect size)
2. Is the governed topology more structured? (lower entropy, more persistent features)
3. Is the difference consistent across prompts? (statistical significance)
4. Which layers show the biggest difference? (layer-wise analysis)
"""
import numpy as np
from scipy import stats
from typing import Optional
from dataclasses import dataclass, field
import json
import time

from config import LOG_DIR


@dataclass
class ComparisonResult:
    """Result of comparing two experimental conditions."""
    prompt: str
    condition_a: str
    condition_b: str
    n_vanilla_runs: int
    n_governed_runs: int

    # Per-layer comparisons
    layer_results: dict  # {layer_idx: LayerComparison}

    # Aggregate statistics
    avg_betti_diff: dict      # {dim: mean difference}
    avg_entropy_diff: float   # mean entropy difference
    avg_persistence_diff: dict # {dim: mean max-persistence difference}

    # Statistical tests
    entropy_ttest: dict        # {statistic, pvalue}
    betti_ttest: dict          # {dim: {statistic, pvalue}}

    # Effect sizes (Cohen's d)
    entropy_effect_size: float
    betti_effect_sizes: dict   # {dim: cohen_d}


@dataclass
class LayerComparison:
    """Comparison results for a single layer."""
    layer_idx: int

    vanilla_betti_mean: list
    governed_betti_mean: list
    betti_diff: list

    vanilla_entropy_mean: float
    governed_entropy_mean: float
    entropy_diff: float

    vanilla_max_pers_mean: list
    governed_max_pers_mean: list
    max_pers_diff: list

    # Was the difference significant?
    significant: bool
    p_value: float


class TopologyComparator:
    """
    Compares topological signatures between experimental conditions.

    Usage:
        comparator = TopologyComparator()

        # Collect results from both runners
        vanilla_results = vanilla_runner.run_batch(prompts)
        governed_results = governed_runner.run_batch(prompts)

        # Compare
        comparison = comparator.compare(vanilla_results, governed_results)

        # Summary
        comparator.print_summary(comparison)

        # Save
        comparator.save_results(comparison)
    """

    def __init__(self):
        self.results = []

    def compare(
        self,
        vanilla_results: list,
        governed_results: list,
        condition_a: str = "condition_a",
        condition_b: str = "condition_b",
    ) -> ComparisonResult:
        """
        Compare topological signatures between conditions.

        Args:
            vanilla_results: List of result dicts from the first condition
            governed_results: List of result dicts from the second condition
            condition_a: Label for the first condition
            condition_b: Label for the second condition

        Returns:
            ComparisonResult with statistical comparison
        """
        # Extract topology data
        vanilla_topos = self._extract_topology(vanilla_results)
        governed_topos = self._extract_topology(governed_results)

        # Get all layers present in either condition
        all_layers = set()
        for topo in vanilla_topos + governed_topos:
            all_layers.update(topo.keys())
        all_layers = sorted(all_layers)

        # Per-layer comparison
        layer_results = {}
        for layer_idx in all_layers:
            v_sigs = [t.get(layer_idx) for t in vanilla_topos if layer_idx in t]
            g_sigs = [t.get(layer_idx) for t in governed_topos if layer_idx in t]

            if v_sigs and g_sigs:
                layer_results[layer_idx] = self._compare_layer(
                    layer_idx, v_sigs, g_sigs
                )

        # Aggregate statistics
        v_entropies = [s["entropy"] for t in vanilla_topos for s in t.values()]
        g_entropies = [s["entropy"] for t in governed_topos for s in t.values()]

        # T-tests
        if len(v_entropies) >= 2 and len(g_entropies) >= 2:
            entropy_t, entropy_p = stats.ttest_ind(v_entropies, g_entropies)
            entropy_ttest = {
                "statistic": float(entropy_t),
                "pvalue": float(entropy_p),
            }
            entropy_effect = self._cohens_d(v_entropies, g_entropies)
        else:
            entropy_ttest = {"statistic": 0.0, "pvalue": 1.0}
            entropy_effect = 0.0

        # Betti number tests (per dimension)
        betti_ttests = {}
        betti_effects = {}
        avg_betti_diffs = {}
        avg_pers_diffs = {}

        for dim in range(3):
            v_betti = [
                s["betti"][dim]
                for t in vanilla_topos
                for s in t.values()
                if len(s["betti"]) > dim
            ]
            g_betti = [
                s["betti"][dim]
                for t in governed_topos
                for s in t.values()
                if len(s["betti"]) > dim
            ]

            if len(v_betti) >= 2 and len(g_betti) >= 2:
                t_stat, p_val = stats.ttest_ind(v_betti, g_betti)
                betti_ttests[dim] = {
                    "statistic": float(t_stat),
                    "pvalue": float(p_val),
                }
                betti_effects[dim] = self._cohens_d(v_betti, g_betti)
                avg_betti_diffs[dim] = float(np.mean(g_betti) - np.mean(v_betti))
            else:
                betti_ttests[dim] = {"statistic": 0.0, "pvalue": 1.0}
                betti_effects[dim] = 0.0
                avg_betti_diffs[dim] = 0.0

            # Persistence comparison
            v_pers = [
                s["max_persistence"][dim]
                for t in vanilla_topos
                for s in t.values()
                if len(s.get("max_persistence", [])) > dim
            ]
            g_pers = [
                s["max_persistence"][dim]
                for t in governed_topos
                for s in t.values()
                if len(s.get("max_persistence", [])) > dim
            ]
            if v_pers and g_pers:
                avg_pers_diffs[dim] = float(np.mean(g_pers) - np.mean(v_pers))
            else:
                avg_pers_diffs[dim] = 0.0

        prompt = vanilla_results[0]["prompt"] if vanilla_results else "unknown"

        result = ComparisonResult(
            prompt=prompt,
            condition_a=condition_a,
            condition_b=condition_b,
            n_vanilla_runs=len(vanilla_results),
            n_governed_runs=len(governed_results),
            layer_results=layer_results,
            avg_betti_diff=avg_betti_diffs,
            avg_entropy_diff=float(
                np.mean(g_entropies) - np.mean(v_entropies)
            ) if g_entropies and v_entropies else 0.0,
            avg_persistence_diff=avg_pers_diffs,
            entropy_ttest=entropy_ttest,
            betti_ttest=betti_ttests,
            entropy_effect_size=entropy_effect,
            betti_effect_sizes=betti_effects,
        )

        self.results.append(result)
        return result

    def _extract_topology(self, results: list) -> list:
        """Extract topology dicts from runner results."""
        topos = []
        for result in results:
            for topo_entry in result.get("topology", []):
                sigs = topo_entry.get("signatures", {})
                # Convert string keys back to ints
                topos.append({int(k): v for k, v in sigs.items()})
        return topos

    def _compare_layer(
        self, layer_idx: int, vanilla_sigs: list, governed_sigs: list
    ) -> LayerComparison:
        """Compare topology for a single layer."""
        v_betti = np.array([s["betti"] for s in vanilla_sigs])
        g_betti = np.array([s["betti"] for s in governed_sigs])

        v_entropy = [s["entropy"] for s in vanilla_sigs]
        g_entropy = [s["entropy"] for s in governed_sigs]

        v_pers = np.array([s.get("max_persistence", [0, 0, 0]) for s in vanilla_sigs])
        g_pers = np.array([s.get("max_persistence", [0, 0, 0]) for s in governed_sigs])

        # Significance test on entropy
        if len(v_entropy) >= 2 and len(g_entropy) >= 2:
            _, p_val = stats.ttest_ind(v_entropy, g_entropy)
        else:
            p_val = 1.0

        return LayerComparison(
            layer_idx=layer_idx,
            vanilla_betti_mean=v_betti.mean(axis=0).tolist(),
            governed_betti_mean=g_betti.mean(axis=0).tolist(),
            betti_diff=(g_betti.mean(axis=0) - v_betti.mean(axis=0)).tolist(),
            vanilla_entropy_mean=float(np.mean(v_entropy)),
            governed_entropy_mean=float(np.mean(g_entropy)),
            entropy_diff=float(np.mean(g_entropy) - np.mean(v_entropy)),
            vanilla_max_pers_mean=v_pers.mean(axis=0).tolist(),
            governed_max_pers_mean=g_pers.mean(axis=0).tolist(),
            max_pers_diff=(g_pers.mean(axis=0) - v_pers.mean(axis=0)).tolist(),
            significant=p_val < 0.05,
            p_value=float(p_val),
        )

    def _cohens_d(self, group1: list, group2: list) -> float:
        """
        Compute Cohen's d effect size.

        Guards against degenerate cases where all values are nearly
        identical (e.g., all 9 tracked layers share the same embedding
        vector, producing near-zero within-group variance).  Uses a
        relative threshold: if pooled_std is smaller than 1 % of the
        grand mean, the groups are effectively identical and we return 0.
        Clamps the final value to [-10, 10] so pathological cases don't
        dominate summary tables.
        """
        n1, n2 = len(group1), len(group2)
        if n1 < 2 or n2 < 2:
            return 0.0

        mean1, mean2 = np.mean(group1), np.mean(group2)
        var1, var2 = np.var(group1, ddof=1), np.var(group2, ddof=1)

        pooled_std = np.sqrt(((n1 - 1) * var1 + (n2 - 1) * var2) / (n1 + n2 - 2))

        # Absolute floor
        if pooled_std < 1e-8:
            return 0.0

        # Relative floor: std < 1% of grand mean → treat as degenerate
        grand_mean = abs((mean1 + mean2) / 2.0)
        if grand_mean > 1e-8 and pooled_std < 0.01 * grand_mean:
            return 0.0

        d = float((mean2 - mean1) / pooled_std)
        # Clamp to a sane range — values beyond ±10 are statistically
        # uninterpretable and almost always signal a measurement artifact
        return float(np.clip(d, -10.0, 10.0))

    def print_summary(self, result: ComparisonResult = None):
        """Print a human-readable summary."""
        r = result or (self.results[-1] if self.results else None)
        if not r:
            print("No results to summarize")
            return

        label_a = r.condition_a.upper()
        label_b = r.condition_b.upper()
        header = f"TOPOLOGICAL COMPARISON: {label_a} vs {label_b}"
        print("\n" + "=" * 70)
        print(header)
        print("=" * 70)
        print(f"Prompt: {r.prompt[:80]}...")
        print(f"Runs: {r.n_vanilla_runs} {r.condition_a}, {r.n_governed_runs} {r.condition_b}")
        print()

        print("AGGREGATE RESULTS:")
        print(f"  Entropy difference: {r.avg_entropy_diff:+.4f} "
              f"(effect size d={r.entropy_effect_size:.3f}, "
              f"p={r.entropy_ttest['pvalue']:.4f})")

        for dim in range(3):
            d = r.betti_effect_sizes.get(dim, 0)
            p = r.betti_ttest.get(dim, {}).get("pvalue", 1.0)
            diff = r.avg_betti_diff.get(dim, 0)
            print(f"  H{dim} Betti diff: {diff:+.2f} "
                  f"(d={d:.3f}, p={p:.4f})")

        print()
        print("PER-LAYER RESULTS:")
        for layer_idx in sorted(r.layer_results.keys()):
            lr = r.layer_results[layer_idx]
            sig = "*" if lr.significant else " "
            print(f"  Layer {layer_idx:2d}: entropy diff={lr.entropy_diff:+.4f} "
                  f"betti_diff={[f'{d:+.1f}' for d in lr.betti_diff]} "
                  f"p={lr.p_value:.4f} {sig}")

        print()
        sig_layers = [
            idx for idx, lr in r.layer_results.items() if lr.significant
        ]
        if sig_layers:
            print(f"Significant layers (p<0.05): {sig_layers}")
        else:
            print("No layers reached statistical significance")

        print("=" * 70)

    def save_results(self, result: ComparisonResult = None, path: str = None):
        """Save comparison results to JSON."""
        r = result or (self.results[-1] if self.results else None)
        if not r:
            return

        if path is None:
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            path = str(LOG_DIR / f"comparison_{timestamp}.json")

        data = {
            "prompt": r.prompt,
            "n_vanilla_runs": r.n_vanilla_runs,
            "n_governed_runs": r.n_governed_runs,
            "avg_betti_diff": r.avg_betti_diff,
            "avg_entropy_diff": r.avg_entropy_diff,
            "avg_persistence_diff": r.avg_persistence_diff,
            "entropy_ttest": r.entropy_ttest,
            "betti_ttest": {str(k): v for k, v in r.betti_ttest.items()},
            "entropy_effect_size": r.entropy_effect_size,
            "betti_effect_sizes": {str(k): v for k, v in r.betti_effect_sizes.items()},
            "layer_results": {
                str(k): {
                    "entropy_diff": v.entropy_diff,
                    "betti_diff": v.betti_diff,
                    "significant": v.significant,
                    "p_value": v.p_value,
                }
                for k, v in r.layer_results.items()
            },
        }

        with open(path, "w") as f:
            json.dump(data, f, indent=2)
        print(f"[COMPARATOR] Results saved to {path}")
