//! Sessão recreativa do M28: condução de rodas ou voo com aterragem, num dos mundos do catálogo.
//! Só avança com a autorização verificada em `permit`. Não produz evidência científica.
// A sessão só existe em Windows. Noutros sistemas os testes usam os modelos, não o arranque.
#![cfg_attr(not(windows), allow(unused))]
#[cfg(any(windows, test))]
#[path = "vv_horizon/bike.rs"]
mod bike;
#[cfg(any(windows, test))]
#[path = "vv_horizon/boats.rs"]
mod boats;
#[cfg(any(windows, test))]
#[path = "vv_drive/fixed.rs"]
mod fixed;
#[cfg(any(windows, test))]
#[path = "vv_horizon/flight.rs"]
mod flight;
#[cfg(any(windows, test))]
#[path = "vv_drive/guidance.rs"]
mod guidance;
#[cfg(any(windows, test))]
#[path = "vv_horizon/hover.rs"]
mod hover;
#[cfg(any(windows, test))]
#[path = "vv_horizon/legs.rs"]
mod legs;
#[cfg(windows)]
#[path = "vv_play/permit.rs"]
mod permit;
#[cfg(any(windows, test))]
#[path = "vv_horizon/plane.rs"]
mod plane;
#[cfg(windows)]
#[path = "vv_horizon/root.rs"]
mod root;
#[cfg(any(windows, test))]
#[path = "vv_drive/route.rs"]
mod route;
#[cfg(any(windows, test))]
#[path = "vv_drive/session.rs"]
mod session;
#[cfg(any(windows, test))]
#[path = "vv_horizon/sky.rs"]
mod sky;
#[cfg(any(windows, test))]
#[path = "vv_drive/terrain.rs"]
mod terrain;
#[cfg(any(windows, test))]
#[path = "vv_horizon/tracks.rs"]
mod tracks;
#[cfg(any(windows, test))]
#[path = "vv_horizon/vector.rs"]
mod vector;
#[cfg(any(windows, test))]
#[path = "vv_drive/vehicle.rs"]
mod vehicle;
#[cfg(any(windows, test))]
#[path = "vv_horizon/wheels.rs"]
mod wheels;

#[cfg(test)]
#[path = "vv_horizon/bush_tests.rs"]
mod bush_tests;
#[cfg(test)]
#[path = "vv_horizon/fleet_tests.rs"]
mod fleet_tests;
#[cfg(test)]
#[path = "vv_horizon/m32_tests.rs"]
mod m32_tests;
#[cfg(test)]
#[path = "vv_horizon/plan_tests.rs"]
mod plan_tests;
#[cfg(test)]
#[path = "vv_horizon/scene_tests.rs"]
mod scene_tests;
#[cfg(test)]
#[path = "vv_horizon/tests.rs"]
mod tests;
#[cfg(test)]
#[path = "vv_horizon/trace_tests.rs"]
mod trace_tests;
#[cfg(test)]
#[path = "vv_horizon/water_tests.rs"]
mod water_tests;
#[cfg(test)]
#[path = "vv_horizon/wheels_tests.rs"]
mod wheels_tests;

use std::io::{self, Write};

#[cfg(windows)]
const ROOT: &root::Root = &root::Root;
#[cfg(windows)]
const PROFILE: &str = "m32-v1";
#[cfg(windows)]
const DEADLINE: std::time::Duration = std::time::Duration::from_secs(900);

#[cfg(any(windows, test))]
macro_rules! worlds {
    ($($name:literal),*) => {
        const WORLDS: &[(&str, &[u8])] = &[$((
            $name,
            include_bytes!(concat!("../../desktop/cinematic/terrain/m28/", $name, ".bin")),
        )),*];
    };
}
#[cfg(any(windows, test))]
worlds!(
    "sal",
    "colinas",
    "desfiladeiro",
    "lua",
    "tita",
    "vulcao",
    "gelo",
    "costa",
    "serra",
    "noctis",
    "karst",
    "ilhas"
);

#[cfg(any(windows, test))]
fn world(name: &str) -> Option<&'static [u8]> {
    WORLDS.iter().find(|w| w.0 == name).map(|w| w.1)
}

/// Primeira linha da sessão: escolhe o mundo e o veículo.
#[cfg(any(windows, test))]
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Setup {
    world: String,
    #[serde(default)]
    craft: Option<flight::Craft>,
    #[serde(default)]
    scenario: Option<flight::Scenario>,
    #[serde(default)]
    buggy: Option<wheels::Buggy>,
    #[serde(default)]
    plane: Option<plane::Plane>,
}

fn emit(value: &impl serde::Serialize) -> Result<(), &'static str> {
    let mut line = serde_json::to_vec(value).map_err(|_| "Output unavailable.")?;
    line.push(b'\n');
    let mut out = io::stdout().lock();
    out.write_all(&line)
        .and_then(|()| out.flush())
        .map_err(|_| "Output unavailable.")
}

#[cfg(windows)]
mod host {
    use super::*;
    use std::io::{BufRead, Read};
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::sync::{Arc, mpsc};
    use std::time::{Duration, Instant};

