//! The playable simulation (M28 "Horizon") inside the Studio: the Play page asks the launcher
//! (`horizonte28.py`) for the catalogue, the authorisation status and the recordings, and asks it
//! to start a session, a demonstration or a replay.
//!
//! The launcher comes from one of two places, decided by the compiled-in identity (the same keying
//! as the modules folder in `main.rs`):
//!
//! - the installed Studio (release identity) uses only the verified `horizon` module under
//!   `<app local data>/modules/horizon/<version>/`, with the Python inside it. It never takes a
//!   path from the environment. The module is installed, verified and swapped by `modules.rs`, and
//!   every file of it is hashed again before anything in it is started.
//! - a development Studio uses `VVLAB_HORIZON` (absolute path of the launcher) and `VVLAB_PYTHON`
//!   (absolute path of the interpreter) when the development launcher passed both, and otherwise a
//!   module installed in its own modules folder.
//!
//! With neither, every command says so and the interface offers the install instead.
//!
//! What the re-hash does not cover, as in `modules.rs`. Every file is compared with the manifest
//! before a launcher is started, but only `python.exe` stays write-locked from that check to the
//! start: the launcher, the scene, Godot, the engine and the assets can be rewritten after they
//! were hashed, by a process that can already write to the user's own data folder (and so can run
//! code as the user). The check is against the manifest, not the approved profile: a live session
//! compares the files with the profile in the launcher, a demonstration or a replay does not. The
//! `.cmd` files the owner runs from the module start the launcher without the Studio's check.
//!
//! The Studio never approves, prepares or revokes an authorisation: it shows the status and the
//! command the owner runs. The launcher is started without a shell, with a fixed argument list in
//! which every value from the web view has been validated, and with a built environment: only the
//! variables of [`INHERITED`] are passed on, `PATH` holds the Windows folders alone, and `APPDATA`
//! and `LOCALAPPDATA` are the real known folders, not the redirected ones of a development Studio
//! (the launcher derives the protected installed folders from them). One session runs at a time,
//! and none while the module's files change; whoever reads those files waits too. Closing the
//! Studio does not end a running session: its window is closed by the user.

use std::ffi::{OsStr, OsString};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex, MutexGuard, RwLock, RwLockWriteGuard, mpsc};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use serde_json::Value;
use tauri::State;
use vv_platform::PlatformError;

use crate::guard::{self, KnownFolders};
use crate::modules::{self, Kind, Modules, Status};
use crate::{AppState, blocking, err, log_line};

pub const ENV_LAUNCHER: &str = "VVLAB_HORIZON";
pub const ENV_PYTHON: &str = "VVLAB_PYTHON";
const STATE_SCHEMA: &str = "vv-horizon-state.v1";
/// Where the launcher's previews are, relative to the folder of the launcher.
const PREVIEWS: &str = "cinematic/assets/m28/previews";
const MAX_STATE_BYTES: usize = 4 * 1024 * 1024;
const MAX_STDERR_BYTES: usize = 8 * 1024;
const MAX_MESSAGE_CHARS: usize = 400;
const MAX_IMAGE_BYTES: u64 = 8 * 1024 * 1024;
/// `state` verifies the approved profile, which hashes the renderer and every asset.
const STATE_TIMEOUT: Duration = Duration::from_secs(60);
const GRAPHICS_TIMEOUT: Duration = Duration::from_secs(30);
const PRESETS: [&str; 3] = ["fluido", "equilibrado", "qualidade"];
/// Holds the session slot while the module's files change; never reported as a session.
const MODULE_CHANGE: &str = "module";
const UNAVAILABLE: &str = "the playable simulation is unavailable here";
/// The variables of the Studio's environment that Windows, Python and Godot get. Anything else is
/// left out: loaders and libraries read variables of their own (`VK_*`, `OPENSSL_*`, `SSL_*`,
/// `GODOT_*`, `PYTHON*`, ...) that would change what the verified files do. A list of what to
/// drop would have to name all of them.
const INHERITED: [&str; 29] = [
    "ALLUSERSPROFILE",
    "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)",
    "COMMONPROGRAMW6432",
    "COMPUTERNAME",
    "COMSPEC",
    "DRIVERDATA",
    "HOMEDRIVE",
    "HOMEPATH",
    "NUMBER_OF_PROCESSORS",
    "OS",
    "PATHEXT",
    "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_IDENTIFIER",
    "PROCESSOR_LEVEL",
    "PROCESSOR_REVISION",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMW6432",
    "PUBLIC",
    "SESSIONNAME",
    "SYSTEMDRIVE",
    "TEMP",
    "TMP",
    "USERDOMAIN",
    "USERDOMAIN_ROAMINGPROFILE",
    "USERNAME",
    "USERPROFILE",
];

pub const MODULE: Kind = Kind {
    manifest: "vv-horizon-module.json",
    schema: "vv-horizon-module.v1",
    id: "horizon",
    interface: "vv-horizon-launch.v1",
    name: "Horizon simulation",
    window: "simulator window",
    absent: "The Horizon simulation module is not installed. Install it with a module zip and its .sha256 file.",
    launcher: true,
};

/// The interpreter and launcher a development Studio was started with.
struct Launcher {
    python: PathBuf,
    script: PathBuf,
}

/// A launcher command that may be started, and the handle that keeps the module's executable from
/// being rewritten until it has run.
struct Ready {
    command: Command,
    locked: Option<std::fs::File>,
}

#[derive(Clone)]
pub struct Horizon {
    /// Only a development identity with both environment paths has one.
    development: Option<Arc<Launcher>>,
    module: Modules,
    /// The action of the running session, if any.
    session: Arc<Mutex<Option<&'static str>>>,
    /// Shared while the launcher is verified and runs, exclusive while the module's files change.
    files: Arc<RwLock<()>>,
}

/// What keeps the module's programs from starting while its files change.
struct Held<'a> {
    _child: MutexGuard<'a, Option<std::process::Child>>,
    _slot: Slot,
    _files: RwLockWriteGuard<'a, ()>,
}

