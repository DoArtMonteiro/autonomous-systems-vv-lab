//! Testes do modelo recreativo. Não iniciam sessões nem gravam trajetórias.
use super::SALT;
use super::fixed::{PPM, TURN, bearing, cos, sin, wrap};
use super::guidance::Phase;
use super::session::{Cause, Command, Frame, MAX_TICKS, Mode, Session};
use super::terrain::Terrain;
use super::vehicle::{COASTING, Contact, Demand, Vehicle};

const LIMIT: i64 = 88_000_000;

const FAR: [i32; 2] = [56_000, 52_000];

fn command(mode: Mode, steer: i32, throttle: i32) -> Command {
    Command {
        mode,
        steer,
        throttle,
        goal: FAR,
        traction_loss: false,
    }
}

fn drive(session: &mut Session, command: Command, ticks: u32) -> Vec<Frame> {
    (0..ticks)
        .map(|_| session.advance(command).unwrap())
        .collect()
}

fn last(frames: &[Frame]) -> &Frame {
    frames.last().unwrap()
}

#[test]
fn angles_match_known_values() {
    for degrees in -720..720 {
        let radians = f64::from(degrees).to_radians();
        let angle = i64::from(degrees) * PPM;
        assert!((sin(angle) as f64 / 1e6 - radians.sin()).abs() < 1e-5);
        assert!(
            (cos(angle + PPM / 2) as f64 / 1e6 - (radians + 0.5f64.to_radians()).cos()).abs()
                < 1e-4
        );
        let (east, north) = (radians.sin() * 5e6, radians.cos() * 5e6);
        assert!(
            wrap(bearing(east as i64, north as i64) - angle).abs() < 20_000,
            "{degrees}"
        );
    }
}

#[test]
fn terrain_is_continuous_and_bounded() {
    let terrain = Terrain::load(SALT).unwrap();
    assert!(terrain.stones.len() > 20);
    let file = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/desktop/cinematic/terrain/travessia25.bin"
    );
    let sha = <sha2::Sha256 as sha2::Digest>::digest(std::fs::read(file).unwrap());
    assert_eq!(super::terrain::identity(SALT), format!("{sha:x}"));
    // Percorre as arestas e as diagonais das células, onde a interpolação muda de triângulo.
    for i in -700..700 {
        let (x, y) = (i * 125_000, -i * 125_000 + 62_500);
        let here = terrain.height(x, y);
        for (dx, dy) in [(50, 0), (0, 50), (-50, 0), (0, -50), (50, 50)] {
            assert!((terrain.height(x + dx, y + dy) - here).abs() < 400);
        }
        assert!((0..=PPM).contains(&terrain.sand(x, y)));
    }
    let edge = terrain.height(i64::MAX / 4, 0);
    assert_eq!(edge, terrain.height(96_000_000, 0));
}

