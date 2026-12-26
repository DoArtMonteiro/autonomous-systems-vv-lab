//! Cegonha: parada nas três rodas, descola, voa, pousa e rola até ao destino, aceita outro, e não
//! rebenta quando a comandam mal. Os pedidos com a avaria valem também para o Pelicano.
use super::flight::{Cause, Command, Frame, Phase, Scenario, Verdict};
use super::plane::strip::Ground;
use super::plane::{Plane, Seaplane, level};
use super::session::Mode;
use super::sky::compass;
use super::terrain::Terrain;
use super::tests::parallel;
use super::vector::V;
use super::wheels::micro;
use super::{WORLDS, world};

/// Mundos onde há ar e chão para a Cegonha.
const FIT: [&str; 4] = ["costa", "serra", "karst", "ilhas"];

fn open(name: &str, scenario: Scenario) -> Seaplane {
    Seaplane::open(world(name).unwrap(), Plane::Cegonha, scenario).unwrap()
}

fn auto(plane: &Seaplane) -> Command {
    Command {
        mode: Mode::Auto,
        lean: [0, 0],
        lift: 0,
        turn: 0,
        legs: false,
        goal: plane.frame().goal,
        exact: false,
        failure: false,
        wind: false,
        stop: false,
    }
}

fn goal(at: V) -> [i32; 2] {
    [(at.0 * 1e3) as i32, (at.1 * 1e3) as i32]
}

fn gap(frame: &Frame, goal: [i32; 2]) -> f64 {
    f64::hypot(
        frame.place[0] as f64 - f64::from(goal[0]),
        frame.place[1] as f64 - f64::from(goal[1]),
    ) / 1e3
}

fn lost(frame: &Frame) -> bool {
    matches!(frame.phase, Phase::Lost | Phase::Tipped)
}

/// Os limites de m28_flight_timeline.gd, que a cena aplica a cada passo.
fn check(frame: &Frame) {
    let within = |values: &[i64], most: i64| values.iter().all(|v| v.unsigned_abs() <= most as u64);
    let good = within(&frame.place, 1_500_000)
        && within(&frame.velocity, 400_000)
        && within(&frame.spin, 60_000)
        && within(&frame.gimbal, 1000)
        && frame.stroke.iter().all(|s| (0..=3000).contains(s))
        && within(&frame.site, 1_500_000)
        && within(&frame.touch, 400_000)
        && within(&frame.wind, 60_000)
        && (0..=1000).contains(&frame.throttle)
        && (0..=1000).contains(&frame.fuel)
        && (0..=1000).contains(&frame.tilt)
        && (0..=1_500_000).contains(&frame.height)
        && (0..=400_000).contains(&frame.struck);
    let norm: f64 = frame.attitude.iter().map(|v| (*v as f64).powi(2)).sum();
    assert!(good && (norm.sqrt() / 1e6 - 1.0).abs() < 0.001, "{frame:?}");
}

fn step(plane: &mut Seaplane, command: Command) -> Frame {
    let frame = plane.advance(command).unwrap();
    check(&frame);
    frame
}

/// Até parar no destino ou perder o avião.
fn trip(plane: &mut Seaplane, command: Command, most: u32) -> (Frame, String) {
    let from = plane.frame().tick;
    let mut phases: Vec<Phase> = Vec::new();
    loop {
        let frame = step(plane, command);
        if phases.last() != Some(&frame.phase) {
            phases.push(frame.phase);
        }
        let over = lost(&frame) || frame.phase == Phase::Landed && !frame.pending;
        if over && frame.tick - from > 40 || frame.tick - from >= most {
            let line = format!(
                "{:?} {:?} {:?} em {} s, toque {:?}, a {:.0} m do sítio, {phases:?}",
                frame.verdict,
                frame.phase,
                frame.cause,
                (frame.tick - from) / 20,
                frame.touch,
                gap(&frame, [frame.site[0] as i32, frame.site[1] as i32]),
            );
            return (frame, line);
        }
    }
}

/// Parou no sítio que anunciou.
fn there(frame: &Frame) -> bool {
    let site = [frame.site[0] as i32, frame.site[1] as i32];
    frame.phase == Phase::Landed && !frame.pending && gap(frame, site) < 8.0
}

