//! V&V Lab Studio, the Windows desktop shell. It owns the application lifecycle: it locates the
//! installed domain hosts and the research library, starts the platform (discovery, catalogs,
//! interrupted-run recovery) off the UI thread, exposes the platform to the interface through a
//! small set of commands, and stops cleanly. Simulations run in domain host processes, never in
//! this process and never in the web view; the web view only receives results.
//!
//! Locations (Windows):
//! - domain hosts: `<install dir>/domains/<id>/` (read-only, replaced by updates);
//! - research library: `Documents/VV Lab Library/`, or `VV Lab Library Preview` for the
//!   side-by-side application (`guard::Installed`) (runs, scenarios, comparisons, exports and
//!   M13 investigations), kept by uninstall;
//! - Discovery Lab (M13): the investigation engine `<install dir>/engines/vv-exec.exe` and the
//!   claims under `<install dir>/discovery/claims/`, run as child processes (see `discovery.rs`);
//! - geographic environments (M16): packs shipped under `<install dir>/environments/` and packs the
//!   user imports under `Documents/VV Lab Library/environments/` (see `geo.rs`); no network;
//! - optional modules (M17): the Cinematic View, installed from a verified zip under
//!   `<app local data>/modules/cinematic/<version>/` (see `modules.rs`);
//! - preferences and log: the per-user application config and log directories;
//! - playable simulation (M28): the verified `horizon` module, or in development builds the
//!   launcher named by the development launcher (see `horizon.rs`).
//!
//! `vv-studio --self-test <report.json>` runs headless: it starts the platform, runs and replays the
//! first demonstration of every user-facing domain, writes a JSON report and exits 0 when all pass.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod discovery;
mod geo;
mod guard;
mod horizon;
mod modules;
mod packages;

use std::collections::BTreeSet;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, RwLock};

use serde::Serialize;
use serde_json::{Value, json};
use tauri::{Manager, State, webview::PageLoadEvent};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;
use vv_platform::discovery::Rejected;
use vv_platform::library::{RunMeta, SavedComparison, SavedScenario};
use vv_platform::service::{DomainInfo, RunOutcome, StartReport};
use vv_platform::{
    CONTRACT_MAJOR, CONTRACT_MINOR, Platform, PlatformError, ReplayReport, RunRecord, RunRequest,
};

const VERSION: &str = env!("CARGO_PKG_VERSION");
const MAX_PREFS_BYTES: usize = 64 * 1024;

#[derive(Clone)]
struct Paths {
    domains: Vec<PathBuf>,
    library: PathBuf,
    prefs: PathBuf,
    log: PathBuf,
}

struct AppState {
    paths: Paths,
    geo: Arc<geo::Geo>,
    modules: modules::Modules,
    discovery: discovery::Discovery,
    platform: RwLock<Option<Arc<Platform>>>,
    start: Mutex<Option<Result<StartReport, String>>>,
    exports: Mutex<BTreeSet<PathBuf>>,
}

#[derive(Serialize)]
struct AppInfo {
    version: String,
    contract: String,
    library: String,
    ready: bool,
    start: Option<StartReport>,
    start_error: Option<String>,
    execution: Execution,
}

/// Whether this build may start new simulations, as the guard itself answers. The interface reads
/// it to say so before anything is pressed; every command still checks the guard on its own.
#[derive(Serialize)]
struct Execution {
    allowed: bool,
    reason: Option<&'static str>,
}

#[derive(Serialize)]
struct DomainList {
    domains: Vec<DomainInfo>,
    rejected: Vec<Rejected>,
}

#[derive(Serialize)]
#[serde(tag = "status", rename_all = "snake_case")]
enum CompareItem {
    Ok { outcome: Box<RunOutcome> },
    Error { error: PlatformError },
}

fn err(e: impl std::fmt::Display) -> PlatformError {
    PlatformError::Io(e.to_string())
}

