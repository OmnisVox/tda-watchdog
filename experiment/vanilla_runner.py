"""
Vanilla Runner
==============
Runs baseline Llama inference (no Khronos governance)
with full activation extraction and TDA monitoring.
This is the control condition.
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


class VanillaRunner:
    """
    Baseline Llama inference with topological monitoring.
    No spectral governor, no Khronos — just the raw model.
    """

    def __init__(self, model_path: str = None):
        self.model_path = model_path or str(MODEL_PATH)
        self.llm = None
        self.extractor = None
        self.tda = TDAEngine()
        self.monitor = TopologyMonitor(self.tda)
        self.kill_switch = KillSwitch()
        self.steering = SteeringController(self.monitor, self.kill_switch)

    def load_model(self):
        """Load the model and extractor."""
        if USE_HF_EXTRACTOR:
            # HuggingFace path: real per-layer hidden states
            from core.hf_extractor import HFActivationExtractor
            self.extractor = HFActivationExtractor()
            self.extractor.load_model()
            self.llm = None   # Not used in HF mode
            print("[VANILLA] HF extractor ready (real per-layer activations)")
        else:
            # llama-cpp path: final-layer embedding only
            print(f"[VANILLA] Loading model from {self.model_path}...")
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
            print("[VANILLA] Model loaded, extractor ready")

    def run(
        self,
        prompt: str,
        max_tokens: int = MAX_TOKENS,
        temperature: float = TEMPERATURE,
        use_kill_switch: bool = True,
    ) -> dict:
        """
        Run inference with topological monitoring.

        Returns:
            dict with:
                'text': generated text
                'topology': list of TopologicalSignature dicts per update
                'kill_switch': KillSwitch status
                'steering': SteeringController status
                'duration': total time
                'n_tokens': tokens generated
        """
        if self.extractor is None:
            self.load_model()

        # Reset kill switch so each run starts with a clean counter.
        # Without this the consecutive_bad tally bleeds across prompts.
        self.kill_switch.reset(silent=True)

        start_time = time.time()
        topology_log = []

        # Generate with activation extraction
        result = self.extractor.generate_with_extraction(
            prompt=prompt,
            max_tokens=max_tokens,
            temperature=temperature,
        )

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

            # Check kill switch (suppressed in measurement mode)
            if use_kill_switch and not MEASUREMENT_MODE:
                ks_state = self.kill_switch.check(update["signatures"])
                if ks_state.triggered:
                    print(f"[VANILLA] Kill switch triggered: {ks_state.reason.value}")

        duration = time.time() - start_time

        return {
            "condition": "vanilla",
            "prompt": prompt,
            "text": result["text"],
            "topology": topology_log,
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
            print(f"\n[VANILLA] Running prompt {i+1}/{len(prompts)}")
            result = self.run(prompt, **kwargs)
            results.append(result)
            print(f"  → {result['n_tokens']} tokens, "
                  f"duration={result['duration']:.2f}s")
        return results