/// Destinos aceites, longe uns dos outros: pontos em volta do centro que o motor não recusa.
fn places(name: &str, count: usize) -> Vec<[i32; 2]> {
    let plane = open(name, Scenario::Livre);
    let edge = plane.terrain.limit as f64 / 1e6;
    let mut found: Vec<[i32; 2]> = Vec::new();
    for (k, share) in (0..48).map(|k| (k * 5 % 16, [0.55, 0.3, 0.7][(k % 3) as usize])) {
        let at = compass(k, 16) * (edge * share);
        let mut probe = open(name, Scenario::Livre);
        let mut command = auto(&probe);
        command.goal = goal(at);
        let frame = decided(&mut probe, command);
        let fresh = found.iter().all(|other| {
            gap(&frame, *other) > 1.0
                && (at - V(f64::from(other[0]), f64::from(other[1]), 0.0) * 1e-3).length() > 90.0
        });
        if frame.pending && matches!(frame.verdict, Verdict::Accepted | Verdict::Moved) && fresh {
            found.push(command.goal);
        }
        if found.len() == count {
            break;
        }
    }
    assert_eq!(found.len(), count, "{name}");
    found
}

/// Um passo com o pedido, e os que faltarem para o percurso ficar planeado.
fn decided(plane: &mut Seaplane, command: Command) -> Frame {
    let mut frame = step(plane, command);
    while plane.planning() {
        frame = step(plane, command);
    }
    frame
}

fn pitch(plane: &Seaplane) -> f64 {
    plane.attitude.turn(V(0.0, 1.0, 0.0)).2.asin().to_degrees()
}

/// Altura de onde se larga o avião sobre a água, em metros.
const PROBE: f64 = 6.0;

#[test]
fn the_bush_plane_is_offered_where_there_is_air_and_ground() {
    for (name, data) in WORLDS {
        let thin = "The Martian air is too thin for this wing.";
        let none = "There is no air here, so wings produce no lift.";
        let rough = "No smooth strip long enough to take off.";
        let expected = match *name {
            "sal" | "colinas" | "desfiladeiro" | "noctis" => Some(thin),
            "lua" | "gelo" => Some(none),
            "tita" | "vulcao" => Some(rough),
            _ => None,
        };
        for scenario in [Scenario::Livre, Scenario::Salto, Scenario::Descida] {
            let found = Seaplane::open(data, Plane::Cegonha, scenario).err();
            assert_eq!(found, expected, "{name} {scenario:?}");
        }
        assert_eq!(FIT.contains(name), expected.is_none(), "{name}");
    }
    let slope = Seaplane::open(world("costa").unwrap(), Plane::Cegonha, Scenario::Encosta);
    assert_eq!(
        slope.err(),
        Some("A bush plane needs level ground, not a slope landing.")
    );
}

#[test]
fn the_bush_plane_sits_still_on_its_three_wheels() {
    for name in FIT {
        for wind in [false, true] {
            let mut plane = open(name, Scenario::Livre);
            let command = Command {
                wind,
                ..auto(&plane)
            };
            let start = plane.frame();
            let mut last = plane.frame();
            for _ in 0..600 {
                last = step(&mut plane, command);
                assert!((pitch(&plane) - 11.98).abs() < 1.5, "{name} {last:?}");
            }
            let moved = (0..3)
                .map(|k| (last.place[k] - start.place[k]).abs())
                .max()
                .unwrap();
            assert!(moved < 100, "{name} {wind}: {moved} mm");
            assert!(
                last.stroke[..3].iter().all(|s| (40..110).contains(s)) && last.stroke[3] == 0,
                "{name} {last:?}"
            );
            assert_eq!((last.phase, last.height), (Phase::Landed, 0), "{name}");
        }
    }
}

#[test]
fn every_scenario_ends_on_the_ground_in_every_world() {
    let grid: Vec<_> = FIT
        .into_iter()
        .flat_map(|name| (0..3).map(move |kind| (name, kind)))
        .collect();
    let results = parallel(&grid, |&(name, kind)| {
        let scenario = [Scenario::Salto, Scenario::Descida, Scenario::Descida][kind];
        let mut plane = open(name, scenario);
        let command = Command {
            failure: kind == 2,
            ..auto(&plane)
        };
        let (last, line) = if kind == 2 {
            // Sem motor o destino perde-se: basta ficar inteiro no chão.
            let mut last = plane.frame();
            for _ in 0..3_000 {
                last = step(&mut plane, command);
            }
            let line = format!("{:?} {:?}", last.phase, last.cause);
            (last, line)
        } else {
            trip(&mut plane, command, 9_000)
        };
        let good = if kind == 2 {
            last.phase == Phase::Landed
        } else {
            there(&last)
        };
        (kind, good, format!("{name} {kind}: {line}"))
    });
    for (_, good, line) in &results {
        println!("{good} {line}");
    }
    let failed: Vec<&String> = results
        .iter()
        .filter(|r| r.0 < 2 && !r.1)
        .map(|r| &r.2)
        .collect();
    assert!(failed.is_empty(), "{failed:?}");
    // Sem motor há perdas, contadas no ensaio longo. Os quatro mundos pousam inteiros neste cenário.
    let whole = results.iter().filter(|r| r.0 == 2 && r.1).count();
    assert!(whole >= 4, "{whole}");
}

