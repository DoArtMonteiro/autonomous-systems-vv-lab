"""Runs the test suites while scientific execution is suspended, without counting blocked tests as passed.

`src/stream_guard.rs` refuses every simulation in this build. Tests that need a new run cannot do their
work, so `tests/suspended.json` names each of them. Nothing here changes or avoids the guard.

    python scripts/suspended_tests.py state --binary target/release/vv-lab
        prints `suspended` or `enabled`, from what the built program answers to a run request
    python scripts/suspended_tests.py rust crates/vv-rocket/Cargo.toml
    python scripts/suspended_tests.py python
        runs every test that is not listed, and reports the listed ones as NOT RUN
    ... --confirm-refused
        starts only the listed tests and requires each one to fail with a refusal of the guard. A listed
        test that passes, or that fails for another reason, is an error: it hides a real result.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LISTED = ROOT / "tests/suspended.json"
SCENARIO = "scenarios/basic-mission.json"


def refused(text, listed, name=None):
    """Whether `text` shows a refusal of the guard. A few tests only report what the refusal led to, such as
    an exit code: for them `indirect` holds the exact text of the failure that was examined."""
    expected = listed["indirect"].get(name)
    return any(message in text for message in listed["refusals"]) or bool(expected and expected in text)


def report(title, ran, waiting):
    """One line in the log and, on GitHub, a warning and a line in the summary of the job."""
    line = f"{title}: {ran}; {waiting} NOT RUN (scientific execution is suspended)"
    print(line, flush=True)
    if waiting and os.environ.get("GITHUB_ACTIONS"):
        print(f"::warning title=Tests not run::{line}", flush=True)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"- {line}\n")


def state(binary, listed):
    """What the program itself answers. Anything but a clear run or a clear refusal is an error."""
    with tempfile.TemporaryDirectory(prefix="vv-state-") as folder:
        r = subprocess.run([str(binary), "run", str(ROOT / SCENARIO), "--seed", "42", "--output", str(Path(folder) / "run")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        wrote = any(Path(folder).iterdir())
    if r.returncode == 0 and wrote:
        return "enabled"
    if r.returncode != 0 and not wrote and refused(r.stderr, listed):
        return "suspended"
    sys.exit(f"the program neither ran nor refused: exit {r.returncode}\n{r.stdout[-500:]}\n{r.stderr[-500:]}")


def programs_of(manifest):
    """The test programs of a workspace, by (package/target, program, folder of the package)."""
    r = subprocess.run(["cargo", "test", "--no-run", "--locked", "--all-targets", "--message-format=json-render-diagnostics",
                        "--manifest-path", str(ROOT / manifest)], stdout=subprocess.PIPE, text=True, encoding="utf-8")
    if r.returncode != 0:
        sys.exit(r.returncode)
    found = {}
    for line in r.stdout.splitlines():
        entry = json.loads(line)
        if entry.get("reason") == "compiler-artifact" and entry.get("executable") and entry["profile"]["test"]:
            folder = Path(entry["manifest_path"]).parent
            target = entry["target"]
            found[f"{folder.name if folder != ROOT else 'vv-lab'}/{target['kind'][0]}/{target['name']}"] = (entry["executable"], folder)
    if not found:
        sys.exit(f"no test programs in {manifest}")
    return found


def blocks(output):
    """The captured output of each failed test."""
    parts = re.split(r"^---- (\S+) stdout ----$", output, flags=re.M)
    return {name: text.split("\nfailures:\n")[0] for name, text in zip(parts[1::2], parts[2::2])}


def start(program, folder, arguments):
    # `cargo test` names the toolchain for its programs. Without it, a test that builds something lets rustup
    # follow the rust-toolchain.toml of a dependency and install components in the middle of the build.
    pinned = re.search(r'^channel *= *"([^"]+)"', (ROOT / "rust-toolchain.toml").read_text("utf-8"), re.M)[1]
    return subprocess.run([program, *arguments], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace", cwd=folder,
                          env={**os.environ, "RUSTUP_TOOLCHAIN": os.environ.get("RUSTUP_TOOLCHAIN") or pinned})


def rust(manifest, confirm, listed):
    lists = listed["rust"].get(manifest, {})
    programs = programs_of(manifest)
    problems = [f"{name}: no such test program" for name in lists if name not in programs]
    passed = waiting = 0
    for name, (program, folder) in programs.items():
        names = [test for test in lists.get(name, []) if os.name != "nt" or f"{name} {test}" not in listed["unix_only"]]
        known = {line[:-6] for line in start(program, folder, ["--list"]).stdout.splitlines() if line.endswith(": test")}
        problems += [f"{name}: {test} does not exist" for test in names if test not in known]
        if confirm:
            why = blocks(start(program, folder, ["--exact", *names]).stdout) if names else {}
            for test in names:
                if test not in why:
                    problems.append(f"{name}: {test} is listed as suspended but did not fail")
                elif not refused(why[test], listed, f"{name} {test}"):
                    problems.append(f"{name}: {test} failed for a reason other than the guard:{why[test][:600]}")
                else:
                    waiting += 1
            continue
        print(f"== {name}", flush=True)
        r = start(program, folder, ["--exact", *(part for test in names for part in ("--skip", test))])
        print(r.stdout, flush=True)
        done = re.search(r"^test result: \w+\. (\d+) passed", r.stdout, re.M)
        if r.returncode != 0 or not done:
            problems.append(f"{name}: exit {r.returncode}")
        passed += int(done[1]) if done else 0
        waiting += len(names)
    if confirm:
        print(f"{manifest}: the guard refused {waiting} listed tests. They did not pass; they cannot run.")
    else:
        report(manifest, f"{passed} passed", waiting)
    return problems


def flatten(suite):
    for test in suite:
        yield from flatten(test) if isinstance(test, unittest.TestSuite) else (test,)


def class_of(name):
    return name.rpartition(".")[0]


def python(confirm, listed):
    # A listed name is a test, or a class that needs a run before any of its tests.
    names = set(listed["python"])
    tests = list(flatten(unittest.TestLoader().discover(str(ROOT / "tests"), "test_*.py")))
    ids = {test.id() for test in tests}
    classes = {class_of(name) for name in ids}
    problems = [f"{name} does not exist" for name in sorted(names - ids - classes)]
    chosen = [test for test in tests if bool({test.id(), class_of(test.id())} & names) == confirm]
    result = unittest.TextTestRunner(stream=sys.stdout if not confirm else open(os.devnull, "w", encoding="utf-8")).run(unittest.TestSuite(chosen))
    if not confirm:
        if not result.wasSuccessful():
            problems.append("the Python tests failed")
        done = result.testsRun - len(result.skipped) - len(result.failures) - len(result.errors)
        report("Python", f"{done} passed, {len(result.skipped)} skipped", len(tests) - len(chosen))
        return problems
    why = {}
    for test, text in result.failures + result.errors:
        # The error of a class has the id `setUpClass (module.Class)`; a subtest adds its parameters.
        name = re.sub(r"^setUpClass \((.+)\)$", r"\1", test.id())
        why.setdefault(re.split(r" [(\[]", name)[0], []).append(text)
    count = 0
    for name in sorted(names & (ids | classes)):
        for test in [name] if name in why or name in ids else sorted(i for i in ids if class_of(i) == name):
            if test not in why:
                problems.append(f"{test} is listed as suspended but did not fail")
            elif other := [text for text in why[test] if not refused(text, listed, test)]:
                problems.append(f"{test} failed for a reason other than the guard:\n{other[0][-900:]}")
            else:
                count += 1
    print(f"Python: the guard refused {count} listed tests or whole classes. They did not pass; they cannot run.")
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("suite", choices=("state", "rust", "python"))
    ap.add_argument("manifest", nargs="?")
    ap.add_argument("--binary", type=Path)
    ap.add_argument("--confirm-refused", action="store_true")
    options = ap.parse_args()
    # The workflow compares the printed state, so Windows must not add a carriage return to it.
    sys.stdout.reconfigure(newline="\n")
    listed = json.loads(LISTED.read_text("utf-8"))
    if options.suite == "state":
        if not options.binary:
            ap.error("state needs --binary")
        print(state(options.binary, listed))
        return 0
    if options.suite == "rust" and not options.manifest:
        ap.error("rust needs the path of a Cargo.toml")
    problems = rust(options.manifest, options.confirm_refused, listed) if options.suite == "rust" else python(options.confirm_refused, listed)
    for problem in problems:
        print(f"ERROR: {problem}", flush=True)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