/// Frees the session when dropped, however the session ends.
struct Slot(Arc<Mutex<Option<&'static str>>>);

impl Drop for Slot {
    fn drop(&mut self) {
        *self.0.lock().unwrap_or_else(|e| e.into_inner()) = None;
    }
}

#[derive(Serialize, Debug)]
pub struct Running {
    available: bool,
    running: bool,
    action: Option<&'static str>,
    /// The installed module's status; `null` when a development launcher is used.
    module: Option<Status>,
}

/// What the Play page chose. The launcher checks it against its catalogue.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Choice {
    vehicle: String,
    world: String,
    scenario: String,
    mode: String,
}

fn invalid(message: &str) -> PlatformError {
    PlatformError::Invalid(message.into())
}

fn absolute_file(value: Option<OsString>) -> Option<PathBuf> {
    value
        .map(PathBuf::from)
        .filter(|p| p.is_absolute() && p.is_file())
}

/// `[a-z0-9-]{1,32}`, not starting with a hyphen (which the launcher would read as an option).
fn valid_id(id: &str) -> bool {
    (1..=32).contains(&id.len())
        && !id.starts_with('-')
        && id
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

/// `(m25/|m26/|m27/|m28/|m29/|m31/)?[0-9A-Za-z-]{1,120}.jsonl`, the name not starting with a hyphen. No
/// other separator and no dot but the extension's, so no `..`.
fn valid_recording(id: &str) -> bool {
    let name = ["m25/", "m26/", "m27/", "m28/", "m29/", "m31/"]
        .iter()
        .find_map(|shelf| id.strip_prefix(shelf))
        .unwrap_or(id);
    name.strip_suffix(".jsonl").is_some_and(|stem| {
        (1..=120).contains(&stem.len())
            && !stem.starts_with('-')
            && stem.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
    })
}

fn start_args(action: &str, choice: &Choice) -> Result<(&'static str, Vec<String>), PlatformError> {
    let action = match action {
        "play" => "play",
        "demo" => "demo",
        _ => return Err(invalid("unknown action")),
    };
    let mut args = vec![action.to_string()];
    for (flag, value) in [
        ("--vehicle", &choice.vehicle),
        ("--world", &choice.world),
        ("--scenario", &choice.scenario),
        ("--mode", &choice.mode),
    ] {
        if !valid_id(value) {
            return Err(invalid("invalid choice"));
        }
        args.extend([flag.to_string(), value.clone()]);
    }
    Ok((action, args))
}

fn replay_args(id: &str) -> Result<Vec<String>, PlatformError> {
    if !valid_recording(id) {
        return Err(invalid("invalid recording"));
    }
    Ok(vec!["replay".into(), "--recording".into(), id.into()])
}

fn graphics_args(preset: &str) -> Result<Vec<String>, PlatformError> {
    if !PRESETS.contains(&preset) {
        return Err(invalid("invalid graphics preset"));
    }
    Ok(vec!["graphics".into(), "--preset".into(), preset.into()])
}

/// The environment of the launcher, built from the Studio's own. Refuses when the real folders
/// cannot be read: a child with the redirected ones could not tell which folders are installed.
fn child_env(
    inherited: impl IntoIterator<Item = (OsString, OsString)>,
    known: &KnownFolders,
    windows: Option<String>,
) -> Result<Vec<(OsString, OsString)>, PlatformError> {
    let (Some(roaming), Some(local), Some(windows)) =
        (&known.roaming_app_data, &known.local_app_data, windows)
    else {
        return Err(PlatformError::Io(
            "the real Windows and application data folders could not be read".into(),
        ));
    };
    let allowed = |name: &OsStr| {
        let name = name.to_string_lossy();
        INHERITED.iter().any(|a| a.eq_ignore_ascii_case(&name))
    };
    let mut env: Vec<(OsString, OsString)> =
        inherited.into_iter().filter(|(k, _)| allowed(k)).collect();
    // Built, not inherited: a folder the user can write to must not lend the programs a library.
    let mut path = Path::new(&windows).join("System32").into_os_string();
    path.push(";");
    path.push(&windows);
    env.push(("PATH".into(), path));
    env.push(("SystemRoot".into(), windows.clone().into()));
    env.push(("windir".into(), windows.into()));
    env.push(("APPDATA".into(), roaming.into()));
    env.push(("LOCALAPPDATA".into(), local.into()));
    // Its messages are not ASCII; a pipe would otherwise use the ANSI code page.
    env.push(("PYTHONIOENCODING".into(), "utf-8".into()));
    Ok(env)
}

/// `<python> <flags> <script> <args>` with the built environment, in the script's folder.
fn command(
    python: &Path,
    flags: &[&str],
    script: &Path,
    args: &[String],
) -> Result<Command, PlatformError> {
    let env = child_env(
        std::env::vars_os(),
        &guard::real_known_folders(),
        guard::windows_folder(),
    )?;
    let mut cmd = Command::new(python);
    cmd.args(flags).arg(script).args(args).env_clear().envs(env);
    if let Some(dir) = script.parent() {
        cmd.current_dir(dir);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    Ok(cmd)
}

/// The first `cap` bytes of a stream and whether there were more; the rest is drained so that the
/// writer never blocks.
fn read_capped(mut from: impl Read, cap: usize) -> (Vec<u8>, bool) {
    let mut out = Vec::new();
    let _ = (&mut from).take(cap as u64).read_to_end(&mut out);
    let more = std::io::copy(&mut from, &mut std::io::sink()).unwrap_or(0) > 0;
    (out, more)
}

/// The last `cap` bytes of a stream.
fn read_tail(mut from: impl Read, cap: usize) -> Vec<u8> {
    let mut tail = Vec::new();
    let mut chunk = [0u8; 4096];
    while let Ok(n) = from.read(&mut chunk) {
        if n == 0 {
            break;
        }
        tail.extend_from_slice(&chunk[..n]);
        if tail.len() > cap {
            tail.drain(..tail.len() - cap);
        }
    }
    tail
}

/// The launcher's message for a failure: the last non-empty line of its standard error.
fn failure(code: Option<i32>, stderr: &[u8]) -> PlatformError {
    let text = String::from_utf8_lossy(stderr);
    let line = text.lines().rev().map(str::trim).find(|l| !l.is_empty());
    PlatformError::Host(match line {
        Some(l) => l.chars().take(MAX_MESSAGE_CHARS).collect(),
        None => match code {
            Some(c) => format!("the launcher ended with code {c}"),
            None => "the launcher was ended".into(),
        },
    })
}

/// Runs a command to its end and returns at most `cap` bytes of its standard output. With a
/// timeout, a child that does not end is killed.
fn run_child(
    mut cmd: Command,
    cap: usize,
    timeout: Option<Duration>,
) -> Result<Vec<u8>, PlatformError> {
    let mut child = cmd
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| PlatformError::Io(format!("the launcher could not be started: {e}")))?;
    let (out_tx, out_rx) = mpsc::channel();
    let (err_tx, err_rx) = mpsc::channel();
    if let Some(stream) = child.stdout.take() {
        std::thread::spawn(move || out_tx.send(read_capped(stream, cap)));
    }
    if let Some(stream) = child.stderr.take() {
        std::thread::spawn(move || err_tx.send(read_tail(stream, MAX_STDERR_BYTES)));
    }
    let status = match timeout {
        None => child.wait().map_err(err)?,
        Some(limit) => {
            let deadline = Instant::now() + limit;
            loop {
                if let Some(status) = child.try_wait().map_err(err)? {
                    break status;
                }
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(PlatformError::Host(format!(
                        "the launcher did not answer within {} s",
                        limit.as_secs()
                    )));
                }
                std::thread::sleep(Duration::from_millis(20));
            }
        }
    };
    // Bounded: a process the child left behind could still hold the pipes.
    let wait = Duration::from_secs(2);
    let stderr = err_rx.recv_timeout(wait).unwrap_or_default();
    if !status.success() {
        return Err(failure(status.code(), &stderr));
    }
    let (stdout, truncated) = out_rx
        .recv_timeout(wait)
        .map_err(|_| PlatformError::Host("the launcher's answer could not be read".into()))?;
    if truncated && cap > 0 {
        return Err(PlatformError::Host(
            "the launcher's answer is too large".into(),
        ));
    }
    Ok(stdout)
}

