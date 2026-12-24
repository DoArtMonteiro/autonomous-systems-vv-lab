//! `vv-exec plan <spec.json>` | `vv-exec run <spec.json> --output <dir> [--threads <n>]` |
//! `vv-exec equiv <dir> --cli <vv-rocket> [--sample <n>]` | `vv-exec report <dir>` |
//! `vv-exec verify <dir> [--threads <n>]` |
//! `vv-exec converge <case.json> [--levels <n>] [--tolerance-m <m>]` |
//! `vv-exec search <search.json> --output <dir> [--threads <n>]` | `vv-exec search-verify <dir>` |
//! `vv-exec claim <claim.json>` | `vv-exec investigate <claim.json> --output <dir> [--threads <n>]
//! [--progress]` | `vv-exec investigate-verify <dir> [--threads <n>] [--progress]`
//!
//! Every command that simulates (`run`, `equiv`, `verify`, `search`, `search-verify`, `investigate`,
//! `investigate-verify`, `land`) needs exactly one of `--budget-reservation <campaign>:<seq>`,
//! `--policy testing` or `--policy product` and fails closed without it (see `policy.rs`).
//!
//! Exit status: 0 done; 1 a gate or check failed; 3 usage or rejected input; 5 run interrupted
//! (resume with the same command). The first Ctrl+C stops `run` after the runs in flight, which
//! are logged; a second one ends the process at once.

use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::sync::atomic::{AtomicBool, Ordering};

use vv_exec::plan::{Plan, read_capped, sha256_hex};
use vv_exec::reservation::{self, Intent, ranges_of};
use vv_exec::sched::SystemProbe;
use vv_exec::spec::MAX_SPEC_BYTES;
use vv_exec::{
    converge, engine, equiv, investigate, investigation_status, policy, reconstruct, report,
};

const USAGE: &str = "usage: every command that simulates also takes --budget-reservation <campaign>:<seq> | --policy testing | --policy product; vv-exec plan <spec.json> | run <spec.json> --output <dir> [--threads <n>] | equiv <dir> --cli <vv-rocket> [--sample <n>] | report <dir> | verify <dir> [--threads <n>] | converge <case.json> [--levels <n>] [--tolerance-m <m>] | search <search.json> --output <dir> [--threads <n>] | search-check <search.json> | search-verify <dir> [--threads <n>] | claim <claim.json> | investigate <claim.json> --output <dir> [--threads <n>] [--progress] | investigate-verify <dir> [--threads <n>] [--progress] | investigate-compare <a.json> <b.json> | investigate-status <package-dir> [--reconstruction <dir>] [--recomputed <report.json>] | investigate-reconstruct <package-dir> --artifact <name> --out <dir> (--budget-reservation <id> | --derive-only) [--claim <file>] [--base-case <file>] | land <case.json> --seed <n> --output <dir>";

/// Set by the console interrupt handler; read by the workers of `run`.
static CANCEL: AtomicBool = AtomicBool::new(false);

/// Installs a Ctrl+C handler that sets `CANCEL`. The second interrupt is left to the default
/// handler, which ends the process.
#[cfg(windows)]
fn install_interrupt_handler() {
    unsafe extern "system" {
        fn SetConsoleCtrlHandler(
            handler: Option<unsafe extern "system" fn(u32) -> i32>,
            add: i32,
        ) -> i32;
    }
    unsafe extern "system" fn on_ctrl(kind: u32) -> i32 {
        // CTRL_C_EVENT = 0, CTRL_BREAK_EVENT = 1.
        if kind <= 1 && !CANCEL.swap(true, Ordering::SeqCst) {
            return 1;
        }
        0
    }
    // SAFETY: registers a handler that only touches an atomic; the function lives forever.
    unsafe {
        SetConsoleCtrlHandler(Some(on_ctrl), 1);
    }
}

#[cfg(unix)]
fn install_interrupt_handler() {
    const SIGINT: i32 = 2;
    const SIG_DFL: usize = 0;
    unsafe extern "C" {
        fn signal(sig: i32, handler: usize) -> usize;
    }
    extern "C" fn on_sigint(_: i32) {
        CANCEL.store(true, Ordering::SeqCst);
        // SAFETY: signal() is async-signal-safe; the next SIGINT gets the default action.
        unsafe {
            signal(SIGINT, SIG_DFL);
        }
    }
    // SAFETY: the handler only stores to an atomic and resets the disposition.
    unsafe {
        signal(SIGINT, on_sigint as extern "C" fn(i32) as usize);
    }
}

