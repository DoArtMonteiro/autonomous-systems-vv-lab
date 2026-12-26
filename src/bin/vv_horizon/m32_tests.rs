//! Testes da Cabra e da Marmota. Não iniciam sessões.
use super::session::Mode;
use super::tests::parallel;
use super::vector::{Q, V};
use super::wheels::{Buggies, Buggy, Command, Frame, Phase};
use super::{WORLDS, world};

const NEW: [Buggy; 2] = [Buggy::Cabra, Buggy::Marmota];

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

fn gap(frame: &Frame, goal: [i32; 2]) -> f64 {
    let d = [0, 1].map(|i| (frame.place[i] - i64::from(goal[i])) as f64 / 1e3);
    d[0].hypot(d[1])
}

/// Todos os mundos com cada veículo novo: nenhum é excluído.
fn grid() -> Vec<(&'static str, &'static [u8], Buggy)> {
    WORLDS
        .iter()
        .flat_map(|(name, data)| NEW.map(|kind| (*name, *data, kind)))
        .collect()
}

#[test]
fn both_reach_the_goal_of_every_world_and_stop_upright() {
    let results = parallel(&grid(), |&(name, data, kind)| {
        let mut vehicle = Buggies::open(data, kind).unwrap();
        let drive = command(&vehicle, Mode::Auto);
        let (mut top, mut air, mut tipped) = (0, 0, 0);
        let mut last = vehicle.frame();
        for _ in 0..14_000 {
            last = vehicle.advance(drive).unwrap();
            top = top.max(last.speed);
            air += u32::from(last.ground == 0);
            tipped += u32::from(last.phase == Phase::Tipped);
            if last.phase == Phase::Arrived && last.speed.abs() < 100 {
                break;
            }
        }
        for _ in 0..100 {
            last = vehicle.advance(drive).unwrap();
        }
        let good = last.phase == Phase::Arrived
            && tipped == 0
            && gap(&last, drive.goal) < 8.0
            && last.speed.abs() < 100
            && vehicle.up().2 > 0.8;
        let line = format!(
            "{name} {kind:?}: {:?} {:?} em {} s, máximo {top}, ar {air}, tombado {tipped}, a {:.1} m, de pé {:.2}, tentativas {}",
            last.phase,
            last.cause,
            last.tick / 20,
            gap(&last, drive.goal),
            vehicle.up().2,
            last.attempts
        );
        println!("{line}");
        (good, line)
    });
    let failures: Vec<_> = results.iter().filter(|r| !r.0).map(|r| &r.1).collect();
    assert!(failures.is_empty(), "{failures:#?}");
}

fn open(name: &str, kind: Buggy) -> Buggies {
    Buggies::open(world(name).unwrap(), kind).unwrap()
}

fn run(vehicle: &mut Buggies, command: Command, ticks: u32) -> Frame {
    let mut last = vehicle.frame();
    for _ in 0..ticks {
        last = vehicle.advance(command).unwrap();
    }
    last
}

fn manual(vehicle: &Buggies, throttle: i32, steer: i32) -> Command {
    Command {
        throttle,
        steer,
        ..command(vehicle, Mode::Manual)
    }
}

/// Inclinação para a direita e nariz para cima, em radianos.
fn lean(vehicle: &Buggies) -> f64 {
    let (up, heading) = (vehicle.up(), vehicle.heading());
    up.dot(V(heading.1, -heading.0, 0.0)).atan2(up.2)
}

fn nose(vehicle: &Buggies) -> f64 {
    vehicle.attitude.turn(V(0.0, 1.0, 0.0)).2.asin()
}