fn parse_state(stdout: &[u8]) -> Result<Value, PlatformError> {
    let text = String::from_utf8_lossy(stdout);
    let line = text.lines().rev().find(|l| !l.trim().is_empty());
    let value: Value = line
        .and_then(|l| serde_json::from_str(l).ok())
        .ok_or_else(|| PlatformError::Host("the launcher did not report its state".into()))?;
    if value["schema"] != STATE_SCHEMA {
        return Err(PlatformError::Host(
            "the launcher reported a state this Studio does not read".into(),
        ));
    }
    Ok(value)
}

/// A preview of the launcher's own folder: `<kind>-<id>.jpg`, a JPEG that resolves inside it.
fn read_image(script: &Path, kind: &str, id: &str) -> Result<Vec<u8>, PlatformError> {
    if !matches!(kind, "vehicle" | "world") || !valid_id(id) {
        return Err(invalid("invalid preview"));
    }
    let missing = || PlatformError::NotFound("no preview".into());
    let folder = script.parent().ok_or_else(missing)?.join(PREVIEWS);
    let folder = std::fs::canonicalize(folder).map_err(|_| missing())?;
    let file =
        std::fs::canonicalize(folder.join(format!("{kind}-{id}.jpg"))).map_err(|_| missing())?;
    if file.parent() != Some(folder.as_path()) {
        return Err(invalid("the preview is outside the previews folder"));
    }
    let mut bytes = Vec::new();
    std::fs::File::open(&file)
        .map_err(|_| missing())?
        .take(MAX_IMAGE_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(err)?;
    jpeg(bytes)
}

fn jpeg(bytes: Vec<u8>) -> Result<Vec<u8>, PlatformError> {
    if bytes.len() as u64 > MAX_IMAGE_BYTES || !bytes.starts_with(&[0xff, 0xd8, 0xff]) {
        return Err(invalid("the preview is not a JPEG of an accepted size"));
    }
    Ok(bytes)
}

impl Horizon {
    /// `module_root` is `<modules>/horizon`. The environment paths count only for a development
    /// identity.
    pub fn new(
        development: bool,
        launcher: Option<OsString>,
        python: Option<OsString>,
        module_root: PathBuf,
    ) -> Self {
        let development = match (development, absolute_file(launcher), absolute_file(python)) {
            (true, Some(script), Some(python)) if script.extension().is_some_and(|e| e == "py") => {
                Some(Arc::new(Launcher { python, script }))
            }
            _ => None,
        };
        Self {
            development,
            module: Modules::of(&MODULE, module_root),
            session: Arc::default(),
            files: Arc::default(),
        }
    }

    /// The module status. It reads every file when the manifest changed, so it waits for an
    /// install or removal, and one waits for it, instead of failing on a file it holds open.
    fn module_status(&self) -> Status {
        let _files = self.files.read().unwrap_or_else(|e| e.into_inner());
        self.module.status()
    }

    fn running(&self) -> Running {
        let module = self.development.is_none().then(|| self.module_status());
        let action = self
            .session
            .lock()
            .ok()
            .and_then(|s| *s)
            .filter(|a| *a != MODULE_CHANGE);
        Running {
            available: module.as_ref().is_none_or(|s| s.verified),
            running: action.is_some(),
            action,
            module,
        }
    }

    /// The command for `args`, verified when it comes from the module. `fresh_cache` is for the
    /// holder of the session slot only (see `Modules::installed`).
    fn ready(&self, args: &[String], fresh_cache: bool) -> Result<Ready, PlatformError> {
        if let Some(launcher) = &self.development {
            return Ok(Ready {
                command: command(&launcher.python, &["-B"], &launcher.script, args)?,
                locked: None,
            });
        }
        if !self.module.present() {
            return Err(PlatformError::NotFound(UNAVAILABLE.into()));
        }
        let installed = self.module.installed(fresh_cache)?;
        let script = installed
            .launcher
            .as_deref()
            .ok_or_else(|| invalid("the module names no launcher"))?;
        // The embedded Python is isolated: UTF-8 comes from the flag, not from the environment.
        let command = command(&installed.exe, &["-I", "-X", "utf8", "-B"], script, args)?;
        Ok(Ready {
            command,
            locked: Some(installed.lock_executable()?),
        })
    }

    /// Verifies and runs the launcher to its end. The module cannot change meanwhile.
    fn run(
        &self,
        args: &[String],
        cap: usize,
        timeout: Option<Duration>,
        fresh_cache: bool,
    ) -> Result<Vec<u8>, PlatformError> {
        let _files = self.files.read().unwrap_or_else(|e| e.into_inner());
        let Ready { command, locked } = self.ready(args, fresh_cache)?;
        let out = run_child(command, cap, timeout);
        drop(locked);
        out
    }

    fn image(&self, kind: &str, id: &str) -> Result<Vec<u8>, PlatformError> {
        if let Some(launcher) = &self.development {
            return read_image(&launcher.script, kind, id);
        }
        if !matches!(kind, "vehicle" | "world") || !valid_id(id) {
            return Err(invalid("invalid preview"));
        }
        // Held to the end of the read; `module_status` would take it a second time.
        let _files = self.files.read().unwrap_or_else(|e| e.into_inner());
        if !self.module.status().verified {
            return Err(PlatformError::NotFound(UNAVAILABLE.into()));
        }
        let path = format!("desktop/{PREVIEWS}/{kind}-{id}.jpg");
        jpeg(self.module.read_listed(&path, MAX_IMAGE_BYTES)?)
    }

    fn reserve(&self, action: &'static str) -> Result<Slot, PlatformError> {
        let mut current = self.session.lock().map_err(err)?;
        match *current {
            Some(MODULE_CHANGE) => Err(invalid(
                "the simulation module is being installed or removed",
            )),
            Some(_) => Err(invalid(
                "a session is already running; close the simulator window first",
            )),
            None => {
                *current = Some(action);
                Ok(Slot(self.session.clone()))
            }
        }
    }

    /// Runs one session to the end of its window, holding the only session slot.
    async fn session(&self, action: &'static str, args: Vec<String>) -> Result<(), PlatformError> {
        let slot = self.reserve(action)?;
        let horizon = self.clone();
        blocking(move || {
            let _slot = slot;
            horizon.run(&args, 0, None, true).map(|_| ())
        })
        .await
    }

    /// Refuses a change of the module while a session runs.
    fn idle(&self) -> Result<(), PlatformError> {
        self.reserve(MODULE_CHANGE).map(|_| ())
    }

    /// Taken for a swap or a removal: no session starts and no launcher is verified or running
    /// until it is dropped. The child lock also stops the status check from moving files back.
    fn hold(&self) -> Result<Held<'_>, PlatformError> {
        let child = self.module.child.lock().map_err(err)?;
        let slot = self.reserve(MODULE_CHANGE)?;
        Ok(Held {
            _child: child,
            _slot: slot,
            _files: self.files.write().unwrap_or_else(|e| e.into_inner()),
        })
    }

    fn uninstall(&self) -> Result<Status, PlatformError> {
        let _op = self.module.begin_op()?;
        let _held = self.hold()?;
        self.module.remove_whole()
    }
}

