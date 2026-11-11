from __future__ import annotations

import csv
import json

import yaml

from fairshift.cli import main

from .conftest import EXAMPLES, balanced_config


def write_cfg(tmp_path, data):
    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


def test_solve_writes_all_outputs(tmp_path, capsys):
    cfg = write_cfg(tmp_path, balanced_config())
    out = tmp_path / "out"
    assert main(["solve", str(cfg), "--out", str(out), "--time-limit", "3", "--seed", "0"]) == 0
    for name in ["schedule.csv", "summary.csv", "fairness.json", "report.txt", "schedule.html"]:
        assert (out / name).exists(), name

    rows = list(csv.DictReader((out / "schedule.csv").open()))
    assert len(rows) == 14
    assert set(rows[0]) == {"shift_id", "day", "date", "start", "end", "type", "hours", "person"}

    summary = list(csv.DictReader((out / "summary.csv").open()))
    assert sum(float(r["hours"]) for r in summary) == 14 * 8

    fairness = json.loads((out / "fairness.json").read_text())
    assert fairness["hard_rule_violations"] == []
    assert [m["metric"] for m in fairness["metrics"]] == ["hours", "early", "overnight"]

    html = (out / "schedule.html").read_text()
    assert "<select id='person'>" in html
    assert "Fairness" in html
    for external in ("http://", "https://", "<link", " src="):
        assert external not in html
    assert "Hard rules: all met." in capsys.readouterr().out


def test_check_ok_and_errors(tmp_path, capsys):
    assert main(["check", str(EXAMPLES / "observatory_week.yaml")]) == 0
    assert "OK" in capsys.readouterr().out

    bad = balanced_config()
    bad["people"][0]["max_hours"] = 0
    assert main(["check", str(write_cfg(tmp_path, bad))]) == 1
    err = capsys.readouterr().err
    assert "people[0] (Ada).max_hours: Input should be greater than 0" in err


def test_check_missing_file(tmp_path, capsys):
    assert main(["check", str(tmp_path / "nope.yaml")]) == 1
    assert "cannot read file" in capsys.readouterr().err


def test_explain_and_solve_exit_codes_on_infeasible(tmp_path, capsys):
    cfg = str(EXAMPLES / "infeasible_week.yaml")
    assert main(["explain", cfg, "--time-limit", "5"]) == 2
    assert "Tue overnight needs 2 people" in capsys.readouterr().out
    assert main(["solve", cfg, "--out", str(tmp_path / "o"), "--time-limit", "5"]) == 2
    assert "Tue overnight needs 2 people" in capsys.readouterr().out
    assert not (tmp_path / "o").exists()
