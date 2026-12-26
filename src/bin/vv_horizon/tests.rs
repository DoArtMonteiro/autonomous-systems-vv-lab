//! Testes dos modelos recreativos do M28. Não iniciam sessões nem gravam trajetórias.
use super::flight::{Cause, Command, Craft, Flight, Foot, Frame, Phase, Scenario, Verdict};
use super::session::{self, Mode, Session};
use super::vector::{Q, V};
use super::{WORLDS, world};

const CRAFTS: [Craft; 11] = [
    Craft::Foguetao,
    Craft::Saltador,
    Craft::Modulo,
    Craft::Lm,
    Craft::Ingenuity,
    Craft::Octo,
    Craft::Quad,
    Craft::Garca,
    Craft::Dirigivel,
    Craft::Gannet,
    Craft::Libelinha,
];

fn auto(flight: &Flight, exact: bool) -> Command {
    Command {
        mode: Mode::Auto,
        lean: [0, 0],
        lift: 0,
        turn: 0,
        legs: false,
        goal: flight.frame().goal,
        exact,
        failure: false,
        wind: false,
        stop: false,
    }
}

fn fly(flight: &mut Flight, command: Command, ticks: u32) -> Frame {
    let mut last = flight.frame();
    for _ in 0..ticks {
        last = flight.advance(command).unwrap();
    }
    last
}

/// Voa até haver um resultado estável ou acabar o tempo.
fn finish(flight: &mut Flight, command: Command, ticks: u32) -> Frame {
    let mut last = flight.frame();
    for tick in 0..ticks {
        last = flight.advance(command).unwrap();
        let over = matches!(last.phase, Phase::Landed | Phase::Tipped | Phase::Lost);
        if tick > 40 && over {
            break;
        }
    }
    last
}

fn report(name: &str, craft: Craft, f: &Frame) -> String {
    format!(
        "{name} {craft:?}: {:?} {:?} t {:.0} s, toque {:?} mm/s, declive {} margem {} curso {:?} comb. {} a {:.1} m",
        f.phase,
        f.cause,
        f64::from(f.tick) * 0.05,
        f.touch,
        f.slope,
        f.margin,
        f.stroke,
        f.fuel,
        V(
            (f.place[0] - f.site[0]) as f64,
            (f.place[1] - f.site[1]) as f64,
            0.0
        )
        .length()
            / 1e3
    )
}

#[test]
fn autopilot_lands_every_craft_in_every_world() {
    let mut failures = Vec::new();
    for (name, data) in WORLDS {
        for craft in CRAFTS {
            for scenario in [Scenario::Descida, Scenario::Salto] {
                // O dirigível não se oferece numa descida de 230 m.
                if craft == Craft::Dirigivel && scenario == Scenario::Descida {
                    continue;
                }
                // O catálogo diz onde os rotores não voam, e outro teste compara-o com o motor.
                let Ok(mut flight) = Flight::open(data, craft, scenario) else {
                    continue;
                };
                let command = auto(&flight, false);
                let end = finish(&mut flight, command, 6000);
                let line = report(name, craft, &end);
                println!("{scenario:?} {line}");
                let gap = (end.place[0] - end.site[0]).abs() + (end.place[1] - end.site[1]).abs();
                let gentle = end.touch[0] < 2_500 && end.cause != Cause::Hard;
                if end.phase != Phase::Landed || gap > 4_000 || !gentle {
                    failures.push(line);
                }
            }
        }
    }
    assert!(failures.is_empty(), "{failures:#?}");
}

#[test]
fn landing_on_a_slope_leans_with_the_ground_and_never_stands_unsupported() {
    for (name, data) in WORLDS {
        for craft in CRAFTS {
            // O dirigível não se oferece nas encostas.
            if craft == Craft::Dirigivel {
                continue;
            }
            let Ok(mut flight) = Flight::open(data, craft, Scenario::Encosta) else {
                continue;
            };
            let command = auto(&flight, true);
            let end = finish(&mut flight, command, 4000);
            println!("{}", report(name, craft, &end));
            assert_eq!(end.phase, Phase::Landed, "{name} {craft:?}: {end:?}");
            // Pousado, o eixo segue o plano dos apoios e há pelo menos três pés no solo.
            let stands = |f: &&Foot| matches!(f, Foot::Ground | Foot::Slide);
            let feet = end.feet.iter().filter(stands).count();
            assert!(feet >= 3 && end.margin > 0, "{name} {craft:?}: {end:?}");
            let up = flight.attitude.turn(V(0.0, 0.0, 1.0));
            let lean = up.flat().length() / up.2;
            // Em solo irregular aceite pelo piloto, um pé levantado afasta o eixo da média dos quatro.
            assert!(
                (lean - end.slope as f64 / 1e3).abs() < 0.14,
                "{name} {craft:?}: inclinação {lean:.3}, declive {}",
                end.slope
            );
        }
    }
}

#[test]
fn a_vehicle_past_its_margin_falls_and_comes_to_rest() {
    let mut flight = Flight::open(world("sal").unwrap(), Craft::Foguetao, Scenario::Salto).unwrap();
    let command = Command {
        mode: Mode::Manual,
        legs: true,
        ..auto(&flight, false)
    };
    let rest = fly(&mut flight, command, 200);
    assert_eq!(rest.phase, Phase::Landed);
    assert!(rest.margin > 200, "{rest:?}");
    // 30 graus excedem a margem deste veículo, de cerca de 22.
    flight.attitude = Q::UPRIGHT.spin(V(0.0, 1.0, 0.0), 0.54);
    let end = fly(&mut flight, command, 600);
    assert!(matches!(end.phase, Phase::Tipped | Phase::Lost), "{end:?}");
    assert!(flight.velocity.length() < 0.3, "{:?}", flight.velocity);
    assert!(flight.place.2 < 15.0);
}

#[test]
fn hard_touchdown_breaks_the_legs() {
    let mut flight = Flight::open(world("sal").unwrap(), Craft::Modulo, Scenario::Encosta).unwrap();
    let command = Command {
        mode: Mode::Manual,
        legs: true,
        ..auto(&flight, true)
    };
    let end = fly(&mut flight, command, 500);
    assert!(end.feet.contains(&Foot::Broken), "{end:?}");
    assert!(matches!(end.phase, Phase::Tipped | Phase::Lost), "{end:?}");
}

#[test]
fn a_parked_vehicle_does_not_creep_or_gain_energy() {
    for craft in CRAFTS {
        let home = match craft {
            Craft::Octo => "tita",
            Craft::Quad | Craft::Garca | Craft::Dirigivel | Craft::Libelinha => "costa",
            _ => "sal",
        };
        let mut flight = Flight::open(world(home).unwrap(), craft, Scenario::Salto).unwrap();
        let command = Command {
            mode: Mode::Assist,
            legs: true,
            ..auto(&flight, false)
        };
        let before = fly(&mut flight, command, 200);
        let after = fly(&mut flight, command, 1000);
        for axis in 0..3 {
            assert!(
                (before.place[axis] - after.place[axis]).abs() <= 3,
                "{craft:?} {before:?} {after:?}"
            );
        }
        assert_eq!(after.fuel, 1000);
    }
}

/// Regressão de uma sessão na Lua: o destino exato numa encosta de 34 graus derrubou o saltador.
#[test]
fn an_exact_goal_on_a_cliff_moves_to_ground_that_holds_the_vehicle() {
    let mut flight =
        Flight::open(world("lua").unwrap(), Craft::Saltador, Scenario::Encosta).unwrap();
    let steep = Command {
        goal: [80_769, 99_809],
        ..auto(&flight, true)
    };
    let end = finish(&mut flight, steep, 6000);
    println!("{}", report("lua", Craft::Saltador, &end));
    assert_eq!(end.phase, Phase::Landed, "{end:?}");
    assert!(end.slope < 340 && end.site != [80_769, 99_809], "{end:?}");
}

