//! Exporting a stored run while this build may not run: the stored files are checked without the
//! host, the package says it was not recomputed, and any failed check refuses it. The stored run is
//! the fixture that the 0.15.0 host wrote, so nothing is simulated here.

mod common;

use std::fs;
use std::path::{Path, PathBuf};

use common::{install, temp};
use vv_platform::canonical::{canonical_bytes, pretty_bytes, sha256_hex};
use vv_platform::library::{META_SCHEMA, RunMeta, summary_of};
use vv_platform::{Platform, PlatformError, RunRecord};

const HOST_BUILD: &str = "0000000000000000000000000000000000000000000000000000000000000000";

/// A platform with the rocket manifest installed and, in its library, the fixture run. The host
/// executable is removed after start-up, so no check can call it.
fn stored() -> (Platform, String) {
    let root = temp("export");
    let exe = install(
        &root.join("domains"),
        "rocket-landing",
        "vv-domain-rocket",
        include_str!("../../domain-rocket/domain.json"),
    );
    let (p, _) = Platform::start(&[root.join("domains")], &root.join("library"), "test").unwrap();
    fs::remove_file(&exe).unwrap();

    let staging = p.library().staging().unwrap();
    let fixture = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../domain-rocket/tests/fixtures/stored-by-0.15.0");
    for entry in fs::read_dir(fixture).unwrap() {
        let entry = entry.unwrap();
        fs::copy(entry.path(), staging.join(entry.file_name())).unwrap();
    }
    let record: RunRecord =
        serde_json::from_slice(&fs::read(staging.join("record.json")).unwrap()).unwrap();
    fs::write(staging.join("request.json"), pretty_bytes(&record.request)).unwrap();
    let meta = meta_of(&record);
    p.library().publish(&staging, &meta).unwrap();
    (p, meta.run_id)
}

fn meta_of(record: &RunRecord) -> RunMeta {
    let identity = serde_json::json!({
        "domain": record.request.domain,
        "host_sha256": HOST_BUILD,
        "request": record.request,
    });
    RunMeta {
        schema: META_SCHEMA.into(),
        run_id: sha256_hex(&canonical_bytes(&identity))[..16].to_owned(),
        created_utc: "2026-11-04T10:00:00Z".into(),
        host_sha256: HOST_BUILD.into(),
        label: String::new(),
        notes: String::new(),
        tags: Vec::new(),
        summary: summary_of(record),
    }
}

fn replace_once(path: &Path, from: &str, to: &str) {
    let text = fs::read_to_string(path).unwrap();
    assert!(text.contains(from), "{from} not in {}", path.display());
    fs::write(path, text.replacen(from, to, 1)).unwrap();
}

/// The export must be refused for `reason`, before a destination is asked for.
fn refused(p: &Platform, id: &str, reason: &str) {
    let result = p.export_evidence_with(id, |name| panic!("asked where to write {name}"));
    let Err(PlatformError::Invalid(message)) = result else {
        panic!("{reason}: {result:?}");
    };
    assert!(
        message.starts_with("nothing was exported") && message.contains(reason),
        "{reason}: {message}"
    );
    assert_eq!(fs::read_dir(p.library().exports_dir()).unwrap().count(), 0);
}

#[test]
fn a_stored_run_is_exported_as_not_recomputed_and_nothing_else_is_computed() {
    let (p, id) = stored();
    let name = format!("{id}-evidence-NOT-RECOMPUTED.zip");
    let mut offered = String::new();
    assert_eq!(
        p.export_evidence_with(&id, |n| {
            offered = n.into();
            None
        })
        .unwrap(),
        None
    );
    assert_eq!(offered, name);
    let path = p.export_evidence(&id, None).unwrap();
    assert_eq!(path.file_name().unwrap().to_str(), Some(name.as_str()));
    let again = path.with_file_name("again.zip");
    p.export_evidence(&id, Some(again.clone())).unwrap();
    assert_eq!(fs::read(path).unwrap(), fs::read(again).unwrap());
    // Recomputing stays refused.
    assert!(matches!(
        p.replay(&id),
        Err(PlatformError::Invalid(m)) if m.starts_with("execution suspended")
    ));
}

