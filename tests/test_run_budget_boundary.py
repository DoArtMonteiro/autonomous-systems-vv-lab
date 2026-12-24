"""Fronteira entre `run_budget.py` e `vv-exec`: reservas com intenção, tabela de testes, ficheiros laterais
e a verificação feita pelo executável real (um processo, outra linguagem, as worktrees partilhadas)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import run_budget as rb  # noqa: E402
import test_run_budget as base  # noqa: E402

CAMPAIGN = base.CAMPAIGN
CASE = ROOT / "crates" / "vv-rocket" / "landing" / "m91-nominal.json"
H = "ab" * 32


def exec_binary() -> Path | None:
    name = "vv-exec.exe" if os.name == "nt" else "vv-exec"
    found = [p for p in (ROOT / "exec" / "target" / "release" / name, ROOT / "exec" / "target" / "debug" / name) if p.is_file()]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def land_plan_sha256(case: Path, seed: int) -> str:
    return hashlib.sha256(f"vv-land.v1\n{hashlib.sha256(case.read_bytes()).hexdigest()}\n{seed}\n".encode()).hexdigest()


class IntentTests(base.BudgetCase):
    def test_reservation_records_the_intent_and_has_an_id(self):
        r = rb._reserve(CAMPAIGN, [5003, 5001, 5002, 5009], "t", self.repo, self.ledger, "run", H)
        self.assertEqual(r.id, f"{CAMPAIGN}:1")
        entry = json.loads((self.ledger / f"{CAMPAIGN}.jsonl").read_text().splitlines()[0])
        self.assertEqual(entry["intent"], {"command": "run", "plan_sha256": H, "seed_ranges": [[5001, 5003], [5009, 5009]]})
        self.assertEqual(self.reserve([5000]).id, f"{CAMPAIGN}:2")

    def test_command_and_plan_hash_come_together_and_are_well_formed(self):
        for command, plan in (("run", None), (None, H), ("run", "xyz"), ("", H), ("run", H.upper())):
            with self.subTest(command=command, plan=plan), self.assertRaises(rb.BudgetError):
                rb._reserve(CAMPAIGN, [5000], "t", self.repo, self.ledger, command, plan)
        self.assertEqual(self.total(), 0)

    def test_the_spawn_function_receives_the_reservation_only_if_it_takes_two_arguments(self):
        seen = []
        self.run_budgeted([5000, 5001], lambda item: seen.append(("one", item)))
        rb._run_budgeted(CAMPAIGN, [5002], lambda item, reservation: seen.append((item, reservation.id)), "t", 1,
                         self.repo, self.ledger, "run", H)
        self.assertEqual(seen, [("one", 5000), ("one", 5001), (5002, f"{CAMPAIGN}:2")])

    def test_testing_table_and_g3_reserve_seeds_are_refused_by_reservations(self):
        self.amend(base.manifest_data(allowed=((40, 50), (80_900, 80_990), (7_400, 7_500), (5000, 5099))))
        for seed in (42, 7_400, 7_450, 80_904, 80_950, 80_983):
            with self.subTest(seed=seed), self.assertRaisesRegex(rb.BudgetError, "protegido|tabela da política"):
                self.reserve([5000, seed])
        self.assertEqual(self.total(), 0)
        self.assertEqual(self.reserve([43, 80_900]).runs, 2)

    def test_the_testing_table_comes_from_the_rust_source_and_fails_closed(self):
        ranges = {(lo, hi) for lo, hi, _ in rb._testing_ranges(self.repo)}
        self.assertTrue({(42, 42), (1337, 1337), (2026, 2026), (7400, 16399)} <= ranges)
        policy = self.repo / "exec" / "src" / "policy.rs"
        text = policy.read_text(encoding="utf-8")
        for broken in ("", text.replace("start: 7400", "start: 0x1CE8"), text.replace("end: 16399", "end: 7399")):
            policy.write_text(broken, encoding="utf-8", newline="\n")
            base.git(self.repo, "add", "-A")
            base.git(self.repo, "commit", "--allow-empty", "-m", "policy")
            with self.assertRaises(rb.BudgetError):
                self.reserve([5000])

    def test_artefacts_marked_by_the_testing_or_product_policy_are_refused_by_the_guard(self):
        self.reserve([5000])
        out = self.tmp / "package"
        (out / "r0").mkdir(parents=True)
        (out / "r0" / "verification.json").write_text("{}")
        self.assertEqual(rb._guard_report(CAMPAIGN, out, repo=self.repo, ledger_dir=self.ledger).runs, 1)
        sibling = self.tmp / "package.vvpolicy.json"
        sibling.write_text("{}")
        with self.assertRaisesRegex(rb.BudgetError, "não evidência"):
            rb._guard_report(CAMPAIGN, out, repo=self.repo, ledger_dir=self.ledger)
        sibling.unlink()
        (out / "r0" / "x.vvpolicy.json").write_text("{}")
        with self.assertRaisesRegex(rb.BudgetError, "não evidência"):
            rb._guard_report(CAMPAIGN, out, repo=self.repo, ledger_dir=self.ledger)

    def test_a_reservation_that_is_never_spent_still_counts_against_the_budget(self):
        rb._reserve(CAMPAIGN, [5000 + i for i in range(8)], "interrupted", self.repo, self.ledger, "run", H)
        self.assertEqual(self.total(), 8)  # nenhum processo o gastou: o orçamento não volta
        with self.assertRaises(rb.BudgetExceeded):
            self.reserve([5000 + i for i in range(3)])
        self.assertEqual(self.reserve([5000, 5001]).total_after, 10)


@unittest.skipUnless(exec_binary() and CASE.is_file(), "vv-exec not built")
class ExecBoundaryTests(base.BudgetCase):
    """Python escreve a reserva, `vv-exec` lê-a: duas linguagens, o mesmo registo."""

    def setUp(self):
        super().setUp()
        self.out = self.tmp / "out"
        self.out.mkdir()

    def land(self, reservation_id, seed, out, cwd=None, case=CASE):
        return subprocess.run([str(exec_binary()), "land", str(case), "--seed", str(seed), "--output", str(out),
                               "--budget-reservation", reservation_id],
                              capture_output=True, text=True, cwd=cwd or self.repo, timeout=300)

    def reserve_land(self, seed, repo=None):
        return rb._reserve(CAMPAIGN, [seed], "land", repo or self.repo, None, "land", land_plan_sha256(CASE, seed))

    def test_python_reserves_and_vv_exec_verifies_and_spends_once(self):
        r = self.reserve_land(5000)
        done = self.land(r.id, 5000, self.out / "a")
        self.assertIn(done.returncode, (0, 2), done.stderr)
        manifest = json.loads((self.out / "a" / "run.json").read_text())
        self.assertEqual(manifest["seed"], 5000)
        self.assertTrue((rb._default_ledger_dir(self.repo) / f"{CAMPAIGN}.consumed.{r.seq}").is_file())
        again = self.land(r.id, 5000, self.out / "b")
        self.assertEqual(again.returncode, 3)
        self.assertIn("already spent", again.stderr)
        self.assertFalse((self.out / "b").exists())
        self.assertEqual(rb._ledger_total(CAMPAIGN, self.repo), 1)  # gastar não altera o registo

    def test_another_seed_plan_or_campaign_is_refused_and_nothing_is_written(self):
        r = self.reserve_land(5001)
        wrong_seed = self.land(r.id, 5002, self.out / "seed")
        self.assertEqual(wrong_seed.returncode, 3)
        self.assertIn("another plan", wrong_seed.stderr)
        other_case = self.tmp / "other-case.json"
        other_case.write_bytes(CASE.read_bytes().replace(b"\n", b"\n ", 1))
        wrong_case = self.land(r.id, 5001, self.out / "case", case=other_case)
        self.assertEqual(wrong_case.returncode, 3)
        self.assertIn("another plan", wrong_case.stderr)
        missing = self.land(f"{CAMPAIGN}:99", 5001, self.out / "missing")
        self.assertEqual(missing.returncode, 3)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), [])
        self.assertTrue(self.land(r.id, 5001, self.out / "ok").returncode in (0, 2))

    def test_a_protected_or_unreserved_seed_cannot_be_reserved_or_run(self):
        with self.assertRaises(rb.BudgetError):
            self.reserve_land(44_500)
        r = self.reserve_land(5003)
        done = self.land(r.id, 81_500, self.out / "g3")
        self.assertEqual(done.returncode, 3)
        self.assertIn("protected", done.stderr)

    def test_a_tampered_ledger_is_refused_by_the_executable(self):
        r = self.reserve_land(5004)
        ledger = rb._default_ledger_dir(self.repo) / f"{CAMPAIGN}.jsonl"
        good = ledger.read_bytes()
        ledger.write_bytes(good.replace(b'"runs":1', b'"runs":9'))
        self.assertEqual(self.land(r.id, 5004, self.out / "t1").returncode, 3)
        ledger.write_bytes(good[:-5])
        self.assertIn("incomplete final line", self.land(r.id, 5004, self.out / "t2").stderr)
        ledger.unlink()
        self.assertEqual(self.land(r.id, 5004, self.out / "t3").returncode, 3)
        ledger.write_bytes(good)
        self.assertIn(self.land(r.id, 5004, self.out / "t4").returncode, (0, 2))

    def test_a_changed_manifest_invalidates_the_reservation(self):
        r = self.reserve_land(5005)
        self.manifest.write_bytes(self.manifest.read_bytes().replace(b'"max_runs": 10', b'"max_runs": 11'))
        done = self.land(r.id, 5005, self.out / "m")
        self.assertEqual(done.returncode, 3)
        self.assertIn("manifest of", done.stderr)

    def test_the_ledger_is_found_from_a_subdirectory_and_from_a_linked_worktree(self):
        sub = self.repo / "deep" / "er"
        sub.mkdir(parents=True)
        r = self.reserve_land(5006)
        self.assertIn(self.land(r.id, 5006, self.out / "sub", cwd=sub).returncode, (0, 2))
        linked = self.tmp / "linked"
        base.git(self.repo, "worktree", "add", "-q", "-b", "linked-branch", str(linked))
        r2 = rb._reserve(CAMPAIGN, [5007], "land", linked, None, "land", land_plan_sha256(CASE, 5007))
        self.assertEqual(r2.seq, 2)  # o mesmo registo, o da worktree principal
        self.assertIn(self.land(r2.id, 5007, self.out / "wt", cwd=linked).returncode, (0, 2))
        # um terceiro pedido, da worktree principal, vê o gasto da ligada
        again = self.land(r2.id, 5007, self.out / "again", cwd=self.repo)
        self.assertEqual(again.returncode, 3)
        self.assertIn("already spent", again.stderr)

    def test_concurrent_spends_of_one_reservation_let_exactly_one_through(self):
        r = self.reserve_land(5008)
        procs = [subprocess.Popen([str(exec_binary()), "land", str(CASE), "--seed", "5008", "--output",
                                   str(self.out / f"p{i}"), "--budget-reservation", r.id],
                                  cwd=self.repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for i in range(6)]
        codes = [p.wait(timeout=300) for p in procs]
        for p in procs:
            p.stdout.close()
            p.stderr.close()
        self.assertEqual(sum(1 for c in codes if c in (0, 2)), 1, codes)
        self.assertEqual(sum(1 for c in codes if c == 3), 5, codes)

    def test_no_policy_and_no_reservation_runs_nothing(self):
        done = subprocess.run([str(exec_binary()), "land", str(CASE), "--seed", "5009", "--output", str(self.out / "n")],
                              capture_output=True, text=True, cwd=self.repo, timeout=300)
        self.assertEqual(done.returncode, 3)
        self.assertIn("fails closed", done.stderr)
        self.assertFalse((self.out / "n").exists())


class EquivalenceManifestTests(unittest.TestCase):
    """O manifesto da equivalência histórica do G3: lido e validado, nunca reservado nem executado aqui."""

    PATH = ROOT / "budgets" / "g3-onset-equivalence.json"

    def manifest(self):
        data = json.loads(self.PATH.read_bytes())
        return data, rb._validate_manifest(data, "g3-onset-equivalence", "budgets/g3-onset-equivalence.json", "x", "y")

    def test_it_is_a_valid_open_manifest_for_exactly_one_seed_and_five_runs(self):
        data, manifest = self.manifest()
        self.assertEqual((manifest.max_runs, manifest.allowed_seeds, manifest.status), (5, ((42879, 42879),), "open"))
        self.assertEqual(data["preregistration"]["path"], "docs/m20-equivalence-preregistration.md")
        self.assertNotIn("amendments", data)

    def test_historical_execution_is_blocked(self):
        _, manifest = self.manifest()
        for seed in (42878, 42879, 42880, 5000):
            with self.assertRaises(rb.BudgetError):
                rb._check_seeds([seed], manifest, rb._protected_ranges(ROOT), rb._testing_ranges(ROOT))

    def test_its_bytes_use_unix_line_endings_so_the_head_comparison_is_stable(self):
        self.assertNotIn(b"\r", self.PATH.read_bytes())

if __name__ == "__main__":
    unittest.main()