#[test]
fn destinations_follow_one_another_in_every_world() {
    let results = parallel(&FIT, |name| {
        let list = places(name, 3);
        let mut plane = open(name, Scenario::Livre);
        let mut command = auto(&plane);
        let home = command.goal;
        let mut lines = vec![name.to_string()];
        let mut good = true;
        for next in list.into_iter().chain([home]) {
            command.goal = next;
            command.wind = !command.wind;
            let (last, line) = trip(&mut plane, command, 9_000);
            good &= there(&last);
            lines.push(format!("{next:?}: {line}"));
        }
        (good, lines.join("\n    "))
    });
    for (good, line) in &results {
        println!("{good} {line}");
    }
    assert!(results.iter().all(|r| r.0));
}

/// Leva a Cegonha, no salto, até `height` milímetros acima do chão.
fn climbing(name: &str, height: i64) -> (Seaplane, Command) {
    let mut plane = open(name, Scenario::Salto);
    let command = auto(&plane);
    for _ in 0..6_000 {
        let frame = step(&mut plane, command);
        assert!(!lost(&frame), "{name}: {frame:?}");
        if frame.height >= height && frame.phase != Phase::Taxi {
            return (plane, command);
        }
    }
    panic!("{name}: não subiu a {height} mm");
}

#[test]
fn a_destination_or_a_stop_in_flight_is_obeyed() {
    let grid: Vec<_> = FIT
        .into_iter()
        .flat_map(|name| [(name, false), (name, true)])
        .collect();
    let results = parallel(&grid, |&(name, stop)| {
        let next = places(name, 1)[0];
        let (mut plane, mut command) = climbing(name, 7_000);
        if stop {
            command.stop = true;
        } else {
            command.goal = next;
        }
        let first = step(&mut plane, command);
        command.stop = false;
        let (last, line) = trip(&mut plane, command, 9_000);
        let good = if stop {
            first.halted && last.phase == Phase::Landed && !last.pending
        } else {
            first.pending && there(&last)
        };
        (good, format!("{name} parar {stop}: {line}"))
    });
    for (good, line) in &results {
        println!("{good} {line}");
    }
    assert!(results.iter().all(|r| r.0));
}

#[test]
fn a_destination_that_changes_every_step_ends_at_the_last_one() {
    let grid = [(Plane::Cegonha, "costa"), (Plane::Pelicano, "ilhas")];
    let results = parallel(&grid, |&(kind, name)| {
        let data = world(name).unwrap();
        let mut plane = Seaplane::open(data, kind, Scenario::Livre).unwrap();
        let mut command = auto(&plane);
        let home = command.goal;
        let around = if kind == Plane::Cegonha {
            places(name, 3)
        } else {
            plane.terrain.sea_gates.clone()
        };
        for tick in 0..2_400 {
            command.goal = around[tick % around.len()];
            assert!(!lost(&step(&mut plane, command)), "{kind:?} {tick}");
        }
        command.goal = home;
        let (last, line) = trip(&mut plane, command, 12_000);
        println!("{kind:?}: {line}");
        last.phase == Phase::Landed && !last.pending && gap(&last, home) < 14.0
    });
    assert!(results.iter().all(|good| *good), "{results:?}");
}

#[test]
fn unusable_destinations_say_why_and_keep_the_current_trip() {
    let cases = [
        ("ilhas", [700_000, -700_000], Verdict::Water),
        ("serra", [518_000, 0], Verdict::Steep),
    ];
    for (name, bad, reason) in cases {
        // Parado, sem viagem: recusa e fica.
        let mut plane = open(name, Scenario::Livre);
        let mut command = auto(&plane);
        command.goal = bad;
        let frame = step(&mut plane, command);
        assert_eq!((frame.verdict, frame.pending), (reason, false), "{name}");
        // A caminho: a viagem continua até ao sítio anterior, com a razão à vista.
        let (mut plane, mut command) = climbing(name, 7_000);
        let wanted = plane.frame().site;
        command.goal = bad;
        let frame = step(&mut plane, command);
        assert_eq!((frame.verdict, frame.pending), (reason, true), "{name}");
        assert_eq!(frame.site, wanted, "{name}");
        let (last, line) = trip(&mut plane, command, 9_000);
        assert!(there(&last) && last.site == wanted, "{name}: {line}");
        assert_eq!(last.verdict, reason, "{name}");
    }
    // O hidroavião faz o mesmo com terra.
    let data = world("ilhas").unwrap();
    let mut plane = Seaplane::open(data, Plane::Pelicano, Scenario::Salto).unwrap();
    let mut command = auto(&plane);
    for _ in 0..1_200 {
        step(&mut plane, command);
    }
    let wanted = plane.frame().site;
    let land = plane.terrain.start;
    command.goal = [(land.0 / 1000) as i32, (land.1 / 1000) as i32];
    let frame = step(&mut plane, command);
    assert_eq!((frame.verdict, frame.pending), (Verdict::Land, true));
    assert_eq!(frame.site, wanted);
    let (last, line) = trip(&mut plane, command, 9_000);
    assert!(last.site == wanted && last.phase == Phase::Landed, "{line}");
}