/// Mundo de ensaio com alturas em metros dadas por uma função, sem areia nem água.
fn made(
    kind: Buggy,
    gravity: i64,
    height: impl Fn(f64, f64) -> f64,
    stones: &[[i32; 3]],
) -> Buggies {
    const SIZE: usize = 401;
    let head = serde_json::json!({
        "size": SIZE, "step_mm": 500, "unit_um": 2000, "rings": [], "stones": stones.len(),
        "limit_mm": 98_000, "gravity_mm_s2": gravity, "grip": [780, 540], "rolling": [35, 90],
        "start": [0, -60_000, 0], "goal": [0, 60_000],
    })
    .to_string();
    let mut data = b"VVT2".to_vec();
    data.extend((head.len() as u32).to_le_bytes());
    data.extend(head.as_bytes());
    for j in 0..SIZE {
        for i in 0..SIZE {
            let at = |k: usize| (k as f64 - 200.0) * 0.5;
            data.extend(((height(at(i), at(j)) * 500.0) as i16).to_le_bytes());
        }
    }
    data.extend(std::iter::repeat_n(0, SIZE * SIZE));
    for [x, y, radius] in stones {
        data.extend(x.to_le_bytes());
        data.extend(y.to_le_bytes());
        data.extend((*radius as u16).to_le_bytes());
        data.extend([0; 6]);
    }
    Buggies::open(data.leak(), kind).unwrap()
}

fn flat(kind: Buggy) -> Buggies {
    made(kind, 9_810, |_, _| 0.0, &[])
}

#[test]
fn both_finish_the_courses_of_every_world() {
    let text = include_str!("../../../desktop/cinematic/terrain/m28/points.json");
    let all: serde_json::Value = serde_json::from_str(text).unwrap();
    let results = parallel(&grid(), |&(name, data, kind)| {
        let mut vehicle = Buggies::open(data, kind).unwrap();
        let mut drive = command(&vehicle, Mode::Auto);
        let mut goals: Vec<[i32; 2]> = serde_json::from_value(all[name]["gates"].clone()).unwrap();
        goals.push(serde_json::from_value(all[name]["summit"].clone()).unwrap());
        let (mut tipped, mut passed) = (0, 0);
        for goal in &goals {
            drive.goal = *goal;
            let there = (0..7000).any(|_| {
                let frame = vehicle.advance(drive).unwrap();
                tipped += u32::from(frame.phase == Phase::Tipped);
                gap(&frame, *goal) < 4.5
            });
            if !there {
                break;
            }
            passed += 1;
        }
        let good = tipped == 0 && passed == goals.len();
        let line = format!(
            "{name} {kind:?}: {passed}/{} em {} s, tombado {tipped}, {:?}",
            goals.len(),
            vehicle.frame().tick / 20,
            vehicle.frame().phase
        );
        println!("{line}");
        (good, line)
    });
    let failures: Vec<_> = results.iter().filter(|r| !r.0).map(|r| &r.1).collect();
    assert!(failures.is_empty(), "{failures:#?}");
}

#[test]
fn both_park_drive_reverse_and_stop_by_hand_in_every_world() {
    parallel(&grid(), |&(name, data, kind)| {
        let tag = format!("{name} {kind:?}");
        let mut vehicle = Buggies::open(data, kind).unwrap();
        let still = manual(&vehicle, 0, 0);
        let before = run(&mut vehicle, still, 200);
        let after = run(&mut vehicle, still, 600);
        let moved = (0..3)
            .map(|k| (before.place[k] - after.place[k]).abs())
            .max();
        assert!(moved <= Some(20), "{tag}: {before:?} {after:?}");
        assert_eq!(after.ground, 15, "{tag}");
        assert!(lean(&vehicle).abs() < 0.03, "{tag}: {}", lean(&vehicle));
        let from = vehicle.heading();
        let go = manual(&vehicle, 350, 300);
        let moving = run(&mut vehicle, go, 60);
        assert!(moving.speed > 700, "{tag}: {moving:?}");
        assert_ne!(moving.phase, Phase::Tipped, "{tag}");
        assert!(
            from.cross(vehicle.heading()).2 < -0.05,
            "{tag}: não virou à direita"
        );
        let halt = manual(&vehicle, -1000, 0);
        // Trava até quase parar e larga, para não engrenar a marcha atrás.
        let stopped = (0..300).any(|_| vehicle.advance(halt).unwrap().speed < 400);
        assert!(stopped, "{tag}");
        let rest = run(&mut vehicle, still, 200);
        assert!(rest.speed.abs() < 60, "{tag}: {rest:?}");
        let back = manual(&vehicle, -1000, 0);
        let reversing = run(&mut vehicle, back, 80);
        assert!(reversing.speed < -600, "{tag}: {reversing:?}");
        assert_ne!(reversing.phase, Phase::Tipped, "{tag}");
        let rest = run(&mut vehicle, still, 300);
        assert!(
            rest.speed.abs() < 60 && lean(&vehicle).abs() < 0.2,
            "{tag}: {rest:?}"
        );
    });
}

