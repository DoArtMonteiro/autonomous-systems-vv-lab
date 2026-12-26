//! Installs a domain host of this workspace into a temporary domains directory, as an installer
//! would. These tests live here because the host folders are frozen (tests/test_m20_investigation.py).

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

static N: AtomicU64 = AtomicU64::new(0);

pub fn temp(name: &str) -> PathBuf {
    let n = N.fetch_add(1, Ordering::Relaxed);
    let dir = std::env::temp_dir().join(format!("vv-platform-{name}-{}-{n}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir
}

/// Returns the installed executable. `cargo test` of the workspace builds the hosts beside the tests.
pub fn install(domains: &Path, id: &str, name: &str, manifest: &str) -> PathBuf {
    let exe = format!("{name}{}", std::env::consts::EXE_SUFFIX);
    let test = std::env::current_exe().unwrap();
    let built = test.parent().and_then(Path::parent).unwrap().join(&exe);
    assert!(
        built.is_file(),
        "{} is not built: run the tests of the whole workspace, or cargo build -p {name}",
        built.display()
    );
    let dir = domains.join(id);
    fs::create_dir_all(&dir).unwrap();
    fs::write(dir.join("domain.json"), manifest).unwrap();
    let target = dir.join(exe);
    fs::copy(built, &target).unwrap();
    target
}