#[test]
fn a_refused_destination_with_the_engine_out_leaves_the_plane_where_it_is() {
    let cases = [(Plane::Cegonha, "serra"), (Plane::Pelicano, "ilhas")];
    for (kind, name) in cases {
        let mut plane = Seaplane::open(world(name).unwrap(), kind, Scenario::Livre).unwrap();
        let mut command = auto(&plane);
        command.failure = true;
        step(&mut plane, command);
        let start = plane.frame();
        command.goal = if kind == Plane::Cegonha {
            // Uma encosta.
            [518_000, 0]
        } else {
            let land = plane.terrain.start;
            [(land.0 / 1000) as i32, (land.1 / 1000) as i32]
        };
        let refused = step(&mut plane, command);
        assert!(
            !refused.pending && !matches!(refused.verdict, Verdict::Accepted | Verdict::Moved),
            "{kind:?} {refused:?}"
        );
        command.failure = false;
        let mut last = refused;
        for _ in 0..600 {
            last = step(&mut plane, command);
        }
        assert_eq!(last.phase, Phase::Landed);
        assert!(gap(&last, [start.place[0] as i32, start.place[1] as i32]) < 3.0);
    }
}

#[test]
fn a_destination_asked_for_after_a_failure_waits_for_the_repair() {
    // O destino chega depois da avaria, no mesmo passo dela, ou com o regresso a autónomo.
    let next = places("costa", 1)[0];
    let results = parallel(&[0, 1, 2], |&case| {
        let mut plane = open("costa", Scenario::Salto);
        let mut command = auto(&plane);
        for _ in 0..100 {
            step(&mut plane, command);
        }
        command.failure = true;
        if case == 1 {
            command.goal = next;
        }
        assert_eq!(step(&mut plane, command).pending, case == 1, "{case}");
        if case == 0 {
            command.goal = next;
            step(&mut plane, command);
        }
        command.mode = Mode::Assist;
        step(&mut plane, command);
        command.mode = Mode::Auto;
        command.goal = next;
        assert!(step(&mut plane, command).pending, "{case}");
        for _ in 0..600 {
            assert!(step(&mut plane, command).pending, "{case}");
        }
        command.failure = false;
        let (last, line) = trip(&mut plane, command, 9_000);
        println!("{case}: {line}");
        there(&last) && gap(&last, next) < 40.0
    });
    assert!(results.iter().all(|good| *good), "{results:?}");
}

/// Sem motor no ar, pede `next`, com ou sem passagem pelo comando assistido. Devolve a que distância
/// ficou e como.
fn glide(kind: Plane, name: &str, next: [i32; 2], takeover: bool) -> (f64, Frame) {
    let mut plane = Seaplane::open(world(name).unwrap(), kind, Scenario::Descida).unwrap();
    let mut command = auto(&plane);
    command.failure = true;
    step(&mut plane, command);
    if takeover {
        command.mode = Mode::Assist;
    }
    command.goal = next;
    step(&mut plane, command);
    command.mode = Mode::Auto;
    let mut last = plane.frame();
    for _ in 0..3_000 {
        last = step(&mut plane, command);
    }
    (gap(&last, next), last)
}

/// Regressão: ao voltar a autónomo sem motor, o destino ficava pendente mas o avião desviava-se.
#[test]
fn a_takeover_without_an_engine_still_glides_to_the_destination() {
    let sea = |x: i32, y: i32| (Plane::Pelicano, "ilhas", [x, y]);
    let data = world("ilhas").unwrap();
    let gates = Seaplane::open(data, Plane::Pelicano, Scenario::Livre)
        .unwrap()
        .terrain
        .sea_gates
        .clone();
    // O Pelicano aqui; a Cegonha no ensaio seguinte.
    let grid: Vec<_> = gates.iter().map(|g| sea(g[0], g[1])).collect();
    let results = parallel(&grid, |&(kind, name, next)| {
        let (straight, _) = glide(kind, name, next, false);
        let (taken, last) = glide(kind, name, next, true);
        println!("{kind:?} {next:?}: a {straight:.0} m direto, {taken:.0} m com passagem");
        assert_eq!(last.phase, Phase::Landed, "{kind:?} {next:?} {last:?}");
        taken < straight + 60.0
    });
    assert!(results.iter().all(|good| *good), "{results:?}");
}

