"""Load a YAML config, validate it and turn it into a normalized `Problem`.

All times are converted to minutes from Monday 00:00 of the first week, so the
rest of the package works with plain integers.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_FULL_DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_DAY_LOOKUP = {name.lower(): i for i, name in enumerate(DAY_NAMES)}
_DAY_LOOKUP.update({name: i for i, name in enumerate(_FULL_DAY_NAMES)})
_CLOCK_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
MINUTES_PER_DAY = 24 * 60


class ConfigError(Exception):
    """Raised when a config cannot be used. `messages` holds one line per problem."""

    def __init__(self, messages: list[str]):
        self.messages = list(messages)
        super().__init__("\n".join(self.messages))


# --------------------------------------------------------------------------
# YAML loading
# --------------------------------------------------------------------------


class _Loader(yaml.SafeLoader):
    """SafeLoader that keeps `23:00` as a string.

    YAML 1.1 reads unquoted `23:00` as the base-60 integer 1380. People write
    shift times without quotes all the time, so this loader drops base-60
    numbers and keeps plain decimal ints and floats.
    """


_INT = "tag:yaml.org,2002:int"
_FLOAT = "tag:yaml.org,2002:float"
_Loader.yaml_implicit_resolvers = {
    key: [(tag, rx) for tag, rx in resolvers if tag not in (_INT, _FLOAT)]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(_INT, re.compile(r"^[-+]?(?:0|[1-9][0-9_]*)$"), list("-+0123456789"))
_Loader.add_implicit_resolver(
    _FLOAT,
    re.compile(r"^[-+]?(?:[0-9][0-9_]*\.[0-9_]*|\.[0-9_]+)(?:[eE][-+]?[0-9]+)?$"),
    list("-+.0123456789"),
)


# --------------------------------------------------------------------------
# Raw schema (what the YAML looks like)
# --------------------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WindowSpec(_Strict):
    """A time window on one or more days. Used for blocked and available times."""

    day: str | None = None
    days: list[str] | None = None
    date: dt.date | None = None
    start: str
    end: str
    label: str | None = None


class PrefSpec(_Strict):
    types: list[str] = Field(default_factory=list)
    days: list[str] = Field(default_factory=list)


class PersonSpec(_Strict):
    name: str = Field(min_length=1)
    max_hours: float = Field(gt=0)
    min_hours: float = Field(default=0, ge=0)
    roles: list[str] = Field(default_factory=list)
    blocked: list[WindowSpec] = Field(default_factory=list)
    available: list[WindowSpec] | None = None
    prefers: PrefSpec = Field(default_factory=PrefSpec)
    avoids: PrefSpec = Field(default_factory=PrefSpec)


class ShiftSpec(_Strict):
    id: str | None = None
    day: str | None = None
    days: list[str] | None = None
    date: dt.date | None = None
    start: str
    end: str
    type: str = Field(min_length=1)
    headcount: int = Field(default=1, ge=1)
    roles: dict[str, int] = Field(default_factory=dict)


class RulesSpec(_Strict):
    min_rest_hours: float = Field(default=0, ge=0)
    no_consecutive_overnights: bool = True
    max_overnights_per_week: int | None = Field(default=None, ge=0)
    max_shifts_per_day: int = Field(default=1, ge=1)
    overnight_types: list[str] = Field(default_factory=lambda: ["overnight"])


class FairnessSpec(_Strict):
    balance_types: list[str] = Field(default_factory=lambda: ["early", "overnight"])


class WeightsSpec(_Strict):
    hours: int = Field(default=4, ge=0)
    shift_types: int = Field(default=3, ge=0)
    deviation: int = Field(default=1, ge=0)
    preferences: int = Field(default=5, ge=0)
    stability: int = Field(default=1, ge=0)
    min_hours: int = Field(default=20, ge=0)


class PreviousSpec(_Strict):
    person: str
    day: str
    type: str


class ConfigSpec(_Strict):
    name: str = "Weekly schedule"
    rules: RulesSpec = Field(default_factory=RulesSpec)
    fairness: FairnessSpec = Field(default_factory=FairnessSpec)
    weights: WeightsSpec = Field(default_factory=WeightsSpec)
    people: list[PersonSpec] = Field(min_length=1)
    shifts: list[ShiftSpec] = Field(min_length=1)
    previous_week: list[PreviousSpec] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Normalized problem (what the solver uses)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Interval:
    start: int
    end: int
    label: str

    def overlaps(self, start: int, end: int) -> bool:
        return self.start < end and start < self.end


@dataclass(frozen=True)
class Shift:
    id: str
    label: str
    day: int  # day offset from the first Monday; weekday is day % 7
    date: dt.date | None
    start: int  # minutes from the first Monday 00:00
    end: int
    type: str
    headcount: int
    roles: tuple[tuple[str, int], ...] = ()

    @property
    def duration(self) -> int:
        return self.end - self.start

    @property
    def weekday(self) -> int:
        return self.day % 7

    @property
    def time_range(self) -> str:
        return f"{clock(self.start)}-{clock(self.end)}"


@dataclass
class Person:
    name: str
    max_minutes: int
    min_minutes: int
    roles: frozenset[str]
    blocked: list[Interval]
    available: list[Interval] | None
    prefers_types: frozenset[str]
    prefers_days: frozenset[int]
    avoids_types: frozenset[str]
    avoids_days: frozenset[int]

    def preference_score(self, shift: Shift) -> int:
        score = 0
        score += shift.type in self.prefers_types
        score += shift.weekday in self.prefers_days
        score -= shift.type in self.avoids_types
        score -= shift.weekday in self.avoids_days
        return score

    def availability_reason(self, shift: Shift) -> str | None:
        """Return why this person cannot take the shift, or None if they can."""
        for block in self.blocked:
            if block.overlaps(shift.start, shift.end):
                return f"blocked by {block.label}"
        inside = self.available is None or any(w.start <= shift.start and shift.end <= w.end for w in self.available)
        if not inside:
            return "outside their available hours"
        return None


@dataclass
class Problem:
    name: str
    people: list[Person]
    shifts: list[Shift]
    rules: RulesSpec
    fairness: FairnessSpec
    weights: WeightsSpec
    previous: list[tuple[str, int, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def shift_types(self) -> list[str]:
        """Shift types in order of their earliest start time of day."""
        first: dict[str, int] = {}
        for s in self.shifts:
            first[s.type] = min(first.get(s.type, MINUTES_PER_DAY), s.start % MINUTES_PER_DAY)
        return sorted(first, key=lambda t: (first[t], t))

    def person(self, name: str) -> Person:
        for p in self.people:
            if p.name == name:
                return p
        raise KeyError(name)

    def shift(self, shift_id: str) -> Shift:
        for s in self.shifts:
            if s.id == shift_id:
                return s
        raise KeyError(shift_id)

    def is_overnight(self, shift: Shift) -> bool:
        return shift.type in self.rules.overnight_types

    def static_reason(self, person: Person, shift: Shift) -> str | None:
        """Why a person can never take a shift, regardless of the rest of the week."""
        reason = person.availability_reason(shift)
        if reason:
            return reason
        if shift.duration > person.max_minutes:
            return f"max {fmt_hours(person.max_minutes)} h is shorter than the shift"
        return None


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def clock(minutes: int) -> str:
    m = minutes % MINUTES_PER_DAY
    return f"{m // 60:02d}:{m % 60:02d}"


def fmt_hours(minutes: float) -> str:
    hours = minutes / 60
    return f"{hours:.0f}" if abs(hours - round(hours)) < 1e-9 else f"{hours:.1f}"


def parse_day(value: Any) -> int:
    key = str(value).strip().lower()
    if key in _DAY_LOOKUP:
        return _DAY_LOOKUP[key]
    raise ValueError(f"'{value}' is not a day name (use Mon, Tue, ... Sun)")


def parse_clock(value: Any) -> int:
    match = _CLOCK_RE.match(str(value).strip())
    if match:
        hours, minutes = int(match.group(1)), int(match.group(2))
        if minutes < 60 and (hours < 24 or (hours == 24 and minutes == 0)):
            return hours * 60 + minutes
    raise ValueError(f"'{value}' is not a valid time (use HH:MM, for example \"07:30\")")


def _day_label(day: int, date: dt.date | None) -> str:
    name = DAY_NAMES[day % 7]
    return f"{name} {date.strftime('%b')} {date.day}" if date else name


def _format_pydantic_error(err: dict[str, Any], raw: Any) -> str:
    parts: list[str] = []
    node = raw
    for item in err["loc"]:
        if isinstance(item, int):
            name = node[item].get("name") if isinstance(node, list) and isinstance(node[item], dict) else None
            parts[-1] = f"{parts[-1]}[{item}]" + (f" ({name})" if name else "")
        else:
            parts.append(str(item))
        try:
            node = node[item]
        except (KeyError, IndexError, TypeError):
            node = None
    where = ".".join(parts) or "config"
    msg = err["msg"]
    if err["type"] == "extra_forbidden":
        msg = "unknown field (check the spelling)"
    elif err["type"] == "missing":
        msg = "this field is required"
    msg = msg.removeprefix("Value error, ")
    return f"{where}: {msg}"


# --------------------------------------------------------------------------
# Loading and normalization
# --------------------------------------------------------------------------


def load_config(path: str | Path) -> Problem:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError([f"{path}: cannot read file ({exc.strerror})"]) from exc
    return parse_config(text, source=str(path))


def parse_config(text: str, source: str = "config") -> Problem:
    try:
        raw = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        problem = getattr(exc, "problem", None) or str(exc)
        raise ConfigError([f"{source}: YAML syntax error{where}: {problem}"]) from exc
    if not isinstance(raw, dict):
        raise ConfigError([f"{source}: expected a mapping with 'people' and 'shifts' at the top level"])
    try:
        spec = ConfigSpec.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError([_format_pydantic_error(e, raw) for e in exc.errors()]) from exc
    return build_problem(spec)


def build_problem(spec: ConfigSpec) -> Problem:
    errors: list[str] = []
    warnings: list[str] = []

    # Decide the calendar: day names or dates (not both).
    uses_dates = [s.date is not None for s in spec.shifts]
    base: dt.date | None = None
    if any(uses_dates):
        if not all(uses_dates):
            errors.append("shifts: use either 'date' or 'day'/'days' for every shift, not a mix")
        first = min(s.date for s in spec.shifts if s.date is not None)
        base = first - dt.timedelta(days=first.weekday())

    shifts = _build_shifts(spec, base, errors)
    if shifts:
        lo = min(s.day for s in shifts) - 1
        hi = max(s.end for s in shifts) // MINUTES_PER_DAY + 1
        horizon = range(lo, hi + 1)
    else:
        horizon = range(-1, 8)

    people: list[Person] = []
    seen_names: set[str] = set()
    for i, p in enumerate(spec.people):
        where = f"people[{i}] ({p.name})"
        if p.name in seen_names:
            errors.append(f"{where}: duplicate name '{p.name}'; names must be unique")
        seen_names.add(p.name)
        if p.min_hours > p.max_hours:
            errors.append(f"{where}: min_hours ({p.min_hours:g}) is more than max_hours ({p.max_hours:g})")
        blocked = _expand_windows(p.blocked, f"{where}.blocked", horizon, base, "blocked", errors)
        available = None
        if p.available is not None:
            available = _merge(_expand_windows(p.available, f"{where}.available", horizon, base, "available", errors))
        people.append(
            Person(
                name=p.name,
                max_minutes=round(p.max_hours * 60),
                min_minutes=round(p.min_hours * 60),
                roles=frozenset(p.roles),
                blocked=blocked,
                available=available,
                prefers_types=frozenset(p.prefers.types),
                prefers_days=frozenset(_days(p.prefers.days, f"{where}.prefers.days", errors)),
                avoids_types=frozenset(p.avoids.types),
                avoids_days=frozenset(_days(p.avoids.days, f"{where}.avoids.days", errors)),
            )
        )

    shift_types = {s.type for s in shifts}
    all_roles = {r for p in people for r in p.roles}
    for p in people:
        for t in sorted((p.prefers_types | p.avoids_types) - shift_types):
            warnings.append(f"{p.name}: preference mentions shift type '{t}', which no shift uses")
    for s in shifts:
        for role, _ in s.roles:
            if role not in all_roles:
                warnings.append(f"{s.label}: needs role '{role}', which nobody has")
    explicit_balance = "balance_types" in spec.fairness.model_fields_set
    for t in spec.fairness.balance_types:
        if shifts and explicit_balance and t not in shift_types:
            warnings.append(f"fairness.balance_types: no shift has type '{t}'")

    previous: list[tuple[str, int, str]] = []
    for i, prev in enumerate(spec.previous_week):
        where = f"previous_week[{i}]"
        if prev.person not in seen_names:
            errors.append(f"{where}: unknown person '{prev.person}'")
        try:
            previous.append((prev.person, parse_day(prev.day), prev.type))
        except ValueError as exc:
            errors.append(f"{where}.day: {exc}")

    if errors:
        raise ConfigError(errors)
    return Problem(
        name=spec.name,
        people=people,
        shifts=shifts,
        rules=spec.rules,
        fairness=spec.fairness,
        weights=spec.weights,
        previous=previous,
        warnings=warnings,
    )


def _days(values: list[str], where: str, errors: list[str]) -> list[int]:
    out = []
    for v in values:
        try:
            out.append(parse_day(v))
        except ValueError as exc:
            errors.append(f"{where}: {exc}")
    return out


def _times(start: str, end: str, where: str, errors: list[str]) -> tuple[int, int] | None:
    try:
        s = parse_clock(start)
    except ValueError as exc:
        errors.append(f"{where}.start: {exc}")
        return None
    try:
        e = parse_clock(end)
    except ValueError as exc:
        errors.append(f"{where}.end: {exc}")
        return None
    if e == s:
        errors.append(f"{where}: start and end are both {start}")
        return None
    if e < s:
        e += MINUTES_PER_DAY  # crosses midnight
    return s, e


def _day_selector(item: WindowSpec | ShiftSpec, where: str, errors: list[str]) -> list[int] | dt.date | None:
    given = [k for k in ("day", "days", "date") if getattr(item, k) is not None]
    if len(given) != 1:
        errors.append(f"{where}: give exactly one of 'day', 'days' or 'date'")
        return None
    if item.date is not None:
        return item.date
    names = [item.day] if item.day is not None else list(item.days or [])
    if not names:
        errors.append(f"{where}.days: list at least one day")
        return None
    days = _days(names, f"{where}.{given[0]}", errors)
    return days if len(days) == len(names) else None


def _build_shifts(spec: ConfigSpec, base: dt.date | None, errors: list[str]) -> list[Shift]:
    shifts: list[Shift] = []
    seen: dict[str, str] = {}
    for i, s in enumerate(spec.shifts):
        where = f"shifts[{i}]"
        times = _times(s.start, s.end, where, errors)
        selector = _day_selector(s, where, errors)
        for role, count in s.roles.items():
            if count < 1:
                errors.append(f"{where}.roles.{role}: must be at least 1")
        if sum(s.roles.values()) > s.headcount:
            errors.append(f"{where}: role minimums add up to more than the headcount ({s.headcount})")
        if s.id is not None and s.days is not None and len(s.days) > 1:
            errors.append(f"{where}: 'id' cannot be used with several 'days'; ids are generated per day")
        if times is None or selector is None:
            continue
        if isinstance(selector, dt.date):
            assert base is not None
            entries = [((selector - base).days, selector)]
        else:
            entries = [(d, None) for d in selector]
        for day, date in entries:
            day_name = DAY_NAMES[day % 7]
            sid = s.id or (f"{date.isoformat()}-{s.type}" if date else f"{day_name}-{s.type}")
            label = f"{_day_label(day, date)} {s.type}"
            if sid in seen:
                errors.append(
                    f"{where}: shift id '{sid}' is used twice ({seen[sid]} and {where}); "
                    "give one of them an explicit 'id'"
                )
                continue
            seen[sid] = where
            shifts.append(
                Shift(
                    id=sid,
                    label=label,
                    day=day,
                    date=date,
                    start=day * MINUTES_PER_DAY + times[0],
                    end=day * MINUTES_PER_DAY + times[1],
                    type=s.type,
                    headcount=s.headcount,
                    roles=tuple(sorted(s.roles.items())),
                )
            )
    shifts.sort(key=lambda sh: (sh.start, sh.end, sh.id))
    return shifts


def _expand_windows(
    windows: list[WindowSpec],
    where: str,
    horizon: range,
    base: dt.date | None,
    default_label: str,
    errors: list[str],
) -> list[Interval]:
    out: list[Interval] = []
    for i, w in enumerate(windows):
        here = f"{where}[{i}]"
        times = _times(w.start, w.end, here, errors)
        selector = _day_selector(w, here, errors)
        if times is None or selector is None:
            continue
        if isinstance(selector, dt.date):
            if base is None:
                errors.append(f"{here}: uses a date, but the shifts use day names; use 'day' here")
                continue
            offsets = [(selector - base).days]
        else:
            offsets = [o for o in horizon if o % 7 in selector]
        text = w.label or default_label
        for o in offsets:
            start, end = o * MINUTES_PER_DAY + times[0], o * MINUTES_PER_DAY + times[1]
            label = f"{text}, {DAY_NAMES[o % 7]} {clock(start)}-{clock(end)}"
            out.append(Interval(start, end, label))
    return out


def _merge(intervals: list[Interval]) -> list[Interval]:
    merged: list[Interval] = []
    for iv in sorted(intervals, key=lambda x: (x.start, x.end)):
        if merged and iv.start <= merged[-1].end:
            last = merged[-1]
            merged[-1] = Interval(last.start, max(last.end, iv.end), "available")
        else:
            merged.append(Interval(iv.start, iv.end, "available"))
    return merged
