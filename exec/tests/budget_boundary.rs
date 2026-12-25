//! The run-budget boundary of `vv-exec`: the three policies and the verification of a reservation
//! written by `scripts/run_budget.py`. The fixture under `tests/fixtures/budget/` was written by that
//! script; a tampered copy must be refused.

use std::fs;
use std::path::{Path, PathBuf};

use vv_exec::policy::{self, Mode, TESTING_MAX_RUNS, TESTING_SEEDS};
use vv_exec::reservation::{self, Anchor, Intent};
use vv_exec::seeds::{GROUND_PROTECTED, ROCKET_PROTECTED};

fn scratch(name: &str) -> PathBuf {
    let d = Path::new(env!("CARGO_TARGET_TMPDIR")).join(name);
    if d.exists() {
        fs::remove_dir_all(&d).unwrap();
    }
    fs::create_dir_all(&d).unwrap();
    d
}

fn fixture() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/budget")
}

/// A working tree with the fixture ledger in `.git/vvlab-budget` and the fixture manifest.
fn tree(name: &str) -> (PathBuf, Anchor) {
    let work = scratch(name).join("work");
    let ledger = work.join(".git").join("vvlab-budget");
    fs::create_dir_all(&ledger).unwrap();
    fs::create_dir_all(work.join("budgets")).unwrap();
    for f in ["fixture.jsonl", "fixture.tip"] {
        fs::copy(fixture().join("ledger").join(f), ledger.join(f)).unwrap();
    }
    fs::copy(
        fixture().join("budgets/fixture.json"),
        work.join("budgets/fixture.json"),
    )
    .unwrap();
    let anchor = reservation::locate(&work).unwrap();
    (work, anchor)
}

const H1: &str = "1111111111111111111111111111111111111111111111111111111111111111";
const H2: &str = "2222222222222222222222222222222222222222222222222222222222222222";
const H3: &str = "3333333333333333333333333333333333333333333333333333333333333333";

fn land() -> Intent {
    Intent {
        command: "land",
        plan_sha256: H1.into(),
        seeds: vec![(42879, 42879)],
        runs: 1,
        exact: true,
    }
}

fn run10() -> Intent {
    Intent {
        command: "run",
        plan_sha256: H2.into(),
        seeds: vec![(5000, 5009)],
        runs: 10,
        exact: true,
    }
}

fn investigate(runs: u64) -> Intent {
    Intent {
        command: "investigate",
        plan_sha256: H3.into(),
        seeds: vec![(42000, 42999)],
        runs,
        exact: false,
    }
}

fn args(list: &[&str]) -> Vec<String> {
    list.iter().map(|s| s.to_string()).collect()
}

// ---------------------------------------------------------------------------- policy selection

#[test]
fn a_simulating_command_fails_closed_without_exactly_one_policy() {
    assert!(policy::mode_of(&args(&["--policy", "testing", "--policy"])).is_err());
    let e = policy::mode_of(&args(&["run", "spec.json"])).unwrap_err();
    assert!(e.contains("fails closed"), "{e}");
    assert!(
        policy::mode_of(&args(&[
            "--policy",
            "testing",
            "--budget-reservation",
            "a:1"
        ]))
        .is_err()
    );
    assert!(policy::mode_of(&args(&["--policy", "research"])).is_err());
    assert_eq!(
        policy::mode_of(&args(&["--policy", "testing"])).unwrap(),
        Mode::Testing
    );
    assert_eq!(
        policy::mode_of(&args(&["--policy", "product"])).unwrap(),
        Mode::Product
    );
    assert_eq!(
        policy::mode_of(&args(&["--budget-reservation", "c:7"])).unwrap(),
        Mode::Reservation("c:7")
    );
}

