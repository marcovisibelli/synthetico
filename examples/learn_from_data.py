"""Learn from a real table, sample a synthetic twin, and score it.

    python examples/learn_from_data.py [real.csv]

With no argument a demo "real" table is built with correlated columns
(salary depends on seniority and division) so the copula has structure to learn.
"""

import sys

import numpy as np
import pandas as pd

from synthetico import GaussianCopulaSynthesizer, evaluate


def demo_table(n: int = 3000, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    division = rng.choice(["Engineering", "Sales", "Marketing", "Executive"], n, p=[0.45, 0.3, 0.2, 0.05])
    seniority = rng.integers(1, 21, n)
    base = pd.Series(division).map({"Engineering": 55, "Sales": 45, "Marketing": 42, "Executive": 110}).to_numpy()
    salary = np.round((base + 2.2 * seniority) * rng.lognormal(0, 0.12, n) * 1000, -2)
    age = np.clip(22 + seniority + rng.normal(6, 4, n), 21, 67).round().astype(int)
    hired = pd.Timestamp("2024-12-31") - pd.to_timedelta(seniority * 365 + rng.integers(0, 365, n), unit="D")
    remote = rng.uniform(size=n) < np.where(division == "Engineering", 0.6, 0.25)
    return pd.DataFrame({"division": division, "seniority": seniority, "age": age,
                         "salary": salary, "hired": hired.date.astype(str), "remote": remote})


def main(path: str | None = None) -> None:
    real = pd.read_csv(path) if path else demo_table()
    model = GaussianCopulaSynthesizer(seed=0).fit(real)
    print(model.describe().to_string(index=False), "\n")

    synthetic = model.sample(len(real))
    print(synthetic.head(), "\n")
    print(evaluate(real, synthetic))


if __name__ == "__main__":
    main(*sys.argv[1:])