// ---------------------------------------------------------------------------------- commands

/// Starts nothing. The interface uses it to show the page and to follow a session. The module is
/// hashed only when its manifest changed since the last successful check.
#[tauri::command]
pub async fn horizon_running(state: State<'_, Horizon>) -> Result<Running, PlatformError> {
    let horizon = state.inner().clone();
    blocking(move || Ok(horizon.running())).await
}

#[tauri::command]
pub async fn horizon_state(state: State<'_, Horizon>) -> Result<Value, PlatformError> {
    let horizon = state.inner().clone();
    blocking(move || {
        let out = horizon.run(
            &["state".into()],
            MAX_STATE_BYTES,
            Some(STATE_TIMEOUT),
            false,
        )?;
        parse_state(&out)
    })
    .await
}

#[tauri::command]
pub async fn horizon_image(
    state: State<'_, Horizon>,
    kind: String,
    id: String,
) -> Result<tauri::ipc::Response, PlatformError> {
    let horizon = state.inner().clone();
    let bytes = blocking(move || horizon.image(&kind, &id)).await?;
    Ok(tauri::ipc::Response::new(bytes))
}

/// `play` or `demo`; resolves when the simulator window closes.
#[tauri::command]
pub async fn horizon_start(
    state: State<'_, Horizon>,
    action: String,
    choice: Choice,
) -> Result<(), PlatformError> {
    let (action, args) = start_args(&action, &choice)?;
    state.session(action, args).await
}

#[tauri::command]
pub async fn horizon_replay(state: State<'_, Horizon>, id: String) -> Result<(), PlatformError> {
    let args = replay_args(&id)?;
    state.session("replay", args).await
}

#[tauri::command]
pub async fn horizon_graphics(
    state: State<'_, Horizon>,
    preset: String,
) -> Result<(), PlatformError> {
    let args = graphics_args(&preset)?;
    let horizon = state.inner().clone();
    blocking(move || {
        horizon
            .run(&args, 0, Some(GRAPHICS_TIMEOUT), false)
            .map(|_| ())
    })
    .await
}

#[tauri::command]
pub async fn horizon_module_status(state: State<'_, Horizon>) -> Result<Status, PlatformError> {
    let horizon = state.inner().clone();
    blocking(move || Ok(horizon.module_status())).await
}

/// `null` when the user cancels the picker or the confirmation.
#[tauri::command]
pub async fn horizon_module_install(
    app: tauri::AppHandle,
    state: State<'_, Horizon>,
    studio: State<'_, AppState>,
) -> Result<Option<Status>, PlatformError> {
    let horizon = state.inner().clone();
    let log = studio.paths.log.clone();
    blocking(move || {
        modules::install_from_file(&app, &horizon.module, &log, &|| horizon.idle(), &|| {
            horizon.hold()
        })
    })
    .await
}