#[test]
fn no_environment_variable_or_ci_marker_selects_a_policy() {
    // The policy comes from the arguments alone: these variables change nothing.
    for (k, v) in [
        ("CI", "true"),
        ("VVLAB_POLICY", "testing"),
        ("GITHUB_ACTIONS", "true"),
    ] {
        // SAFETY: the test sets and clears a variable no other test reads.
        unsafe { std::env::set_var(k, v) };
        assert!(policy::mode_of(&args(&["run", "spec.json"])).is_err());
        unsafe { std::env::remove_var(k) };
    }
}

// -------------------------------------------------------------------------------- testing policy

fn testing_intent(seeds: Vec<(u64, u64)>, runs: u64) -> Intent {
    Intent {
        command: "run",
        plan_sha256: H2.into(),
        seeds,
        runs,
        exact: true,
    }
}

fn no_anchor() -> Result<Anchor, String> {
    Err("no ledger in this test".into())
}

#[test]
fn the_testing_table_is_disjoint_from_every_protected_list_and_every_budget_manifest() {
    for r in TESTING_SEEDS {
        for (name, list) in [
            ("ROCKET_PROTECTED", ROCKET_PROTECTED),
            ("GROUND_PROTECTED", GROUND_PROTECTED),
            (
                "INVESTIGATION_PROTECTED",
                vv_exec::investigate::INVESTIGATION_PROTECTED,
            ),
        ] {
            assert!(
                vv_exec::seeds::check_span(list, r.start, r.end).is_ok(),
                "{}-{} overlaps {name}",
                r.start,
                r.end
            );
        }
    }
    let budgets = Path::new(env!("CARGO_MANIFEST_DIR")).join("../budgets");
    let mut manifests = 0;
    if let Ok(dir) = fs::read_dir(&budgets) {
        for e in dir
            .flatten()
            .filter(|e| e.path().extension().is_some_and(|x| x == "json"))
        {
            manifests += 1;
            let v: serde_json::Value =
                serde_json::from_slice(&fs::read(e.path()).unwrap()).unwrap();
            for range in v["allowed_seeds"].as_array().expect("allowed_seeds") {
                let (lo, hi) = (range[0].as_u64().unwrap(), range[1].as_u64().unwrap());
                for t in TESTING_SEEDS {
                    assert!(
                        hi < t.start || lo > t.end,
                        "{:?} allows seeds of the testing table {}-{}",
                        e.path(),
                        t.start,
                        t.end
                    );
                }
            }
        }
    }
    eprintln!("{manifests} budget manifests checked");
}

#[test]
fn the_testing_policy_runs_only_its_table_and_its_cap() {
    for seeds in [
        vec![(42, 42)],
        vec![(1337, 1337), (2026, 2026)],
        vec![(7400, 7500)],
    ] {
        let i = testing_intent(seeds, 10);
        assert_eq!(
            policy::decide(Mode::Testing, &i, None, no_anchor).unwrap(),
            "testing"
        );
    }
    // Research seeds, near misses and protected seeds are refused.
    for seeds in [
        vec![(5000, 5005)],
        vec![(43, 43)],
        vec![(42, 43)],
        vec![(7399, 7400)],
        vec![(16399, 16400)],
        vec![(42879, 42879)],
        vec![(44_000, 44_999)],
        vec![(81_000, 81_999)],
        vec![(80_904, 80_983)],
        vec![(50_000, 59_999)],
    ] {
        let i = testing_intent(seeds.clone(), 1);
        let e = policy::decide(Mode::Testing, &i, None, no_anchor).unwrap_err();
        assert!(
            e.contains("testing table") || e.contains("protected"),
            "{seeds:?}: {e}"
        );
    }
    let over = testing_intent(vec![(42, 42)], TESTING_MAX_RUNS + 1);
    let e = policy::decide(Mode::Testing, &over, None, no_anchor).unwrap_err();
    assert!(e.contains("at most"), "{e}");
    let at = testing_intent(vec![(7400, 16399)], TESTING_MAX_RUNS);
    assert!(policy::decide(Mode::Testing, &at, None, no_anchor).is_ok());
}

