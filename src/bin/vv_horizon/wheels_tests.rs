//! Testes da condução de quatro rodas e do catálogo. Não iniciam sessões.
use super::flight::{Craft, Flight, Scenario};
use super::plane::{Plane, Seaplane};
use super::session::Mode;
use super::tests::parallel;
use super::vector::{Q, V};
use super::wheels::{Buggies, Buggy, Cause, Command, Frame, Phase};
use super::{WORLDS, world};

const KINDS: [Buggy; 3] = [Buggy::Lrv, Buggy::Dune, Buggy::Mula];

fn command(vehicle: &Buggies, mode: Mode) -> Command {
    Command {
        mode,
        steer: 0,
        throttle: 0,
        goal: vehicle.frame().goal,
        traction_loss: false,
        right: false,
    }
}

fn run(vehicle: &mut Buggies, command: Command, ticks: u32) -> Frame {
    let mut last = vehicle.frame();
    for _ in 0..ticks {
        last = vehicle.advance(command).unwrap();
    }
    last
}

/// Conduz até chegar. Devolve o passo final, a velocidade máxima, o tempo no ar e os tombos.
fn drive(name: &str, kind: Buggy, goal: Option<[i32; 2]>) -> (Frame, i64, u32, u32) {
    let mut vehicle = Buggies::open(world(name).unwrap(), kind).unwrap();
    let mut command = command(&vehicle, Mode::Auto);
    command.goal = goal.unwrap_or(command.goal);
    let (mut top, mut airborne, mut tipped) = (0, 0, 0);
    let mut before = Phase::Driver;
    for _ in 0..12_000 {
        let frame = vehicle.advance(command).unwrap();
        top = top.max(frame.speed);
        airborne += u32::from(frame.ground == 0);
        tipped += u32::from(frame.phase == Phase::Tipped && before != Phase::Tipped);
        before = frame.phase;
        if frame.phase == Phase::Arrived {
            return (frame, top, airborne, tipped);
        }
    }
    (vehicle.frame(), top, airborne, tipped)
}

#[test]
fn buggies_reach_the_goal_of_every_world() {
    let grid: Vec<_> = WORLDS
        .iter()
        .flat_map(|(name, _)| KINDS.map(|kind| (*name, kind)))
        // O hovercraft só se abre onde há ar.
        .chain(WORLDS.iter().filter_map(|(name, data)| {
            Buggies::open(data, Buggy::Lontra)
                .is_ok()
                .then_some((*name, Buggy::Lontra))
        }))
        .collect();
    let results = parallel(&grid, |(name, kind)| drive(name, *kind, None));
    let mut failures = Vec::new();
    for ((name, kind), (frame, top, airborne, tipped)) in grid.iter().zip(&results) {
        let line = format!(
            "{name} {kind:?}: {:?} em {} s, máximo {top} mm/s, no ar {airborne}, tombos {tipped}, tentativas {}, em {:?}",
            frame.phase,
            frame.tick / 20,
            frame.attempts,
            frame.place
        );
        println!("{line}");
        if frame.phase != Phase::Arrived || *tipped > 0 {
            failures.push(line);
        }
    }
    assert!(failures.is_empty(), "{failures:#?}");
}

#[test]
fn a_parked_buggy_stays_where_it_is() {
    for (name, data) in WORLDS {
        for kind in KINDS {
            let mut vehicle = Buggies::open(data, kind).unwrap();
            let still = command(&vehicle, Mode::Manual);
            let before = run(&mut vehicle, still, 200);
            let after = run(&mut vehicle, still, 1000);
            for axis in 0..3 {
                let moved = (before.place[axis] - after.place[axis]).abs();
                assert!(moved <= 5, "{name} {kind:?} {before:?} {after:?}");
            }
            assert_eq!(after.ground, 15, "{name} {kind:?}");
            assert!(vehicle.velocity.length() < 0.01, "{name} {kind:?}");
        }
    }
}

#[test]
fn a_fall_settles_without_gaining_energy() {
    for kind in KINDS {
        let mut vehicle = Buggies::open(world("lua").unwrap(), kind).unwrap();
        let still = command(&vehicle, Mode::Manual);
        let start = run(&mut vehicle, still, 100);
        vehicle.place.2 += 2.0;
        let mut highest = 0;
        for tick in 0..1200 {
            let frame = vehicle.advance(still).unwrap();
            if tick > 40 {
                highest = highest.max(frame.place[2] - start.place[2]);
            }
        }
        assert!(highest < 1_600, "{kind:?} {highest}");
        assert!(vehicle.velocity.length() < 0.02, "{kind:?}");
    }
}