#[cfg(not(any(windows, unix)))]
fn install_interrupt_handler() {}

fn json<T: serde::Serialize>(v: &T) -> String {
    serde_json::to_string_pretty(v).expect("serialisable")
}

fn plan_from_spec(spec: &Path) -> Result<Plan, String> {
    let bytes = read_capped(spec, MAX_SPEC_BYTES)?;
    let dir = spec.parent().unwrap_or(Path::new("."));
    Plan::build(&bytes, dir)
}

struct PlanInputs {
    experiment: vv_exec::spec::Experiment,
    spec: Vec<u8>,
    base: Vec<u8>,
}

impl PlanInputs {
    fn read(path: &Path, stored_base: Option<&Path>) -> Result<Self, String> {
        let spec = read_capped(path, MAX_SPEC_BYTES)?;
        let experiment = vv_exec::spec::Experiment::parse(&spec)?;
        let declared = path
            .parent()
            .unwrap_or(Path::new("."))
            .join(&experiment.base_case);
        let base = read_capped(stored_base.unwrap_or(&declared), 256 * 1024)?;
        Ok(Self {
            experiment,
            spec,
            base,
        })
    }

    fn intent(&self, command: &'static str, runs: u64) -> Intent {
        use vv_exec::seeds::SeedSpec;
        let seeds = match &self.experiment.seeds {
            Some(SeedSpec::List { values }) => ranges_of(values.iter().copied()),
            Some(SeedSpec::Range { first, count }) => vec![(*first, *first + (*count - 1))],
            Some(SeedSpec::Derived { low, high, .. }) => vec![(*low, *high)],
            None => vec![(0, 0)],
        };
        Intent {
            command,
            plan_sha256: pair_sha(&self.spec, &self.base),
            seeds,
            runs,
            exact: false,
        }
    }

    fn build(self) -> Result<Plan, String> {
        Plan::from_parts(self.experiment, &self.spec, self.base)
    }
}

fn output_inputs(out: &Path) -> Result<PlanInputs, String> {
    PlanInputs::read(&out.join("spec.json"), Some(&out.join("base-case.json")))
}

fn stored_plan(out: &Path, inputs: PlanInputs) -> Result<Plan, String> {
    let plan = inputs.build()?;
    let stored: serde_json::Value =
        serde_json::from_slice(&read_capped(&out.join("plan.json"), MAX_SPEC_BYTES)?)
            .map_err(|e| format!("plan.json: {e}"))?;
    if stored["plan_sha256"] != plan.plan_sha256.as_str() {
        return Err("plan.json does not match the plan rebuilt from spec.json and base-case.json (another source hash or engine?)".into());
    }
    Ok(plan)
}

fn flag<'a>(args: &'a [String], name: &str) -> Option<&'a str> {
    args.windows(2)
        .find(|w| w[0] == name)
        .map(|w| w[1].as_str())
}

type Outcome = Result<(String, u8), (String, u8)>;

fn usage() -> (String, u8) {
    (USAGE.to_string(), 3)
}

fn input(e: String) -> (String, u8) {
    (e, 3)
}

/// Marks exploratory output before execution, including interrupted attempts.
fn gate(args: &[String], intent: &Intent, output: Option<&Path>) -> Result<(), (String, u8)> {
    let mode = policy::mode_of(args).map_err(input)?;
    let name = policy::decide(mode, intent, output, || reservation::locate(Path::new(".")))
        .map_err(input)?;
    if let Some(out) = output
        && name != "reservation"
    {
        policy::write_marker(out, name, intent).map_err(input)?;
        if intent.command == "investigate" {
            policy::write_marker(&investigate::partial_of(out), name, intent).map_err(input)?;
        }
    }
    Ok(())
}

/// Plan hash of two inputs, for the commands that read a specification and a base case.
fn pair_sha(a: &[u8], b: &[u8]) -> String {
    sha256_hex(format!("{}\n{}\n", sha256_hex(a), sha256_hex(b)).as_bytes())
}