// -------------------------------------------------------------------------------- product policy

#[test]
fn the_product_policy_is_for_the_discovery_lab_only_and_refuses_protected_seeds() {
    let mut ok = investigate(1821);
    assert!(policy::decide(Mode::Product, &ok, None, no_anchor).is_err());
    ok.seeds = vec![(42000, 42099)];
    assert!(policy::decide(Mode::Product, &ok, None, no_anchor).is_err());
    let mut verify = ok.clone();
    verify.command = "investigate-verify";
    assert!(policy::decide(Mode::Product, &verify, None, no_anchor).is_err());
    for command in ["run", "land", "search", "verify", "equiv", "search-verify"] {
        let mut i = ok.clone();
        i.command = command;
        let e = policy::decide(Mode::Product, &i, None, no_anchor).unwrap_err();
        assert!(
            e.contains("product policy authorises only"),
            "{command}: {e}"
        );
    }
    for seeds in [
        vec![(44_000, 44_999)],
        vec![(44_500, 44_500)],
        vec![(81_000, 81_999)],
        vec![(81_919, 81_920)],
        vec![(80_904, 80_983)],
        vec![(3000, 3099)],
        vec![(50_000, 50_001)],
    ] {
        let mut i = ok.clone();
        i.seeds = seeds.clone();
        let e = policy::decide(Mode::Product, &i, None, no_anchor).unwrap_err();
        assert!(e.contains("protected"), "{seeds:?}: {e}");
    }
    let big = investigate(policy::PRODUCT_MAX_RUNS + 1);
    assert!(policy::decide(Mode::Product, &big, None, no_anchor).is_err());
}

#[test]
fn a_reservation_still_refuses_protected_seeds_before_reading_the_ledger() {
    let (_work, anchor) = tree("protected-under-reservation");
    for seed in [44_500u64, 81_500, 80_950, 3_050, 55_000] {
        let mut i = land();
        i.seeds = vec![(seed, seed)];
        let e = policy::decide(Mode::Reservation("fixture:1"), &i, None, || {
            Ok(anchor.clone())
        })
        .unwrap_err();
        assert!(e.contains("protected"), "{seed}: {e}");
    }
}

#[test]
fn the_sidecar_is_a_sibling_and_report_tooling_can_see_it() {
    let dir = scratch("sidecar");
    let out = dir.join("package");
    fs::create_dir_all(&out).unwrap();
    assert!(!policy::is_marked(&out));
    let i = testing_intent(vec![(42, 42)], 1);
    policy::write_marker(&out, "testing", &i).unwrap();
    assert!(policy::is_marked(&out));
    let marker = policy::marker_path(&out);
    assert_eq!(marker, dir.join("package.vvpolicy.json"));
    assert!(
        fs::read_dir(&out).unwrap().next().is_none(),
        "nothing inside the package"
    );
    let v: serde_json::Value = serde_json::from_slice(&fs::read(marker).unwrap()).unwrap();
    assert_eq!(v["scientific_evidence"], false);
    assert_eq!(v["policy"], "testing");
}

// ------------------------------------------------------------------------------------ reservation

#[test]
fn the_ledger_is_found_from_a_subdirectory_and_from_a_linked_worktree() {
    let (work, anchor) = tree("locate");
    let deep = work.join("a").join("b");
    fs::create_dir_all(&deep).unwrap();
    let from_deep = reservation::locate(&deep).unwrap();
    assert_eq!(from_deep.work_tree, anchor.work_tree);
    assert_eq!(from_deep.ledger_dir, anchor.ledger_dir);
    // A linked worktree: `.git` is a file naming a git dir whose `commondir` points back.
    let worktrees = work.join(".git").join("worktrees").join("wt");
    fs::create_dir_all(&worktrees).unwrap();
    fs::write(worktrees.join("commondir"), "../..\n").unwrap();
    let linked = work.parent().unwrap().join("linked");
    fs::create_dir_all(linked.join("sub")).unwrap();
    fs::write(
        linked.join(".git"),
        format!("gitdir: {}\n", worktrees.display()),
    )
    .unwrap();
    let from_linked = reservation::locate(&linked.join("sub")).unwrap();
    assert_eq!(from_linked.ledger_dir, anchor.ledger_dir);
    assert_eq!(from_linked.work_tree, fs::canonicalize(&linked).unwrap());
    // No repository above: fail closed.
    let lone = scratch("locate-none");
    assert!(
        reservation::locate(&lone).is_err() || lone.ancestors().any(|a| a.join(".git").exists())
    );
}

