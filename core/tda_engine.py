"""
TDA Engine
==========
Computes persistent homology on activation point clouds.
Wraps Giotto-TDA / Ripser with utilities for extracting
topological features we care about for the watchdog.

Key outputs:
- Betti numbers (connected components, loops, voids)
- Persistence diagrams
- Persistence landscapes (for statistical comparison)
- Topological entropy
- Bottleneck/Wasserstein distances between diagrams
"""
import numpy as np
from dataclasses import dataclass, field
from typing import Optional
import time

from config import (
    MAX_HOMOLOGY_DIM,
    PERSISTENCE_THRESHOLD,
    MAX_EDGE_LENGTH,
)


@dataclass
class TopologicalSignature:
    """Complete topological summary of an activation point cloud."""
    layer_idx: int
    timestamp: float
    n_points: int

    # Betti numbers at a representative scale
    betti: list           # [b0, b1, b2, ...]

    # Persistence diagram: list of (birth, death) per dimension
    diagrams: list        # [dim0_pairs, dim1_pairs, dim2_pairs]

    # Summary statistics
    max_persistence: list  # Max (death - birth) per dimension
    mean_persistence: list # Mean persistence per dimension
    total_persistence: list # Sum of all persistences per dimension
    n_features: list       # Number of features per dimension

    # Topological entropy (Shannon entropy of normalized persistences)
    entropy: float

    # Raw persistence pairs for visualization
    raw_diagrams: list = field(default=None)

    def to_dict(self) -> dict:
        """Serialize for JSON/WebSocket transport."""
        return {
            "layer_idx": self.layer_idx,
            "timestamp": self.timestamp,
            "n_points": self.n_points,
            "betti": self.betti,
            "max_persistence": self.max_persistence,
            "mean_persistence": self.mean_persistence,
            "total_persistence": self.total_persistence,
            "n_features": self.n_features,
            "entropy": self.entropy,
        }