#[test]
fn refuses_unknown_fields_and_out_of_range_commands() {
    let text = |extra: &str| {
        format!(
            r#"{{"mode":"manual","steer":0,"throttle":0,"goal":[0,0],"traction_loss":false{extra}}}"#
        )
    };
    assert!(serde_json::from_str::<Command>(&text("")).is_ok());
    assert!(serde_json::from_str::<Command>(&text(r#","seed":0"#)).is_err());
    assert!(serde_json::from_str::<Command>(r#"{"mode":"auto"}"#).is_err());
    let mut session = Session::open(SALT, false).unwrap();
    for bad in [
        Command {
            steer: 1001,
            ..command(Mode::Manual, 0, 0)
        },
        Command {
            throttle: i32::MIN,
            ..command(Mode::Manual, 0, 0)
        },
        Command {
            goal: [86_001, 0],
            ..command(Mode::Manual, 0, 0)
        },
    ] {
        assert!(session.advance(bad).is_err());
    }
    assert_eq!(session.frame().tick, 0);
}

#[test]
fn session_ends_at_the_tick_limit() {
    let mut session = Session::open(SALT, false).unwrap();
    for _ in 0..MAX_TICKS {
        session.advance(command(Mode::Manual, 0, 0)).unwrap();
    }
    assert!(session.advance(command(Mode::Manual, 0, 0)).is_err());
}

#[test]
fn equal_commands_give_equal_states() {
    let run = || {
        let mut session = Session::open(SALT, false).unwrap();
        let mut frames = drive(&mut session, command(Mode::Manual, 300, 1000), 60);
        frames.extend(drive(&mut session, command(Mode::Auto, 0, 0), 120));
        frames
    };
    assert_eq!(run(), run());
}

#[test]
fn speed_ramps_coasts_brakes_and_reverses_without_jumps() {
    let mut session = Session::open(SALT, false).unwrap();
    let mut frames = drive(&mut session, command(Mode::Manual, 0, 1000), 45);
    assert!(last(&frames).speed_mm_s > 2_600, "{:?}", last(&frames));
    let coast = drive(&mut session, command(Mode::Manual, 0, 0), 10);
    assert!(last(&coast).speed_mm_s > 1_800 && last(&coast).speed_mm_s < 2_800);
    let brake = drive(&mut session, command(Mode::Manual, 0, -1000), 60);
    let stop = brake.iter().position(|f| f.speed_mm_s <= 100).unwrap();
    assert!(stop < 18, "{stop}");
    assert!(last(&brake).speed_mm_s < -900);
    assert!(
        brake.iter().any(|f| f.sway[0] < -300),
        "a travagem baixa a frente"
    );
    frames.extend(coast);
    frames.extend(brake);
    for pair in frames.windows(2) {
        assert!((pair[1].speed_mm_s - pair[0].speed_mm_s).abs() <= 270);
    }
}

#[test]
fn steering_is_rate_limited_and_reverse_mirrors_the_turn() {
    let mut session = Session::open(SALT, false).unwrap();
    let turn = drive(&mut session, command(Mode::Manual, 1000, 1000), 25);
    assert!(turn[0].curve > 0 && turn[0].curve < 60);
    assert!(
        turn.windows(2)
            .all(|p| (p[1].curve - p[0].curve).abs() <= 45)
    );
    let start = turn[0].yaw_mdeg;
    assert!(last(&turn).yaw_mdeg > start + 10_000);
    let mut session = Session::open(SALT, false).unwrap();
    let back = drive(&mut session, command(Mode::Manual, 1000, -1000), 25);
    assert!(last(&back).yaw_mdeg < 45_000 - 5_000);
}

#[test]
fn turns_on_the_spot_only_when_almost_stopped() {
    let mut session = Session::open(SALT, false).unwrap();
    let frames = drive(&mut session, command(Mode::Manual, 1000, 0), 50);
    let end = last(&frames);
    assert!(end.pivot == 1000 && end.yaw_mdeg > 90_000);
    assert!((end.x_mm + 62_000).abs() < 20 && (end.y_mm + 58_000).abs() < 20);
    assert!(end.travel_mm[0] > 500 && end.travel_mm[1] < -500);
    // Ao acelerar, a direção volta ao centro antes de o veículo arrancar.
    let away = drive(&mut session, command(Mode::Manual, 0, 1000), 30);
    assert!(away.iter().all(|f| f.pivot == 0 || f.speed_mm_s.abs() < 50));
    assert!(last(&away).speed_mm_s > 500);
}

#[test]
fn injected_failure_slides_then_recovers_without_a_jump() {
    let mut session = Session::open(SALT, false).unwrap();
    let before = drive(&mut session, command(Mode::Manual, 0, 1000), 30);
    let lost = drive(
        &mut session,
        Command {
            traction_loss: true,
            ..command(Mode::Manual, 0, 1000)
        },
        60,
    );
    assert!(
        lost[0].speed_mm_s > last(&before).speed_mm_s - 300,
        "não para num passo"
    );
    let end = last(&lost);
    assert_eq!(end.cause, Cause::Failure);
    assert!(
        end.speed_mm_s < 60 && end.wheel_mm_s > 2_500 && end.slip > 900,
        "{end:?}"
    );
    let back = drive(&mut session, command(Mode::Manual, 0, 1000), 25);
    assert!(back[0].speed_mm_s < 300 && last(&back).speed_mm_s > 2_000);
}

#[test]
fn autonomy_stops_tests_the_ground_and_resumes() {
    let mut session = Session::open(SALT, false).unwrap();
    drive(&mut session, command(Mode::Auto, 0, 0), 60);
    let lost = drive(
        &mut session,
        Command {
            traction_loss: true,
            ..command(Mode::Auto, 0, 0)
        },
        90,
    );
    let phases: Vec<_> = lost.iter().map(|f| f.phase).collect();
    let hold = phases.iter().position(|p| *p == Phase::Hold).expect("para");
    assert!(phases[hold..].contains(&Phase::Back));
    assert!(last(&lost).attempts >= 2 && last(&lost).speed_mm_s.abs() < 200);
    let back = drive(&mut session, command(Mode::Auto, 0, 0), 150);
    assert!(back.iter().any(|f| f.phase == Phase::Resume));
    assert!(
        back.iter()
            .any(|f| f.phase == Phase::Cruise && f.speed_mm_s > 1_000)
    );
    assert_eq!(last(&back).attempts, 0);
}

#[test]
fn autonomy_reaches_goals_clear_of_stones() {
    for goal in [
        FAR,
        [-40_000, 70_000],
        [70_000, -20_000],
        [-14_000, -20_000],
    ] {
        let mut session = Session::open(SALT, false).unwrap();
        let mut worst = i64::MAX;
        let mut touched = 0;
        let mut previous = 45_000;
        let mut arrived = None;
        for _ in 0..3_000 {
            let frame = session
                .advance(Command {
                    goal,
                    ..command(Mode::Auto, 0, 0)
                })
                .unwrap();
            let (terrain, vehicle) = session.parts();
            worst = worst.min(terrain.clearance(vehicle.x, vehicle.y));
            touched += u32::from(matches!(frame.cause, Cause::Stone | Cause::Rear));
            let turn = wrap((frame.yaw_mdeg - previous) * 1000).abs();
            assert!(turn < 6 * PPM, "o rumo salta {turn} em {}", frame.tick);
            previous = frame.yaw_mdeg;
            if frame.phase == Phase::Arrived {
                arrived = Some(frame);
                break;
            }
        }
        let frame =
            arrived.unwrap_or_else(|| panic!("sem chegada a {goal:?}: {:?}", session.frame()));
        println!(
            "{goal:?} em {} passos, folga {} mm",
            frame.tick,
            worst / 1000
        );
        assert_eq!(touched, 0, "{goal:?}");
        assert!(worst > 1_300_000, "{goal:?} {worst}");
    }
}

#[test]
fn modes_hand_over_without_moving_the_vehicle() {
    let mut session = Session::open(SALT, false).unwrap();
    let mut before = drive(&mut session, command(Mode::Manual, 0, 1000), 20)
        .pop()
        .unwrap();
    for (mode, steer) in [
        (Mode::Assist, 400),
        (Mode::Assist, 0),
        (Mode::Auto, 0),
        (Mode::Manual, 0),
        (Mode::Auto, 0),
    ] {
        for frame in drive(&mut session, command(mode, steer, 0), 12) {
            assert!((frame.speed_mm_s - before.speed_mm_s).abs() <= 270);
            assert!((frame.curve - before.curve).abs() <= 45);
            assert!(
                (frame.x_mm - before.x_mm).abs() < 330 && (frame.y_mm - before.y_mm).abs() < 330
            );
            before = frame;
        }
    }
    // Largar os comandos em modo assistido devolve a rota ao controlador.
    let assisted = drive(&mut session, command(Mode::Assist, 0, 1000), 3);
    assert!(assisted.iter().all(|f| f.phase == Phase::Driver));
    let returned = drive(&mut session, command(Mode::Assist, 0, 0), 8);
    assert!(returned[2].phase == Phase::Driver && last(&returned).phase != Phase::Driver);
}

#[test]
fn a_new_goal_during_the_drive_changes_the_route() {
    let mut session = Session::open(SALT, false).unwrap();
    drive(&mut session, command(Mode::Auto, 0, 0), 80);
    let goal = [-70_000, 10_000];
    let frames = drive(
        &mut session,
        Command {
            goal,
            ..command(Mode::Auto, 0, 0)
        },
        900,
    );
    assert!(
        frames.iter().any(|f| f.phase == Phase::Arrived),
        "{:?}",
        last(&frames)
    );
}

#[test]
fn slip_face_exceeds_grip_and_a_parked_vehicle_holds_on_the_slope() {
    let terrain = Terrain::load(SALT).unwrap();
    // Face de deslizamento da duna, a subir para oeste.
    let mut vehicle = Vehicle::at(42_000_000, -34_000_000, 270 * PPM);
    let climb = Demand {
        speed: 3_000_000,
        slowing: COASTING,
        ..Demand::default()
    };
    let mut slipped = false;
    let mut top = i64::MIN;
    for _ in 0..150 {
        vehicle.advance(&terrain, climb, false);
        slipped |= vehicle.slip > 300_000;
        top = top.max(vehicle.ground(&terrain).grade);
    }
    assert!(slipped && top > 400_000, "declive {top}");
    assert!(
        vehicle.x > 31_000_000,
        "a face não deve ser transponível: {}",
        vehicle.x
    );

    // Encosta suave a barlavento: parado, fica no lugar.
    let mut parked = Vehicle::at(20_000_000, -34_000_000, 90 * PPM);
    assert!(parked.ground(&terrain).grade > 80_000);
    let origin = (parked.x, parked.y);
    for _ in 0..100 {
        parked.advance(&terrain, Demand::default(), false);
    }
    assert_eq!(origin, (parked.x, parked.y));
}

#[test]
fn stones_and_edges_block_but_allow_reversing() {
    let terrain = Terrain::load(SALT).unwrap();
    let stone = terrain.stones.iter().max_by_key(|s| s.radius).unwrap();
    let mut vehicle = Vehicle::at(stone.x, stone.y - stone.radius - 4_000_000, 0);
    let ahead = Demand {
        speed: 2_000_000,
        slowing: COASTING,
        ..Demand::default()
    };
    let mut hit = false;
    for _ in 0..80 {
        vehicle.advance(&terrain, ahead, false);
        hit |= vehicle.contact == Contact::Stone;
    }
    assert!(hit && vehicle.y < stone.y - stone.radius - 1_300_000);
    let y = vehicle.y;
    for _ in 0..30 {
        vehicle.advance(
            &terrain,
            Demand {
                speed: -1_000_000,
                ..ahead
            },
            false,
        );
    }
    assert!(vehicle.y < y - 1_000_000);

    let mut vehicle = Vehicle::at(0, LIMIT - 1_000_000, 0);
    for _ in 0..60 {
        vehicle.advance(&terrain, ahead, false);
        assert!(vehicle.y <= LIMIT);
    }
    assert_eq!(vehicle.contact, Contact::Edge);
}

#[test]
fn body_motion_stays_small_over_rough_ground() {
    let mut session = Session::open(SALT, false).unwrap();
    for tick in 0..900 {
        let steer = if tick / 60 % 2 == 0 { 350 } else { -350 };
        let frame = session.advance(command(Mode::Manual, steer, 1000)).unwrap();
        assert!(
            frame.sway[0].abs() <= 3_000
                && frame.sway[1].abs() <= 3_000
                && frame.sway[2].abs() <= 30
        );
        assert!((0..TURN / 1000).contains(&frame.yaw_mdeg));
        assert!((0..=1000).contains(&frame.slip) && (0..=1000).contains(&frame.grip));
        assert!(serde_json::to_vec(&frame).unwrap().len() < 520);
    }
}

/// Passos em autónomo até o veículo se afastar `distance_mm` do ponto de partida.
fn escape(session: &mut Session, goal: [i32; 2], distance_mm: i64) -> Option<u32> {
    let from = session.frame();
    (1..=600).find(|_| {
        let frame = session
            .advance(Command {
                goal,
                ..command(Mode::Auto, 0, 0)
            })
            .unwrap();
        (frame.x_mm - from.x_mm).abs() + (frame.y_mm - from.y_mm).abs() > distance_mm
    })
}

/// Posições livres com um obstáculo atrás: pedras, limite da área e bolsas entre ambos.
fn cornered() -> Vec<(i64, i64, i64)> {
    let terrain = Terrain::load(SALT).unwrap();
    let mut places = vec![
        (-50_000_000, 300_000 - LIMIT, 0),
        (20_000_000, 300_000 - LIMIT, 0),
        (30_000_000, 300_000 - LIMIT, 0),
    ];
    for stone in &terrain.stones {
        let gap = stone.radius + 2_050_000;
        if stone.x.abs().max(stone.y.abs()) < 70_000_000 {
            places.push((stone.x, stone.y + gap, 0));
        } else if stone.x.abs() > stone.y.abs() {
            let side = stone.x.signum();
            places.push((stone.x + side * gap, stone.y, 180 * PPM + side * 90 * PPM));
        } else {
            let side = stone.y.signum();
            places.push((stone.x, stone.y + side * gap, 90 * PPM + side * 90 * PPM));
        }
    }
    places.retain(|(x, y, yaw)| {
        let free = |o: i64| {
            let (x, y) = (x + o * sin(*yaw) / PPM, y + o * cos(*yaw) / PPM);
            terrain.clearance(x, y) > 1_350_000
        };
        x.abs().max(y.abs()) < LIMIT && free(550_000) && free(-550_000)
    });
    places
}

fn stuck_after_a_failure(goal: [i32; 2]) -> Vec<String> {
    let places = cornered();
    assert!(places.len() > 45, "{}", places.len());
    std::thread::scope(|scope| {
        let runs: Vec<_> = places
            .chunks(places.len().div_ceil(4))
            .map(|part| {
                scope.spawn(move || {
                    let mut stuck = Vec::new();
                    for &(x, y, yaw) in part {
                        let mut session = Session::open(SALT, false).unwrap();
                        *session.parts().1 = Vehicle::at(x, y, yaw);
                        let lost = Command {
                            goal,
                            traction_loss: true,
                            ..command(Mode::Auto, 0, 0)
                        };
                        drive(&mut session, lost, 60);
                        if escape(&mut session, goal, 6_000).is_none() {
                            let end = session.frame();
                            stuck.push(format!("{x} {y} {yaw} {:?} {:?}", end.phase, end.cause));
                        }
                    }
                    stuck
                })
            })
            .collect();
        runs.into_iter().flat_map(|r| r.join().unwrap()).collect()
    })
}

#[test]
fn autonomy_leaves_an_obstacle_behind_after_a_failure() {
    for goal in [[0, 0], [-80_000, -80_000]] {
        let stuck = stuck_after_a_failure(goal);
        assert!(
            stuck.is_empty(),
            "{goal:?} {} presos: {stuck:#?}",
            stuck.len()
        );
    }
}

#[test]
fn autonomy_starts_while_touching_a_stone_behind() {
    let mut session = Session::open(SALT, false).unwrap();
    let stone = session
        .parts()
        .0
        .stones
        .iter()
        .max_by_key(|s| s.radius)
        .unwrap();
    let (x, y) = (stone.x, stone.y + stone.radius + 3_000_000);
    *session.parts().1 = Vehicle::at(x, y, 0);
    let back = drive(&mut session, command(Mode::Manual, 0, -1000), 60);
    assert!(back.iter().any(|f| f.cause == Cause::Rear));
    assert!(
        escape(&mut session, FAR, 6_000).is_some(),
        "{:?}",
        session.frame()
    );
}

/// Passos até à chegada, ou o último estado.
fn arrive(place: (i64, i64, i64), goal: [i32; 2], ticks: u32) -> Result<u32, Box<Frame>> {
    let mut session = Session::open(SALT, false).unwrap();
    *session.parts().1 = Vehicle::at(place.0, place.1, place.2);
    let auto = Command {
        goal,
        ..command(Mode::Auto, 0, 0)
    };
    for tick in 1..=ticks {
        if session.advance(auto).unwrap().phase == Phase::Arrived {
            return Ok(tick);
        }
    }
    Err(Box::new(session.frame()))
}

#[test]
fn autonomy_leaves_pockets_with_obstacles_on_both_sides() {
    // Pedras à frente e atrás, pedra atrás com declive à frente e veículo encostado num declive.
    for (place, goal) in [
        ((-21_909_299, 60_822_314, 98_449_627), [-80_000, -80_000]),
        ((-32_767_626, 61_377_716, 87_658_312), FAR),
        ((-19_726_688, 58_821_500, 330_000_000), FAR),
    ] {
        let end = arrive(place, goal, 4_000);
        assert!(end.is_ok(), "{place:?} {goal:?} {end:?}");
    }
}

/// Varrimento em volta de todas as pedras. Corre em `--release -- --ignored`.
fn sweep(goal: [i32; 2]) {
    let terrain = Terrain::load(SALT).unwrap();
    let mut places = Vec::new();
    for stone in &terrain.stones {
        for side in 0..6 {
            for facing in 0..4 {
                let (out, yaw) = (side * 60 * PPM, (side * 60 + facing * 90) * PPM);
                let gap = stone.radius + 1_950_000;
                let (x, y) = (
                    stone.x + gap * sin(out) / PPM,
                    stone.y + gap * cos(out) / PPM,
                );
                let free = |o: i64| {
                    terrain.clearance(x + o * sin(yaw) / PPM, y + o * cos(yaw) / PPM) > 1_350_000
                };
                if x.abs().max(y.abs()) < LIMIT && free(550_000) && free(-550_000) {
                    places.push((x, y, yaw.rem_euclid(TURN)));
                }
            }
        }
    }
    let total = places.len();
    let lost: Vec<_> = std::thread::scope(|scope| {
        let runs: Vec<_> = places
            .chunks(places.len().div_ceil(7))
            .map(|part| {
                scope.spawn(move || {
                    let mut lost = Vec::new();
                    for &place in part {
                        if let Err(end) = arrive(place, goal, 5_000) {
                            lost.push((place, goal, end));
                        }
                    }
                    lost
                })
            })
            .collect();
        runs.into_iter().flat_map(|r| r.join().unwrap()).collect()
    });
    println!("{total} percursos, {} sem chegada", lost.len());
    for (place, goal, end) in lost.iter().take(25) {
        println!(
            "{place:?} {goal:?} fim {} {} {:?} {:?} tentativas {}",
            end.x_mm, end.y_mm, end.phase, end.cause, end.attempts
        );
    }
    // Exceção conhecida: um declive de areia acima de 25° que encosta o veículo a uma pedra.
    // Aí o controlador para, avisa e volta a tentar. A condução manual também não sai.
    let known = |end: &Frame| (end.x_mm + 19_282).abs() < 500 && (end.y_mm - 60_972).abs() < 500;
    assert!(lost.iter().all(|(_, _, end)| known(end)) && lost.len() <= 2);
}

#[test]
#[ignore = "varrimento longo"]
fn autonomy_sweep_to_the_far_corner() {
    sweep(FAR);
}

#[test]
#[ignore = "varrimento longo"]
fn autonomy_sweep_to_the_near_corner() {
    sweep([-80_000, -80_000]);
}

/// O leitor da cena (`m25_timeline.gd`) recusa campos, listas ou valores fora do contrato.
/// Aqui comparam-se as respostas do motor com as constantes que esse ficheiro declara.
#[test]
fn frames_respect_the_scene_contract() {
    let script = include_str!("../../../desktop/cinematic/scripts/m25_timeline.gd");
    let block = |name: &str, open: char, close: char| {
        let from = script.find(name).unwrap();
        let start = from + script[from..].find(open).unwrap() + 1;
        &script[start..start + script[start..].find(close).unwrap()]
    };
    let words = |text: &str| -> Vec<String> {
        text.split('"')
            .skip(1)
            .step_by(2)
            .map(str::to_owned)
            .collect()
    };
    let ranges: Vec<(String, i64)> = block("const RANGES", '{', '}')
        .split(',')
        .map(|pair| {
            let (name, limit) = pair.split_once(':').unwrap();
            (
                name.trim().trim_matches('"').to_owned(),
                limit.trim().parse().unwrap(),
            )
        })
        .collect();
    let phases = words(block("const PHASES", '[', ']'));
    let causes = words(block("const CAUSES", '[', ']'));
    let lists = [
        ("sway", 3, 3_000),
        ("travel_mm", 6, 10_000_000),
        ("goal", 2, 86_000),
    ];
    let mut fields: Vec<String> = ranges.iter().map(|(name, _)| name.clone()).collect();
    fields.extend(lists.iter().map(|(name, ..)| (*name).to_owned()));
    fields.extend(
        [
            "tick",
            "yaw_mdeg",
            "traction_loss",
            "mode",
            "phase",
            "cause",
        ]
        .map(str::to_owned),
    );
    fields.sort();

    let mut seen = std::collections::BTreeSet::new();
    let mut check = |frame: &Frame| {
        let value = serde_json::to_value(frame).unwrap();
        let object = value.as_object().unwrap();
        let mut keys: Vec<_> = object.keys().cloned().collect();
        keys.sort();
        assert_eq!(keys, fields);
        for (name, limit) in &ranges {
            let number = object[name].as_i64().unwrap();
            assert!(number.abs() <= *limit, "{name} {number}");
        }
        for (name, size, limit) in lists {
            let list = object[name].as_array().unwrap();
            assert_eq!(list.len(), size);
            assert!(
                list.iter().all(|v| v.as_i64().unwrap().abs() <= limit),
                "{name}"
            );
        }
        assert!((0..=359_999).contains(&object["yaw_mdeg"].as_i64().unwrap()));
        assert!(object["traction_loss"].is_boolean());
        let (phase, cause) = (
            object["phase"].as_str().unwrap(),
            object["cause"].as_str().unwrap(),
        );
        assert!(phases.iter().any(|p| p == phase), "{phase}");
        assert!(causes.iter().any(|c| c == cause), "{cause}");
        seen.insert(phase.to_owned());
        seen.insert(cause.to_owned());
    };

    let auto = command(Mode::Auto, 0, 0);
    let lost = |c: Command| Command {
        traction_loss: true,
        ..c
    };
    // Cada percurso: partida opcional e comandos com a sua duração.
    let far_side = Command {
        goal: [-80_000, -80_000],
        ..auto
    };
    let near = Command {
        goal: [-60_000, -50_000],
        ..auto
    };
    type Route = (Option<(i64, i64, i64)>, Vec<(Command, u32)>);
    let routes: Vec<Route> = vec![
        (
            None,
            vec![(auto, 80), (lost(auto), 90), (auto, 100), (near, 400)],
        ),
        (
            None,
            vec![
                (command(Mode::Manual, 0, 1000), 80),
                (lost(command(Mode::Manual, 1000, 1000)), 30),
                (command(Mode::Manual, 1000, -1000), 80),
                (command(Mode::Manual, -1000, 0), 80),
                (command(Mode::Assist, 1000, 1000), 60),
                (command(Mode::Assist, 0, 0), 60),
            ],
        ),
        (
            Some((-50_000_000, 2_000_000 - LIMIT, 0)),
            vec![(command(Mode::Manual, 0, -1000), 60)],
        ),
        (
            Some((-19_726_688, 58_821_500, 330 * PPM)),
            vec![(auto, 400)],
        ),
        (
            Some((-19_726_688, 61_488_500, 30 * PPM)),
            vec![(far_side, 2_000)],
        ),
        (
            Some((-27_185_000, 65_500_000, 0)),
            vec![(command(Mode::Manual, 0, -1000), 80)],
        ),
        // A face mais íngreme da duna, a descer e a subir.
        (
            Some((-19_726_688, 57_500_000, 90 * PPM)),
            vec![
                (command(Mode::Manual, 0, 1000), 80),
                (command(Mode::Manual, 0, -1000), 200),
            ],
        ),
    ];
    for (place, steps) in routes {
        let mut session = Session::open(SALT, false).unwrap();
        if let Some((x, y, yaw)) = place {
            *session.parts().1 = Vehicle::at(x, y, yaw);
        }
        check(&session.frame());
        for (command, ticks) in steps {
            drive(&mut session, command, ticks)
                .iter()
                .for_each(&mut check);
        }
    }
    let missing: Vec<_> = phases
        .iter()
        .chain(&causes)
        .filter(|word| !seen.contains(*word))
        .collect();
    assert!(missing.is_empty(), "por exercitar: {missing:?}");
}

#[test]
fn autonomy_reports_when_it_stops_getting_closer() {
    let mut session = Session::open(SALT, false).unwrap();
    *session.parts().1 = Vehicle::at(-86_800_000, 27_900_000, 254 * PPM);
    let goal = [80_000, -80_000];
    let ended = (0..6_000).any(|_| {
        let auto = Command {
            goal,
            ..command(Mode::Auto, 0, 0)
        };
        let phase = session.advance(auto).unwrap().phase;
        matches!(phase, Phase::Stuck | Phase::Arrived)
    });
    assert!(ended, "{:?}", session.frame());
}