/// Regressão da mesma sessão: depois do contacto, o saltador balançou 18 s sobre as pernas.
#[test]
fn a_vehicle_stops_rocking_soon_after_touchdown_on_the_moon() {
    let mut flight =
        Flight::open(world("lua").unwrap(), Craft::Saltador, Scenario::Encosta).unwrap();
    let command = Command {
        goal: [148_533, 103_718],
        ..auto(&flight, true)
    };
    let mut contact = None;
    for _ in 0..6000 {
        let frame = flight.advance(command).unwrap();
        if contact.is_none() && frame.feet.contains(&Foot::Ground) {
            contact = Some(frame.tick);
        }
        if frame.phase == Phase::Landed {
            let rocking = frame.tick - contact.unwrap();
            println!("{rocking} passos até ficar imóvel");
            assert!(rocking < 200, "{rocking}");
            return;
        }
    }
    panic!("não pousou");
}

#[test]
fn a_grounded_vehicle_refuels_for_the_next_hop() {
    let mut flight =
        Flight::open(world("sal").unwrap(), Craft::Ingenuity, Scenario::Salto).unwrap();
    let command = auto(&flight, false);
    let landed = finish(&mut flight, command, 6000);
    assert_eq!(landed.phase, Phase::Landed, "{landed:?}");
    assert!(landed.fuel < 1000);
    assert_eq!(fly(&mut flight, command, 400).fuel, 1000);
}

#[test]
fn equal_commands_give_equal_flights() {
    let run = || {
        let mut flight =
            Flight::open(world("vulcao").unwrap(), Craft::Saltador, Scenario::Descida).unwrap();
        let base = auto(&flight, false);
        (0..500)
            .map(|i| {
                flight
                    .advance(Command {
                        wind: i > 100,
                        failure: i > 300,
                        ..base
                    })
                    .unwrap()
            })
            .collect::<Vec<_>>()
    };
    assert_eq!(run(), run());
}

#[test]
fn a_new_goal_starts_another_hop_and_assist_hovers() {
    let mut flight =
        Flight::open(world("colinas").unwrap(), Craft::Saltador, Scenario::Salto).unwrap();
    let command = auto(&flight, false);
    let first = finish(&mut flight, command, 6000);
    assert_eq!(first.phase, Phase::Landed, "{first:?}");
    let next = Command {
        goal: [first.goal[0] - 60_000, first.goal[1] - 20_000],
        ..command
    };
    fly(&mut flight, next, 100);
    let second = finish(&mut flight, next, 6000);
    assert_eq!(second.phase, Phase::Landed, "{second:?}");
    assert!((second.place[0] - second.site[0]).abs() < 4_000);
    let lift = Command {
        mode: Mode::Assist,
        lift: 1000,
        ..next
    };
    fly(&mut flight, lift, 100);
    let hover = fly(&mut flight, Command { lift: 0, ..lift }, 200);
    assert!(hover.height > 10_000, "{hover:?}");
    assert!(hover.velocity.iter().all(|v| v.abs() < 400), "{hover:?}");
}