    const WATCH: Duration = Duration::from_millis(100);
    /// Sem uma verificação bem-sucedida neste prazo, a sessão termina.
    const STALE_MS: u64 = 2000;

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetCurrentProcess() -> *mut std::ffi::c_void;
        fn SetPriorityClass(process: *mut std::ffi::c_void, class: u32) -> i32;
    }

    fn line(input: &mut impl BufRead) -> Result<Vec<u8>, &'static str> {
        let mut line = Vec::new();
        input
            .take(1025)
            .read_until(b'\n', &mut line)
            .map_err(|_| "Input unavailable.")?;
        if !line.is_empty() && (line.len() > 1024 || line.last() != Some(&b'\n')) {
            return Err("Invalid line.");
        }
        Ok(line)
    }

    /// Repete comando, espera e passo. A autorização lê-se noutra tarefa, porque o acesso ao
    /// disco dentro do passo atrasava a resposta. Um resultado antigo termina a sessão.
    fn serve<C: serde::de::DeserializeOwned, F: serde::Serialize>(
        fresh: impl Fn() -> Result<(), &'static str>,
        interval: Duration,
        ticks: u32,
        first: F,
        mut advance: impl FnMut(C) -> Result<F, &'static str>,
    ) -> Result<(), &'static str> {
        fresh()?;
        emit(&first)?;
        let mut input = io::stdin().lock();
        let mut due = Instant::now() + interval;
        for _ in 0..ticks {
            let line = line(&mut input)?;
            if line.is_empty() {
                break;
            }
            let command = serde_json::from_slice(&line).map_err(|_| "Invalid command.")?;
            let now = Instant::now();
            std::thread::sleep(due.saturating_duration_since(now));
            // Mantém a cadência média, sem recuperar mais de um passo de atraso.
            due = due.max(Instant::now().checked_sub(interval).unwrap_or(now)) + interval;
            fresh()?;
            let frame = advance(command)?;
            fresh()?;
            emit(&frame)?;
        }
        Ok(())
    }

    pub fn run() -> Result<(), &'static str> {
        let permit = permit::Permit::claim()?;
        permit.check()?;
        // O motor usa pouco processador, mas tem de responder a tempo quando outros o ocupam.
        unsafe { SetPriorityClass(GetCurrentProcess(), 0x8000) };
        let begun = Instant::now();
        let seen = Arc::new(AtomicU64::new(0));
        let mark = seen.clone();
        let (alive, ended) = mpsc::channel::<()>();
        std::thread::spawn(move || {
            loop {
                // Conta desde o início da verificação, para uma leitura lenta não parecer recente.
                let asked = begun.elapsed().as_millis() as u64;
                if permit.check().is_err() {
                    std::process::exit(1);
                }
                mark.store(asked, Ordering::Release);
                if ended.recv_timeout(WATCH) == Err(mpsc::RecvTimeoutError::Disconnected) {
                    break;
                }
            }
        });
        let fresh = move || {
            let _ = &alive;
            let checked = seen.load(Ordering::Acquire);
            if (begun.elapsed().as_millis() as u64).saturating_sub(checked) < STALE_MS {
                Ok(())
            } else {
                Err("The launch permit could not be confirmed.")
            }
        };
        let text = line(&mut io::stdin().lock())?;
        let setup: Setup = serde_json::from_slice(&text).map_err(|_| "Invalid choice.")?;
        let data = world(&setup.world).ok_or("Unknown world.")?;
        fresh()?;
        emit(&serde_json::json!({"terrain": terrain::identity(data)}))?;
        match (setup.craft, setup.scenario, setup.buggy, setup.plane) {
            (None, None, None, None) => {
                let mut session = session::Session::open(data, true)?;
                let interval = Duration::from_millis(100);
                serve(fresh, interval, session::MAX_TICKS, session.frame(), |c| {
                    session.advance(c)
                })
            }
            (None, None, Some(buggy), None) => {
                let mut session = wheels::Buggies::open(data, buggy)?;
                let interval = Duration::from_millis(50);
                serve(fresh, interval, wheels::MAX_TICKS, session.frame(), |c| {
                    session.advance(c)
                })
            }
            (Some(craft), Some(scenario), None, None) => {
                let mut flight = flight::Flight::open(data, craft, scenario)?;
                let interval = Duration::from_millis(50);
                serve(fresh, interval, flight::MAX_TICKS, flight.frame(), |c| {
                    flight.advance(c)
                })
            }
            (None, Some(scenario), None, Some(plane)) => {
                let mut session = plane::Seaplane::open(data, plane, scenario)?;
                let interval = Duration::from_millis(50);
                serve(fresh, interval, flight::MAX_TICKS, session.frame(), |c| {
                    session.advance(c)
                })
            }
            _ => Err("Invalid choice."),
        }
    }
}

fn main() {
    #[cfg(windows)]
    let result = host::run();
    #[cfg(not(windows))]
    let result: Result<(), &str> = Err("Sessions require Windows.");
    if let Err(message) = result {
        let _ = emit(&serde_json::json!({"error":message}));
        std::process::exit(1);
    }
}
