//! The command line of `vv-exec` under the run-budget boundary: a command that simulates fails
//! closed without a policy, the testing and product policies write their sidecar, and the Discovery
//! Lab commands that Studio starts keep working under `--policy product`.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

use serde_json::{Value, json};

fn repo() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .to_path_buf()
}

fn scratch(name: &str) -> PathBuf {
    let d = Path::new(env!("CARGO_TARGET_TMPDIR")).join(name);
    for p in [d.clone(), d.with_extension("partial")] {
        if p.exists() {
            fs::remove_dir_all(&p).unwrap();
        }
    }
    fs::create_dir_all(&d).unwrap();
    d
}

fn exec(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_vv-exec"))
        .args(args)
        .output()
        .unwrap()
}

fn stderr(o: &Output) -> String {
    String::from_utf8_lossy(&o.stderr).into_owned()
}

fn spec(first: u64, count: u64) -> Vec<u8> {
    serde_json::to_vec_pretty(&json!({
        "schema": "vv-experiment.v1",
        "id": "boundary",
        "domain": "rocket-landing",
        "base_case": repo().join("crates/vv-rocket/landing/m91-nominal.json").display().to_string(),
        "design": {"kind": "single"},
        "seeds": {"mode": "range", "first": first, "count": count},
        "retention": {"policy": "sample", "sample_every": 3},
        "limits": {"max_runs": 10000, "max_retained": 50, "max_artifact_bytes": 100000000, "max_wall_s": 600}
    }))
    .unwrap()
}

#[test]
fn run_fails_closed_without_a_policy_and_creates_nothing() {
    let dir = scratch("cli-closed");
    let spec_path = dir.join("spec.json");
    fs::write(&spec_path, spec(42, 1)).unwrap();
    let out = dir.join("out");
    let o = exec(&[
        "run",
        spec_path.to_str().unwrap(),
        "--output",
        out.to_str().unwrap(),
    ]);
    assert_eq!(o.status.code(), Some(3));
    assert!(stderr(&o).contains("fails closed"), "{}", stderr(&o));
    assert!(!out.exists());
    assert!(!dir.join("out.vvpolicy.json").exists());
    // A reservation that does not exist is refused as well, and nothing is written.
    let o = exec(&[
        "run",
        spec_path.to_str().unwrap(),
        "--output",
        out.to_str().unwrap(),
        "--budget-reservation",
        "nowhere:1",
    ]);
    assert_eq!(o.status.code(), Some(3));
    assert!(!out.exists());
}

#[test]
fn the_testing_policy_refuses_research_seeds_and_marks_what_it_runs() {
    let dir = scratch("cli-testing");
    let research = dir.join("research.json");
    fs::write(&research, spec(5000, 2)).unwrap();
    let out = dir.join("research-out");
    let o = exec(&[
        "run",
        research.to_str().unwrap(),
        "--output",
        out.to_str().unwrap(),
        "--policy",
        "testing",
    ]);
    assert_eq!(o.status.code(), Some(3));
    assert!(stderr(&o).contains("testing table"), "{}", stderr(&o));
    assert!(!out.exists() && !dir.join("research-out.vvpolicy.json").exists());

    let ok = dir.join("ok.json");
    fs::write(&ok, spec(42, 1)).unwrap();
    let out = dir.join("ok-out");
    let o = exec(&[
        "run",
        ok.to_str().unwrap(),
        "--output",
        out.to_str().unwrap(),
        "--policy",
        "testing",
    ]);
    assert_eq!(o.status.code(), Some(0), "{}", stderr(&o));
    let marker = dir.join("ok-out.vvpolicy.json");
    let m: Value = serde_json::from_slice(&fs::read(&marker).unwrap()).unwrap();
    assert_eq!(m["scientific_evidence"], false);
    assert_eq!(m["policy"], "testing");
    // The sidecar is outside the output: the output holds no extra file.
    assert!(!out.join("ok-out.vvpolicy.json").exists());
    // Report tooling refuses the output as evidence; recomputing it still needs a policy.
    let o = exec(&["report", out.to_str().unwrap()]);
    assert_eq!(o.status.code(), Some(3));
    assert!(
        stderr(&o).contains("testing or product policy"),
        "{}",
        stderr(&o)
    );
    assert_eq!(
        exec(&["verify", out.to_str().unwrap()]).status.code(),
        Some(3)
    );
    let o = exec(&["verify", out.to_str().unwrap(), "--policy", "testing"]);
    assert_eq!(o.status.code(), Some(0), "{}", stderr(&o));
}