#[test]
fn an_unreachable_destination_without_an_engine_still_lands_safely() {
    let cases = [
        (Plane::Cegonha, "serra", places("serra", 3)),
        (Plane::Pelicano, "ilhas", vec![[-700_000, 700_000]]),
    ];
    for (kind, name, list) in cases {
        let far = *list
            .iter()
            .max_by_key(|at| i64::from(at[0]).pow(2) + i64::from(at[1]).pow(2))
            .unwrap();
        let (away, last) = glide(kind, name, far, true);
        assert_eq!(last.phase, Phase::Landed, "{kind:?} {away:.0} {last:?}");
    }
}

#[test]
fn an_engine_failure_at_several_heights_never_stops_the_engine() {
    // Alturas em milímetros. A contagem de pousos inteiros só pode subir: ver o ensaio longo.
    let grid: Vec<_> = FIT
        .into_iter()
        .flat_map(|name| [1_000, 3_000, 6_000, 9_000].map(|height| (name, height)))
        .collect();
    let results = parallel(&grid, |&(name, height)| {
        let (mut plane, mut command) = climbing(name, height);
        command.failure = true;
        let mut last = plane.frame();
        for _ in 0..3_000 {
            last = step(&mut plane, command);
        }
        println!("{name} {height}: {:?} {:?}", last.phase, last.cause);
        assert!(matches!(
            last.phase,
            Phase::Landed | Phase::Lost | Phase::Tipped
        ));
        last.phase == Phase::Landed
    });
    let landed = results.iter().filter(|good| **good).count();
    println!("{landed}/{}", results.len());
    // Observado: 7 de 16 pousam inteiros, já sem contar o fundo do mar como chão.
    assert!(landed >= 7, "{landed}");
}

/// Sem motor, o assistido com o comando em neutro plana. Antes pedia a velocidade de cruzeiro,
/// mergulhava para a ganhar e o autónomo recebia o avião sem altura.
#[test]
fn neutral_assist_without_an_engine_keeps_the_glide() {
    let results = parallel(&FIT, |&name| {
        // Inteiros sem tocar no comando e com cinco segundos de assistido em neutro.
        let (mut whole, mut cases) = ([0_u32; 2], [0_u32; 2]);
        let mut spent = 0.0_f64;
        for late in [60, 120, 200, 280, 360, 450, 560, 700] {
            for (side, assist) in [false, true].into_iter().enumerate() {
                let mut plane = open(name, Scenario::Salto);
                let mut command = auto(&plane);
                let mut airborne = 0;
                for _ in 0..6_000 {
                    airborne += u32::from(step(&mut plane, command).height > 1_000);
                    if airborne == late {
                        break;
                    }
                }
                if airborne < late {
                    continue;
                }
                command.failure = true;
                cases[side] += 1;
                let energy = |plane: &Seaplane| {
                    let speed = plane.velocity.length();
                    plane.place.2 + speed * speed / (2.0 * 9.81)
                };
                let (before, high) = (energy(&plane), plane.frame().height > 20_000);
                if assist {
                    command.mode = Mode::Assist;
                    for _ in 0..100 {
                        step(&mut plane, command);
                    }
                    if high {
                        spent = spent.max(before - energy(&plane));
                    }
                    command.mode = Mode::Auto;
                }
                let mut last = plane.frame();
                for _ in 0..3_000 {
                    last = step(&mut plane, command);
                }
                whole[side] += u32::from(last.phase == Phase::Landed);
            }
        }
        println!(
            "{name}: inteiros {} de {} direto, {} de {} com assistido; {spent:.1} m de energia",
            whole[0], cases[0], whole[1], cases[1]
        );
        (whole, spent)
    });
    // Medido nestes casos: à melhor planagem gastam de 12,3 a 12,9 m de energia; com o assistido
    // anterior, que mergulhava para a velocidade de cruzeiro, de 15,3 a 20,3 m.
    for ([straight, assisted], spent) in results {
        assert!(assisted + 1 >= straight, "{straight} {assisted}");
        assert!(spent < 14.0, "{spent}");
    }
}

