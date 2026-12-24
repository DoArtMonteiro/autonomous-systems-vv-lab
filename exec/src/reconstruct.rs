//! M20: reconstruction of one kept artifact of a package, as a historical equivalence step.
//!
//! The kept artifacts of an investigation (`artifacts/<name>/` of the package) are written by the
//! canonical writer from a case the engine derived. When the package no longer holds those files,
//! the manifest still holds their sha256. This module derives the case again with the same code
//! path as the engine (`values_of` and `apply_parameters`, then the canonical serialisation), and
//! refuses to go on unless the derived bytes hash to the manifest entry. Only then may one landing
//! be written, by the same writer sequence the engine used, and compared with the manifest.
//!
//! Execution is disabled in this build behind a budget reservation: `EXECUTION_ENABLED` is false
//! until the run-budget boundary is integrated. Derivation and comparison run without a
//! simulator and are tested on fixtures.
//!
//! Comparison rule, fixed before any run: `case.json`, `trace.json`, `verification.json` and
//! `signals.json` must hash exactly as recorded. `run.json` embeds the `source_sha256` of the
//! build, so it differs by construction in that one value: the value of this build is replaced by
//! the recorded one, exactly one occurrence, and the result must hash as recorded.
//!
//! Everything written here is labelled reconstructed. It is not the original package and not an
//! independent confirmation, and nothing is ever written into the package that is read.

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use serde_json::{Value, json};

use crate::investigate::{Claim, values_of};
use crate::plan::{apply_parameters, read_capped, sha256_hex};

pub const COMPARISON_SCHEMA: &str = "vv-reconstruction-comparison.v1";
pub const DERIVED_SCHEMA: &str = "vv-derived-channels.v1";
pub const LABEL: &str =
    "Reconstructed by this build, not the original files. Not an independent confirmation.";
/// Flipped when the run-budget boundary is integrated. Until then no landing is ever started.
pub const EXECUTION_ENABLED: bool = false;
pub const REFUSED_WITHOUT_BOUNDARY: &str = "budget boundary not integrated: reconstruction would start a simulation, which this build refuses";

/// Files compared with the identical rule, in a fixed order.
const IDENTICAL: [&str; 4] = [
    "case.json",
    "trace.json",
    "verification.json",
    "signals.json",
];
const MAX_INPUT_BYTES: u64 = 64 * 1024 * 1024;

pub struct Derived {
    pub name: String,
    pub seed: u64,
    pub case: Vec<u8>,
    pub case_sha256: String,
    pub expected_case_sha256: String,
}

fn set_existing(doc: &mut Value, pointer: &str, value: Value) -> Result<(), String> {
    let slot = doc
        .pointer_mut(pointer)
        .ok_or(format!("{pointer} does not exist in the base case"))?;
    *slot = value;
    Ok(())
}

/// The case bytes of the engine for a point `q` of the claim's box with named overrides applied.
/// Only `mitigation:<id>` override sets are supported; the keys come out sorted, as the engine's
/// `serde_json` writes them.
pub fn derive_case(
    claim: &Claim,
    base: &Value,
    q: &[u64],
    applied: &[String],
) -> Result<Vec<u8>, String> {
    let params = claim.parameters();
    if q.len() != params.len() {
        return Err(format!(
            "the point has {} coordinates, the claim has {} parameters",
            q.len(),
            params.len()
        ));
    }
    let mut doc = base.clone();
    for id in applied {
        let m = id
            .strip_prefix("mitigation:")
            .and_then(|m| claim.mitigations.iter().find(|x| x.id == m))
            .ok_or(format!("unsupported override set {id}"))?;
        for o in &m.overrides {
            set_existing(&mut doc, &o.pointer, o.value.clone())?;
        }
    }
    apply_parameters(doc, &params, &values_of(&params, q))
}

