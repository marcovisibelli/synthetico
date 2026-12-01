"""Learn a generative model from a real table and sample synthetic rows.

The model is a Gaussian copula:

1. Each column is mapped to a uniform variable through its own marginal
   distribution (empirical quantiles for numbers and dates, frequency
   intervals for categories).
2. The uniforms are mapped to standard normals, and the correlation matrix
   of those normals captures the dependence between columns.
3. Sampling draws from the multivariate normal and inverts each marginal.

The fitted model stores only quantile grids, category frequencies, missing
rates and a correlation matrix. It never stores raw rows, so it can be
saved as JSON and shared.
"""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

_GRID = 512  # quantile resolution for continuous marginals


@dataclass
class _Column:
    name: str
    kind: str  # "numeric" | "integer" | "datetime" | "categorical" | "identifier" | "boolean"
    null_rate: float = 0.0
    quantiles: list[float] = field(default_factory=list)
    categories: list[Any] = field(default_factory=list)
    probs: list[float] = field(default_factory=list)
    date_only: bool = False


class GaussianCopulaSynthesizer:
    """Fit on a DataFrame, then ``sample(n)`` statistically similar rows.

    Parameters
    ----------
    max_categories:
        A text column with more distinct values than this (and mostly unique
        values) is treated as an *identifier*, e.g. names, emails or IDs. Its
        real values are never replayed; placeholders like ``email_000123`` are
        generated instead.
    min_category_freq:
        Categories rarer than this share are pooled into ``"__other__"`` so
        that rare (potentially identifying) values are not reproduced.
    seed:
        Random seed for reproducible fitting and sampling.
    """

    def __init__(self, max_categories: int = 200, min_category_freq: float = 0.0, seed: int | None = None):
        self.max_categories = max_categories
        self.min_category_freq = min_category_freq
        self.rng = np.random.default_rng(seed)
        self.columns: list[_Column] = []
        self.corr: np.ndarray | None = None

    # ------------------------------------------------------------------ fit
    def _classify(self, s: pd.Series) -> str:
        if pd.api.types.is_bool_dtype(s):
            return "boolean"
        if pd.api.types.is_datetime64_any_dtype(s):
            return "datetime"
        if pd.api.types.is_integer_dtype(s):
            return "integer"
        if pd.api.types.is_float_dtype(s):
            nonnull = s.dropna()
            return "integer" if len(nonnull) and np.all(nonnull == np.round(nonnull)) else "numeric"
        nonnull = s.dropna().astype(str)
        parsed = pd.to_datetime(nonnull.head(200), errors="coerce", format="ISO8601")
        if len(nonnull) and parsed.notna().mean() > 0.95:
            return "datetime"
        n_unique = nonnull.nunique()
        if n_unique > self.max_categories and n_unique > 0.5 * max(len(nonnull), 1):
            return "identifier"
        return "categorical"

    def _to_uniform(self, s: pd.Series, col: _Column) -> np.ndarray:
        """Map observed values to (0, 1). Missing values get a random uniform."""
        u = self.rng.uniform(size=len(s))
        mask = s.notna().to_numpy()
        if col.kind in ("numeric", "integer", "datetime"):
            x = self._numeric(s[mask], col.kind)
            ranks = stats.rankdata(x, method="average")
            u[mask] = ranks / (len(x) + 1)
        elif col.kind in ("categorical", "boolean"):
            cum = np.concatenate([[0.0], np.cumsum(col.probs)])
            index = {c: i for i, c in enumerate(col.categories)}
            other = index.get("__other__")
            codes = np.array([index.get(v, other) for v in s[mask].tolist()])
            lo, hi = cum[codes], cum[codes + 1]
            u[mask] = lo + self.rng.uniform(size=len(codes)) * (hi - lo)
        return np.clip(u, 1e-6, 1 - 1e-6)

    @staticmethod
    def _numeric(s: pd.Series, kind: str) -> np.ndarray:
        if kind == "datetime":
            return _to_ns(s).astype("int64").to_numpy(dtype=float)
        return s.astype(float).to_numpy()

    def fit(self, df: pd.DataFrame) -> "GaussianCopulaSynthesizer":
        if len(df) < 10:
            raise ValueError("Need at least 10 rows to fit a model")
        self.columns = []
        latent = []
        for name in df.columns:
            s = df[name]
            col = _Column(name=str(name), kind=self._classify(s), null_rate=float(s.isna().mean()))
            nonnull = s.dropna()
            if col.kind in ("numeric", "integer", "datetime"):
                x = self._numeric(nonnull, col.kind)
                if col.kind == "datetime":
                    col.date_only = bool((_to_ns(nonnull).dt.normalize() == _to_ns(nonnull)).all())
                col.quantiles = np.quantile(x, np.linspace(0, 1, _GRID)).tolist()
            elif col.kind in ("categorical", "boolean"):
                freq = nonnull.value_counts(normalize=True)
                rare = freq[freq < self.min_category_freq]
                freq = freq[freq >= self.min_category_freq]
                if len(rare):
                    freq["__other__"] = rare.sum()
                col.categories = [c.item() if hasattr(c, "item") else c for c in freq.index]
                col.probs = (freq.to_numpy() / freq.sum()).tolist()
            else:
                warnings.warn(
                    f"Column '{name}' looks like an identifier; synthetic placeholders will be generated.",
                    stacklevel=2,
                )
            self.columns.append(col)
            latent.append(stats.norm.ppf(self._to_uniform(s, col)) if col.kind != "identifier" else None)

        modeled = [z for z in latent if z is not None]
        if modeled:
            corr = np.corrcoef(np.vstack(modeled)) if len(modeled) > 1 else np.ones((1, 1))
            self.corr = _nearest_correlation(np.nan_to_num(corr))
        return self

    # --------------------------------------------------------------- sample
    def sample(self, n: int) -> pd.DataFrame:
        if not self.columns:
            raise RuntimeError("Call fit() before sample()")
        modeled = [c for c in self.columns if c.kind != "identifier"]
        z = self.rng.multivariate_normal(np.zeros(len(modeled)), self.corr, size=n) if modeled else None
        u = stats.norm.cdf(z) if z is not None else None

        out: dict[str, Any] = {}
        j = 0
        for col in self.columns:
            if col.kind == "identifier":
                values = pd.Series([f"{col.name}_{i:06d}" for i in range(n)], dtype=object)
            else:
                values = self._from_uniform(u[:, j], col)
                j += 1
            if col.null_rate > 0:
                values = values.mask(self.rng.uniform(size=n) < col.null_rate)
            out[col.name] = values
        return pd.DataFrame(out)

    def _from_uniform(self, u: np.ndarray, col: _Column) -> pd.Series:
        if col.kind in ("numeric", "integer", "datetime"):
            grid = np.linspace(0, 1, len(col.quantiles))
            x = np.interp(u, grid, col.quantiles)
            if col.kind == "integer":
                return pd.Series(np.round(x).astype("int64")).astype("Int64")
            if col.kind == "datetime":
                ts = pd.Series(pd.to_datetime(x.astype("int64"), unit="ns"))
                return ts.dt.normalize().dt.date if col.date_only else ts
            return pd.Series(x)
        cum = np.cumsum(col.probs)
        idx = np.minimum(np.searchsorted(cum, u, side="right"), len(col.categories) - 1)
        return pd.Series(np.asarray(col.categories, dtype=object)[idx])

    # ------------------------------------------------------------ persist
    def to_dict(self) -> dict:
        return {
            "format": "synthetico.gaussian_copula/1",
            "columns": [c.__dict__ for c in self.columns],
            "corr": None if self.corr is None else self.corr.tolist(),
        }

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), default=str))

    @classmethod
    def load(cls, path: str | Path, seed: int | None = None) -> "GaussianCopulaSynthesizer":
        data = json.loads(Path(path).read_text())
        if data.get("format") != "synthetico.gaussian_copula/1":
            raise ValueError(f"{path} is not a Synthetico copula model")
        model = cls(seed=seed)
        model.columns = [_Column(**c) for c in data["columns"]]
        model.corr = None if data["corr"] is None else np.asarray(data["corr"])
        return model

    def describe(self) -> pd.DataFrame:
        return pd.DataFrame(
            [{"column": c.name, "kind": c.kind, "null_rate": round(c.null_rate, 3),
              "categories": len(c.categories) or None} for c in self.columns]
        )


def _to_ns(s: pd.Series) -> pd.Series:
    """Parse to datetime64[ns] regardless of the resolution pandas infers."""
    return pd.to_datetime(s, format="ISO8601").astype("datetime64[ns]")


def _nearest_correlation(corr: np.ndarray, eps: float = 1e-8) -> np.ndarray:
    """Project a symmetric matrix to the nearest valid correlation matrix."""
    corr = (corr + corr.T) / 2
    vals, vecs = np.linalg.eigh(corr)
    fixed = vecs @ np.diag(np.clip(vals, eps, None)) @ vecs.T
    d = np.sqrt(np.diag(fixed))
    fixed = fixed / np.outer(d, d)
    np.fill_diagonal(fixed, 1.0)
    return fixed