#[test]
fn hands_on_the_stick_stall_and_loop_without_breaking_the_engine() {
    // Manual: motor a fundo, manche todo atrás até à perda; depois a picar.
    let mut plane = open("costa", Scenario::Descida);
    let mut command = auto(&plane);
    (command.mode, command.lean, command.lift) = (Mode::Manual, [0, -1000], 1000);
    let mut slowest = i64::MAX;
    for _ in 0..1_200 {
        let frame = step(&mut plane, command);
        slowest = slowest.min(frame.velocity[0].abs() + frame.velocity[1].abs());
    }
    assert!(slowest < 16_000, "{slowest}");
    command.lean = [1000, 1000];
    for _ in 0..1_200 {
        step(&mut plane, command);
    }
    assert!(lost(&plane.frame()), "{:?}", plane.frame());
    // No chão: motor a fundo e pé todo num lado, depois travão e manche à frente.
    for side in [-1000, 1000] {
        let mut plane = open("costa", Scenario::Livre);
        let mut command = auto(&plane);
        (command.mode, command.lift) = (Mode::Manual, 1000);
        let mut turned = 0.0;
        let before = plane.attitude.turn(V(0.0, 1.0, 0.0)).flat().unit();
        for tick in 0..900 {
            if tick == 60 {
                command.turn = side;
            }
            if tick == 200 {
                (command.lift, command.turn, command.lean) = (-1000, 0, [0, 1000]);
            }
            step(&mut plane, command);
            let now = plane.attitude.turn(V(0.0, 1.0, 0.0)).flat().unit();
            turned = f64::max(turned, 1.0 - before.dot(now));
        }
        assert!(turned > 0.3, "{side}: {turned}");
    }
    // Assistido: descola, volteia e volta a autónomo sem destino.
    let mut plane = open("serra", Scenario::Livre);
    let mut command = Command {
        mode: Mode::Assist,
        lift: 1000,
        ..auto(&plane)
    };
    for tick in 0..400 {
        command.lean = [0, if tick > 200 { -700 } else { 0 }];
        step(&mut plane, command);
    }
    for _ in 0..600 {
        command.lean = [800, 0];
        command.lift = 0;
        step(&mut plane, command);
    }
}

#[test]
fn the_same_commands_give_the_same_steps() {
    let run = || {
        let mut plane = open("karst", Scenario::Salto);
        let mut command = auto(&plane);
        let mut frames = Vec::new();
        for tick in 0..3_000 {
            command.failure = tick > 1_900;
            command.wind = tick > 200;
            frames.push(serde_json::to_vec(&step(&mut plane, command)).unwrap());
        }
        frames
    };
    assert_eq!(run(), run());
}

/// Os dois pedidos de cada caso: ângulo em partes de `count` e fração do limite do mundo. `tune`
/// são os conjuntos com que se afinou. `holdout` foi fixado antes de afinar e só se conta.
fn pair(set: &str, k: i64) -> [V; 2] {
    let five = |list: [f64; 5], i: i64| list[(i % 5) as usize];
    match set {
        "tune-a" => [
            compass(k * 7 % 40 * 2 + 1, 80) * five([0.82, 0.62, 0.5, 0.38, 0.2], k),
            compass(k * 11 % 40 * 2, 80) * 0.45,
        ],
        "tune-b" => [
            compass(k * 3 % 40 * 2, 80) * five([0.72, 0.56, 0.44, 0.3, 0.26], k),
            compass(k * 13 % 40 * 2 + 1, 80) * 0.55,
        ],
        _ => [
            compass((k * 23 + 7) % 97, 97) * five([0.74, 0.58, 0.46, 0.34, 0.24], k),
            compass((k * 41 + 13) % 97, 97) * five([0.66, 0.52, 0.4, 0.28, 0.18], k / 5),
        ],
    }
}

/// Pedidos em autónomo, dois por caso. `VV32_SET` escolhe `tune` (por omissão) ou `holdout`.
/// Só escreve contagens e, na afinação, os pedidos aceites que não chegaram.
#[test]
#[ignore = "demorado: varre partidas e destinos da Cegonha"]
fn sweep_of_bush_trips() {
    let held = std::env::var("VV32_SET").is_ok_and(|set| set == "holdout");
    let sets: &[&str] = if held {
        &["holdout"]
    } else {
        &["tune-a", "tune-b"]
    };
    let cases: Vec<(&str, &str, i64)> = FIT
        .into_iter()
        .flat_map(|name| {
            sets.iter()
                .flat_map(move |set| (0..40).map(move |k| (name, *set, k)))
        })
        .collect();
    let results = parallel(&cases, |&(name, set, k)| {
        let mut plane = open(name, Scenario::Livre);
        let edge = plane.terrain.limit as f64 / 1e6;
        let mut command = auto(&plane);
        command.wind = k % 2 == 0;
        // Aceites que chegaram, recusados, perdidos, parados sem chegar e não tentados.
        let mut counts = [0_u32; 5];
        let mut lines = Vec::new();
        for (index, at) in pair(set, k).into_iter().enumerate() {
            command.goal = goal(at * edge);
            let first = decided(&mut plane, command);
            if !first.pending {
                counts[1] += 1;
                continue;
            }
            let (end, line) = trip(&mut plane, command, 12_000);
            if there(&end) {
                counts[0] += 1;
                continue;
            }
            counts[if lost(&end) { 2 } else { 3 }] += 1;
            // O segundo pedido de um caso não se faz depois de o primeiro falhar.
            counts[4] += u32::from(index == 0);
            lines.push(format!("{name} {set} {k} pedido {index}: {line}"));
            break;
        }
        (name, counts, lines)
    });
    for name in FIT {
        let mut total = [0_u32; 5];
        for (_, counts, _) in results.iter().filter(|r| r.0 == name) {
            for (sum, count) in total.iter_mut().zip(counts) {
                *sum += count;
            }
        }
        let [arrived, refused, lost, stuck, skipped] = total;
        println!(
            "{name}: chegou {arrived}, recusado {refused}, perdido {lost}, parado {stuck}, \
             não tentado {skipped}"
        );
    }
    if !held {
        for line in results.iter().flat_map(|r| &r.2) {
            println!("{line}");
        }
    }
}

