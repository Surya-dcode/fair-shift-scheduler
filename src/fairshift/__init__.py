"""Fair weekly shift schedules with a constraint solver."""

from .checker import check_schedule
from .config import ConfigError, Problem, load_config, parse_config
from .explain import Explanation, explain
from .solver import SolveResult, solve

__version__ = "0.1.0"

__all__ = [
    "ConfigError",
    "Explanation",
    "Problem",
    "SolveResult",
    "check_schedule",
    "explain",
    "load_config",
    "parse_config",
    "solve",
]
