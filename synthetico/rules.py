"""Declarative, rule-based generator (the original Synthetico engine, rewritten).

A *table schema* is a dict::

    {"name": "employees",
     "columns": [{"type": "choice", "entity": "name", "name": "first_name"}, ...]}

(``"structure"`` is accepted as an alias of ``"columns"`` and ``"enity"`` as an
alias of ``"entity"`` so v1 schemas keep working.)

A *context* holds values shared by the rows of one table. A list of
``(value, weight)`` pairs is sampled again for every row, so
``{"country": [("it", 0.5), ("uk", 0.5)]}`` gives a 50/50 country split.
"""

from __future__ import annotations

import datetime as _dt
import random
import uuid
from typing import Any, Callable, Mapping

import pandas as pd

from .catalog import ENTITIES

RowFn = Callable[[dict, dict, random.Random], Any]


def _letters(text: str) -> str:
    table = str.maketrans("óáéôçíúàèìòùäöüß", "oaeociuaeiouaous")
    return "".join(c for c in str(text).lower().translate(table) if c.isalpha())


def email(row: dict, context: dict, rng: random.Random) -> str:
    company = context.get("company", "example")
    return f"{_letters(row.get('name', ''))}.{_letters(row.get('surname', ''))}@{_letters(company)}.com"


DEFAULT_FUNCTIONS: dict[str, RowFn] = {"email": email}


def _is_weighted(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) > 0
        and all(isinstance(v, (list, tuple)) and len(v) == 2 for v in value)
    )


def _parse_date(value: Any) -> Any:
    if isinstance(value, str):
        return _dt.date.fromisoformat(value)
    return value


