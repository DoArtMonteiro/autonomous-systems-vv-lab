//! Sessão recreativa do M25. Só avança com a autorização verificada em `permit`.
#[cfg(any(windows, test))]
#[path = "vv_drive/fixed.rs"]
mod fixed;
#[cfg(any(windows, test))]
#[path = "vv_drive/guidance.rs"]
mod guidance;
#[cfg(windows)]
#[path = "vv_play/permit.rs"]
mod permit;
#[cfg(any(windows, test))]
#[path = "vv_drive/route.rs"]
mod route;
#[cfg(any(windows, test))]
#[path = "vv_drive/session.rs"]
mod session;
#[cfg(any(windows, test))]
#[path = "vv_drive/terrain.rs"]
mod terrain;
#[cfg(any(windows, test))]
#[path = "vv_drive/vehicle.rs"]
mod vehicle;

#[cfg(test)]
#[path = "vv_drive/tests.rs"]
mod tests;

#[cfg(windows)]
use serde::Deserialize;
use std::io::{self, Write};
#[cfg(windows)]
use std::io::{BufRead, Read};
#[cfg(windows)]
use std::time::{Duration, Instant};

#[cfg(windows)]
const ROOT: &str = "D:/Dev/BuildCache/vv-play/m25";
#[cfg(windows)]
const PROFILE: &str = "m25-v1";
#[cfg(windows)]
const INTERVAL: Duration = Duration::from_millis(100);
#[cfg(windows)]
const DEADLINE: Duration = Duration::from_secs(900);

/// Terreno do M25. Os parâmetros deste formato estão em `terrain`.
#[cfg(any(windows, test))]
static SALT: &[u8] = include_bytes!("../../desktop/cinematic/terrain/travessia25.bin");

fn emit(value: &impl serde::Serialize) -> Result<(), &'static str> {
    let mut out = io::stdout().lock();
    serde_json::to_writer(&mut out, value).map_err(|_| "Saída indisponível.")?;
    out.write_all(b"\n")
        .and_then(|()| out.flush())
        .map_err(|_| "Saída indisponível.")
}

#[cfg(windows)]
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Quit {
    quit: bool,
}

#[cfg(not(windows))]
fn run() -> Result<(), &'static str> {
    Err("A sessão requer Windows.")
}

#[cfg(windows)]
fn run() -> Result<(), &'static str> {
    use session::{Command, MAX_TICKS, Session};
    let permit = std::sync::Arc::new(permit::Permit::claim()?);
    let monitor = permit.clone();
    std::thread::spawn(move || {
        loop {
            if monitor.check().is_err() {
                std::process::exit(1);
            }
            std::thread::sleep(INTERVAL);
        }
    });
    permit.check()?;
    let mut session = Session::open(SALT, false)?;
    let mut last = Instant::now();
    emit(&serde_json::json!({"terrain":terrain::identity(SALT)}))?;
    emit(&session.frame())?;
    let mut input = io::stdin().lock();
    for _ in 0..MAX_TICKS {
        let mut line = Vec::new();
        (&mut input)
            .take(1025)
            .read_until(b'\n', &mut line)
            .map_err(|_| "Entrada indisponível.")?;
        if line.is_empty() {
            break;
        }
        if line.len() > 1024 || line.last() != Some(&b'\n') {
            return Err("Linha inválida.");
        }
        if serde_json::from_slice::<Quit>(&line).is_ok_and(|msg| msg.quit) {
            break;
        }
        let command = serde_json::from_slice::<Command>(&line).map_err(|_| "Comando inválido.")?;
        std::thread::sleep(INTERVAL.saturating_sub(last.elapsed()));
        last = Instant::now();
        permit.check()?;
        emit(&session.advance(command)?)?;
    }
    Ok(())
}

fn main() {
    if let Err(message) = run() {
        let _ = emit(&serde_json::json!({"error":message}));
        std::process::exit(1);
    }
}