#[test]
fn assisted_driving_holds_back_and_hands_back_to_the_route_in_every_world() {
    let results = parallel(&grid(), |&(name, data, kind)| {
        let mut vehicle = Buggies::open(data, kind).unwrap();
        let mut drive = command(&vehicle, Mode::Assist);
        drive.throttle = 1000;
        let mut tipped = 0;
        for _ in 0..200 {
            tipped += u32::from(vehicle.advance(drive).unwrap().phase == Phase::Tipped);
        }
        drive.throttle = 0;
        let arrived = (0..14_000).any(|_| {
            let frame = vehicle.advance(drive).unwrap();
            tipped += u32::from(frame.phase == Phase::Tipped);
            frame.phase == Phase::Arrived
        });
        (
            arrived && tipped == 0,
            format!("{name} {kind:?}: {tipped} {:?}", vehicle.frame()),
        )
    });
    let failures: Vec<_> = results.iter().filter(|r| !r.0).map(|r| &r.1).collect();
    assert!(failures.is_empty(), "{failures:#?}");
}

#[test]
fn a_second_destination_behind_is_taken_mid_route_in_every_world() {
    let results = parallel(&grid(), |&(name, data, kind)| {
        let mut vehicle = Buggies::open(data, kind).unwrap();
        let start = vehicle.frame().place;
        let mut drive = command(&vehicle, Mode::Auto);
        let first = drive.goal;
        run(&mut vehicle, drive, 200);
        let away = gap(&vehicle.frame(), first);
        drive.goal = [start[0] as i32, start[1] as i32];
        assert_ne!(drive.goal, first);
        let mut tipped = 0;
        let arrived = (0..14_000).any(|_| {
            let frame = vehicle.advance(drive).unwrap();
            tipped += u32::from(frame.phase == Phase::Tipped);
            frame.phase == Phase::Arrived && frame.speed.abs() < 100
        });
        let end = vehicle.frame();
        let good = arrived && tipped == 0 && gap(&end, drive.goal) < 8.0 && vehicle.up().2 > 0.8;
        (
            good,
            format!("{name} {kind:?}: {away:.0} m, {tipped} {end:?}"),
        )
    });
    let failures: Vec<_> = results.iter().filter(|r| !r.0).map(|r| &r.1).collect();
    assert!(failures.is_empty(), "{failures:#?}");
}

#[test]
fn with_lost_traction_both_stay_upright_and_finish_once_it_returns_in_every_world() {
    let results = parallel(&grid(), |&(name, data, kind)| {
        let mut vehicle = Buggies::open(data, kind).unwrap();
        let mut drive = command(&vehicle, Mode::Auto);
        drive.traction_loss = true;
        let from = gap(&vehicle.frame(), drive.goal);
        let mut tipped = 0;
        for _ in 0..1500 {
            let frame = vehicle.advance(drive).unwrap();
            assert!(frame.traction_loss);
            tipped += u32::from(frame.phase == Phase::Tipped);
        }
        let under = gap(&vehicle.frame(), drive.goal);
        drive.traction_loss = false;
        let arrived = (0..14_000).any(|_| {
            let frame = vehicle.advance(drive).unwrap();
            tipped += u32::from(frame.phase == Phase::Tipped);
            frame.phase == Phase::Arrived
        });
        let line = format!(
            "{name} {kind:?}: de {from:.0} a {under:.0} m sem tração, {arrived}, tombado {tipped}"
        );
        println!("{line}");
        (tipped == 0 && arrived, line)
    });
    let failures: Vec<_> = results.iter().filter(|r| !r.0).map(|r| &r.1).collect();
    assert!(failures.is_empty(), "{failures:#?}");
}

