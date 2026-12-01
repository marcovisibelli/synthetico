"""Command-line interface: ``synthetico <command> ...``"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import pandas as pd

from . import __version__


def _read_table(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    unnamed = [c for c in df.columns if str(c).startswith("Unnamed:")]
    return df.drop(columns=unnamed)


def _write_table(df: pd.DataFrame, path: str | None) -> None:
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False)
        print(f"Wrote {len(df):,} rows x {df.shape[1]} columns to {path}", file=sys.stderr)
    else:
        df.to_csv(sys.stdout, index=False)


def cmd_generate(a):
    from .rules import RuleEngine

    schema = json.loads(Path(a.schema).read_text())
    if a.rows:
        schema["rows"] = a.rows
    _write_table(RuleEngine(seed=a.seed).from_schema(schema), a.output)


def cmd_fit(a):
    from .copula import GaussianCopulaSynthesizer

    model = GaussianCopulaSynthesizer(min_category_freq=a.min_category_freq, seed=a.seed).fit(_read_table(a.data))
    model.save(a.output)
    print(model.describe().to_string(index=False), file=sys.stderr)
    print(f"Saved model to {a.output}", file=sys.stderr)


def cmd_sample(a):
    from .copula import GaussianCopulaSynthesizer

    _write_table(GaussianCopulaSynthesizer.load(a.model, seed=a.seed).sample(a.rows), a.output)


def cmd_evaluate(a):
    from .evaluate import evaluate

    report = evaluate(_read_table(a.real), _read_table(a.synthetic))
    print(json.dumps(report.to_dict(), indent=2) if a.json else report)


def cmd_design(a):
    from .llm import DEFAULT_MODEL, design_schema

    schema = design_schema(a.description, model=a.model or DEFAULT_MODEL)
    if a.rows:
        schema["rows"] = a.rows
    text = json.dumps(schema, indent=2)
    if a.output:
        Path(a.output).write_text(text)
        print(f"Saved schema '{schema['name']}' ({len(schema['columns'])} columns) to {a.output}", file=sys.stderr)
    else:
        print(text)


def main(argv: list[str] | None = None) -> None:
    warnings.formatwarning = lambda msg, *_args, **_kw: f"warning: {msg}\n"
    p = argparse.ArgumentParser(prog="synthetico", description="Synthetic tabular data generator")
    p.add_argument("--version", action="version", version=f"synthetico {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate", help="generate data from a JSON schema (rule engine)")
    g.add_argument("schema")
    g.add_argument("-n", "--rows", type=int)
    g.add_argument("-o", "--output")
    g.add_argument("--seed", type=int)
    g.set_defaults(func=cmd_generate)

    f = sub.add_parser("fit", help="learn a generative model from a real CSV")
    f.add_argument("data")
    f.add_argument("-o", "--output", default="model.json")
    f.add_argument("--min-category-freq", type=float, default=0.0,
                   help="pool categories rarer than this share into __other__ (privacy)")
    f.add_argument("--seed", type=int)
    f.set_defaults(func=cmd_fit)

    s = sub.add_parser("sample", help="sample synthetic rows from a fitted model")
    s.add_argument("model")
    s.add_argument("-n", "--rows", type=int, default=1000)
    s.add_argument("-o", "--output")
    s.add_argument("--seed", type=int)
    s.set_defaults(func=cmd_sample)

    e = sub.add_parser("evaluate", help="fidelity and privacy report: real vs synthetic CSV")
    e.add_argument("real")
    e.add_argument("synthetic")
    e.add_argument("--json", action="store_true")
    e.set_defaults(func=cmd_evaluate)

    d = sub.add_parser("design", help="design a schema from a plain-English description (Claude)")
    d.add_argument("description")
    d.add_argument("-n", "--rows", type=int)
    d.add_argument("-o", "--output")
    d.add_argument("--model")
    d.set_defaults(func=cmd_design)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
