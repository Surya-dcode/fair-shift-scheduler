# fair-shift-scheduler

[![CI](https://github.com/Surya-dcode/fair-shift-scheduler/actions/workflows/ci.yml/badge.svg)](https://github.com/Surya-dcode/fair-shift-scheduler/actions/workflows/ci.yml)

Scheduling a week of shifts by hand means juggling classes, hour limits, rest
rules and preferences, and the result is often unfair to someone.
fair-shift-scheduler builds the week for you. You describe the people, the
shifts and the rules in a YAML file, and the tool uses Google OR-Tools CP-SAT to
find a schedule that meets every hard rule. It then spreads hours, early shifts
and overnight shifts as evenly as each person's availability allows. When no
schedule exists, it tells you which shift cannot be filled and why.

I first worked on this problem when I built a scheduling system for student
telescope operators at a university observatory. This project is a cleaner,
more general version of that idea, built on a solver. All people and data in
this repo are made up.

## The problem

A weekly roster looks simple until you write it by hand. Each person has classes
or other commitments, a weekly hour limit and some shifts they would rather not
work. Overnight shifts need rest before and after. Some shifts need a senior
person. A hand-built schedule usually takes hours, breaks a rule somewhere, and
ends up unfair to someone: the same two people get the overnights, or the person
who answers email fastest gets the best shifts.

## Approach

The schedule is a set of yes/no decisions: does person P work shift S? CP-SAT, a
constraint solver, searches over those decisions.

1. Hard rules come first. Availability, coverage, rest time, overnight limits
   and max hours are constraints. A schedule that breaks any of them is never
   returned.
2. Fairness comes next. Among the schedules that meet every hard rule, the
   solver minimizes a weighted score: how far people are from their fair share of
   hours, early shifts and overnight shifts, plus preferences and stability.
3. Every result is checked again by `checker.py`, an independent checker that
   reads the finished schedule as plain data and does not use the solver model.
4. If no schedule exists, `explain` finds the shifts that cannot be covered
   and the smallest set of requirements that conflict.

## Constraints

Hard constraints, which the solver never breaks:

| Constraint | Config | Plain-English meaning |
|---|---|---|
| Availability | `people[].blocked`, `people[].available` | Nobody works a shift that overlaps one of their blocked times (a class, a lab), or that falls outside their available windows if they list any. |
| Coverage | `shifts[].headcount` | Each shift gets exactly the number of people it needs. |
| Roles | `shifts[].roles` | A shift that needs, say, one `senior` gets at least one person with that role. |
| One place at a time | always on | Nobody works two shifts that overlap. |
| Rest | `rules.min_rest_hours` | At least this many hours between the end of one shift and the start of the next for the same person. |
| No back-to-back overnights | `rules.no_consecutive_overnights` | Nobody works overnight shifts on two nights in a row. |
| Overnight cap | `rules.max_overnights_per_week` | Nobody works more than this many overnights in the week. |
| Shifts per day | `rules.max_shifts_per_day` | Nobody starts more than this many shifts on one day. |
| Max hours | `people[].max_hours` | Nobody works more than their weekly hour limit. |

Soft goals, which the solver trades off using `weights`:

| Goal | Weight | Plain-English meaning |
|---|---|---|
| Even hours | `weights.hours` | Keep the spread (max minus min) of each person's distance from their fair share of hours small. |
| Even shift types | `weights.shift_types` | Same, for the count of each type in `fairness.balance_types` (by default early and overnight). |
| Close to fair share | `weights.deviation` | Keep each person close to their own fair share, not only the extremes. |
| Preferences | `weights.preferences` | Give people the shift types and days they prefer, and keep them off the ones they avoid. |
| Stability | `weights.stability` | Keep last week's assignments (same person, weekday and shift type) when it costs nothing else. |
| Minimum hours | `weights.min_hours` | Give people at least `min_hours` when possible. This is soft so that a tight week still gets a schedule. |

## How fairness works

Treating everyone equally on raw numbers would be unfair. Someone in class
every morning cannot take as many early shifts as someone who is free all week.
They should not count as under-scheduled, and others should not have to give up
shifts to match them.

So each person gets a **fair share** for each metric:

1. Their **capacity** is the most they could take on their own: the hours they
   could work given availability, max hours and the shifts-per-day limit; or, for
   a shift type, how many shifts of that type they are free for, after the
   overnight cap and the back-to-back rule.
2. The week's **demand** for that metric is split in proportion to capacity. That
   portion is their fair share.
3. If a person avoids a shift type, their share of that type is zero. Nobody is
   owed overnights they asked not to work, and the others' shares grow to match.

The solver minimizes `max(actual - share) - min(actual - share)` across people,
plus the total distance from share. Hours are measured in minutes and shift
counts in sixtieths of a shift, so one hour and one shift weigh the same before
weights are applied. A preference counts like one hour or one shift times its
weight.

The fairness report shows, per metric:

- `min`, `max` and `spread` of the raw numbers,
- `actual/share`, the lowest and highest ratio of actual to fair share (1.00 is
  exactly fair),
- `spread from share`, the quantity the solver minimizes,
- the Gini coefficient of the raw numbers and of the actual/share ratios (0 means
  everyone is equal).

Shifts come in whole blocks (6 or 8 hours in the example), so exact equality is
rarely possible. A spread of one shift length is often the best there is.

## Example

`examples/observatory_week.yaml` has 12 operators at a small campus observatory,
7 days and 3 shifts a day:

| Shift | Time | Needs |
|---|---|---|
| early | 07:00-13:00 | 1 operator |
| evening | 17:00-23:00 | 2 (3 on Fri and Sat) |
| overnight | 23:00-07:00 | 2, at least 1 senior |

People have class blocks, one person is only free on weekends and weekday
nights, and a few have preferences. The rules are 8 h rest, no back-to-back
overnights, at most 2 overnights per person and one shift per day.

```
fairshift solve examples/observatory_week.yaml --out examples/out --time-limit 20 --seed 0
```

Part of the text summary (`examples/out/report.txt`):

```
Status: feasible (best found within the time limit, not proven optimal).
12 people, 21 shifts, 37 slots, 250 person-hours.
Hard rules: all met.

Schedule
  Mon early      07:00-13:00  Avery
  Mon evening    17:00-23:00  Bilal, Greta
  Mon overnight  23:00-07:00  Chiara, Hiro
  Tue early      07:00-13:00  Jonas
  ...
  Sun overnight  23:00-07:00  Hiro, Kavya

People
  name    hours  share   max  early  evening  overnight  pref  avoid
  Avery      28   26.1    28      1        1          2     0      0
  Bilal      24   22.4    24      0        4          0     4      0
  Chiara     22   22.4    24      1        0          2     0      0
  Dmitri     16   18.7    20      0        0          2     0      0
  Elena      20   18.7    20      1        1          1     0      0
  Farid      26   26.1    28      1        2          1     0      0
  Greta      24   22.4    24      1        3          0     0      0
  Hiro       16   18.7    20      0        0          2     2      0
  Imani      22   22.4    24      1        0          2     0      0
  Jonas      14   14.9    16      1        0          1     1      0
  Kavya      26   26.1    28      0        3          1     2      0
  Luca       12   11.2    12      0        2          0     2      0

Fairness (people who can work the metric; share = fair share given availability)
  hours      min 12, max 28, spread 16 hours; actual/share 0.86 to 1.07; spread from share 4.5; Gini 0.135 (0.041 normalized)
  early      min 0, max 1, spread 1 shift; actual/share 0.00 to 2.43; spread from share 1.4; Gini 0.364 (0.468 normalized)
  overnight  min 0, max 2, spread 2 shifts; actual/share 0.00 to 1.50; spread from share 2.0; Gini 0.312 (0.312 normalized)
  preferences: 11 preferred assignments, 0 avoided assignments
```

How to read it:

- Raw hours range from 12 to 28, but Luca has a 12 hour limit and Avery has 28.
  Measured against fair share, everyone is between 0.86 and 1.07.
- Greta avoids overnights and Kavya avoids early shifts; neither got one. Hiro
  prefers overnights and got two.
- All four of last week's listed assignments were kept (for example Hiro on
  Monday overnight).
- Early shifts are scarce (7 slots for 11 people who can take them), so some
  people get none. The early `actual/share` range looks wide because the shares
  are small fractions of a shift.
- "Not proven optimal" means one solver thread ran out of time before it could
  prove nothing better exists. Running with `--workers 8` proves the same
  objective value optimal in a few seconds.

All outputs are in [`examples/out/`](examples/out/):

| File | Contents |
|---|---|
| `schedule.csv` | One row per assignment: shift id, day, date, start, end, type, hours, person. |
| `summary.csv` | One row per person: hours, fair share, max and min hours, counts by type, preferred and avoided assignments. |
| `fairness.json` | The per-metric numbers above, each person's actual and fair share, preference totals, and any hard rule violations found by the checker. |
| `report.txt` | The text summary. |
| `schedule.html` | A single page with no external assets: the week as a calendar colored by shift type, a person filter, a people table and a fairness panel showing each person's actual against fair share. Open it in any browser. A link ending in `#Hiro` opens it filtered to Hiro. |

## Quick start

Requires Python 3.11 or newer.

```bash
git clone https://github.com/Surya-dcode/fair-shift-scheduler.git
cd fair-shift-scheduler
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

fairshift check examples/observatory_week.yaml
fairshift solve examples/observatory_week.yaml --out out/
open out/schedule.html   # xdg-open on Linux
```

Commands:

| Command | What it does | Exit code |
|---|---|---|
| `fairshift solve config.yaml --out out/ [--time-limit 10] [--seed 0] [--workers 1]` | Builds the schedule, prints the summary and writes the files above. If no schedule exists, prints the infeasibility report instead. | 0 ok, 1 config error, 2 infeasible, 3 no schedule found in time |
| `fairshift check config.yaml` | Validates the config and prints warnings, such as a shift that fewer people can work than it needs. Does not solve. | 0 ok, 1 config error |
| `fairshift explain config.yaml [--time-limit 10]` | Explains why no schedule exists, or says that one does. | 0 feasible, 2 infeasible |

`--time-limit` is in seconds. With one worker (the default) the solver also
stops after the same amount of CP-SAT deterministic work, so a given config and
seed give the same schedule on every run. More workers search faster, but two
runs can return different schedules.

## Config format

```yaml
name: Observatory operators, sample week

rules:
  min_rest_hours: 8              # default 0
  no_consecutive_overnights: true
  max_overnights_per_week: 2     # default: no cap
  max_shifts_per_day: 1          # counted by the day a shift starts
  overnight_types: [overnight]   # which shift types count as overnight

fairness:
  balance_types: [early, overnight]

weights: {hours: 4, shift_types: 3, deviation: 1, preferences: 5, stability: 1, min_hours: 20}

shifts:
  - days: [Mon, Tue, Wed, Thu, Fri, Sat, Sun]   # or day: Tue, or date: 2026-03-03
    type: overnight
    start: "23:00"
    end: "07:00"                  # an end before the start means the next morning
    headcount: 2
    roles: {senior: 1}            # optional minimum per role

people:
  - name: Chiara
    max_hours: 24
    min_hours: 8                  # optional, soft
    roles: [senior]
    blocked:
      - {days: [Tue, Thu], start: "10:00", end: "12:30", label: class}
    available:                    # optional; if given, only these windows
      - {days: [Sat, Sun], start: "00:00", end: "24:00"}
    prefers: {types: [overnight], days: [Sat]}
    avoids: {types: [early], days: [Sun]}

previous_week:                    # optional, for stability
  - {person: Chiara, day: Mon, type: overnight}
```

Shift ids are generated as `Mon-overnight` (or `2026-03-03-overnight` for dated
shifts). Give a shift an explicit `id` if two shifts on the same day share a
type. Times may be quoted or not.

Config errors name the exact field:

```
$ fairshift check team.yaml
Config errors in team.yaml:
  - people[1] (Ben).max_hours: Input should be greater than 0
  - people[2] (Cleo).max_hours: this field is required
  - people[2] (Cleo).max_hour: unknown field (check the spelling)
```

## Reading the infeasibility report

`examples/infeasible_week.yaml` is a two-day roster that cannot be filled:

```
$ fairshift explain examples/infeasible_week.yaml
No schedule meets every hard rule.

Shifts that cannot be filled
  - Tue overnight needs 2 people; only 1 is available and allowed after the no back-to-back overnights rule and the 10 h rest rule.
      can work it: Ana
      not available: Cleo (blocked by lab, Tue 21:00-23:59); Eli (outside their available hours)
      stopped by a rule: Ben (works Mon overnight; no back-to-back overnights); Dev (works Tue evening; needs 10 h rest)

Smallest set of requirements that cannot all hold
  - Mon overnight needs 2 people
  - Tue evening needs 2 people
  - Tue overnight needs 2 people
  - Ana may not work overnights on consecutive nights
  - Ana needs at least 10 h rest between shifts
  - Ben may not work overnights on consecutive nights
  - Ben needs at least 10 h rest between shifts
  - Dev may not work overnights on consecutive nights
  - Dev needs at least 10 h rest between shifts

To fix it, make one more person available for a listed shift, lower its headcount, or relax one of the listed rules.
```

The report has two parts.

**Shifts that cannot be filled** comes from a relaxation pass. The solver keeps
every rule but lets coverage fall short, and finds the smallest shortfall. When
several shifts could be the short one, it picks the one the fewest people can
work. For that shift it lists who can work it, who is not available and why (a
blocked time, outside their available hours, or a max-hours limit shorter than
the shift), and who is stopped by a rule in the best attempt, naming the other
shift that gets in the way. A missing role gets its own line, such as
`Sat day needs 1 person with role 'lead'; nobody is available.`

**Smallest set of requirements that cannot all hold** comes from assumption
literals. Every coverage requirement and every per-person rule is switched on by
its own literal. CP-SAT returns a set of literals that is enough to make the
model infeasible, and the tool then drops members one at a time while the rest
stays infeasible. What is left is minimal: relaxing any one item on the list
makes the rest satisfiable. In the example, Mon overnight and Tue evening each
take one of Ana, Ben and Dev, and the rest rule and the back-to-back rule then
leave only one of them for Tue overnight.

When the cause is plain availability, the set is short. If only one person is
free on Tuesday night, the set is just `Tue overnight needs 2 people`, and the
first part names each blocked person and the class or block that stops them.

## Limitations

- The scheduler plans one week at a time. The overnight cap and the back-to-back rule do not look at
  the previous week; only the soft stability bonus does.
- Capacity and fair share are estimates. They respect availability, max hours,
  shifts per day and the overnight limits, but not the rest rule between shifts
  on different days.
- Weights are relative. When fairness and a preference pull in different
  directions, the weights decide. Raise `weights.preferences` to favor
  preferences more.
- Min hours are soft by design. A person can end up below `min_hours` if the
  hard rules leave no other choice; the summary shows it.
- The conflict set is minimal (no item can be dropped) but not always the
  smallest possible, and for large rosters it can be long.
- With one worker and a short time limit, larger instances may return a good
  schedule that is not proven optimal.
- Blocked and available windows repeat weekly by day name. One-off exceptions
  use `date`.

## Running tests

```bash
pip install -e ".[dev]"
ruff check .
ruff format --check .
pytest
```

The suite takes about 10 seconds. It covers:

- every hard rule on the example solution, using the independent checker and a
  few hand-written checks in the test itself,
- the checker catching each kind of broken rule,
- fairness spreads within one shift on a balanced instance, and people with less
  availability landing within one shift of their fair share,
- preferences, avoids and last week's assignments honored when nothing else is
  at stake,
- infeasible instances returning a reason that names the right shift and rules,
- readable config errors,
- identical results for the same seed with one worker.

## Project layout

```
src/fairshift/
  config.py         YAML loading, validation, times to minutes
  rules.py          pairwise rule conflicts (overlap, rest, back-to-back overnights)
  fairness.py       capacity, fair shares, spreads, Gini
  solver.py         CP-SAT model, relaxation and conflict set
  checker.py        independent hard rule checker
  explain.py        infeasibility report
  report.py         CSV, JSON and text outputs
  html_calendar.py  static HTML calendar
  cli.py            command line
examples/
  observatory_week.yaml   12 operators, 7 days, 3 shifts a day
  infeasible_week.yaml    a roster that cannot be filled
  infeasible_report.txt   output of `fairshift explain` on it
  out/                    generated outputs for the observatory week
tests/
```

## License

MIT. See [LICENSE](LICENSE).