#[test]
fn refuses_unknown_fields_and_out_of_range_flight_commands() {
    let mut flight = Flight::open(world("lua").unwrap(), Craft::Modulo, Scenario::Descida).unwrap();
    let base = auto(&flight, false);
    for bad in [
        Command {
            lean: [1001, 0],
            ..base
        },
        Command {
            lift: i32::MIN,
            ..base
        },
        Command {
            goal: [200_000, 0],
            ..base
        },
    ] {
        assert!(flight.advance(bad).is_err());
    }
    assert!(serde_json::from_str::<super::Setup>(r#"{"world":"lua","seed":1}"#).is_err());
    assert!(world("marte").is_none());
}

fn drive(name: &str, goal: Option<[i32; 2]>, ticks: u32) -> (session::Frame, u32) {
    let mut session = Session::open(world(name).unwrap(), true).unwrap();
    let goal = goal.unwrap_or(session.frame().goal);
    let command = session::Command {
        mode: Mode::Auto,
        steer: 0,
        throttle: 0,
        goal,
        traction_loss: false,
    };
    for tick in 0..ticks {
        let frame = session.advance(command).unwrap();
        if frame.phase == super::guidance::Phase::Arrived {
            return (frame, tick);
        }
    }
    (session.frame(), ticks)
}

#[test]
fn rover_reaches_the_goal_of_every_world_on_a_planned_route() {
    let results: Vec<_> = parallel(WORLDS, |(name, _)| {
        (*name, drive(name, None, session::MAX_TICKS))
    });
    for (name, (frame, ticks)) in &results {
        println!(
            "{name}: {:?} em {} s, {} tentativas",
            frame.phase,
            ticks / 10,
            frame.attempts
        );
    }
    for (name, (frame, _)) in results {
        assert_eq!(
            frame.phase,
            super::guidance::Phase::Arrived,
            "{name} {frame:?}"
        );
        assert!(!frame.unreachable, "{name}");
    }
}

#[test]
fn rover_reaches_most_goals_across_the_worlds() {
    let grid: Vec<_> = WORLDS
        .iter()
        .skip(1)
        .flat_map(|(name, _)| {
            [[-110, 60], [100, -90], [-30, 130], [140, 20], [-140, -30]]
                .map(|[x, y]: [i32; 2]| (*name, [x * 1000, y * 1000]))
        })
        .collect();
    let results: Vec<_> = parallel(&grid, |(name, goal)| {
        drive(name, Some(*goal), session::MAX_TICKS)
    });
    let mut missed = 0;
    for ((name, goal), (frame, ticks)) in grid.iter().zip(&results) {
        println!(
            "{name} {goal:?}: {:?} {} s, sem acesso {}, em ({}, {}), {} tentativas",
            frame.phase,
            ticks / 10,
            frame.unreachable,
            frame.x_mm,
            frame.y_mm,
            frame.attempts
        );
        missed += usize::from(frame.phase != super::guidance::Phase::Arrived);
    }
    assert!(missed <= 2, "{missed} percursos sem chegada");
}

// Missões: destinos sucessivos, mudanças de destino, recusas e passagens entre modos.

/// Voa até pousar no destino aceite, ou até o veículo ficar fora de serviço.
fn arrive(flight: &mut Flight, command: Command, ticks: u32) -> Frame {
    let mut last = flight.frame();
    for _ in 0..ticks {
        last = flight.advance(command).unwrap();
        let ended = matches!(last.phase, Phase::Tipped | Phase::Lost);
        if ended || (!last.pending && last.phase == Phase::Landed) {
            break;
        }
    }
    last
}

/// Pedido como o da cena no voo livre e no reconhecimento, que pedem o ponto indicado.
fn to(flight: &Flight, goal: [i32; 2]) -> Command {
    Command {
        goal,
        ..auto(flight, true)
    }
}

/// Distância horizontal em metros entre o veículo e um ponto em milímetros.
fn away(f: &Frame, point: [i64; 2]) -> f64 {
    let gap = [0, 1].map(|i| (f.place[i] - point[i]) as f64 / 1e3);
    V(gap[0], gap[1], 0.0).length()
}

fn landed_on_site(f: &Frame, label: &str) {
    assert_eq!(f.phase, Phase::Landed, "{label}: {f:?}");
    assert!(!f.pending && f.need == 0, "{label}: {f:?}");
    assert!(away(f, f.site) < 4.0, "{label}: {f:?}");
    assert!(
        f.touch[0] < 2_500 && f.cause != Cause::Hard,
        "{label}: {f:?}"
    );
}

/// Destino predefinido do mundo e um segundo, a 63 m dele.
fn pair(data: &'static [u8], craft: Craft) -> [[i32; 2]; 2] {
    let first = Flight::open(data, craft, Scenario::Salto)
        .unwrap()
        .frame()
        .goal;
    [first, [first[0] - 60_000, first[1] - 20_000]]
}

fn compatible() -> Vec<(&'static str, &'static [u8], Craft)> {
    WORLDS
        .iter()
        .flat_map(|(name, data)| CRAFTS.map(|craft| (*name, *data, craft)))
        .filter(|(_, data, craft)| Flight::open(data, *craft, Scenario::Livre).is_ok())
        .collect()
}

/// Vagas partilhadas por todos os testes: cada trabalho guarda um terreno inteiro em memória.
// Os ensaios de `permit` metem o processo inteiro num limite de 256 MB, e cada avião ocupa uns
// 16 MB de terreno: com mais lugares a sequência completa passa o limite.
static SLOTS: (std::sync::Mutex<usize>, std::sync::Condvar) =
    (std::sync::Mutex::new(4), std::sync::Condvar::new());

struct Slot;

impl Slot {
    fn take() -> Self {
        let mut free = SLOTS.0.lock().unwrap();
        while *free == 0 {
            free = SLOTS.1.wait(free).unwrap();
        }
        *free -= 1;
        Slot
    }
}

impl Drop for Slot {
    fn drop(&mut self) {
        *SLOTS.0.lock().unwrap() += 1;
        SLOTS.1.notify_one();
    }
}

pub fn parallel<T: Sync, R: Send>(items: &[T], work: impl Fn(&T) -> R + Sync) -> Vec<R> {
    let work = &work;
    std::thread::scope(|scope| {
        let jobs: Vec<_> = items
            .iter()
            .map(|item| {
                scope.spawn(move || {
                    let _slot = Slot::take();
                    work(item)
                })
            })
            .collect();
        jobs.into_iter().map(|job| job.join().unwrap()).collect()
    })
}

fn each<T: Sync>(items: &[T], work: impl Fn(&T) + Sync) {
    parallel(items, work);
}

fn two_destinations(wind: bool) {
    let jobs = compatible();
    // O octocóptero só voa em Titã; o seu segundo mundo é o sintético, nos trajetos longos.
    assert!(CRAFTS.iter().all(|c| {
        let least = if *c == Craft::Octo { 1 } else { 2 };
        jobs.iter().filter(|j| j.2 == *c).count() >= least
    }));
    each(&jobs, |&(name, data, craft)| {
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        for (leg, goal) in pair(data, craft).into_iter().enumerate() {
            let command = Command {
                wind,
                ..to(&flight, goal)
            };
            let start = flight.advance(command).unwrap();
            let verdict = start.verdict;
            assert!(
                matches!(verdict, Verdict::Accepted | Verdict::Moved),
                "{name} {craft:?} {leg}: {start:?}"
            );
            let (begun, full, mut burnt, mut before) = (start.tick, start.need, 0, start.fuel);
            let (mut left, mut tilt) = (false, 0);
            let mut end = start;
            for _ in 0..7000 {
                end = flight.advance(command).unwrap();
                tilt = tilt.max(end.tilt);
                left |= end.feet == [Foot::Air; 4];
                burnt += (before - end.fuel).max(0);
                before = end.fuel;
                if !end.pending && end.phase == Phase::Landed
                    || matches!(end.phase, Phase::Tipped | Phase::Lost)
                {
                    break;
                }
            }
            let label = format!("{name} {craft:?} trajeto {leg} vento {wind}");
            println!(
                "{label}: {verdict:?} {:?} {:.0} s, a {:.1} m, toque {:?}, previsto {full} gasto {burnt}, naceles {tilt}",
                end.phase,
                f64::from(end.tick - begun) * 0.05,
                away(&end, end.site),
                end.touch,
            );
            assert!(left, "{label}: não levantou");
            landed_on_site(&end, &label);
            // A estimativa não fica abaixo do que se gasta nem recusa o que cabe à larga.
            assert!(
                full + 20 >= burnt,
                "{label}: previsto {full}, gasto {burnt}"
            );
            assert!(
                full <= 2 * burnt + 80,
                "{label}: previsto {full}, gasto {burnt}"
            );
        }
    });
}

#[test]
fn every_craft_flies_two_destinations_in_one_session() {
    two_destinations(false);
}

#[test]
fn every_craft_flies_two_destinations_in_the_wind() {
    two_destinations(true);
}

#[test]
fn a_new_destination_takes_over_in_ascent_transit_and_final() {
    let jobs: Vec<_> = compatible()
        .into_iter()
        .filter(|(name, ..)| ["sal", "lua", "tita", "costa"].contains(name))
        .collect();
    each(&jobs, |&(name, data, craft)| {
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        let [a, b] = pair(data, craft);
        let c = [a[0] - 20_000, a[1] - 70_000];
        let mut goal = a;
        let mut widest = 0;
        for (phase, next) in [(Phase::Ascent, b), (Phase::Transit, c), (Phase::Final, a)] {
            let command = to(&flight, goal);
            let mut seen = 0;
            let mut last = flight.frame();
            for _ in 0..7000 {
                last = flight.advance(command).unwrap();
                widest = widest.max(last.place[0].abs()).max(last.place[1].abs());
                seen += u32::from(last.phase == phase);
                if seen > 10 {
                    break;
                }
            }
            assert!(seen > 10, "{name} {craft:?} sem {phase:?}: {last:?}");
            let command = to(&flight, next);
            let changed = flight.advance(command).unwrap();
            assert!(
                changed.pending && matches!(changed.verdict, Verdict::Accepted | Verdict::Moved),
                "{name} {craft:?} em {phase:?}: {changed:?}"
            );
            goal = next;
        }
        let command = to(&flight, goal);
        let end = arrive(&mut flight, command, 7000);
        println!(
            "{name} {craft:?}: {:.0} s no total, até {} m do centro",
            f64::from(end.tick) * 0.05,
            widest / 1000
        );
        assert!(
            widest < flight.terrain.limit / 1000,
            "{name} {craft:?}: {widest}"
        );
        landed_on_site(&end, &format!("{name} {craft:?}"));
    });
}

#[test]
fn a_destination_chosen_in_manual_or_before_settling_is_flown_in_autonomous() {
    for (name, craft) in [
        ("sal", Craft::Saltador),
        ("costa", Craft::Quad),
        ("tita", Craft::Dirigivel),
    ] {
        let data = world(name).unwrap();
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        let [a, _] = pair(data, craft);
        let manual = Command {
            mode: Mode::Manual,
            ..to(&flight, a)
        };
        let waiting = fly(&mut flight, manual, 300);
        assert_eq!(waiting.phase, Phase::Landed, "{waiting:?}");
        assert!(waiting.pending && waiting.need > 0, "{waiting:?}");
        let command = to(&flight, a);
        let end = arrive(&mut flight, command, 7000);
        landed_on_site(&end, name);
    }
}

#[test]
fn an_empty_tank_waits_refuels_and_departs() {
    for (name, craft) in [
        ("lua", Craft::Modulo),
        ("costa", Craft::Garca),
        ("costa", Craft::Dirigivel),
    ] {
        let data = world(name).unwrap();
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        let [a, _] = pair(data, craft);
        let idle = auto(&flight, false);
        fly(&mut flight, idle, 40);
        flight.drain(0.02);
        let command = to(&flight, a);
        let early = fly(&mut flight, command, 20);
        assert_eq!(early.phase, Phase::Landed, "{early:?}");
        assert!(early.pending && early.need + 80 > early.fuel, "{early:?}");
        let end = arrive(&mut flight, command, 7000);
        landed_on_site(&end, name);
    }
}

#[test]
fn switching_to_autonomous_in_the_air_never_leaves_the_craft_without_a_landing() {
    let jobs: Vec<_> = compatible()
        .into_iter()
        .filter(|(name, ..)| ["sal", "tita", "costa"].contains(name))
        .collect();
    each(&jobs, |&(name, data, craft)| {
        for (mode, wanted) in [
            (Mode::Assist, false),
            (Mode::Assist, true),
            (Mode::Manual, false),
            (Mode::Manual, true),
        ] {
            let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
            // Em manual o impulso fica onde está: sobe e depois inclina-se.
            let by_hand = mode == Mode::Manual;
            let lift = Command {
                mode,
                lift: 1000,
                lean: if by_hand { [0, 0] } else { [500, 300] },
                ..auto(&flight, false)
            };
            // O dirigível amarrado demora a voltar a encher antes de subir.
            let climbing = match (by_hand, craft) {
                (false, _) => 160,
                (true, Craft::Dirigivel) => 120,
                (true, _) => 40,
            };
            let mut up = fly(&mut flight, lift, climbing);
            if by_hand {
                let lean = Command {
                    lift: 0,
                    lean: [300, 200],
                    ..lift
                };
                up = fly(&mut flight, lean, 60);
            }
            assert!(up.height > 3_000, "{name} {craft:?} {mode:?}: {up:?}");
            let goal = if wanted {
                pair(data, craft)[0]
            } else {
                up.goal
            };
            // Sem pedido, o destino e o `exact` ficam como estavam.
            let command = if wanted {
                to(&flight, goal)
            } else {
                auto(&flight, false)
            };
            let first = flight.advance(command).unwrap();
            assert_eq!(first.pending, wanted, "{name} {craft:?}: {first:?}");
            let end = arrive(&mut flight, command, 9000);
            landed_on_site(&end, &format!("{name} {craft:?} {mode:?} {wanted}"));
            // Pousado, fica pousado.
            let rest = fly(&mut flight, command, 400);
            assert_eq!(rest.phase, Phase::Landed, "{name} {craft:?}: {rest:?}");
            assert!(
                away(&rest, end.place[..2].try_into().unwrap()) < 0.1,
                "{rest:?}"
            );
        }
    });
}

#[test]
fn free_flight_stays_parked_until_a_destination_is_given() {
    each(&compatible(), |&(name, data, craft)| {
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        let start = flight.frame();
        assert!(
            !start.pending && start.verdict == Verdict::None,
            "{start:?}"
        );
        // O mesmo destino com `exact` é um pedido novo, mas não faz levantar.
        let command = auto(&flight, false);
        let still = fly(&mut flight, command, 100);
        let command = auto(&flight, true);
        let exact = fly(&mut flight, command, 300);
        for f in [&still, &exact] {
            assert_eq!(f.phase, Phase::Landed, "{name} {craft:?}: {f:?}");
            assert_eq!(f.fuel, 1000, "{name} {craft:?}: {f:?}");
            assert!(
                !f.pending && away(f, start.site) < 0.6,
                "{name} {craft:?}: {f:?}"
            );
        }
    });
}

/// Terreno sintético de 1,5 km, sem pedras nem ruído: planície, um planalto de 60 m com
/// paredes quase a pique ao meio e uma pirâmide larga e íngreme a noroeste.
fn synthetic(gravity: i64, air: i64) -> &'static [u8] {
    const SIZE: usize = 1025;
    let header = format!(
        r#"{{"size":{SIZE},"step_mm":1500,"unit_um":4000,"rings":[],"stones":0,"limit_mm":740000,
        "gravity_mm_s2":{gravity},"grip":[700,500],"rolling":[30,90],"start":[-650000,0,0],
        "goal":[650000,0],"air_g_m3":{air},"wind_mm_s":[5000,2000],
        "sites":[{{"name":"a","x":650000,"y":0}},{{"name":"b","x":0,"y":-400000}}]}}"#
    );
    let mut data = b"VVT2".to_vec();
    data.extend((header.len() as u32).to_le_bytes());
    data.extend(header.as_bytes());
    for row in 0..SIZE {
        for column in 0..SIZE {
            let [x, y] = [column, row].map(|i| (i as f64 - 512.0) * 1.5);
            let mesa = (15.0 * (60.0 - (x - 40.0).abs())).clamp(0.0, 60.0)
                * f64::from(u8::from(y.abs() < 250.0));
            let pyramid = (0.6 * (130.0 - (x + 300.0).abs().max((y - 400.0).abs()))).max(0.0);
            data.extend((((mesa + pyramid) * 250.0) as i16).to_le_bytes());
        }
    }
    data.extend(std::iter::repeat_n(0, SIZE * SIZE));
    Box::leak(data.into_boxed_slice())
}

