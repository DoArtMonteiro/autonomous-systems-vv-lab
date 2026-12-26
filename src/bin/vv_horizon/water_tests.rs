//! Hidroavião: descola, voa e amara em todas as direções, e chega à água sem motor.
use super::flight::{Command, Frame, Phase, Scenario, Verdict};
use super::plane::{Plane, Seaplane};
use super::session::Mode;
use super::tests::parallel;
use super::vector::V;
use super::{WORLDS, world};

fn sea(scenario: Scenario) -> Seaplane {
    Seaplane::open(world("ilhas").unwrap(), Plane::Pelicano, scenario).unwrap()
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

/// Voa até ficar parado no destino. Devolve o último estado e os extremos do voo.
fn trip(plane: &mut Seaplane, command: Command, most: u32) -> (Frame, String) {
    let from = plane.frame().tick;
    let (mut high, mut quick, mut slow) = (0, 0, i64::MAX);
    let mut phases: Vec<Phase> = Vec::new();
    loop {
        let frame = plane.advance(command).unwrap();
        if phases.last() != Some(&frame.phase) {
            phases.extend([frame.phase]);
        }
        let [x, y, _] = frame.velocity;
        let pace = f64::hypot(x as f64, y as f64) as i64;
        (high, quick) = (high.max(frame.height), quick.max(pace));
        if frame.height > 20_000 {
            slow = slow.min(pace);
        }
        let over = matches!(frame.phase, Phase::Lost | Phase::Tipped)
            || frame.phase == Phase::Landed && !frame.pending;
        if over || frame.tick - from > most {
            let gap = f64::hypot(
                (frame.place[0] - frame.site[0]) as f64,
                (frame.place[1] - frame.site[1]) as f64,
            ) / 1e3;
            let line = format!(
                "{:?} {:?} {:?} em {} s, altura {high}, velocidade {slow}..{quick}, toque {:?}, a {gap:.1} m, {phases:?}",
                frame.verdict,
                frame.phase,
                frame.cause,
                (frame.tick - from) / 20,
                frame.touch,
            );
            return (frame, line);
        }
    }
}

#[test]
fn the_floatplane_flies_to_every_sea_gate_and_back() {
    let gates = sea(Scenario::Livre).terrain.sea_gates.clone();
    assert!(gates.len() >= 4);
    let grid: Vec<_> = gates
        .iter()
        .flat_map(|goal| [(*goal, false), (*goal, true)])
        .collect();
    let results = parallel(&grid, |(goal, wind)| {
        let mut plane = sea(Scenario::Livre);
        let mut command = auto(&plane);
        let home = command.goal;
        (command.goal, command.wind) = (*goal, *wind);
        let (there, one) = trip(&mut plane, command, 6_000);
        // Continua: volta a sair da água e regressa.
        command.goal = home;
        let (back, two) = trip(&mut plane, command, 6_000);
        let good = |f: &Frame| {
            f.phase == Phase::Landed
                && matches!(f.verdict, Verdict::Accepted | Verdict::Moved)
                && f.touch[0] < 2_000
        };
        let line = format!("{goal:?} vento {wind}: {one}\n    volta {two}");
        (good(&there) && good(&back), line)
    });
    for (good, line) in &results {
        println!("{good} {line}");
    }
    assert!(results.iter().all(|r| r.0));
}

#[test]
fn a_moored_floatplane_floats_level_and_stays_put() {
    let mut plane = sea(Scenario::Livre);
    let command = Command {
        wind: true,
        ..auto(&plane)
    };
    let start = plane.frame();
    let mut last = plane.frame();
    for _ in 0..600 {
        last = plane.advance(command).unwrap();
        assert!(last.height.abs() < 350, "{last:?}");
        assert!(plane.attitude.turn(V(0.0, 0.0, 1.0)).2 > 0.99);
    }
    assert!(
        (0..2).all(|k| (last.place[k] - start.place[k]).abs() < 2_500),
        "{last:?}"
    );
    assert_eq!(last.phase, Phase::Landed);
}

#[test]
fn worlds_without_open_sea_refuse_the_floatplane_with_a_reason() {
    for (name, data) in WORLDS {
        let result = Seaplane::open(data, Plane::Pelicano, Scenario::Livre).map(|_| ());
        println!("{name}: {result:?}");
        assert_eq!(result.is_ok(), *name == "ilhas");
    }
}

#[test]
fn land_is_refused_as_a_destination_for_floats() {
    let mut plane = sea(Scenario::Livre);
    let start = plane.terrain.start;
    let command = Command {
        goal: [(start.0 / 1000) as i32, (start.1 / 1000) as i32],
        ..auto(&plane)
    };
    let frame = plane.advance(command).unwrap();
    assert_eq!((frame.verdict, frame.pending), (Verdict::Land, false));
}

#[test]
fn the_approach_from_the_sea_ends_at_the_mooring() {
    for wind in [false, true] {
        let mut plane = sea(Scenario::Descida);
        let command = Command {
            wind,
            ..auto(&plane)
        };
        let (last, line) = trip(&mut plane, command, 6_000);
        println!("vento {wind}: {line}");
        assert_eq!(last.phase, Phase::Landed);
    }
}

#[test]
fn without_an_engine_the_floatplane_glides_to_the_water() {
    let grid: Vec<u32> = (0..10).map(|i| 100 + 60 * i).collect();
    let results = parallel(&grid, |after| {
        let mut plane = sea(Scenario::Descida);
        let mut command = auto(&plane);
        for _ in 0..*after {
            plane.advance(command).unwrap();
        }
        let from = plane.frame().height;
        command.failure = true;
        let mut last = plane.frame();
        for _ in 0..3_000 {
            last = plane.advance(command).unwrap();
        }
        println!(
            "{after}: de {from} mm, {:?} {:?} toque {:?} velocidade {:?}",
            last.phase, last.cause, last.touch, last.velocity
        );
        last.phase == Phase::Landed
    });
    assert!(results.iter().all(|good| *good), "{results:?}");
}

#[test]
fn assisted_flight_takes_off_turns_and_alights() {
    let mut plane = sea(Scenario::Livre);
    let mut command = Command {
        mode: Mode::Assist,
        lift: 1000,
        ..auto(&plane)
    };
    let mut up = false;
    for _ in 0..700 {
        command.lean = [0, if up { -600 } else { 0 }];
        let frame = plane.advance(command).unwrap();
        up |= frame.height > 3_000;
        assert_ne!(frame.phase, Phase::Lost, "{frame:?}");
    }
    assert!(up);
    // Curva apertada: a asa inclina-se e o rumo roda sem perder o avião.
    (command.lean, command.lift) = ([1000, 0], 0);
    let before = plane.velocity;
    for _ in 0..200 {
        assert_ne!(plane.advance(command).unwrap().phase, Phase::Lost);
    }
    let turned = before.unit().dot(plane.velocity.unit());
    assert!(turned < 0.3, "{turned}");
    // Passar a autónomo sem destino leva-o à água.
    let command = auto(&plane);
    let (last, line) = trip(&mut plane, command, 6_000);
    println!("{line}");
    assert_eq!(last.phase, Phase::Landed);
}

/// Leva o avião, em autónomo, até à corrida de descolagem com pelo menos `pace` mm/s.
fn rolling(pace: i64, wind: bool) -> (Seaplane, Command) {
    let mut plane = sea(Scenario::Livre);
    let mut command = Command {
        wind,
        ..auto(&plane)
    };
    command.goal = plane.terrain.sea_gates[2];
    for _ in 0..4_000 {
        let frame = plane.advance(command).unwrap();
        if frame.phase == Phase::Ascent
            && f64::hypot(frame.velocity[0] as f64, frame.velocity[1] as f64) as i64 >= pace
        {
            return (plane, command);
        }
    }
    panic!("não chegou à corrida");
}

#[test]
fn a_new_destination_during_the_run_does_not_abort_the_takeoff() {
    let grid: Vec<_> = [6_000, 14_000, 22_000, 28_000]
        .into_iter()
        .flat_map(|pace| [0, 1, 3, 4].map(|gate| (pace, gate)))
        .collect();
    let results = parallel(&grid, |(pace, gate)| {
        let (mut plane, mut command) = rolling(*pace, true);
        command.goal = plane.terrain.sea_gates[*gate];
        let first = plane.advance(command).unwrap();
        let mut kept = true;
        while plane.frame().height < 5_000 && kept {
            let frame = plane.advance(command).unwrap();
            kept = matches!(frame.phase, Phase::Ascent | Phase::Transit);
        }
        let (last, line) = trip(&mut plane, command, 6_000);
        println!("{pace} mm/s, porta {gate}: {:?}, {line}", first.verdict);
        kept && last.phase == Phase::Landed
    });
    assert!(results.iter().all(|good| *good), "{results:?}");
}

#[test]
fn an_engine_failure_or_a_stop_during_the_run_ends_on_the_water() {
    let grid: Vec<_> = [6_000, 14_000, 22_000, 28_000]
        .into_iter()
        .flat_map(|pace| [(pace, true), (pace, false)])
        .collect();
    let results = parallel(&grid, |(pace, failure)| {
        let (mut plane, mut command) = rolling(*pace, true);
        let heading = plane.velocity.flat().unit();
        (command.failure, command.stop) = (*failure, !*failure);
        let mut straight = true;
        let mut last = plane.advance(command).unwrap();
        command.stop = false;
        for _ in 0..3_000 {
            last = plane.advance(command).unwrap();
            // Enquanto corre depressa na água, não vira para o rumo da amaragem.
            if last.phase == Phase::Taxi && plane.velocity.length() > 10.0 {
                straight &= *pace > 20_000 || plane.velocity.unit().dot(heading) > 0.95;
            }
        }
        println!(
            "{pace} mm/s, avaria {failure}: {:?} {:?} {:?}",
            last.phase, last.cause, last.place
        );
        straight && !matches!(last.phase, Phase::Lost | Phase::Tipped)
    });
    assert!(results.iter().all(|good| *good), "{results:?}");
}

#[test]
fn a_dive_into_the_sea_is_a_loss_the_scene_can_show() {
    let mut plane = sea(Scenario::Descida);
    let mut command = auto(&plane);
    (command.mode, command.lean, command.lift) = (Mode::Manual, [0, 1000], 1000);
    let mut deepest = 0;
    for _ in 0..1_200 {
        let frame = plane.advance(command).unwrap();
        deepest = deepest.max(*frame.stroke.iter().max().unwrap());
        // Limites de m28_flight_timeline.gd.
        assert!(
            frame.stroke.iter().all(|s| (0..=3_000).contains(s)),
            "{frame:?}"
        );
        assert!((0..=400_000).contains(&frame.struck), "{frame:?}");
        assert!(frame.spin.iter().all(|s| s.abs() <= 60_000), "{frame:?}");
    }
    assert_eq!(plane.frame().phase, Phase::Lost);
    assert!(deepest > 1_500, "{deepest}");
}

/// Regressão: a altura de planeio era medida acima do solo, e sobre uma ilha nenhum percurso servia.
#[test]
fn an_engine_failure_over_an_island_still_reaches_the_water() {
    // Os percursos evitam terra, por isso o avião é posto sobre ela, a 170 m do solo.
    let open = sea(Scenario::Descida);
    let grid: Vec<V> = (-8..=8)
        .flat_map(|j| (-8..=8).map(move |i| (f64::from(i) * 80.0, f64::from(j) * 80.0)))
        .filter_map(|(x, y)| {
            let ground = open.terrain.height((x * 1e6) as i64, (y * 1e6) as i64) as f64 / 1e6;
            (ground > 25.0).then_some(V(x, y, ground + 170.0))
        })
        .collect();
    let results = parallel(&grid, |at| {
        let mut plane = sea(Scenario::Descida);
        plane.place = *at;
        let command = Command {
            failure: true,
            ..auto(&plane)
        };
        let mut last = plane.frame();
        for _ in 0..3_000 {
            last = plane.advance(command).unwrap();
        }
        println!(
            "ilha {at:?}: {:?} {:?} {:?}",
            last.phase, last.cause, last.place
        );
        last.phase == Phase::Landed
    });
    assert!(results.len() > 10, "{}", results.len());
    assert!(results.iter().all(|good| *good), "{results:?}");
}

/// Regressão: perto do limite da área, procurar água transbordava e parava o motor.
#[test]
fn an_engine_failure_at_the_edge_of_the_area_finds_water() {
    let edge = sea(Scenario::Descida).terrain.limit as f64 / 1e6;
    let grid: Vec<V> = [-1.0, 0.0, 1.0]
        .into_iter()
        .flat_map(|x| [-1.0, 0.0, 1.0].map(|y| V(x, y, 0.0)))
        .filter(|side| side.flat().length() > 0.5)
        .flat_map(|side| [40.0, -200.0].map(|inside| side * (edge - inside) + V(0.0, 0.0, 180.0)))
        .collect();
    let results = parallel(&grid, |at| {
        let mut plane = sea(Scenario::Descida);
        // Afasta-se do centro.
        (plane.place, plane.velocity) = (*at, at.flat().unit() * 38.0);
        plane.attitude = super::plane::facing(at.flat().unit());
        let command = Command {
            failure: true,
            ..auto(&plane)
        };
        let mut last = plane.frame();
        for _ in 0..3_000 {
            last = plane.advance(command).unwrap();
        }
        println!(
            "limite {at:?}: {:?} {:?} {:?}",
            last.phase, last.cause, last.place
        );
        last.phase == Phase::Landed && last.place.iter().all(|v| v.abs() < 1_500_000)
    });
    assert!(results.iter().all(|good| *good), "{results:?}");
}

/// Regressão: uma paragem pedida no ar, logo após a descolagem ou sobre uma ilha, experimentava um só sítio
/// e descia em frente; depois de amarar podia seguir para o destino cancelado.
#[test]
fn a_stop_in_the_air_ends_moored_near_where_it_was_asked() {
    let open = sea(Scenario::Descida);
    let climbing = [2_000, 5_000, 12_000, 25_000, 60_000]
        .into_iter()
        .flat_map(|height| [(None, height, false), (None, height, true)]);
    let over = (-4..=4)
        .flat_map(|j| (-4..=4).map(move |i| (f64::from(i) * 160.0, f64::from(j) * 160.0)))
        .filter_map(|(x, y)| {
            let ground = open.terrain.height((x * 1e6) as i64, (y * 1e6) as i64) as f64 / 1e6;
            (ground > 25.0).then_some((Some(V(x, y, ground + 90.0)), 0, false))
        });
    let grid: Vec<(Option<V>, i64, bool)> = climbing.chain(over).collect();
    let results = parallel(&grid, |(at, height, held)| {
        let (mut plane, mut command) = if let Some(at) = at {
            let mut plane = sea(Scenario::Descida);
            plane.place = *at;
            let command = auto(&plane);
            (plane, command)
        } else {
            let (mut plane, command) = rolling(28_000, true);
            while plane.frame().height < *height {
                plane.advance(command).unwrap();
            }
            (plane, command)
        };
        let from = plane.place;
        command.stop = true;
        plane.advance(command).unwrap();
        command.stop = *held;
        let (last, line) = trip(&mut plane, command, 8_000);
        let gap = (plane.place - from).flat().length();
        println!("{at:?} {height} mm, mantida {held}: a {gap:.0} m, {line}");
        last.phase == Phase::Landed && !last.pending && gap < 1_600.0
    });
    assert!(results.len() > 12, "{}", results.len());
    assert!(results.iter().all(|good| *good), "{results:?}");
}

/// Regressão: com o depósito vazio a meio do voo, o avião continuava num percurso planeado com motor.
#[test]
fn an_empty_tank_in_the_air_still_ends_on_the_water() {
    let grid: Vec<u32> = (0..12).map(|k| 40 + k * 60).collect();
    let results = parallel(&grid, |when| {
        let mut plane = sea(Scenario::Descida);
        let command = auto(&plane);
        for _ in 0..*when {
            plane.advance(command).unwrap();
        }
        let wanted = plane.frame().site;
        plane.fuel = 0.0;
        // Amara, reabastece e acaba a viagem no destino pedido, não no sítio do desvio.
        let (last, line) = trip(&mut plane, command, 24_000);
        let gap = f64::hypot(
            (last.place[0] - wanted[0]) as f64,
            (last.place[1] - wanted[1]) as f64,
        ) / 1e3;
        println!("vazio ao passo {when}: a {gap:.0} m do destino, {line}");
        // Sair da rota na água e pedir outra não pode repetir-se sem fim.
        let again = line.matches("Taxi, Landed").count();
        last.phase == Phase::Landed && last.verdict != Verdict::Crowded && gap < 12.0 && again < 5
    });
    assert!(results.iter().all(|good| *good), "{results:?}");
}

/// Regressão: um destino fora do alcance de quem plana ficava recusado, e depois de reabastecer o avião
/// ia para o anterior.
#[test]
fn a_destination_asked_for_while_gliding_waits_for_the_fuel() {
    let mut plane = sea(Scenario::Descida);
    let mut command = auto(&plane);
    plane.advance(command).unwrap();
    plane.fuel = 0.0;
    plane.advance(command).unwrap();
    command.goal = [-600_000, -600_000];
    let asked = plane.advance(command).unwrap();
    assert!(
        asked.pending && asked.verdict != Verdict::Crowded,
        "{asked:?}"
    );
    let (last, line) = trip(&mut plane, command, 24_000);
    let gap = f64::hypot(
        last.place[0] as f64 - f64::from(command.goal[0]),
        last.place[1] as f64 - f64::from(command.goal[1]),
    ) / 1e3;
    println!("a {gap:.0} m do pedido, {line}");
    assert!(last.phase == Phase::Landed && !last.pending && gap < 12.0);
}

/// Regressão: pedir o sítio onde já está deixava o avião a navegar para a descolagem anterior.
#[test]
fn asking_for_its_own_place_ends_the_trip() {
    let mut plane = sea(Scenario::Descida);
    let mut command = auto(&plane);
    for _ in 0..580 {
        plane.advance(command).unwrap();
    }
    // Amara longe e, já com combustível, navega até à corrida de descolagem.
    plane.fuel = 0.0;
    let (mut moored, mut taxi) = (false, 0);
    while taxi < 60 {
        let frame = plane.advance(command).unwrap();
        assert!(frame.tick < 6_000, "{frame:?}");
        moored |= frame.phase == Phase::Landed;
        taxi += u32::from(moored && frame.phase == Phase::Taxi);
    }
    let here = plane.place;
    command.goal = [(here.0 * 1e3) as i32, (here.1 * 1e3) as i32];
    for _ in 0..1_200 {
        plane.advance(command).unwrap();
    }
    let last = plane.frame();
    let gap = (plane.place - here).flat().length();
    assert!(
        last.phase == Phase::Landed && !last.pending && gap < 20.0,
        "{gap} {last:?}"
    );
}

/// Regressão: uma avaria a navegar deixava a viagem à espera, e no ar acabava-a.
#[test]
fn an_engine_failure_while_taxiing_ends_the_trip() {
    let mut plane = sea(Scenario::Descida);
    let mut command = auto(&plane);
    for _ in 0..580 {
        plane.advance(command).unwrap();
    }
    plane.fuel = 0.0;
    let (mut moored, mut taxi) = (false, 0);
    while taxi < 60 {
        let frame = plane.advance(command).unwrap();
        assert!(frame.tick < 6_000, "{frame:?}");
        moored |= frame.phase == Phase::Landed;
        taxi += u32::from(moored && frame.phase == Phase::Taxi);
    }
    command.failure = true;
    assert!(!plane.advance(command).unwrap().pending);
    command.failure = false;
    let here = plane.place;
    for _ in 0..1_200 {
        plane.advance(command).unwrap();
    }
    let gap = (plane.place - here).flat().length();
    assert!(plane.frame().phase == Phase::Landed && gap < 30.0, "{gap}");
}

/// Hidroavião a navegar para a descolagem, com uma viagem por acabar.
fn taxiing_to_take_off() -> (Seaplane, Command) {
    let mut plane = sea(Scenario::Descida);
    let command = auto(&plane);
    for _ in 0..580 {
        plane.advance(command).unwrap();
    }
    plane.fuel = 0.0;
    let (mut moored, mut taxi) = (false, 0);
    while taxi < 60 {
        let frame = plane.advance(command).unwrap();
        assert!(frame.tick < 6_000, "{frame:?}");
        moored |= frame.phase == Phase::Landed;
        taxi += u32::from(moored && frame.phase == Phase::Taxi);
    }
    (plane, command)
}

/// Regressão: um destino pedido com o motor avariado perdia-se ao voltar a autónomo.
#[test]
fn a_destination_asked_for_after_a_failure_waits_for_the_repair() {
    // O destino chega depois da avaria, no mesmo passo dela, ou com o regresso a autónomo.
    for case in 0..3 {
        let (mut plane, mut command) = taxiing_to_take_off();
        let goal = [-600_000, -600_000];
        command.failure = true;
        if case == 1 {
            command.goal = goal;
        }
        let failed = plane.advance(command).unwrap();
        assert_eq!(failed.pending, case == 1, "{case} {failed:?}");
        if case == 0 {
            command.goal = goal;
            plane.advance(command).unwrap();
        }
        command.mode = Mode::Assist;
        plane.advance(command).unwrap();
        command.mode = Mode::Auto;
        command.goal = goal;
        let back = plane.advance(command).unwrap();
        assert!(back.pending, "{case} {back:?}");
        command.failure = false;
        let (last, line) = trip(&mut plane, command, 24_000);
        let gap = f64::hypot(
            last.place[0] as f64 - f64::from(goal[0]),
            last.place[1] as f64 - f64::from(goal[1]),
        ) / 1e3;
        assert!(
            last.phase == Phase::Landed && !last.pending && gap < 12.0,
            "{case}: a {gap:.0} m, {line}"
        );
    }
}

/// Regressão: uma avaria reparada durante o comando assistido deixava a viagem antiga à espera.
#[test]
fn a_failure_under_assistance_also_ends_the_trip() {
    let (mut plane, mut command) = taxiing_to_take_off();
    command.mode = Mode::Assist;
    plane.advance(command).unwrap();
    for failure in [true, false] {
        command.failure = failure;
        plane.advance(command).unwrap();
    }
    command.mode = Mode::Auto;
    assert!(!plane.advance(command).unwrap().pending);
}

/// Regressão: depois de comandar à mão na água, ainda depressa, o avião retomava o percurso antigo.
#[test]
fn a_fast_takeover_on_the_water_drops_the_old_route() {
    let mut plane = sea(Scenario::Descida);
    let mut command = auto(&plane);
    while plane.fast_afloat() != (true, true) {
        let frame = plane.advance(command).unwrap();
        assert!(frame.tick < 6_000, "{frame:?}");
    }
    command.mode = Mode::Assist;
    plane.advance(command).unwrap();
    assert!(plane.fast_afloat().0);
    command.mode = Mode::Auto;
    plane.advance(command).unwrap();
    assert_eq!(plane.fast_afloat(), (true, false));
}

/// Regressão: Stop com o motor parado e já na reta final largava a aproximação.
#[test]
fn stop_on_a_low_final_without_an_engine_keeps_the_approach() {
    let mut plane = sea(Scenario::Descida);
    let mut command = auto(&plane);
    command.failure = true;
    let mut stopped = false;
    for _ in 0..4_000 {
        let frame = plane.advance(command).unwrap();
        command.stop = !stopped && frame.phase == Phase::Final && frame.height < 25_000;
        stopped |= command.stop;
        assert!(
            !matches!(frame.phase, Phase::Lost | Phase::Tipped),
            "{frame:?}"
        );
        let kept = matches!(frame.phase, Phase::Final | Phase::Taxi | Phase::Landed);
        assert!(!stopped || kept, "{frame:?}");
        if frame.phase == Phase::Landed {
            break;
        }
    }
    assert!(stopped && plane.frame().phase == Phase::Landed);
}

/// Hidroavião a 90 e a 170 m do chão, com o motor avariado ou com Stop, de uma grelha de partidas.
/// As perdas sem motor são um limite conhecido, descrito em `docs/m31.md`, e só podem diminuir.
#[test]
#[ignore = "demorado: varre centenas de partidas do hidroavião"]
fn sweep_of_seaplane_starts() {
    let open = sea(Scenario::Descida);
    let way = open.velocity.flat().unit();
    let ground =
        |x: f64, y: f64| open.terrain.height((x * 1e6) as i64, (y * 1e6) as i64) as f64 / 1e6;
    let grid: Vec<(V, bool)> = (-9..=9)
        .flat_map(|j| (-9..=9).map(move |i| (f64::from(i) * 95.0, f64::from(j) * 95.0)))
        .flat_map(|(x, y)| {
            let base = ground(x, y).max(0.0);
            [90.0, 170.0]
                .into_iter()
                .flat_map(move |h| [true, false].map(|failed| (V(x, y, base + h), failed)))
        })
        .filter(|(at, _)| {
            // Só partidas de onde se podia estar a voar: nada mais alto nos 600 m em frente.
            (1..=60).all(|k| {
                let p = *at + way * (f64::from(k) * 10.0);
                ground(p.0, p.1) < at.2 - 40.0
            })
        })
        .collect();
    // `VV31_PART=i/n` corre só uma parte, para dividir o ensaio por processos.
    let (part, parts) = std::env::var("VV31_PART")
        .ok()
        .and_then(|v| {
            v.split_once('/')
                .map(|(i, n)| (i.parse().unwrap(), n.parse().unwrap()))
        })
        .unwrap_or((0, 1));
    let grid: Vec<_> = grid.into_iter().skip(part).step_by(parts).collect();
    let lost = parallel(&grid, |&(at, failed)| {
        let mut plane = sea(Scenario::Descida);
        plane.place = at;
        let mut command = auto(&plane);
        (command.failure, command.stop) = (failed, !failed);
        for _ in 0..12_000 {
            let phase = plane.advance(command).unwrap().phase;
            command.stop = false;
            if matches!(phase, Phase::Lost | Phase::Tipped) {
                println!("perdido: motor avariado {failed}, partida {at:?}");
                return true;
            }
            if phase == Phase::Landed {
                return false;
            }
        }
        panic!("nem amarou nem se perdeu: motor avariado {failed}, partida {at:?}");
    });
    let count = |failed| {
        let part = grid.iter().zip(&lost).filter(|((_, f), _)| *f == failed);
        (
            part.clone().filter(|(_, lost)| **lost).count(),
            part.count(),
        )
    };
    println!(
        "sem motor: {:?}; Stop com motor: {:?}",
        count(true),
        count(false)
    );
    assert_eq!(count(false).0, 0);
    assert!(count(true).0 <= 8);
}