fn claim_intent(command: &'static str, claim_bytes: &[u8]) -> Result<Intent, (String, u8)> {
    let claim = investigate::Claim::parse(claim_bytes).map_err(input)?;
    let pools = [
        &claim.seeds.discovery,
        &claim.seeds.evaluation,
        &claim.seeds.regression,
    ];
    Ok(Intent {
        command,
        plan_sha256: sha256_hex(claim_bytes),
        seeds: reservation::merge_ranges(pools.iter().map(|p| (p.low, p.high)).collect()),
        runs: claim.planned_probes()
            + (1 + claim.mitigations.len() as u64)
                * (u64::from(claim.budget.challenge)
                    + vv_exec::search::MAX_MINIMISED as u64 * u64::from(claim.budget.minimise))
                * if command == "investigate-verify" {
                    2
                } else {
                    1
                }
            + 3
            + claim.mitigations.len() as u64,
        exact: false,
    })
}

fn search_intent(
    command: &'static str,
    spec_bytes: &[u8],
    base_bytes: &[u8],
    factor: u64,
) -> Result<Intent, (String, u8)> {
    let spec = vv_exec::search::SearchSpec::parse(spec_bytes).map_err(input)?;
    let mut seeds = vec![(spec.seed_pool.low, spec.seed_pool.high)];
    if let vv_exec::search::Strategy::Grid { seeds: listed, .. } = &spec.strategy {
        seeds.extend(listed.iter().map(|s| (*s, *s)));
    }
    Ok(Intent {
        command,
        plan_sha256: pair_sha(spec_bytes, base_bytes),
        seeds: reservation::merge_ranges(seeds),
        runs: spec.limits.max_evaluations.saturating_mul(factor),
        exact: false,
    })
}

fn threads_of(args: &[String]) -> Result<usize, (String, u8)> {
    match flag(args, "--threads") {
        Some(t) => t.parse::<usize>().map_err(|_| usage()),
        None => Ok(std::thread::available_parallelism().map_or(1, |n| n.get())),
    }
}