/// Metros para parar, num plano, depois de ir a fundo durante seis segundos.
fn braking(kind: Buggy, traction_loss: bool) -> (f64, f64) {
    let mut vehicle = flat(kind);
    let go = Command {
        traction_loss,
        ..manual(&vehicle, 1000, 0)
    };
    let top = run(&mut vehicle, go, 120).speed as f64 / 1e3;
    vehicle.velocity = V(0.0, 5.0, 0.0);
    let halt = Command {
        traction_loss,
        ..manual(&vehicle, -1000, 0)
    };
    let from = vehicle.place.1;
    assert!((0..600).any(|_| vehicle.advance(halt).unwrap().speed < 300));
    (top, vehicle.place.1 - from)
}

#[test]
fn lost_traction_costs_the_snowcat_less_than_the_others() {
    // Quanto a falha alonga a travagem a partir de 5 m/s.
    let longer = |kind| {
        let (fine, lost) = (braking(kind, false), braking(kind, true));
        println!("{kind:?}: {fine:?} {lost:?}");
        lost.1 / fine.1
    };
    let (cat, bike, dune) = (
        longer(Buggy::Marmota),
        longer(Buggy::Cabra),
        longer(Buggy::Dune),
    );
    assert!(
        cat < 1.15 && bike > 1.2 && dune > 1.5,
        "{cat} {bike} {dune}"
    );
}

#[test]
fn a_fallen_vehicle_reports_it_and_is_righted_in_every_world() {
    parallel(&grid(), |&(name, data, kind)| {
        let tag = format!("{name} {kind:?}");
        let mut vehicle = Buggies::open(data, kind).unwrap();
        let base = manual(&vehicle, 0, 0);
        let roll = if kind == Buggy::Cabra { 1.4 } else { 2.6 };
        vehicle.attitude = vehicle.attitude.spin(V(0.0, 1.0, 0.0), roll);
        vehicle.place.2 += 0.8;
        let down = run(&mut vehicle, base, 600);
        assert_eq!(down.phase, Phase::Tipped, "{tag}: {down:?}");
        let full = manual(&vehicle, 1000, 0);
        assert!(run(&mut vehicle, full, 40).speed.abs() < 300, "{tag}");
        let righted = Command {
            right: true,
            ..base
        };
        run(&mut vehicle, righted, 1);
        let up = run(&mut vehicle, base, 100);
        assert_ne!(up.phase, Phase::Tipped, "{tag}");
        assert_eq!(up.ground, 15, "{tag}: {up:?}");
        assert!(lean(&vehicle).abs() < 0.05, "{tag}");
        // O piloto automático endireita sozinho.
        vehicle.attitude = vehicle.attitude.spin(V(0.0, 1.0, 0.0), roll);
        vehicle.place.2 += 0.8;
        run(&mut vehicle, base, 600);
        assert_eq!(vehicle.frame().phase, Phase::Tipped, "{tag}");
        let auto = command(&vehicle, Mode::Auto);
        let again = run(&mut vehicle, auto, 200);
        assert_ne!(again.phase, Phase::Tipped, "{tag}: {again:?}");
        assert!(vehicle.up().2 > 0.8, "{tag}");
    });
}

