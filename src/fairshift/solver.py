"""CP-SAT model: hard rules as constraints, fairness and preferences as the objective."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from . import rules as R
from .config import Problem, fmt_hours
from .fairness import HOURS, eligible, fair_shares, metrics

# One "point" in the objective is a minute of work or 1/60 of a shift, so
# 60 points means one hour or one shift. Weights in the config are per 60 points.
POINTS = 60

_STATUS = {
    cp_model.OPTIMAL: "optimal",
    cp_model.FEASIBLE: "feasible",
    cp_model.INFEASIBLE: "infeasible",
    cp_model.MODEL_INVALID: "invalid",
    cp_model.UNKNOWN: "unknown",
}


@dataclass
class SolveResult:
    status: str
    assignments: dict[str, list[str]] = field(default_factory=dict)
    objective: float | None = None
    best_bound: float | None = None
    wall_time: float = 0.0

    @property
    def found(self) -> bool:
        return self.status in ("optimal", "feasible")


@dataclass
class Requirement:
    """A requirement that can be switched on or off, used to find conflicts."""

    kind: str  # "coverage", "role" or one of the rule names in rules.py
    text: str
    shift_id: str | None = None
    person: str | None = None


@dataclass
class _Built:
    model: cp_model.CpModel
    x: dict[tuple[int, int], cp_model.IntVar]
    shortfall: dict[str, cp_model.IntVar] = field(default_factory=dict)
    role_shortfall: dict[tuple[str, str], cp_model.IntVar] = field(default_factory=dict)
    assumptions: list[tuple[cp_model.IntVar, Requirement]] = field(default_factory=list)


def _build(problem: Problem, mode: str) -> _Built:
    """Build the model.

    mode "solve": every hard rule is a constraint, objective is fairness.
    mode "relax": coverage may fall short; objective is the smallest shortfall.
    mode "core":  every requirement is guarded by an assumption literal, no objective.
    """
    m = cp_model.CpModel()
    people, shifts = problem.people, problem.shifts
    x = {
        (pi, si): m.NewBoolVar(f"x[{p.name},{s.id}]")
        for pi, p in enumerate(people)
        for si, s in enumerate(shifts)
        if eligible(problem, p, s)
    }
    built = _Built(m, x)

    def guard(req: Requirement) -> list[cp_model.IntVar]:
        if mode != "core":
            return []
        lit = m.NewBoolVar(f"assume[{req.kind},{req.shift_id},{req.person}]")
        built.assumptions.append((lit, req))
        return [lit]

    # Coverage: exactly the required headcount, and role minimums.
    for si, s in enumerate(shifts):
        on = [x[pi, si] for pi in range(len(people)) if (pi, si) in x]
        if mode == "relax":
            short = m.NewIntVar(0, s.headcount, f"short[{s.id}]")
            m.Add(sum(on) + short == s.headcount)
            built.shortfall[s.id] = short
        else:
            lits = guard(Requirement("coverage", f"{s.label} needs {s.headcount} " + _people(s.headcount), s.id))
            m.Add(sum(on) == s.headcount).OnlyEnforceIf(lits)
        for role, need in s.roles:
            holders = [x[pi, si] for pi, p in enumerate(people) if (pi, si) in x and role in p.roles]
            if mode == "relax":
                rshort = m.NewIntVar(0, need, f"role_short[{s.id},{role}]")
                m.Add(sum(holders) + rshort >= need)
                built.role_shortfall[s.id, role] = rshort
            else:
                lits = guard(Requirement("role", f"{s.label} needs {need} with role '{role}'", s.id))
                m.Add(sum(holders) >= need).OnlyEnforceIf(lits)

    # Pairwise rules: overlap is always hard; rest and back-to-back overnights can be assumptions.
    person_guards: dict[tuple[int, str], list[cp_model.IntVar]] = {}

    def person_guard(pi: int, rule: str) -> list[cp_model.IntVar]:
        if (pi, rule) not in person_guards:
            p = people[pi]
            person_guards[pi, rule] = guard(Requirement(rule, _rule_sentence(problem, rule, p.name), person=p.name))
        return person_guards[pi, rule]

    for i, j, rule in R.conflicting_pairs(problem):
        for pi in range(len(people)):
            if (pi, i) in x and (pi, j) in x:
                lits = [] if rule == R.OVERLAP else person_guard(pi, rule)
                m.AddBoolOr([x[pi, i].Not(), x[pi, j].Not()]).OnlyEnforceIf(lits)

    for pi, p in enumerate(people):
        mine = [si for si in range(len(shifts)) if (pi, si) in x]
        if not mine:
            continue
        hours = sum(shifts[si].duration * x[pi, si] for si in mine)
        m.Add(hours <= p.max_minutes).OnlyEnforceIf(person_guard(pi, R.MAX_HOURS))

        cap = problem.rules.max_overnights_per_week
        overnights = [x[pi, si] for si in mine if problem.is_overnight(shifts[si])]
        if cap is not None and len(overnights) > cap:
            m.Add(sum(overnights) <= cap).OnlyEnforceIf(person_guard(pi, R.MAX_OVERNIGHTS))

        per_day = problem.rules.max_shifts_per_day
        by_day: dict[int, list[cp_model.IntVar]] = {}
        for si in mine:
            by_day.setdefault(shifts[si].day, []).append(x[pi, si])
        for day_vars in by_day.values():
            if len(day_vars) > per_day:
                m.Add(sum(day_vars) <= per_day).OnlyEnforceIf(person_guard(pi, R.MAX_PER_DAY))

    if mode == "relax":
        # Blame the shifts with the fewest eligible people first: a missing slot
        # costs a bit less on a shift that few people can work.
        cost = []
        for si, s in enumerate(shifts):
            n = sum(1 for pi in range(len(people)) if (pi, si) in x)
            cost.append((1000 + n) * built.shortfall[s.id])
        cost += [1000 * v for v in built.role_shortfall.values()]
        m.Minimize(sum(cost))
    elif mode == "solve":
        _add_objective(problem, built)
    return built


def _people(n: int) -> str:
    return "person" if n == 1 else "people"


def _rule_sentence(problem: Problem, rule: str, name: str) -> str:
    r = problem.rules
    return {
        R.REST: f"{name} needs at least {fmt_hours(r.min_rest_hours * 60)} h rest between shifts",
        R.CONSECUTIVE_OVERNIGHTS: f"{name} may not work overnights on consecutive nights",
        R.MAX_OVERNIGHTS: f"{name} may work at most {r.max_overnights_per_week} overnights",
        R.MAX_PER_DAY: f"{name} may work at most {r.max_shifts_per_day} shift(s) per day",
        R.MAX_HOURS: f"{name} may work at most {fmt_hours(problem.person(name).max_minutes)} h",
    }[rule]


def _add_objective(problem: Problem, built: _Built) -> None:
    m, x = built.model, built.x
    people, shifts = problem.people, problem.shifts
    w = problem.weights
    shares = fair_shares(problem)
    terms = []

    for metric in metrics(problem):
        spread_weight = w.hours if metric == HOURS else w.shift_types
        devs = []
        lo_bound, hi_bound = 0, 0
        for pi, p in enumerate(people):
            share = shares[metric][p.name]
            if share <= 1e-9:
                continue
            if metric == HOURS:
                actual = sum(shifts[si].duration * v for (qi, si), v in x.items() if qi == pi)
                hi = p.max_minutes
            else:
                actual = sum(POINTS * v for (qi, si), v in x.items() if qi == pi and shifts[si].type == metric)
                hi = POINTS * len(shifts)
            target = round(share * POINTS)
            dev = m.NewIntVar(-target, hi, f"dev[{metric},{p.name}]")
            lo_bound, hi_bound = min(lo_bound, -target), max(hi_bound, hi)
            m.Add(dev == actual - target)
            devs.append(dev)
            if w.deviation:
                a = m.NewIntVar(0, max(target, hi), f"absdev[{metric},{p.name}]")
                m.AddAbsEquality(a, dev)
                terms.append(w.deviation * a)
        if len(devs) > 1 and spread_weight:
            lo = m.NewIntVar(lo_bound, hi_bound, f"min_dev[{metric}]")
            hi_v = m.NewIntVar(lo_bound, hi_bound, f"max_dev[{metric}]")
            for d in devs:
                m.Add(lo <= d)
                m.Add(hi_v >= d)
            terms.append(spread_weight * (hi_v - lo))

    prev = set(problem.previous)
    for (pi, si), v in x.items():
        p, s = people[pi], shifts[si]
        score = p.preference_score(s)
        if score and w.preferences:
            terms.append(-w.preferences * POINTS * score * v)
        if w.stability and (p.name, s.weekday, s.type) in prev:
            terms.append(-w.stability * POINTS * v)

    if w.min_hours:
        for pi, p in enumerate(people):
            if p.min_minutes <= 0:
                continue
            hours = sum(shifts[si].duration * v for (qi, si), v in x.items() if qi == pi)
            short = m.NewIntVar(0, p.min_minutes, f"below_min[{p.name}]")
            m.Add(short >= p.min_minutes - hours)
            terms.append(w.min_hours * short)

    if terms:
        m.Minimize(sum(terms))


def _solver(time_limit: float, seed: int, workers: int) -> cp_model.CpSolver:
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit)
    solver.parameters.random_seed = int(seed)
    solver.parameters.num_workers = int(workers)
    if workers == 1:
        # Also stop after a fixed amount of deterministic work, so a run with one
        # worker gives the same answer on a fast or a slow machine.
        solver.parameters.max_deterministic_time = float(time_limit)
    return solver


def _decode(problem: Problem, built: _Built, solver: cp_model.CpSolver) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {s.id: [] for s in problem.shifts}
    for (pi, si), v in sorted(built.x.items()):
        if solver.Value(v):
            out[problem.shifts[si].id].append(problem.people[pi].name)
    return out


def solve(problem: Problem, time_limit: float = 10.0, seed: int = 0, workers: int = 1) -> SolveResult:
    """Find a schedule that meets every hard rule and is as fair as possible."""
    started = time.perf_counter()
    built = _build(problem, "solve")
    solver = _solver(time_limit, seed, workers)
    status = _STATUS.get(solver.Solve(built.model), "unknown")
    result = SolveResult(status=status, wall_time=time.perf_counter() - started)
    if result.found:
        result.assignments = _decode(problem, built, solver)
        result.objective = solver.ObjectiveValue()
        result.best_bound = solver.BestObjectiveBound()
    return result


def solve_relaxed(problem: Problem, time_limit: float = 10.0, seed: int = 0):
    """Cover as much as possible while keeping every rule. Returns (assignments, shortfalls)."""
    built = _build(problem, "relax")
    solver = _solver(time_limit, seed, 1)
    status = solver.Solve(built.model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    shortfall = {sid: solver.Value(v) for sid, v in built.shortfall.items() if solver.Value(v)}
    role_shortfall = {k: solver.Value(v) for k, v in built.role_shortfall.items() if solver.Value(v)}
    return _decode(problem, built, solver), shortfall, role_shortfall


def conflicting_requirements(problem: Problem, time_limit: float = 10.0) -> list[Requirement] | None:
    """Return a small set of requirements that cannot all hold, or None if all can.

    Every requirement gets an assumption literal. CP-SAT reports a set of
    assumptions that is enough for infeasibility; we then drop members one at
    a time while the rest stays infeasible, so what is left is minimal.
    """
    built = _build(problem, "core")
    lits = [lit for lit, _ in built.assumptions]
    reqs = {lit.Index(): req for lit, req in built.assumptions}
    model = built.model

    def infeasible(subset: list[cp_model.IntVar], limit: float) -> tuple[bool, list[int]]:
        model.ClearAssumptions()
        model.AddAssumptions(subset)
        solver = _solver(limit, 0, 1)
        status = solver.Solve(model)
        if status == cp_model.INFEASIBLE:
            return True, list(solver.SufficientAssumptionsForInfeasibility())
        return False, []

    bad, core = infeasible(lits, time_limit)
    if not bad:
        return None
    by_index = {lit.Index(): lit for lit in lits}
    current = [by_index[i] for i in core if i in by_index] or lits
    deadline = time.perf_counter() + time_limit
    i = 0
    while i < len(current) and time.perf_counter() < deadline:
        trial = current[:i] + current[i + 1 :]
        still_bad, sub_core = infeasible(trial, max(0.5, min(2.0, deadline - time.perf_counter())))
        if still_bad:
            keep = set(sub_core) or {lit.Index() for lit in trial}
            current = [lit for lit in trial if lit.Index() in keep]
            i = min(i, len(current))
            # stay at the same position: the element now at i has not been tested
        else:
            i += 1
    model.ClearAssumptions()
    order = {"coverage": 0, "role": 1}
    found = [reqs[lit.Index()] for lit in current]
    return sorted(found, key=lambda r: (order.get(r.kind, 2), r.text))
