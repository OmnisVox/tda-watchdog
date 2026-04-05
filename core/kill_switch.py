"""
Kill Switch
===========
Safety gate that monitors topological signatures and blocks
output before it reaches the user if the activation topology
indicates confabulation, collapse, or chaotic drift.

Three detection modes:
1. Fragmentation — Betti-0 spike (too many disconnected components)
2. Collapse — H1 persistence drop (loss of meaningful structure)
3. Chaos — Entropy spike (uniformly distributed persistence = noise)

The kill switch maintains a consecutive-bad-reading counter.
A single bad reading could be noise. Multiple consecutive bad
readings mean the model is in a bad basin.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
import time

from config import (
    KILL_BETTI0_MAX,
    KILL_H1_PERSISTENCE_MIN,
    KILL_ENTROPY_MAX,
    KILL_CONSECUTIVE_THRESHOLD,
)
from .tda_engine import TopologicalSignature


class KillReason(Enum):
    NONE = "none"
    FRAGMENTATION = "fragmentation"  # Betti-0 too high
    COLLAPSE = "collapse"            # H1 persistence too low
    CHAOS = "chaos"                  # Entropy too high
    MULTI = "multiple"               # Multiple triggers


@dataclass
class KillSwitchState:
    """Current state of the kill switch."""
    armed: bool = True
    triggered: bool = False
    reason: KillReason = KillReason.NONE
    consecutive_bad: int = 0
    last_check_time: float = 0.0

    # Per-check diagnostics
    checks: list = field(default_factory=list)

    # Lifetime stats
    total_checks: int = 0
    total_kills: int = 0
    total_near_misses: int = 0  # Bad readings that didn't reach threshold


class KillSwitch:
    """
    Topological kill switch for LLM output safety.

    Usage:
        ks = KillSwitch()

        # During inference, after each topology update:
        verdict = ks.check(signatures)

        if verdict.triggered:
            # DON'T send output to user
            # Instead, trigger rollback via SteeringController
            steering.rollback_and_steer(...)
        else:
            # Output is topologically safe
            send_to_user(response)
    """

    def __init__(self):
        self.state = KillSwitchState()
        print(f"[KILLSWITCH] Armed with thresholds: "
              f"betti0_max={KILL_BETTI0_MAX}, "
              f"h1_pers_min={KILL_H1_PERSISTENCE_MIN}, "
              f"entropy_max={KILL_ENTROPY_MAX}")

    def check(self, signatures: dict) -> KillSwitchState:
        """
        Check topological signatures against kill thresholds.

        Args:
            signatures: {layer_idx: TopologicalSignature}

        Returns:
            Updated KillSwitchState
        """
        if not self.state.armed:
            return self.state

        self.state.total_checks += 1
        self.state.last_check_time = time.time()

        # Check each layer, aggregate results
        bad_reasons = set()
        layer_reports = []

        for layer_idx, sig in signatures.items():
            report = self._check_single(sig)
            layer_reports.append(report)
            bad_reasons.update(report["reasons"])

        # Determine if this reading is "bad"
        is_bad = len(bad_reasons) > 0

        if is_bad:
            self.state.consecutive_bad += 1
            if self.state.consecutive_bad >= KILL_CONSECUTIVE_THRESHOLD:
                # KILL
                self.state.triggered = True
                if len(bad_reasons) > 1:
                    self.state.reason = KillReason.MULTI
                else:
                    self.state.reason = list(bad_reasons)[0]
                self.state.total_kills += 1
                print(f"[KILLSWITCH] *** TRIGGERED *** reason={self.state.reason.value} "
                      f"after {self.state.consecutive_bad} consecutive bad readings")
            else:
                self.state.total_near_misses += 1
        else:
            # Good reading resets the counter
            self.state.consecutive_bad = 0
            self.state.triggered = False
            self.state.reason = KillReason.NONE

        # Log check
        self.state.checks.append({
            "timestamp": time.time(),
            "is_bad": is_bad,
            "reasons": [r.value for r in bad_reasons],
            "consecutive_bad": self.state.consecutive_bad,
            "triggered": self.state.triggered,
        })

        # Keep only recent checks in memory
        if len(self.state.checks) > 200:
            self.state.checks = self.state.checks[-100:]

        return self.state

    def _check_single(self, sig: TopologicalSignature) -> dict:
        """Check a single layer's signature against thresholds."""
        reasons = set()
        details = {}

        # Check 1: Fragmentation (Betti-0 too high)
        b0 = sig.betti[0] if len(sig.betti) > 0 else 0
        if b0 > KILL_BETTI0_MAX:
            reasons.add(KillReason.FRAGMENTATION)
            details["fragmentation"] = {
                "betti0": b0,
                "threshold": KILL_BETTI0_MAX,
            }

        # Check 2: Collapse (H1 persistence too low)
        h1_max_pers = sig.max_persistence[1] if len(sig.max_persistence) > 1 else 0
        if sig.n_points >= 10 and h1_max_pers < KILL_H1_PERSISTENCE_MIN:
            reasons.add(KillReason.COLLAPSE)
            details["collapse"] = {
                "h1_max_persistence": h1_max_pers,
                "threshold": KILL_H1_PERSISTENCE_MIN,
            }

        # Check 3: Chaos (entropy too high)
        if sig.entropy > KILL_ENTROPY_MAX:
            reasons.add(KillReason.CHAOS)
            details["chaos"] = {
                "entropy": sig.entropy,
                "threshold": KILL_ENTROPY_MAX,
            }

        return {
            "layer_idx": sig.layer_idx,
            "reasons": reasons,
            "details": details,
        }

    def reset(self, silent: bool = False):
        """
        Reset kill switch state.

        Args:
            silent: If True, suppress the log message (use for
                    between-run housekeeping resets, not steering events).
        """
        self.state.triggered = False
        self.state.reason = KillReason.NONE
        self.state.consecutive_bad = 0
        if not silent:
            print("[KILLSWITCH] Reset after steering intervention")

    def arm(self):
        """Re-arm the kill switch."""
        self.state.armed = True
        print("[KILLSWITCH] Armed")

    def disarm(self):
        """Disarm for debugging/testing."""
        self.state.armed = False
        print("[KILLSWITCH] Disarmed (testing mode)")

    def get_status(self) -> dict:
        """Get current status for dashboard."""
        return {
            "armed": self.state.armed,
            "triggered": self.state.triggered,
            "reason": self.state.reason.value,
            "consecutive_bad": self.state.consecutive_bad,
            "total_checks": self.state.total_checks,
            "total_kills": self.state.total_kills,
            "total_near_misses": self.state.total_near_misses,
        }