#[test]
fn steering_turns_to_the_right_and_braking_stops() {
    for kind in KINDS {
        let mut vehicle = Buggies::open(world("sal").unwrap(), kind).unwrap();
        let base = command(&vehicle, Mode::Manual);
        let ahead = |v: &Buggies| v.attitude.turn(V(0.0, 1.0, 0.0)).flat().unit();
        let from = ahead(&vehicle);
        let go = Command {
            throttle: 500,
            steer: 600,
            ..base
        };
        let moving = run(&mut vehicle, go, 40);
        assert!(moving.speed > 800, "{kind:?} {moving:?}");
        assert!(from.cross(ahead(&vehicle)).2 < -0.05, "{kind:?}");
        let halt = Command {
            throttle: -1000,
            ..base
        };
        run(&mut vehicle, halt, 15);
        let end = run(&mut vehicle, base, 120);
        assert!(end.speed.abs() < 50, "{kind:?} {end:?}");
    }
}

#[test]
fn an_overturned_buggy_reports_it_and_can_be_righted() {
    for kind in KINDS {
        let mut vehicle = Buggies::open(world("sal").unwrap(), kind).unwrap();
        let base = command(&vehicle, Mode::Manual);
        vehicle.attitude = Q::UPRIGHT.spin(V(0.0, 1.0, 0.0), 40.0);
        vehicle.place.2 += 1.0;
        let down = run(&mut vehicle, base, 400);
        assert_eq!(down.phase, Phase::Tipped, "{kind:?} {down:?}");
        let full = Command {
            throttle: 1000,
            ..base
        };
        assert!(run(&mut vehicle, full, 40).speed.abs() < 200);
        let righted = Command {
            right: true,
            ..base
        };
        run(&mut vehicle, righted, 1);
        let up = run(&mut vehicle, base, 100);
        assert_ne!(up.phase, Phase::Tipped, "{kind:?}");
        assert_eq!(up.ground, 15, "{kind:?} {up:?}");
    }
}

#[test]
fn stones_and_the_edge_stop_a_buggy() {
    let data = world("sal").unwrap();
    for kind in KINDS {
        let mut vehicle = Buggies::open(data, kind).unwrap();
        let (x, y, r) = vehicle
            .terrain
            .stones
            .iter()
            .map(|s| (s.x as f64 / 1e6, s.y as f64 / 1e6, s.radius as f64 / 1e6))
            .find(|(x, y, r)| *r > 0.5 && x.abs().max(y.abs()) < 60.0)
            .unwrap();
        let south = y - r - 5.0;
        let level = vehicle
            .terrain
            .height((x * 1e6) as i64, (south * 1e6) as i64);
        vehicle.place = V(x, south, level as f64 / 1e6 + vehicle.spec.centre);
        vehicle.attitude = Q::UPRIGHT;
        let go = Command {
            throttle: 1000,
            ..command(&vehicle, Mode::Manual)
        };
        let mut touched = false;
        for _ in 0..200 {
            touched |= vehicle.advance(go).unwrap().cause == Cause::Stone;
            let gap = (vehicle.place - V(x, y, 0.0)).flat().length();
            assert!(gap > r, "{kind:?} atravessou a pedra");
        }
        assert!(touched, "{kind:?}");
        let limit = vehicle.terrain.limit as f64 / 1e6;
        vehicle.place = V(limit - 1.0, 0.0, 60.0);
        vehicle.velocity = V(8.0, 0.0, 0.0);
        let still = command(&vehicle, Mode::Manual);
        run(&mut vehicle, still, 200);
        assert!(vehicle.place.0 < limit + 4.0, "{kind:?}");
    }
}

#[test]
fn equal_commands_give_equal_drives() {
    let run = || {
        let mut vehicle = Buggies::open(world("vulcao").unwrap(), Buggy::Dune).unwrap();
        let base = command(&vehicle, Mode::Auto);
        (0..400)
            .map(|tick| {
                let next = Command {
                    traction_loss: tick > 300,
                    ..base
                };
                vehicle.advance(next).unwrap()
            })
            .collect::<Vec<_>>()
    };
    assert_eq!(run(), run());
}

#[test]
fn refuses_commands_out_of_range() {
    let mut vehicle = Buggies::open(world("lua").unwrap(), Buggy::Lrv).unwrap();
    let base = command(&vehicle, Mode::Auto);
    for bad in [
        Command {
            steer: 1001,
            ..base
        },
        Command {
            throttle: i32::MIN,
            ..base
        },
        Command {
            goal: [400_000, 0],
            ..base
        },
    ] {
        assert!(vehicle.advance(bad).is_err());
    }
}

