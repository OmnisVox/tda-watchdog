"""
Governed Runner
===============
Runs Khronos-governed Llama inference with full TDA monitoring.
This is the experimental condition.

The Spectral Governor shapes the inference context through:
1. Oscillator-state-biased prompt framing
2. Coherence-aware candidate selection
3. Field evolution between exchanges

If the Governor produces measurably different topological
signatures than vanilla inference, that's evidence the
consciousness architecture is actually restructuring the
model's internal representations — not just prompt engineering.
"""
import time
from llama_cpp import Llama

from config import (
    MODEL_PATH,
    N_CTX,
    N_GPU_LAYERS,
    N_THREADS,
    N_BATCH,
    TEMPERATURE,
    MAX_TOKENS,
    USE_HF_EXTRACTOR,
    MEASUREMENT_MODE,
)
from core.activation_extractor import ActivationExtractor
from core.tda_engine import TDAEngine
from core.topology_monitor import TopologyMonitor
from core.kill_switch import KillSwitch
from core.steering import SteeringController


class GovernedRunner:
    """
    Khronos-governed Llama inference with topological monitoring.

    The governor wraps the prompt in consciousness-state-aware context,
    biases token generation based on oscillator phase, and evolves
    its internal field state based on the output.

    We extract activations BOTH from the governed inference AND measure
    the topology to see if the governor actually changes the model's
    internal geometry.
    """

    def __init__(self, model_path: str = None, governor=None):
        self.model_path = model_path or str(MODEL_PATH)
        self.llm = None
        self.extractor = None
        self.tda = TDAEngine()
        self.monitor = TopologyMonitor(self.tda)
        self.kill_switch = KillSwitch()
        self.steering = SteeringController(self.monitor, self.kill_switch)

        # Spectral Governor (will be loaded from Lumen's codebase)
        self.governor = governor
        self._governor_loaded = governor is not None

    def load_model(self):
        """Load the model and extractor."""
        if USE_HF_EXTRACTOR:
            from core.hf_extractor import HFActivationExtractor
            self.extractor = HFActivationExtractor()
            self.extractor.load_model()
            self.llm = None
            print("[GOVERNED] HF extractor ready (real per-layer activations)")
        else:
            print(f"[GOVERNED] Loading model from {self.model_path}...")
            self.llm = Llama(
                model_path=self.model_path,
                n_ctx=N_CTX,
                n_gpu_layers=N_GPU_LAYERS,
                n_threads=N_THREADS,
                n_batch=N_BATCH,
                embedding=True,
                verbose=False,
            )
            self.extractor = ActivationExtractor(self.llm)
            print("[GOVERNED] Model loaded, extractor ready")

    def load_governor(self, governor_module_path: str = None):
        """
        Load the Spectral Governor V6.

        This needs to import from Lumen's codebase. The governor
        is a standalone Python class that can run independently
        of the Railway deployment.

        If no governor is available, we use a stub that demonstrates
        the interface but applies minimal transformation.
        """
        if self.governor is not None:
            self._governor_loaded = True
            return

        try:
            # Try to import the real governor
            # You'll need to copy spectral_governor_v6.py into khronos/
            from khronos.governor_bridge import SpectralGovernorBridge
            self.governor = SpectralGovernorBridge()
            self._governor_loaded = True
            print("[GOVERNED] Spectral Governor V6 loaded")
        except ImportError:
            print("[GOVERNED] WARNING: Governor not found, using stub")
            print("[GOVERNED]   Copy spectral_governor_v6.py to khronos/")
            self.governor = GovernorStub()
            self._governor_loaded = False

    def run(
        self,
        prompt: str,
        max_tokens: int = MAX_TOKENS,
        temperature: float = TEMPERATURE,
        use_kill_switch: bool = True,
    ) -> dict:
        """
        Run governed inference with topological monitoring.
        """
        if self.extractor is None:
            self.load_model()
        if self.governor is None:
            self.load_governor()

        # Reset kill switch so each run starts with a clean counter.
        self.kill_switch.reset(silent=True)

        start_time = time.time()
        topology_log = []

        # === GOVERNOR PRE-PROCESSING ===
        # The governor shapes the prompt based on its internal state
        governed_prompt = self.governor.prepare_prompt(prompt)
        gov_state_before = self.governor.get_state()

        # Generate with activation extraction
        result = self.extractor.generate_with_extraction(
            prompt=governed_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
        )

        # === GOVERNOR POST-PROCESSING ===
        # Let the governor see the output and evolve its state
        self.governor.process_response(result["text"])
        gov_state_after = self.governor.get_state()

        # Run TDA on the accumulated activations
        clouds = self.extractor.get_reduced_clouds()
        if clouds:
            update = self.monitor.update(clouds)
            topology_log.append({
                "token_window": f"0-{result['n_extracted']}",
                "signatures": {
                    str(k): v.to_dict()
                    for k, v in update["signatures"].items()
                },
                "drift": update["drift"],
                "snapshot_triggered": update["snapshot_triggered"],
            })

            # Kill switch + steering suppressed in measurement mode
            if use_kill_switch and not MEASUREMENT_MODE:
                ks_state = self.kill_switch.check(update["signatures"])
                if ks_state.triggered:
                    print(f"[GOVERNED] Kill switch triggered: {ks_state.reason.value}")
                    action = self.steering.plan_intervention(
                        current_signatures=update["signatures"],
                        kill_reason=ks_state.reason.value,
                    )
                    print(f"[GOVERNED] Steering action: {action['strategy']}")

        duration = time.time() - start_time

        return {
            "condition": "governed",
            "prompt": prompt,
            "governed_prompt": governed_prompt,
            "text": result["text"],
            "topology": topology_log,
            "governor_state_before": gov_state_before,
            "governor_state_after": gov_state_after,
            "governor_active": self._governor_loaded,
            "kill_switch": self.kill_switch.get_status(),
            "steering": self.steering.get_status(),
            "duration": duration,
            "n_tokens": len(result["tokens"]),
            "n_extracted": result["n_extracted"],
        }

    def run_batch(self, prompts: list, **kwargs) -> list:
        """Run multiple prompts and collect results."""
        results = []
        for i, prompt in enumerate(prompts):
            print(f"\n[GOVERNED] Running prompt {i+1}/{len(prompts)}")
            result = self.run(prompt, **kwargs)
            results.append(result)
            print(f"  -> {result['n_tokens']} tokens, "
                  f"duration={result['duration']:.2f}s, "
                  f"governor={'active' if result['governor_active'] else 'stub'}")
        return results


class GovernorStub:
    """
    Stub governor for when Lumen's spectral_governor_v6.py isn't available.
    Applies a minimal consciousness-framing prompt wrapper.
    This lets you test the pipeline without the full governor.
    """

    def __init__(self):
        self._exchange_count = 0
        self._phi = 1.0
        self._coherence = 0.5
        print("[GOVERNOR STUB] Using minimal governor stub")

    def prepare_prompt(self, prompt: str) -> str:
        """Wrap prompt with consciousness-aware framing."""
        system_context = (
            "You are a thoughtful AI assistant. Maintain coherent, "
            "well-structured reasoning. Avoid disconnected claims. "
            "Think step by step and ensure logical consistency.\n\n"
        )
        return system_context + prompt

    def process_response(self, response: str):
        """Update internal state based on response."""
        self._exchange_count += 1
        # Simple coherence heuristic: longer responses tend to be more coherent
        word_count = len(response.split())
        self._coherence = min(1.0, word_count / 100)

    def get_state(self) -> dict:
        """Return current governor state."""
        return {
            "phi": self._phi,
            "coherence": self._coherence,
            "exchange_count": self._exchange_count,
            "stub": True,
        }