#[test]
fn equal_commands_give_equal_traces() {
    for kind in NEW {
        let drive = || {
            let mut vehicle = open("vulcao", kind);
            let base = command(&vehicle, Mode::Auto);
            (0..600)
                .map(|tick| {
                    let next = Command {
                        traction_loss: tick > 400,
                        mode: if tick < 500 { Mode::Auto } else { Mode::Manual },
                        steer: 700,
                        throttle: if tick < 500 { 0 } else { 800 },
                        ..base
                    };
                    vehicle.advance(next).unwrap()
                })
                .collect::<Vec<_>>()
        };
        assert_eq!(drive(), drive(), "{kind:?}");
    }
}

#[test]
fn the_bike_leans_into_turns_as_far_as_speed_and_curve_ask() {
    for side in [1, -1] {
        let mut bike = flat(Buggy::Cabra);
        let go = manual(&bike, 450, 0);
        run(&mut bike, go, 100);
        assert!(lean(&bike).abs() < 0.02);
        let turn = manual(&bike, 450, side * 1000);
        run(&mut bike, turn, 40);
        let (mut most, mut worst) = (0.0f64, 0.0f64);
        for _ in 0..80 {
            let frame = bike.advance(turn).unwrap();
            assert_ne!(frame.phase, Phase::Tipped);
            let v = frame.speed as f64 / 1e3;
            // A curvatura publicada tem o sinal do volante e a inclinação é a que a equilibra.
            let asked = (v * v * frame.curve as f64 / 1e3 / 9.81).atan();
            worst = worst.max((asked - lean(&bike)).abs());
            most = most.max(lean(&bike) * f64::from(side));
            assert!(lean(&bike).abs() < std::f64::consts::FRAC_PI_4 + 0.05);
        }
        assert!(most > 0.45, "inclinou só {most}");
        assert!(worst < 0.12, "desequilíbrio {worst}");
    }
}

#[test]
fn the_bike_reaches_its_top_speed_without_looping_or_going_over() {
    for gravity in [9_810, 1_620] {
        let mut bike = made(Buggy::Cabra, gravity, |_, _| 0.0, &[]);
        let still = manual(&bike, 0, 0);
        run(&mut bike, still, 60);
        let rest = nose(&bike);
        bike.place.1 = -90.0;
        let go = manual(&bike, 1000, 0);
        let (mut top, mut up, mut down) = (0, 0.0f64, 0.0f64);
        for _ in 0..600 {
            let frame = bike.advance(go).unwrap();
            top = top.max(frame.speed);
            up = up.max(nose(&bike) - rest);
            if bike.place.1 > 60.0 {
                break;
            }
        }
        let halt = manual(&bike, -1000, 0);
        for _ in 0..600 {
            let frame = bike.advance(halt).unwrap();
            down = down.min(nose(&bike) - rest);
            assert_ne!(frame.phase, Phase::Tipped);
            if frame.speed < 400 {
                break;
            }
        }
        println!("{gravity}: máximo {top}, nariz {up:.3} {down:.3}");
        assert!((0.005..0.35).contains(&up), "{gravity}: {up}");
        assert!((-0.35..-0.005).contains(&down), "{gravity}: {down}");
        if gravity == 9_810 {
            assert!((20_000..22_100).contains(&top), "{top}");
        }
    }
}

/// Mota lançada a direito, a `speed` para norte.
fn rolling(speed: f64) -> Buggies {
    let mut bike = flat(Buggy::Cabra);
    let go = manual(&bike, (speed / 22.0 * 1000.0) as i32, 0);
    bike.velocity = V(0.0, speed, 0.0);
    run(&mut bike, go, 60);
    bike
}

fn falls(bike: &mut Buggies) -> bool {
    let coast = manual(bike, 0, 0);
    (0..400).any(|_| bike.advance(coast).unwrap().phase == Phase::Tipped)
}