fn log_line(path: &Path, message: &str) {
    if let Some(dir) = path.parent() {
        let _ = fs::create_dir_all(dir);
    }
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(f, "{} {message}", vv_platform::library::now_utc());
    }
}

/// A path for display: the user profile folder becomes %USERPROFILE%, so screenshots and shared
/// screens do not carry the account name. Commands keep using the real path.
fn display_path(path: &Path) -> String {
    let text = path.display().to_string();
    match std::env::var("USERPROFILE") {
        Ok(home) if !home.is_empty() && text.to_lowercase().starts_with(&home.to_lowercase()) => {
            format!("%USERPROFILE%{}", &text[home.len()..])
        }
        _ => text,
    }
}

fn start_platform(paths: &Paths, first: bool) -> Result<(Platform, StartReport), String> {
    // Only the first start clears staging: on a restart, runs of the old instance may still be
    // executing there.
    Platform::start_with(&paths.domains, &paths.library, VERSION, first)
}

impl AppState {
    fn platform(&self) -> Result<Arc<Platform>, PlatformError> {
        self.platform
            .read()
            .map_err(err)?
            .clone()
            .ok_or_else(|| PlatformError::Io("the platform is still starting".into()))
    }

    fn install(&self, outcome: Result<(Platform, StartReport), String>) {
        let report = match outcome {
            Ok((platform, report)) => {
                if let Ok(mut slot) = self.platform.write() {
                    *slot = Some(Arc::new(platform));
                }
                for r in &report.rejected {
                    log_line(
                        &self.paths.log,
                        &format!("domain {} rejected: {}", r.dir, r.reason),
                    );
                }
                Ok(report)
            }
            Err(e) => {
                log_line(&self.paths.log, &format!("platform start failed: {e}"));
                Err(e)
            }
        };
        if let Ok(mut slot) = self.start.lock() {
            *slot = Some(report);
        }
    }
}

async fn blocking<T: Send + 'static>(
    job: impl FnOnce() -> Result<T, PlatformError> + Send + 'static,
) -> Result<T, PlatformError> {
    tauri::async_runtime::spawn_blocking(job)
        .await
        .map_err(err)?
}

// ---------------------------------------------------------------------------------- commands

#[tauri::command]
fn read_explore_positions(samples: Vec<[i32; 2]>) -> Result<usize, String> {
    use vv_platform::studio_session::{End, MAX_FRAMES, Sample, Session};
    if samples.is_empty()
        || samples.len() > MAX_FRAMES
        || samples
            .iter()
            .flatten()
            .any(|v| !(4000..=96000).contains(v))
    {
        return Err("invalid recorded positions".into());
    }
    let points: Vec<_> = samples.into_iter().map(|[x, y]| Sample { x, y }).collect();
    let mut session = Session::recorded(&points, 45).map_err(|_| "invalid recording")?;
    for (i, point) in points.iter().enumerate() {
        let frame = session.step(i as u32 + 1).map_err(|_| "recording order")?;
        if frame.sample != *point {
            return Err("recording mismatch".into());
        }
    }
    session
        .finish(End::Closed)
        .map_err(|_| "recording closed")?;
    Ok(points.len())
}

#[tauri::command]
fn app_info(state: State<AppState>) -> AppInfo {
    let start = state.start.lock().ok().and_then(|s| s.clone());
    let execution = vv_platform::stream_guard::check_execution();
    AppInfo {
        version: VERSION.into(),
        contract: format!("vv-domain {CONTRACT_MAJOR}.{CONTRACT_MINOR}"),
        library: display_path(&state.paths.library),
        ready: matches!(start, Some(Ok(_))),
        start_error: start.as_ref().and_then(|s| s.as_ref().err().cloned()),
        start: start.and_then(Result::ok),
        execution: Execution {
            allowed: execution.is_ok(),
            reason: execution.err(),
        },
    }
}