#[test]
fn long_legs_over_a_mesa_land_gently_within_four_metres() {
    let earth = synthetic(9_810, 1_200);
    let moon = synthetic(1_620, 0);
    let mars = synthetic(3_710, 20);
    let titan = synthetic(1_352, 5_400);
    let jobs: Vec<_> = [
        ("Terra", earth),
        ("Lua", moon),
        ("Marte", mars),
        ("Titã", titan),
    ]
    .into_iter()
    .flat_map(|(name, data)| CRAFTS.map(|craft| (name, data, craft)))
    .filter(|(_, data, craft)| Flight::open(data, *craft, Scenario::Livre).is_ok())
    .collect();
    each(&jobs, |&(name, data, craft)| {
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        for goal in [[650_000, 0], [-650_000, -100_000]] {
            let command = to(&flight, goal);
            let start = flight.advance(command).unwrap();
            let label = format!("{name} {craft:?} {goal:?}");
            if start.verdict == Verdict::Far {
                // Só o que não cabe no depósito pode ser recusado.
                println!("{label}: recusado por alcance");
                assert!(!start.pending, "{label}: {start:?}");
                return;
            }
            let (begun, full) = (start.tick, start.need);
            let (mut burnt, mut before) = (0, start.fuel);
            let mut end = start;
            let (mut fastest, mut tilt) = (0_i64, 0);
            let (mut cruising, mut ahead) = (0, 0);
            for _ in 0..12_000 {
                end = flight.advance(command).unwrap();
                fastest = fastest.max(end.velocity[0].abs());
                burnt += (before - end.fuel).max(0);
                before = end.fuel;
                tilt = tilt.max(end.tilt);
                // Quad, Garça e dirigível levam a proa no sentido da deslocação.
                let drift = V(end.velocity[0] as f64, end.velocity[1] as f64, 0.0);
                let steers = matches!(craft, Craft::Quad | Craft::Garca | Craft::Dirigivel);
                if steers && drift.length() > 3_000.0 {
                    let nose = flight.attitude.turn(V(0.0, 1.0, 0.0)).flat().unit();
                    cruising += 1;
                    ahead += u32::from(nose.dot(drift.unit()) > 0.95);
                }
                assert!(!end.feet.contains(&Foot::Broken), "{label}: {end:?}");
                if !end.pending && end.phase == Phase::Landed
                    || matches!(end.phase, Phase::Tipped | Phase::Lost)
                {
                    break;
                }
            }
            assert!(
                full + 20 >= burnt,
                "{label}: previsto {full}, gasto {burnt}"
            );
            println!(
                "{label}: {:?} {:.0} s, máximo {:.0} m/s, naceles {tilt}, previsto {full} gasto {burnt}, a {:.1} m, toque {:?}",
                end.phase,
                f64::from(end.tick - begun) * 0.05,
                fastest as f64 / 1e3,
                away(&end, end.site),
                end.touch,
            );
            landed_on_site(&end, &label);
            assert!(
                ahead * 10 >= cruising * 8,
                "{label}: proa {ahead}/{cruising}"
            );
            // Na Terra, o Garça voa na asa, com as naceles para a frente.
            assert!(
                craft != Craft::Garca || name != "Terra" || tilt > 900 && fastest > 30_000,
                "{label}: {tilt} {fastest}"
            );
        }
    });
}

#[test]
fn a_destination_on_ground_too_steep_keeps_the_previous_one() {
    let data = synthetic(9_810, 1_200);
    let jobs = CRAFTS.map(|craft| Flight::open(data, craft, Scenario::Livre).ok());
    for mut flight in jobs.into_iter().flatten() {
        let craft = flight.craft;
        let parked = flight.frame();
        let steep = to(&flight, [-365_000, 400_000]);
        let refused = fly(&mut flight, steep, 200);
        assert_eq!(refused.verdict, Verdict::Steep, "{craft:?}: {refused:?}");
        assert_eq!(refused.phase, Phase::Landed, "{craft:?}: {refused:?}");
        assert!(
            !refused.pending && refused.site == parked.site,
            "{refused:?}"
        );
        // Em voo, segue para o destino aceite antes.
        let good = to(&flight, [-560_000, 40_000]);
        let flying = fly(&mut flight, good, 100);
        let again = flight.advance(steep).unwrap();
        assert_eq!(again.verdict, Verdict::Steep, "{craft:?}: {again:?}");
        assert!(
            again.pending && again.site == flying.site,
            "{craft:?}: {again:?}"
        );
        let end = arrive(&mut flight, steep, 9000);
        assert_eq!(end.site, flying.site);
        landed_on_site(&end, &format!("{craft:?}"));
    }
}