/// Derives the case of one kept artifact of `package` (an `investigation.json` document).
pub fn derive_artifact(
    package: &Value,
    claim: &Claim,
    base: &Value,
    name: &str,
) -> Result<Derived, String> {
    let a = package["artifacts"]
        .get(name)
        .filter(|a| a.is_object())
        .ok_or(format!("the package keeps no artifact named {name}"))?;
    if a["family"] != "claim" {
        return Err(format!(
            "artifact {name} is of family {}; only claim artifacts are supported",
            a["family"]
        ));
    }
    let q: Vec<u64> = serde_json::from_value(a["q"].clone()).map_err(|e| format!("q: {e}"))?;
    let applied: Vec<String> =
        serde_json::from_value(a["applied"].clone()).map_err(|e| format!("applied: {e}"))?;
    let seed = a["seed"].as_u64().ok_or("the artifact has no seed")?;
    let expected = a["files"]["case.json"]
        .as_str()
        .ok_or("the artifact records no case.json hash")?
        .to_string();
    let case = derive_case(claim, base, &q, &applied)?;
    Ok(Derived {
        name: name.into(),
        seed,
        case_sha256: sha256_hex(&case),
        case,
        expected_case_sha256: expected,
    })
}

impl Derived {
    /// The gate before anything runs: the derived bytes are the bytes the manifest recorded.
    pub fn gate(&self) -> Result<(), String> {
        if self.case_sha256 == self.expected_case_sha256 {
            Ok(())
        } else {
            Err(format!(
                "the derived case.json of {} hashes to {}, the package recorded {}: not reconstructible, nothing is run",
                self.name, self.case_sha256, self.expected_case_sha256
            ))
        }
    }
}

/// `run.json` with the build's `source_sha256` replaced by the recorded one. Exactly one
/// occurrence of the build's value must exist.
pub fn substitute_source(run: &[u8], current: &str, recorded: &str) -> Result<Vec<u8>, String> {
    let text = std::str::from_utf8(run).map_err(|_| "run.json is not UTF-8")?;
    let pattern = format!("\"source_sha256\": \"{current}\"");
    if text.matches(&pattern).count() != 1 || text.matches(current).count() != 1 {
        return Err("run.json does not carry the source hash of this build exactly once".into());
    }
    Ok(text
        .replacen(&pattern, &format!("\"source_sha256\": \"{recorded}\""), 1)
        .into_bytes())
}

/// Compares the files a reconstruction wrote with the manifest entries of the artifact.
/// `expected` is `artifacts.<name>.files`; `produced` maps the file names to their bytes.
pub fn compare(
    package_id: &str,
    name: &str,
    seed: u64,
    expected: &BTreeMap<String, String>,
    produced: &BTreeMap<String, Vec<u8>>,
    recorded_source: &str,
    current_source: &str,
) -> Value {
    let mut rows = Vec::new();
    let mut all = true;
    let mut row = |file: &str, rule: &str, compared: Option<Vec<u8>>, raw: Option<&Vec<u8>>| {
        let want = expected.get(file).cloned();
        let got = compared.as_deref().map(sha256_hex);
        let ok = want.is_some() && want == got;
        all &= ok;
        rows.push(json!({
            "file": file,
            "rule": rule,
            "expected_sha256": want,
            "actual_sha256": raw.map(|b| sha256_hex(b)),
            "compared_sha256": got,
            "match": ok,
        }));
    };
    for file in IDENTICAL {
        let bytes = produced.get(file);
        row(file, "identical", bytes.cloned(), bytes);
    }
    let run = produced.get("run.json");
    let substituted = run.and_then(|r| substitute_source(r, current_source, recorded_source).ok());
    row("run.json", "source_substituted", substituted, run);
    json!({
        "schema": COMPARISON_SCHEMA,
        "label": LABEL,
        "package": package_id,
        "artifact": name,
        "seed": seed,
        "source": {"recorded": recorded_source, "current": current_source,
                   "same": recorded_source == current_source},
        "files": rows,
        "result": if all { "identical" } else { "different" },
    })
}