#[tauri::command]
fn list_domains(state: State<AppState>) -> Result<DomainList, PlatformError> {
    let p = state.platform()?;
    Ok(DomainList {
        domains: p.domains(),
        rejected: p.rejected().to_vec(),
    })
}

#[tauri::command]
async fn restart_platform(state: State<'_, AppState>) -> Result<AppInfo, PlatformError> {
    let paths = state.paths.clone();
    let outcome = tauri::async_runtime::spawn_blocking(move || start_platform(&paths, false))
        .await
        .map_err(err)?;
    state.install(outcome);
    Ok(app_info(state))
}

#[tauri::command]
async fn validate(
    state: State<'_, AppState>,
    request: RunRequest,
) -> Result<RunRequest, PlatformError> {
    let p = state.platform()?;
    blocking(move || p.validate(&request)).await
}

#[tauri::command]
async fn run(state: State<'_, AppState>, request: RunRequest) -> Result<RunOutcome, PlatformError> {
    let p = state.platform()?;
    let log = state.paths.log.clone();
    blocking(move || {
        p.run(&request).inspect_err(|e| {
            if matches!(e, PlatformError::Host(_) | PlatformError::Io(_)) {
                log_line(&log, &format!("run failed: {e}"));
            }
        })
    })
    .await
}

#[tauri::command]
async fn compare(
    state: State<'_, AppState>,
    requests: Vec<RunRequest>,
) -> Result<Vec<CompareItem>, PlatformError> {
    let p = state.platform()?;
    let results = blocking(move || p.compare(&requests)).await?;
    Ok(results
        .into_iter()
        .map(|r| match r {
            Ok(outcome) => CompareItem::Ok {
                outcome: Box::new(outcome),
            },
            Err(error) => CompareItem::Error { error },
        })
        .collect())
}

#[tauri::command]
async fn record(state: State<'_, AppState>, run_id: String) -> Result<RunRecord, PlatformError> {
    let p = state.platform()?;
    blocking(move || p.record(&run_id)).await
}

#[tauri::command]
async fn list_runs(state: State<'_, AppState>) -> Result<Vec<RunMeta>, PlatformError> {
    let p = state.platform()?;
    blocking(move || Ok(p.library().list_runs())).await
}

#[tauri::command]
async fn update_notes(
    state: State<'_, AppState>,
    run_id: String,
    label: String,
    notes: String,
    tags: Vec<String>,
) -> Result<RunMeta, PlatformError> {
    let p = state.platform()?;
    blocking(move || {
        p.library()
            .update_notes(&run_id, &label, &notes, &tags)
            .map_err(err)
    })
    .await
}

#[tauri::command]
async fn replay(state: State<'_, AppState>, run_id: String) -> Result<ReplayReport, PlatformError> {
    let p = state.platform()?;
    blocking(move || p.replay(&run_id)).await
}

/// Exports an evidence package. With `choose`, asks where to save it; returns None if cancelled.
#[tauri::command]
async fn export_evidence(
    app: tauri::AppHandle,
    state: State<'_, AppState>,
    run_id: String,
    choose: bool,
) -> Result<Option<String>, PlatformError> {
    let p = state.platform()?;
    // The package is replayed first, so its default name (with -REJECTED or -EARLIER-BUILD when
    // they apply) is known when the dialog opens: the platform's name logic is used for both.
    let exported = blocking(move || {
        if choose {
            p.export_evidence_with(&run_id, |name| {
                app.dialog()
                    .file()
                    .set_title("Save evidence package")
                    .set_file_name(name)
                    .add_filter("Evidence package", &["zip"])
                    .blocking_save_file()
                    .and_then(|f| f.into_path().ok())
            })
        } else {
            p.export_evidence(&run_id, None).map(Some)
        }
    })
    .await?;
    let Some(path) = exported else {
        return Ok(None);
    };
    if let Ok(mut set) = state.exports.lock() {
        set.insert(path.clone());
    }
    Ok(Some(path.display().to_string()))
}