#[test]
fn a_destination_out_of_range_is_refused() {
    // O propulsor gasta demais na Terra para atravessar 1,3 km com o depósito que tem.
    let data = synthetic(9_810, 1_200);
    let mut flight = Flight::open(data, Craft::Foguetao, Scenario::Livre).unwrap();
    let parked = flight.frame();
    let far = to(&flight, [650_000, 600_000]);
    let refused = fly(&mut flight, far, 200);
    // Pousado e com o depósito cheio, esperar não resolve.
    assert_eq!(refused.verdict, Verdict::Far, "{refused:?}");
    assert_eq!(refused.phase, Phase::Landed);
    assert!(
        !refused.pending && refused.site == parked.site,
        "{refused:?}"
    );
    // Em voo conta o que resta no depósito, e o destino anterior mantém-se.
    let near = to(&flight, [-500_000, 0]);
    let flying = fly(&mut flight, near, 100);
    flight.drain(0.30);
    let next = to(&flight, [-100_000, 0]);
    let short = flight.advance(next).unwrap();
    assert_eq!(short.verdict, Verdict::Range, "{short:?}");
    assert!(short.pending && short.site == flying.site, "{short:?}");
}

#[test]
fn equal_commands_give_equal_missions() {
    for craft in [Craft::Garca, Craft::Dirigivel, Craft::Quad] {
        let run = || {
            let data = world("costa").unwrap();
            let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
            let [a, b] = pair(data, craft);
            (0..900)
                .map(|i| {
                    let command = to(&flight, if i < 300 { a } else { b });
                    flight
                        .advance(Command {
                            wind: i > 100,
                            ..command
                        })
                        .unwrap()
                })
                .collect::<Vec<_>>()
        };
        assert_eq!(run(), run(), "{craft:?}");
    }
}

#[test]
fn the_airship_lands_and_stays_put_in_the_wind() {
    for name in ["vulcao", "costa", "tita"] {
        let data = world(name).unwrap();
        let mut flight = Flight::open(data, Craft::Dirigivel, Scenario::Livre).unwrap();
        for goal in pair(data, Craft::Dirigivel) {
            let command = Command {
                wind: true,
                ..to(&flight, goal)
            };
            let end = arrive(&mut flight, command, 7000);
            landed_on_site(&end, name);
            let rest = fly(&mut flight, command, 600);
            assert_eq!(rest.phase, Phase::Landed, "{name}: {rest:?}");
            assert!(
                away(&rest, end.place[..2].try_into().unwrap()) < 0.5,
                "{name}: {rest:?}"
            );
        }
    }
}

#[test]
fn the_new_crafts_can_be_flown_by_hand_and_assisted() {
    let data = synthetic(9_810, 1_200);
    for craft in [Craft::Quad, Craft::Garca, Craft::Dirigivel] {
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        let base = auto(&flight, false);
        let assist = Command {
            mode: Mode::Assist,
            ..base
        };
        fly(
            &mut flight,
            Command {
                lift: 1000,
                ..assist
            },
            200,
        );
        let go = Command {
            lean: [1000, 0],
            ..assist
        };
        let moving = fly(&mut flight, go, 600);
        let pace = moving.velocity[0];
        let least = match craft {
            Craft::Garca => 30_000,
            Craft::Dirigivel => 8_000,
            _ => 8_000,
        };
        assert!(pace > least, "{craft:?}: {moving:?}");
        assert!(craft != Craft::Garca || moving.tilt > 500, "{moving:?}");
        // Lançado, o Garça vira para norte com a asa e leva a proa consigo.
        if craft == Craft::Garca {
            let north = Command {
                lean: [0, 1000],
                ..assist
            };
            let turned = fly(&mut flight, north, 450);
            let nose = flight.attitude.turn(V(0.0, 1.0, 0.0));
            assert!(
                turned.velocity[1] > 20_000 && nose.1 > 0.95,
                "{nose:?} {turned:?}"
            );
            assert!(turned.height > 30_000, "{turned:?}");
            // Trava sozinho antes do limite da área, que aqui está a 740 m.
            let edge = fly(&mut flight, north, 1500);
            assert!(
                edge.place[1] < 740_000 && edge.cause != Cause::Edge,
                "{edge:?}"
            );
        }
        let hover = fly(&mut flight, assist, 500);
        assert!(
            hover.velocity.iter().all(|v| v.abs() < 800),
            "{craft:?}: {hover:?}"
        );
        assert!(
            hover.height > 5_000 && hover.tilt < 200,
            "{craft:?}: {hover:?}"
        );
        let down = Command {
            lift: -1000,
            ..assist
        };
        let parked = fly(&mut flight, down, 3000);
        assert_eq!(parked.phase, Phase::Landed, "{craft:?}: {parked:?}");
        // Manual: sobe com o impulso e desloca-se com o comando.
        let manual = Command {
            mode: Mode::Manual,
            ..base
        };
        fly(
            &mut flight,
            Command {
                lift: 1000,
                ..manual
            },
            30,
        );
        let pushed = fly(
            &mut flight,
            Command {
                lean: [0, 400],
                ..manual
            },
            60,
        );
        assert!(pushed.velocity[1] > 500, "{craft:?}: {pushed:?}");
        assert!(
            !matches!(pushed.phase, Phase::Tipped | Phase::Lost),
            "{pushed:?}"
        );
    }
}

/// Pontos de reconhecimento de cada mundo, os mesmos que a cena apresenta.
fn survey(name: &str) -> Vec<[i32; 2]> {
    let text = include_str!("../../../desktop/cinematic/terrain/m28/points.json");
    let all: serde_json::Value = serde_json::from_str(text).unwrap();
    serde_json::from_value(all[name]["survey"].clone()).unwrap()
}

/// Menor folga, em metros, entre o solo e as extremidades da asa ou do invólucro.
fn gap(flight: &Flight, tilt: i64) -> f64 {
    let points: Vec<V> = match flight.craft {
        // Pontas dos rotores com as naceles para cima ou para a frente.
        Craft::Garca if tilt < 500 => vec![
            V(7.0, 0.0, 2.78),
            V(-7.0, 0.0, 2.78),
            V(4.6, 2.4, 2.78),
            V(-4.6, -2.4, 2.78),
        ],
        Craft::Garca => vec![
            V(7.0, 0.86, 1.92),
            V(-7.0, 0.86, 1.92),
            V(4.6, 0.86, -0.48),
            V(-4.6, 0.86, -0.48),
        ],
        // Proa, popa, lados e fundo do invólucro.
        Craft::Dirigivel => vec![
            V(0.0, 12.0, 4.9),
            V(0.0, -12.0, 4.9),
            V(3.5, 0.0, 4.9),
            V(-3.5, 0.0, 4.9),
            V(0.0, 6.0, 1.9),
            V(0.0, -6.0, 1.9),
        ],
        _ => return f64::MAX,
    };
    points
        .into_iter()
        .map(|p| {
            let at = flight.place + flight.attitude.turn(p - V(0.0, 0.0, flight.build.centre));
            let level = flight
                .terrain
                .height((at.0 * 1e6) as i64, (at.1 * 1e6) as i64);
            at.2 - level as f64 / 1e6
        })
        .fold(f64::MAX, f64::min)
}

#[test]
fn every_survey_point_is_accepted_and_reached_clear_of_the_ground() {
    let failures = std::sync::Mutex::new(Vec::new());
    each(&compatible(), |&(name, data, craft)| {
        let mut flight = Flight::open(data, craft, Scenario::Salto).unwrap();
        let mut closest = f64::MAX;
        for goal in survey(name) {
            let command = to(&flight, goal);
            let mut end = flight.advance(command).unwrap();
            println!("{name} {goal:?}: {:?}", (end.verdict, end.site, end.place));
            let verdict = end.verdict;
            let label = format!("RECONHECIMENTO {name} {craft:?} {goal:?}");
            if !matches!(verdict, Verdict::Accepted | Verdict::Moved) {
                failures
                    .lock()
                    .unwrap()
                    .push(format!("{label}: {verdict:?}"));
                continue;
            }
            for _ in 0..12_000 {
                end = flight.advance(command).unwrap();
                closest = closest.min(gap(&flight, end.tilt));
                if !end.pending && end.phase == Phase::Landed
                    || matches!(end.phase, Phase::Tipped | Phase::Lost)
                {
                    break;
                }
            }
            if end.phase != Phase::Landed || end.pending || away(&end, end.site) >= 4.0 {
                failures.lock().unwrap().push(format!("{label}: {end:?}"));
                break;
            }
        }
        if closest < f64::MAX {
            println!("FOLGA {name} {craft:?}: {closest:.1} m");
            if closest <= 0.0 {
                let line = format!("FOLGA {name} {craft:?}: {closest:.1}");
                failures.lock().unwrap().push(line);
            }
        }
    });
    let failures = failures.into_inner().unwrap();
    assert!(failures.is_empty(), "{failures:#?}");
}