/// Series computed from the claim's trace checks that have terms: the altimeter residual that
/// the rule 1 hypothesis rests on. Derived by the engine from `trace.json`, labelled derived,
/// and kept outside the recorded files.
pub fn derived_channels(trace: &Value, claim: &Claim) -> Value {
    let mut channels = Vec::new();
    let samples = trace["samples"].as_array().cloned().unwrap_or_default();
    let num = |v: &Value, p: &str| match v.pointer(p) {
        Some(Value::Number(n)) => n.as_f64(),
        Some(Value::Bool(b)) => Some(if *b { 1.0 } else { 0.0 }),
        _ => None,
    };
    for h in &claim.hypotheses {
        for c in &h.trace_checks {
            if c.terms.is_empty() && c.minus.is_none() {
                continue;
            }
            if channels
                .iter()
                .any(|x: &Value| x["source_check"] == c.id.as_str())
            {
                continue;
            }
            let (mut t, mut v) = (Vec::new(), Vec::new());
            for s in &samples {
                let Some(ts) = num(s, "/t_s") else { continue };
                let value = (|| {
                    let mut a = num(s, &c.pointer)?;
                    if let Some(m) = &c.minus {
                        a -= num(s, m)?;
                    }
                    for term in &c.terms {
                        a += term.coefficient * num(s, &term.pointer)?;
                    }
                    Some(a).filter(|x| x.is_finite())
                })();
                t.push(ts);
                v.push(value);
            }
            channels.push(json!({
                "id": format!("derived:{}", c.id),
                "source_check": c.id,
                "label": c.description,
                "derived": true,
                "threshold": c.threshold,
                "predicate": serde_json::to_value(c.predicate).unwrap_or(Value::Null),
                "t": t,
                "v": v,
            }));
        }
    }
    json!({
        "schema": DERIVED_SCHEMA,
        "derived": true,
        "note": "Computed by vv-exec from trace.json with the terms of the claim's trace checks. Derived, not recorded.",
        "channels": channels,
    })
}

// ------------------------------------------------------------------------ command line

fn flag<'a>(args: &'a [String], name: &str) -> Option<&'a str> {
    args.windows(2)
        .find(|w| w[0] == name)
        .map(|w| w[1].as_str())
}

fn input(e: impl Into<String>) -> (String, u8) {
    (e.into(), 3)
}

fn safe_id(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 128
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'-' || c == b'_' || c == b'.')
}

fn safe_name(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 128
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'-' || c == b'_')
}

fn absolute(p: &Path) -> PathBuf {
    std::path::absolute(p).unwrap_or_else(|_| p.to_path_buf())
}

pub const USAGE: &str = "usage: vv-exec investigate-reconstruct <package-dir> --artifact <name> --out <dir> --budget-reservation <id> [--claim <claim.json>] [--base-case <case.json>] | investigate-reconstruct <package-dir> --artifact <name> --out <dir> --derive-only [--claim <claim.json>] [--base-case <case.json>]";

pub fn pretty(v: &Value) -> Vec<u8> {
    let mut b = serde_json::to_vec_pretty(v).expect("serialisable");
    b.push(b'\n');
    b
}

fn write_new(path: &Path, bytes: &[u8]) -> Result<(), String> {
    if path.exists() {
        return Err(format!(
            "{} already exists; nothing is overwritten",
            path.display()
        ));
    }
    if let Some(p) = path.parent() {
        fs::create_dir_all(p).map_err(|e| format!("{}: {e}", p.display()))?;
    }
    fs::write(path, bytes).map_err(|e| format!("{}: {e}", path.display()))
}

