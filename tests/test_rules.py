import datetime

import pandas as pd
import pytest

from synthetico import RuleEngine, synthetico
from synthetico.catalog import ENTITIES

PEOPLE = {
    "name": "people",
    "columns": [
        {"type": "context", "entity": "country", "name": "country"},
        {"type": "choice_stat", "name": "gender", "range": [("M", 0.5), ("F", 0.5)]},
        {"type": "choice", "entity": "name", "name": "name"},
        {"type": "choice", "entity": "surname", "name": "surname"},
        {"type": "function", "entity": "email", "name": "email"},
        {"type": "progressive", "entity": "pid", "name": "id", "index_start": 100},
        {"type": "rand_date", "name": "joined", "range": ("2020-01-01", "2020-12-31")},
        {"type": "delta_date", "entity": "joined", "name": "paid", "range": (3, 8)},
        {"type": "normal", "name": "score", "mean": 50, "std": 10, "clip": (0, 100)},
    ],
}
CTX = {"country": [("it", 0.5), ("uk", 0.5)], "company": "Acme"}


def _pool(entity, **sel):
    return {v for item in ENTITIES[entity]["values_all"]
            if all(item.get(k) == x for k, x in sel.items()) for v in item["values"]}


def test_generate_shape_and_ids():
    df = RuleEngine(seed=1).generate(200, PEOPLE, CTX)
    assert len(df) == 200
    assert list(df["id"]) == list(range(101, 301))


def test_seed_is_reproducible():
    a = RuleEngine(seed=3).generate(50, PEOPLE, CTX)
    b = RuleEngine(seed=3).generate(50, PEOPLE, CTX)
    pd.testing.assert_frame_equal(a, b)


def test_names_follow_country_and_gender():
    df = RuleEngine(seed=2).generate(300, PEOPLE, CTX)
    for row in df.itertuples():
        assert row.name in _pool("name", country=row.country, gender=row.gender)
        assert row.surname in _pool("surname", country=row.country)
        assert row.email.endswith("@acme.com")


def test_dates_and_clipping():
    df = RuleEngine(seed=4).generate(300, PEOPLE, CTX)
    assert df["joined"].between(datetime.date(2020, 1, 1), datetime.date(2020, 12, 31)).all()
    gap = (pd.to_datetime(df["paid"]) - pd.to_datetime(df["joined"])).dt.days
    assert gap.between(3, 8).all()
    assert df["score"].between(0, 100).all()


def test_expand_one_to_many():
    eng = RuleEngine(seed=5)
    parents = eng.generate(10, PEOPLE, CTX)
    child = {"columns": [
        {"type": "context", "entity": "id", "name": "parent_id"},
        {"type": "choice", "entity": "currency", "name": "currency"},
    ]}
    kids = eng.expand(parents, child, {"number": 3})
    assert len(kids) == 30
    assert set(kids["parent_id"]) == set(parents["id"])
    merged = kids.merge(parents[["id", "country"]], left_on="parent_id", right_on="id")
    assert ((merged["country"] == "uk") == (merged["currency"] == "GBP")).all()


def test_v1_interface_and_typo_keys():
    old = {"name": "t", "structure": [{"enity": "country", "type": "context", "name": "c"}]}
    df = synthetico().process_numb(5, {"country": [("fr", 1.0)], "number": 2}, old)
    assert len(df) == 10 and set(df["c"]) == {"fr"}


def test_from_schema_json(tmp_path):
    import json
    from pathlib import Path
    schema = json.loads(Path("examples/schemas/customers.json").read_text())
    df = RuleEngine(seed=0).from_schema(schema)
    assert len(df) == schema["rows"]
    assert set(df["tier"]) <= {"free", "plus", "pro"}


def test_unknown_type_raises():
    with pytest.raises(ValueError):
        RuleEngine().generate(1, {"columns": [{"type": "nope", "name": "x"}]})
