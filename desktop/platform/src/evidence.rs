//! Evidence packages. A package is a zip of one stored run: every file the host wrote, the
//! normalised request, a fresh replay report, a SHA-256 manifest and a README with the commands that
//! reproduce the run. Members are sorted and carry a fixed date, so the same run and the same replay
//! produce the same bytes. Library metadata (meta.json: notes, creation time) is not included.
//! A build that may not run makes no fresh replay: the report, the manifest, the README and the
//! file name all say [`NOT_RECOMPUTED`].

use std::io::{Cursor, Write};
use std::path::Path;

use serde::Serialize;
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, DateTime, ZipWriter};

use crate::canonical::{pretty_bytes, sha256_hex};
use crate::contract::{
    FileHash, META_FILE, NOT_RECOMPUTED, REPLAY_VERIFIED_EARLIER_BUILD, ReplayReport, RunRecord,
};
use crate::host_sdk::read_bounded;

pub const EVIDENCE_SCHEMA: &str = "vv-evidence.v1";

/// Every run the desktop application can make is a development demonstration: the platform and
/// the hosts refuse the protected evaluation and reserve seeds, so no package from this
/// application is a scientifically accepted outcome.
pub const EVIDENCE_CLASS: &str = "development_demonstration";
const MAX_PACKAGE_BYTES: u64 = 96 * 1024 * 1024;

/// File name of an evidence package: `<run id>-evidence.zip`, with `-REJECTED` when the replay
/// rejected the run, `-EARLIER-BUILD` when it was verified only against its own record and
/// `-NOT-RECOMPUTED` when nothing was recomputed. The default export and the save dialog both use
/// it.
pub fn file_name(run_id: &str, replay_status: &str) -> String {
    let suffix = match replay_status {
        "rejected" => "-REJECTED",
        REPLAY_VERIFIED_EARLIER_BUILD => "-EARLIER-BUILD",
        NOT_RECOMPUTED => "-NOT-RECOMPUTED",
        _ => "",
    };
    format!("{run_id}-evidence{suffix}.zip")
}

#[cfg(test)]
mod name_tests {
    use super::*;

    fn record(status: &str, class: Option<&str>, rows: &[(&str, &str)]) -> RunRecord {
        let rows_json: Vec<serde_json::Value> = rows
            .iter()
            .map(|(cat, st)| {
                serde_json::json!({"id": "S1", "label": "Rule", "category": cat, "status": st,
                    "expected": "x", "observed": "y", "t": null, "explanation": ""})
            })
            .collect();
        serde_json::from_value(serde_json::json!({
            "schema": "vv-run.v1",
            "domain": {"id": "d", "version": "1", "contract": "c"},
            "request": {"schema": "vv-run-request.v1", "domain": "d", "scenario": "s", "controller": "c",
                "seed": 5, "faults": [{"kind": "gps_dropout", "magnitude": null, "start": 1.0, "end": 2.0}],
                "parameters": {"gps_noise_mm": 1.0}},
            "provenance": {"source_sha256": "0", "simulator": "sim", "artifacts": [], "reproduce": []},
            "model_validity": "v",
            "outcome": {"code": "x", "label": "X", "status": "success", "explanation": ""},
            "safety": {"status": status, "class": class, "explanation": ""},
            "timebases": {}, "channels": [], "events": [],
            "requirements": rows_json, "metrics": [], "scene": null, "notes": []
        }))
        .expect("a record the contract accepts")
    }