/// Avarias em voo. `VV32_SET=holdout` usa destinos fixados antes de afinar, e só conta.
#[test]
#[ignore = "demorado: varre avarias da Cegonha"]
fn sweep_of_bush_failures() {
    let held = std::env::var("VV32_SET").is_ok_and(|set| set == "holdout");
    let cases: Vec<(&str, i64, u32)> = FIT
        .into_iter()
        .flat_map(|name| {
            (0..12).flat_map(move |k| [1_u32, 120, 360, 700].map(move |late| (name, k, late)))
        })
        .collect();
    let results = parallel(&cases, |&(name, k, late)| {
        let mut plane = open(name, Scenario::Livre);
        let edge = plane.terrain.limit as f64 / 1e6;
        let mut command = auto(&plane);
        command.goal = goal(if held {
            compass((k * 19 + 5) % 61, 61) * (edge * [0.68, 0.48, 0.3][(k % 3) as usize])
        } else {
            compass(k * 2 + 1, 24) * (edge * [0.75, 0.55, 0.35][(k % 3) as usize])
        });
        let mut airborne = 0;
        for _ in 0..6_000 {
            let frame = step(&mut plane, command);
            airborne += u32::from(frame.height > 1_000);
            if airborne == late {
                break;
            }
        }
        if airborne < late {
            return (name, late, None);
        }
        command.failure = true;
        let height = plane.frame().height / 1000;
        let mut last = plane.frame();
        for _ in 0..4_000 {
            last = step(&mut plane, command);
        }
        if last.phase != Phase::Landed && !held {
            println!("lost: {name} {k} {late} from {height} m, {:?}", last.phase);
        }
        (name, late, Some(last.phase == Phase::Landed))
    });
    for name in FIT {
        let of = |want: bool| {
            results
                .iter()
                .filter(|r| r.0 == name && r.2 == Some(want))
                .count()
        };
        println!("{name}: whole {}, lost {}", of(true), of(false));
    }
}

/// Verdade do mar e da água, lida do ficheiro do mundo sem o que o motor lhe acrescenta. Só a costa
/// tem o fundo do mar no relevo sem o cabeçalho o dizer.
fn under_water(raw: &Terrain, name: &str, at: V) -> bool {
    let (x, y) = (micro(at.0), micro(at.1));
    raw.shore(x, y) < 0 || name == "costa" && raw.height(x, y) < 0
}

#[test]
fn no_strip_or_survey_cell_counts_water_as_ground() {
    for name in FIT {
        let raw = Terrain::load(world(name).unwrap()).unwrap();
        let plane = open(name, Scenario::Livre);
        let ground = Ground::survey(&plane.terrain);
        let edge = raw.limit as f64 / 1e6;
        let mut wet = 0;
        let mut runs = 0;
        for j in -60..=60 {
            for i in -60..=60 {
                let at = V(f64::from(i), f64::from(j), 0.0) * (edge / 61.0);
                if under_water(&raw, name, at) {
                    wet += 1;
                    assert!(!ground.good(at), "{name}: {at:?}");
                    // E o motor vê ali menos do que a margem de 4 m que pede a uma faixa.
                    let shore = plane.terrain.shore(micro(at.0), micro(at.1));
                    assert!(shore < 4_000_000, "{name}: {at:?} {shore}");
                }
                if i % 12 != 0 || j % 12 != 0 {
                    continue;
                }
                let landing = ground
                    .landings(&plane.terrain, at, V::default(), None)
                    .into_iter()
                    .map(|arrival| (arrival.run, 140.0));
                let takeoff = ground
                    .departures(&plane.terrain, at, V::default())
                    .into_iter()
                    .map(|run| (run, 150.0));
                for (run, long) in landing.chain(takeoff) {
                    runs += 1;
                    for k in 0..=(long / 3.0) as i32 {
                        let along = run.at + run.way * (f64::from(k) * 3.0);
                        assert!(!under_water(&raw, name, along), "{name}: {along:?}");
                    }
                }
            }
        }
        assert!(wet > 0 && runs > 0, "{name}: {wet} {runs}");
    }
}