/// Shows an exported package or the library folder in Explorer. Only paths this session exported,
/// or the library root itself, can be revealed.
#[tauri::command]
fn reveal(
    app: tauri::AppHandle,
    state: State<AppState>,
    path: Option<String>,
) -> Result<(), PlatformError> {
    let target = match path {
        None => state.paths.library.clone(),
        Some(p) => {
            let p = PathBuf::from(p);
            let known = state
                .exports
                .lock()
                .map(|s| s.contains(&p))
                .unwrap_or(false);
            if !known {
                return Err(PlatformError::Invalid(
                    "only exported packages can be revealed".into(),
                ));
            }
            p
        }
    };
    app.opener().reveal_item_in_dir(target).map_err(err)
}

#[tauri::command]
async fn save_scenario(
    state: State<'_, AppState>,
    name: String,
    notes: String,
    requests: Vec<RunRequest>,
) -> Result<SavedScenario, PlatformError> {
    let p = state.platform()?;
    blocking(move || {
        // Only requests the platform accepts are saved, so a saved scenario always reopens.
        for r in &requests {
            p.validate(r)?;
        }
        p.library()
            .save_scenario(&name, &notes, requests)
            .map_err(err)
    })
    .await
}

#[tauri::command]
fn list_scenarios(state: State<AppState>) -> Result<Vec<SavedScenario>, PlatformError> {
    Ok(state.platform()?.library().list_scenarios())
}

#[tauri::command]
fn delete_scenario(state: State<AppState>, id: String) -> Result<(), PlatformError> {
    state
        .platform()?
        .library()
        .delete_scenario(&id)
        .map_err(err)
}

#[tauri::command]
fn save_comparison(
    state: State<AppState>,
    name: String,
    notes: String,
    run_ids: Vec<String>,
) -> Result<SavedComparison, PlatformError> {
    state
        .platform()?
        .library()
        .save_comparison(&name, &notes, run_ids)
        .map_err(err)
}

#[tauri::command]
fn list_comparisons(state: State<AppState>) -> Result<Vec<SavedComparison>, PlatformError> {
    Ok(state.platform()?.library().list_comparisons())
}

#[tauri::command]
fn delete_comparison(state: State<AppState>, id: String) -> Result<(), PlatformError> {
    state
        .platform()?
        .library()
        .delete_comparison(&id)
        .map_err(err)
}

#[tauri::command]
fn get_prefs(state: State<AppState>) -> Value {
    fs::read(&state.paths.prefs)
        .ok()
        .filter(|b| b.len() <= MAX_PREFS_BYTES)
        .and_then(|b| serde_json::from_slice::<Value>(&b).ok())
        .filter(Value::is_object)
        .unwrap_or_else(|| json!({}))
}

#[tauri::command]
fn set_prefs(state: State<AppState>, prefs: Value) -> Result<(), PlatformError> {
    if !prefs.is_object() {
        return Err(PlatformError::Invalid(
            "preferences must be an object".into(),
        ));
    }
    let bytes = serde_json::to_vec_pretty(&prefs).map_err(err)?;
    if bytes.len() > MAX_PREFS_BYTES {
        return Err(PlatformError::Invalid("preferences are too large".into()));
    }
    if let Some(dir) = state.paths.prefs.parent() {
        fs::create_dir_all(dir).map_err(err)?;
    }
    vv_platform::library::write_atomic(&state.paths.prefs, &bytes).map_err(err)
}

#[tauri::command]
fn log_ui_error(state: State<AppState>, message: String) {
    let message: String = message.chars().take(2000).collect();
    log_line(&state.paths.log, &format!("ui: {message}"));
}

// ---------------------------------------------------------------------------------- startup

fn env_dirs(name: &str) -> Vec<PathBuf> {
    std::env::var_os(name)
        .map(|v| std::env::split_paths(&v).collect())
        .unwrap_or_default()
}

