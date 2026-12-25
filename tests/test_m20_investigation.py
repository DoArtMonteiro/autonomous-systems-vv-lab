"""M20: investigation status and reconstruction, tested without running any simulator.

The tests read bytes, hash them and call `vv-exec investigate-status` and
`investigate-reconstruct --derive-only`, which run no simulation. They need a built `vv-exec`
(`VVLAB_EXEC`, or exec/target/{debug,release}); without one the engine tests are skipped, the
static checks still run. Studio text is compared with the engine's JSON through node, when found.
"""

import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "docs" / "evidence" / "m13" / "g3-onset"
JS = ROOT / "desktop" / "studio" / "ui" / "js"
SRC_OLD = "12b276cb182b62ee3ecda602fe5f82edec2f40163afddaa12513fdc54edcbc05"
# The simulator that M20 refers to, as committed. The working tree has carried the random-stream guard since then.
REFERENCE = "bec7b3f"
HISTORICAL_SOURCE = "295a45b26370e0390294b5a1cdbe975e7b8d0b77cbb7e07d4c2fae76a8612976"
GUARDED_SOURCE = "35e06ae08fec8ac07488a26bb0c1c8abb4940af37c7e57a9b7dafbc74466a0e1"
# The vv-lab library of the M6 evidence, which M13 and M14 also cite. src/bin/vv-repair/unit_tests.rs pins both.
HISTORICAL_LAB_SOURCE = "620f76031548075a66a2e4117956a29d1b63d846263b4aed224b74e2e2501f6b"
GUARDED_LAB_SOURCE = "670ed613a19eec86b64f123fceca8ccccb49d8a205faf9b934d9308567da9fe1"
ROCKET = ("crates/vv-rocket/src/lib.rs", "crates/vv-rocket/src")
LAB = ("src/simulation/controller_evaluation.rs", "src/simulation")
FROZEN = ("src/lib.rs", "src/main.rs", "src/engine.rs", "src/prng.rs", "src/actuator.rs", "src/simulation",
          "crates/vv-rocket", "crates/vv-ascent", "desktop/domain-rocket", "desktop/domain-ascent",
          "desktop/domain-ground", "desktop/domain-reference", "docs/evidence/m13")


def changes(diff):
    """The files and the added, removed and neighbouring lines of a diff, without blob names and positions."""
    lines = [x for x in diff.replace("\r\n", "\n").split("\n") if not x.startswith("index ")]
    return [re.sub(r"^@@ .*", "@@", x) for x in lines]



def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def find_engine():
    env = os.environ.get("VVLAB_EXEC")
    if env and Path(env).is_file():
        return Path(env)
    for sub in ("debug", "release"):
        for name in ("vv-exec.exe", "vv-exec"):
            p = ROOT / "exec" / "target" / sub / name
            if p.is_file():
                return p
    return None


ENGINE = find_engine()
NODE = shutil.which("node")


def run(args, **kw):
    return subprocess.run([str(ENGINE), *args], capture_output=True, text=True, **kw)


def write(d: Path, rel: str, data: bytes):
    p = d / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def investigation(source: str) -> bytes:
    doc = {
        "schema": "vv-investigation.v1", "engine": "vv-exec 0.12.0", "claim_id": "synthetic",
        "title": "Synthetic claim", "domain": "rocket-landing",
        "assumptions": [{"name": "onset_s", "unit": "s"}, {"name": "magnitude_m", "unit": "model"}],
        "source_sha256": source, "probes": 10,
        "artifacts": {"counterexample": {"seed": 1, "q": [1, 2], "applied": [], "description": "d",
                      "files": {"case.json": sha(b"case"), "trace.json": sha(b"trace")}}},
        "findings": {
            "verdict": {"claim": "refuted", "mechanism": [["m", "experimentally_supported"]],
                        "mitigations": [["x", "effective_with_tradeoffs"]], "evidence_grade": "exploratory"},
            "counterexample": {"seed": 1, "minimised": {"values": [0.02, 9.7]}, "registered": {"values": [0.0, 15.0]},
                               "replication": {"violated": 30, "n": 30}},
        },
    }
    return json.dumps(doc, indent=2).encode()


