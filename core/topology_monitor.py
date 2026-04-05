"""
Topology Monitor
================
Real-time monitoring of topological state during inference.
Maintains a history of TopologicalSignatures, detects drift,
and triggers snapshots when significant topology changes occur.

This is the "memory" of the watchdog — it knows what "normal"
topology looks like and can detect when things go sideways.
"""
import json
import time
import numpy as np
from pathlib import Path
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from config import (
    MONITOR_INTERVAL,
    MONITOR_HISTORY_SIZE,
    SNAPSHOT_DRIFT_THRESHOLD,
    SNAPSHOT_DIR,
)
from .tda_engine import TDAEngine, TopologicalSignature


@dataclass
class MonitorState:
    """Current state of the topology monitor."""
    # Rolling history of signatures per layer
    history: dict = field(default_factory=dict)  # {layer_idx: deque of sigs}

    # Baseline signatures (computed from first N good readings)
    baselines: dict = field(default_factory=dict)  # {layer_idx: TopologicalSignature}

    # Drift scores over time
    drift_history: list = field(default_factory=list)

    # Snapshots (saved good states for rollback)
    snapshots: list = field(default_factory=list)

    # Counters
    total_readings: int = 0
    total_snapshots: int = 0


class TopologyMonitor:
    """
    Monitors topological signatures over time during inference.

    Workflow:
    1. Receive activation point clouds from ActivationExtractor
    2. Compute homology via TDAEngine
    3. Compare against baseline / recent history
    4. Detect drift, fragmentation, collapse
    5. Trigger snapshots at significant transitions
    6. Provide current state to KillSwitch and SteeringController
    """

    def __init__(self, tda_engine: TDAEngine = None):
        self.tda = tda_engine or TDAEngine()
        self.state = MonitorState()
        self._baseline_buffer_size = 10  # Readings to establish baseline
        self._latest_signatures = {}  # {layer_idx: most recent sig}
        print("[MONITOR] Topology monitor initialized")

    def update(self, layer_clouds: dict) -> dict:
        """
        Process new activation clouds and update monitoring state.

        Args:
            layer_clouds: {layer_idx: np.ndarray of shape (n_tokens, n_dims)}

        Returns:
            dict with:
                'signatures': {layer_idx: TopologicalSignature}
                'drift': {layer_idx: float}  (drift from baseline)
                'snapshot_triggered': bool
                'alert': str or None
        """
        signatures = {}
        drift_scores = {}
        alerts = []

        for layer_idx, cloud in layer_clouds.items():
            if cloud.shape[0] < 3:
                continue

            # Compute homology
            sig = self.tda.compute_homology(cloud, layer_idx)
            signatures[layer_idx] = sig
            self._latest_signatures[layer_idx] = sig

            # Initialize history deque for this layer
            if layer_idx not in self.state.history:
                self.state.history[layer_idx] = deque(
                    maxlen=MONITOR_HISTORY_SIZE
                )

            self.state.history[layer_idx].append(sig)

            # Compute drift from baseline
            drift = self._compute_drift(layer_idx, sig)
            drift_scores[layer_idx] = drift

            # Check if we should establish baseline
            if layer_idx not in self.state.baselines:
                if len(self.state.history[layer_idx]) >= self._baseline_buffer_size:
                    self._establish_baseline(layer_idx)

        # Record drift
        if drift_scores:
            avg_drift = np.mean(list(drift_scores.values()))
            self.state.drift_history.append({
                "timestamp": time.time(),
                "avg_drift": float(avg_drift),
                "per_layer": {str(k): float(v) for k, v in drift_scores.items()},
            })

            # Trigger snapshot if drift is significant
            snapshot_triggered = avg_drift > SNAPSHOT_DRIFT_THRESHOLD
            if snapshot_triggered:
                self._take_snapshot(signatures)
        else:
            snapshot_triggered = False

        self.state.total_readings += 1

        return {
            "signatures": signatures,
            "drift": drift_scores,
            "snapshot_triggered": snapshot_triggered,
            "alert": "; ".join(alerts) if alerts else None,
        }

    def _compute_drift(
        self, layer_idx: int, current: TopologicalSignature
    ) -> float:
        """
        Compute drift of current signature from baseline.
        Uses a combination of Betti number change and persistence distance.
        """
        if layer_idx not in self.state.baselines:
            return 0.0

        baseline = self.state.baselines[layer_idx]

        # Betti number drift (normalized)
        betti_drift = 0.0
        for dim in range(len(current.betti)):
            b_curr = current.betti[dim]
            b_base = baseline.betti[dim]
            if b_base > 0:
                betti_drift += abs(b_curr - b_base) / b_base
            elif b_curr > 0:
                betti_drift += 1.0

        betti_drift /= max(len(current.betti), 1)

        # Persistence drift (using bottleneck distance on H1)
        pers_drift = self.tda.bottleneck_distance(baseline, current, dim=1)

        # Entropy drift
        entropy_drift = abs(current.entropy - baseline.entropy) / max(
            baseline.entropy, 0.01
        )

        # Combined drift score (weighted)
        drift = 0.4 * betti_drift + 0.4 * pers_drift + 0.2 * entropy_drift

        return float(drift)

    def _establish_baseline(self, layer_idx: int):
        """
        Establish baseline topology from first N readings.
        Uses the median signature as the baseline (robust to outliers).
        """
        history = list(self.state.history[layer_idx])
        if not history:
            return

        # Use median Betti numbers
        all_betti = np.array([sig.betti for sig in history])
        median_betti = np.median(all_betti, axis=0).astype(int).tolist()

        # Use median persistence stats
        all_max_pers = np.array([sig.max_persistence for sig in history])
        all_mean_pers = np.array([sig.mean_persistence for sig in history])
        all_entropy = np.array([sig.entropy for sig in history])

        # Create baseline from medians
        baseline = TopologicalSignature(
            layer_idx=layer_idx,
            timestamp=time.time(),
            n_points=int(np.median([sig.n_points for sig in history])),
            betti=median_betti,
            diagrams=history[len(history) // 2].diagrams,  # Use middle reading
            max_persistence=np.median(all_max_pers, axis=0).tolist(),
            mean_persistence=np.median(all_mean_pers, axis=0).tolist(),
            total_persistence=np.median(
                [sig.total_persistence for sig in history], axis=0
            ).tolist(),
            n_features=np.median(
                [sig.n_features for sig in history], axis=0
            ).astype(int).tolist(),
            entropy=float(np.median(all_entropy)),
        )

        self.state.baselines[layer_idx] = baseline
        print(f"[MONITOR] Baseline established for layer {layer_idx}: "
              f"betti={median_betti}, entropy={baseline.entropy:.3f}")

    def _take_snapshot(self, signatures: dict):
        """Save a topological state snapshot for potential rollback."""
        snapshot = {
            "id": self.state.total_snapshots,
            "timestamp": time.time(),
            "reading_idx": self.state.total_readings,
            "signatures": {
                str(k): v.to_dict() for k, v in signatures.items()
            },
        }

        self.state.snapshots.append(snapshot)
        self.state.total_snapshots += 1

        # Save to disk
        snap_path = SNAPSHOT_DIR / f"snapshot_{snapshot['id']:04d}.json"
        try:
            with open(snap_path, "w") as f:
                json.dump(snapshot, f, indent=2, default=str)
        except Exception as e:
            print(f"[MONITOR] Warning: failed to save snapshot: {e}")

        # Keep only recent snapshots in memory
        if len(self.state.snapshots) > 20:
            self.state.snapshots = self.state.snapshots[-20:]

        print(f"[MONITOR] Snapshot #{snapshot['id']} saved "
              f"(drift triggered)")

    def get_latest(self) -> dict:
        """Get the most recent topological state for all layers."""
        return {
            layer_idx: sig.to_dict()
            for layer_idx, sig in self._latest_signatures.items()
        }

    def get_drift_history(self, n: int = 50) -> list:
        """Get recent drift history for plotting."""
        return self.state.drift_history[-n:]

    def get_last_good_snapshot(self) -> Optional[dict]:
        """Get the most recent snapshot (for rollback)."""
        if self.state.snapshots:
            return self.state.snapshots[-1]
        return None

    def get_snapshot(self, n_back: int = 1) -> Optional[dict]:
        """Get a snapshot N steps back from current."""
        idx = len(self.state.snapshots) - n_back
        if 0 <= idx < len(self.state.snapshots):
            return self.state.snapshots[idx]
        return None

    def refresh_baselines(self):
        """
        Called on clean delivery reset.
        Clears existing baselines so they're re-established
        from the next batch of readings. This ensures the
        baselines reflect the model's current healthy state
        rather than stale data from before a steering intervention.
        """
        self.state.baselines.clear()
        self.state.drift_history.clear()
        self._latest_signatures.clear()
        print("[MONITOR] Baselines cleared — will re-establish from next readings")