    #[test]
    fn the_safety_phrase_counts_rules_and_never_writes_a_bare_status() {
        let ok = record(
            "safe",
            None,
            &[("invariant", "pass"), ("invariant", "pass")],
        );
        assert_eq!(
            safety_phrase(&ok),
            "no safety rule broken (2 checked), judged on the true state"
        );
        let bad = record(
            "unsafe",
            None,
            &[
                ("invariant", "fail"),
                ("invariant", "pass"),
                ("requirement", "fail"),
            ],
        );
        assert_eq!(safety_phrase(&bad), "1 of 2 safety rules broken");
        let none = record("unsafe", None, &[("requirement", "fail")]);
        assert_eq!(safety_phrase(&none), "a safety rule was broken");
        let part = record(
            "safe",
            None,
            &[("invariant", "pass"), ("invariant", "not_evaluated")],
        );
        assert!(safety_phrase(&part).contains("1 of 2 checked; 1 not evaluated"));
        let all_unknown = record("safe", None, &[("invariant", "not_evaluated")]);
        assert_eq!(safety_phrase(&all_unknown), "safety rules not evaluated");
        let classed = record("safe", Some("not_evaluated"), &[("invariant", "pass")]);
        assert_eq!(safety_phrase(&classed), "safety rules not evaluated");
        let broken_wins = record("safe", Some("not_evaluated"), &[("invariant", "fail")]);
        assert_eq!(safety_phrase(&broken_wins), "1 of 1 safety rules broken");
    }

    #[test]
    fn the_request_line_lists_parameters_and_faults() {
        let line = request_line(&record("safe", None, &[]));
        assert!(line.contains("gps_noise_mm = 1"));
        assert!(line.contains("gps_dropout from 1 to 2"));
        assert!(line.contains("seed 5"));
    }