#[test]
fn protected_seeds_are_refused_by_every_policy_on_the_command_line() {
    let dir = scratch("cli-protected");
    for first in [44_500u64, 81_500, 80_950, 3_050] {
        let s = dir.join(format!("s{first}.json"));
        fs::write(&s, spec(first, 1)).unwrap();
        for policy in [
            ["--policy", "testing"],
            ["--policy", "product"],
            ["--budget-reservation", "x:1"],
        ] {
            let out = dir.join(format!("o{first}"));
            let mut args = vec![
                "run",
                s.to_str().unwrap(),
                "--output",
                out.to_str().unwrap(),
            ];
            args.extend(policy);
            let o = exec(&args);
            assert_eq!(o.status.code(), Some(3), "{first} {policy:?}");
            assert!(!out.exists(), "{first} {policy:?}");
        }
    }
}

#[test]
fn the_product_policy_does_not_authorise_run() {
    let dir = scratch("cli-product-run");
    let s = dir.join("s.json");
    fs::write(&s, spec(42, 1)).unwrap();
    let out = dir.join("o");
    let o = exec(&[
        "run",
        s.to_str().unwrap(),
        "--output",
        out.to_str().unwrap(),
        "--policy",
        "product",
    ]);
    assert_eq!(o.status.code(), Some(3));
    assert!(
        stderr(&o).contains("product policy is disabled"),
        "{}",
        stderr(&o)
    );
    assert!(!out.exists());
}

/// A small corridor claim on the ground vehicle, as in `tests/investigate.rs`.
fn claim_file(dir: &Path) -> PathBuf {
    let corridor = fs::read(repo().join("exec/cases/m14/ground-zone-corridor.json")).unwrap();
    fs::write(dir.join("base.json"), &corridor).unwrap();
    let claim = json!({
        "schema": "vv-claim.v1",
        "id": "test-corridor",
        "title": "Corridor under GPS noise (boundary test)",
        "statement": "The vehicle never enters the zone with GPS noise up to 20 mm.",
        "origin": "Test fixture.",
        "domain": "ground-m4",
        "base_case": "base.json",
        "property": "invariant:restricted_zone",
        "tolerance": 0.0,
        "objective": {"metric": "margin.restricted_zone_mm", "direction": "minimise"},
        "assumptions": [
            {"parameter": {"name": "gps_noise_mm", "pointer": "/scenario/sensors/gps/noise_max_mm", "unit": "mm", "low": 0, "high": 20, "integer": true}, "description": "noise"},
            {"parameter": {"name": "delay", "pointer": "/scenario/sensors/communication/delay_max_ticks", "unit": "ticks", "low": 0, "high": 3, "integer": true}, "description": "delay"}
        ],
        "seeds": {"discovery": {"low": 45000, "high": 45999}, "evaluation": {"low": 46000, "high": 46499}, "regression": {"low": 46500, "high": 46999}},
        "budget": {"baseline_seeds": 6, "challenge": 40, "minimise": 20, "replication_seeds": 20, "envelope_levels": 3, "envelope_seeds": 2, "mechanism_seeds": 20, "regression_points": 6},
        "search_seed": 13,
        "hypotheses": [
            {"id": "exact-arrival", "statement": "Zero arrival radius.",
             "interventions": [{"id": "radius", "description": "radius 250", "at": "counterexample", "overrides": [{"pointer": "/scenario/mission/arrival_radius_mm", "value": 250}], "predicts": "holds"}],
             "trace_checks": [{"id": "noisy", "description": "the belief is off by at least 1 mm", "samples": "/events", "pointer": "/event/observed/position/y_mm", "minus": "/event/truth_position/y_mm", "predicate": "max_abs_at_least", "threshold": 1.0}]}
        ],
        "mitigations": [
            {"id": "radius", "title": "radius 250", "rationale": "test", "overrides": [{"pointer": "/scenario/mission/arrival_radius_mm", "value": 250}]}
        ],
        "regression": [
            {"id": "loss", "title": "loss", "base_case": "base.json", "parameters": [
                {"name": "dropout", "pointer": "/scenario/sensors/gps/dropout_permille", "unit": "permille", "low": 0, "high": 300, "integer": true}
            ]}
        ],
        "limits": {"max_evaluations": 1000, "max_wall_s": 600}
    });
    let path = dir.join("claim.json");
    fs::write(&path, serde_json::to_vec_pretty(&claim).unwrap()).unwrap();
    path
}

