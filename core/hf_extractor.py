"""
HuggingFace Activation Extractor
=================================
Uses HuggingFace Transformers with output_hidden_states=True to capture
genuine per-layer hidden states from every transformer block.

This replaces the llama-cpp-python extractor for TDA measurement runs.
llama-cpp only exposes the final-layer embedding; this extractor gives
you the actual intermediate representations at every layer you care about.

Key difference from the llama-cpp path:
    llama-cpp path:  all 9 tracked layers → same final-layer embedding
    HF path:         each tracked layer → its own unique hidden state

That means the per-layer topology breakdown is now meaningful — you can
actually see how the representation geometry changes through the network.

Requirements:
    pip install transformers torch accelerate
    pip install bitsandbytes   # for 4-bit quantised loading

Usage:
    extractor = HFActivationExtractor()
    result = extractor.generate_with_extraction("Your prompt here")
    clouds = extractor.get_reduced_clouds()
    # clouds[layer_idx] has shape (n_tokens, REDUCE_DIM)
"""
import time
import numpy as np
from dataclasses import dataclass, field
import threading
from typing import Optional

from config import (
    EXTRACT_LAYERS,
    ACTIVATION_WINDOW,
    REDUCE_DIM,
    HF_MODEL_ID,
    HF_LOAD_IN_4BIT,
    TEMPERATURE,
    MAX_TOKENS,
)
from .activation_extractor import ActivationSnapshot, ActivationBuffer


