//! Who may start a simulation through `vv-exec`. Every command that simulates is authorised by
//! exactly one of three policies, chosen on the command line and never by an environment variable
//! or a CI marker:
//!
//! - `--budget-reservation <campaign>:<seq>`: a reservation of the run budget written by
//!   `scripts/run_budget.py` and verified read-only by [`crate::reservation`]. Scientific
//!   campaigns, exploratory research runs and historical reproduction need this.
//! - `--policy testing`: an explicit table of seeds, a per-invocation cap, and a sidecar marker next
//!   to the output that makes report tooling refuse it as evidence.
//! - `--policy product`: for Studio's Discovery Lab only (`investigate`, `investigate-verify`),
//!   which runs the bundled claims on a user's machine without git or a ledger. Unprotected seeds,
//!   a per-run cap, and the same sidecar marker (exploratory product runs).
//!
//! Without one of them the command fails closed. The protected seed lists stay where each command
//! already applies them (the planner, the claim parser, the front door); the policy only adds to
//! them.

use std::path::{Path, PathBuf};

use crate::investigate::INVESTIGATION_PROTECTED;
use crate::reservation::{self, Anchor, Intent};
use crate::seeds::{GROUND_PROTECTED, ROCKET_PROTECTED, check_span};

/// A closed range of seeds.
#[derive(Clone, Copy, Debug)]
pub struct SeedRange {
    pub start: u64,
    pub end: u64,
    pub reason: &'static str,
}

/// The seeds of the testing policy. They are disjoint from every protected list and from every
/// `budgets/*.json` (a test checks both), so a test run can never spend research seeds.
pub const TESTING_SEEDS: &[SeedRange] = &[
    SeedRange {
        start: 42,
        end: 42,
        reason: "seed of the repository verification campaign (AGENTS.md)",
    },
    SeedRange {
        start: 1337,
        end: 1337,
        reason: "seed of the repository verification campaign (AGENTS.md)",
    },
    SeedRange {
        start: 2026,
        end: 2026,
        reason: "seed of the repository verification campaign (AGENTS.md)",
    },
    SeedRange {
        start: 7400,
        end: 16399,
        reason: "interruption test of the command line (exec/tests/engine.rs), clear of every protected seed",
    },
];

/// Runs per invocation under the testing policy.
pub const TESTING_MAX_RUNS: u64 = 10_000;
/// Probes per run under the product policy. The bundled claims plan 1821 and 9149.
pub const PRODUCT_MAX_RUNS: u64 = 20_000;
/// The only commands the product policy authorises.
pub const PRODUCT_COMMANDS: &[&str] = &["investigate", "investigate-verify"];

/// Suffix of the sidecar written next to an output directory under the testing or product policy.
pub const MARKER_SUFFIX: &str = ".vvpolicy.json";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode<'a> {
    Testing,
    Product,
    Reservation(&'a str),
}

fn flag<'a>(args: &'a [String], name: &str) -> Option<&'a str> {
    args.windows(2)
        .find(|w| w[0] == name)
        .map(|w| w[1].as_str())
}

/// The policy named on the command line. None or both is an error: the command fails closed.
pub fn mode_of(args: &[String]) -> Result<Mode<'_>, String> {
    if args
        .iter()
        .filter(|s| matches!(s.as_str(), "--policy" | "--budget-reservation"))
        .count()
        > 1
    {
        return Err("select exactly one policy or reservation".into());
    }
    let policy = flag(args, "--policy");
    let reservation = flag(args, "--budget-reservation");
    match (policy, reservation) {
        (Some(_), Some(_)) => Err("use either --policy or --budget-reservation, not both".into()),
        (Some("testing"), None) => Ok(Mode::Testing),
        (Some("product"), None) => Ok(Mode::Product),
        (Some(other), None) => Err(format!(
            "unknown policy `{other}`; the policies are `testing` and `product`"
        )),
        (None, Some(id)) => Ok(Mode::Reservation(id)),
        (None, None) => Err(
            "this command simulates and fails closed without a policy: pass --budget-reservation <campaign>:<seq> \
             (reserve with scripts/run_budget.py), or --policy testing for the test seeds, or --policy product \
             for the bundled Discovery Lab claims"
                .into(),
        ),
    }
}