class TDAEngine:
    """
    Persistent homology computation engine.

    Uses Ripser (via giotto-tda or standalone) for Vietoris-Rips
    filtration on point clouds from activation space.
    """

    def __init__(self, max_dim: int = MAX_HOMOLOGY_DIM):
        self.max_dim = max_dim
        self._ripser = None
        self._init_backend()

    def _init_backend(self):
        """Initialize the TDA backend (prefer giotto-tda, fall back to ripser)."""
        try:
            from gtda.homology import VietorisRipsPersistence
            self._backend = "giotto"
            self._vr = VietorisRipsPersistence(
                homology_dimensions=list(range(self.max_dim + 1)),
                max_edge_length=MAX_EDGE_LENGTH,
                n_jobs=-1,  # Use all CPU cores
            )
            print("[TDA] Using giotto-tda backend")
        except ImportError:
            try:
                import ripser
                self._backend = "ripser"
                print("[TDA] Using ripser backend")
            except ImportError:
                self._backend = "scipy"
                print("[TDA] WARNING: No TDA library found, using scipy fallback")
                print("[TDA]   Install: pip install giotto-tda ripser")

    def compute_homology(
        self,
        point_cloud: np.ndarray,
        layer_idx: int = -1,
    ) -> TopologicalSignature:
        """
        Compute persistent homology of a point cloud.

        Args:
            point_cloud: np.ndarray of shape (n_points, n_dims)
            layer_idx: Which layer this cloud came from

        Returns:
            TopologicalSignature with all topological features
        """
        timestamp = time.time()
        n_points = point_cloud.shape[0]

        if n_points < 3:
            return self._empty_signature(layer_idx, timestamp, n_points)

        # Normalize point cloud (important for consistent scales)
        cloud = self._normalize(point_cloud)

        # Compute persistence
        if self._backend == "giotto":
            diagrams = self._compute_giotto(cloud)
        elif self._backend == "ripser":
            diagrams = self._compute_ripser(cloud)
        else:
            diagrams = self._compute_scipy_fallback(cloud)

        # Extract features from persistence diagrams
        return self._extract_features(diagrams, layer_idx, timestamp, n_points)

    def _normalize(self, cloud: np.ndarray) -> np.ndarray:
        """Center and scale point cloud."""
        centered = cloud - cloud.mean(axis=0)
        scale = np.std(centered)
        if scale > 1e-10:
            centered = centered / scale
        return centered

    def _compute_giotto(self, cloud: np.ndarray) -> list:
        """Compute using giotto-tda."""
        # giotto-tda expects shape (n_samples, n_points, n_dims)
        cloud_3d = cloud[np.newaxis, :, :]
        result = self._vr.fit_transform(cloud_3d)
        # result shape: (1, n_features, 3) where columns are (dim, birth, death)

        # giotto-tda format: each feature is [birth, death, homology_dim]
        diagrams = [[] for _ in range(self.max_dim + 1)]
        for feat in result[0]:
            birth, death, dim = feat[0], feat[1], int(feat[2])
            if dim <= self.max_dim and death - birth > PERSISTENCE_THRESHOLD:
                # Skip infinite features for entropy computation
                if not np.isinf(death):
                    diagrams[dim].append((birth, death))

        return diagrams

    def _compute_ripser(self, cloud: np.ndarray) -> list:
        """Compute using standalone ripser."""
        import ripser as rips

        result = rips.ripser(
            cloud,
            maxdim=self.max_dim,
            thresh=MAX_EDGE_LENGTH if MAX_EDGE_LENGTH != float('inf') else None,
        )

        diagrams = [[] for _ in range(self.max_dim + 1)]
        for dim, dgm in enumerate(result["dgms"]):
            if dim > self.max_dim:
                break
            for birth, death in dgm:
                if not np.isinf(death) and death - birth > PERSISTENCE_THRESHOLD:
                    diagrams[dim].append((float(birth), float(death)))

        return diagrams

    def _compute_scipy_fallback(self, cloud: np.ndarray) -> list:
        """
        Minimal homology approximation using scipy.
        Only computes H0 (connected components) via single-linkage clustering.
        """
        from scipy.spatial.distance import pdist
        from scipy.cluster.hierarchy import linkage

        dists = pdist(cloud)
        Z = linkage(dists, method='single')

        # H0 from dendrogram: each merge kills a connected component
        diagrams = [[], [], []]  # H0, H1, H2

        n = cloud.shape[0]
        # Each point born at 0, dies when it merges
        births = np.zeros(n)
        for i, (c1, c2, dist, size) in enumerate(Z):
            # One component dies at this distance
            persistence = dist - 0  # born at 0, dies at merge distance
            if persistence > PERSISTENCE_THRESHOLD:
                diagrams[0].append((0.0, float(dist)))

        return diagrams

    def _extract_features(
        self,
        diagrams: list,
        layer_idx: int,
        timestamp: float,
        n_points: int,
    ) -> TopologicalSignature:
        """Extract topological features from persistence diagrams."""

        betti = []
        max_pers = []
        mean_pers = []
        total_pers = []
        n_features = []

        for dim in range(self.max_dim + 1):
            pairs = diagrams[dim] if dim < len(diagrams) else []
            persistences = [d - b for b, d in pairs]

            betti.append(len(persistences))
            max_pers.append(max(persistences) if persistences else 0.0)
            mean_pers.append(float(np.mean(persistences)) if persistences else 0.0)
            total_pers.append(sum(persistences))
            n_features.append(len(persistences))

        # Topological entropy
        all_pers = []
        for dim_pairs in diagrams:
            all_pers.extend([d - b for b, d in dim_pairs])

        entropy = self._compute_entropy(all_pers)

        return TopologicalSignature(
            layer_idx=layer_idx,
            timestamp=timestamp,
            n_points=n_points,
            betti=betti,
            diagrams=diagrams,
            max_persistence=max_pers,
            mean_persistence=mean_pers,
            total_persistence=total_pers,
            n_features=n_features,
            entropy=entropy,
            raw_diagrams=diagrams,
        )

    def _compute_entropy(self, persistences: list) -> float:
        """
        Shannon entropy of normalized persistence values.
        Higher entropy = more chaotic / less structured topology.
        Lower entropy = more concentrated / structured topology.
        """
        if not persistences:
            return 0.0

        pers = np.array(persistences)
        total = pers.sum()
        if total < 1e-10:
            return 0.0

        # Normalize to probability distribution
        p = pers / total
        # Shannon entropy (base 2)
        p = p[p > 0]  # Avoid log(0)
        entropy = -np.sum(p * np.log2(p))

        return float(entropy)

    def _empty_signature(
        self, layer_idx: int, timestamp: float, n_points: int
    ) -> TopologicalSignature:
        """Return an empty signature when there aren't enough points."""
        n_dims = self.max_dim + 1
        return TopologicalSignature(
            layer_idx=layer_idx,
            timestamp=timestamp,
            n_points=n_points,
            betti=[0] * n_dims,
            diagrams=[[] for _ in range(n_dims)],
            max_persistence=[0.0] * n_dims,
            mean_persistence=[0.0] * n_dims,
            total_persistence=[0.0] * n_dims,
            n_features=[0] * n_dims,
            entropy=0.0,
        )

    def bottleneck_distance(
        self, sig_a: TopologicalSignature, sig_b: TopologicalSignature, dim: int = 1
    ) -> float:
        """
        Compute bottleneck distance between two persistence diagrams.
        Used for measuring topological drift over time.
        """
        try:
            from persim import bottleneck

            dgm_a = np.array(sig_a.diagrams[dim]) if sig_a.diagrams[dim] else np.empty((0, 2))
            dgm_b = np.array(sig_b.diagrams[dim]) if sig_b.diagrams[dim] else np.empty((0, 2))

            if dgm_a.size == 0 and dgm_b.size == 0:
                return 0.0
            if dgm_a.size == 0 or dgm_b.size == 0:
                # One is empty — distance is max persistence of the other
                nonempty = dgm_a if dgm_a.size > 0 else dgm_b
                return float(np.max(nonempty[:, 1] - nonempty[:, 0]))

            return float(bottleneck(dgm_a, dgm_b))

        except ImportError:
            # Fallback: compare summary statistics
            diff = abs(sig_a.total_persistence[dim] - sig_b.total_persistence[dim])
            return diff

    def wasserstein_distance(
        self, sig_a: TopologicalSignature, sig_b: TopologicalSignature, dim: int = 1
    ) -> float:
        """
        Compute Wasserstein distance between persistence diagrams.
        More stable than bottleneck for continuous monitoring.
        """
        try:
            from persim import wasserstein

            dgm_a = np.array(sig_a.diagrams[dim]) if sig_a.diagrams[dim] else np.empty((0, 2))
            dgm_b = np.array(sig_b.diagrams[dim]) if sig_b.diagrams[dim] else np.empty((0, 2))

            if dgm_a.size == 0 and dgm_b.size == 0:
                return 0.0

            return float(wasserstein(dgm_a, dgm_b))

        except ImportError:
            diff = abs(sig_a.total_persistence[dim] - sig_b.total_persistence[dim])
            return diff