#[test]
fn a_changed_added_or_missing_file_refuses_the_export() {
    let artifacts = "stored artifacts match the hashes in record.json";
    let request = "request.json equals the request inside record.json";
    let summary = "meta.json summary equals the summary of record.json";
    let identity = "the run id is the identity of the stored request and host build";
    type Tamper = Box<dyn Fn(&Path)>;
    let cases: Vec<(&str, Tamper)> = vec![
        (
            artifacts,
            Box::new(|d: &Path| {
                let mut bytes = fs::read(d.join("trace.json")).unwrap();
                bytes.push(b' ');
                fs::write(d.join("trace.json"), bytes).unwrap();
            }),
        ),
        (
            artifacts,
            Box::new(|d: &Path| fs::write(d.join("extra.json"), b"{}").unwrap()),
        ),
        (
            artifacts,
            Box::new(|d: &Path| fs::remove_file(d.join("verification.json")).unwrap()),
        ),
        (
            request,
            Box::new(|d: &Path| replace_once(&d.join("request.json"), "\"seed\": ", "\"seed\": 1")),
        ),
        (
            request,
            Box::new(|d: &Path| fs::remove_file(d.join("request.json")).unwrap()),
        ),
        (
            summary,
            Box::new(|d: &Path| {
                replace_once(
                    &d.join("meta.json"),
                    "\"outcome_code\": \"hard_landing\"",
                    "\"outcome_code\": \"landed\"",
                )
            }),
        ),
        (
            summary,
            Box::new(|d: &Path| fs::write(d.join("meta.json"), b"not json").unwrap()),
        ),
        (
            identity,
            Box::new(|d: &Path| replace_once(&d.join("meta.json"), HOST_BUILD, &"1".repeat(64))),
        ),
    ];
    for (reason, tamper) in cases {
        let (p, id) = stored();
        tamper(&p.library().run_dir(&id).unwrap());
        refused(&p, &id, reason);
    }
}

#[test]
fn a_record_that_names_another_domain_is_not_exported() {
    let (p, id) = stored();
    let dir = p.library().run_dir(&id).unwrap();
    let file = dir.join("record.json");
    let mut record: RunRecord = serde_json::from_slice(&fs::read(&file).unwrap()).unwrap();
    // The run id is still right: it comes from the request.
    record.request.domain = "ground-vehicle".into();
    let meta = meta_of(&record);
    fs::write(&file, pretty_bytes(&record)).unwrap();
    fs::write(dir.join("request.json"), pretty_bytes(&record.request)).unwrap();
    fs::write(dir.join("meta.json"), pretty_bytes(&meta)).unwrap();
    fs::rename(&dir, p.library().run_dir(&meta.run_id).unwrap()).unwrap();
    refused(
        &p,
        &meta.run_id,
        "the record names the domain of its request",
    );
}

#[test]
fn a_stored_run_with_a_protected_seed_is_not_exported() {
    let (p, id) = stored();
    let dir: PathBuf = p.library().run_dir(&id).unwrap();
    let mut record: RunRecord =
        serde_json::from_slice(&fs::read(dir.join("record.json")).unwrap()).unwrap();
    // Every file agrees with every other; only the domain's protected range stands in the way.
    record.request.seed = 3000;
    let meta = meta_of(&record);
    fs::write(dir.join("record.json"), pretty_bytes(&record)).unwrap();
    fs::write(dir.join("request.json"), pretty_bytes(&record.request)).unwrap();
    fs::write(dir.join("meta.json"), pretty_bytes(&meta)).unwrap();
    fs::rename(&dir, p.library().run_dir(&meta.run_id).unwrap()).unwrap();
    refused(&p, &meta.run_id, "seed 3000 is protected");
}
