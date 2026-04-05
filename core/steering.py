"""
Steering Controller
===================
When topology drifts toward a bad basin, the steering controller
intervenes BEFORE the kill switch fires by penalizing the detected
bad basin so that any perturbation naturally flows away from it.

If the topology is already too degraded for steering to help,
the kill switch fires and blocks output entirely.

On clean delivery, the full landscape resets: baselines refresh,
escalation zeroes out, and the monitor starts fresh.

Control flow:
    monitor detects drift → steer with basin penalty
    topology recovers    → clean delivery, full reset
    topology degrades    → kill switch blocks output
    kill fires           → rollback to snapshot, retry with penalty
    retry succeeds       → clean delivery, full reset
    retry fails          → escalate strategy, try again (up to hard reset)

Basin Penalization:
    When we detect which topological feature triggered the alert
    (e.g., Betti-0 spike at layer 16), we record that region of
    topology space as a "penalty basin." Subsequent steering moves
    add a repulsive term that pushes the context away from configurations
    that would reproduce that topological signature.

    In practice this means:
    - If fragmentation was the trigger → inject structure-enforcing context
      AND bias temperature downward (less randomness = fewer fragments)
    - If collapse was the trigger → inject elaboration prompts
      AND bias temperature upward (more exploration = more structure)
    - If chaos was the trigger → inject focus prompts
      AND reset to a known-good seed
"""
import numpy as np
import time
from dataclasses import dataclass, field
from typing import Optional

from config import (
    MAX_ROLLBACK_DEPTH,
    STEER_PERTURBATION_SCALE,
    STEER_TEMP_BOOST,
)


@dataclass
class BasinPenalty:
    """
    A recorded bad basin in topology space.
    Used to repel future steering away from the same failure mode.
    """
    kill_reason: str
    layer_idx: int              # Which layer was worst
    betti_signature: list       # Betti numbers at trigger time
    entropy_at_trigger: float   # Entropy at trigger time
    timestamp: float
    strength: float = 1.0       # Decays over time

    def decay(self, half_life: float = 60.0):
        """Decay penalty strength over time."""
        age = time.time() - self.timestamp
        self.strength = 2 ** (-age / half_life)


@dataclass
class SteeringEvent:
    """Record of a steering intervention."""
    timestamp: float
    rollback_depth: int
    strategy: str
    kill_reason: str
    pre_entropy: float
    basin_penalties_active: int = 0
    post_entropy: float = 0.0
    success: bool = False


@dataclass
class SteeringState:
    """Current state of the steering controller."""
    events: list = field(default_factory=list)
    basin_penalties: list = field(default_factory=list)
    total_steers: int = 0
    total_successes: int = 0
    total_failures: int = 0
    last_steer_time: float = 0.0
    current_temp_boost: float = 0.0


