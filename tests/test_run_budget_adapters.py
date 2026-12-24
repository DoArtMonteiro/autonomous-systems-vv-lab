"""Os adaptadores como única entrada em Python para simulações: uso de investigação com orçamento,
sementes protegidas recusadas e o padrão de excesso do M10 recusado de ponta a ponta."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import landing_adapter as la  # noqa: E402
import run_budget as rb  # noqa: E402
import sim_adapter as sa  # noqa: E402
import test_run_budget as base  # noqa: E402
from test_run_budget_boundary import exec_binary  # noqa: E402

ROCKET = la.default_rocket_binary()
RUNNABLE = bool(exec_binary()) and ROCKET.is_file()


def landing_request(seed: int, policy: str | None = None) -> dict:
    return {"schema": la.REQUEST_SCHEMA_V3, "model": la.MODEL_ID, "policy": policy or next(iter(la.POLICIES)),
            "seed": seed, "fault": None}


class AdapterBudgetCase(base.BudgetCase):
    """Um repositório temporário com o orçamento; os adaptadores usam-no em vez do real."""

    def setUp(self):
        super().setUp()
        self.out = self.tmp / "runs"
        self.out.mkdir()
        self.calls = []

        def bound(campaign, planned, spawn, label="", *, jobs=1, command=None, plan_sha256=None):
            self.calls.append((campaign, list(planned)))
            return rb._run_budgeted(campaign, planned, spawn, label, jobs, self.repo, None, command, plan_sha256)

        for target in (patch.object(rb, "run_budgeted", bound), patch.object(la, "ROOT", self.repo)):
            target.start()
            self.addCleanup(target.stop)

    def capped(self, max_runs):
        """A second campaign with its own seeds (7000 to 7099) and a small cap; a cap never goes down."""
        base.write_manifest(self.repo, base.manifest_data(max_runs=max_runs, allowed=((7000, 7099),),
                                                          campaign="capped", prereg="docs/capped.md"))
        base.commit(self.repo, "capped")

    def adapter(self, campaign=base.CAMPAIGN):
        return la.LandingAdapter(research=campaign, exec_binary=exec_binary())

    def consumed(self):
        return sorted(p.name for p in rb._default_ledger_dir(self.repo).glob("*.consumed.*"))


@unittest.skipUnless(RUNNABLE, "vv-exec or vv-rocket not built")
class LandingResearchTests(AdapterBudgetCase):
    def test_a_research_run_reserves_then_vv_exec_spends_it_and_the_artefacts_verify(self):
        result = self.adapter().run(landing_request(5000), self.out)
        self.assertEqual(result["verdict"]["status"], "verified", result["verdict"])
        self.assertEqual(rb._ledger_total(base.CAMPAIGN, self.repo), 1)
        self.assertEqual(self.consumed(), [f"{base.CAMPAIGN}.consumed.1"])
        # as mesmas bytes que o caminho de desenvolvimento por vv-rocket
        (self.tmp / "dev").mkdir()
        dev = la.LandingAdapter().run(landing_request(5000), self.tmp / "dev")
        self.assertEqual(dev["run_id"], result["run_id"])

    def test_the_m10_overrun_shape_is_refused_end_to_end_and_the_simulator_is_not_started(self):
        self.capped(4)
        for stage, seeds in (("stage 1", (7000, 7001)), ("rerun of stage 1", (7000, 7001))):
            adapter = self.adapter("capped")  # cada invocação com a sua instância e a sua pasta de saída
            root = self.tmp / stage.replace(" ", "-")
            root.mkdir()
            for seed in seeds:
                # cada etapa respeita sozinha um limite por etapa de 2; juntas chegam ao limite de 4
                adapter.run(landing_request(seed), root, reuse=True)
        self.assertEqual(rb._ledger_total("capped", self.repo), 4)
        before = self.consumed()
        with self.assertRaisesRegex(sa.AdapterError, "run budget refused"):
            self.adapter("capped").run(landing_request(7002), self.out)
        self.assertEqual(self.consumed(), before)  # o gasto não avançou: nada foi lançado
        self.assertEqual(rb._ledger_total("capped", self.repo), 4)
        self.assertFalse([p for p in self.out.iterdir() if not p.name.startswith(".")])

    def test_protected_seeds_are_refused_by_the_adapter_with_and_without_a_budget(self):
        for seed in (3050, 44_500, 80_950, 81_500, 55_555):
            for adapter in (self.adapter(), la.LandingAdapter()):
                with self.subTest(seed=seed, research=bool(adapter.research)), self.assertRaisesRegex(sa.AdapterError, "seed refused"):
                    adapter.run(landing_request(seed), self.out)
        self.assertEqual(rb._ledger_total(base.CAMPAIGN, self.repo), 0)
        self.assertEqual(self.calls, [])

    def test_a_seed_outside_the_manifest_is_refused_before_anything_runs(self):
        with self.assertRaisesRegex(sa.AdapterError, "run budget refused"):
            self.adapter().run(landing_request(6500), self.out)
        self.assertEqual(self.consumed(), [])

    def test_a_missing_executable_is_an_adapter_error_not_a_silent_vv_rocket_run(self):
        adapter = la.LandingAdapter(research=base.CAMPAIGN, exec_binary=self.tmp / "no-such-vv-exec")
        with self.assertRaisesRegex(sa.AdapterError, "vv-exec binary not found"):
            adapter.run(landing_request(5000), self.out)
        self.assertEqual(rb._ledger_total(base.CAMPAIGN, self.repo), 0)


class GroundResearchTests(AdapterBudgetCase):
    def test_ground_seeds_in_the_protected_lists_are_refused(self):
        adapter = sa.GroundVehicleAdapter()
        request = {"schema": sa.REQUEST_SCHEMA, "model": sa.MODEL_ID, "mission": sorted(adapter.missions)[0],
                   "seed": 7349, "controller": "dominant_axis", "overrides": {}}
        for seed in (7349, 101, 201, 44_500, 81_500):
            with self.subTest(seed=seed), self.assertRaisesRegex(sa.AdapterError, "seed refused"):
                adapter.validate({**request, "seed": seed})
        self.assertEqual(adapter.validate({**request, "seed": 42})["seed"], 42)

    @unittest.skipUnless(sa.default_binary("vv-lab").is_file(), "vv-lab not built")
    def test_a_ground_research_run_counts_and_the_cap_stops_it_before_the_simulator(self):
        self.capped(2)
        adapter = sa.GroundVehicleAdapter(research="capped")
        request = {"schema": sa.REQUEST_SCHEMA, "model": sa.MODEL_ID, "mission": sorted(adapter.missions)[0],
                   "seed": 7000, "controller": "dominant_axis", "overrides": {}}
        adapter.run(request, self.out)
        adapter.run({**request, "seed": 7001}, self.out)
        with self.assertRaisesRegex(sa.AdapterError, "run budget refused"):
            adapter.run({**request, "seed": 7002}, self.out)
        self.assertEqual(rb._ledger_total("capped", self.repo), 2)


if __name__ == "__main__":
    unittest.main()