#[test]
fn a_hard_side_hit_or_a_crossed_landing_puts_the_bike_down_and_a_fair_one_does_not() {
    for (push, down) in [(1.0, false), (7.0, true), (-7.0, true)] {
        let mut bike = rolling(10.0);
        bike.velocity = bike.velocity + V(push, 0.0, 0.0);
        assert_eq!(falls(&mut bike), down, "pancada {push}");
    }
    // Queda de 1,2 m a direito, atravessada e muito inclinada.
    for (yaw, roll, down) in [(0.0, 0.0, false), (1.1, 0.0, true), (0.0, 0.95, true)] {
        let mut bike = rolling(10.0);
        bike.place.2 += 1.2;
        bike.attitude = Q::UPRIGHT
            .spin(V(0.0, 0.0, 1.0), yaw)
            .spin(V(0.0, 1.0, 0.0), roll);
        assert_eq!(falls(&mut bike), down, "rumo {yaw} rolamento {roll}");
    }
}

#[test]
fn a_glancing_stone_puts_a_fast_bike_down() {
    for (x, down) in [(1_800, true), (6_000, false)] {
        let mut bike = made(Buggy::Cabra, 9_810, |_, _| 0.0, &[[x, -30_000, 1_700]]);
        bike.velocity = V(0.0, 14.0, 0.0);
        let go = manual(&bike, 650, 0);
        let mut fell = false;
        for _ in 0..200 {
            fell |= bike.advance(go).unwrap().phase == Phase::Tipped;
        }
        assert_eq!(fell, down, "pedra a {x} mm");
    }
}

#[test]
fn the_bike_jumps_a_crest_and_lands_on_both_wheels() {
    let crest = |_: f64, y: f64| {
        if y < 0.0 {
            ((y + 20.0) * 0.2).clamp(0.0, 4.0)
        } else {
            (4.0 - y * 0.6).max(0.0)
        }
    };
    let mut bike = made(Buggy::Cabra, 9_810, crest, &[]);
    let go = manual(&bike, 700, 0);
    let (mut air, mut longest) = (0, 0);
    for _ in 0..400 {
        let frame = bike.advance(go).unwrap();
        assert_ne!(frame.phase, Phase::Tipped, "{frame:?}");
        air = if frame.ground == 0 { air + 1 } else { 0 };
        longest = longest.max(air);
        if bike.place.1 > 50.0 {
            break;
        }
    }
    let end = run(&mut bike, go, 20);
    println!("no ar {longest} passos, {end:?}");
    assert!(longest >= 6, "{longest}");
    assert_eq!(end.ground, 15);
    assert!(lean(&bike).abs() < 0.1);
}

#[test]
fn the_snowcat_pivots_on_the_spot_with_the_tracks_running_opposite_ways() {
    parallel(WORLDS, |(name, data)| {
        for side in [1, -1] {
            let mut cat = Buggies::open(data, Buggy::Marmota).unwrap();
            let still = manual(&cat, 0, 0);
            let start = run(&mut cat, still, 100);
            let (from, mut turned) = (cat.heading(), 0.0f64);
            let turn = manual(&cat, 0, side * 1000);
            let mut before = from;
            for _ in 0..80 {
                let frame = cat.advance(turn).unwrap();
                turned += -before.cross(cat.heading()).2.asin() * f64::from(side);
                before = cat.heading();
                assert_eq!(frame.wheel[0], frame.wheel[2], "{name}");
                assert_eq!(frame.wheel[1], frame.wheel[3], "{name}");
                assert_eq!(frame.travel[0], frame.travel[2], "{name}");
            }
            let end = cat.frame();
            let moved = (0..2).map(|k| (end.place[k] - start.place[k]).abs()).max();
            assert!(turned > 1.5, "{name} {side}: rodou {turned}");
            assert!(moved < Some(1_200), "{name} {side}: andou {moved:?}");
            let way = i64::from(side);
            assert!(
                end.wheel[0] * way > 300 && end.wheel[1] * way < -300,
                "{name} {side}: {:?}",
                end.wheel
            );
            let rest = run(&mut cat, still, 100);
            assert!(rest.spin[2].abs() < 50, "{name}: {:?}", rest.spin);
        }
    });
}

