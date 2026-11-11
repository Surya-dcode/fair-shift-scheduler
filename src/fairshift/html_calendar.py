"""Render a single self-contained HTML page: calendar, person filter, fairness panel."""

from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING

from .config import DAY_NAMES, Problem

if TYPE_CHECKING:
    from .fairness import MetricReport
    from .report import PersonSummary
    from .solver import SolveResult

_KNOWN_COLORS = {
    "early": "#d08a16",
    "day": "#2f9e8f",
    "evening": "#7a5cc4",
    "overnight": "#3b5bb5",
}
_FALLBACK = ["#c4553b", "#4f8a3a", "#b0477d", "#5f7f95", "#8a6d3b"]

_CSS = """
:root {
  --bg: #f6f5f2; --panel: #ffffff; --ink: #1f2328; --muted: #5d6470;
  --line: #dedbd3; --soft: #efede7; --accent: #2b5fd9; --dim: 0.28;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #15171a; --panel: #1e2125; --ink: #e8e6e1; --muted: #9aa0a8;
    --line: #33373d; --soft: #262a2f; --accent: #7ea2ff; --dim: 0.25;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink);
  font: 14px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
.wrap { max-width: 1240px; margin: 0 auto; padding: 24px 16px 48px; }
h1 { font-size: 22px; margin: 0 0 4px; }
h2 { font-size: 15px; margin: 0 0 12px; }
.sub { color: var(--muted); margin: 0 0 18px; }
.ok { color: #2f8a4f; font-weight: 600; }
.bad { color: #c0392b; font-weight: 600; }
.controls { display: flex; flex-wrap: wrap; gap: 12px 20px; align-items: center;
  background: var(--panel); border: 1px solid var(--line); border-radius: 10px;
  padding: 10px 14px; margin-bottom: 16px; }
.controls label { color: var(--muted); }
select { font: inherit; color: var(--ink); background: var(--soft); border: 1px solid var(--line);
  border-radius: 6px; padding: 4px 8px; }
.legend { display: flex; gap: 14px; flex-wrap: wrap; margin-left: auto; }
.legend span::before { content: ""; display: inline-block; width: 10px; height: 10px;
  border-radius: 3px; background: var(--c); margin-right: 6px; vertical-align: -1px; }
.layout { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 16px; align-items: start; }
.layout > * { min-width: 0; }
@media (max-width: 980px) { .layout { grid-template-columns: minmax(0, 1fr); } }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 14px; }
.cal-scroll { overflow-x: auto; }
.cal { display: grid; gap: 6px; min-width: 760px; }
.cal .head { font-weight: 600; text-align: center; padding: 4px 0; }
.cal .head small { display: block; font-weight: 400; color: var(--muted); }
.cal .rowlabel { font-weight: 600; text-transform: capitalize; padding-top: 8px; color: var(--muted); }
.cell { display: flex; flex-direction: column; gap: 6px; }
.shift { border: 1px solid var(--line); border-left: 4px solid var(--c); border-radius: 7px;
  background: var(--soft); padding: 6px 7px; transition: opacity .15s; }
.shift .t { font-size: 12px; color: var(--muted); }
.chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
.chip { font-size: 12px; padding: 1px 7px; border-radius: 999px; background: var(--panel);
  border: 1px solid var(--line); }
.chip.me { background: var(--c); border-color: var(--c); color: #fff; font-weight: 600; }
body.filtering .shift:not(.match) { opacity: var(--dim); }
body.only .shift:not(.match) { display: none; }
.metric { padding: 10px 0; border-top: 1px solid var(--line); }
.metric:first-of-type { border-top: 0; padding-top: 0; }
.metric h3 { font-size: 13px; margin: 0 0 4px; text-transform: capitalize; }
.nums { display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px; margin: 6px 0 8px; }
.nums div { background: var(--soft); border-radius: 6px; padding: 4px 6px; }
.nums b { display: block; font-size: 14px; }
.nums span { font-size: 11px; color: var(--muted); }
.bars { display: grid; grid-template-columns: 64px 1fr 34px; gap: 3px 8px; align-items: center; font-size: 12px; }
.bar { position: relative; height: 10px; background: var(--soft); border-radius: 5px; }
.bar i { position: absolute; left: 0; top: 0; bottom: 0; background: var(--accent); border-radius: 5px; opacity: .8; }
.bar u { position: absolute; top: -3px; bottom: -3px; width: 2px; background: var(--ink); }
.bars .n { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bars .v { text-align: right; color: var(--muted); }
.bars .sel { font-weight: 700; color: var(--ink); }
.note { color: var(--muted); font-size: 12px; margin: 8px 0 0; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th, td { padding: 6px 8px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }
th:first-child, td:first-child { text-align: left; }
th { color: var(--muted); font-weight: 600; text-transform: capitalize; }
tr.sel td { background: var(--soft); font-weight: 600; }
.table-scroll { overflow-x: auto; }
.people { margin-top: 16px; }
"""

