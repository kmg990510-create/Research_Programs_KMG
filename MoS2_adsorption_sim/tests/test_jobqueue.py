"""labkit.jobqueue with synthetic local jobs (no Docker, no research files)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from labkit.jobqueue import monitor, scheduler, spec, store  # noqa: E402


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = tmp_path / "jq_home"
    monkeypatch.setenv("LABKIT_JOBQUEUE_HOME", str(path))
    return path


def write_queue(folder: Path, text: str) -> Path:
    path = folder / "queue.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_spec_merges_defaults_steps_and_placeholders(tmp_path):
    (tmp_path / "worker.py").write_text("print(1)")
    path = write_queue(tmp_path, """
name: demo
run_dir: runs/{prefix}_{job}
vars: {tag: x1}
defaults:
  kind: docker
  image: img:1
  cores: 2
  env: {A: "1", TAG: "{tag}"}
  mounts: [{src: ".", dst: /topic, readonly: true}, {src: "{run_dir}", dst: /out}]
  command: [mpirun, -np, "{cores}", python, /topic/worker.py]
  inputs: [worker.py]
jobs:
  - name: a
    cores: 3
    steps:
      - {name: s1, env: {B: "2"}}
      - {name: prep, kind: local, command: ["{python}", "-c", "print('{{x}}')"]}
  - name: b
    after: [a]
""")
    queue = spec.load_queue(path, prefix="night1")
    a, b = queue["jobs"]
    assert a["run_dir"].endswith("night1_a")
    s1, prep = a["steps"]
    assert s1["command"][:3] == ["mpirun", "-np", "3"]
    assert s1["env"] == {"A": "1", "TAG": "x1", "B": "2"}
    assert s1["mounts"][1]["src"].endswith("night1_a")
    assert prep["kind"] == "local" and prep["command"][-1] == "print('{x}')"
    assert b["steps"][0]["name"] == "b" and b["after"] == ["a"]
    assert spec.preflight(queue, budget_cores=2)  # job a needs 3 cores


@pytest.mark.parametrize("body, message", [
    ("jobs: [{name: a, kind: local, command: [x], after: [zz]}]", "unknown jobs"),
    ("jobs: [{name: a, kind: local, command: [x], after: [b]}, "
     "{name: b, kind: local, command: [x], after: [a]}]", "cycle"),
    ("jobs: [{name: a, kind: local, command: ['{nope}']}]", "unknown placeholder"),
    ("jobs: [{name: a, kind: docker, command: [x]}]", "image"),
    ("jobs: [{name: a, kind: local, command: [x], colour: red}]", "unknown keys"),
])
def test_spec_rejects(tmp_path, body, message):
    with pytest.raises(spec.QueueError, match=message):
        spec.load_queue(write_queue(tmp_path, body))


def test_plan_starts_reserves_for_large_job():
    jobs = [{"id": 1, "cores": 2}, {"id": 2, "cores": 5}, {"id": 3, "cores": 1}]
    starts, waiting = scheduler.plan_starts(5, None, 0, 0.0, jobs)
    assert starts == [1] and waiting[2] == "cores" and waiting[3].startswith("behind")
    starts, _ = scheduler.plan_starts(5, 10.0, 0, 0.0,
                                      [{"id": 1, "cores": 1, "memory_gb": 12}, {"id": 2, "cores": 1}])
    assert starts == []  # memory blocks the first, the second waits behind it
    assert scheduler.dependency_state(["a"], {"a": "failed"}) == ("blocked", "a")
    assert scheduler.dependency_state(["a"], {"a": "running"}) == ("wait", None)


def run_daemon(con, until_s: float = 60.0) -> None:
    from labkit.jobqueue.daemon import Daemon
    daemon = Daemon(con=con, check_docker=False)
    deadline = time.time() + until_s
    while time.time() < deadline:
        daemon.tick()
        daemon.sample()
        states = [r["state"] for r in store.jobs(con)]
        if all(s in store.FINAL_STATES for s in states):
            return
        time.sleep(0.2)
    raise AssertionError(f"jobs not finished: {states}")


def test_daemon_runs_local_jobs_within_budget(tmp_path, home):
    (home).mkdir(parents=True, exist_ok=True)
    (home / "settings.json").write_text(json.dumps({"cores": 3}))
    script = tmp_path / "work.py"
    script.write_text(
        "import json, sys, time\n"
        "from pathlib import Path\n"
        "out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)\n"
        "(out / 'start').write_text(str(time.time()))\n"
        "json.dump({'done': 1, 'total': 2, 'unit': 'parts'}, open(out / 'progress.json', 'w'))\n"
        "time.sleep(float(sys.argv[2]))\n"
        "(out / 'end').write_text(str(time.time()))\n"
        "sys.exit(int(sys.argv[3]))\n")
    path = write_queue(tmp_path, f"""
run_dir: runs/{{prefix}}_{{job}}
defaults:
  kind: local
  cores: 2
  command: ["{{python}}", "{script.as_posix()}", "{{run_dir}}", "1.5", "0"]