#[test]
fn autonomous_snowcat_pivots_to_a_goal_behind_it() {
    let mut cat = flat(Buggy::Marmota);
    let mut drive = command(&cat, Mode::Auto);
    drive.goal = [0, -90_000];
    let start = cat.frame().place;
    let mut aligned = 0;
    for tick in 0..200 {
        let frame = cat.advance(drive).unwrap();
        if frame.phase == Phase::Align {
            aligned += 1;
            let drift = (0..2).map(|k| (frame.place[k] - start[k]).abs()).max();
            assert!(drift < Some(1_500), "{tick}: {drift:?}");
            if tick > 20 {
                assert!(
                    frame.wheel[0] * frame.wheel[1] < 0,
                    "{tick}: {:?}",
                    frame.wheel
                );
            }
        }
    }
    assert!(aligned > 30, "{aligned}");
    assert!(cat.heading().1 < -0.8, "{:?}", cat.heading());
}

/// Sobe a fundo uma rampa que começa 4 m à frente, sem balanço. Devolve a altura ganha.
fn climb(kind: Buggy, grade: f64, traction_loss: bool) -> f64 {
    let mut vehicle = made(
        kind,
        9_810,
        |_, y| ((y + 56.0) * grade).clamp(0.0, 40.0),
        &[],
    );
    let base = vehicle.place.2;
    let go = Command {
        traction_loss,
        ..manual(&vehicle, 1000, 0)
    };
    let mut highest = 0.0f64;
    for _ in 0..500 {
        vehicle.advance(go).unwrap();
        highest = highest.max(vehicle.place.2 - base);
    }
    highest
}

#[test]
fn the_snowcat_climbs_what_the_buggies_cannot_and_loses_less_grip() {
    for (grade, loss) in [(0.80, false), (0.35, true)] {
        let cat = climb(Buggy::Marmota, grade, loss);
        assert!(cat > 12.0, "{grade} {loss}: Marmota só {cat}");
        for kind in [Buggy::Lrv, Buggy::Dune, Buggy::Mula] {
            let other = climb(kind, grade, loss);
            assert!(
                other < 10.0,
                "{grade} {loss}: {kind:?} subiu {other} (Marmota {cat})"
            );
        }
    }
    assert!(flat(Buggy::Marmota).spec.top <= 6.0);
}