_JS = """
(function () {
  var sel = document.getElementById('person');
  var only = document.getElementById('only');
  function apply() {
    var who = sel.value;
    document.body.classList.toggle('filtering', who !== '');
    document.body.classList.toggle('only', who !== '' && only.checked);
    document.querySelectorAll('.shift').forEach(function (el) {
      var names = el.getAttribute('data-people').split('|');
      el.classList.toggle('match', who !== '' && names.indexOf(who) >= 0);
    });
    document.querySelectorAll('.chip').forEach(function (el) {
      el.classList.toggle('me', el.getAttribute('data-name') === who);
    });
    document.querySelectorAll('[data-row]').forEach(function (el) {
      el.classList.toggle('sel', el.getAttribute('data-row') === who);
    });
  }
  // A link ending in #Name opens the page filtered to that person.
  var start = decodeURIComponent(location.hash.slice(1));
  if (start && Array.prototype.some.call(sel.options, function (o) { return o.value === start; })) {
    sel.value = start;
  }
  sel.addEventListener('change', function () {
    history.replaceState(null, '', sel.value ? '#' + encodeURIComponent(sel.value) : location.pathname);
    apply();
  });
  only.addEventListener('change', apply);
  apply();
})();
"""


def type_colors(problem: Problem) -> dict[str, str]:
    colors, k = {}, 0
    for t in problem.shift_types:
        if t in _KNOWN_COLORS:
            colors[t] = _KNOWN_COLORS[t]
        else:
            colors[t] = _FALLBACK[k % len(_FALLBACK)]
            k += 1
    return colors


