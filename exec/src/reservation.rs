//! Verification of a run-budget reservation. `scripts/run_budget.py` is the only writer of the
//! ledger; this module reads it without writing and marks the reservation as spent with an atomic
//! `create_new` file next to the ledger, so a reservation cannot be spent twice. Nothing here is
//! written into a hashed artefact, and the ledger is located from the working directory only: no
//! environment variable, flag or configuration moves it.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::plan::sha256_hex;

pub const LEDGER_SCHEMA: &str = "vvlab-run-ledger/1";
const GENESIS: &str = "0000000000000000000000000000000000000000000000000000000000000000";
const MAX_LEDGER_BYTES: u64 = 64 * 1024 * 1024;

/// Where the ledger and the manifests of a repository live.
#[derive(Clone, Debug)]
pub struct Anchor {
    /// Root of the working tree that holds `budgets/`.
    pub work_tree: PathBuf,
    /// `<git-common-dir>/vvlab-budget`, shared by every worktree of the repository.
    pub ledger_dir: PathBuf,
}

/// What one command asks the reservation to cover.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Intent {
    pub command: &'static str,
    pub plan_sha256: String,
    /// Closed seed ranges, sorted and merged.
    pub seeds: Vec<(u64, u64)>,
    pub runs: u64,
    /// True when the reserved run count must equal `runs`, false when it only has to cover it.
    pub exact: bool,
}

pub fn merge_ranges(mut ranges: Vec<(u64, u64)>) -> Vec<(u64, u64)> {
    ranges.sort_unstable();
    let mut out: Vec<(u64, u64)> = Vec::new();
    for (low, high) in ranges {
        match out.last_mut() {
            Some(last) if low <= last.1.saturating_add(1) => last.1 = last.1.max(high),
            _ => out.push((low, high)),
        }
    }
    out
}

pub fn ranges_of(seeds: impl IntoIterator<Item = u64>) -> Vec<(u64, u64)> {
    merge_ranges(seeds.into_iter().map(|s| (s, s)).collect())
}

/// Finds the working tree and the ledger directory from `start`, walking up to the nearest `.git`.
/// A linked worktree has a `.git` file that names its git directory, whose `commondir` leads to the
/// directory shared by all worktrees. Git itself is not run.
pub fn locate(start: &Path) -> Result<Anchor, String> {
    let start = fs::canonicalize(start).map_err(|e| format!("{}: {e}", start.display()))?;
    for dir in start.ancestors() {
        let dot_git = dir.join(".git");
        let common = if dot_git.is_dir() {
            dot_git
        } else if dot_git.is_file() {
            let text = fs::read_to_string(&dot_git).map_err(|e| format!(".git: {e}"))?;
            let target = text
                .lines()
                .find_map(|l| l.strip_prefix("gitdir:"))
                .map(|s| s.trim())
                .ok_or(".git file without a gitdir line")?;
            let gitdir = if Path::new(target).is_absolute() {
                PathBuf::from(target)
            } else {
                dir.join(target)
            };
            match fs::read_to_string(gitdir.join("commondir")) {
                Ok(rel) => gitdir.join(rel.trim()),
                Err(_) => gitdir,
            }
        } else {
            continue;
        };
        let common = fs::canonicalize(&common).map_err(|e| format!("{}: {e}", common.display()))?;
        return Ok(Anchor {
            work_tree: dir.to_path_buf(),
            ledger_dir: common.join("vvlab-budget"),
        });
    }
    Err(format!(
        "no git repository above {}: the run budget ledger cannot be found",
        start.display()
    ))
}

