"""Design a Synthetico schema from a plain-English description using Claude.

Claude returns a JSON document constrained by a strict JSON schema. It is
validated and converted into a rule-engine schema, so generating the data
itself is local, fast, reproducible and needs no API calls.

Requires the optional dependency: ``pip install "synthetico[llm]"`` and
Anthropic credentials (``ANTHROPIC_API_KEY`` or ``ant auth login``).
"""

from __future__ import annotations

import json
from typing import Any

from .catalog import COUNTRIES, ENTITIES

DEFAULT_MODEL = "claude-opus-5-5"

COLUMN_TYPES = [
    "choice", "choice_stat", "random_range", "random_amount", "normal", "progressive",
    "rand_date", "phone_number", "fix_value", "email", "country", "uuid",
]


def _nullable(t: str) -> dict:
    return {"anyOf": [{"type": t}, {"type": "null"}]}


_COLUMN = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "type": {"type": "string", "enum": COLUMN_TYPES},
        "entity": {"anyOf": [{"type": "string", "enum": sorted(ENTITIES)}, {"type": "null"}]},
        "categories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"value": {"type": "string"}, "weight": {"type": "number"}},
                "required": ["value", "weight"],
                "additionalProperties": False,
            },
        },
        "min": _nullable("number"),
        "max": _nullable("number"),
        "mean": _nullable("number"),
        "std": _nullable("number"),
        "start_date": _nullable("string"),
        "end_date": _nullable("string"),
        "pattern": _nullable("string"),
        "value": _nullable("string"),
        "index_start": _nullable("integer"),
    },
    "required": ["name", "type", "entity", "categories", "min", "max", "mean", "std",
                 "start_date", "end_date", "pattern", "value", "index_start"],
    "additionalProperties": False,
}

DESIGN_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "rows": {"type": "integer"},
        "company": {"type": "string"},
        "countries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"code": {"type": "string", "enum": COUNTRIES}, "weight": {"type": "number"}},
                "required": ["code", "weight"],
                "additionalProperties": False,
            },
        },
        "columns": {"type": "array", "items": _COLUMN},
    },
    "required": ["name", "rows", "company", "countries", "columns"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = f"""You design tabular synthetic-data schemas for the Synthetico generator.
Return one table whose columns realistically model the dataset the user describes.

Column types (set unused fields to null, and categories to []):
- country: the row's country, sampled from the top-level "countries" weights.
- choice: a value from a built-in catalog; set "entity" to one of {sorted(ENTITIES)}.
  name/surname/city/currency follow the row's country. Put a "country" column before them.
  First names follow gender when an earlier choice_stat column named "gender" uses the values "M" and "F".
- email: firstname.surname@company.com; needs columns named exactly "name" and "surname" earlier.
- choice_stat: a categorical value; list "categories" with weights that sum to 1.
- random_range: an integer uniformly in [min, max].
- random_amount: a decimal uniformly in [min, max].
- normal: a decimal ~ Normal(mean, std), clipped to [min, max] when they are set.
- progressive: an auto-increment ID starting after "index_start".
- rand_date: an ISO date between "start_date" and "end_date" (YYYY-MM-DD).
- phone_number: "pattern" where each X becomes a digit, e.g. "+39-3XX-XXX-XXXX".
- fix_value: the constant "value".
- uuid: a random UUID.

Country codes available: {COUNTRIES}. Use realistic ranges and category mixes for the domain.
Choose "rows" from the user's request, or 1000 if they give no number."""


def _to_engine(design: dict) -> dict:
    """Convert Claude's design document into a rule-engine schema."""
    columns: list[dict[str, Any]] = []
    for c in design["columns"]:
        t, name = c["type"], c["name"]
        if t == "country":
            col = {"type": "context", "entity": "country", "name": name}
        elif t == "choice":
            if c["entity"] not in ENTITIES:
                raise ValueError(f"Column '{name}': unknown entity {c['entity']!r}")
            col = {"type": "choice", "entity": c["entity"], "name": name}
        elif t == "email":
            col = {"type": "function", "entity": "email", "name": name}
        elif t == "choice_stat":
            total = sum(x["weight"] for x in c["categories"]) or 1.0
            col = {"type": "choice_stat", "name": name,
                   "range": [[x["value"], x["weight"] / total] for x in c["categories"]]}
        elif t in ("random_range", "random_amount"):
            lo, hi = c["min"], c["max"]
            if lo is None or hi is None:
                raise ValueError(f"Column '{name}': {t} needs min and max")
            lo, hi = min(lo, hi), max(lo, hi)
            col = {"type": t, "name": name, "range": [int(lo), int(hi)] if t == "random_range" else [lo, hi]}
        elif t == "normal":
            col = {"type": "normal", "name": name, "mean": c["mean"] or 0.0, "std": abs(c["std"] or 1.0)}
            if c["min"] is not None and c["max"] is not None:
                col["clip"] = [c["min"], c["max"]]
        elif t == "progressive":
            col = {"type": "progressive", "entity": name, "name": name, "index_start": c["index_start"] or 0}
        elif t == "rand_date":
            col = {"type": "rand_date", "name": name, "range": [c["start_date"], c["end_date"]]}
        elif t == "phone_number":
            col = {"type": "phone_number", "name": name, "pattern": c["pattern"] or "+XX-XXX-XXX-XXXX"}
        elif t == "fix_value":
            col = {"type": "fix_value", "name": name, "value": c["value"]}
        elif t == "uuid":
            col = {"type": "uuid", "name": name}
        else:  # pragma: no cover - guarded by the JSON-schema enum
            raise ValueError(f"Unsupported column type {t!r}")
        columns.append(col)

    countries = [[x["code"], x["weight"]] for x in design["countries"]] or [[c, 1] for c in COUNTRIES]
    return {
        "name": design["name"],
        "rows": max(1, int(design["rows"])),
        "context": {"country": countries, "company": design["company"]},
        "columns": columns,
    }


def design_schema(description: str, model: str = DEFAULT_MODEL, client: Any = None) -> dict:
    """Ask Claude to design a rule-engine schema for ``description``.

    ``client`` can be an existing ``anthropic.Anthropic`` instance; one is
    created from your environment credentials if omitted.
    """
    if client is None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover
            raise ImportError('LLM features need the Anthropic SDK: pip install "synthetico[llm]"') from exc
        client = anthropic.Anthropic()

    response = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": DESIGN_SCHEMA}},
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": description}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude declined to design this schema; try rephrasing the description.")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("Schema design was cut off (max_tokens); try a narrower description.")
    text = next(b.text for b in response.content if b.type == "text")
    return _to_engine(json.loads(text))