def _fmt(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def render_html(
    problem: Problem,
    result: SolveResult,
    summaries: list[PersonSummary],
    reports: list[MetricReport],
) -> str:
    colors = type_colors(problem)
    types = problem.shift_types
    days = sorted({s.day for s in problem.shifts})
    e = escape

    parts: list[str] = []
    add = parts.append
    add("<!doctype html>\n<html lang='en'>\n<head>\n<meta charset='utf-8'>")
    add("<meta name='viewport' content='width=device-width, initial-scale=1'>")
    add(f"<title>{e(problem.name)}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n<div class='wrap'>")
    total_hours = sum(s.duration * s.headcount for s in problem.shifts) / 60
    status_cls = "ok" if result.status == "optimal" else "bad" if not result.found else ""
    add(f"<h1>{e(problem.name)}</h1>")
    add(
        f"<p class='sub'>Solver status: <span class='{status_cls}'>{e(result.status)}</span> · "
        f"{len(problem.people)} people · {len(problem.shifts)} shifts · "
        f"{sum(s.headcount for s in problem.shifts)} slots · {_fmt(total_hours)} person-hours</p>"
    )

    add("<div class='controls'><label for='person'>Show</label><select id='person'>")
    add("<option value=''>Everyone</option>")
    for p in problem.people:
        add(f"<option value='{e(p.name)}'>{e(p.name)}</option>")
    add("</select><label><input type='checkbox' id='only'> only their shifts</label>")
    add("<div class='legend'>")
    for t in types:
        add(f"<span style='--c:{colors[t]}'>{e(t)}</span>")
    add("</div></div>")

    add("<div class='layout'><div>")
    add("<section class='card'><h2>Week</h2><div class='cal-scroll'>")
    add(f"<div class='cal' style='grid-template-columns: 80px repeat({len(days)}, minmax(0, 1fr))'>")
    add("<div></div>")
    for d in days:
        sample = next(s for s in problem.shifts if s.day == d)
        date = f"<small>{sample.date.strftime('%b')} {sample.date.day}</small>" if sample.date else ""
        add(f"<div class='head'>{DAY_NAMES[d % 7]}{date}</div>")
    for t in types:
        add(f"<div class='rowlabel'>{e(t)}</div>")
        for d in days:
            add("<div class='cell'>")
            for s in problem.shifts:
                if s.day != d or s.type != t:
                    continue
                names = result.assignments.get(s.id, [])
                data = "|".join(names)
                add(
                    f"<div class='shift' style='--c:{colors[t]}' data-people='{e(data)}' "
                    f"title='{e(s.label)}, needs {s.headcount}'>"
                )
                add(f"<div class='t'>{s.time_range}</div><div class='chips'>")
                for n in names:
                    add(f"<span class='chip' data-name='{e(n)}'>{e(n)}</span>")
                add("</div></div>")
            add("</div>")
    add("</div></div></section>")

    add("<section class='card people'><h2>People</h2><div class='table-scroll'><table><thead><tr>")
    heads = ["person", "hours", "fair share", "max", *types, "preferred", "avoided"]
    add("".join(f"<th>{e(h)}</th>" for h in heads) + "</tr></thead><tbody>")
    for s in summaries:
        cells = [e(s.name), _fmt(s.hours), _fmt(s.fair_share_hours), _fmt(s.max_hours)]
        cells += [str(s.counts[t]) for t in types] + [str(s.preferred), str(s.avoided)]
        add(f"<tr data-row='{e(s.name)}'>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    add("</tbody></table></div></section></div>")

    add("<aside class='card'><h2>Fairness</h2>")
    for r in reports:
        add("<div class='metric'>")
        title = "total hours" if r.metric == "hours" else f"{r.metric} shifts"
        add(f"<h3>{e(title)}</h3><div class='nums'>")
        for label, value in (
            ("min", _fmt(r.min)),
            ("max", _fmt(r.max)),
            ("spread", _fmt(r.spread)),
            ("Gini", f"{r.gini_raw:.2f}"),
        ):
            add(f"<div><b>{value}</b><span>{label}</span></div>")
        add("</div><div class='bars'>")
        top = max([*r.actual.values(), *r.share.values(), 1e-9])
        for p in problem.people:
            actual, share = r.actual[p.name], r.share[p.name]
            add(f"<span class='n' data-row='{e(p.name)}'>{e(p.name)}</span>")
            add(
                f"<span class='bar' title='actual {_fmt(actual)}, fair share {_fmt(share)}'>"
                f"<i style='width:{100 * actual / top:.1f}%'></i>"
                f"<u style='left:{100 * share / top:.1f}%'></u></span>"
            )
            add(f"<span class='v'>{_fmt(actual)}</span>")
        add("</div>")
        add(
            f"<p class='note'>actual / fair share: {r.ratio_min:.2f} to {r.ratio_max:.2f}. "
            "The tick marks each person's fair share.</p></div>"
        )
    add(
        "<p class='note'>Fair share splits the week's demand in proportion to what each person can "
        "work (availability, max hours, overnight limits), so less availability is not counted as unfair.</p>"
    )
    add("</aside></div></div>")
    add(f"<script>{_JS}</script>\n</body>\n</html>\n")
    return "\n".join(parts)
