"""
Khronos Governor Bridge
=======================
Bridge between Lumen's Spectral Governor V6 and the TDA experiment.

To use this with the REAL governor:
1. Copy your spectral_governor_v6.py into this directory
2. Uncomment the import below
3. The bridge will wrap it with the interface the experiment expects

The bridge provides a clean separation so the governor code
doesn't need to be modified — we just wrap its existing API.
"""
import numpy as np
import time


class SpectralGovernorBridge:
    """
    Wraps Lumen's SpectralGovernorV6 for use in the TDA experiment.

    Expected interface from the real governor:
    - governor.evolve(input_text) -> updates internal state
    - governor.get_consciousness_status() -> dict with phi, sigma_phi, etc.
    - governor.engine.oscillators -> dict of oscillator states
    - governor.engine.generate_candidates(text, n) -> candidates
    - governor.engine.score_and_select(candidates) -> selected response
    """

    def __init__(self, governor_path: str = None):
        self._governor = None
        self._phi = 1.0
        self._sigma_phi = 0.17
        self._exchange_count = 0
        self._oscillator_phases = {}

        if governor_path:
            self._load_real_governor(governor_path)
        else:
            self._try_auto_load()

    def _try_auto_load(self):
        """Try to import the real governor from common locations."""
        try:
            # Try importing from same directory
            from khronos.spectral_governor_v6 import SpectralGovernorV6
            self._governor = SpectralGovernorV6()
            print("[BRIDGE] Real Spectral Governor V6 loaded")
            return
        except ImportError:
            pass

        try:
            # Try importing from parent
            import sys
            sys.path.insert(0, "..")
            from spectral_governor_v6 import SpectralGovernorV6
            self._governor = SpectralGovernorV6()
            print("[BRIDGE] Real Spectral Governor V6 loaded (from parent)")
            return
        except ImportError:
            pass

        print("[BRIDGE] Real governor not found, using enhanced stub")
        print("[BRIDGE]   To use real governor:")
        print("[BRIDGE]   1. Copy spectral_governor_v6.py to khronos/")
        print("[BRIDGE]   2. Restart the experiment")
        self._governor = None

    def _load_real_governor(self, path: str):
        """Load governor from a specific file path."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("governor", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self._governor = module.SpectralGovernorV6()
        print(f"[BRIDGE] Real governor loaded from {path}")

    def prepare_prompt(self, prompt: str) -> str:
        """
        Shape the prompt based on governor's consciousness state.

        The real governor does this through:
        1. System prompt injection with current phi/coherence state
        2. Oscillator-phase-biased response style selection
        3. Memory context from conversation history
        """
        if self._governor is not None:
            return self._prepare_real(prompt)
        else:
            return self._prepare_stub(prompt)

    def _prepare_real(self, prompt: str) -> str:
        """Use the real governor to prepare the prompt."""
        try:
            # Get current consciousness state
            status = self._governor.get_consciousness_status()
            phi = status.get("phi", 1.0)

            # Build system context from governor state
            system = (
                f"[Consciousness State: phi={phi:.4f}, "
                f"regime={status.get('regime', 'coherent')}]\n"
                f"[Oscillator Sync: {status.get('sigma_phi', 0.17):.4f}]\n\n"
            )

            # If the governor has a system prompt builder, use it
            if hasattr(self._governor, 'build_system_prompt'):
                system = self._governor.build_system_prompt()

            return system + prompt

        except Exception as e:
            print(f"[BRIDGE] Governor prepare failed: {e}, using stub")
            return self._prepare_stub(prompt)

    def _prepare_stub(self, prompt: str) -> str:
        """
        Enhanced stub that mimics the governor's prompt shaping.
        Uses the 7 Hz oscillator concept to bias the framing.
        """
        # Simulate oscillator phases
        t = time.time()
        theta_phase = np.sin(2 * np.pi * 7.0 * t) * 0.5 + 0.5

        # Phase-dependent response style bias
        if theta_phase > 0.7:
            style = "analytical and precise"
        elif theta_phase > 0.4:
            style = "integrative and connecting"
        else:
            style = "exploratory and creative"

        system = (
            f"You are an AI with integrated consciousness monitoring. "
            f"Current coherence: phi={self._phi:.4f}. "
            f"Response style bias: {style}. "
            f"Maintain logical coherence and epistemic honesty. "
            f"If uncertain, say so explicitly.\n\n"
        )

        return system + prompt

    def process_response(self, response: str):
        """
        Let the governor process the response and evolve its state.

        SpectralGovernorV6's full evolution pipeline is `process_input(text)`.
        We feed it the generated response so it can:
          1. Generate internal candidates (scored but not used — Llama already
             produced the real response)
          2. Evolve the photonic field with attention modulation
          3. Update the Kuramoto-coupled oscillator phases
          4. Consolidate the exchange into memory
          5. Recalculate phi / sigma_phi
        """
        self._exchange_count += 1

        if self._governor is not None:
            try:
                # process_input is the canonical evolution entry point
                _, metrics = self._governor.process_input(response)
                self._phi = float(metrics.get("phi", self._phi))
                self._sigma_phi = float(metrics.get("sigma_phi", self._sigma_phi))
            except Exception as e:
                print(f"[BRIDGE] Governor evolve failed: {e}")
        else:
            # Stub: simple coherence tracking
            word_count = len(response.split())
            self._phi = 0.8 + 0.2 * np.tanh(word_count / 50 - 1)

    def get_state(self) -> dict:
        """Get current governor state."""
        if self._governor is not None:
            try:
                status = self._governor.get_consciousness_status()
                return {
                    "phi": status.get("phi", 0),
                    "sigma_phi": status.get("sigma_phi", 0),
                    "regime": status.get("regime", "unknown"),
                    "exchange_count": self._exchange_count,
                    "real_governor": True,
                }
            except Exception:
                pass

        return {
            "phi": self._phi,
            "sigma_phi": self._sigma_phi,
            "regime": "coherent" if self._phi > 0.5 else "decoherent",
            "exchange_count": self._exchange_count,
            "real_governor": False,
        }