/// The command `vv-exec investigate-reconstruct`. Returns the JSON text and the exit status.
pub fn command(args: &[String]) -> Result<(String, u8), (String, u8)> {
    let dir = args
        .first()
        .filter(|a| !a.starts_with("--"))
        .ok_or_else(|| (USAGE.to_string(), 3))?;
    let dir = Path::new(dir);
    let name = flag(args, "--artifact").ok_or_else(|| (USAGE.to_string(), 3))?;
    let out = flag(args, "--out").ok_or_else(|| (USAGE.to_string(), 3))?;
    let derive_only = args.iter().any(|a| a == "--derive-only");
    let reservation = flag(args, "--budget-reservation");

    // Fail closed before reading anything: a run needs a reservation, and none is honoured yet.
    if !derive_only {
        match reservation {
            None => {
                return Err(input(
                    "refused: a budget reservation is required (--budget-reservation <id>); nothing was derived or run",
                ));
            }
            Some(id) if !safe_id(id) => {
                return Err(input("refused: the budget reservation id is not valid"));
            }
            Some(_) => {}
        }
        if !EXECUTION_ENABLED {
            return Err(input(REFUSED_WITHOUT_BOUNDARY));
        }
    }

    // The package is read, never written. The output is new and outside it.
    let out_dir = Path::new(out);
    crate::engine::guard_output(out_dir).map_err(input)?;
    let (a_out, a_dir) = (absolute(out_dir), absolute(dir));
    if a_out.starts_with(&a_dir) || a_dir.starts_with(&a_out) {
        return Err(input(
            "refused: the output directory overlaps the package; the package is never written",
        ));
    }
    if !safe_name(name) {
        return Err(input("invalid artifact name"));
    }
    let manifest: BTreeMap<String, String> = serde_json::from_slice(
        &read_capped(&dir.join("manifest.json"), MAX_INPUT_BYTES).map_err(input)?,
    )
    .map_err(|e| input(format!("manifest.json: {e}")))?;
    let inv_bytes = read_capped(&dir.join("investigation.json"), MAX_INPUT_BYTES).map_err(input)?;
    if manifest.get("investigation.json") != Some(&sha256_hex(&inv_bytes)) {
        return Err(input(
            "refused: investigation.json does not match the manifest",
        ));
    }
    let package: Value = serde_json::from_slice(&inv_bytes)
        .map_err(|e| input(format!("investigation.json: {e}")))?;
    let claim_path = flag(args, "--claim").map_or_else(|| dir.join("claim.json"), PathBuf::from);
    let base_path =
        flag(args, "--base-case").map_or_else(|| dir.join("base-case.json"), PathBuf::from);
    let claim_bytes = read_capped(&claim_path, MAX_INPUT_BYTES).map_err(input)?;
    let base_bytes = read_capped(&base_path, MAX_INPUT_BYTES).map_err(input)?;
    if package["claim_sha256"] != sha256_hex(&claim_bytes).as_str() {
        return Err(input(
            "refused: the claim file is not the one the package recorded",
        ));
    }
    if package["base_case_sha256"] != sha256_hex(&base_bytes).as_str() {
        return Err(input(
            "refused: the base case is not the one the package recorded",
        ));
    }
    let claim = Claim::parse(&claim_bytes).map_err(input)?;
    let base: Value =
        serde_json::from_slice(&base_bytes).map_err(|e| input(format!("base case: {e}")))?;
    let d = derive_artifact(&package, &claim, &base, name).map_err(input)?;
    // The recorded hash is the manifest's, not only the package's own statement of it.
    let manifest_case = manifest.get(&format!("artifacts/{name}/case.json"));
    if manifest_case != Some(&d.expected_case_sha256) {
        return Err(input(
            "refused: investigation.json and manifest.json disagree on the case hash",
        ));
    }
    d.gate().map_err(|e| (e, 1))?;

    if derive_only {
        write_new(&out_dir.join(name).join("case.json"), &d.case).map_err(input)?;
        let report = json!({
            "artifact": name, "seed": d.seed, "case_sha256": d.case_sha256,
            "matches_manifest": true, "executions": 0, "label": LABEL,
        });
        return Ok((
            serde_json::to_string_pretty(&report).expect("serialisable"),
            0,
        ));
    }
    // Disabled while `EXECUTION_ENABLED` is false; the gate above has already run.
    execute(&package, &claim, &d, out_dir, dir)
}