fn dispatch(args: &[String]) -> Outcome {
    if !matches!(
        args.first().map(String::as_str),
        Some("investigate-status" | "investigate-compare" | "investigate-reconstruct")
    ) {
        autonomous_systems_vv_lab::stream_guard::check_execution()
            .map_err(|why| input(why.into()))?;
    }
    match args.first().map(String::as_str) {
        Some("plan") => {
            let spec = args.get(1).ok_or_else(usage)?;
            let plan = plan_from_spec(Path::new(spec)).map_err(input)?;
            Ok((json(&plan.manifest()), 0))
        }
        Some("run") => {
            let spec = args.get(1).ok_or_else(usage)?;
            let out = PathBuf::from(flag(args, "--output").ok_or_else(usage)?);
            engine::guard_output(&out).map_err(input)?;
            let threads = match flag(args, "--threads") {
                Some(t) => Some(t.parse::<usize>().map_err(|_| usage())?),
                None => None,
            };
            let inputs = PlanInputs::read(Path::new(spec), None).map_err(input)?;
            let runs = inputs.experiment.run_count().map_err(input)?;
            let retention = !matches!(
                inputs.experiment.retention.policy,
                vv_exec::spec::RetentionPolicy::None
            ) && inputs.experiment.limits.max_retained > 0;
            gate(
                args,
                &inputs.intent("run", runs * if retention { 2 } else { 1 }),
                Some(&out),
            )?;
            let plan = inputs.build().map_err(input)?;
            install_interrupt_handler();
            let opt = engine::Options {
                probe: &SystemProbe,
                max_threads: threads,
                cancel: &CANCEL,
                stop_after: None,
                probe_every: 256,
            };
            let summary = engine::execute(&plan, &out, &opt).map_err(input)?;
            if !summary.complete {
                return Ok((json(&summary), 5));
            }
            let records = engine::read_records(&plan, &out).map_err(input)?;
            let retained = engine::retain(&plan, &out, &records).map_err(input)?;
            Ok((
                json(&serde_json::json!({
                    "run": summary,
                    "retained": retained.retained.len(),
                    "retention_truncated_by": retained.truncated_by,
                })),
                0,
            ))
        }
        Some("equiv") => {
            let out = PathBuf::from(args.get(1).ok_or_else(usage)?);
            let cli = PathBuf::from(flag(args, "--cli").ok_or_else(usage)?);
            let k = match flag(args, "--sample") {
                Some(s) => s.parse::<usize>().map_err(|_| usage())?,
                None => 8,
            };
            engine::guard_output(&out).map_err(input)?;
            let inputs = output_inputs(&out).map_err(input)?;
            let runs = inputs.experiment.run_count().map_err(input)?;
            gate(
                args,
                &inputs.intent("equiv", runs.min((k as u64).saturating_add(1)) * 4),
                Some(&out),
            )?;
            let plan = stored_plan(&out, inputs).map_err(input)?;
            let records = engine::read_records(&plan, &out).map_err(input)?;
            let r = equiv::run(&plan, &out, &records, &cli, k).map_err(input)?;
            Ok((json(&r), if r.pass { 0 } else { 1 }))
        }
        Some("report") => {
            let out = PathBuf::from(args.get(1).ok_or_else(usage)?);
            engine::guard_output(&out).map_err(input)?;
            if policy::is_marked(&out) {
                return Err(input(format!(
                    "{} was produced under the testing or product policy ({}); a report would present it as evidence",
                    out.display(),
                    policy::marker_path(&out).display()
                )));
            }
            let plan = stored_plan(&out, output_inputs(&out).map_err(input)?).map_err(input)?;
            let records = engine::read_records(&plan, &out).map_err(input)?;
            let r = report::build(&plan, &records, &out).map_err(input)?;
            let text = json(&r);
            engine::write_new(&out.join("report.json"), format!("{text}\n").as_bytes())
                .map_err(input)?;
            Ok((
                text,
                if r.equivalence_status == "verified" {
                    0
                } else {
                    1
                },
            ))
        }
        Some("verify") => {
            let out = PathBuf::from(args.get(1).ok_or_else(usage)?);
            let threads = match flag(args, "--threads") {
                Some(t) => t.parse::<usize>().map_err(|_| usage())?,
                None => std::thread::available_parallelism().map_or(1, |n| n.get()),
            };
            let inputs = output_inputs(&out).map_err(input)?;
            let runs = inputs.experiment.run_count().map_err(input)?;
            gate(args, &inputs.intent("verify", runs), None)?;
            let plan = stored_plan(&out, inputs).map_err(input)?;
            let records = engine::read_records(&plan, &out).map_err(input)?;
            let v = engine::verify_all(&plan, &records, threads);
            Ok((json(&v), if v.pass { 0 } else { 1 }))
        }
        Some("search") => {
            let spec = args.get(1).ok_or_else(usage)?;
            let out = PathBuf::from(flag(args, "--output").ok_or_else(usage)?);
            let threads = match flag(args, "--threads") {
                Some(t) => t.parse::<usize>().map_err(|_| usage())?,
                None => std::thread::available_parallelism().map_or(1, |n| n.get()),
            };
            let (spec_bytes, base_bytes) =
                vv_exec::search::read_inputs(Path::new(spec)).map_err(input)?;
            gate(
                args,
                &search_intent("search", &spec_bytes, &base_bytes, 1)?,
                Some(&out),
            )?;
            let r =
                vv_exec::search::execute(&spec_bytes, &base_bytes, &out, threads).map_err(input)?;
            let found = r
                .repetitions
                .iter()
                .filter(|x| x.first_violation.is_some())
                .count();
            Ok((
                json(&serde_json::json!({
                    "id": r.id,
                    "repetitions": r.repetitions.len(),
                    "repetitions_with_a_violation": found,
                    "evaluations": r.total_evaluations,
                    "log_sha256": r.log_sha256,
                    "wall_s": r.wall_s,
                })),
                0,
            ))
        }
        Some("search-check") => {
            let spec = args.get(1).ok_or_else(usage)?;
            let (spec_bytes, base_bytes) =
                vv_exec::search::read_inputs(Path::new(spec)).map_err(input)?;
            let (s, _) = vv_exec::search::load(&spec_bytes, &base_bytes).map_err(input)?;
            Ok((
                json(
                    &serde_json::json!({"id": s.id, "valid": true, "parameters": s.parameters.len()}),
                ),
                0,
            ))
        }
        Some("search-verify") => {
            let out = PathBuf::from(args.get(1).ok_or_else(usage)?);
            let threads = match flag(args, "--threads") {
                Some(t) => t.parse::<usize>().map_err(|_| usage())?,
                None => std::thread::available_parallelism().map_or(1, |n| n.get()),
            };
            let spec_bytes = read_capped(&out.join("spec.json"), MAX_SPEC_BYTES).map_err(input)?;
            let base_bytes = read_capped(&out.join("base-case.json"), 256 * 1024).map_err(input)?;
            // Each logged evaluation is run again, and every repetition is searched again.
            gate(
                args,
                &search_intent("search-verify", &spec_bytes, &base_bytes, 2)?,
                None,
            )?;
            let v = vv_exec::search::verify_inputs(&out, threads, &spec_bytes, &base_bytes)
                .map_err(input)?;
            Ok((json(&v), if v.pass { 0 } else { 1 }))
        }
        Some("claim") => {
            let claim = args.get(1).ok_or_else(usage)?;
            let inputs = investigate::read_inputs(Path::new(claim)).map_err(input)?;
            let d = investigate::describe(&inputs).map_err(input)?;
            Ok((json(&d), 0))
        }
        Some("investigate") => {
            let claim = args.get(1).ok_or_else(usage)?;
            let out = PathBuf::from(flag(args, "--output").ok_or_else(usage)?);
            let threads = threads_of(args)?;
            let inputs = investigate::read_inputs(Path::new(claim)).map_err(input)?;
            gate(
                args,
                &claim_intent("investigate", &inputs.claim_bytes)?,
                Some(&out),
            )?;
            let progress = |stage: &str, done: u64, total: u64| {
                eprintln!(
                    "{}",
                    serde_json::json!({"progress": stage, "done": done, "total": total})
                );
            };
            let p: investigate::Progress = if args.iter().any(|a| a == "--progress") {
                Some(&progress)
            } else {
                None
            };
            let r = investigate::execute(&inputs, &out, threads, p).map_err(input)?;
            Ok((
                json(&serde_json::json!({
                    "claim": r.claim_id,
                    "verdict": r.findings.verdict,
                    "probes": r.probes,
                    "package": out.display().to_string(),
                })),
                0,
            ))
        }
        Some("investigate-verify") => {
            let out = PathBuf::from(args.get(1).ok_or_else(usage)?);
            let threads = threads_of(args)?;
            let claim_bytes = read_capped(&out.join("claim.json"), 1024 * 1024).map_err(input)?;
            gate(
                args,
                &claim_intent("investigate-verify", &claim_bytes)?,
                None,
            )?;
            let progress = |stage: &str, done: u64, total: u64| {
                eprintln!(
                    "{}",
                    serde_json::json!({"progress": stage, "done": done, "total": total})
                );
            };
            let p: investigate::Progress = if args.iter().any(|a| a == "--progress") {
                Some(&progress)
            } else {
                None
            };
            let v = investigate::verify_claim(&out, threads, p, claim_bytes).map_err(input)?;
            Ok((json(&v), if v.pass { 0 } else { 1 }))
        }
        Some("investigate-compare") => {
            let a = args.get(1).ok_or_else(usage)?;
            let b = args.get(2).ok_or_else(usage)?;
            let read = |p: &str| -> Result<serde_json::Value, (String, u8)> {
                let bytes = read_capped(Path::new(p), 64 * 1024 * 1024).map_err(input)?;
                serde_json::from_slice(&bytes).map_err(|e| input(format!("{p}: {e}")))
            };
            let d = investigate::compare_packages(&read(a)?, &read(b)?);
            Ok((
                json(&serde_json::json!({"same_findings": d.is_empty(), "differ": d})),
                if d.is_empty() { 0 } else { 1 },
            ))
        }
        // M20, integration point: two arms and two usage lines; the logic lives in
        // `investigation_status.rs` and `reconstruct.rs`.
        Some("investigate-status") => {
            let dir = args.get(1).ok_or_else(usage)?;
            let opts = investigation_status::Options {
                current_source: None,
                reconstruction: flag(args, "--reconstruction").map(PathBuf::from),
                recomputed: flag(args, "--recomputed").map(PathBuf::from),
            };
            let v = investigation_status::status(Path::new(dir), &opts).map_err(input)?;
            Ok((json(&v), 0))
        }
        Some("investigate-reconstruct") => reconstruct::command(&args[1..]),
        // The single-run front door: one landing written in process by the same function as
        // `vv-rocket land`, so the artefacts and `source_sha256` are those of the frozen simulator.
        Some("land") => {
            let case = args.get(1).ok_or_else(usage)?;
            let seed = flag(args, "--seed")
                .ok_or_else(usage)?
                .parse::<u64>()
                .map_err(|_| usage())?;
            let out = PathBuf::from(flag(args, "--output").ok_or_else(usage)?);
            let case_bytes = read_capped(Path::new(case), 1024 * 1024).map_err(input)?;
            vv_exec::seeds::check(vv_exec::seeds::ROCKET_PROTECTED, seed).map_err(input)?;
            gate(
                args,
                &Intent {
                    command: "land",
                    plan_sha256: reservation::land_plan_sha256(&case_bytes, seed),
                    seeds: vec![(seed, seed)],
                    runs: 1,
                    exact: true,
                },
                Some(&out),
            )?;
            std::fs::create_dir_all(&out).map_err(|e| input(e.to_string()))?;
            let snapshot = out.join(".vv-authorised-case.json");
            use std::io::Write;
            let mut input_file =
                std::fs::File::create_new(&snapshot).map_err(|e| input(e.to_string()))?;
            input_file
                .write_all(&case_bytes)
                .and_then(|()| input_file.sync_all())
                .map_err(|e| input(e.to_string()))?;
            drop(input_file);
            let result = vv_rocket::landing_run::write_landing(&snapshot, seed, &out);
            std::fs::remove_file(&snapshot).map_err(|e| input(e.to_string()))?;
            let m = result.map_err(|e| (e.to_string(), e.exit_code()))?;
            Ok((json(&m), if m.all_pass() { 0 } else { 2 }))
        }
        Some("converge") => {
            let case = args.get(1).ok_or_else(usage)?;
            let levels = match flag(args, "--levels") {
                Some(s) => s.parse::<u32>().map_err(|_| usage())?,
                None => 4,
            };
            let tol = match flag(args, "--tolerance-m") {
                Some(s) => s.parse::<f64>().map_err(|_| usage())?,
                None => 1e-3,
            };
            let bytes = read_capped(Path::new(case), 256 * 1024).map_err(input)?;
            if !(3..=converge::MAX_LEVELS).contains(&levels) || !tol.is_finite() || tol <= 0.0 {
                return Err(usage());
            }
            gate(
                args,
                &Intent {
                    command: "converge",
                    plan_sha256: pair_sha(&bytes, format!("{levels}:{}", tol.to_bits()).as_bytes()),
                    seeds: vec![(0, 0)],
                    runs: levels.into(),
                    exact: true,
                },
                None,
            )?;
            let c = converge::rigid_body(&bytes, levels, tol).map_err(input)?;
            Ok((json(&c), if c.pass { 0 } else { 1 }))
        }
        _ => Err(usage()),
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match dispatch(&args) {
        Ok((text, code)) => {
            println!("{text}");
            ExitCode::from(code)
        }
        Err((msg, code)) => {
            eprintln!("vv-exec: {msg}");
            ExitCode::from(code)
        }
    }
}

#[cfg(test)]
mod containment {
    #[test]
    fn preflight_binds_input_bytes_and_covers_the_entire_derived_pool() {
        let spec = serde_json::to_vec(&serde_json::json!({
            "schema": "vv-experiment.v1", "id": "preflight", "domain": "rocket-landing",
            "base_case": "case.json", "design": {"kind":"single"},
            "seeds": {"mode":"derived", "low":7000, "high":7010, "count":2, "common":true},
            "retention":{"policy":"none"},
            "limits":{"max_runs":10, "max_retained":1, "max_artifact_bytes":100000, "max_wall_s":5}
        }))
        .unwrap();
        let inputs = super::PlanInputs {
            experiment: vv_exec::spec::Experiment::parse(&spec).unwrap(),
            spec,
            base: b"mock".to_vec(),
        };
        let intent = inputs.intent("run", inputs.experiment.run_count().unwrap());
        assert_eq!(intent.runs, 2);
        assert_eq!(intent.seeds, [(7000, 7010)]);
        assert_eq!(intent.plan_sha256, super::pair_sha(&inputs.spec, b"mock"));
        assert_ne!(intent.plan_sha256, super::pair_sha(&inputs.spec, b"other"));
    }

    #[test]
    fn refuses_before_opening_inputs_or_spending_a_reservation() {
        for command in [
            "claim",
            "plan",
            "report",
            "search-check",
            "run",
            "equiv",
            "verify",
            "search",
            "search-verify",
            "investigate",
            "investigate-verify",
            "land",
            "converge",
        ] {
            let args = [command, "no-input", "--policy", "testing"].map(String::from);
            let (error, _) = super::dispatch(&args).unwrap_err();
            assert!(error.contains("execution suspended"), "{command}: {error}");
        }
    }
}