/// Trajetos longos sobre o relevo dos mundos grandes, com recusas permitidas.
#[test]
fn long_legs_across_the_large_worlds_stay_clear_of_the_relief() {
    let jobs: Vec<_> = compatible()
        .into_iter()
        .filter(|(_, data, craft)| {
            let flight = Flight::open(data, *craft, Scenario::Livre).unwrap();
            flight.terrain.limit > 700_000_000
        })
        .collect();
    each(&jobs, |&(name, data, craft)| {
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        let goals = [
            ([600, 0], false),
            ([-500, 500], true),
            ([-400, -550], false),
            ([300, -450], true),
            ([450, 500], false),
            ([0, 0], true),
        ];
        for (goal, wind) in goals {
            let command = Command {
                wind,
                ..to(&flight, goal.map(|v: i32| v * 1000))
            };
            let mut end = flight.advance(command).unwrap();
            println!("{name} {goal:?}: {:?}", (end.verdict, end.site, end.place));
            let verdict = end.verdict;
            if !end.pending {
                println!("LONGO {name} {craft:?} {goal:?}: {verdict:?}");
                continue;
            }
            let (begun, mut low, mut closest, mut cruising) = (end.tick, i64::MAX, f64::MAX, 0);
            for _ in 0..(18_000 - 1 - begun).min(9_000) {
                end = flight.advance(command).unwrap();
                closest = closest.min(gap(&flight, end.tilt));
                if end.phase == Phase::Transit && away(&end, end.site) > 25.0 {
                    cruising += 1;
                    if cruising > 100 {
                        low = low.min(end.height);
                    }
                }
                if !end.pending && end.phase == Phase::Landed
                    || matches!(end.phase, Phase::Tipped | Phase::Lost)
                {
                    break;
                }
            }
            let label = format!("LONGO {name} {craft:?} {goal:?}");
            println!(
                "{label}: {verdict:?} {:.0} s, a {:.1} m, pés a {low} mm, folga {:.1}",
                f64::from(end.tick - begun) * 0.05,
                away(&end, end.site),
                closest.min(999.0)
            );
            if end.tick >= 17_999 {
                return;
            }
            landed_on_site(&end, &label);
            assert!(low > 1_000 && closest > 0.0, "{label}: {low} {closest}");
        }
    });
}

#[test]
fn a_descent_with_reduced_thrust_still_lands() {
    let mut failures = Vec::new();
    for (name, data) in WORLDS {
        for craft in [Craft::Lm, Craft::Modulo, Craft::Saltador, Craft::Foguetao] {
            let mut flight = Flight::open(data, craft, Scenario::Descida).unwrap();
            let command = Command {
                failure: true,
                ..auto(&flight, false)
            };
            let end = finish(&mut flight, command, 7000);
            let line = report(name, craft, &end);
            println!("FALHA {line}");
            let gentle = end.touch[0] < 2_500 && end.cause != Cause::Hard;
            if end.phase != Phase::Landed || away(&end, end.site) > 4.0 || !gentle {
                failures.push(line);
            }
        }
    }
    assert!(failures.is_empty(), "{failures:#?}");
}

#[test]
fn reduced_thrust_does_not_drop_the_rotor_crafts() {
    for craft in [Craft::Quad, Craft::Garca, Craft::Dirigivel] {
        let data = world("costa").unwrap();
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        let command = Command {
            failure: true,
            ..to(&flight, pair(data, craft)[0])
        };
        let end = arrive(&mut flight, command, 9000);
        landed_on_site(&end, &format!("{craft:?}"));
    }
}

/// O mar da base costeira não vem no terreno: a água tem de coincidir com o solo abaixo de zero.
#[test]
fn the_sea_covers_the_ground_below_zero_and_refuses_landings() {
    let data = super::world("costa").unwrap();
    let mut flight = Flight::open(data, Craft::Dirigivel, Scenario::Livre).unwrap();
    let limit = flight.terrain.limit / 1_000_000;
    for x in (-limit..=limit).step_by(5) {
        for y in (-limit..0).step_by(1) {
            let (x, y) = (x * 1_000_000, y * 1_000_000);
            let (level, shore) = (flight.terrain.height(x, y), flight.terrain.shore(x, y));
            assert!(level > -150_000 || shore < 0, "{x} {y}: {level} {shore}");
            assert!(level < 250_000 || shore > 0, "{x} {y}: {level} {shore}");
        }
    }
    let sea = to(&flight, [40_000, -176_000]);
    let asked = flight.advance(sea).unwrap();
    let [x, y] = asked.site.map(|v| v * 1000);
    assert!(
        asked.verdict == Verdict::Water || flight.terrain.shore(x, y) > 0,
        "{asked:?}"
    );
}

/// Alta Serra: um lago com 90 m de raio e um rio que divide o vale.
#[test]
fn water_is_refused_as_a_destination_and_ends_a_landing_on_it() {
    let data = super::world("serra").unwrap();
    for craft in [Craft::Quad, Craft::Garca] {
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        let parked = flight.frame();
        let lake = to(&flight, [-185_000, -400_000]);
        let refused = fly(&mut flight, lake, 60);
        assert_eq!(refused.verdict, Verdict::Water, "{craft:?}: {refused:?}");
        assert!(!refused.pending && refused.site == parked.site);
        // Junto à margem, o local passa para terra firme.
        let bank = to(&flight, [-120_000, -335_000]);
        let moved = flight.advance(bank).unwrap();
        assert!(moved.pending, "{craft:?}: {moved:?}");
        let [x, y] = [0, 1].map(|i| moved.site[i] * 1000);
        assert!(flight.terrain.shore(x, y) > 0, "{craft:?}: {moved:?}");
    }
    let mut flight = Flight::open(data, Craft::Quad, Scenario::Livre).unwrap();
    flight.hang(-185.0, -400.0, 3.0);
    let mut manual = to(&flight, [0, 0]);
    manual.mode = super::session::Mode::Manual;
    manual.lift = -1000;
    let end = fly(&mut flight, manual, 400);
    assert_eq!(
        (end.phase, end.cause),
        (Phase::Lost, Cause::Water),
        "{end:?}"
    );
}

#[test]
fn engaging_the_autopilot_over_a_lake_lands_on_dry_ground() {
    let data = super::world("serra").unwrap();
    for craft in [Craft::Quad, Craft::Garca] {
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        flight.hang(-185.0, -400.0, 25.0);
        let mut command = to(&flight, [0, 0]);
        command.goal = flight.frame().goal;
        command.mode = super::session::Mode::Assist;
        fly(&mut flight, command, 20);
        command.mode = super::session::Mode::Auto;
        let mut end = flight.frame();
        for _ in 0..4000 {
            end = flight.advance(command).unwrap();
            if matches!(end.phase, Phase::Landed | Phase::Lost | Phase::Tipped) {
                break;
            }
        }
        assert_eq!(end.phase, Phase::Landed, "{craft:?}: {end:?}");
        let [x, y] = [0, 1].map(|i| end.place[i] * 1000);
        assert!(flight.terrain.shore(x, y) > 0, "{craft:?}: {end:?}");
    }
}

#[test]
fn a_refusal_changes_neither_the_approach_nor_the_plan() {
    let data = super::world("serra").unwrap();
    let mut flight = Flight::open(data, Craft::Quad, Scenario::Livre).unwrap();
    let first = flight.frame();
    let lake = to(&flight, [-185_000, -400_000]);
    let back = Command {
        goal: first.goal,
        ..lake
    };
    // Sem destino por cumprir, a recusa e o regresso não inventam um.
    flight.advance(lake).unwrap();
    let idle = flight.advance(back).unwrap();
    assert!(!idle.pending && idle.verdict == Verdict::None, "{idle:?}");
    // Quase a pousar, continua a descer.
    let near = to(&flight, [-20_000, -75_000]);
    let mut frame = flight.advance(near).unwrap();
    while !(frame.phase == Phase::Final && frame.height < 2_000) {
        frame = flight.advance(near).unwrap();
        assert!(frame.tick < 2_000, "{frame:?}");
    }
    assert_eq!(flight.advance(lake).unwrap().verdict, Verdict::Water);
    let next = flight.advance(near).unwrap();
    assert_eq!(next.phase, Phase::Final, "{next:?}");
    assert!(next.pending && next.site == frame.site, "{next:?}");
    let end = arrive(&mut flight, near, 600);
    landed_on_site(&end, "recusa na aproximação");
}