jobs:
  - name: a
  - name: b
  - name: c
    cores: 1
    after: [a]
    steps:
      - {{name: one}}
      - {{name: two, command: ["{{python}}", "-c", "print('second step')"]}}
  - name: bad
    cores: 1
    command: ["{{python}}", "{script.as_posix()}", "{{run_dir}}", "0", "3"]
  - name: after_bad
    cores: 1
    after: [bad]
  - name: slow
    cores: 1
    timeout_minutes: 0.03
    command: ["{{python}}", "{script.as_posix()}", "{{run_dir}}", "60", "0"]
""")
    queue = spec.load_queue(path, prefix="t1")
    con = store.connect()
    store.add_queue(con, queue, {})
    run_daemon(con)
    jobs = {r["name"]: r for r in store.jobs(con)}
    assert {k: v["state"] for k, v in jobs.items()} == {
        "a": "done", "b": "done", "c": "done", "bad": "failed", "after_bad": "skipped",
        "slow": "timeout"}

    def times(name):
        run = tmp_path / "runs" / f"t1_{name}"
        return float((run / "start").read_text()), float((run / "end").read_text())

    a, b = times("a"), times("b")
    assert a[1] <= b[0] or b[1] <= a[0], "2+2 cores must not overlap in a 3-core budget"
    assert times("c")[0] >= a[1]
    log = (tmp_path / "runs" / "t1_c" / "_jobqueue" / "stdout.log").read_text()
    assert "second step" in log
    result = json.loads((tmp_path / "runs" / "t1_bad" / "_jobqueue" / "result.json").read_text())
    assert result["state"] == "failed" and result["exit_code"] == 3
    meta = json.loads((tmp_path / "runs" / "t1_a" / "_jobqueue" / "metadata.json").read_text())
    assert meta["cores"] == 2 and meta["queue"] == "t1"
    snap = monitor.snapshot(con)
    assert snap["total"]["jobs"] == 0  # nothing active any more
    assert {r["name"] for r in snap["recent"]} <= set(jobs)


def test_resubmit_adds_only_new_jobs_and_cancel(tmp_path, home):
    path = write_queue(tmp_path, """
defaults: {kind: local, command: [x]}
jobs: [{name: a}, {name: b}]
""")
    con = store.connect()
    _, added = store.add_queue(con, spec.load_queue(path, prefix="q"), {})
    assert added == ["a", "b"]
    path.write_text("defaults: {kind: local, command: [x]}\n"
                    "jobs: [{name: a}, {name: b}, {name: c}]\n")
    _, added = store.add_queue(con, spec.load_queue(path, prefix="q"), {})
    assert added == ["c"]
    from labkit.jobqueue import cli
    assert cli.main(["stop", "--prefix", "q"]) == 0
    assert {r["state"] for r in store.jobs(con)} == {"cancelled"}


def test_monitor_renders_running_snapshot(home):
    con = store.connect()
    store.set_meta(con, "daemon", {"pid": 1, "heartbeat": time.time(), "cores": 5})
    store.set_meta(con, "host", {"percpu": [50.0] * 4, "logical": 4, "physical": 2,
                                 "mem_used_gb": 3.0, "mem_total_gb": 8.0,
                                 "top": [{"name": "python.exe", "cores": 1.0, "mem_gb": 0.5, "count": 2}]})
    queue = {"prefix": "m", "name": "m", "source": "x", "root": "x", "priority": 0,
             "python_path": [], "jobs": [
                 {"name": "j", "after": [], "cores": 2, "memory_gb": None, "timeout_minutes": 60,
                  "run_dir": "x", "inputs": [], "progress": None, "eta_key": "k",
                  "steps": [{"name": "s", "kind": "local", "command": ["x"]}]}]}
    store.add_queue(con, queue, {})
    store.update_job(con, 1, state="running", started_at=time.time() - 600,
                     progress={"done": 1, "total": 4, "unit": "images"}, cpu_cores=1.9, mem_gb=2.0)
    snap = monitor.snapshot(con)
    run = snap["running"][0]
    assert run["basis"] == "progress" and 1700 < run["est_s"] < 1900
    assert 2900 < run["max_s"] < 3100
    from rich.console import Console
    console = Console(record=True, width=160)
    console.print(monitor.render(snap))
    text = console.export_text()
    assert "m/j" in text and "25% 1/4 images" in text and "python.exe" in text


def test_spec_extends_templates_and_named_steps(tmp_path):
    (tmp_path / "base.yaml").write_text("""
name: base
vars: {config: a.yaml}
defaults: {kind: docker, image: img, cores: 2, env: {STAGE: "{step}"}, command: [run, "{config}"]}
templates:
  prep: {kind: local, command: ["{python}", prep.py, "{step_names}"]}
jobs: [{name: ignored}]
""", encoding="utf-8")
    path = write_queue(tmp_path, """
extends: base.yaml
vars: {config: b.yaml}
jobs:
  - {name: j, steps: [prep, gas, {name: neb, timeout_minutes: 5}]}
""")
    queue = spec.load_queue(path)
    assert queue["name"] == "queue" and [j["name"] for j in queue["jobs"]] == ["j"]
    prep, gas, neb = queue["jobs"][0]["steps"]
    assert prep["kind"] == "local" and prep["command"][-1] == "prep,gas,neb" and "mounts" not in prep
    assert gas["env"] == {"STAGE": "gas"} and gas["command"] == ["run", "b.yaml"]
    assert neb["timeout_minutes"] == 5