class RuleEngine:
    """Generate tables from declarative schemas.

    Parameters
    ----------
    seed:
        Makes every run reproducible.
    entities:
        Extra lookup entities, merged over the built-in catalog.
    functions:
        Extra row-level functions for ``"type": "function"`` columns.
        Signature: ``fn(row, context, rng) -> value``.
    """

    def __init__(
        self,
        seed: int | None = None,
        entities: Mapping[str, dict] | None = None,
        functions: Mapping[str, RowFn] | None = None,
    ) -> None:
        self.rng = random.Random(seed)
        self.entities = {**ENTITIES, **(entities or {})}
        self.functions = {**DEFAULT_FUNCTIONS, **(functions or {})}
        self._counters: dict[str, int] = {}

    # ------------------------------------------------------------------ utils
    def _weighted(self, pairs) -> Any:
        values, weights = zip(*pairs)
        return self.rng.choices(values, weights=weights, k=1)[0]

    def _resolve_context(self, meta: Mapping[str, Any]) -> dict:
        return {k: self._weighted(v) if _is_weighted(v) else v for k, v in meta.items()}

    def _lookup(self, entity_name: str, context: dict, row: dict) -> list:
        """Return the value pools of a catalog entity that match the context/row.

        Every selector that is known (in the row or the context) must match;
        unknown selectors are ignored. If nothing matches, all pools are used.
        """
        if entity_name not in self.entities:
            raise KeyError(f"Unknown entity '{entity_name}'. Known: {sorted(self.entities)}")
        entity = self.entities[entity_name]
        known = {**context, **row}
        active = [s for s in entity.get("selectors", []) if s in known]
        pools = [
            item["values"]
            for item in entity["values_all"]
            if all(item.get(s) == known[s] for s in active)
        ]
        return pools or [item["values"] for item in entity["values_all"]]

    # ---------------------------------------------------------------- columns
    def _value(self, col: dict, context: dict, row: dict) -> Any:
        kind = col["type"]
        entity = col.get("entity", col.get("enity"))
        rng = self.rng

        if kind == "choice":
            pool = [v for p in self._lookup(entity, context, row) for v in p]
            return rng.choice(pool)
        if kind == "choice_range":
            lo, hi = rng.choice(self._lookup(entity, context, row))
            return round(rng.uniform(lo, hi), col.get("decimals", 2))
        if kind == "choice_fix":
            return rng.choice(col["range"])
        if kind == "choice_stat":
            return self._weighted(col["range"])
        if kind == "progressive":
            key = entity or col["name"]
            nxt = self._counters.get(key, col.get("index_start", 0)) + 1
            self._counters[key] = nxt
            return nxt
        if kind == "random_range":
            return rng.randint(*col["range"])
        if kind == "random_amount":
            return round(rng.uniform(*col["range"]), col.get("decimals", 2))
        if kind == "normal":
            v = rng.gauss(col["mean"], col["std"])
            if "clip" in col:
                v = min(max(v, col["clip"][0]), col["clip"][1])
            return round(v, col.get("decimals", 2))
        if kind == "fix_value":
            return col["value"]
        if kind == "phone_number":
            return "".join(str(rng.randint(0, 9)) if c == "X" else c for c in col["pattern"])
        if kind == "uuid":
            return str(uuid.UUID(int=rng.getrandbits(128), version=4))
        if kind == "rand_date":
            start, end = (_parse_date(d) for d in col["range"])
            if isinstance(start, _dt.datetime):
                return start + _dt.timedelta(seconds=rng.randint(0, int((end - start).total_seconds())))
            return start + _dt.timedelta(days=rng.randint(0, (end - start).days))
        if kind == "delta_date":
            return row[entity] + _dt.timedelta(days=rng.randint(*col["range"]))
        if kind == "context":
            if entity in context:
                return context[entity]
            if entity in row:
                return row[entity]
            raise KeyError(f"Column '{col['name']}': '{entity}' not found in context or row")
        if kind == "function":
            return self.functions[entity](row, context, rng)
        raise ValueError(f"Unknown column type '{kind}' (column '{col.get('name')}')")

    def _rows(self, table: dict, meta_context: Mapping[str, Any]) -> list[dict]:
        columns = table.get("columns", table.get("structure"))
        if columns is None:
            raise ValueError("Table schema needs a 'columns' list")
        count = self._resolve_context(meta_context).get("number", 1)
        rows = []
        for _ in range(int(count)):
            context = self._resolve_context(meta_context)
            row: dict = {}
            for col in columns:
                for old, new in col.get("rename", []):
                    if old in context:
                        context[new] = context[old]
                    if old in row:
                        row[new] = row[old]
                row[col["name"]] = self._value(col, context, row)
            rows.append(row)
        return rows

    # ------------------------------------------------------------------- API
    def generate(self, n: int, table: dict, context: Mapping[str, Any] | None = None) -> pd.DataFrame:
        """Generate a table. ``context["number"]`` rows are made per draw (default 1)."""
        context = dict(context or {})
        rows = [r for _ in range(n) for r in self._rows(table, context)]
        return pd.DataFrame(rows)

    def expand(self, parent: pd.DataFrame, table: dict, context: Mapping[str, Any] | None = None) -> pd.DataFrame:
        """Generate child rows for every parent row (one-to-many).

        Each parent row is merged into the context, so child columns of type
        ``"context"`` can copy parent fields (e.g. foreign keys).
        ``context["number"]`` controls how many children each parent gets.
        """
        context = dict(context or {})
        rows = []
        for record in parent.to_dict(orient="records"):
            rows.extend(self._rows(table, {**context, **record}))
        return pd.DataFrame(rows)

    def reset_counters(self) -> None:
        self._counters.clear()

    # ------------------------------------------------- schema files (JSON)
    def from_schema(self, schema: dict) -> pd.DataFrame:
        """Generate from a self-contained schema: ``{name, rows, context, columns}``."""
        return self.generate(schema.get("rows", 100), schema, schema.get("context"))


# v1 compatibility -----------------------------------------------------------
class synthetico(RuleEngine):  # noqa: N801 - historic name
    """Deprecated v1 interface. Use :class:`RuleEngine`."""

    def process_numb(self, number, meta_context, structure_table):
        return self.generate(number, structure_table, meta_context)

    def process_df(self, df, meta_context, structure_table):
        return self.expand(df, structure_table, meta_context)