#[test]
fn an_exact_landing_keeps_clear_of_boulders_and_of_the_shore() {
    let data = super::world("serra").unwrap();
    for goal in [[-1_300, 29_000], [-310_000, -472_000]] {
        let mut flight = Flight::open(data, Craft::Quad, Scenario::Livre).unwrap();
        let mut command = to(&flight, goal);
        command.exact = true;
        let frame = flight.advance(command).unwrap();
        let [x, y] = frame.site.map(|v| v * 1000);
        assert!(
            !frame.pending || flight.terrain.clearance(x, y) > 1_300_000,
            "{frame:?}"
        );
    }
}

/// Aterra num salto livre e devolve o último passo.
fn hop(flight: &mut Flight, command: Command) -> Frame {
    let mut frame = flight.advance(command).unwrap();
    for _ in 0..9_000 {
        frame = flight.advance(command).unwrap();
        if frame.phase == Phase::Landed && !frame.pending {
            break;
        }
    }
    frame
}

#[test]
fn stop_lands_below_instead_of_returning_or_flying_on() {
    let data = synthetic(9_810, 1_200);
    for craft in [Craft::Modulo, Craft::Quad, Craft::Garca] {
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        let away = to(&flight, [-200_000, 0]);
        let mut cruising = flight.advance(away).unwrap();
        while cruising.velocity[0] < 8_000 {
            cruising = flight.advance(away).unwrap();
            assert!(cruising.tick < 2_000, "{craft:?}: {cruising:?}");
        }
        assert!(cruising.pending, "{cruising:?}");
        let halt = Command { stop: true, ..away };
        let asked = flight.advance(halt).unwrap();
        assert!(asked.halted && asked.pending, "{craft:?}: {asked:?}");
        // Pousa à frente, no solo por baixo da travagem, e não no destino pedido.
        assert!(
            asked.site[0] >= cruising.place[0] - 10_000,
            "{craft:?}: {asked:?}"
        );
        assert!(asked.site[0] < -200_000 - 1_000, "{craft:?}: {asked:?}");
        let end = hop(&mut flight, away);
        landed_on_site(&end, &format!("{craft:?}"));
        assert_eq!(end.site, asked.site);
        // Trocar o modo de pouso depois de desistir não volta a levantar.
        let exact = Command {
            exact: true,
            ..away
        };
        let still = fly(&mut flight, exact, 100);
        assert_eq!(still.phase, Phase::Landed, "{craft:?}: {still:?}");
        // Um clique novo volta a partir.
        let next = to(&flight, [-200_000, 30_000]);
        let gone = fly(&mut flight, next, 120);
        assert!(!gone.halted && gone.pending, "{craft:?}: {gone:?}");
    }
}

#[test]
fn stop_while_flying_by_hand_leaves_no_destination_behind() {
    let data = synthetic(9_810, 1_200);
    for mode in [Mode::Manual, Mode::Assist] {
        let mut flight = Flight::open(data, Craft::Modulo, Scenario::Livre).unwrap();
        let away = to(&flight, [-200_000, 0]);
        let cruising = fly(&mut flight, away, 300);
        assert!(
            cruising.pending && cruising.phase == Phase::Transit,
            "{cruising:?}"
        );
        let hand = Command { mode, ..away };
        fly(&mut flight, hand, 1);
        let asked = flight.advance(Command { stop: true, ..hand }).unwrap();
        assert!(!asked.pending, "{mode:?}: {asked:?}");
        // De volta ao autónomo pousa por baixo, sem retomar o destino abandonado.
        let end = hop(&mut flight, away);
        assert_eq!(end.phase, Phase::Landed, "{mode:?}: {end:?}");
        assert!(end.place[0] < -201_000, "{mode:?}: {end:?}");
        // Outra passagem por manual não o volta a levantar.
        fly(&mut flight, hand, 5);
        let still = fly(&mut flight, away, 200);
        assert_eq!(still.phase, Phase::Landed, "{mode:?}: {still:?}");
    }
}

#[test]
fn a_stop_is_forgotten_when_the_user_takes_over_by_hand() {
    let data = synthetic(9_810, 1_200);
    let mut flight = Flight::open(data, Craft::Modulo, Scenario::Livre).unwrap();
    let there = to(&flight, [-200_000, 0]);
    fly(&mut flight, there, 300);
    let asked = flight
        .advance(Command {
            stop: true,
            ..there
        })
        .unwrap();
    assert!(asked.pending && asked.halted, "{asked:?}");
    let hand = Command {
        mode: Mode::Assist,
        lean: [600, 0],
        ..there
    };
    // Segue em frente à mão, para lá do local da paragem, e pousa.
    let past = fly(&mut flight, hand, 200);
    assert!(!past.pending, "{past:?}");
    let down = Command {
        lean: [0, 0],
        lift: -300,
        ..hand
    };
    let landed = finish(&mut flight, down, 3_000);
    assert_eq!(landed.phase, Phase::Landed, "{landed:?}");
    assert!(away(&landed, asked.site) > 20.0, "{landed:?}");
    let still = fly(&mut flight, there, 300);
    assert_eq!(still.phase, Phase::Landed, "{still:?}");
    assert!(still.height < 1_000 + landed.height, "{still:?}");
}

#[test]
fn a_refused_click_does_not_revive_a_destination_given_up() {
    let data = super::world("serra").unwrap();
    let mut flight = Flight::open(data, Craft::Modulo, Scenario::Livre).unwrap();
    let [a, _] = pair(data, Craft::Modulo);
    let away = to(&flight, a);
    // Destino e paragem no mesmo passo, como quando se clica e desiste em pausa.
    fly(&mut flight, away, 200);
    let asked = flight.advance(Command { stop: true, ..away }).unwrap();
    let refused = (-6..=6)
        .flat_map(|x| (-6..=6).map(move |y| [x * 110_000, y * 110_000]))
        .find_map(|goal| {
            let command = to(&flight, goal);
            let mut probe = Flight::open(data, Craft::Modulo, Scenario::Livre).unwrap();
            matches!(
                probe.advance(command).unwrap().verdict,
                Verdict::Steep | Verdict::Water
            )
            .then_some(command)
        })
        .expect("um destino recusado");
    let no = flight.advance(refused).unwrap();
    assert!(
        matches!(no.verdict, Verdict::Steep | Verdict::Water),
        "{no:?}"
    );
    let back = flight.advance(away).unwrap();
    assert_eq!((back.site, back.halted), (asked.site, true), "{back:?}");
}

#[test]
fn a_gannet_low_on_fuel_finishes_the_fall_before_it_diverts() {
    let data = synthetic(9_810, 1_200);
    let mut flight = Flight::open(data, Craft::Gannet, Scenario::Livre).unwrap();
    let away = to(&flight, [0, 0]);
    let mut fell = 0;
    while fell < 60 {
        let now = flight.advance(away).unwrap();
        fell += u32::from(now.tilt > 800 && now.throttle == 0);
        assert!(now.tick < 4_000, "{now:?}");
    }
    flight.drain(0.045);
    // Cortar a queda a esta altura gastava o que resta: continua a cair com o motor desligado.
    for _ in 0..20 {
        let now = flight.advance(away).unwrap();
        assert!(now.throttle == 0 && now.detour.is_none(), "{now:?}");
    }
    // A subir, desvia logo, desiste da queda e pousa.
    let mut flight = Flight::open(data, Craft::Gannet, Scenario::Livre).unwrap();
    while flight.advance(away).unwrap().height < 40_000 {}
    flight.drain(0.049);
    let now = flight.advance(away).unwrap();
    assert!(now.detour.is_some(), "{now:?}");
    let end = finish(&mut flight, away, 400);
    println!("GANNET A SUBIR {end:?}");
    assert!(end.tilt < 500, "{end:?}");
}