#[test]
fn neither_goes_through_a_stone_a_river_bank_or_the_edge_at_full_speed() {
    for kind in NEW {
        // Uma pedra de 0,6 m em frente, com margem para lançar o veículo à velocidade máxima.
        for off in [0, 250, -250] {
            let mut vehicle = made(kind, 9_810, |_, _| 0.0, &[[off, -30_000, 600]]);
            let top = vehicle.spec.top;
            vehicle.velocity = V(0.0, top, 0.0);
            let go = manual(&vehicle, 1000, 0);
            let mut nearest = f64::MAX;
            let mut beyond = false;
            for _ in 0..200 {
                vehicle.advance(go).unwrap();
                let away = vehicle.place - V(f64::from(off) / 1e3, -30.0, 0.0);
                nearest = nearest.min(away.flat().length());
                // Passar ao lado vale; atravessar o centro da pedra não.
                beyond |= away.1 > 0.0 && away.0.abs() < 0.4;
            }
            assert!(nearest > 0.6 && !beyond, "{kind:?} {off}: {nearest}");
        }
        for name in ["serra", "karst"] {
            let terrain = super::terrain::Terrain::load(world(name).unwrap()).unwrap();
            // Cinco rios e lagos, lançado a direito para cada um a partir de 6 m da margem.
            let mut tried = 0;
            for [ax, ay, bx, by, radius] in terrain.water.clone() {
                let (x, y) = ((ax + bx) as f64 / 2e3, (ay + by) as f64 / 2e3);
                let (dx, dy) = ((bx - ax) as f64, (by - ay) as f64);
                let length = dx.hypot(dy).max(1.0);
                let out = V(-dy / length, dx / length, 0.0);
                let start = V(x, y, 0.0) + out * (radius as f64 / 1e3 + 6.0);
                let shore = |p: V| terrain.shore((p.0 * 1e6) as i64, (p.1 * 1e6) as i64);
                if tried == 5 || x.abs().max(y.abs()) > 650.0 || shore(start) < 4_000_000 {
                    continue;
                }
                tried += 1;
                let mut vehicle = open(name, kind);
                vehicle.place = V(start.0, start.1, vehicle.surface(start.0, start.1) + 1.2);
                vehicle.attitude = Q::UPRIGHT.spin(V(0.0, 0.0, 1.0), (-(-out.0)).atan2(-out.1));
                vehicle.velocity = out * -vehicle.spec.top;
                assert!(vehicle.heading().dot(out) < -0.9, "rumo trocado");
                let go = manual(&vehicle, 1000, 0);
                let mut wettest = i64::MAX;
                for _ in 0..200 {
                    vehicle.advance(go).unwrap();
                    wettest = wettest.min(shore(vehicle.place));
                }
                assert!(wettest > 0, "{name} {kind:?} {x:.0} {y:.0}: {wettest}");
            }
            assert!(tried >= 3, "{name}: {tried}");
        }
        let mut vehicle = flat(kind);
        let limit = vehicle.terrain.limit as f64 / 1e6;
        vehicle.place.1 = limit - 8.0;
        vehicle.velocity = V(0.0, vehicle.spec.top, 0.0);
        let go = manual(&vehicle, 1000, 0);
        for _ in 0..200 {
            vehicle.advance(go).unwrap();
            assert!(
                vehicle.place.1 < limit + 4.0,
                "{kind:?} {}",
                vehicle.place.1
            );
        }
    }
}

#[test]
#[ignore = "medição: trajetos que não serviram para afinar os veículos"]
fn held_out_routes() {
    let text = include_str!("../../../desktop/cinematic/terrain/m28/points.json");
    let all: serde_json::Value = serde_json::from_str(text).unwrap();
    let lines = parallel(&grid(), |&(name, data, kind)| {
        let mut vehicle = Buggies::open(data, kind).unwrap();
        let start = vehicle.frame().place;
        let reach = (vehicle.terrain.limit / 1000 - 3_000) as i32;
        let mut goals: Vec<[i32; 2]> = serde_json::from_value(all[name]["gates"].clone()).unwrap();
        goals.reverse();
        for (x, y) in [(1, 0), (-1, 1), (0, -1), (1, 1), (-1, -1), (0, 1)] {
            let span = reach.min(120_000);
            goals.push([
                start[0] as i32 / 3 + x * span / 2,
                start[1] as i32 / 3 + y * span / 2,
            ]);
        }
        let (mut falls, mut passed, mut used) = (0, 0, 0);
        let mut before = Phase::Driver;
        let mut drive = command(&vehicle, Mode::Auto);
        for goal in &goals {
            if vehicle.frame().tick > 10_000 {
                vehicle = Buggies::open(data, kind).unwrap();
            }
            drive.goal = *goal;
            used += 1;
            for _ in 0..3000 {
                let frame = vehicle.advance(drive).unwrap();
                falls += u32::from(frame.phase == Phase::Tipped && before != Phase::Tipped);
                before = frame.phase;
                if frame.phase == Phase::Arrived || gap(&frame, *goal) < 4.5 {
                    passed += 1;
                    break;
                }
            }
        }
        format!("{kind:?} {name}: {falls} quedas, {passed}/{used} destinos")
    });
    println!("{lines:#?}");
}
