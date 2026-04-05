"""
System Prompt Runner
====================
Runs Llama with a well-crafted system prompt but NO Spectral Governor.

This is the critical control condition that answers:
"Is the topology difference coming from the governor's dynamics,
or just from the fact that it writes a better system prompt?"

If this condition's topology matches governed → governor is just prompt engineering.
If this condition's topology matches vanilla → the system prompt alone doesn't help.
If all three are different → each layer adds measurable topological structure.

The system prompt here is designed to be AS GOOD AS POSSIBLE at
encouraging coherent, structured output — matching what the governor
injects as context. The key difference: no field evolution, no
oscillator dynamics, no phi tracking, no consciousness substrate.
Just words.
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


# This system prompt is intentionally strong — it should represent
# the BEST you could do with prompt engineering alone.
# It mirrors the kind of instructions the governor injects,
# but without any dynamic state or phi tracking.
SYSTEM_PROMPT = """You are a thoughtful, precise AI assistant with the following principles:

1. COHERENCE: Every statement must follow logically from previous statements. 
   Never make disconnected claims. If you change topics, explicitly bridge them.

2. EPISTEMIC HONESTY: Clearly distinguish between what you know, what you 
   believe, and what you're uncertain about. Say "I'm not sure" when appropriate.

3. STRUCTURE: Organize your thinking step by step. For complex questions, 
   break the problem down before attempting to solve it.

4. DEPTH: Avoid surface-level responses. Provide specific details, examples, 
   and evidence for your claims. Generic statements are insufficient.

5. SELF-MONITORING: If you notice your response drifting off-topic or 
   becoming repetitive, stop and refocus on the core question.

6. INTEGRATION: When multiple concepts are involved, explicitly describe 
   how they connect. Show the relationships, don't just list facts.

Respond with intellectual rigor and genuine engagement with the question."""


class SystemPromptRunner:
    """
    Llama inference with an optimized system prompt, no governor.
    
    This isolates the effect of prompt engineering from the spectral
    governor's dynamical system. Same model, same hardware, same
    TDA pipeline — the only difference is words vs. physics.
    """

    def __init__(self, model_path: str = None, system_prompt: str = None):
        self.model_path = model_path or str(MODEL_PATH)
        self.system_prompt = system_prompt or SYSTEM_PROMPT
        self.llm = None
        self.extractor = None
        self.tda = TDAEngine()
        self.monitor = TopologyMonitor(self.tda)
        self.kill_switch = KillSwitch()
        self.steering = SteeringController(self.monitor, self.kill_switch)

    def load_model(self):
        """Load the model and extractor."""
        if USE_HF_EXTRACTOR:
            from core.hf_extractor import HFActivationExtractor
            self.extractor = HFActivationExtractor()
            self.extractor.load_model()
            self.llm = None
            print("[SYSPROMPT] HF extractor ready (real per-layer activations)")
        else:
            print(f"[SYSPROMPT] Loading model from {self.model_path}...")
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
            print("[SYSPROMPT] Model loaded, extractor ready")

    def run(
        self,
        prompt: str,
        max_tokens: int = MAX_TOKENS,
        temperature: float = TEMPERATURE,
        use_kill_switch: bool = True,
    ) -> dict:
        """
        Run inference with system prompt + TDA monitoring.
        """
        if self.extractor is None:
            self.load_model()

        # Reset kill switch so each run starts with a clean counter.
        self.kill_switch.reset(silent=True)

        start_time = time.time()
        topology_log = []

        # Prepend system prompt to user prompt
        full_prompt = f"{self.system_prompt}\n\nUser: {prompt}\n\nAssistant:"

        # Generate with activation extraction
        result = self.extractor.generate_with_extraction(
            prompt=full_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
        )

        # Run TDA on accumulated activations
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

            if use_kill_switch and not MEASUREMENT_MODE:
                ks_state = self.kill_switch.check(update["signatures"])
                if ks_state.triggered:
                    print(f"[SYSPROMPT] Kill switch triggered: {ks_state.reason.value}")

        duration = time.time() - start_time

        return {
            "condition": "system_prompt",
            "prompt": prompt,
            "system_prompt_length": len(self.system_prompt),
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
            print(f"\n[SYSPROMPT] Running prompt {i+1}/{len(prompts)}")
            result = self.run(prompt, **kwargs)
            results.append(result)
            print(f"  → {result['n_tokens']} tokens, "
                  f"duration={result['duration']:.2f}s")
        return results