fn plane_of(vehicle: &serde_json::Value) -> Plane {
    serde_json::from_value(vehicle["id"].clone()).unwrap()
}

/// O catálogo é o que a interface oferece. Tem de coincidir com o que o motor aceita.
#[test]
fn the_catalogue_offers_exactly_what_the_engine_accepts() {
    let text = include_str!("../../../desktop/cinematic/catalogue28.json");
    let catalogue: serde_json::Value = serde_json::from_str(text).unwrap();
    let list = |key: &str| catalogue[key].as_array().unwrap().clone();
    let names: Vec<_> = list("worlds").iter().map(|w| w["id"].clone()).collect();
    assert_eq!(names, WORLDS.iter().map(|w| w.0).collect::<Vec<_>>());
    for scenario in list("scenarios").iter().filter(|s| s["kind"] == "fly") {
        serde_json::from_value::<Scenario>(scenario["start"].clone()).unwrap();
    }
    for vehicle in list("vehicles") {
        let kind = vehicle["engine"].as_str().unwrap();
        for (name, data) in WORLDS {
            let offered = vehicle["unavailable"].get(name).is_none();
            let accepted = match kind {
                "rover" => super::session::Session::open(data, true).is_ok(),
                "wheels" => {
                    let kind = serde_json::from_value::<Buggy>(vehicle["id"].clone()).unwrap();
                    Buggies::open(data, kind).is_ok()
                }
                "plane" => Seaplane::open(data, plane_of(&vehicle), Scenario::Salto).is_ok(),
                _ => {
                    let craft = serde_json::from_value::<Craft>(vehicle["id"].clone()).unwrap();
                    Flight::open(data, craft, Scenario::Salto).is_ok()
                }
            };
            assert_eq!(offered, accepted, "{} em {name}", vehicle["id"]);
            // Nos veículos do M31, também cada cenário e o motivo da recusa.
            let refusal = match vehicle["id"].as_str().unwrap() {
                "pelicano" | "cegonha" => {
                    Seaplane::open(data, plane_of(&vehicle), Scenario::Livre).err()
                }
                "libelinha" => Flight::open(data, Craft::Libelinha, Scenario::Livre).err(),
                "roaz" => Buggies::open(data, Buggy::Roaz).err(),
                "garajau" => Buggies::open(data, Buggy::Garajau).err(),
                _ => continue,
            };
            assert_eq!(vehicle["unavailable"][name].as_str(), refusal, "{name}");
            if offered && kind != "wheels" {
                for id in vehicle["scenarios"].as_array().unwrap() {
                    let entry = list("scenarios");
                    let entry = entry.iter().find(|s| s["id"] == *id).unwrap();
                    let start: Scenario = serde_json::from_value(entry["start"].clone()).unwrap();
                    let opened = if kind == "plane" {
                        Seaplane::open(data, plane_of(&vehicle), start).err()
                    } else {
                        Flight::open(data, Craft::Libelinha, start).err()
                    };
                    assert_eq!(opened, None, "{} {id} em {name}", vehicle["id"]);
                }
            }
        }
    }
}

/// Portas, cume e locais de recolha de cada mundo, os mesmos que a cena apresenta.
fn points(name: &str, key: &str) -> Vec<[i32; 2]> {
    let text = include_str!("../../../desktop/cinematic/terrain/m28/points.json");
    let all: serde_json::Value = serde_json::from_str(text).unwrap();
    let found = &all[name][key];
    if key == "summit" {
        return vec![serde_json::from_value(found.clone()).unwrap()];
    }
    serde_json::from_value(found.clone()).unwrap()
}

#[test]
fn courses_can_be_finished_in_every_world() {
    let jobs: Vec<_> = WORLDS
        .iter()
        .flat_map(|(name, data)| KINDS.map(|kind| (*name, *data, kind)))
        .collect();
    parallel(&jobs, |&(name, data, kind)| {
        let mut vehicle = Buggies::open(data, kind).unwrap();
        let mut command = command(&vehicle, Mode::Auto);
        for goal in [points(name, "gates"), points(name, "summit")].concat() {
            command.goal = goal;
            let passed = (0..6000).any(|_| {
                let place = vehicle.advance(command).unwrap().place;
                let gap = [0, 1].map(|i| (place[i] - i64::from(goal[i])) as f64 / 1e3);
                gap[0].hypot(gap[1]) < 4.5
            });
            assert!(passed, "{name} {kind:?} {goal:?}: {:?}", vehicle.frame());
        }
    });
}