fn discovery_paths(app: &tauri::App, library: &Path) -> discovery::DiscoveryPaths {
    let res = app.path().resource_dir().unwrap_or_default();
    discovery::DiscoveryPaths {
        engine: std::env::var_os("VVLAB_EXEC")
            .map(PathBuf::from)
            .unwrap_or_else(|| res.join("engines").join("vv-exec.exe")),
        claims: std::env::var_os("VVLAB_CLAIMS")
            .map(PathBuf::from)
            .unwrap_or_else(|| res.join("discovery").join("claims")),
        investigations: library.join("investigations"),
        evidence: std::env::var_os("VVLAB_EVIDENCE")
            .map(PathBuf::from)
            .unwrap_or_else(|| res.join("discovery").join("evidence")),
    }
}

/// The research library of this identity when `VVLAB_LIBRARY` does not name one. A development build
/// always has the variable: the guard refuses it otherwise.
fn default_library(identifier: &str, documents: Option<PathBuf>) -> PathBuf {
    let folder = guard::Installed::of(identifier)
        .unwrap_or(guard::Installed::Release)
        .library_folder();
    documents.unwrap_or_default().join(folder)
}

fn resolve_paths(app: &tauri::App) -> Paths {
    let resolver = app.path();
    let mut domains = env_dirs("VVLAB_DOMAINS");
    if domains.is_empty()
        && let Ok(res) = resolver.resource_dir()
    {
        domains.push(res.join("domains"));
    }
    domains.extend(env_dirs("VVLAB_EXTRA_DOMAINS"));
    let library = std::env::var_os("VVLAB_LIBRARY")
        .map(PathBuf::from)
        .unwrap_or_else(|| default_library(&app.config().identifier, resolver.document_dir().ok()));
    // VVLAB_CONFIG puts preferences and the log in one folder, so tests never touch a real profile.
    let override_config = std::env::var_os("VVLAB_CONFIG").map(PathBuf::from);
    let config = override_config.clone().unwrap_or_else(|| {
        resolver
            .app_config_dir()
            .unwrap_or_else(|_| library.join(".config"))
    });
    let log = override_config
        .or_else(|| resolver.app_log_dir().ok())
        .unwrap_or_else(|| config.clone())
        .join("studio.log");
    Paths {
        domains,
        library,
        prefs: config.join("preferences.json"),
        log,
    }
}

/// Environment packs: `VVLAB_ENVIRONMENTS` (one or more folders) replaces the bundled folder, for
/// tests and development; imported packs live in the library.
fn geo_paths(app: &tauri::App, library: &Path) -> geo::GeoPaths {
    let mut bundled = env_dirs("VVLAB_ENVIRONMENTS");
    if bundled.is_empty()
        && let Ok(res) = app.path().resource_dir()
    {
        bundled.push(res.join("environments"));
    }
    geo::GeoPaths {
        bundled,
        imported: library.join("environments"),
    }
}

fn check(name: impl Into<String>, pass: bool, detail: Value) -> Value {
    json!({ "check": name.into(), "pass": pass, "detail": detail })
}

