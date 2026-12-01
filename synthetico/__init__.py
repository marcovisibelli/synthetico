"""Synthetico: synthetic tabular data from rules, learned models or plain English."""

from .copula import GaussianCopulaSynthesizer
from .evaluate import QualityReport, evaluate
from .rules import RuleEngine, synthetico

__version__ = "2.0.0"


def design_schema(*args, **kwargs):
    """Design a schema with Claude (lazy import; needs ``synthetico[llm]``)."""
    from .llm import design_schema as _design

    return _design(*args, **kwargs)


__all__ = [
    "RuleEngine",
    "GaussianCopulaSynthesizer",
    "QualityReport",
    "evaluate",
    "design_schema",
    "synthetico",
    "__version__",
]