#[test]
fn water_stops_the_wheels_and_the_route_ends_on_the_bank() {
    for kind in KINDS {
        // O destino fica na outra margem do rio, sem ponte.
        let (end, ..) = drive("serra", kind, Some([-330_000, 60_000]));
        let terrain = super::terrain::Terrain::load(world("serra").unwrap()).unwrap();
        let shore = terrain.shore(end.place[0] * 1000, end.place[1] * 1000);
        assert!(shore > 0, "{kind:?}: {end:?}");
        assert_eq!(end.phase, Phase::Arrived, "{kind:?}: {end:?}");
        // Em manual, contra a margem, não entra na água.
        let mut vehicle = Buggies::open(world("serra").unwrap(), kind).unwrap();
        let mut push = command(&vehicle, Mode::Manual);
        push.throttle = 1000;
        let mut wettest = i64::MAX;
        for _ in 0..3000 {
            let frame = vehicle.advance(push).unwrap();
            wettest = wettest.min(terrain.shore(frame.place[0] * 1000, frame.place[1] * 1000));
        }
        assert!(wettest > 0, "{kind:?}: {wettest}");
    }
}

#[test]
fn perseverance_finishes_the_courses_in_every_world() {
    use super::session::{Command, MAX_TICKS, Session};
    let jobs: Vec<_> = WORLDS
        .iter()
        .flat_map(|(name, data)| ["gates", "summit"].map(|key| (*name, *data, key)))
        .collect();
    let lines = parallel(&jobs, |&(name, data, key)| {
        let mut session = Session::open(data, true).unwrap();
        let mut left = 0..MAX_TICKS;
        let course = points(name, key);
        let passed = course.iter().take_while(|goal| {
            let command = Command {
                mode: Mode::Auto,
                steer: 0,
                throttle: 0,
                goal: **goal,
                traction_loss: false,
            };
            left.any(|_| {
                let frame = session.advance(command).unwrap();
                let gap = [
                    frame.x_mm - i64::from(goal[0]),
                    frame.y_mm - i64::from(goal[1]),
                ]
                .map(|v| v as f64 / 1e3);
                gap[0].hypot(gap[1]) < 4.5
            })
        });
        let passed = passed.count();
        let spent = left.start;
        (
            passed == course.len(),
            format!("{name} {key}: {passed}/{} em {spent}", course.len()),
        )
    });
    println!("{lines:#?}");
    assert!(lines.iter().all(|line| line.0));
}

#[test]
fn the_hovercraft_crosses_water_and_takes_a_second_destination() {
    use super::terrain::Terrain;
    // Destinos na água e depois em terra: o mar da costa e o lago da serra.
    for (name, wet) in [("costa", [0, -168_000]), ("serra", [-190_000, -400_000])] {
        let data = world(name).unwrap();
        let terrain = Terrain::load(data).unwrap();
        assert!(
            terrain.shore(i64::from(wet[0]) * 1000, i64::from(wet[1]) * 1000) < -3_000_000,
            "{name}: o destino não está na água"
        );
        let mut vehicle = Buggies::open(data, Buggy::Lontra).unwrap();
        let start = vehicle.frame().place;
        let ashore = [start[0] as i32, start[1] as i32];
        for goal in [wet, ashore] {
            let mut command = command(&vehicle, Mode::Auto);
            command.goal = goal;
            let mut last = vehicle.advance(command).unwrap();
            let (mut sunk, mut tipped, mut low) = (0, 0, f64::MAX);
            for _ in 0..12_000 {
                last = vehicle.advance(command).unwrap();
                tipped += u32::from(last.phase == Phase::Tipped);
                let [x, y] = [0, 1].map(|i| last.place[i] as f64 / 1e3);
                if terrain.shore(last.place[0] * 1000, last.place[1] * 1000) < -2_000_000 {
                    sunk += 1;
                    low = low.min(last.place[2] as f64 / 1e3 - vehicle.surface(x, y));
                }
                if last.phase == Phase::Arrived && last.speed.abs() < 100 {
                    break;
                }
            }
            println!(
                "{name} {goal:?}: {:?} em {} s, sobre a água {sunk} passos, altura mínima {low:.2}, em {:?}",
                last.phase,
                last.tick / 20,
                last.place
            );
            assert_eq!(last.phase, Phase::Arrived, "{name} {goal:?}: {last:?}");
            assert_eq!(tipped, 0, "{name} {goal:?}");
            assert!(sunk > 20 && low > 0.6, "{name} {goal:?}: {sunk} {low}");
            assert_ne!(last.cause, Cause::Water);
        }
    }
}

#[test]
fn the_hovercraft_needs_air() {
    for name in ["lua", "gelo", "noctis"] {
        assert!(
            Buggies::open(world(name).unwrap(), Buggy::Lontra).is_err(),
            "{name}"
        );
    }
}