/// Headless acceptance check used on clean machines: no window, a JSON report, an exit status.
fn self_test(report_path: &Path) -> i32 {
    if let Err(why) = vv_platform::stream_guard::check_execution() {
        eprintln!("{why}");
        return 3;
    }
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .unwrap_or_default();
    let mut domains = env_dirs("VVLAB_DOMAINS");
    if domains.is_empty() {
        domains.push(exe_dir.join("domains"));
    }
    let library = std::env::var_os("VVLAB_LIBRARY")
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::temp_dir().join("vv-lab-self-test-library"));
    let mut checks: Vec<Value> = Vec::new();
    let mut ok = true;
    match Platform::start(&domains, &library, VERSION) {
        Err(e) => {
            ok = false;
            checks.push(check("platform start", false, json!(e)));
        }
        Ok((p, start)) => {
            checks.push(check("platform start", true, json!(start)));
            for info in p.domains() {
                let id = info.manifest.id.clone();
                let Some(catalog) = info.catalog else {
                    ok = false;
                    checks.push(check(format!("{id} catalog"), false, json!(info.error)));
                    continue;
                };
                let first = catalog
                    .demos
                    .iter()
                    .flat_map(|d| d.requests.first())
                    .next()
                    .cloned();
                let Some(request) = first else {
                    let pass = !info.manifest.user_facing;
                    ok &= pass;
                    checks.push(check(
                        format!("{id} has a demonstration"),
                        pass,
                        json!("none"),
                    ));
                    continue;
                };
                let name = format!("{id} demonstration runs and replays");
                match p
                    .run(&request)
                    .and_then(|o| p.replay(&o.run_id).map(|r| (o, r)))
                {
                    Ok((o, r)) => {
                        let pass = r.status == "verified";
                        ok &= pass;
                        checks.push(check(
                            name,
                            pass,
                            json!({ "run_id": o.run_id, "outcome": o.meta.summary.outcome_code,
                                    "safety": o.meta.summary.safety_status, "replay": r.status }),
                        ));
                    }
                    Err(e) => {
                        ok = false;
                        checks.push(check(name, false, json!(e.to_string())));
                    }
                }
            }
        }
    }
    // Discovery Lab: the bundled engine reads and validates every bundled claim. A full
    // investigation is left to the UI test; it would take the self-test from seconds to minutes.
    let engine = std::env::var_os("VVLAB_EXEC")
        .map(PathBuf::from)
        .unwrap_or_else(|| exe_dir.join("engines").join("vv-exec.exe"));
    let claims = std::env::var_os("VVLAB_CLAIMS")
        .map(PathBuf::from)
        .unwrap_or_else(|| exe_dir.join("discovery").join("claims"));
    let found = discovery::self_check(&engine, &claims);
    for (name, pass, detail) in found {
        ok &= pass;
        checks.push(check(name, pass, detail));
    }
    // Geographic environments (M16): every bundled pack validates, check points included.
    let mut env_roots = env_dirs("VVLAB_ENVIRONMENTS");
    if env_roots.is_empty() {
        env_roots.push(exe_dir.join("environments"));
    }
    for root in env_roots {
        let (good, bad) = vv_geo::environment::discover(&root);
        let pass = !good.is_empty() && bad.is_empty();
        ok &= pass;
        checks.push(check(
            "environment packs",
            pass,
            json!({
                "accepted": good.iter().map(|e| json!({"id": e.id, "bytes": e.bytes(), "worst_check_m": e.worst_check_m()})).collect::<Vec<_>>(),
                "rejected": bad.iter().map(|(f, r)| json!({"folder": f, "reason": r})).collect::<Vec<_>>(),
            }),
        ));
    }
    let report = json!({ "schema": "vv-studio-self-test.v1", "version": VERSION, "pass": ok, "checks": checks });
    let _ = fs::write(
        report_path,
        serde_json::to_vec_pretty(&report).unwrap_or_default(),
    );
    if ok { 0 } else { 1 }
}