/// What Studio's Discovery Lab runs: `investigate ... --policy product --progress`, then
/// `investigate-verify <dir> --policy product --progress`.
#[test]
fn the_discovery_lab_commands_refuse_unverified_product_inputs() {
    let dir = scratch("cli-product-lab");
    let claim = claim_file(&dir);
    let out = dir.join("package");
    let args = |extra: &[&str]| -> Vec<String> {
        let mut v = vec![
            "investigate".to_string(),
            claim.display().to_string(),
            "--output".into(),
            out.display().to_string(),
        ];
        v.extend(extra.iter().map(|s| s.to_string()));
        v
    };
    let run = |a: Vec<String>| exec(&a.iter().map(String::as_str).collect::<Vec<_>>());
    // Without a policy: refused, nothing written.
    let o = run(args(&["--progress"]));
    assert_eq!(o.status.code(), Some(3));
    assert!(stderr(&o).contains("fails closed"), "{}", stderr(&o));
    assert!(!out.exists() && !out.with_extension("partial").exists());
    let o = run(args(&["--policy", "product", "--progress"]));
    assert_eq!(o.status.code(), Some(3));
    assert!(stderr(&o).contains("product policy is disabled"));
    assert!(!out.exists());
    let o = exec(&[
        "investigate-verify",
        out.to_str().unwrap(),
        "--policy",
        "product",
    ]);
    assert_eq!(o.status.code(), Some(3));
    assert!(stderr(&o).contains("product policy is disabled"));
}

fn case_path() -> PathBuf {
    repo().join("crates/vv-rocket/landing/m91-nominal.json")
}

#[test]
fn land_fails_closed_without_a_policy_and_refuses_research_and_protected_seeds() {
    let dir = scratch("cli-land-closed");
    let case = case_path();
    let case = case.to_str().unwrap();
    let out = dir.join("out");
    let out_s = out.to_str().unwrap();
    let o = exec(&["land", case, "--seed", "42", "--output", out_s]);
    assert_eq!(o.status.code(), Some(3));
    assert!(stderr(&o).contains("fails closed"), "{}", stderr(&o));
    assert!(!out.exists());
    for (seed, policy) in [
        ("5000", ["--policy", "testing"]),
        ("42879", ["--policy", "testing"]),
        ("42", ["--policy", "product"]),
        ("44500", ["--policy", "testing"]),
        ("81500", ["--budget-reservation", "x:1"]),
        ("80950", ["--policy", "testing"]),
        ("3050", ["--policy", "product"]),
    ] {
        let mut a = vec!["land", case, "--seed", seed, "--output", out_s];
        a.extend(policy);
        let o = exec(&a);
        assert_eq!(
            o.status.code(),
            Some(3),
            "{seed} {policy:?}: {}",
            stderr(&o)
        );
        assert!(
            !out.exists() && !dir.join("out.vvpolicy.json").exists(),
            "{seed} {policy:?}"
        );
    }
}

#[test]
fn land_writes_what_the_simulator_function_writes_and_marks_a_test_run() {
    let dir = scratch("cli-land-testing");
    let case = case_path();
    let out = dir.join("front-door");
    let o = exec(&[
        "land",
        case.to_str().unwrap(),
        "--seed",
        "1337",
        "--output",
        out.to_str().unwrap(),
        "--policy",
        "testing",
    ]);
    assert!(
        matches!(o.status.code(), Some(0) | Some(2)),
        "{}",
        stderr(&o)
    );
    let direct = dir.join("direct");
    let m = vv_rocket::landing_run::write_landing(&case, 1337, &direct).unwrap();
    for f in ["case.json", "trace.json", "verification.json", "run.json"] {
        assert_eq!(
            fs::read(out.join(f)).unwrap(),
            fs::read(direct.join(f)).unwrap(),
            "{f}"
        );
    }
    // The frozen simulator source is the one in the manifest: the front door changes no hash.
    assert_eq!(m.source_sha256, vv_rocket::source_sha256());
    let stored: Value = serde_json::from_slice(&fs::read(out.join("run.json")).unwrap()).unwrap();
    assert_eq!(stored["source_sha256"], vv_rocket::source_sha256());
    assert_eq!(stored["seed"], 1337);
    let marker: Value =
        serde_json::from_slice(&fs::read(dir.join("front-door.vvpolicy.json")).unwrap()).unwrap();
    assert_eq!(marker["command"], "land");
    assert_eq!(marker["scientific_evidence"], false);
    // A second run into the same directory is refused and leaves the first untouched.
    let again = exec(&[
        "land",
        case.to_str().unwrap(),
        "--seed",
        "1337",
        "--output",
        out.to_str().unwrap(),
        "--policy",
        "testing",
    ]);
    assert_eq!(again.status.code(), Some(3));
    // The failed second attempt did not take the first output's sidecar away.
    assert!(dir.join("front-door.vvpolicy.json").is_file());
}