/// The sidecar of an output directory: a sibling file, so the package itself stays byte for byte
/// what the engine wrote and `investigate-verify` does not see an extra file.
pub fn marker_path(output: &Path) -> PathBuf {
    let mut name = output.file_name().unwrap_or_default().to_os_string();
    name.push(MARKER_SUFFIX);
    output.with_file_name(name)
}

fn in_table(table: &[SeedRange], low: u64, high: u64) -> bool {
    table.iter().any(|r| r.start <= low && high <= r.end)
}

fn testing(intent: &Intent) -> Result<(), String> {
    if intent.runs > TESTING_MAX_RUNS {
        return Err(format!(
            "the testing policy allows at most {TESTING_MAX_RUNS} runs per invocation, this asks for {}",
            intent.runs
        ));
    }
    for &(low, high) in &intent.seeds {
        if !in_table(TESTING_SEEDS, low, high) {
            return Err(format!(
                "seeds {low} to {high} are not in the testing table; research seeds need a --budget-reservation"
            ));
        }
        refuse_protected(low, high)?;
    }
    Ok(())
}

fn product(intent: &Intent) -> Result<(), String> {
    if !PRODUCT_COMMANDS.contains(&intent.command) {
        return Err(format!(
            "the product policy authorises only {PRODUCT_COMMANDS:?}, not `{}`",
            intent.command
        ));
    }
    if intent.runs > PRODUCT_MAX_RUNS {
        return Err(format!(
            "the product policy allows at most {PRODUCT_MAX_RUNS} runs, this asks for {}",
            intent.runs
        ));
    }
    for &(low, high) in &intent.seeds {
        refuse_protected(low, high)?;
    }
    Err("product policy is disabled pending bundled input verification".into())
}

/// Protected under every policy: the union of the lists, for the commands that use a policy.
pub(crate) fn refuse_protected(low: u64, high: u64) -> Result<(), String> {
    if low <= 42_879 && 42_879 <= high {
        return Err("seed 42879 is blocked pending a separate execution decision".into());
    }
    for list in [ROCKET_PROTECTED, GROUND_PROTECTED, INVESTIGATION_PROTECTED] {
        check_span(list, low, high)?;
    }
    Ok(())
}

/// Applies the policy. `anchor` is only needed for a reservation. Returns the policy name.
pub fn decide(
    mode: Mode<'_>,
    intent: &Intent,
    output: Option<&Path>,
    anchor: impl FnOnce() -> Result<Anchor, String>,
) -> Result<&'static str, String> {
    let name = match mode {
        Mode::Testing => {
            testing(intent)?;
            "testing"
        }
        Mode::Product => {
            product(intent)?;
            "product"
        }
        Mode::Reservation(id) => {
            // A protected seed is refused here too, before the ledger is read.
            for &(low, high) in &intent.seeds {
                refuse_protected(low, high)?;
            }
            let anchor = anchor()?;
            reservation::spend(&anchor, id, intent, output.unwrap_or(Path::new("")))?;
            "reservation"
        }
    };
    Ok(name)
}

/// Writes the sidecar that marks an output as not scientific evidence.
pub fn write_marker(output: &Path, policy: &str, intent: &Intent) -> Result<(), String> {
    let (kind, note) = match policy {
        "testing" => ("test run", "produced under the testing policy"),
        _ => (
            "exploratory product run",
            "produced under the product policy by the Discovery Lab",
        ),
    };
    let text = serde_json::json!({
        "schema": "vv-policy-marker.v1",
        "policy": policy,
        "kind": kind,
        "scientific_evidence": false,
        "note": note,
        "command": intent.command,
        "plan_sha256": intent.plan_sha256,
        "runs": intent.runs,
    });
    let path = marker_path(output);
    let mut bytes = serde_json::to_vec_pretty(&text).map_err(|e| e.to_string())?;
    bytes.push(b'\n');
    std::fs::write(&path, bytes).map_err(|e| format!("{}: {e}", path.display()))
}

/// True when `output` carries the sidecar: report tooling refuses such an output as evidence.
pub fn is_marked(output: &Path) -> bool {
    output
        .ancestors()
        .filter(|p| p.file_name().is_some())
        .any(|p| marker_path(p).is_file())
}