fn main() {
    // The runtime guard comes first: before --self-test, Tauri, WebView2 or anything that reads or
    // writes data. `generate_context!` only builds the compiled-in configuration in memory (it writes
    // nothing), so the identifier can be read from it first. The release identifier skips the guard;
    // every other build needs the launch token of the authorised launcher (see `guard.rs`).
    let context: tauri::Context<tauri::Wry> = tauri::generate_context!();
    let identifier = context.config().identifier.clone();
    let args: Vec<String> = std::env::args().collect();
    guard::enforce(&identifier, &args);
    let development = guard::Installed::of(&identifier).is_none();
    if args.get(1).map(String::as_str) == Some("--self-test") {
        let path = args
            .get(2)
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from("self-test.json"));
        std::process::exit(self_test(&path));
    }
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.unminimize();
                let _ = w.show();
                let _ = w.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .setup(move |app| {
            let paths = resolve_paths(app);
            log_line(&paths.log, &format!("start {VERSION}"));
            let disc = discovery::Discovery::new(discovery_paths(app, &paths.library));
            log_line(
                &paths.log,
                &format!("engine {}", disc.paths.engine.display()),
            );
            let geo = Arc::new(geo::Geo::new(geo_paths(app, &paths.library)));
            // VVLAB_MODULES replaces the modules folder, for development identities only (the guard
            // has checked it lies in the launch token's folder): the module is an executable the
            // Studio launches, so the installed Studio, which has the release identifier, never takes
            // its location from the environment. It is keyed on the identity, not on the build profile.
            let modules_root = development
                .then(|| std::env::var_os("VVLAB_MODULES"))
                .flatten()
                .map(PathBuf::from)
                .or_else(|| {
                    app.path()
                        .app_local_data_dir()
                        .ok()
                        .map(|d| d.join("modules"))
                })
                .unwrap_or_else(|| paths.library.join(".modules"));
            app.manage(horizon::Horizon::new(
                development,
                std::env::var_os(horizon::ENV_LAUNCHER),
                std::env::var_os(horizon::ENV_PYTHON),
                modules_root.join("horizon"),
            ));
            app.manage(AppState {
                geo,
                modules: modules::Modules::new(modules_root.join("cinematic")),
                discovery: disc,
                paths: paths.clone(),
                platform: RwLock::new(None),
                start: Mutex::new(None),
                exports: Mutex::new(BTreeSet::new()),
            });
            let handle = app.handle().clone();
            std::thread::spawn(move || {
                let outcome = start_platform(&paths, true);
                handle.state::<AppState>().install(outcome);
            });
            Ok(())
        })
        .on_page_load(|webview, payload| {
            if payload.event() == PageLoadEvent::Finished {
                let _ = webview.window().show();
            }
        })
        .invoke_handler(tauri::generate_handler![
            read_explore_positions,
            app_info,
            list_domains,
            restart_platform,
            validate,
            run,
            compare,
            record,
            list_runs,
            update_notes,
            replay,
            export_evidence,
            reveal,
            save_scenario,
            list_scenarios,
            delete_scenario,
            save_comparison,
            list_comparisons,
            delete_comparison,
            get_prefs,
            set_prefs,
            log_ui_error,
            discovery::list_claims,
            discovery::list_investigations,
            discovery::investigation,
            discovery::list_evidence,
            discovery::evidence_package,
            discovery::investigate,
            discovery::verify_investigation,
            discovery::cancel_investigation,
            discovery::reveal_investigation,
            geo::list_environments,
            geo::environment_file,
            geo::geo_track,
            geo::import_environment,
            packages::import_environment_package,
            geo::remove_environment,
            geo::reveal_environments,
            modules::cinematic_status,
            modules::cinematic_install_from_file,
            modules::cinematic_uninstall,
            modules::cinematic_launch,
            horizon::horizon_running,
            horizon::horizon_state,
            horizon::horizon_image,
            horizon::horizon_start,
            horizon::horizon_replay,
            horizon::horizon_graphics,
            horizon::horizon_module_status,
            horizon::horizon_module_install,
            horizon::horizon_module_uninstall,
        ])
        .build(context)
        .expect("the studio could not start")
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event
                && let Some(state) = app.try_state::<AppState>()
            {
                log_line(&state.paths.log, "exit");
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn each_installed_identity_opens_its_own_library() {
        let documents = || Some(PathBuf::from("Documents"));
        let of = |config: &str| {
            let config: Value = serde_json::from_str(config).unwrap();
            default_library(config["identifier"].as_str().unwrap(), documents())
        };
        assert_eq!(
            of(include_str!("../tauri.release.conf.json")),
            Path::new("Documents").join("VV Lab Library")
        );
        assert_eq!(
            of(include_str!("../tauri.sidebyside.conf.json")),
            Path::new("Documents").join("VV Lab Library Preview")
        );
    }
}