def make(kind: str, base: Path) -> Path:
    """The four fixtures: complete-synthetic, incomplete, mismatch, reconstructed-synthetic."""
    d = base / kind
    inv = investigation(SRC_OLD)
    write(d, "investigation.json", inv)
    listed = {"investigation.json": sha(inv), "probes.jsonl": sha(b"probes"),
              "artifacts/counterexample/case.json": sha(b"case"),
              "artifacts/counterexample/trace.json": sha(b"trace")}
    if kind != "incomplete":
        write(d, "probes.jsonl", b"probes")
        write(d, "artifacts/counterexample/case.json", b"case")
        write(d, "artifacts/counterexample/trace.json", b"trace")
    write(d, "manifest.json", json.dumps(listed, indent=2).encode())
    if kind == "mismatch":
        p = d / "probes.jsonl"
        b = bytearray(p.read_bytes())
        b[0] ^= 1
        p.write_bytes(bytes(b))
    if kind == "incomplete":
        write(d, "verification.json", json.dumps({
            "schema": "vv-investigation-verification.v1", "pass": True, "probes_recomputed": 10,
            "checks": [{"id": "source", "pass": True, "detail": f"package {SRC_OLD}, this build {SRC_OLD}"}]}).encode())
    return d


def reconstruction_for(base: Path) -> Path:
    r = base / "recon"
    write(r, "counterexample/comparison.json", json.dumps({
        "schema": "vv-reconstruction-comparison.v1", "artifact": "counterexample", "result": "identical",
        "label": "Reconstructed by this build, not the original files. Not an independent confirmation.",
        "source": {"recorded": SRC_OLD, "current": "a" * 64},
        "files": [{"file": "trace.json", "rule": "identical", "match": True}]}).encode())
    return r


def status(d: Path, *extra):
    out = run(["investigate-status", str(d), *extra])
    assert out.returncode == 0, out.stderr
    return out.stdout, json.loads(out.stdout)


