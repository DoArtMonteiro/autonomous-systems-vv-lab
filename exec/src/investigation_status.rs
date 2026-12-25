//! M20: what a package directory proves, read with zero executions.
//!
//! `status` hashes the files that are present against `manifest.json` and reports two separate
//! axes. Integrity asks whether the files that exist are the files the manifest recorded:
//! `complete`, `incomplete` or `mismatch`. Recomputation asks who recomputed the findings, and
//! with which sources. A package can be intact and never recomputed, or incomplete and still
//! attested by an earlier build; the two answers are never folded into one word.
//!
//! The report also says which statements the package makes, which of them were checked here and
//! which were not. Nothing is simulated: the only inputs are bytes on disk and the identity of
//! this build. `verification.json` in a package is an attestation by the build that wrote it. The
//! manifest does not list it, so it is reported as unbound and never as a check made here.
//!
//! "Withdrawn" is reserved for a package whose files contradict their own manifest, or whose own
//! recomputation failed on the same source. A source that changed since the package was written
//! explains a difference; it does not withdraw anything.

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use serde_json::{Value, json};

use crate::plan::{read_capped, sha256_hex};

pub const SCHEMA: &str = "vv-investigation-status.v1";
/// Same word as the run replay of the platform (`REPLAY_VERIFIED_EARLIER_BUILD`).
pub const ATTESTED_EARLIER_BUILD: &str = "verified_earlier_build";

const MAX_MANIFEST_BYTES: u64 = 4 * 1024 * 1024;
const MAX_FILE_BYTES: u64 = 2 * 1024 * 1024 * 1024;
const MAX_JSON_BYTES: u64 = 256 * 1024 * 1024;
const MAX_LISTED: usize = 4096;
const MAX_UNLISTED: usize = 256;

/// Recomputation states, from the strongest to the weakest claim.
pub const RECOMPUTED_BY_THIS_BUILD: &str = "recomputed_by_this_build";
pub const ATTESTED_BY_EARLIER_BUILD: &str = "attested_by_earlier_build";
pub const ARTIFACTS_RECONSTRUCTED: &str = "artifacts_reconstructed";
pub const NOT_REPRODUCIBLE_UNDER_CURRENT_SOURCE: &str = "not_reproducible_under_current_source";
pub const NOT_ATTEMPTED: &str = "not_attempted";

#[derive(Clone, Debug, Default)]
pub struct Options {
    /// The `source_sha256` of this build. `None` reads it from the domain of the package.
    pub current_source: Option<String>,
    /// A directory of reconstructions: `<dir>/<artifact>/comparison.json`.
    pub reconstruction: Option<PathBuf>,
    /// The report of an `investigate-verify` run by this build, bare or stored by Studio under
    /// `report`.
    pub recomputed: Option<PathBuf>,
}

fn safe_rel(rel: &str) -> bool {
    !rel.is_empty()
        && !rel.starts_with('/')
        && !rel.contains('\\')
        && !rel.contains(':')
        && rel
            .split('/')
            .all(|c| !c.is_empty() && c != "." && c != "..")
}