class HFActivationExtractor:
    """
    Activation extractor backed by HuggingFace Transformers.

    Generates text autoregressively and captures the hidden state from
    every tracked layer after each generated token.  The point cloud
    built for each layer is therefore a *unique* trajectory through that
    layer's representation space — not a copy of the final layer.
    """

    def __init__(
        self,
        model_id: str = None,
        extract_layers: list = None,
        load_in_4bit: bool = None,
    ):
        self.model_id = model_id or HF_MODEL_ID
        self.extract_layers = extract_layers or EXTRACT_LAYERS
        self.load_in_4bit = HF_LOAD_IN_4BIT if load_in_4bit is None else load_in_4bit

        self.buffer = ActivationBuffer()
        self._token_counter = 0
        self._reducer = None       # Lazy PCA, one per extractor instance
        self._model = None
        self._tokenizer = None
        self._n_layers = None
        self._hidden_dim = None

    # ------------------------------------------------------------------ #
    # Public interface (matches ActivationExtractor)
    # ------------------------------------------------------------------ #

    def load_model(self):
        """Load the model and tokeniser (call once before extracting)."""
        try:
            import torch
            from transformers import AutoTokenizer, AutoModelForCausalLM, BitsAndBytesConfig
        except ImportError as e:
            raise ImportError(
                f"HFActivationExtractor requires transformers and torch: {e}\n"
                "Install with: pip install transformers torch accelerate bitsandbytes"
            ) from e

        print(f"[HF_EXTRACTOR] Loading {self.model_id} ...")

        self._tokenizer = AutoTokenizer.from_pretrained(self.model_id)

        quant_config = None
        if self.load_in_4bit:
            try:
                quant_config = BitsAndBytesConfig(
                    load_in_4bit=True,
                    bnb_4bit_compute_dtype=torch.float16,
                    bnb_4bit_use_double_quant=True,
                    bnb_4bit_quant_type="nf4",
                )
                print("[HF_EXTRACTOR] Using 4-bit NF4 quantisation (bitsandbytes)")
            except Exception as e:
                print(f"[HF_EXTRACTOR] WARNING: 4-bit quant failed ({e}), loading in fp16")
                quant_config = None

        self._model = AutoModelForCausalLM.from_pretrained(
            self.model_id,
            quantization_config=quant_config,
            dtype=torch.float16 if quant_config is None else None,
            device_map="auto",
            output_hidden_states=False,  # We set this per-call, not globally
        )
        self._model.eval()

        # Detect architecture
        cfg = self._model.config
        self._n_layers = getattr(cfg, "num_hidden_layers", 32)
        self._hidden_dim = getattr(cfg, "hidden_size", 4096)

        print(f"[HF_EXTRACTOR] Loaded: {self._n_layers} layers, "
              f"hidden_dim={self._hidden_dim}")
        print(f"[HF_EXTRACTOR] Tracking layers: {self.extract_layers}")

    def generate_with_extraction(
        self,
        prompt: str,
        max_tokens: int = MAX_TOKENS,
        temperature: float = TEMPERATURE,
        stream: bool = False,
    ) -> dict:
        """
        Generate text while capturing per-layer hidden states.

        Returns a dict compatible with the llama-cpp extractor's output:
            text, tokens, n_extracted, duration
        """
        import torch

        if self._model is None:
            self.load_model()

        self.buffer.clear()
        self._token_counter = 0
        start_time = time.time()

        # Tokenise prompt
        inputs = self._tokenizer(prompt, return_tensors="pt")
        input_ids = inputs["input_ids"].to(self._model.device)

        # ── Capture prompt activations ──────────────────────────────
        # Run the full prompt in one pass to populate the KV cache
        with torch.no_grad():
            prompt_out = self._model(
                input_ids=input_ids,
                output_hidden_states=True,
                use_cache=True,
            )

        past_key_values = prompt_out.past_key_values
        # Store hidden states for each prompt token
        for tok_pos in range(input_ids.shape[1]):
            self._store_hidden_states(prompt_out.hidden_states, tok_pos)

        # ── Autoregressive generation ───────────────────────────────
        generated_ids = []
        current_ids = input_ids

        for _ in range(max_tokens):
            with torch.no_grad():
                step_out = self._model(
                    input_ids=current_ids[:, -1:],  # Only the last token
                    past_key_values=past_key_values,
                    output_hidden_states=True,
                    use_cache=True,
                )

            past_key_values = step_out.past_key_values

            # Sample / argmax next token
            logits = step_out.logits[:, -1, :]  # (1, vocab)
            if temperature > 0:
                probs = torch.softmax(logits / temperature, dim=-1)
                next_token = torch.multinomial(probs, num_samples=1)
            else:
                next_token = logits.argmax(dim=-1, keepdim=True)

            token_id = int(next_token.item())

            # EOS check
            eos_id = self._tokenizer.eos_token_id
            if eos_id is not None and token_id == eos_id:
                break

            generated_ids.append(token_id)
            current_ids = torch.cat([current_ids, next_token], dim=-1)

            # Capture hidden states for this new token (position 0 in the
            # single-token forward pass, i.e. index [:, 0, :])
            self._store_hidden_states(step_out.hidden_states, token_pos=0)

        text = self._tokenizer.decode(generated_ids, skip_special_tokens=True)
        duration = time.time() - start_time

        return {
            "text": text,
            "tokens": generated_ids,
            "n_extracted": self.buffer.size,
            "duration": duration,
        }

    def get_reduced_clouds(self) -> dict:
        """
        Return dimensionality-reduced point clouds ready for TDA.
        Returns {layer_idx: np.ndarray of shape (n_tokens, REDUCE_DIM)}
        """
        raw_clouds = self.buffer.get_all_clouds()
        reduced = {}
        for layer_idx, cloud in raw_clouds.items():
            if cloud.shape[0] < 3:
                continue
            reduced[layer_idx] = self._reduce_dims(cloud)
        return reduced

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    def _store_hidden_states(self, hidden_states: tuple, token_pos: int):
        """
        Extract the tracked layers from a hidden_states tuple and store
        an ActivationSnapshot for the token at `token_pos`.

        hidden_states is a tuple of length (n_layers + 1) where index 0 is
        the embedding layer and indices 1..n_layers are transformer blocks.
        Each element has shape (batch=1, seq_len, hidden_dim).
        """
        layer_acts = {}

        for layer_idx in self.extract_layers:
            # hidden_states index: 0 = embedding, 1..n = transformer layers
            # We map EXTRACT_LAYERS (0-indexed transformer blocks) to index+1
            hs_idx = min(layer_idx + 1, len(hidden_states) - 1)

            # Cast to float32 first — BFloat16 has no numpy equivalent
            vec = hidden_states[hs_idx][0, token_pos, :].detach().float().cpu().numpy()

            if np.isfinite(vec).any() and np.linalg.norm(vec) > 1e-10:
                layer_acts[layer_idx] = vec

        if layer_acts:
            snap = ActivationSnapshot(
                token_idx=self._token_counter,
                timestamp=time.time(),
                layer_activations=layer_acts,
            )
            self.buffer.append(snap)

        self._token_counter += 1

    def _reduce_dims(self, activations: np.ndarray) -> np.ndarray:
        """PCA reduction to REDUCE_DIM, matching ActivationExtractor."""
        if activations.shape[1] <= REDUCE_DIM:
            return activations

        from sklearn.decomposition import PCA

        n_components = min(REDUCE_DIM, activations.shape[0] - 1, activations.shape[1])
        if n_components < 2:
            return activations

        if self._reducer is None or self._reducer.n_components != n_components:
            self._reducer = PCA(n_components=n_components)
            return self._reducer.fit_transform(activations)
        else:
            try:
                return self._reducer.transform(activations)
            except Exception:
                self._reducer = PCA(n_components=n_components)
                return self._reducer.fit_transform(activations)
