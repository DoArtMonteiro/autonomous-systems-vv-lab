//! Saving a scenario while this build may not run: the manifest and the catalogue judge the
//! request, the host is not called, and what was saved still cannot be run.

mod common;

use std::fs;

use common::{install, temp};
use vv_platform::{Platform, PlatformError, REQUEST_SCHEMA, RunRequest};

const MANIFEST: &str = include_str!("../../domain-reference/domain.json");

fn request(seed: u64) -> RunRequest {
    RunRequest {
        schema: REQUEST_SCHEMA.into(),
        domain: "reference-oscillator".into(),
        scenario: "hold-zero".into(),
        controller: "pd".into(),
        seed,
        faults: vec![],
        parameters: Default::default(),
    }
}

#[test]
fn a_scenario_is_saved_without_the_host_and_still_cannot_be_run() {
    let root = temp("save");
    let domains = root.join("domains");
    let exe = install(
        &domains,
        "reference-oscillator",
        "vv-domain-reference",
        MANIFEST,
    );
    let (p, _) = Platform::start(&[domains], &root.join("library"), "test").unwrap();
    // With the executable gone, any call to the host would fail.
    fs::remove_file(exe).unwrap();

    let saved = p
        .save_scenario("kept", "note", vec![request(899), request(1000)])
        .unwrap();
    assert_eq!(saved.schema, "vv-scenario.v1");
    // The requests are stored as they were given.
    assert_eq!(saved.requests, vec![request(899), request(1000)]);
    assert_eq!(p.library().list_scenarios(), vec![saved.clone()]);

    for stored in &saved.requests {
        assert!(matches!(
            p.run(stored),
            Err(PlatformError::Invalid(m)) if m.starts_with("execution suspended")
        ));
        assert!(matches!(
            p.validate(stored),
            Err(PlatformError::Protected(_))
        ));
    }
    assert!(p.compare(&saved.requests).is_err());
    assert!(p.library().list_runs().is_empty());
}

#[test]
fn a_protected_out_of_range_or_invalid_request_saves_nothing() {
    let root = temp("save-refused");
    let domains = root.join("domains");
    install(
        &domains,
        "reference-oscillator",
        "vv-domain-reference",
        MANIFEST,
    );
    let (p, _) = Platform::start(&[domains], &root.join("library"), "test").unwrap();

    for seed in [900, 950, 999, 2_000_000] {
        // One refused request among accepted ones refuses the whole scenario.
        let refused = p.save_scenario("no", "", vec![request(1), request(seed)]);
        assert!(
            matches!(refused, Err(PlatformError::Protected(_))),
            "{seed}: {refused:?}"
        );
    }
    let mut r = request(1);
    r.parameters.insert("kp".into(), 1e9);
    assert!(matches!(
        p.save_scenario("no", "", vec![r]),
        Err(PlatformError::Invalid(m)) if m.contains("kp")
    ));
    let mut r = request(1);
    r.scenario = "absent".into();
    assert!(matches!(
        p.save_scenario("no", "", vec![r]),
        Err(PlatformError::Invalid(_))
    ));
    let mut r = request(1);
    r.domain = "absent".into();
    assert!(matches!(
        p.save_scenario("no", "", vec![r]),
        Err(PlatformError::NotFound(_))
    ));
    assert!(p.library().list_scenarios().is_empty());
}