def studio_view(status_text: str, signals=None):
    script = f"""
import {{ statusRows, axes, isWithdrawn, chartPlan, traceSource }} from {json.dumps((JS / 'investigation-status.js').as_uri())};
let input = '';
process.stdin.on('data', (c) => (input += c));
process.stdin.on('end', () => {{
  const s = JSON.parse(input);
  const sig = {json.dumps(signals)};
  process.stdout.write(JSON.stringify({{
    rows: statusRows(s), axes: axes(s), withdrawn: isWithdrawn(s),
    plan: chartPlan(s, 'counterexample', sig, null),
  }}));
}});
"""
    f = Path(tempfile.mkdtemp()) / "view.mjs"
    f.write_text(script, encoding="utf-8")
    try:
        out = subprocess.run([NODE, str(f)], input=status_text, capture_output=True, text=True)
    finally:
        shutil.rmtree(f.parent, ignore_errors=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@unittest.skipIf(ENGINE is None, "vv-exec is not built")
class EngineStatus(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_committed_package_is_incomplete_not_withdrawn_and_unchanged(self):
        before = {p.name: sha(p.read_bytes()) for p in PACKAGE.iterdir()}
        _, s = status(PACKAGE)
        after = {p.name: sha(p.read_bytes()) for p in PACKAGE.iterdir()}
        self.assertEqual(before, after, "status wrote into the historical package")
        self.assertEqual(s["executions"], 0)
        self.assertEqual(s["integrity"]["state"], "incomplete")
        self.assertEqual((s["integrity"]["present"], s["integrity"]["expected"]), (1, 49))
        self.assertEqual(s["recomputation"]["state"], "not_reproducible_under_current_source")
        self.assertEqual(s["recomputation"]["reconstruction"]["state"], "not_attempted")
        self.assertEqual(s["standing"]["state"], "stated")
        self.assertFalse(s["source"]["same"])
        self.assertEqual(s["source"]["recorded"], SRC_OLD)
        self.assertFalse(s["recomputation"]["attestation"]["bound"])
        self.assertIn("verification.json", s["integrity"]["unlisted"])
        ids = {i["id"] for i in s["claims"]["not_checked"]}
        self.assertTrue({"probes", "search_logs", "replication", "recorded_traces", "human_review", "grade"} <= ids)
        self.assertIn("g3-onset@sha256:" + sha((PACKAGE / "manifest.json").read_bytes()), s["package"]["id"])
        for a in s["artifacts"]:
            self.assertEqual(a["trace"], "absent")
            self.assertTrue(a["ref"].startswith(s["package"]["id"] + "/" + a["name"] + "@"))

    def test_byte_flip_is_a_mismatch_and_withdrawn(self):
        d = make("mismatch", self.tmp)
        _, s = status(d)
        self.assertEqual(s["integrity"]["state"], "mismatch")
        self.assertEqual(s["integrity"]["mismatched"][0]["path"], "probes.jsonl")
        self.assertEqual(s["standing"]["state"], "withdrawn")

    def test_studio_text_is_the_engine_text_across_four_fixtures(self):
        if NODE is None:
            self.skipTest("node is not installed")
        recon = reconstruction_for(self.tmp)
        cases = {
            "complete-synthetic": (make("complete-synthetic", self.tmp), []),
            "incomplete": (make("incomplete", self.tmp), []),
            "mismatch": (make("mismatch", self.tmp), []),
            "reconstructed-synthetic": (make("reconstructed-synthetic", self.tmp), ["--reconstruction", str(recon)]),
        }
        for name, (d, extra) in cases.items():
            with self.subTest(name):
                text, s = status(d, *extra)
                view = studio_view(text)
                rows = {r["key"]: [(i["id"], i["text"]) for i in r["items"]] for r in view["rows"]}
                self.assertEqual(rows["stated"], [(i["id"], i["text"]) for i in s["claims"]["stated_by_package"]])
                self.assertEqual(rows["checked"], [(i["id"], i["text"]) for i in s["claims"]["checked_on_this_machine"]])
                self.assertEqual(rows["not_checked"], [(i["id"], i["text"]) for i in s["claims"]["not_checked"]])
                texts = {a["key"]: a["text"] for a in view["axes"]}
                self.assertEqual(texts["integrity"], s["integrity"]["text"])
                self.assertEqual(texts["recomputation"], s["recomputation"]["text"])
                self.assertEqual(texts["reconstruction"], s["recomputation"]["reconstruction"]["text"])
                self.assertEqual(view["withdrawn"], s["standing"]["state"] == "withdrawn")
                if view["withdrawn"]:
                    standing = [a for a in view["axes"] if a["key"] == "standing"][0]
                    self.assertEqual(standing["label"], "Withdrawn")
                    self.assertEqual(standing["text"], s["standing"]["text"])
                else:
                    self.assertNotIn("Withdrawn", [a["label"] for a in view["axes"]])
        # The states the four fixtures are meant to show.
        self.assertEqual(status(cases["complete-synthetic"][0])[1]["integrity"]["state"], "complete")
        self.assertEqual(status(cases["incomplete"][0])[1]["integrity"]["state"], "incomplete")
        self.assertEqual(status(cases["reconstructed-synthetic"][0], "--reconstruction", str(recon))[1]["recomputation"]["state"],
                         "artifacts_reconstructed")

    def test_no_trace_state_has_no_chart_series(self):
        if NODE is None:
            self.skipTest("node is not installed")
        d = make("incomplete", self.tmp)
        text, _ = status(d)
        plan = studio_view(text, signals=None)["plan"]
        self.assertEqual(plan["mode"], "none")
        self.assertEqual(plan["series"], [])
        self.assertIn("No recorded trace available in this package", plan["message"])
        # Signals handed in for an artifact whose trace is absent are still not drawn.
        sig = {"series": [{"id": "alt_rejected", "t": [0], "v": [0], "role": "flag", "unit": ""}], "events": []}
        self.assertEqual(studio_view(text, signals=sig)["plan"]["series"], [])

    def test_reconstructed_trace_is_badged_with_per_file_status(self):
        if NODE is None:
            self.skipTest("node is not installed")
        recon = reconstruction_for(self.tmp)
        d = make("reconstructed-synthetic", self.tmp)
        text, s = status(d, "--reconstruction", str(recon))
        sig = {"series": [{"id": "alt_rejected", "t": [0, 1], "v": [0, 1], "role": "flag", "unit": ""}], "events": []}
        plan = studio_view(text, signals=sig)["plan"]
        self.assertEqual(plan["mode"], "reconstructed")
        self.assertEqual(plan["badge"], s["artifacts"][0]["reconstruction"]["badge"])
        self.assertTrue(plan["badge"].startswith("reconstructed by build "))
        self.assertEqual(plan["files"][0]["file"], "trace.json")

    def test_reconstruct_fails_closed_without_a_reservation_and_without_the_boundary(self):
        out = self.tmp / "never"
        base = ["investigate-reconstruct", str(PACKAGE), "--artifact", "twin", "--out", str(out)]
        r = run(base)
        self.assertEqual(r.returncode, 3)
        self.assertIn("budget reservation is required", r.stderr + r.stdout)
        r = run(base + ["--budget-reservation", "res-1"])
        self.assertEqual(r.returncode, 3)
        self.assertIn("budget boundary not integrated", r.stderr + r.stdout)
        self.assertFalse(out.exists())

    def test_derive_only_reproduces_the_five_recorded_case_hashes_and_refuses_the_package_as_output(self):
        inv = json.loads((PACKAGE / "investigation.json").read_bytes())
        common = ["--claim", str(ROOT / "exec/claims/m13/g3-onset.json"),
                  "--base-case", str(ROOT / "exec/cases/m13/g3-registered.json")]
        out = self.tmp / "inputs"
        for name, a in inv["artifacts"].items():
            r = run(["investigate-reconstruct", str(PACKAGE), "--artifact", name, "--out", str(out), "--derive-only", *common])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(sha((out / name / "case.json").read_bytes()), a["files"]["case.json"], name)
        r = run(["investigate-reconstruct", str(PACKAGE), "--artifact", "twin", "--out", str(PACKAGE / "x"), "--derive-only", *common])
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((PACKAGE / "x").exists())
        # What is committed as the inputs of the equivalence step is what the engine derives.
        committed = ROOT / "docs" / "evidence" / "m20" / "g3-onset-reconstruction" / "inputs"
        if committed.is_dir():
            for name in inv["artifacts"]:
                self.assertEqual((committed / name / "case.json").read_bytes(), (out / name / "case.json").read_bytes(), name)


class StaticChecks(unittest.TestCase):
    def test_status_and_reconstruct_modules_call_no_simulator(self):
        text = (ROOT / "exec/src/investigation_status.rs").read_text(encoding="utf-8")
        text = text.split("#[cfg(test)]")[0]
        text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("//"))
        for token in ("landing_run", "simulate", ".run(", "write_landing", "domain.write", "Command::new"):
            self.assertNotIn(token, text, f"investigation_status.rs mentions {token}")
        rec = (ROOT / "exec/src/reconstruct.rs").read_text(encoding="utf-8").split("#[cfg(test)]")[0]
        self.assertIn("pub const EXECUTION_ENABLED: bool = false;", rec)
        # The only call that writes a landing sits behind the disabled gate.
        self.assertEqual(rec.count("domain.write("), 1)
        gate = rec.index("if !EXECUTION_ENABLED")
        self.assertLess(gate, rec.index("domain.write("))

    def test_studio_javascript_has_no_verdict_or_hash_logic(self):
        for p in JS.rglob("*.js"):
            if "vendor" in p.parts:
                continue
            t = p.read_text(encoding="utf-8")
            self.assertNotRegex(t, r"crypto\.subtle|createHash|\bsha256\w*\(|\.digest\(", str(p))
        disc = (JS / "views" / "discover.js").read_text(encoding="utf-8")
        self.assertNotIn("failedCheck", disc)
        verdict = re.search(r"export function verdictOf\(p\) \{.*?\n\}", disc, re.S).group(0)
        self.assertNotIn("withdrawn", verdict)
        self.assertNotRegex(disc, r"===\s*'withdrawn'")
        status = (JS / "investigation-status.js").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"===\s*'withdrawn'", status)), 1)
        self.assertNotRegex(status, r"\.pass\b")

    def test_studio_commands_for_evidence_do_not_touch_the_library(self):
        rs = (ROOT / "desktop/studio/src/discovery.rs").read_text(encoding="utf-8")
        i = rs.index("pub async fn list_evidence")
        j = rs.index("fn now_stamp")
        block = rs[i:j]
        for token in ("library::", "create_run", "record_run", "write_run", ".arg(\"land\")", "investigate\")"):
            self.assertNotIn(token, block)

    def reference(self, path):
        """Bytes of a file in the reference commit of the M20 evidence, with LF line ends."""
        try:
            r = subprocess.run(["git", "-C", str(ROOT), "show", f"{REFERENCE}:{path}"], capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            self.skipTest("git is not available")
        if r.returncode != 0:
            self.skipTest("the reference commit is not available")
        return r.stdout.replace(b"\r\n", b"\n")

    def source_hash(self, read, simulator=ROCKET):
        """The hash `source_sha256` of a simulator computes over the (name, included file) pairs it lists."""
        source, folder = simulator
        listed = re.findall(r'"([^"]+)",\s*include_str!\("([^"]+)"\)', read(source).decode("utf-8"))
        self.assertTrue(listed)
        h = hashlib.sha256()
        for name, included in listed:
            path = posixpath.normpath(posixpath.join(folder, included))
            h.update(name.encode() + b"\0" + read(path) + b"\0")
        return h.hexdigest()

    def test_the_historical_simulator_source_hash_is_reproduced_from_the_reference_commit(self):
        # The scientific reference of M20. It identifies the simulator that produced the evidence and never changes.
        self.assertEqual(self.source_hash(self.reference), HISTORICAL_SOURCE)
        self.assertEqual(self.source_hash(self.reference, LAB), HISTORICAL_LAB_SOURCE)

    def test_the_guarded_simulator_has_its_own_identity(self):
        # The current source carries the random-stream guard and a patched serde_json, so it must not pass for the historical one.
        def read(path):
            return (ROOT / path).read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(self.source_hash(read), GUARDED_SOURCE)
        self.assertNotEqual(GUARDED_SOURCE, HISTORICAL_SOURCE)
        self.assertEqual(self.source_hash(read, LAB), GUARDED_LAB_SOURCE)
        self.assertNotEqual(GUARDED_LAB_SOURCE, HISTORICAL_LAB_SOURCE)

    def test_the_guarded_simulator_differs_from_the_reference_only_by_the_reviewed_changes(self):
        # Compatibility: applying the reviewed edits (the guard and the serde_json 1.0.157 security update) to the reference gives the current files, and nothing else moved.
        try:
            r = subprocess.run(["git", "-C", str(ROOT), "-c", "core.quotepath=false", "diff", "--no-color", "--no-ext-diff",
                                "--no-renames", "--diff-algorithm=myers", "-U1", REFERENCE, "--", *FROZEN],
                               capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            self.skipTest("git is not available")
        if r.returncode != 0:
            self.skipTest("the reference commit is not available")
        reviewed = (ROOT / "tests/fixtures/guard-since-m20-reference.diff").read_text("utf-8")
        self.assertEqual(changes(r.stdout.decode("utf-8")), changes(reviewed))

    def test_the_guard_kept_the_mixer_of_the_reference(self):
        # The generator moved into stream_guard::advance. Same constants, shifts and order as the reference.
        def steps(text):
            return re.findall(r"wrapping_(?:add|mul)\((?:GOLDEN|0x[0-9A-F_]+)\)|z >> \d+", text)
        before = self.reference("crates/vv-rocket/src/prng.rs").decode("utf-8")
        before = before[before.index("pub fn next_u64"):]
        guard = (ROOT / "src/stream_guard.rs").read_text("utf-8")
        mix, advance = guard.index("pub fn mix("), guard.index("pub fn advance(")
        tests = guard.index("#[cfg(test)]")
        expected = ["wrapping_add(GOLDEN)", "z >> 30", "wrapping_mul(0xBF58_476D_1CE4_E5B9)",
                    "z >> 27", "wrapping_mul(0x94D0_49BB_1331_11EB)", "z >> 31"]
        self.assertEqual(steps(before)[:6], expected)
        self.assertEqual(steps(guard[advance:tests]) + steps(guard[mix:advance]), expected)


if __name__ == "__main__":
    unittest.main()
