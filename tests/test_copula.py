import numpy as np
import pandas as pd
import pytest

from synthetico import GaussianCopulaSynthesizer, evaluate


@pytest.fixture
def real():
    rng = np.random.default_rng(0)
    n = 2000
    x = rng.normal(size=n)
    return pd.DataFrame({
        "x": x,
        "y": 3 * x + rng.normal(scale=0.5, size=n),          # strongly correlated with x
        "k": rng.integers(0, 10, n),
        "cat": np.where(x > 0, "hi", "lo"),                  # depends on x
        "when": pd.date_range("2024-01-01", periods=n, freq="h").astype(str),
        "email": [f"user{i}@x.com" for i in range(n)],        # identifier
        "maybe": np.where(rng.uniform(size=n) < 0.2, np.nan, rng.uniform(size=n)),
    })


def test_learns_marginals_and_correlation(real):
    with pytest.warns(UserWarning, match="identifier"):
        model = GaussianCopulaSynthesizer(seed=1).fit(real)
    syn = model.sample(3000)
    assert list(syn.columns) == list(real.columns)
    assert abs(syn["x"].mean() - real["x"].mean()) < 0.1
    assert np.corrcoef(syn["x"], syn["y"])[0, 1] > 0.9
    # copulas capture monotonic dependence, not hard rules: strong but not perfect
    assert syn.loc[syn["x"] > 0.5, "cat"].eq("hi").mean() > 0.7
    assert syn["k"].dtype.name == "Int64" and syn["k"].between(0, 9).all()
    assert abs(syn["maybe"].isna().mean() - 0.2) < 0.04
    # identifier values are never replayed
    assert not set(syn["email"]) & set(real["email"])


def test_save_load_roundtrip(real, tmp_path):
    model = GaussianCopulaSynthesizer(seed=1).fit(real.drop(columns="email"))
    path = tmp_path / "m.json"
    model.save(path)
    again = GaussianCopulaSynthesizer.load(path, seed=1)
    assert again.sample(10).shape == (10, 6)
    assert "user0" not in path.read_text()


def test_rare_categories_pooled():
    df = pd.DataFrame({"c": ["a"] * 95 + ["rare1", "rare2", "rare3", "rare4", "rare5"], "v": range(100)})
    syn = GaussianCopulaSynthesizer(min_category_freq=0.05, seed=0).fit(df).sample(500)
    assert set(syn["c"]) <= {"a", "__other__"}


def test_evaluate_scores_good_and_bad(real):
    real = real.drop(columns="email")
    good = GaussianCopulaSynthesizer(seed=2).fit(real).sample(len(real))
    shuffled = pd.DataFrame({c: real[c].sample(frac=1, random_state=i).to_numpy()  # breaks correlations
                             for i, c in enumerate(real.columns)})
    r_good, r_bad = evaluate(real, good), evaluate(real, shuffled)
    assert r_good.column_shape_score > 0.9
    assert r_good.column_pair_score > r_bad.column_pair_score
    copy = evaluate(real, real.copy())
    assert copy.exact_match_rate == 1.0 and copy.privacy_risk == "high"
    assert r_good.privacy_risk in ("low", "medium")
    assert "Overall fidelity" in str(r_good)


def test_dates_keep_their_range_and_format():
    real = pd.DataFrame({"d": pd.date_range("2020-01-01", "2024-12-31", periods=500).date.astype(str),
                         "v": np.arange(500)})
    syn = GaussianCopulaSynthesizer(seed=0).fit(real).sample(300)
    d = pd.to_datetime(syn["d"].astype(str))
    assert d.min() >= pd.Timestamp("2020-01-01") and d.max() <= pd.Timestamp("2024-12-31")
    assert (d == d.dt.normalize()).all()
    assert np.corrcoef(d.astype("int64"), syn["v"].astype(float))[0, 1] > 0.95