#[test]
fn a_valid_reservation_is_spent_once() {
    let (work, anchor) = tree("spend-once");
    let out = work.join("out-land");
    reservation::spend(&anchor, "fixture:1", &land(), &out).unwrap();
    assert!(anchor.ledger_dir.join("fixture.consumed.1").is_file());
    let e = reservation::spend(&anchor, "fixture:1", &land(), &work.join("out-other")).unwrap_err();
    assert!(e.contains("already spent"), "{e}");
    // A `land` is a single run: not even the same output may spend it again.
    let e = reservation::spend(&anchor, "fixture:1", &land(), &out).unwrap_err();
    assert!(e.contains("already spent"), "{e}");
}

#[test]
fn a_spent_reservation_cannot_restart_even_on_the_same_output() {
    let (work, anchor) = tree("resume");
    let out = work.join("out-run");
    reservation::spend(&anchor, "fixture:2", &run10(), &out).unwrap();
    assert!(reservation::spend(&anchor, "fixture:2", &run10(), &out).is_err());
    let e =
        reservation::spend(&anchor, "fixture:2", &run10(), &work.join("elsewhere")).unwrap_err();
    assert!(e.contains("already spent"), "{e}");
}

#[test]
fn an_unconfirmed_ledger_tip_cannot_authorise_execution() {
    let (work, anchor) = tree("unconfirmed-tip");
    fs::write(anchor.ledger_dir.join("fixture.tip"), b"").unwrap();
    let result = reservation::spend(&anchor, "fixture:2", &run10(), &work.join("out"));
    assert!(result.unwrap_err().contains("tip"));
    assert!(!anchor.ledger_dir.join("fixture.consumed.2").exists());
}

#[test]
fn concurrent_spends_authorise_one_caller() {
    let (work, anchor) = tree("concurrent-spend");
    let out = work.join("run");
    let start = std::sync::Barrier::new(4);
    let winners = std::thread::scope(|scope| {
        let calls: Vec<_> = (0..4)
            .map(|_| {
                scope.spawn(|| {
                    start.wait();
                    reservation::spend(&anchor, "fixture:2", &run10(), &out).is_ok()
                })
            })
            .collect();
        calls
            .into_iter()
            .map(|t| usize::from(t.join().unwrap()))
            .sum::<usize>()
    });
    assert_eq!(winners, 1);
}

#[test]
fn reserved_but_not_spent_leaves_no_marker_and_the_ledger_total_is_untouched() {
    let (_work, anchor) = tree("unspent");
    let before = fs::read(anchor.ledger_dir.join("fixture.jsonl")).unwrap();
    reservation::check(&anchor, "fixture:2", &run10()).unwrap();
    assert!(!anchor.ledger_dir.join("fixture.consumed.2").exists());
    assert_eq!(
        before,
        fs::read(anchor.ledger_dir.join("fixture.jsonl")).unwrap()
    );
    let entries = reservation::read_ledger(&anchor, "fixture").unwrap();
    // The three reservations count in full whether or not they were spent.
    assert_eq!(entries.last().unwrap()["total_after"], 1011);
}