#[test]
fn coming_down_over_water_is_a_loss_and_never_a_landing() {
    let results = parallel(&FIT, |&name| {
        let raw = Terrain::load(world(name).unwrap()).unwrap();
        let mut plane = open(name, Scenario::Salto);
        let edge = raw.limit as f64 / 1e6;
        // O ponto de água mais longe de terra.
        let sea = (-60..=60)
            .flat_map(|j| (-60..=60).map(move |i| (i, j)))
            .map(|(i, j)| V(f64::from(i), f64::from(j), 0.0) * (edge / 61.0))
            .filter(|at| under_water(&raw, name, *at))
            .min_by_key(|at| {
                let (x, y) = (micro(at.0), micro(at.1));
                if name == "costa" {
                    raw.height(x, y)
                } else {
                    raw.shore(x, y)
                }
            })
            .unwrap();
        let command = Command {
            failure: true,
            ..auto(&plane)
        };
        plane.place = sea + V(0.0, 0.0, level(&plane.terrain, sea) + PROBE);
        plane.velocity = V(16.0, 0.0, -2.0);
        let mut last = plane.frame();
        for _ in 0..600 {
            last = step(&mut plane, command);
        }
        let at = V(last.place[0] as f64 / 1e3, last.place[1] as f64 / 1e3, 0.0);
        // Só interessa onde acabou: se foi na água, é uma perda e não um pouso.
        let good =
            !under_water(&raw, name, at) || last.phase == Phase::Lost && last.cause == Cause::Water;
        (
            good,
            under_water(&raw, name, at),
            format!("{name}: {last:?}"),
        )
    });
    for (good, wet, line) in &results {
        assert!(*good, "{wet} {line}");
    }
    assert!(results.iter().any(|r| r.1));
}

#[test]
fn on_the_coast_no_engine_descents_never_land_under_the_sea() {
    let raw = Terrain::load(world("costa").unwrap()).unwrap();
    for (scenario, wait) in [
        (Scenario::Descida, 0),
        (Scenario::Descida, 200),
        (Scenario::Salto, 250),
    ] {
        let mut plane = open("costa", scenario);
        let mut command = auto(&plane);
        let mut last = plane.frame();
        for step_ in 0..3_000 {
            command.failure = step_ >= wait;
            last = step(&mut plane, command);
            assert!(last.place[2] > -500, "{last:?}");
        }
        let at = V(last.place[0] as f64 / 1e3, last.place[1] as f64 / 1e3, 0.0);
        assert!(
            last.phase != Phase::Landed || !under_water(&raw, "costa", at),
            "{last:?}"
        );
    }
}

#[test]
fn the_no_engine_descent_lands_whole_on_the_coast() {
    let mut plane = open("costa", Scenario::Descida);
    let command = Command {
        failure: true,
        ..auto(&plane)
    };
    let mut last = plane.frame();
    for _ in 0..3_000 {
        last = step(&mut plane, command);
    }
    println!("costa sem motor: {:?} {:?}", last.phase, last.cause);
    assert_eq!(last.phase, Phase::Landed, "{last:?}");
}

/// Regressão com destinos que a Cegonha alcança mesmo sem motor: os que ficam à volta do
/// estacionamento, onde a descida começa alinhada com uma faixa, e junto aos quais a planagem direta
/// para.
#[test]
fn a_takeover_keeps_a_reachable_destination_of_the_bush_plane() {
    let mut candidates: Vec<(&str, [i32; 2])> = Vec::new();
    for name in ["costa", "serra", "karst"] {
        let plane = open(name, Scenario::Descida);
        let [x, y] = plane.frame().goal;
        let park = V(f64::from(x) / 1e3, f64::from(y) / 1e3, 0.0);
        let edge = plane.terrain.limit as f64 / 1e6 - 5.0;
        candidates.extend(
            [0.0, 80.0, 140.0]
                .into_iter()
                .flat_map(|ring| (0..8).map(move |k| park + compass(k, 8) * ring))
                .filter(|at| at.0.abs().max(at.1.abs()) < edge)
                .map(|at| (name, goal(at))),
        );
        candidates.dedup();
    }
    let results = parallel(&candidates, |&(name, next)| {
        let (straight, landed) = glide(Plane::Cegonha, name, next, false);
        if straight >= 90.0 || landed.phase != Phase::Landed {
            return None;
        }
        let (taken, last) = glide(Plane::Cegonha, name, next, true);
        println!("Cegonha {name} {next:?}: a {straight:.0} m direto, {taken:.0} m com passagem");
        Some(last.phase == Phase::Landed && taken < straight + 30.0)
    });
    let reached: Vec<bool> = results.into_iter().flatten().collect();
    assert!(!reached.is_empty() && reached.iter().all(|good| *good));
}
