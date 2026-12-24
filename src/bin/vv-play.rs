#[cfg(any(windows, test))]
#[path = "vv_play/interactive.rs"]
mod interactive;
#[cfg(windows)]
#[path = "vv_play/permit.rs"]
mod permit;

#[cfg(windows)]
use serde::Deserialize;
use std::io::{self, Write};
#[cfg(windows)]
use std::io::{BufRead, Read};
#[cfg(windows)]
use std::time::{Duration, Instant};

#[cfg(windows)]
const ROOT: &str = "D:/Dev/BuildCache/vv-play/m24";
#[cfg(windows)]
const PROFILE: &str = "m24-v1";
#[cfg(windows)]
const INTERVAL: Duration = Duration::from_millis(100);
#[cfg(windows)]
const DEADLINE: Duration = Duration::from_secs(900);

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
    use interactive::{Command, Frame, MAX_TICKS};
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
    let mut frame = Frame::default();
    let mut last = Instant::now();
    emit(&frame)?;
    let mut input = io::stdin().lock();
    while frame.tick < MAX_TICKS {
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
        frame = frame.advance(command)?;
        emit(&frame)?;
    }
    Ok(())
}

fn main() {
    if let Err(message) = run() {
        let _ = emit(&serde_json::json!({"error":message}));
        std::process::exit(1);
    }
}