    #[test]
    fn a_package_that_was_not_recomputed_says_so_in_every_text_and_claims_no_verdict() {
        let dir = std::env::temp_dir().join(format!("vv-evidence-stored-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("record.json"), b"{}").unwrap();
        let report = ReplayReport {
            schema: crate::contract::REPLAY_SCHEMA.into(),
            status: NOT_RECOMPUTED.into(),
            checks: Vec::new(),
        };
        let bytes = package(&dir, "abc", &record("safe", None, &[]), &report, "test").unwrap();
        std::fs::remove_dir_all(&dir).unwrap();
        let mut zip = zip::ZipArchive::new(Cursor::new(bytes)).unwrap();
        let mut text = |name: &str| {
            let mut out = String::new();
            std::io::Read::read_to_string(
                &mut zip.by_name(&format!("abc/{name}")).unwrap(),
                &mut out,
            )
            .unwrap();
            out
        };
        let manifest: serde_json::Value = serde_json::from_str(&text("MANIFEST.json")).unwrap();
        assert_eq!(manifest["replay_status"], NOT_RECOMPUTED);
        let replay: serde_json::Value = serde_json::from_str(&text("replay.json")).unwrap();
        assert_eq!(replay["status"], NOT_RECOMPUTED);
        let readme = text("README.md");
        for said in [
            "# Evidence package abc (not-recomputed)",
            "Stored outcome, not recomputed: X (success)",
            "Status: not-recomputed. The results were not recomputed and this is not a verification.",
            "what the stored files say now",
            "compare only part of it: the domain id, the request",
            "a file changed together with its recorded hash",
        ] {
            assert!(readme.contains(said), "{said}\n{readme}");
        }
        for never in ["verified", "rejected", "Fresh replay", "byte for byte"] {
            assert!(!readme.contains(never), "{never}\n{readme}");
        }
    }

    #[test]
    fn the_name_carries_the_replay_status() {
        assert_eq!(file_name("abc", "verified"), "abc-evidence.zip");
        assert_eq!(file_name("abc", "rejected"), "abc-evidence-REJECTED.zip");
        assert_eq!(
            file_name("abc", REPLAY_VERIFIED_EARLIER_BUILD),
            "abc-evidence-EARLIER-BUILD.zip"
        );
        assert_eq!(
            file_name("abc", NOT_RECOMPUTED),
            "abc-evidence-NOT-RECOMPUTED.zip"
        );
    }
}

#[derive(Serialize)]
struct Manifest<'a> {
    schema: &'static str,
    run_id: &'a str,
    domain: &'a str,
    domain_version: &'a str,
    platform_version: &'a str,
    evidence_class: &'static str,
    replay_status: &'a str,
    files: Vec<FileHash>,
}

/// The safety verdict in the words every surface uses (the Studio's `safetyWording` in
/// `ui/js/requirements.js` and the Cinematic View's panel say the same): how many safety rules were
/// checked and how many broke, never the bare status. Only evaluated rules are counted.
pub(crate) fn safety_phrase(record: &RunRecord) -> String {
    let rules: Vec<_> = record
        .requirements
        .iter()
        .filter(|q| q.category == "invariant")
        .collect();
    let judged: Vec<_> = rules
        .iter()
        .filter(|q| q.status != "not_evaluated")
        .collect();
    let broken = judged.iter().filter(|q| q.status == "fail").count();
    let not_evaluated = rules.len() - judged.len();
    if record.safety.status == "unsafe" || broken > 0 {
        return if broken > 0 {
            format!("{broken} of {} safety rules broken", judged.len())
        } else {
            "a safety rule was broken".to_string()
        };
    }
    let unjudged = (record.safety.status == "safe"
        && record.safety.class.as_deref() == Some("not_evaluated"))
        || (!rules.is_empty() && judged.is_empty());
    if unjudged {
        return "safety rules not evaluated".to_string();
    }
    if rules.is_empty() {
        return "no safety rule broken".to_string();
    }
    if not_evaluated > 0 {
        format!(
            "no safety rule broken ({} of {} checked; {not_evaluated} not evaluated), judged on the true state",
            judged.len(),
            rules.len()
        )
    } else {
        format!(
            "no safety rule broken ({} checked), judged on the true state",
            judged.len()
        )
    }
}

/// The request line: scenario, controller, seed, every parameter the request carries and every
/// fault, as recorded in request.json (the platform does not know the catalog defaults here).
fn request_line(record: &RunRecord) -> String {
    let r = &record.request;
    let params = if r.parameters.is_empty() {
        "no parameter set".to_string()
    } else {
        r.parameters
            .iter()
            .map(|(k, v)| format!("{k} = {v}"))
            .collect::<Vec<_>>()
            .join(", ")
    };
    let faults = if r.faults.is_empty() {
        "no fault".to_string()
    } else {
        r.faults
            .iter()
            .map(|f| match f.magnitude {
                Some(m) => format!("{} {m} from {} to {}", f.kind, f.start, f.end),
                None => format!("{} from {} to {}", f.kind, f.start, f.end),
            })
            .collect::<Vec<_>>()
            .join("; ")
    };
    format!(
        "scenario {}, controller {}, seed {}; parameters: {params}; faults: {faults}",
        r.scenario, r.controller, r.seed
    )
}

fn readme(run_id: &str, record: &RunRecord, replay: &ReplayReport) -> String {
    let stored_only = replay.status == NOT_RECOMPUTED;
    let (title, outcome, made) = if stored_only {
        (
            " (not-recomputed)",
            "Stored outcome, not recomputed",
            format!(
                "Status: {NOT_RECOMPUTED}. The results were not recomputed and this is not a verification. The outcome, the safety rules and every value in this package are what the stored files say now; nothing shows that they are what the run produced"
            ),
        )
    } else {
        (
            "",
            "Outcome",
            format!("Fresh replay when this package was made: {}", replay.status),
        )
    };
    let mut text = format!(
        "# Evidence package {run_id}{title}\n\nEvidence class: development demonstration. Not a scientifically accepted outcome: this application refuses the protected evaluation and reserve seeds.\n\nDomain: {} {} (contract {})\n\nRequest: {}.\n\n{outcome}: {} ({}). Safety rules: {}.\n\n{made}.\n\nModel validity: {}\n\n## Reproduce\n\nFrom a checkout of the repository at the commit that produced the simulator (source SHA-256 {}):\n\n",
        record.domain.id,
        record.domain.version,
        record.domain.contract,
        request_line(record),
        record.outcome.label,
        record.outcome.status,
        safety_phrase(record),
        record.model_validity,
        record.provenance.source_sha256,
    );
    for line in &record.provenance.reproduce {
        text.push_str("    ");
        text.push_str(line);
        text.push('\n');
    }
    if stored_only {
        text.push_str("\nNothing was run again to make this package, and this build cannot run these commands. Only these checks were made, on the stored files (replay.json lists them): request.json equals the request in record.json; both name the same domain; the seed is inside the domain's range and outside its protected ranges; the library summary equals the record; the run id is the identity of the request and the host build the library names; and the files listed in record.json have the recorded hashes, with none added. No hash of record.json itself is recorded, and these checks compare only part of it: the domain id, the request, the recorded file hashes and the fields of the library summary (outcome, safety status and class, and which requirements failed). A change to anything else in it is not detected. Edits made consistently in several files are not detected either, such as an outcome changed in both record.json and the library summary, or a file changed together with its recorded hash.\n");
    } else if replay.status == REPLAY_VERIFIED_EARLIER_BUILD {
        text.push_str("\nThis run was recorded by an earlier build of the domain host, so it was not compared byte for byte. It was recomputed with the current defaults and agrees with the stored record on the outcome, the safety status, the status and instant of each requirement (in both directions), the stored timebases, channels, events and metrics, and the verdict flags of the native verification.json. Texts, the scene, anything only the current build writes and the native simulator replay were not compared. replay.json lists each check and what was not compared.\n");
    } else {
        text.push_str("\nThe desktop application replays a stored run by recomputing it from request.json and comparing every file byte for byte; replay.json lists each check.\n");
    }
    text.push_str("\n## Notes\n\n");
    for note in &record.notes {
        text.push_str("- ");
        text.push_str(note);
        text.push('\n');
    }
    text
}

pub fn package(
    run_dir: &Path,
    run_id: &str,
    record: &RunRecord,
    replay: &ReplayReport,
    platform_version: &str,
) -> Result<Vec<u8>, String> {
    let mut files: Vec<(String, Vec<u8>)> = Vec::new();
    let mut names = Vec::new();
    collect(run_dir, run_dir, &mut names)?;
    names.sort();
    for name in names {
        if name == META_FILE {
            continue;
        }
        let bytes = read_bounded(&run_dir.join(&name), MAX_PACKAGE_BYTES)?;
        files.push((name, bytes));
    }
    files.push(("replay.json".into(), pretty_bytes(replay)));
    files.push((
        "README.md".into(),
        readme(run_id, record, replay).into_bytes(),
    ));
    files.sort_by(|a, b| a.0.cmp(&b.0));
    let manifest = Manifest {
        schema: EVIDENCE_SCHEMA,
        run_id,
        domain: &record.domain.id,
        domain_version: &record.domain.version,
        platform_version,
        evidence_class: EVIDENCE_CLASS,
        replay_status: &replay.status,
        files: files
            .iter()
            .map(|(path, bytes)| FileHash {
                path: path.clone(),
                sha256: sha256_hex(bytes),
                bytes: bytes.len() as u64,
            })
            .collect(),
    };
    files.push(("MANIFEST.json".into(), pretty_bytes(&manifest)));
    let total: u64 = files.iter().map(|(_, b)| b.len() as u64).sum();
    if total > MAX_PACKAGE_BYTES {
        return Err(format!(
            "the package would exceed {MAX_PACKAGE_BYTES} bytes"
        ));
    }
    let options = SimpleFileOptions::default()
        .compression_method(CompressionMethod::Deflated)
        .last_modified_time(DateTime::default())
        .unix_permissions(0o644);
    let mut zip = ZipWriter::new(Cursor::new(Vec::new()));
    for (name, bytes) in files {
        zip.start_file(format!("{run_id}/{name}"), options)
            .map_err(|e| e.to_string())?;
        zip.write_all(&bytes).map_err(|e| e.to_string())?;
    }
    Ok(zip.finish().map_err(|e| e.to_string())?.into_inner())
}

fn collect(root: &Path, dir: &Path, out: &mut Vec<String>) -> Result<(), String> {
    for entry in std::fs::read_dir(dir).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        let kind = entry.file_type().map_err(|e| e.to_string())?;
        let path = entry.path();
        if kind.is_symlink() {
            return Err("a run directory must not contain links".into());
        }
        if kind.is_dir() {
            collect(root, &path, out)?;
        } else {
            let rel = path.strip_prefix(root).map_err(|e| e.to_string())?;
            out.push(
                rel.components()
                    .map(|c| c.as_os_str().to_string_lossy().into_owned())
                    .collect::<Vec<_>>()
                    .join("/"),
            );
        }
    }
    Ok(())
}