fn sha_line(line: &[u8]) -> String {
    hex(&Sha256::digest(line))
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

fn read_lines(path: &Path, what: &str) -> Result<Vec<Vec<u8>>, String> {
    let meta = match fs::metadata(path) {
        Ok(m) => m,
        Err(_) => return Ok(Vec::new()),
    };
    if meta.len() > MAX_LEDGER_BYTES {
        return Err(format!("{what} is larger than {MAX_LEDGER_BYTES} bytes"));
    }
    let raw = fs::read(path).map_err(|e| format!("{what}: {e}"))?;
    if !raw.is_empty() && !raw.ends_with(b"\n") {
        return Err(format!(
            "{what}: incomplete final line; see the manual recovery in docs/run-budget.md"
        ));
    }
    Ok(raw
        .split(|b| *b == b'\n')
        .filter(|l| !l.is_empty())
        .map(<[u8]>::to_vec)
        .collect())
}

/// Reads the ledger of a campaign and validates the hash chain, the running totals and the tip
/// record exactly as `scripts/run_budget.py` does. Any anomaly is an error.
pub fn read_ledger(anchor: &Anchor, campaign: &str) -> Result<Vec<Value>, String> {
    let ledger = anchor.ledger_dir.join(format!("{campaign}.jsonl"));
    let lines = read_lines(&ledger, "ledger")?;
    let mut entries = Vec::new();
    let mut hashes = Vec::new();
    let mut previous = GENESIS.to_string();
    let mut total = 0u64;
    for (i, line) in lines.iter().enumerate() {
        let n = i as u64 + 1;
        let entry: Value =
            serde_json::from_slice(line).map_err(|e| format!("ledger line {n}: {e}"))?;
        let runs = entry["runs"].as_u64();
        let closed = entry["event"] == "closed";
        let ok = entry["schema"] == LEDGER_SCHEMA
            && entry["seq"].as_u64() == Some(n)
            && entry["campaign_id"] == campaign
            && entry["prev_sha256"] == previous.as_str()
            && runs.is_some_and(|r| if closed { r == 0 } else { r >= 1 });
        if !ok {
            return Err(format!("ledger line {n} is inconsistent with the chain"));
        }
        total = total
            .checked_add(runs.unwrap_or(0))
            .ok_or("ledger total overflow")?;
        if entry["total_after"].as_u64() != Some(total) {
            return Err(format!("ledger line {n} has a wrong running total"));
        }
        previous = sha_line(line);
        hashes.push(previous.clone());
        entries.push(entry);
    }
    let tip = read_lines(
        &anchor.ledger_dir.join(format!("{campaign}.tip")),
        "tip record",
    )?;
    let mut last = 0u64;
    for (i, line) in tip.iter().enumerate() {
        let record: Value =
            serde_json::from_slice(line).map_err(|e| format!("tip line {}: {e}", i + 1))?;
        let (Some(seq), Some(sha)) = (record["seq"].as_u64(), record["sha256"].as_str()) else {
            return Err(format!("tip line {} is unreadable", i + 1));
        };
        if seq <= last {
            return Err(format!("tip line {} is out of order", i + 1));
        }
        if seq > hashes.len() as u64 {
            return Err(format!(
                "the ledger is behind its tip record (seq {} < {seq}): lines or the ledger were deleted",
                hashes.len()
            ));
        }
        if hashes[seq as usize - 1] != sha {
            return Err(format!(
                "the ledger disagrees with its tip record at line {seq}"
            ));
        }
        last = seq;
    }
    if last != entries.len() as u64 {
        return Err("ledger update is incomplete: its tip has not been confirmed".into());
    }
    Ok(entries)
}

/// `campaign:seq`, as returned by `run_budget.reserve(...).id`.
pub fn parse_id(id: &str) -> Result<(&str, u64), String> {
    let (campaign, seq) = id
        .rsplit_once(':')
        .ok_or("a reservation id is `<campaign>:<seq>`")?;
    let valid = !campaign.is_empty()
        && campaign.len() <= 64
        && campaign
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_')
        && campaign.as_bytes()[0] != b'-'
        && campaign.as_bytes()[0] != b'_';
    let seq = seq
        .parse::<u64>()
        .ok()
        .filter(|s| *s >= 1)
        .ok_or("a reservation id is `<campaign>:<seq>`")?;
    if !valid {
        return Err("invalid campaign id in the reservation".into());
    }
    Ok((campaign, seq))
}

fn covered(ranges: &[(u64, u64)], wanted: &[(u64, u64)]) -> bool {
    wanted
        .iter()
        .all(|(lo, hi)| ranges.iter().any(|(a, b)| a <= lo && hi <= b))
}

fn ranges_in(value: &Value) -> Option<Vec<(u64, u64)>> {
    value
        .as_array()?
        .iter()
        .map(|r| Some((r.get(0)?.as_u64()?, r.get(1)?.as_u64()?)))
        .collect()
}

/// Checks a reservation against what the command is about to do, without spending it.
pub fn check(anchor: &Anchor, id: &str, intent: &Intent) -> Result<(String, u64), String> {
    let (campaign, seq) = parse_id(id)?;
    let entries = read_ledger(anchor, campaign)?;
    if entries.iter().any(|e| e["event"] == "closed") {
        return Err(format!("campaign {campaign} is closed"));
    }
    let entry = entries
        .get(seq as usize - 1)
        .ok_or_else(|| format!("reservation {id} does not exist in the ledger"))?;
    if entry["event"].is_string() {
        return Err(format!("{id} is a ledger event, not a reservation"));
    }
    let scope = &entry["intent"];
    if scope["command"] != intent.command {
        return Err(format!(
            "reservation {id} covers `{}`, not `{}`",
            scope["command"].as_str().unwrap_or("nothing"),
            intent.command
        ));
    }
    if scope["plan_sha256"] != intent.plan_sha256.as_str() {
        return Err(format!(
            "reservation {id} was made for another plan (plan hash {} here, {} reserved)",
            intent.plan_sha256,
            scope["plan_sha256"].as_str().unwrap_or("none")
        ));
    }
    let reserved = entry["runs"].as_u64().unwrap_or(0);
    let fits = if intent.exact {
        reserved == intent.runs
    } else {
        reserved >= intent.runs
    };
    if !fits {
        return Err(format!(
            "reservation {id} covers {reserved} runs; this command needs {}{}",
            if intent.exact {
                "exactly "
            } else {
                "at least "
            },
            intent.runs
        ));
    }
    let allowed = ranges_in(&scope["seed_ranges"]).ok_or("the reservation has no seed ranges")?;
    if !covered(&allowed, &intent.seeds) {
        return Err(format!(
            "seeds {:?} are not inside the reserved seed ranges {allowed:?}",
            intent.seeds
        ));
    }
    let manifest_path = anchor
        .work_tree
        .join("budgets")
        .join(format!("{campaign}.json"));
    let manifest = fs::read(&manifest_path)
        .map_err(|e| format!("manifest {}: {e}", manifest_path.display()))?;
    if entry["manifest_sha256"] != sha256_hex(&manifest).as_str() {
        return Err(format!(
            "the manifest of {campaign} changed since reservation {id}; reserve again"
        ));
    }
    let parsed: Value = serde_json::from_slice(&manifest).map_err(|e| format!("manifest: {e}"))?;
    if parsed["campaign_id"] != campaign || parsed.get("status").is_some_and(|s| s != "open") {
        return Err(format!(
            "campaign {campaign} is closed or its manifest does not match"
        ));
    }
    let manifest_seeds =
        ranges_in(&parsed["allowed_seeds"]).ok_or("manifest has no seed ranges")?;
    if !covered(&manifest_seeds, &intent.seeds) {
        return Err("seed ranges exceed the campaign manifest".into());
    }
    let total = entry["total_after"].as_u64().unwrap_or(u64::MAX);
    if total > parsed["max_runs"].as_u64().unwrap_or(0) {
        return Err(format!("reservation {id} is above the campaign cap"));
    }
    Ok((campaign.to_string(), seq))
}

/// Verifies a reservation and marks it spent. The marker is created with `create_new`, so two
/// processes cannot both spend it. Interruption never restores the reservation.
pub fn spend(anchor: &Anchor, id: &str, intent: &Intent, output: &Path) -> Result<(), String> {
    let (campaign, seq) = check(anchor, id, intent)?;
    let marker = anchor.ledger_dir.join(format!("{campaign}.consumed.{seq}"));
    let output = std::path::absolute(output)
        .unwrap_or_else(|_| output.to_path_buf())
        .display()
        .to_string();
    let record = serde_json::json!({
        "reservation": id,
        "command": intent.command,
        "plan_sha256": intent.plan_sha256,
        "output": output,
        "pid": std::process::id(),
    });
    let text = format!(
        "{}\n",
        serde_json::to_string(&record).expect("serialisable")
    );
    match fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&marker)
    {
        Ok(mut f) => f
            .write_all(text.as_bytes())
            .and_then(|()| f.sync_all())
            .map_err(|e| format!("{}: {e}", marker.display())),
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
            Err(format!("reservation {id} was already spent"))
        }
        Err(e) => Err(format!("{}: {e}", marker.display())),
    }
}

/// Plan hash of a single landing: the case bytes and the seed, as `scripts/run_budget.py` callers
/// compute it before reserving.
pub fn land_plan_sha256(case_bytes: &[u8], seed: u64) -> String {
    sha256_hex(format!("vv-land.v1\n{}\n{seed}\n", sha256_hex(case_bytes)).as_bytes())
}