#[tauri::command]
pub async fn horizon_module_uninstall(
    state: State<'_, Horizon>,
    studio: State<'_, AppState>,
) -> Result<Status, PlatformError> {
    let horizon = state.inner().clone();
    let log = studio.paths.log.clone();
    blocking(move || {
        let status = horizon.uninstall()?;
        log_line(&log, "horizon module uninstalled");
        Ok(status)
    })
    .await
}

#[cfg(test)]
mod tests {
    use super::*;
    use sha2::{Digest, Sha256};
    use std::fs;

    fn scratch(tag: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("vv-horizon-test-{}-{tag}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    fn choice() -> Choice {
        Choice {
            vehicle: "lrv".into(),
            world: "lua".into(),
            scenario: "night".into(),
            mode: "assist".into(),
        }
    }

    #[test]
    fn ids_are_strict() {
        for good in ["a", "rover", "engine-out", "m28", &"a".repeat(32)] {
            assert!(valid_id(good), "{good}");
        }
        for bad in [
            "",
            "-x",
            "--help",
            "Rover",
            "a b",
            "a/b",
            "a\\b",
            "..",
            "a.b",
            "é",
            "a\n",
            &"a".repeat(33),
        ] {
            assert!(!valid_id(bad), "{bad}");
        }
    }

    #[test]
    fn recording_names_are_strict() {
        for good in [
            "a.jsonl",
            "2026-12-23T16-42-44-sal-rover-0a1b2c3d.jsonl",
            "m25/2026-01-01T00-00-00.jsonl",
            "m26/x.jsonl",
            "m28/x.jsonl",
            "m29/x.jsonl",
            "m31/x.jsonl",
        ] {
            assert!(valid_recording(good), "{good}");
        }
        let long = format!("{}.jsonl", "a".repeat(121));
        for bad in [
            "",
            ".jsonl",
            "a",
            "a.json",
            "../a.jsonl",
            "m25/../a.jsonl",
            "m24/a.jsonl",
            "m25/m26/a.jsonl",
            "m32/a.jsonl",
            "m28/m28/a.jsonl",
            "a/b.jsonl",
            "a\\b.jsonl",
            "C:a.jsonl",
            "a..jsonl",
            "-a.jsonl",
            "a b.jsonl",
            &long,
        ] {
            assert!(!valid_recording(bad), "{bad}");
        }
    }

    #[test]
    fn argument_lists_are_fixed() {
        let (action, args) = start_args("demo", &choice()).unwrap();
        assert_eq!(action, "demo");
        assert_eq!(
            args,
            [
                "demo",
                "--vehicle",
                "lrv",
                "--world",
                "lua",
                "--scenario",
                "night",
                "--mode",
                "assist"
            ]
        );
        for action in ["replay", "approve", "revoke", "prepare", "", "play "] {
            assert!(start_args(action, &choice()).is_err(), "{action}");
        }
        let mut c = choice();
        c.world = "lua --x".into();
        assert!(start_args("play", &c).is_err());
        assert_eq!(
            replay_args("m26/a.jsonl").unwrap(),
            ["replay", "--recording", "m26/a.jsonl"]
        );
        assert!(replay_args("../a.jsonl").is_err());
        assert_eq!(
            graphics_args("fluido").unwrap(),
            ["graphics", "--preset", "fluido"]
        );
        assert!(graphics_args("ultra").is_err());
    }

    #[test]
    fn a_choice_with_another_field_is_refused() {
        let extra = r#"{"vehicle":"a","world":"b","scenario":"c","mode":"d","more":"e"}"#;
        assert!(serde_json::from_str::<Choice>(extra).is_err());
    }

    #[test]
    fn the_child_gets_the_real_folders_and_none_of_the_studio_variables() {
        let inherited = [
            ("PATH", "p"),
            ("APPDATA", "C:\\token\\appdata"),
            ("LocalAppData", "C:\\token\\localappdata"),
            ("VVLAB_DEV_NONCE", "n"),
            ("vvlab_horizon", "h"),
            ("VV28_TOKEN", "t"),
            ("WEBVIEW2_USER_DATA_FOLDER", "w"),
            ("PYTHONPATH", "x"),
            ("PYTHONHOME", "x"),
            ("VK_ICD_FILENAMES", "x"),
            ("VK_ADD_LAYER_PATH", "x"),
            ("OPENSSL_CONF", "x"),
            ("OPENSSL_MODULES", "x"),
            ("SSL_CERT_FILE", "x"),
            ("GODOT_EDITOR_PATH", "x"),
            ("SOMETHING_NEW", "x"),
            ("UserProfile", "C:\\U"),
            ("SystemRoot", "C:\\Elsewhere"),
            ("temp", "C:\\T"),
        ]
        .map(|(k, v)| (OsString::from(k), OsString::from(v)));
        let known = KnownFolders {
            roaming_app_data: Some("C:\\U\\AppData\\Roaming".into()),
            local_app_data: Some("C:\\U\\AppData\\Local".into()),
            ..KnownFolders::default()
        };
        let env: Vec<(String, String)> = child_env(inherited.clone(), &known, Some("C:\\W".into()))
            .unwrap()
            .into_iter()
            .map(|(k, v)| (k.into_string().unwrap(), v.into_string().unwrap()))
            .collect();
        let pair = |k: &str, v: &str| (k.to_string(), v.to_string());
        assert_eq!(
            env,
            [
                pair("UserProfile", "C:\\U"),
                pair("temp", "C:\\T"),
                pair(
                    "PATH",
                    &format!("{};C:\\W", Path::new("C:\\W").join("System32").display())
                ),
                pair("SystemRoot", "C:\\W"),
                pair("windir", "C:\\W"),
                pair("APPDATA", "C:\\U\\AppData\\Roaming"),
                pair("LOCALAPPDATA", "C:\\U\\AppData\\Local"),
                pair("PYTHONIOENCODING", "utf-8"),
            ]
        );
        assert!(child_env(inherited.clone(), &known, None).is_err());
        assert!(child_env(inherited, &KnownFolders::default(), Some("C:\\W".into())).is_err());
    }

    fn new(
        development: bool,
        launcher: Option<&Path>,
        python: Option<&Path>,
        module_root: &Path,
    ) -> Horizon {
        let os = |p: Option<&Path>| p.map(|p| p.as_os_str().to_owned());
        Horizon::new(
            development,
            os(launcher),
            os(python),
            module_root.to_path_buf(),
        )
    }

    const JPEG: &[u8] = &[0xff, 0xd8, 0xff, 0xe0, 0, 0];
    const PREVIEW: &str = "desktop/cinematic/assets/m28/previews/world-sal.jpg";
    const SCRIPT: &str = "desktop/horizonte28.py";
    const FILES: &[(&str, &[u8])] = &[
        ("python/python.exe", b"MZ fake python"),
        (SCRIPT, b"print()\n"),
        ("desktop/cinematic/project.godot", b"config_version=5\n"),
        (PREVIEW, JPEG),
    ];

    /// A module zip and its `.sha256` beside it, as `package_horizon.py` lays them out.
    fn module_zip(dir: &Path, tweak: impl Fn(&mut Value)) -> PathBuf {
        use std::io::Write;
        let sha = |b: &[u8]| format!("{:x}", Sha256::digest(b));
        let files: Vec<Value> = FILES
            .iter()
            .map(|(p, b)| serde_json::json!({"path": p, "bytes": b.len(), "sha256": sha(b)}))
            .collect();
        let mut manifest = serde_json::json!({
            "schema": MODULE.schema, "module": MODULE.id, "version": "0.1.0",
            "studio_contract": {"interface": MODULE.interface},
            "godot": {"version": "4.7.2-stable"},
            "entry": {"exe": "python/python.exe", "project": "desktop/cinematic", "launcher": SCRIPT},
            "disk_bytes": FILES.iter().map(|f| f.1.len()).sum::<usize>(),
            "files": files,
        });
        tweak(&mut manifest);
        let path = dir.join("m.zip");
        let mut zip = zip::ZipWriter::new(fs::File::create(&path).unwrap());
        let options = zip::write::SimpleFileOptions::default();
        zip.start_file(MODULE.manifest, options).unwrap();
        zip.write_all(manifest.to_string().as_bytes()).unwrap();
        for (name, bytes) in FILES {
            zip.start_file(*name, options).unwrap();
            zip.write_all(bytes).unwrap();
        }
        zip.finish().unwrap();
        fs::write(dir.join("m.zip.sha256"), sha(&fs::read(&path).unwrap())).unwrap();
        path
    }

    fn install(root: &Path, zip: &Path) -> Result<Status, PlatformError> {
        modules::install_as(&MODULE, root, zip, &|_| Ok(true)).map(|s| s.expect("not cancelled"))
    }

    /// A scratch folder with the module installed: `(scratch, module root, version folder)`.
    fn installed(tag: &str) -> (PathBuf, PathBuf, PathBuf) {
        let dir = scratch(tag);
        let root = dir.join("modules").join("horizon");
        let status = install(&root, &module_zip(&dir, |_| {})).unwrap();
        assert!(status.verified, "{status:?}");
        let version = root.join("0.1.0");
        (dir, root, version)
    }

    fn arguments(ready: &Ready) -> Vec<PathBuf> {
        ready.command.get_args().map(PathBuf::from).collect()
    }

    /// Environment paths that exist, as a hostile environment would pass them.
    fn outside(dir: &Path) -> (PathBuf, PathBuf) {
        let (script, python) = (dir.join("horizonte28.py"), dir.join("python.exe"));
        fs::write(&script, "").unwrap();
        fs::write(&python, "MZ other").unwrap();
        (script, python)
    }

    #[test]
    fn the_environment_counts_only_for_a_development_identity_with_both_paths() {
        let dir = scratch("identity");
        let (script, python) = outside(&dir);
        let root = dir.join("modules").join("horizon");
        let dev = new(true, Some(&script), Some(&python), &root);
        let ready = dev.ready(&["state".into()], false).unwrap();
        assert_eq!(ready.command.get_program(), python.as_os_str());
        assert_eq!(
            arguments(&ready),
            ["-B".into(), script.clone(), "state".into()]
        );
        assert!(ready.locked.is_none());
        let running = dev.running();
        assert!(running.available && running.module.is_none());

        let relative = Path::new("horizonte28.py");
        let gone = dir.join("gone.py");
        for unavailable in [
            new(false, Some(&script), Some(&python), &root),
            new(true, None, Some(&python), &root),
            new(true, Some(&script), None, &root),
            new(true, Some(relative), Some(&python), &root),
            new(true, Some(&script), Some(Path::new("python")), &root),
            new(true, Some(&gone), Some(&python), &root),
            new(true, Some(&python), Some(&python), &root),
            new(true, Some(&dir), Some(&python), &root),
        ] {
            let error = unavailable.ready(&["state".into()], false).err().unwrap();
            assert!(error.to_string().contains("unavailable"), "{error}");
            let running = unavailable.running();
            assert!(!running.available && !running.running);
            assert!(!running.module.unwrap().installed);
            assert!(unavailable.image("world", "sal").is_err());
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[cfg(windows)]
    #[test]
    fn the_release_identity_starts_only_what_is_in_the_verified_module() {
        let (dir, root, version) = installed("release");
        let (script, python) = outside(&dir);
        let release = new(false, Some(&script), Some(&python), &root);
        assert!(release.running().available);
        let ready = release.ready(&["state".into()], false).unwrap();
        assert_eq!(
            Path::new(ready.command.get_program()),
            version.join("python/python.exe")
        );
        assert_eq!(
            arguments(&ready),
            [
                "-I".into(),
                "-X".into(),
                "utf8".into(),
                "-B".into(),
                version.join(SCRIPT),
                "state".into()
            ]
        );
        assert_eq!(
            ready.command.get_current_dir().unwrap(),
            version.join("desktop")
        );
        // The interpreter cannot be rewritten while the command waits to be started.
        assert!(ready.locked.is_some());
        assert!(fs::write(version.join("python/python.exe"), "MZ evil").is_err());
        drop(ready);
        // Without an environment, a development Studio uses its own installed module.
        let dev = new(true, None, None, &root);
        assert_eq!(
            Path::new(
                dev.ready(&["state".into()], false)
                    .unwrap()
                    .command
                    .get_program()
            ),
            version.join("python/python.exe")
        );
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn a_changed_or_extended_module_is_not_started() {
        let (dir, root, version) = installed("tamper");
        let release = new(false, None, None, &root);
        let refused = |why: &str| {
            let error = release.ready(&["state".into()], false).err().unwrap();
            assert!(error.to_string().contains(why), "{error}");
        };
        for extra in [
            "python/evil.dll",
            "desktop/cinematic/override.cfg",
            "engine/x.exe",
        ] {
            let path = version.join(extra);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(&path, "x").unwrap();
            refused("not part of the module");
            fs::remove_file(path).unwrap();
        }
        // Godot's cache is exempt, and deleted only for the holder of the session slot.
        let cache = version.join("desktop/cinematic/.godot");
        fs::create_dir_all(&cache).unwrap();
        fs::write(cache.join("x"), "x").unwrap();
        release.module.installed(false).unwrap();
        assert!(cache.exists());
        release.module.installed(true).unwrap();
        assert!(!cache.exists());
        fs::write(version.join(SCRIPT), "print(1)\n").unwrap();
        refused("does not match the manifest");
        assert!(!release.running().available);
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn a_preview_of_the_module_is_compared_with_the_manifest() {
        let (dir, root, version) = installed("preview");
        let release = new(false, None, None, &root);
        assert_eq!(release.image("world", "sal").unwrap(), JPEG);
        for (kind, id) in [("world", "gone"), ("world", "../sal"), ("menu", "sal")] {
            assert!(release.image(kind, id).is_err(), "{kind} {id}");
        }
        // Same size and still a JPEG: only the hash tells.
        fs::write(version.join(PREVIEW), [0xff, 0xd8, 0xff, 0xe1, 0, 0]).unwrap();
        let error = release.image("world", "sal").unwrap_err();
        assert!(error.to_string().contains("does not match"), "{error}");
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn the_manifest_names_a_listed_launcher_and_the_kinds_do_not_mix() {
        let dir = scratch("manifest");
        let root = dir.join("modules").join("horizon");
        let bad: [fn(&mut Value); 4] = [
            |m| m["entry"]["launcher"] = "".into(),
            |m| m["entry"]["launcher"] = "desktop/other.py".into(),
            |m| m["entry"]["launcher"] = "python/python.exe".into(),
            |m| m["module"] = "cinematic".into(),
        ];
        for tweak in bad {
            assert!(install(&root, &module_zip(&dir, tweak)).is_err());
        }
        let zip = module_zip(&dir, |_| {});
        let cinematic = dir.join("modules").join("cinematic");
        assert!(modules::install_as(&modules::CINEMATIC, &cinematic, &zip, &|_| Ok(true)).is_err());
        assert!(!root.join("0.1.0").exists() && !cinematic.join("0.1.0").exists());
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn the_module_changes_only_between_sessions_and_the_data_stays() {
        let (dir, root, version) = installed("remove");
        let release = new(false, None, None, &root);
        let data = dir.join("horizon").join("recordings").join("a.jsonl");
        fs::create_dir_all(data.parent().unwrap()).unwrap();
        fs::write(&data, "{}").unwrap();

        let session = release.reserve("play").unwrap();
        for error in [
            release.idle().unwrap_err(),
            release.hold().err().unwrap(),
            release.uninstall().unwrap_err(),
        ] {
            assert!(error.to_string().contains("close the simulator"), "{error}");
        }
        drop(session);

        let held = release.hold().unwrap();
        let error = release.reserve("demo").err().unwrap();
        assert!(error.to_string().contains("being installed"), "{error}");
        let slot = *release.session.lock().unwrap();
        assert_eq!(slot, Some(MODULE_CHANGE));
        drop(held);

        // A process left in the module, as a simulator window of an earlier Studio would be.
        #[cfg(windows)]
        {
            let mut left = Command::new("ping")
                .args(["-n", "30", "127.0.0.1"])
                .current_dir(version.join("desktop"))
                .stdout(Stdio::piped())
                .spawn()
                .unwrap();
            // Its first output shows that the process is up, with its working folder open.
            left.stdout.as_mut().unwrap().read_exact(&mut [0]).unwrap();
            let error = release.uninstall().unwrap_err();
            left.kill().unwrap();
            let _ = left.wait();
            assert!(error.to_string().contains("in use"), "{error}");
            release.module.installed(false).expect("still whole");
        }

        let status = release.uninstall().unwrap();
        assert!(!status.installed && !root.exists() && !version.exists());
        assert!(data.is_file(), "recordings are outside the module");
        let left: Vec<_> = fs::read_dir(dir.join("modules")).unwrap().collect();
        assert!(left.is_empty(), "{left:?}");
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn a_change_of_the_module_is_not_reported_as_a_session() {
        let dir = scratch("masked");
        let h = new(true, None, None, &dir);
        // The slot as `hold` takes it; the files lock would make `running` wait.
        let slot = h.reserve(MODULE_CHANGE).unwrap();
        let running = h.running();
        assert!(!running.running && running.action.is_none());
        drop(slot);
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn readers_of_the_module_wait_for_a_change_of_its_files() {
        let (dir, root, _) = installed("readers");
        let release = new(false, None, None, &root);
        let held = release.hold().unwrap();
        let (done, finished) = mpsc::channel();
        let readers: [fn(&Horizon); 2] = [
            |h| assert!(h.running().available),
            |h| assert!(h.image("world", "sal").is_ok()),
        ];
        let threads = readers.map(|read| {
            let (horizon, done) = (release.clone(), done.clone());
            std::thread::spawn(move || {
                read(&horizon);
                done.send(()).unwrap();
            })
        });
        assert!(
            finished.recv_timeout(Duration::from_millis(500)).is_err(),
            "a reader did not wait"
        );
        drop(held);
        for thread in threads {
            thread.join().unwrap();
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[cfg(windows)]
    #[test]
    fn leftovers_of_a_removal_are_cleared_without_following_links() {
        let (dir, root, _) = installed("leftovers");
        let modules = dir.join("modules");
        let release = new(false, None, None, &root);
        let folder = |name: &str| {
            let path = modules.join(name);
            fs::create_dir_all(path.join("0.1.0")).unwrap();
            fs::write(path.join("0.1.0/file"), "x").unwrap();
            path
        };
        // The second is the name this process would take first.
        let stale = [
            folder(".removed-horizon-123"),
            folder(&format!(".removed-horizon-{}-0", std::process::id())),
        ];
        let others = [
            folder(".removed-cinematic-123"),
            folder(".removed-horizon-keep"),
            folder("horizon-removed-1"),
        ];
        let outside = dir.join("outside");
        fs::create_dir_all(&outside).unwrap();
        fs::write(outside.join("mine.txt"), "x").unwrap();
        let junction = modules.join(".removed-horizon-999");
        let linked = Command::new("cmd")
            .args(["/d", "/c", "mklink", "/J"])
            .arg(&junction)
            .arg(&outside)
            .stdout(Stdio::null())
            .status()
            .unwrap();
        assert!(linked.success());

        assert!(!release.uninstall().unwrap().installed);
        assert!(!root.exists());
        for path in &stale {
            assert!(!path.exists(), "{path:?}");
        }
        for path in &others {
            assert!(path.join("0.1.0/file").is_file(), "{path:?}");
        }
        assert!(outside.join("mine.txt").is_file(), "a link was followed");
        assert!(junction.symlink_metadata().is_ok());
        fs::remove_dir(&junction).unwrap();
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn one_session_at_a_time_and_the_slot_is_freed() {
        let h = new(false, None, None, Path::new("none"));
        let first = h.reserve("play").unwrap();
        assert!(h.reserve("demo").is_err());
        assert_eq!(h.session.lock().unwrap().unwrap(), "play");
        drop(first);
        assert!(h.reserve("demo").is_ok());
    }

    /// The real module zip, when VV_HORIZON_ZIP names one (built by
    /// scripts/cinematic/package_horizon.py): it installs, its own Python answers `state` through
    /// the release identity, and it uninstalls. No session is started and nothing is approved.
    #[cfg(windows)]
    #[test]
    fn real_module_zip_answers_state_when_given() {
        let Some(zip) = std::env::var_os("VV_HORIZON_ZIP").map(PathBuf::from) else {
            return;
        };
        let dir = scratch("real");
        let root = dir.join("modules").join("horizon");
        let started = Instant::now();
        assert!(install(&root, &zip).unwrap().verified);
        println!("installed in {:?}", started.elapsed());
        let release = new(false, None, None, &root);
        let started = Instant::now();
        let out = release
            .run(
                &["state".into()],
                MAX_STATE_BYTES,
                Some(STATE_TIMEOUT),
                false,
            )
            .unwrap();
        println!("state in {:?}", started.elapsed());
        let state = parse_state(&out).unwrap();
        assert_eq!(state["authorised"], false);
        println!("approve: {}", state["approve_command"].as_str().unwrap());
        println!(
            "authorisation: {}",
            state["authorisation"].as_str().unwrap()
        );
        assert!(dir.join("horizon").is_dir(), "data beside modules");
        assert!(release.image("world", "sal").is_ok());
        release
            .run(
                &["graphics".into(), "--preset".into(), "fluido".into()],
                0,
                Some(GRAPHICS_TIMEOUT),
                false,
            )
            .unwrap();
        // Nothing was written into the module: it still verifies.
        release.module.installed(false).unwrap();
        assert!(!release.uninstall().unwrap().installed);
        assert!(dir.join("horizon").join("settings.json").is_file());
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn previews_come_only_from_the_previews_folder() {
        let dir = scratch("images");
        let script = dir.join("horizonte28.py");
        let previews = dir.join(PREVIEWS);
        fs::create_dir_all(&previews).unwrap();
        let jpeg = [0xff, 0xd8, 0xff, 0xe0, 0, 0];
        fs::write(previews.join("world-sal.jpg"), jpeg).unwrap();
        fs::write(previews.join("world-txt.jpg"), "not a picture").unwrap();
        assert_eq!(read_image(&script, "world", "sal").unwrap(), jpeg);
        for (kind, id) in [
            ("world", "gone"),
            ("world", "txt"),
            ("world", "../sal"),
            ("menu", "sal"),
            ("world/..", "sal"),
        ] {
            assert!(read_image(&script, kind, id).is_err(), "{kind} {id}");
        }
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn output_is_capped_and_errors_keep_the_last_line() {
        assert_eq!(read_capped(&b"abcdef"[..], 4), (b"abcd".to_vec(), true));
        assert_eq!(read_capped(&b"abc"[..], 4), (b"abc".to_vec(), false));
        assert_eq!(read_tail(&b"0123456789"[..], 4), b"6789");
        let message = |e: PlatformError| e.to_string();
        assert_eq!(
            message(failure(
                Some(1),
                "trace\nPerfil sem aprovação\n\n".as_bytes()
            )),
            "Perfil sem aprovação"
        );
        assert_eq!(
            message(failure(Some(3), b"  \n")),
            "the launcher ended with code 3"
        );
        assert_eq!(
            message(failure(Some(1), &[b'x'; 2000])).len(),
            MAX_MESSAGE_CHARS
        );
    }

    #[test]
    fn a_state_of_another_schema_is_refused() {
        let good = br#"warning
{"schema":"vv-horizon-state.v1","authorised":false}
"#;
        assert_eq!(parse_state(good).unwrap()["authorised"], false);
        for bad in [&b""[..], b"not json", br#"{"schema":"v2"}"#] {
            assert!(parse_state(bad).is_err());
        }
    }

    #[cfg(windows)]
    #[test]
    fn a_child_that_does_not_end_is_killed_at_the_timeout() {
        let mut slow = Command::new("ping");
        slow.args(["-n", "30", "127.0.0.1"]);
        let started = Instant::now();
        let e = run_child(slow, 1024, Some(Duration::from_millis(300))).unwrap_err();
        assert!(e.to_string().contains("did not answer"), "{e}");
        assert!(started.elapsed() < Duration::from_secs(10));
    }
}