/// Exactly one landing through the engine's own writer sequence, then the comparison. Only
/// reachable when `EXECUTION_ENABLED`.
fn execute(
    package: &Value,
    claim: &Claim,
    d: &Derived,
    out_root: &Path,
    dir: &Path,
) -> Result<(String, u8), (String, u8)> {
    if !EXECUTION_ENABLED {
        return Err(input(REFUSED_WITHOUT_BOUNDARY));
    }
    let domain = claim.domain().map_err(input)?;
    let target = out_root.join(&d.name);
    fs::create_dir_all(out_root).map_err(|e| input(e.to_string()))?;
    let staging = out_root.join(format!("{}.input.json", d.name));
    write_new(&staging, &d.case).map_err(input)?;
    let written = domain.write(&staging, d.seed, &target);
    let _ = fs::remove_file(&staging);
    written.map_err(input)?;
    let signals = crate::signals::extract(domain.id(), &target).map_err(input)?;
    let signals_bytes = pretty(&serde_json::to_value(&signals).map_err(|e| input(e.to_string()))?);
    write_new(&target.join("signals.json"), &signals_bytes).map_err(input)?;
    let mut produced = BTreeMap::new();
    for f in [
        "case.json",
        "trace.json",
        "verification.json",
        "run.json",
        "signals.json",
    ] {
        produced.insert(
            f.to_string(),
            read_capped(&target.join(f), MAX_INPUT_BYTES).map_err(input)?,
        );
    }
    if let Ok(trace) = serde_json::from_slice::<Value>(&produced["trace.json"]) {
        write_new(
            &target.join("derived.json"),
            &pretty(&derived_channels(&trace, claim)),
        )
        .map_err(input)?;
    }
    let expected: BTreeMap<String, String> =
        serde_json::from_value(package["artifacts"][d.name.as_str()]["files"].clone())
            .map_err(|e| input(e.to_string()))?;
    let manifest_sha =
        sha256_hex(&read_capped(&dir.join("manifest.json"), MAX_INPUT_BYTES).map_err(input)?);
    let report = compare(
        &format!(
            "{}@sha256:{manifest_sha}",
            package["claim_id"].as_str().unwrap_or("unknown")
        ),
        &d.name,
        d.seed,
        &expected,
        &produced,
        package["source_sha256"].as_str().unwrap_or(""),
        &domain.source_sha256(),
    );
    write_new(&target.join("comparison.json"), &pretty(&report)).map_err(input)?;
    let code = if report["result"] == "identical" {
        0
    } else {
        1
    };
    Ok((
        serde_json::to_string_pretty(&report).expect("serialisable"),
        code,
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    const OLD: &str = "12b276cb182b62ee3ecda602fe5f82edec2f40163afddaa12513fdc54edcbc05";
    const NEW: &str = "295a45b26370e0390294b5a1cdbe975e7b8d0b77cbb7e07d4c2fae76a8612976";

    fn files(entries: &[(&str, &[u8])]) -> BTreeMap<String, Vec<u8>> {
        entries
            .iter()
            .map(|(k, v)| (k.to_string(), v.to_vec()))
            .collect()
    }

    fn run_json(src: &str) -> Vec<u8> {
        format!("{{\n  \"schema\": \"x\",\n  \"source_sha256\": \"{src}\",\n  \"seed\": 1\n}}\n")
            .into_bytes()
    }

    fn expected_of(p: &BTreeMap<String, Vec<u8>>, run_source: &str) -> BTreeMap<String, String> {
        let mut e: BTreeMap<String, String> =
            p.iter().map(|(k, v)| (k.clone(), sha256_hex(v))).collect();
        e.insert("run.json".into(), sha256_hex(&run_json(run_source)));
        e
    }

    #[test]
    fn substitution_needs_exactly_one_occurrence() {
        let run = run_json(NEW);
        let s = substitute_source(&run, NEW, OLD).unwrap();
        assert_eq!(s, run_json(OLD));
        assert!(substitute_source(&run, "f".repeat(64).as_str(), OLD).is_err());
        let twice = format!(
            "{}{}",
            String::from_utf8(run_json(NEW)).unwrap(),
            String::from_utf8(run_json(NEW)).unwrap()
        );
        assert!(substitute_source(twice.as_bytes(), NEW, OLD).is_err());
    }

    #[test]
    fn identical_outputs_with_only_the_source_changed_compare_identical() {
        let mut p = files(&[
            ("case.json", b"c"),
            ("trace.json", b"t"),
            ("verification.json", b"v"),
            ("signals.json", b"s"),
        ]);
        let expected = expected_of(&p, OLD);
        p.insert("run.json".into(), run_json(NEW));
        let r = compare(
            "g3@sha256:ab",
            "counterexample",
            42879,
            &expected,
            &p,
            OLD,
            NEW,
        );
        assert_eq!(r["result"], "identical", "{r}");
        assert_eq!(r["source"]["same"], false);
        assert_eq!(r["files"].as_array().unwrap().len(), 5);
    }

    #[test]
    fn any_changed_file_is_different() {
        let mut p = files(&[
            ("case.json", b"c"),
            ("trace.json", b"t"),
            ("verification.json", b"v"),
            ("signals.json", b"s"),
        ]);
        let expected = expected_of(&p, OLD);
        p.insert("run.json".into(), run_json(NEW));
        for file in [
            "case.json",
            "trace.json",
            "verification.json",
            "signals.json",
        ] {
            let mut q = p.clone();
            q.insert(file.into(), b"changed".to_vec());
            let r = compare("g3@sha256:ab", "counterexample", 1, &expected, &q, OLD, NEW);
            assert_eq!(r["result"], "different", "{file}");
        }
        // A run.json that differs in more than the source is different too.
        let mut q = p.clone();
        q.insert(
            "run.json".into(),
            run_json(NEW)
                .iter()
                .map(|b| if *b == b'1' { b'2' } else { *b })
                .collect(),
        );
        let r = compare("g3@sha256:ab", "counterexample", 1, &expected, &q, OLD, NEW);
        assert_eq!(r["result"], "different");
        // A file that was never written is a mismatch, not a pass.
        let mut q = p.clone();
        q.remove("signals.json");
        assert_eq!(
            compare("g3@sha256:ab", "c", 1, &expected, &q, OLD, NEW)["result"],
            "different"
        );
    }

    #[test]
    fn the_comparison_names_its_label() {
        let r = compare("p", "a", 1, &BTreeMap::new(), &BTreeMap::new(), OLD, NEW);
        assert_eq!(r["label"], LABEL);
        assert_eq!(r["result"], "different");
    }

    #[test]
    fn execution_is_disabled_and_fails_closed() {
        const { assert!(!EXECUTION_ENABLED) };
        let args = |extra: &[&str]| -> Vec<String> {
            [
                "pkg-does-not-exist",
                "--artifact",
                "twin",
                "--out",
                "out-never-written",
            ]
            .iter()
            .chain(extra.iter())
            .map(|s| s.to_string())
            .collect()
        };
        let e = command(&args(&[])).unwrap_err();
        assert!(e.0.contains("budget reservation is required"), "{}", e.0);
        let e = command(&args(&["--budget-reservation", "bad id"])).unwrap_err();
        assert!(e.0.contains("not valid"), "{}", e.0);
        let e = command(&args(&["--budget-reservation", "res-1"])).unwrap_err();
        assert!(e.0.contains("budget boundary not integrated"), "{}", e.0);
        assert_eq!(e.1, 3);
        assert!(!Path::new("out-never-written").exists());
    }

    const CLAIM: &str = include_str!("../claims/m13/g3-onset.json");
    const BASE: &str = include_str!("../cases/m13/g3-registered.json");

    #[test]
    fn the_five_kept_cases_derive_to_the_recorded_hashes() {
        let claim = Claim::parse(CLAIM.as_bytes()).unwrap();
        let base: Value = serde_json::from_str(BASE).unwrap();
        let cx = [3_502_883u64, 810_677_553];
        let reg = [0u64, 1_717_986_918];
        let twin = [0u64, 810_677_553];
        let m1 = vec!["mitigation:threshold-1m".to_string()];
        let m2 = vec!["mitigation:threshold-2m".to_string()];
        let cases: [(&str, &[u64], &[String], &str); 5] = [
            (
                "counterexample",
                &cx,
                &[],
                "59c126608f526a726dd20877683c8e7f07b62b31300ab30ba60941038949ed24",
            ),
            (
                "registered",
                &reg,
                &[],
                "9d8b68ad3ff51f22355a859717fbf45dba32118e5e03ca4defff24dd021a7117",
            ),
            (
                "twin",
                &twin,
                &[],
                "e2fefc5f0ad6508936c83f3e1ba4eb0f83c34a78646d9e248971ebc37107230b",
            ),
            (
                "mitigation-threshold-1m",
                &cx,
                &m1,
                "d8d43ed580e84907ce37f501bba0a548d28818f2fbbf4a6b9c55a60da5620aec",
            ),
            (
                "mitigation-threshold-2m",
                &cx,
                &m2,
                "3bd4fb60a06dee92ce8c086d785108b6368031e3a8c1e83fbdee09c64a7e0d6c",
            ),
        ];
        for (name, q, applied, want) in cases {
            let bytes = derive_case(&claim, &base, q, applied).unwrap();
            assert_eq!(sha256_hex(&bytes), want, "{name}");
        }
        // An override set the engine does not write for kept artifacts is refused.
        assert!(derive_case(&claim, &base, &cx, &["mitigation:nope".to_string()]).is_err());
        assert!(derive_case(&claim, &base, &[1], &[]).is_err());
    }

    #[test]
    fn a_derived_case_that_does_not_hash_as_recorded_is_gated() {
        let d = Derived {
            name: "twin".into(),
            seed: 1,
            case: b"x".to_vec(),
            case_sha256: sha256_hex(b"x"),
            expected_case_sha256: sha256_hex(b"y"),
        };
        assert!(d.gate().unwrap_err().contains("nothing is run"));
    }

    #[test]
    fn the_derived_residual_follows_the_terms_of_the_trace_check() {
        let claim = Claim::parse(CLAIM.as_bytes()).unwrap();
        let trace = json!({"samples": [
            {"t_s": 0.0, "observation": {"altimeter_m": 100.0},
             "estimate": {"position_m": [0.0, 0.0, 98.0]},
             "truth": {"position_m": [0.0, 0.0, 99.0], "base_position_m": [0.0, 0.0, 0.0]}},
            {"t_s": 0.5, "observation": {"altimeter_m": 90.0},
             "estimate": {"position_m": [0.0, 0.0, 80.0]},
             "truth": {"position_m": [0.0, 0.0, 85.0], "base_position_m": [0.0, 0.0, 1.0]}},
            {"t_s": 1.0, "observation": {"altimeter_m": 80.0},
             "estimate": {"position_m": [0.0, 0.0, 70.0]}}
        ]});
        let d = derived_channels(&trace, &claim);
        assert_eq!(d["derived"], true);
        let c = &d["channels"][0];
        assert_eq!(c["derived"], true);
        assert_eq!(c["source_check"], "residual-under-threshold");
        assert_eq!(c["threshold"], 3.0);
        assert_eq!(c["t"], json!([0.0, 0.5, 1.0]));
        assert_eq!(c["v"], json!([101.0, 94.0, null]));
        // Checks without terms (the rejected flag) are not derived: the signals carry them.
        assert!(
            d["channels"]
                .as_array()
                .unwrap()
                .iter()
                .all(|x| x["source_check"] != "never-rejected")
        );
    }
}