fn is_sha256(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn read_json(path: &Path) -> Result<Value, String> {
    let bytes = read_capped(path, MAX_JSON_BYTES)?;
    serde_json::from_slice(&bytes).map_err(|e| format!("{}: {e}", path.display()))
}

/// The two source hashes a verification report states in its `source` check, as
/// `package <hash>, this build <hash>`.
pub fn source_of_check(report: &Value) -> Option<(String, String)> {
    let detail = report["checks"]
        .as_array()?
        .iter()
        .find(|c| c["id"] == "source")?["detail"]
        .as_str()?;
    let hex_after = |key: &str| -> Option<String> {
        let at = detail.find(key)? + key.len();
        let h: String = detail[at..].chars().take(64).collect();
        is_sha256(&h).then_some(h)
    };
    Some((hex_after("package ")?, hex_after("this build ")?))
}

/// Walks `dir`, bounded, for files the manifest does not list. Relative, `/`-separated, sorted.
fn walk_unlisted(dir: &Path, listed: &BTreeMap<String, String>) -> Vec<String> {
    fn go(dir: &Path, root: &Path, out: &mut Vec<String>, depth: usize) {
        if depth > 6 || out.len() >= MAX_UNLISTED {
            return;
        }
        let Ok(rd) = fs::read_dir(dir) else { return };
        let mut entries: Vec<_> = rd.filter_map(Result::ok).collect();
        entries.sort_by_key(|e| e.file_name());
        for e in entries {
            let p = e.path();
            if p.is_dir() {
                go(&p, root, out, depth + 1);
            } else if let Ok(rel) = p.strip_prefix(root) {
                out.push(rel.to_string_lossy().replace('\\', "/"));
            }
        }
    }
    let mut all = Vec::new();
    go(dir, dir, &mut all, 0);
    all.retain(|r| !listed.contains_key(r) && r != "manifest.json");
    all
}

struct Files {
    expected: usize,
    present: usize,
    matching: usize,
    missing: Vec<String>,
    mismatched: Vec<Value>,
    /// Per manifest path: `Some(true)` matches, `Some(false)` differs, `None` absent.
    verdict: BTreeMap<String, Option<bool>>,
}

fn hash_listed(dir: &Path, listed: &BTreeMap<String, String>) -> Result<Files, String> {
    let mut f = Files {
        expected: listed.len(),
        present: 0,
        matching: 0,
        missing: Vec::new(),
        mismatched: Vec::new(),
        verdict: BTreeMap::new(),
    };
    for (rel, want) in listed {
        let path = dir.join(rel);
        if !path.is_file() {
            f.missing.push(rel.clone());
            f.verdict.insert(rel.clone(), None);
            continue;
        }
        f.present += 1;
        let bytes = read_capped(&path, MAX_FILE_BYTES)?;
        let got = sha256_hex(&bytes);
        if &got == want {
            f.matching += 1;
            f.verdict.insert(rel.clone(), Some(true));
        } else {
            f.mismatched
                .push(json!({"path": rel, "expected": want, "actual": got}));
            f.verdict.insert(rel.clone(), Some(false));
        }
    }
    Ok(f)
}

fn integrity_of(f: &Files) -> (&'static str, String) {
    if !f.mismatched.is_empty() {
        (
            "mismatch",
            format!(
                "Mismatch: {} of {} present files differ from the manifest.",
                f.mismatched.len(),
                f.present
            ),
        )
    } else if !f.missing.is_empty() {
        (
            "incomplete",
            format!(
                "Incomplete: {} of {} listed files are present and match; {} are absent.",
                f.matching,
                f.expected,
                f.missing.len()
            ),
        )
    } else {
        (
            "complete",
            format!(
                "Complete: all {} listed files are present and match the manifest.",
                f.expected
            ),
        )
    }
}

/// The reconstruction reports of `dir`, by artifact name.
fn read_reconstructions(dir: &Path) -> BTreeMap<String, Value> {
    let mut out = BTreeMap::new();
    let Ok(rd) = fs::read_dir(dir) else {
        return out;
    };
    for e in rd.filter_map(Result::ok) {
        let name = e.file_name().to_string_lossy().into_owned();
        let Ok(v) = read_json(&e.path().join("comparison.json")) else {
            continue;
        };
        if v["schema"] == crate::reconstruct::COMPARISON_SCHEMA
            && let Some(a) = v["artifact"].as_str()
            && a == name
        {
            out.insert(name, v);
        }
    }
    out
}

fn assumption_text(package: &Value, values: &Value) -> String {
    let names: Vec<String> = package["assumptions"]
        .as_array()
        .map(|a| {
            a.iter()
                .map(|x| x["name"].as_str().unwrap_or("?").to_string())
                .collect()
        })
        .unwrap_or_default();
    let units: Vec<String> = package["assumptions"]
        .as_array()
        .map(|a| {
            a.iter()
                .map(|x| match x["unit"].as_str() {
                    Some("model") | None => String::new(),
                    Some(u) => format!(" {u}"),
                })
                .collect()
        })
        .unwrap_or_default();
    values
        .as_array()
        .map(|vs| {
            vs.iter()
                .enumerate()
                .map(|(i, v)| {
                    format!(
                        "{} {}{}",
                        names.get(i).map_or("?", String::as_str),
                        v,
                        units.get(i).map_or("", String::as_str)
                    )
                })
                .collect::<Vec<_>>()
                .join(", ")
        })
        .unwrap_or_default()
}

/// What `investigation.json` states, as statements, never as results of this call.
fn stated(package: &Value) -> Vec<Value> {
    let f = &package["findings"];
    let mut out = Vec::new();
    let mut add = |id: &str, text: String| out.push(json!({"id": id, "text": text}));
    if let Some(c) = f["verdict"]["claim"].as_str() {
        add("verdict", format!("The claim is {c}."));
    }
    let cx = &f["counterexample"];
    if cx.is_object() {
        add(
            "counterexample",
            format!(
                "Minimised counterexample at {} on seed {}; registered conditions were {}.",
                assumption_text(package, &cx["minimised"]["values"]),
                cx["seed"],
                assumption_text(package, &cx["registered"]["values"])
            ),
        );
        add(
            "replication",
            format!(
                "{} of {} fresh seeds violate the property at the counterexample.",
                cx["replication"]["violated"], cx["replication"]["n"]
            ),
        );
    }
    if let Some(n) = package["probes"].as_u64() {
        add("probes", format!("{n} simulations were run and logged."));
    }
    if let Some(m) = f["verdict"]["mechanism"].as_array() {
        for x in m {
            add(
                "mechanism",
                format!(
                    "Mechanism {}: {}.",
                    x[0].as_str().unwrap_or("?"),
                    x[1].as_str().unwrap_or("?")
                ),
            );
        }
    }
    if let Some(m) = f["verdict"]["mitigations"].as_array() {
        for x in m {
            add(
                "mitigation",
                format!(
                    "Mitigation {}: {}.",
                    x[0].as_str().unwrap_or("?"),
                    x[1].as_str().unwrap_or("?")
                ),
            );
        }
    }
    if let Some(g) = f["verdict"]["evidence_grade"].as_str() {
        add("grade", format!("Evidence grade: {g}."));
    }
    out
}

/// The reconstruction axis of the package, from the comparison reports found.
fn reconstruction_of(names: &[String], reports: &BTreeMap<String, Value>) -> Value {
    let mut per = Vec::new();
    let (mut identical, mut different) = (0usize, 0usize);
    for n in names {
        match reports.get(n) {
            Some(r) => {
                let ok = r["result"] == "identical";
                if ok {
                    identical += 1;
                } else {
                    different += 1;
                }
                per.push(json!({
                    "artifact": n,
                    "state": if ok { "identical" } else { "different" },
                    "built_from_source": r["source"]["current"],
                    "badge": format!(
                        "reconstructed by build {}",
                        short(r["source"]["current"].as_str().unwrap_or(""))
                    ),
                    "label": r["label"],
                    "files": r["files"],
                }));
            }
            None => per.push(json!({"artifact": n, "state": NOT_ATTEMPTED})),
        }
    }
    let attempted = identical + different;
    let state = if attempted == 0 {
        NOT_ATTEMPTED
    } else if different > 0 {
        "different"
    } else if identical == names.len() {
        "identical"
    } else {
        "partial"
    };
    let text = match state {
        NOT_ATTEMPTED => {
            "Reconstruction not attempted: no kept artifact was rewritten here.".to_string()
        }
        _ => format!(
            "Reconstruction {state}: {attempted} of {} kept artifacts were rewritten here, {identical} identical and {different} different.",
            names.len()
        ),
    };
    json!({
        "state": state,
        "text": text,
        "attempted": attempted,
        "identical": identical,
        "different": different,
        "artifacts": per,
    })
}

/// Reads a package directory and reports integrity, recomputation, identity and the statements
/// made, checked and not checked. Runs no simulation.
pub fn status(dir: &Path, opts: &Options) -> Result<Value, String> {
    let manifest_path = dir.join("manifest.json");
    let manifest_bytes = read_capped(&manifest_path, MAX_MANIFEST_BYTES)
        .map_err(|e| format!("not a package directory: {e}"))?;
    let listed: BTreeMap<String, String> =
        serde_json::from_slice(&manifest_bytes).map_err(|e| format!("manifest.json: {e}"))?;
    if listed.is_empty() || listed.len() > MAX_LISTED {
        return Err("manifest.json lists no files or too many".into());
    }
    for (rel, h) in &listed {
        if !safe_rel(rel) {
            return Err(format!("manifest.json names an unsafe path: {rel}"));
        }
        if !is_sha256(h) {
            return Err(format!("manifest.json: {rel} has no sha256"));
        }
    }
    let manifest_sha = sha256_hex(&manifest_bytes);
    let files = hash_listed(dir, &listed)?;
    let (integrity_state, integrity_text) = integrity_of(&files);

    // investigation.json is read only for what it states; it is trusted for nothing.
    let package = read_json(&dir.join("investigation.json")).unwrap_or(Value::Null);
    let package_ok = files.verdict.get("investigation.json") == Some(&Some(true));
    let claim_id = package["claim_id"]
        .as_str()
        .unwrap_or("unknown")
        .to_string();
    let package_id = format!("{claim_id}@sha256:{manifest_sha}");
    let recorded_source = package["source_sha256"].as_str().unwrap_or("").to_string();
    let current_source = match &opts.current_source {
        Some(s) => s.clone(),
        None => package["domain"]
            .as_str()
            .and_then(crate::domain::by_id)
            .map(|d| d.source_sha256())
            .unwrap_or_default(),
    };
    let same_source = !recorded_source.is_empty() && recorded_source == current_source;

    let names: Vec<String> = package["artifacts"]
        .as_object()
        .map(|m| m.keys().cloned().collect())
        .unwrap_or_default();
    let reports = opts
        .reconstruction
        .as_deref()
        .map(read_reconstructions)
        .unwrap_or_default();
    let reconstruction = reconstruction_of(&names, &reports);

    // Attestation: verification.json, written by the build that wrote the package.
    let attestation = match read_json(&dir.join("verification.json")) {
        Ok(v) if v["schema"] == "vv-investigation-verification.v1" => {
            let checks = v["checks"].as_array().cloned().unwrap_or_default();
            let failed: Vec<&str> = checks
                .iter()
                .filter(|c| c["pass"] != true)
                .filter_map(|c| c["id"].as_str())
                .collect();
            let src = source_of_check(&v);
            json!({
                "present": true,
                "bound": false,
                "bound_note": "verification.json is not listed in manifest.json, so nothing ties it to these bytes.",
                "status": ATTESTED_EARLIER_BUILD,
                "pass": v["pass"] == true,
                "checks": checks.len(),
                "failed": failed,
                "probes_recomputed": v["probes_recomputed"],
                "package_source": src.as_ref().map(|s| s.0.clone()),
                "built_from_source": src.as_ref().map(|s| s.1.clone()),
            })
        }
        _ => json!({"present": false, "bound": false, "status": NOT_ATTEMPTED}),
    };

    // A recomputation by this build, given as a report.
    let recomputed = opts
        .recomputed
        .as_deref()
        .and_then(|p| read_json(p).ok())
        .map(|v| {
            let report = if v["report"].is_object() {
                v["report"].clone()
            } else {
                v
            };
            let src = source_of_check(&report);
            let pass = report["pass"] == true;
            let by_this = src
                .as_ref()
                .is_some_and(|(p, b)| *p == current_source && *b == current_source);
            json!({
                "pass": pass,
                "package_source": src.as_ref().map(|s| s.0.clone()),
                "built_from_source": src.as_ref().map(|s| s.1.clone()),
                "by_this_build": by_this,
                "probes_recomputed": report["probes_recomputed"],
            })
        });

    // Recomputation, strongest claim first. Only a complete package can be recomputed here.
    let mut reasons: Vec<String> = Vec::new();
    if integrity_state != "complete" {
        reasons.push(format!(
            "{} of {} listed files are absent, so the package cannot be recomputed from its own bytes.",
            files.missing.len(),
            files.expected
        ));
    }
    if !same_source {
        reasons.push(format!(
            "The package was written by source {} and this build is source {}.",
            short(&recorded_source),
            short(&current_source)
        ));
    }
    let rec_pass_here = recomputed
        .as_ref()
        .is_some_and(|r| r["by_this_build"] == true && r["pass"] == true);
    let (state, text) = if rec_pass_here && integrity_state == "complete" {
        (
            RECOMPUTED_BY_THIS_BUILD,
            "Recomputed by this build: the engine reran every probe and every check passed."
                .to_string(),
        )
    } else if reconstruction["state"] == "identical" {
        (
            ARTIFACTS_RECONSTRUCTED,
            "Artifacts reconstructed: every kept artifact was rewritten from its derived case and matches the recorded hashes. This is not a recomputation of the findings.".to_string(),
        )
    } else if reconstruction["state"] == "different" {
        reasons.push("A reconstructed artifact differs from the recorded hashes.".into());
        (
            NOT_REPRODUCIBLE_UNDER_CURRENT_SOURCE,
            "Not reproducible under the current source: a reconstructed artifact differs from the recorded hashes.".to_string(),
        )
    } else if integrity_state != "complete" || !same_source {
        (
            NOT_REPRODUCIBLE_UNDER_CURRENT_SOURCE,
            "Not reproducible under the current source: this build cannot recompute the package from what is present.".to_string(),
        )
    } else if attestation["present"] == true && attestation["pass"] == true {
        (
            ATTESTED_BY_EARLIER_BUILD,
            "Attested by an earlier build: verification.json says the package was recomputed, but it is not bound to these files and this build has not repeated it.".to_string(),
        )
    } else {
        (
            NOT_ATTEMPTED,
            "Not recomputed: no recomputation has been attempted.".to_string(),
        )
    };

    // Withdrawn: the files contradict the manifest, or a recomputation failed on the same source.
    let mut withdrawn: Vec<String> = Vec::new();
    if integrity_state == "mismatch" {
        withdrawn.push("A file of the package differs from its recorded sha256.".into());
    }
    if let Some(r) = &recomputed
        && r["pass"] == false
        && r["by_this_build"] == true
        && same_source
    {
        withdrawn.push("Recomputation by this build failed on the same source.".into());
    }
    if attestation["pass"] == false
        && attestation["package_source"] == attestation["built_from_source"]
        && attestation["package_source"].as_str() == Some(recorded_source.as_str())
        && !recorded_source.is_empty()
    {
        withdrawn.push("The package's own verification failed on the same source.".into());
    }
    let standing = if withdrawn.is_empty() {
        "stated"
    } else {
        "withdrawn"
    };

    // Statements: made by the package, checked here, not checked.
    let mut checked: Vec<Value> = vec![json!({
        "id": "manifest",
        "text": format!(
            "{} of {} files listed in manifest.json are present here; {} match their sha256, {} differ.",
            files.present, files.expected, files.matching, files.mismatched.len()
        ),
    })];
    checked.push(json!({
        "id": "source_identity",
        "text": if recorded_source.is_empty() {
            "The package records no source identity.".to_string()
        } else if same_source {
            format!("Source identity: the package and this build are both {}.", short(&current_source))
        } else {
            format!(
                "Source identity: the package was written by {}; this build is {}. They differ.",
                short(&recorded_source),
                short(&current_source)
            )
        },
    }));
    if package_ok {
        checked.push(json!({
            "id": "statements",
            "text": "investigation.json matches its recorded sha256: the statements above are the ones the manifest recorded.",
        }));
    }
    if reconstruction["attempted"].as_u64().unwrap_or(0) > 0 {
        checked.push(json!({
            "id": "reconstruction",
            "text": format!(
                "{} of {} artifacts were reconstructed here; {} identical, {} different.",
                reconstruction["attempted"],
                names.len(),
                reconstruction["identical"],
                reconstruction["different"]
            ),
        }));
    }
    if let Some(r) = &recomputed {
        checked.push(json!({
            "id": "recomputation",
            "text": if r["by_this_build"] == true {
                format!("This build recomputed the package: {}.", if r["pass"] == true { "every check passed" } else { "a check failed" })
            } else {
                "A recomputation report was supplied, but it was not made by this build.".to_string()
            },
        }));
    }

    let probes_missing = files.verdict.get("probes.jsonl") != Some(&Some(true));
    let mut not_checked: Vec<Value> = vec![json!({
        "id": "probes",
        "text": if probes_missing {
            format!("The {} logged simulations: the probe log is absent, so none can be recomputed.", package["probes"])
        } else {
            format!("The {} logged simulations: this report recomputes nothing; run investigate-verify.", package["probes"])
        },
    })];
    let search_missing = files
        .missing
        .iter()
        .any(|m| m.starts_with("challenge/") || m.starts_with("rechallenge/"));
    not_checked.push(json!({
        "id": "search_logs",
        "text": if search_missing {
            "The challenge and re-challenge search logs: absent, so the searches cannot be replayed."
        } else {
            "The challenge and re-challenge search logs: not replayed by this report."
        },
    }));
    if let Some(n) = package["findings"]["counterexample"]["replication"]["n"].as_u64() {
        not_checked.push(json!({
            "id": "replication",
            "text": format!(
                "The replication on {n} fresh seeds: needs new simulations, which this report does not run."
            ),
        }));
    }
    let traces_missing: Vec<&String> = names
        .iter()
        .filter(|n| files.verdict.get(&format!("artifacts/{n}/trace.json")) != Some(&Some(true)))
        .collect();
    if !traces_missing.is_empty() {
        not_checked.push(json!({
            "id": "recorded_traces",
            "text": format!(
                "The recorded behaviour: the trace of {} of {} kept artifacts is absent.",
                traces_missing.len(),
                names.len()
            ),
        }));
    }
    not_checked.push(json!({
        "id": "human_review",
        "text": "No independent human review of this package is recorded.",
    }));
    if package["findings"]["verdict"]["evidence_grade"] == "exploratory" {
        not_checked.push(json!({
            "id": "grade",
            "text": "Evidence grade is exploratory: simulation on development seeds, not a confirmation and not a certification.",
        }));
    }

    // Artifacts, each addressable by one reference: package, name and trace hash.
    let artifacts: Vec<Value> = names
        .iter()
        .map(|n| {
            let a = &package["artifacts"][n.as_str()];
            let trace = a["files"]["trace.json"].as_str().unwrap_or("").to_string();
            let fl: Vec<Value> = a["files"]
                .as_object()
                .map(|m| {
                    m.iter()
                        .map(|(file, want)| {
                            let rel = format!("artifacts/{n}/{file}");
                            let v = files.verdict.get(&rel).copied().flatten();
                            let present = files.verdict.get(&rel).is_some_and(Option::is_some);
                            json!({"file": file, "expected_sha256": want, "present": present, "matches": v})
                        })
                        .collect()
                })
                .unwrap_or_default();
            let trace_state = match files.verdict.get(&format!("artifacts/{n}/trace.json")) {
                Some(Some(true)) => "present",
                Some(Some(false)) => "mismatch",
                _ => "absent",
            };
            let rec = reconstruction["artifacts"]
                .as_array()
                .and_then(|l| l.iter().find(|x| x["artifact"] == n.as_str()))
                .cloned()
                .unwrap_or(Value::Null);
            json!({
                "name": n,
                "ref": format!("{package_id}/{n}@{trace}"),
                "seed": a["seed"],
                "q": a["q"],
                "applied": a["applied"],
                "description": a["description"],
                "trace": trace_state,
                "trace_sha256": trace,
                "files": fl,
                "reconstruction": rec,
            })
        })
        .collect();

    let headline = format!(
        "{} {} {}",
        integrity_text,
        text,
        reconstruction["text"].as_str().unwrap_or("")
    );

    Ok(json!({
        "schema": SCHEMA,
        "executions": 0,
        "package": {
            "id": package_id,
            "claim_id": claim_id,
            "title": package["title"],
            "engine": package["engine"],
            "manifest_sha256": manifest_sha,
            "domain": package["domain"],
        },
        "headline": headline,
        "integrity": {
            "state": integrity_state,
            "text": integrity_text,
            "expected": files.expected,
            "present": files.present,
            "matching": files.matching,
            "missing": files.missing,
            "mismatched": files.mismatched,
            "unlisted": walk_unlisted(dir, &listed),
        },
        "recomputation": {
            "state": state,
            "text": text,
            "reasons": reasons,
            "attestation": attestation,
            "recomputed_here": recomputed,
            "reconstruction": reconstruction,
        },
        "source": {
            "recorded": recorded_source,
            "current": current_source,
            "same": same_source,
        },
        "standing": {
            "state": standing,
            "reasons": withdrawn,
            "text": if withdrawn.is_empty() {
                "Stated by the package; not withdrawn.".to_string()
            } else {
                format!("Withdrawn: {}", withdrawn.join(" "))
            },
        },
        "claims": {
            "stated_by_package": stated(&package),
            "checked_on_this_machine": checked,
            "not_checked": not_checked,
        },
        "artifacts": artifacts,
    }))
}

fn short(h: &str) -> String {
    if h.is_empty() {
        "unknown".into()
    } else {
        h.chars().take(8).collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const SRC_OLD: &str = "12b276cb182b62ee3ecda602fe5f82edec2f40163afddaa12513fdc54edcbc05";
    const SRC_NEW: &str = "295a45b26370e0390294b5a1cdbe975e7b8d0b77cbb7e07d4c2fae76a8612976";

    fn tmp(tag: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("vv-status-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    fn put(dir: &Path, rel: &str, bytes: &[u8]) {
        let p = dir.join(rel);
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(p, bytes).unwrap();
    }

    fn investigation(source: &str) -> Vec<u8> {
        serde_json::to_vec_pretty(&json!({
            "schema": "vv-investigation.v1", "engine": "vv-exec 0.12.0", "claim_id": "g3-onset",
            "title": "G3 under a late GNSS bias", "domain": "rocket-landing",
            "assumptions": [{"name": "onset_s", "unit": "s"}, {"name": "magnitude_m", "unit": "model"}],
            "source_sha256": source, "probes": 9149,
            "artifacts": {"counterexample": {"seed": 42879, "q": [1, 2], "applied": [],
                "description": "d", "files": {"case.json": sha256_hex(b"case"), "trace.json": sha256_hex(b"trace")}}},
            "findings": {
                "verdict": {"claim": "refuted", "mechanism": [["m1", "experimentally_supported"]],
                    "mitigations": [["t1", "effective_with_tradeoffs"]], "evidence_grade": "exploratory"},
                "counterexample": {"seed": 42879, "minimised": {"values": [0.02, 9.7]},
                    "registered": {"values": [0.0, 15.0]}, "replication": {"violated": 30, "n": 30}}
            }
        }))
        .unwrap()
    }

    /// A package of `n_missing` absent files behind the manifest: only investigation.json and
    /// verification.json exist, like the committed one.
    fn incomplete(tag: &str) -> PathBuf {
        let d = tmp(tag);
        let inv = investigation(SRC_OLD);
        put(&d, "investigation.json", &inv);
        let manifest = json!({
            "investigation.json": sha256_hex(&inv),
            "probes.jsonl": sha256_hex(b"probes"),
            "challenge/spec.json": sha256_hex(b"spec"),
            "artifacts/counterexample/case.json": sha256_hex(b"case"),
            "artifacts/counterexample/trace.json": sha256_hex(b"trace"),
        });
        put(
            &d,
            "manifest.json",
            &serde_json::to_vec_pretty(&manifest).unwrap(),
        );
        put(
            &d,
            "verification.json",
            &serde_json::to_vec_pretty(&json!({
                "schema": "vv-investigation-verification.v1", "pass": true, "probes_recomputed": 9149,
                "checks": [{"id": "source", "pass": true,
                    "detail": format!("package {SRC_OLD}, this build {SRC_OLD}")}]
            }))
            .unwrap(),
        );
        d
    }

    fn complete(tag: &str, source: &str) -> PathBuf {
        let d = tmp(tag);
        let inv = investigation(source);
        put(&d, "investigation.json", &inv);
        put(&d, "probes.jsonl", b"probes");
        put(&d, "challenge/spec.json", b"spec");
        put(&d, "artifacts/counterexample/case.json", b"case");
        put(&d, "artifacts/counterexample/trace.json", b"trace");
        let manifest = json!({
            "investigation.json": sha256_hex(&inv),
            "probes.jsonl": sha256_hex(b"probes"),
            "challenge/spec.json": sha256_hex(b"spec"),
            "artifacts/counterexample/case.json": sha256_hex(b"case"),
            "artifacts/counterexample/trace.json": sha256_hex(b"trace"),
        });
        put(
            &d,
            "manifest.json",
            &serde_json::to_vec_pretty(&manifest).unwrap(),
        );
        d
    }

    fn opts(src: &str) -> Options {
        Options {
            current_source: Some(src.into()),
            ..Options::default()
        }
    }

    #[test]
    fn a_package_with_files_missing_is_incomplete_and_never_withdrawn() {
        let d = incomplete("inc");
        let s = status(&d, &opts(SRC_NEW)).unwrap();
        assert_eq!(s["executions"], 0);
        assert_eq!(s["integrity"]["state"], "incomplete");
        assert_eq!(s["integrity"]["present"], 1);
        assert_eq!(s["integrity"]["expected"], 5);
        assert_eq!(
            s["recomputation"]["state"],
            NOT_REPRODUCIBLE_UNDER_CURRENT_SOURCE
        );
        assert_eq!(s["recomputation"]["reconstruction"]["state"], NOT_ATTEMPTED);
        assert_eq!(s["standing"]["state"], "stated");
        assert_eq!(s["source"]["same"], false);
        // verification.json is reported as an unbound attestation, not as a check made here.
        assert_eq!(s["recomputation"]["attestation"]["bound"], false);
        assert_eq!(
            s["recomputation"]["attestation"]["status"],
            ATTESTED_EARLIER_BUILD
        );
        assert_eq!(s["integrity"]["unlisted"], json!(["verification.json"]));
        let ids: Vec<&str> = s["claims"]["not_checked"]
            .as_array()
            .unwrap()
            .iter()
            .map(|x| x["id"].as_str().unwrap())
            .collect();
        for want in [
            "probes",
            "search_logs",
            "replication",
            "recorded_traces",
            "human_review",
            "grade",
        ] {
            assert!(ids.contains(&want), "{want} missing from {ids:?}");
        }
        assert!(
            s["artifacts"][0]["ref"]
                .as_str()
                .unwrap()
                .contains("g3-onset@sha256:")
        );
        assert!(
            s["artifacts"][0]["ref"]
                .as_str()
                .unwrap()
                .ends_with(&format!("/counterexample@{}", sha256_hex(b"trace")))
        );
        assert_eq!(s["artifacts"][0]["trace"], "absent");
    }

    #[test]
    fn a_complete_package_is_attested_not_recomputed_and_not_withdrawn() {
        let d = complete("cmp", SRC_NEW);
        let s = status(&d, &opts(SRC_NEW)).unwrap();
        assert_eq!(s["integrity"]["state"], "complete");
        assert_eq!(s["recomputation"]["state"], NOT_ATTEMPTED);
        assert_eq!(s["standing"]["state"], "stated");
        assert_eq!(s["artifacts"][0]["trace"], "present");
    }

    #[test]
    fn a_flipped_byte_is_a_mismatch_and_withdraws() {
        let d = complete("flip", SRC_NEW);
        let p = d.join("probes.jsonl");
        let mut b = fs::read(&p).unwrap();
        b[0] ^= 1;
        fs::write(&p, b).unwrap();
        let s = status(&d, &opts(SRC_NEW)).unwrap();
        assert_eq!(s["integrity"]["state"], "mismatch");
        assert_eq!(s["integrity"]["mismatched"][0]["path"], "probes.jsonl");
        assert_eq!(s["standing"]["state"], "withdrawn");
    }

    #[test]
    fn a_recomputation_by_this_build_is_the_only_way_to_that_state() {
        let d = complete("rec", SRC_NEW);
        let report = d
            .join("..")
            .join(format!("vv-status-rec-report-{}.json", std::process::id()));
        fs::write(
            &report,
            serde_json::to_vec(&json!({"report": {
                "pass": true, "probes_recomputed": 9149,
                "checks": [{"id": "source", "pass": true, "detail": format!("package {SRC_NEW}, this build {SRC_NEW}")}]
            }}))
            .unwrap(),
        )
        .unwrap();
        let mut o = opts(SRC_NEW);
        o.recomputed = Some(report.clone());
        let s = status(&d, &o).unwrap();
        assert_eq!(s["recomputation"]["state"], RECOMPUTED_BY_THIS_BUILD);
        // The same report read by a build with another source proves nothing for it.
        let mut o3 = opts("e".repeat(64).as_str());
        o3.recomputed = Some(report.clone());
        let s3 = status(&d, &o3).unwrap();
        assert_ne!(s3["recomputation"]["state"], RECOMPUTED_BY_THIS_BUILD);
        let _ = fs::remove_file(report);
    }

    #[test]
    fn a_failed_recomputation_on_the_same_source_withdraws_but_another_source_does_not() {
        let d = complete("fail", SRC_NEW);
        let report = d
            .join("..")
            .join(format!("vv-status-fail-report-{}.json", std::process::id()));
        let write = |src: &str| {
            fs::write(
                &report,
                serde_json::to_vec(&json!({
                    "pass": false,
                    "checks": [{"id": "source", "pass": true, "detail": format!("package {src}, this build {src}")}]
                }))
                .unwrap(),
            )
            .unwrap();
        };
        write(SRC_NEW);
        let mut o = opts(SRC_NEW);
        o.recomputed = Some(report.clone());
        assert_eq!(status(&d, &o).unwrap()["standing"]["state"], "withdrawn");
        // A package of another source that fails under this build is not withdrawn.
        let d2 = complete("fail2", SRC_OLD);
        let mut o2 = opts(SRC_NEW);
        o2.recomputed = Some(report.clone());
        let s = status(&d2, &o2).unwrap();
        assert_eq!(s["standing"]["state"], "stated");
        assert_eq!(
            s["recomputation"]["state"],
            NOT_REPRODUCIBLE_UNDER_CURRENT_SOURCE
        );
        let _ = fs::remove_file(report);
    }

    #[test]
    fn reconstruction_reports_set_the_artifacts_reconstructed_state() {
        let d = complete("rc", SRC_OLD);
        let recon = tmp("rc-out");
        put(
            &recon,
            "counterexample/comparison.json",
            &serde_json::to_vec(&json!({
                "schema": crate::reconstruct::COMPARISON_SCHEMA, "artifact": "counterexample",
                "result": "identical", "source": {"current": SRC_NEW}
            }))
            .unwrap(),
        );
        let mut o = opts(SRC_NEW);
        o.reconstruction = Some(recon.clone());
        let s = status(&d, &o).unwrap();
        assert_eq!(s["recomputation"]["state"], ARTIFACTS_RECONSTRUCTED);
        assert_eq!(s["standing"]["state"], "stated");
        // A different artifact is not withdrawal; the cause stays open.
        put(
            &recon,
            "counterexample/comparison.json",
            &serde_json::to_vec(&json!({
                "schema": crate::reconstruct::COMPARISON_SCHEMA, "artifact": "counterexample",
                "result": "different", "source": {"current": SRC_NEW}
            }))
            .unwrap(),
        );
        let s = status(&d, &o).unwrap();
        assert_eq!(
            s["recomputation"]["state"],
            NOT_REPRODUCIBLE_UNDER_CURRENT_SOURCE
        );
        assert_eq!(s["standing"]["state"], "stated");
    }

    #[test]
    fn an_unsafe_manifest_path_is_refused() {
        let d = tmp("unsafe");
        put(
            &d,
            "manifest.json",
            br#"{"../x": "0000000000000000000000000000000000000000000000000000000000000000"}"#,
        );
        assert!(
            status(&d, &opts(SRC_NEW))
                .unwrap_err()
                .contains("unsafe path")
        );
    }

    #[test]
    fn the_output_is_stable() {
        let d = incomplete("stable");
        let a = serde_json::to_string_pretty(&status(&d, &opts(SRC_NEW)).unwrap()).unwrap();
        let b = serde_json::to_string_pretty(&status(&d, &opts(SRC_NEW)).unwrap()).unwrap();
        assert_eq!(a, b);
    }

    #[test]
    fn the_source_check_detail_is_read() {
        let v = json!({"checks": [{"id": "source", "detail": format!("package {SRC_OLD}, this build {SRC_NEW}")}]});
        assert_eq!(source_of_check(&v), Some((SRC_OLD.into(), SRC_NEW.into())));
        assert_eq!(source_of_check(&json!({"checks": []})), None);
    }
}
