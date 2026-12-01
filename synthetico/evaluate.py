"""Measure how faithful and how private a synthetic table is.

Fidelity
    * Column shapes: 1 - Kolmogorov-Smirnov statistic for numbers and dates,
      1 - total variation distance for categories.
    * Column pairs: 1 - mean |Δ| / 2 of the pairwise Spearman correlation
      matrices (categories enter as integer codes, so treat their pair scores
      as a rough signal), giving a score in [0, 1].

Privacy
    * Exact-match rate: share of synthetic rows identical to a real row.
    * Distance to closest record (DCR): every synthetic row's distance to
      its nearest real row, compared with real rows' distance to their
      nearest *other* real row. A ratio well below 1 means the generator is
      copying records rather than generalising.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats
from scipy.spatial import cKDTree


@dataclass
class QualityReport:
    column_scores: dict[str, float]
    column_shape_score: float
    column_pair_score: float
    exact_match_rate: float
    dcr_ratio: float
    details: dict = field(default_factory=dict)

    @property
    def overall(self) -> float:
        return round((self.column_shape_score + self.column_pair_score) / 2, 4)

    @property
    def privacy_risk(self) -> str:
        if self.exact_match_rate > 0.05 or self.dcr_ratio < 0.5:
            return "high"
        if self.exact_match_rate > 0.01 or self.dcr_ratio < 0.9:
            return "medium"
        return "low"

    def to_dict(self) -> dict:
        return {
            "overall_fidelity": self.overall,
            "column_shape_score": self.column_shape_score,
            "column_pair_score": self.column_pair_score,
            "exact_match_rate": self.exact_match_rate,
            "dcr_ratio": self.dcr_ratio,
            "privacy_risk": self.privacy_risk,
            "column_scores": self.column_scores,
        }

    def __str__(self) -> str:
        lines = [
            "Synthetico quality report",
            "=========================",
            f"Overall fidelity      {self.overall:.3f}",
            f"  column shapes       {self.column_shape_score:.3f}",
            f"  column pairs        {self.column_pair_score:.3f}",
            f"Privacy risk          {self.privacy_risk}",
            f"  exact matches       {self.exact_match_rate:.2%}",
            f"  DCR ratio           {self.dcr_ratio:.3f}  (>= 1 is ideal)",
            "",
            "Per-column similarity",
        ]
        width = max((len(c) for c in self.column_scores), default=10)
        for name, score in sorted(self.column_scores.items(), key=lambda kv: kv[1]):
            lines.append(f"  {name:<{width}}  {score:.3f}  {'#' * int(round(score * 20))}")
        return "\n".join(lines)


def _kind(s: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(s):
        return "categorical"
    if pd.api.types.is_numeric_dtype(s):
        return "numeric"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "datetime"
    parsed = pd.to_datetime(s.dropna().astype(str).head(200), errors="coerce", format="ISO8601")
    if len(parsed) and parsed.notna().mean() > 0.95:
        return "datetime"
    return "categorical"


def _as_float(s: pd.Series, kind: str) -> np.ndarray:
    s = s.dropna()
    if kind == "datetime":
        return _ns(s).to_numpy(dtype=float)
    return s.astype(float).to_numpy()


def _ns(s: pd.Series) -> pd.Series:
    """Datetimes (or ISO strings) as int64 nanoseconds; missing values become NaN."""
    ts = pd.to_datetime(s.astype(str), format="ISO8601", errors="coerce").astype("datetime64[ns]")
    return ts.astype("int64").where(ts.notna())


def _encode(real: pd.DataFrame, synth: pd.DataFrame, kinds: dict) -> tuple[np.ndarray, np.ndarray]:
    """Shared numeric encoding: scaled numbers plus integer category codes."""
    r_cols, s_cols = [], []
    for c, k in kinds.items():
        if k == "categorical":
            cats = pd.Index(pd.concat([real[c], synth[c]]).astype(str).unique())
            r = cats.get_indexer(real[c].astype(str)).astype(float)
            s = cats.get_indexer(synth[c].astype(str)).astype(float)
        else:
            to_num = (lambda x: _ns(x).astype(float)) if k == "datetime" else (lambda x: x.astype(float))
            r, s = to_num(real[c]).to_numpy(), to_num(synth[c]).to_numpy()
        r_cols.append(r)
        s_cols.append(s)
    return np.column_stack(r_cols), np.column_stack(s_cols)


def evaluate(real: pd.DataFrame, synthetic: pd.DataFrame, max_rows: int = 5000, seed: int = 0) -> QualityReport:
    """Compare a synthetic table with the real table it imitates."""
    common = [c for c in real.columns if c in synthetic.columns]
    if not common:
        raise ValueError("Real and synthetic tables share no columns")
    real, synthetic = real[common], synthetic[common]
    kinds = {c: _kind(real[c]) for c in common}

    # identifier-like text columns carry no distribution to compare
    kinds = {c: k for c, k in kinds.items()
             if not (k == "categorical" and real[c].nunique() > 0.5 * len(real) and real[c].nunique() > 50)}

    scores = {}
    for c, k in kinds.items():
        if k == "categorical":
            p = real[c].astype(str).value_counts(normalize=True)
            q = synthetic[c].astype(str).value_counts(normalize=True)
            tvd = 0.5 * p.subtract(q, fill_value=0).abs().sum()
            scores[c] = round(1 - float(tvd), 4)
        else:
            a, b = _as_float(real[c], k), _as_float(synthetic[c], k)
            scores[c] = round(1 - float(stats.ks_2samp(a, b).statistic), 4) if len(a) and len(b) else 0.0
    shape = round(float(np.mean(list(scores.values()))), 4) if scores else 0.0

    rng = np.random.default_rng(seed)
    r_sample = real.sample(min(len(real), max_rows), random_state=seed)
    s_sample = synthetic.sample(min(len(synthetic), max_rows), random_state=seed)
    R, S = _encode(r_sample, s_sample, kinds)
    R, S = np.nan_to_num(R), np.nan_to_num(S)

    # pairwise dependence
    if R.shape[1] > 1:
        with np.errstate(invalid="ignore", divide="ignore"):
            cr = np.nan_to_num(stats.spearmanr(R).statistic)
            cs = np.nan_to_num(stats.spearmanr(S).statistic)
        iu = np.triu_indices(R.shape[1], 1)
        pair = round(1 - float(np.mean(np.abs(cr[iu] - cs[iu]))) / 2, 4)
    else:
        pair = 1.0

    # privacy: exact matches + distance to closest record
    real_rows = set(map(tuple, r_sample[list(kinds)].astype(str).itertuples(index=False)))
    exact = float(np.mean([tuple(r) in real_rows for r in s_sample[list(kinds)].astype(str).itertuples(index=False)]))

    scale = R.std(axis=0)
    scale[scale == 0] = 1
    Rz, Sz = (R - R.mean(axis=0)) / scale, (S - R.mean(axis=0)) / scale
    Rz += rng.normal(0, 1e-9, Rz.shape)  # break exact ties in the real-real baseline
    tree = cKDTree(Rz)
    d_syn = tree.query(Sz, k=1)[0]
    d_real = tree.query(Rz, k=2)[0][:, 1]
    base = float(np.median(d_real))
    dcr_ratio = round(float(np.median(d_syn)) / base, 4) if base > 0 else float("inf")

    return QualityReport(
        column_scores=scores,
        column_shape_score=shape,
        column_pair_score=pair,
        exact_match_rate=round(exact, 4),
        dcr_ratio=dcr_ratio,
        details={"compared_columns": list(kinds), "rows_real": len(r_sample), "rows_synthetic": len(s_sample)},
    )