class SteeringController:
    """
    Manages basin-penalized steering and rollback for escaping
    bad topological basins during inference.

    The key improvement over naive steering: we don't just perturb
    randomly. We record WHERE in topology space the failure occurred
    and add a repulsive gradient that pushes future generations
    away from that specific failure mode.
    """

    def __init__(self, monitor=None, kill_switch=None):
        self.monitor = monitor
        self.kill_switch = kill_switch
        self.state = SteeringState()
        self._escalation_level = 0
        self._penalty_half_life = 120.0  # Penalties decay over 2 minutes
        print("[STEERING] Controller initialized with basin penalization")

    # ─── Basin Penalization ──────────────────────────────────────────

    def record_bad_basin(self, kill_reason: str, signatures: dict):
        """
        Record a bad topological basin for future avoidance.
        Called when drift is detected or kill switch fires.
        """
        worst_layer = -1
        worst_score = -1

        for layer_idx, sig in signatures.items():
            if hasattr(sig, 'entropy'):
                score = sig.entropy
                betti = sig.betti
            else:
                score = sig.get("entropy", 0)
                betti = sig.get("betti", [0, 0, 0])

            if score > worst_score:
                worst_score = score
                worst_layer = layer_idx
                worst_betti = betti if isinstance(betti, list) else list(betti)

        if worst_layer < 0:
            return

        penalty = BasinPenalty(
            kill_reason=kill_reason,
            layer_idx=worst_layer,
            betti_signature=worst_betti,
            entropy_at_trigger=worst_score,
            timestamp=time.time(),
        )
        self.state.basin_penalties.append(penalty)
        self._prune_penalties()

        print(f"[STEERING] Basin recorded: {kill_reason} at layer {worst_layer} "
              f"(entropy={worst_score:.3f}, betti={worst_betti})")

    def _prune_penalties(self):
        """Remove decayed penalties."""
        for p in self.state.basin_penalties:
            p.decay(self._penalty_half_life)
        self.state.basin_penalties = [
            p for p in self.state.basin_penalties if p.strength > 0.05
        ]

    def _get_active_penalties(self) -> list:
        self._prune_penalties()
        return self.state.basin_penalties

    def _compute_penalty_direction(self, kill_reason: str) -> dict:
        """
        Compute the steering direction that moves AWAY from
        all recorded bad basins matching this failure mode.

        Returns adjustment parameters:
        - temperature_delta: + for more exploration, - for more focus
        - context_bias: what kind of prompt injection to use
        - avoid_layers: which layers to be extra careful about
        """
        active = self._get_active_penalties()
        matching = [p for p in active if p.kill_reason == kill_reason]

        if not matching:
            return self._default_direction(kill_reason)

        worst_layers = [p.layer_idx for p in matching]
        total_strength = sum(p.strength for p in matching)

        # Direction is OPPOSITE to the failure mode
        if kill_reason == "fragmentation":
            # Too many disconnected components
            # → reduce temperature, inject structure
            return {
                "temperature_delta": -STEER_TEMP_BOOST * min(total_strength, 2.0),
                "context_bias": "structure",
                "avoid_layers": worst_layers,
                "injection": (
                    "\n[Maintain tightly connected reasoning. Each claim must "
                    "follow logically from the previous. No disconnected assertions.]\n"
                ),
            }

        elif kill_reason == "collapse":
            # Loss of topological structure
            # → increase temperature, inject elaboration
            return {
                "temperature_delta": STEER_TEMP_BOOST * min(total_strength, 2.0),
                "context_bias": "elaborate",
                "avoid_layers": worst_layers,
                "injection": (
                    "\n[Develop each point with specific detail and evidence. "
                    "Avoid generic or surface-level statements.]\n"
                ),
            }

        elif kill_reason == "chaos":
            # Uniformly distributed persistence (noise)
            # → reset temperature, inject focus
            return {
                "temperature_delta": -STEER_TEMP_BOOST * 0.5,
                "context_bias": "focus",
                "avoid_layers": worst_layers,
                "injection": (
                    "\n[Focus precisely on the core question. Provide a clear, "
                    "structured answer. Avoid tangents.]\n"
                ),
            }

        return self._default_direction(kill_reason)

    def _default_direction(self, kill_reason: str) -> dict:
        return {
            "temperature_delta": STEER_TEMP_BOOST,
            "context_bias": "general",
            "avoid_layers": [],
            "injection": (
                "\n[Ensure response is coherent, specific, and well-structured.]\n"
            ),
        }

    # ─── Pre-Kill Steering (drift detected but not fatal) ───────────

    def steer_away_from_basin(
        self,
        current_signatures: dict,
        drift_reason: str,
    ) -> dict:
        """
        Called when the monitor detects drift BEFORE it's fatal.
        Applies a gentle correction penalized away from known bad basins.
        """
        self.state.total_steers += 1
        self.state.last_steer_time = time.time()

        self.record_bad_basin(drift_reason, current_signatures)
        direction = self._compute_penalty_direction(drift_reason)

        avg_entropy = np.mean([
            (s.entropy if hasattr(s, 'entropy') else s.get("entropy", 0))
            for s in current_signatures.values()
        ]) if current_signatures else 0.0

        event = SteeringEvent(
            timestamp=time.time(),
            rollback_depth=0,
            strategy="basin_penalized_steer",
            kill_reason=drift_reason,
            pre_entropy=avg_entropy,
            basin_penalties_active=len(self._get_active_penalties()),
        )
        self.state.events.append(event)

        return {
            "strategy": "basin_penalized_steer",
            "temperature_delta": direction["temperature_delta"],
            "injection": direction["injection"],
            "avoid_layers": direction["avoid_layers"],
            "rollback_depth": 0,
            "reason": (
                f"Pre-kill steer: {drift_reason}, "
                f"{len(self._get_active_penalties())} basins penalized"
            ),
        }

    # ─── Post-Kill Intervention (kill switch already fired) ──────────

    def plan_intervention(
        self,
        current_signatures: dict,
        kill_reason: str,
    ) -> dict:
        """
        Called after the kill switch fires.
        Plans a rollback + penalized retry.
        """
        self.state.total_steers += 1
        self.state.last_steer_time = time.time()

        self.record_bad_basin(kill_reason, current_signatures)

        avg_entropy = np.mean([
            (s.entropy if hasattr(s, 'entropy') else s.get("entropy", 0))
            for s in current_signatures.values()
        ]) if current_signatures else 0.0

        if self._escalation_level == 0:
            action = self._strategy_rollback_and_steer(kill_reason, avg_entropy)
        elif self._escalation_level == 1:
            action = self._strategy_deep_rollback(kill_reason, avg_entropy)
        else:
            action = self._strategy_hard_reset(kill_reason, avg_entropy)

        event = SteeringEvent(
            timestamp=time.time(),
            rollback_depth=action.get("rollback_depth", 0),
            strategy=action["strategy"],
            kill_reason=kill_reason,
            pre_entropy=avg_entropy,
            basin_penalties_active=len(self._get_active_penalties()),
        )
        self.state.events.append(event)

        self._escalation_level = min(self._escalation_level + 1, 3)
        return action

    def _strategy_rollback_and_steer(self, reason: str, entropy: float) -> dict:
        direction = self._compute_penalty_direction(reason)
        snapshot = self.monitor.get_snapshot(n_back=1) if self.monitor else None

        return {
            "strategy": "rollback_and_steer",
            "rollback_depth": 1,
            "snapshot": snapshot,
            "temperature_delta": direction["temperature_delta"],
            "injection": direction["injection"],
            "avoid_layers": direction["avoid_layers"],
            "reason": f"Rollback 1 + penalized steer for {reason}",
        }

    def _strategy_deep_rollback(self, reason: str, entropy: float) -> dict:
        direction = self._compute_penalty_direction(reason)
        depth = min(self._escalation_level + 1, MAX_ROLLBACK_DEPTH)
        snapshot = self.monitor.get_snapshot(n_back=depth) if self.monitor else None

        return {
            "strategy": "deep_rollback",
            "rollback_depth": depth,
            "snapshot": snapshot,
            "temperature_delta": direction["temperature_delta"] * 1.5,
            "injection": direction["injection"],
            "avoid_layers": direction["avoid_layers"],
            "reason": f"Deep rollback ({depth} snapshots) for {reason}",
        }

    def _strategy_hard_reset(self, reason: str, entropy: float) -> dict:
        return {
            "strategy": "hard_reset",
            "rollback_depth": MAX_ROLLBACK_DEPTH,
            "temperature_delta": 0,
            "clear_kv_cache": True,
            "injection": "",
            "avoid_layers": [],
            "reason": f"Hard reset after escalation {self._escalation_level}",
        }

    # ─── Clean Delivery Reset ────────────────────────────────────────

    def clean_delivery_reset(self):
        """
        Called when a clean response is successfully delivered.
        Resets the entire steering landscape:
        - Escalation back to 0
        - Kill switch reset
        - Basin penalties preserved (they decay naturally)
        - Monitor can refresh baselines
        """
        self.state.total_successes += 1
        self._escalation_level = 0
        self.state.current_temp_boost = 0.0

        if self.state.events:
            self.state.events[-1].success = True

        if self.kill_switch:
            self.kill_switch.reset()

        if self.monitor and hasattr(self.monitor, 'refresh_baselines'):
            self.monitor.refresh_baselines()

        print("[STEERING] Clean delivery — full landscape reset")

    def report_failure(self):
        """Called when topology stays bad after steering."""
        self.state.total_failures += 1
        self._escalation_level = min(self._escalation_level + 1, 3)
        if self.state.events:
            self.state.events[-1].success = False
        print(f"[STEERING] Intervention failed, escalation={self._escalation_level}")

    def get_status(self) -> dict:
        active_penalties = self._get_active_penalties()
        return {
            "total_steers": self.state.total_steers,
            "total_successes": self.state.total_successes,
            "total_failures": self.state.total_failures,
            "escalation_level": self._escalation_level,
            "current_temp_boost": self.state.current_temp_boost,
            "active_basin_penalties": len(active_penalties),
            "penalty_reasons": list(set(p.kill_reason for p in active_penalties)),
            "recent_events": [
                {
                    "timestamp": e.timestamp,
                    "strategy": e.strategy,
                    "kill_reason": e.kill_reason,
                    "success": e.success,
                    "basins_active": e.basin_penalties_active,
                }
                for e in self.state.events[-10:]
            ],
        }