#[test]
fn a_reservation_for_another_plan_command_seed_or_run_count_is_refused() {
    let (_work, anchor) = tree("mismatch");
    let check = |id: &str, i: &Intent| reservation::check(&anchor, id, i);
    let mut i = land();
    i.plan_sha256 = H2.into();
    assert!(check("fixture:1", &i).unwrap_err().contains("another plan"));
    let mut i = land();
    i.command = "run";
    assert!(
        check("fixture:1", &i)
            .unwrap_err()
            .contains("covers `land`")
    );
    let mut i = land();
    i.seeds = vec![(42880, 42880)];
    assert!(
        check("fixture:1", &i)
            .unwrap_err()
            .contains("reserved seed ranges")
    );
    let mut i = run10();
    i.seeds = vec![(5000, 5010)];
    assert!(
        check("fixture:2", &i)
            .unwrap_err()
            .contains("reserved seed ranges")
    );
    let mut i = run10();
    i.runs = 9;
    assert!(check("fixture:2", &i).unwrap_err().contains("exactly 9"));
    assert!(check("fixture:3", &investigate(1000)).is_ok());
    assert!(
        check("fixture:3", &investigate(1001))
            .unwrap_err()
            .contains("at least 1001")
    );
    assert!(
        check("fixture:9", &land())
            .unwrap_err()
            .contains("does not exist")
    );
    assert!(check("nowhere:1", &land()).is_err());
    assert!(check("fixture", &land()).is_err());
    assert!(check("../fixture:1", &land()).is_err());
}

#[test]
fn a_changed_manifest_invalidates_the_reservation() {
    let (work, anchor) = tree("manifest");
    let path = work.join("budgets/fixture.json");
    let text = fs::read_to_string(&path).unwrap();
    fs::write(&path, text.replace("3000", "3001")).unwrap();
    let e = reservation::check(&anchor, "fixture:1", &land()).unwrap_err();
    assert!(e.contains("manifest of fixture changed"), "{e}");
    fs::remove_file(&path).unwrap();
    assert!(reservation::check(&anchor, "fixture:1", &land()).is_err());
}

#[test]
fn a_tampered_truncated_or_torn_ledger_is_refused() {
    let (_work, anchor) = tree("tamper");
    let ledger = anchor.ledger_dir.join("fixture.jsonl");
    let good = fs::read(&ledger).unwrap();
    let text = String::from_utf8(good.clone()).unwrap();
    // An edited line.
    fs::write(&ledger, text.replacen("\"runs\":1,", "\"runs\":2,", 1)).unwrap();
    assert!(reservation::check(&anchor, "fixture:1", &land()).is_err());
    // The last lines deleted: the tip record is ahead of the ledger.
    let first: String = text.lines().next().unwrap().to_string() + "\n";
    fs::write(&ledger, first).unwrap();
    let e = reservation::check(&anchor, "fixture:1", &land()).unwrap_err();
    assert!(e.contains("behind its tip"), "{e}");
    // A torn final line.
    fs::write(&ledger, &good[..good.len() - 7]).unwrap();
    let e = reservation::check(&anchor, "fixture:1", &land()).unwrap_err();
    assert!(e.contains("incomplete final line"), "{e}");
    // The ledger file deleted.
    fs::remove_file(&ledger).unwrap();
    assert!(reservation::check(&anchor, "fixture:1", &land()).is_err());
    // Restored: valid again.
    fs::write(&ledger, &good).unwrap();
    assert!(reservation::check(&anchor, "fixture:1", &land()).is_ok());
}

#[test]
fn the_reservation_check_goes_through_the_policy_decision() {
    let (work, anchor) = tree("decide");
    let out = work.join("o");
    let policy_name = policy::decide(Mode::Reservation("fixture:2"), &run10(), Some(&out), || {
        Ok(anchor.clone())
    })
    .unwrap();
    assert_eq!(policy_name, "reservation");
    // Spent now.
    let e = policy::decide(
        Mode::Reservation("fixture:2"),
        &run10(),
        Some(&work.join("o2")),
        || Ok(anchor.clone()),
    )
    .unwrap_err();
    assert!(e.contains("already spent"), "{e}");
}
