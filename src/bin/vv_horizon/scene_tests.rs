//! Passos do motor para ver na cena sem abrir uma sessão. O teste é manual e só escreve na pasta
//! que lhe derem; o cabeçalho diz que são passos de um teste, sem credencial.
use super::flight::{self, Craft, Flight, Scenario};
use super::plane::{Plane, Seaplane};
use super::session::Mode;
use super::terrain::{Terrain, identity};
use super::tests::parallel;
use super::wheels::{self, Buggies, Buggy};
use super::world;
use sha2::{Digest, Sha256};

const LONGEST: u32 = 5_000;

fn save(vehicle: &str, name: &str, scenario: &str, frames: &[serde_json::Value]) {
    let Ok(folder) = std::env::var("VV31_FRAMES") else {
        return;
    };
    let head = serde_json::json!({
        "schema": "vv-recreational.v3", "profile": "sem-perfil", "session": "preview", "world": name,
        "vehicle": vehicle, "scenario": scenario, "engine": "nenhum, passos de um teste do motor",
        "synthetic": true, "scientific": false, "terrain": identity(world(name).unwrap()),
    });
    let mut text = format!("{head}\n");
    for frame in frames {
        let row = serde_json::json!({"frame": frame, "command": null, "ms": 0.0, "light": "day"});
        text += &format!("{row}\n");
    }
    let sum: String = Sha256::digest(text.as_bytes())
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    let end = serde_json::json!({"end": frames.len() - 1, "sha256": sum});
    text += &format!("{end}\n");
    let path = format!("{folder}/engine-{name}-{vehicle}-{scenario}.jsonl");
    std::fs::write(path, text).unwrap();
}

fn fly(goal: [i32; 2], failure: bool) -> flight::Command {
    flight::Command {
        mode: Mode::Auto,
        lean: [0, 0],
        lift: 0,
        turn: 0,
        legs: false,
        goal,
        exact: false,
        failure,
        wind: false,
        stop: false,
    }
}

/// Segue uma lista de destinos até acabar ou perder o veículo.
fn follow<F: serde::Serialize>(
    first: F,
    goals: &[[i32; 2]],
    mut advance: impl FnMut([i32; 2]) -> F,
    over: impl Fn(&F) -> bool,
) -> Vec<serde_json::Value> {
    let mut frames = vec![serde_json::to_value(first).unwrap()];
    for goal in goals {
        for step in 0..LONGEST {
            let frame = advance(*goal);
            frames.push(serde_json::to_value(&frame).unwrap());
            if step > 40 && over(&frame) {
                break;
            }
        }
    }
    frames
}

#[test]
#[ignore = "manual: escreve gravações de ensaio em VV31_FRAMES"]
fn real_frames_for_the_scene() {
    let trips = [
        ("roaz", "ilhas"),
        ("garajau", "ilhas"),
        ("roaz", "karst"),
        ("caranguejo", "colinas"),
        ("caranguejo", "desfiladeiro"),
        ("cabra", "colinas"),
        ("cabra", "gelo"),
        ("marmota", "gelo"),
        ("marmota", "serra"),
        ("libelinha", "ilhas"),
        ("libelinha", "serra"),
        ("pelicano", "ilhas"),
        ("cegonha", "costa"),
        ("cegonha", "serra"),
        ("cegonha", "karst"),
        ("cegonha", "ilhas"),
    ];
    parallel(&trips, |&(vehicle, name)| {
        let data = world(name).unwrap();
        let sea = Terrain::load(data).unwrap().sea_gates;
        let landed = |f: &flight::Frame| f.phase == flight::Phase::Landed && !f.pending;
        if let Ok(kind) = serde_json::from_value::<Buggy>(vehicle.into()) {
            let mut session = Buggies::open(data, kind).unwrap();
            let first = session.frame();
            let goals = match kind {
                Buggy::Roaz | Buggy::Garajau => vec![sea[0], sea[2]],
                // O segundo destino é a partida: a Marmota roda no lugar para voltar.
                Buggy::Cabra | Buggy::Marmota => {
                    let start = [first.place[0] as i32, first.place[1] as i32];
                    vec![first.goal, start]
                }
                _ => vec![first.goal],
            };
            let frames = follow(
                first,
                &goals,
                |goal| {
                    let command = wheels::Command {
                        mode: Mode::Auto,
                        steer: 0,
                        throttle: 0,
                        goal,
                        traction_loss: false,
                        right: false,
                    };
                    session.advance(command).unwrap()
                },
                |f| f.phase == wheels::Phase::Arrived,
            );
            save(vehicle, name, "free-drive", &frames);
        } else if vehicle == "cegonha" {
            for (scenario, start) in [("hop", Scenario::Salto), ("no-engine", Scenario::Descida)] {
                let mut session = Seaplane::open(data, Plane::Cegonha, start).unwrap();
                let first = session.frame();
                let goal = first.goal;
                let frames = follow(
                    first,
                    &[goal],
                    |goal| session.advance(fly(goal, scenario == "no-engine")).unwrap(),
                    landed,
                );
                save(vehicle, name, scenario, &frames);
            }
        } else if vehicle == "pelicano" {
            let mut session = Seaplane::open(data, Plane::Pelicano, Scenario::Livre).unwrap();
            let goals = [sea[2], sea[4]];
            let first = session.frame();
            let frames = follow(
                first,
                &goals,
                |goal| session.advance(fly(goal, false)).unwrap(),
                landed,
            );
            save(vehicle, name, "free", &frames);
        } else {
            for (scenario, start) in [("hop", Scenario::Salto), ("no-engine", Scenario::Descida)] {
                let mut session = Flight::open(data, Craft::Libelinha, start).unwrap();
                let first = session.frame();
                let goal = first.goal;
                let frames = follow(
                    first,
                    &[goal],
                    |goal| session.advance(fly(goal, scenario == "no-engine")).unwrap(),
                    landed,
                );
                save(vehicle, name, scenario, &frames);
            }
        }
    });
}
