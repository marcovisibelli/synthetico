<div align="center">

# Synthetico

**Synthetic tabular data from rules, learned generative models, or plain English.**

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Version](https://img.shields.io/badge/version-2.0.0-informational)
![License](https://img.shields.io/badge/license-MIT-green)
![Powered by Claude](https://img.shields.io/badge/schema%20design-Claude-d97757)

![Data](media/Data.png?raw=true "Data example")

</div>

Synthetico creates realistic, privacy-preserving datasets for prototyping, testing,
ML experiments and demos. Real data is often unavailable, sensitive or expensive,
and commercial generators are costly or complicated. Synthetico gives you three
ways in, plus a way to measure how good the result is:

| | Mode | You provide | Synthetico does |
|---|---|---|---|
| 🧠 | **Learn** | a real CSV | fits a **Gaussian-copula generative model** that learns each column's distribution and the dependence between columns, then samples new rows that never copy a real record |
| 💬 | **Describe** | a sentence | asks **Claude** to design a typed schema (columns, distributions, category mixes, ranges), validated against a strict JSON schema |
| 🧩 | **Define** | a JSON/Python schema | runs the **rule engine**: locale-aware names, emails, phones, cities and currencies, weighted categories, dates, IDs and one-to-many tables |
| 📊 | **Evaluate** | real + synthetic CSVs | scores **fidelity** (per-column and pairwise) and **privacy** (exact-match rate, distance to closest record) |

```mermaid
flowchart LR
    P["💬 Plain-English prompt"] -->|Claude, structured output| S["🧩 Schema (JSON)"]
    S --> R["Rule engine"]
    D[("📁 Real data")] -->|fit| M["🧠 Gaussian copula model"]
    M -->|sample| O[("Synthetic data")]
    R --> O
    D --> E["📊 Fidelity & privacy report"]
    O --> E
```

---

## Install

```bash
git clone https://github.com/marcovisibelli/synthetico.git
cd synthetico
pip install -e .            # core: pandas, numpy, scipy
pip install -e ".[llm]"     # + Claude-powered schema design
```

---

## Quick start

### 🧠 Learn from real data

```python
import pandas as pd
from synthetico import GaussianCopulaSynthesizer, evaluate

real = pd.read_csv("customers.csv")

model = GaussianCopulaSynthesizer(min_category_freq=0.01, seed=0).fit(real)
synthetic = model.sample(10_000)

model.save("customers.model.json")   # quantiles + correlations only, no raw rows
print(evaluate(real, synthetic))
```

```text
Synthetico quality report
=========================
Overall fidelity      0.979
  column shapes       0.989
  column pairs        0.970
Privacy risk          low
  exact matches       0.00%
  DCR ratio           1.477  (>= 1 is ideal)

Per-column similarity
  salary     0.983  ####################
  age        0.986  ####################
  hired      0.987  ####################
  division   0.989  ####################
  seniority  0.989  ####################
  remote     0.998  ####################
```
<sub>Real output of `python examples/learn_from_data.py`.</sub>

### 💬 Describe the dataset you want

```python
from synthetico import RuleEngine, design_schema

schema = design_schema(
    "2,000 patients of a clinic in Italy and Spain: id, name, surname, email, "
    "blood type with realistic frequencies, age 18-90, BMI around 26, last visit in 2025"
)
df = RuleEngine(seed=1).from_schema(schema)
```

Claude only *designs* the schema. The rows are generated locally, so you get
millions of rows, reproducible seeds and no per-row API cost. The schema is
plain JSON: you can review it, edit it and commit it.

Needs `pip install "synthetico[llm]"` and Anthropic credentials (`ANTHROPIC_API_KEY`
or `ant auth login`). Uses `claude-opus-5-5` by default; pass `model=` to change it.

### 🧩 Define a schema

```python
from synthetico import RuleEngine

employees = {
    "name": "employees",
    "columns": [
        {"type": "context", "entity": "country", "name": "country"},
        {"type": "choice_stat", "name": "gender", "range": [("M", 0.5), ("F", 0.5)]},
        {"type": "choice", "entity": "name", "name": "name"},         # matches country + gender
        {"type": "choice", "entity": "surname", "name": "surname"},   # matches country
        {"type": "function", "entity": "email", "name": "email"},
        {"type": "progressive", "entity": "emp", "name": "id", "index_start": 100},
        {"type": "normal", "name": "salary", "mean": 52000, "std": 9000, "clip": (25000, 150000)},
        {"type": "choice_stat", "name": "division",
         "range": [("Engineering", 0.4), ("Sales", 0.3), ("Marketing", 0.3)]},
    ],
}
context = {"country": [("it", 0.4), ("uk", 0.3), ("de", 0.3)], "company": "acme"}

engine = RuleEngine(seed=42)
people = engine.generate(1_000, employees, context)

# one-to-many: 5-20 expenses per employee, foreign keys copied from the parent row
expenses = engine.expand(people, {"columns": [
    {"type": "context", "entity": "id", "name": "employee_id"},
    {"type": "rand_date", "name": "date", "range": ("2025-01-01", "2025-12-31")},
    {"type": "choice", "entity": "currency", "name": "currency"},
]}, {"number": [(5, 0.5), (20, 0.5)]})
```

---

## Command line

```bash
synthetico design "a SaaS subscriptions table, 5k rows" -o subs.json   # Claude → schema
synthetico generate subs.json -n 50000 -o subs.csv --seed 7            # schema → data
synthetico fit real.csv -o model.json --min-category-freq 0.01         # learn
synthetico sample model.json -n 100000 -o synthetic.csv                # generate
synthetico evaluate real.csv synthetic.csv [--json]                    # score
```

---

## How it works

### Gaussian copula model

1. **Marginals.** Each column gets its own distribution. Numbers and dates use a
   512-point empirical quantile grid. Categories and booleans use frequency
   intervals on [0, 1], and missing values are modelled with a null rate.
2. **Dependence.** Every value is mapped to a uniform via its marginal, then to a
   standard normal (`z = Φ⁻¹(u)`). The correlation matrix of those normals captures how
   columns move together, for example that salary rises with seniority or that
   engineers work remotely more often. The matrix is projected to the nearest valid
   correlation matrix.
3. **Sampling.** Draw `z ~ N(0, Σ)`, set `u = Φ(z)`, and invert each marginal.

Built-in privacy safeguards:

* **Identifier detection.** Mostly unique text columns (names, emails, phone numbers,
  free-text IDs) are never learned or replayed. Placeholders are generated instead.
  Combine with the rule engine to fill them with realistic fake values.
* **Rare-category pooling.** `min_category_freq` merges rare values into `__other__`,
  so outliers that could identify a person are not reproduced.
* **No raw rows in the model.** A saved model holds only quantiles, frequencies and a
  correlation matrix.

### Quality and privacy metrics

| Metric | Meaning |
|---|---|
| Column shapes | `1 − KS statistic` (numbers, dates) or `1 − total variation distance` (categories), averaged |
| Column pairs | `1 − mean |Δρ| / 2` between the real and synthetic Spearman correlation matrices |
| Exact-match rate | share of synthetic rows identical to a real row |
| DCR ratio | median distance from synthetic rows to their closest real row, divided by the same distance among real rows. Values below 1 suggest memorisation. |

### Rule engine column types

| Type | Purpose | Key fields |
|---|---|---|
| `context` | copy a context value or an earlier/parent column | `entity` |
| `choice` | catalog lookup filtered by context (country, gender, …) | `entity` |
| `choice_range` | uniform amount from a context-dependent range | `entity` |
| `choice_stat` | weighted categories | `range: [(value, weight), …]` |
| `choice_fix` | uniform pick from a list | `range` |
| `random_range` / `random_amount` | uniform integer / decimal | `range` |
| `normal` | Gaussian value, optional clipping | `mean`, `std`, `clip` |
| `progressive` | auto-increment ID | `index_start` |
| `rand_date` / `delta_date` | random date / date offset from another column (days) | `range`, `entity` |
| `phone_number` | pattern with `X` → digit | `pattern` |
| `function` | custom Python `fn(row, context, rng)` | `entity` |
| `uuid`, `fix_value` | random UUID / constant | `value` |

The built-in catalog has first names (by gender), surnames, cities and currencies for
🇬🇧 UK, 🇫🇷 France, 🇩🇪 Germany, 🇮🇹 Italy, 🇪🇸 Spain and 🇬🇷 Greece. Pass
`RuleEngine(entities=..., functions=...)` to add your own.

---

## Limitations

* A Gaussian copula captures **monotonic, pairwise** dependence. It approximates hard
  rules (such as `status = "hi"` exactly when `x > 0`) and multi-modal interactions
  instead of reproducing them exactly. Check the column-pair score.
* Tables are modelled one at a time. Multi-table referential structure comes from the
  rule engine (`expand`), not from the learned model.
* The privacy metrics are heuristics, not a formal guarantee such as differential privacy.
  Review the output before sharing synthetic data derived from sensitive sources.

---

## Development

```bash
pip install -e ".[dev,llm]"
pytest
python examples/erp.py out/            # employees + 110k reimbursements
python examples/learn_from_data.py     # fit → sample → evaluate demo
```

## License

MIT

## Changelog

**2.0.0 (2026-12-01)**
- New: `GaussianCopulaSynthesizer` learns from real data and samples synthetic rows
  (marginals plus a correlation structure, identifier detection, rare-category pooling,
  JSON save/load).
- New: `evaluate()` fidelity and privacy report (KS/TVD, correlation drift,
  exact matches, distance to closest record).
- New: `design_schema()` turns a plain-English description into a schema using Claude
  (structured outputs).
- New: `synthetico` CLI (`design`, `generate`, `fit`, `sample`, `evaluate`) and a `pyproject.toml` package.
- Rule engine rewritten as `RuleEngine`: seedable, no global state, pandas 2+
  compatible (v1 crashed on pandas 2 because `DataFrame.append` was removed),
  new `normal` and `uuid` types, JSON schema files, and AND-matching of catalog
  selectors, so first names now follow gender as well as country.
- Fixed: delta dates now use days (v1 used 25-hour units). The Greek surname list
  contained Hungarian names, some French surnames were mistranslated, and some
  values had stray whitespace.
- The v1 `synthetico().process_numb / process_df` API still works through a compatibility class.

- **1.1.1 (2018-10-15)**: phone number support
- **1.1.0 (2018-10-02)**: new release
- **1.0.0 (2017-03-02)**: initial release
