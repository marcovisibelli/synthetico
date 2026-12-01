import json
from types import SimpleNamespace

from synthetico import RuleEngine
from synthetico.llm import DESIGN_SCHEMA, design_schema

DESIGN = {
    "name": "patients", "rows": 50, "company": "clinic",
    "countries": [{"code": "it", "weight": 1.0}],
    "columns": [
        {"name": n, "type": t, "entity": e, "categories": cats, "min": lo, "max": hi, "mean": mu, "std": sd,
         "start_date": d0, "end_date": d1, "pattern": pat, "value": val, "index_start": idx}
        for n, t, e, cats, lo, hi, mu, sd, d0, d1, pat, val, idx in [
            ("id", "progressive", None, [], None, None, None, None, None, None, None, None, 1),
            ("country", "country", None, [], None, None, None, None, None, None, None, None, None),
            ("name", "choice", "name", [], None, None, None, None, None, None, None, None, None),
            ("surname", "choice", "surname", [], None, None, None, None, None, None, None, None, None),
            ("email", "email", None, [], None, None, None, None, None, None, None, None, None),
            ("blood", "choice_stat", None, [{"value": "A", "weight": 2}, {"value": "O", "weight": 2}],
             None, None, None, None, None, None, None, None, None),
            ("age", "random_range", None, [], 90, 18, None, None, None, None, None, None, None),
            ("bmi", "normal", None, [], 15, 45, 26, 4, None, None, None, None, None),
            ("visit", "rand_date", None, [], None, None, None, None, "2025-01-01", "2025-06-30", None, None, None),
        ]
    ],
}


class FakeClient:
    def __init__(self):
        self.kwargs = None
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps(DESIGN))])


def test_design_schema_builds_runnable_schema():
    client = FakeClient()
    schema = design_schema("a table of clinic patients", client=client)
    assert client.kwargs["model"] == "claude-opus-5-5"
    assert client.kwargs["output_config"]["format"]["schema"] is DESIGN_SCHEMA
    df = RuleEngine(seed=0).from_schema(schema)
    assert len(df) == 50
    assert df["age"].between(18, 90).all()          # min/max swapped by the model are repaired
    assert df["bmi"].between(15, 45).all()
    assert set(df["blood"]) <= {"A", "O"}
    assert df["email"].str.endswith("@clinic.com").all()


def test_schema_is_strict():
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(DESIGN_SCHEMA)