/// Mudar de destino ou desistir em cada fase da queda do Gannet acaba sempre num pouso suave.
#[test]
fn the_gannet_can_be_retargeted_or_stopped_in_every_part_of_the_fall() {
    let data = synthetic(9_810, 1_200);
    let jobs: Vec<_> = (0..4)
        .flat_map(|part| [(part, false), (part, true)])
        .collect();
    each(&jobs, |&(part, stop)| {
        let mut flight = Flight::open(data, Craft::Gannet, Scenario::Livre).unwrap();
        let away = to(&flight, [0, 0]);
        let mut fell = 0;
        let mut now = flight.advance(away).unwrap();
        loop {
            fell += u32::from(now.tilt > 800 && now.throttle == 0);
            let reached = match part {
                0 => fell == 0 && now.height > 60_000,
                1 => fell == 30,
                2 => fell == 100,
                // A rodar para a vertical, já perto do solo.
                _ => fell > 0 && now.throttle > 0,
            };
            if reached {
                break;
            }
            now = flight.advance(away).unwrap();
            assert!(now.tick < 4_000, "parte {part}: {now:?}");
        }
        let command = if stop {
            away
        } else {
            to(&flight, [100_000, 250_000])
        };
        let asked = flight.advance(Command { stop, ..command }).unwrap();
        println!(
            "parte {part} desistir {stop}: a {} m, {asked:?}",
            now.height / 1000
        );
        assert!(asked.pending, "parte {part} {stop}: {asked:?}");
        let end = hop(&mut flight, command);
        assert_eq!(end.phase, Phase::Landed, "parte {part} {stop}: {end:?}");
        assert!(end.touch[0] < 2_500, "parte {part} {stop}: {end:?}");
        landed_on_site(&end, &format!("parte {part} {stop}"));
    });
}

#[test]
fn a_small_drone_moves_a_few_metres_and_a_rocket_stays() {
    let data = synthetic(9_810, 1_200);
    for (craft, moves) in [(Craft::Quad, true), (Craft::Foguetao, false)] {
        let mut flight = Flight::open(data, craft, Scenario::Livre).unwrap();
        let parked = flight.frame();
        let near = to(
            &flight,
            [parked.place[0] as i32 + 4_000, parked.place[1] as i32],
        );
        let asked = flight.advance(near).unwrap();
        assert_eq!(asked.pending, moves, "{craft:?}: {asked:?}");
        let end = hop(&mut flight, near);
        assert_eq!(end.phase, Phase::Landed, "{craft:?}: {end:?}");
        let gone = (end.place[0] - parked.place[0]).abs();
        assert_eq!(gone > 2_000, moves, "{craft:?}: {end:?}");
    }
}

#[test]
fn switching_the_landing_mode_after_arrival_does_not_take_off_again() {
    let data = super::world("serra").unwrap();
    let mut flight = Flight::open(data, Craft::Modulo, Scenario::Livre).unwrap();
    // Um destino que o motor desloca: o ponto pedido fica longe do local de pouso.
    let command = (0..900)
        .map(|i| {
            to(
                &flight,
                [-290_000 + 20_000 * (i % 30), -290_000 + 20_000 * (i / 30)],
            )
        })
        .find(|c| {
            let mut probe = Flight::open(data, Craft::Modulo, Scenario::Livre).unwrap();
            let f = probe.advance(*c).unwrap();
            let off =
                (f.site[0] - i64::from(c.goal[0])).abs() + (f.site[1] - i64::from(c.goal[1])).abs();
            f.verdict == Verdict::Moved && off > 9_000
        })
        .expect("um destino deslocado");
    let end = hop(&mut flight, command);
    assert_eq!(end.phase, Phase::Landed, "{end:?}");
    for exact in [true, false, true] {
        let toggled = Command { exact, ..command };
        let frame = fly(&mut flight, toggled, 60);
        assert!(!frame.pending && frame.phase == Phase::Landed, "{frame:?}");
    }
}

#[test]
fn the_touchdown_report_comes_from_the_last_landing_only() {
    let data = synthetic(9_810, 1_200);
    let mut flight = Flight::open(data, Craft::Modulo, Scenario::Livre).unwrap();
    let command = to(&flight, [-500_000, 0]);
    let end = hop(&mut flight, command);
    let worst = end.peak.into_iter().max().unwrap();
    // O curso usado fica entre zero e o curso do amortecedor, e o toque é suave.
    assert!(worst > 0 && worst < 700, "{end:?}");
    assert!(end.touch[0] > 0 && end.touch[0] < 2_500, "{end:?}");
    assert!(end.struck == 0 && end.lean < 200, "{end:?}");
    let next = to(&flight, [-420_000, 0]);
    let up = fly(&mut flight, next, 120);
    assert!(up.height > 3_000, "{up:?}");
    assert!(
        up.touch == [0, 0] && up.peak == [0; 4] && up.lean == 0,
        "{up:?}"
    );
}

#[test]
fn a_refusal_names_the_reason() {
    // Junto a pedras ou a encostas, o solo serve mas não há espaço para o invólucro.
    let data = super::world("serra").unwrap();
    let mut seen = std::collections::BTreeSet::new();
    let mut flight = Flight::open(data, Craft::Dirigivel, Scenario::Livre).unwrap();
    'scan: for x in -6..=6 {
        for y in -6..=6 {
            let command = to(&flight, [x * 110_000, y * 110_000]);
            let verdict = flight.advance(command).unwrap().verdict;
            seen.insert(format!("{verdict:?}"));
            if seen.contains("Crowded") && seen.contains("Water") && seen.contains("Steep") {
                break 'scan;
            }
        }
    }
    assert!(
        seen.contains("Crowded") && seen.contains("Steep"),
        "{seen:?}"
    );
}

#[test]
fn the_gannet_falls_belly_first_only_where_the_air_is_thick_and_still_lands_softly() {
    for name in ["serra", "vulcao", "costa", "lua"] {
        let mut flight =
            Flight::open(world(name).unwrap(), Craft::Gannet, Scenario::Livre).unwrap();
        let mut hops = 0;
        // Frações da meia largura do mapa: há mundos de 370 m e de 1,5 km.
        let edge = (flight.terrain.limit / 1000 - 2_000) as i32;
        for [x, y] in [
            [-7, 3],
            [3, -5],
            [6, 6],
            [-6, -6],
            [1, 8],
            [-3, -9],
            [8, -1],
            [-9, -1],
            [8, 8],
            [-8, 8],
        ] {
            if hops == 2 {
                break;
            }
            let goal = [x * edge / 10, y * edge / 10];
            let command = Command {
                exact: false,
                ..to(&flight, goal)
            };
            let mut end = flight.advance(command).unwrap();
            // Um destino recusado não mexe no veículo: passa ao seguinte.
            if !matches!(end.verdict, Verdict::Accepted | Verdict::Moved)
                || away(&end, end.site) < 210.0
            {
                continue;
            }
            let (mut belly, mut flat, mut top) = (0, 1.0_f64, 0);
            for _ in 0..9_000 {
                end = flight.advance(command).unwrap();
                let up = flight.attitude.turn(V(0.0, 0.0, 1.0));
                if end.tilt > 800 && end.throttle == 0 {
                    belly += 1;
                    flat = flat.min(up.2.abs());
                }
                top = top.max(end.height);
                if end.phase == Phase::Landed && !end.pending {
                    break;
                }
            }
            hops += 1;
            println!(
                "{name} {goal:?}: queda {belly} passos, eixo {flat:.2}, alto {} m, {}",
                top / 1000,
                report(name, Craft::Gannet, &end)
            );
            assert_eq!(end.phase, Phase::Landed, "{name} {goal:?}: {end:?}");
            assert!(end.touch[0] < 2_500, "{name} {goal:?}: {end:?}");
            if name == "lua" {
                assert_eq!(belly, 0, "sem ar não há queda de barriga");
            } else {
                assert!(belly > 60 && flat < 0.35, "{name} {goal:?}: {belly} {flat}");
            }
        }
        assert_eq!(hops, 2, "{name}: faltam destinos aceites");
    }
}
