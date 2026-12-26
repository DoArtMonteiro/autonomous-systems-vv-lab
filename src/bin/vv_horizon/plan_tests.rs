//! Planear não prende um passo: o trabalho é contado em unidades e repartido, e o avião espera
//! parado. O tempo de processador mede-se no ensaio ignorado.
use super::flight::{Command, Frame, Phase, Scenario, Verdict};
use super::plane::{Plane, Seaplane};
use super::route::mesh::{Mesh, Search};
use super::route::{self, Route};
use super::session::Mode;
use super::sky::compass;
use super::terrain::Terrain;
use super::tests::parallel;
use super::world;

/// O máximo de um passo: o orçamento, mais uma conta indivisível que já não caiba nele.
const MOST: u32 = 8_000;
/// Pedidos de um clique a partir do arranque que antes paravam o passo mais de meio segundo.
const SLOW: [(&str, [i32; 2], bool); 3] = [
    ("serra", [382_751, 389_000], false),
    ("karst", [-193_932, -48_056], true),
    ("karst", [578_139, 247_741], false),
];

fn open(plane: Plane, name: &str, scenario: Scenario) -> Seaplane {
    Seaplane::open(world(name).unwrap(), plane, scenario).unwrap()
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

/// Passos até o pedido ficar decidido, o maior trabalho de um deles e o último.
fn decide(plane: &mut Seaplane, command: Command) -> (u32, u32, Frame) {
    let mut frame = plane.advance(command).unwrap();
    let (mut steps, mut most) = (1, plane.spent());
    while plane.planning() {
        assert!(
            frame.planning && frame.pending && frame.verdict == Verdict::None,
            "{frame:?}"
        );
        assert!(
            matches!(frame.phase, Phase::Landed | Phase::Taxi),
            "{frame:?}"
        );
        frame = plane.advance(command).unwrap();
        (steps, most) = (steps + 1, most.max(plane.spent()));
        assert!(steps < 200);
    }
    assert!(!frame.planning, "{frame:?}");
    (steps, most, frame)
}

#[test]
fn a_far_or_unreachable_destination_is_planned_a_bounded_amount_per_step() {
    for (name, goal, accepted) in SLOW {
        let mut plane = open(Plane::Cegonha, name, Scenario::Livre);
        let mut command = auto(&plane);
        command.goal = goal;
        let (steps, most, frame) = decide(&mut plane, command);
        println!(
            "{name} {goal:?}: {steps} passos, {most} unidades, {:?}",
            frame.verdict
        );
        assert!(most <= MOST && steps <= 40, "{name}: {steps} {most}");
        assert_eq!(frame.pending, accepted, "{name}: {frame:?}");
    }
}

/// Um destino de `name` que o motor recusa por não haver percurso.
fn crowded(name: &str) -> [i32; 2] {
    let edge = open(Plane::Cegonha, name, Scenario::Livre).terrain.limit / 1_000;
    (0..40)
        .find_map(|k| {
            let mut plane = open(Plane::Cegonha, name, Scenario::Livre);
            let mut command = auto(&plane);
            let at = compass(k, 40) * (0.6 * edge as f64);
            command.goal = [at.0 as i32, at.1 as i32];
            let verdict = decide(&mut plane, command).2.verdict;
            (verdict == Verdict::Crowded).then_some(command.goal)
        })
        .unwrap()
}

#[test]
fn without_power_on_the_ground_nothing_is_planned_until_the_repair() {
    for (name, goal) in [("karst", SLOW[2].1), ("ilhas", crowded("ilhas"))] {
        let mut plane = open(Plane::Cegonha, name, Scenario::Livre);
        let mut command = auto(&plane);
        command.failure = true;
        plane.advance(command).unwrap();
        command.goal = goal;
        for _ in 0..100 {
            let frame = plane.advance(command).unwrap();
            assert!(plane.spent() == 0 && !plane.planning(), "{frame:?}");
            assert!(frame.pending && frame.phase == Phase::Landed, "{frame:?}");
        }
        // Reparado, verifica o percurso e, se não o houver, recusa logo com a razão.
        command.failure = false;
        let mut last = plane.frame();
        for _ in 0..40 {
            last = plane.advance(command).unwrap();
            assert!(plane.spent() <= MOST);
            if !last.pending {
                break;
            }
        }
        assert_eq!(
            (last.pending, last.verdict),
            (false, Verdict::Crowded),
            "{name}"
        );
    }
}

#[test]
fn a_pending_plan_accepts_stop_and_a_newer_destination() {
    let (name, goal, _) = SLOW[0];
    let mut plane = open(Plane::Cegonha, name, Scenario::Livre);
    let mut command = auto(&plane);
    let home = command.goal;
    command.goal = goal;
    let start = plane.advance(command).unwrap();
    assert!(plane.planning() && start.pending);
    command.stop = true;
    let stopped = plane.advance(command).unwrap();
    assert!(!plane.planning() && !stopped.pending && stopped.halted);
    command.stop = false;
    // O mais recente substitui o que estava a ser planeado.
    command.goal = [goal[0] - 1_000, goal[1]];
    plane.advance(command).unwrap();
    assert!(plane.planning());
    command.goal = [home[0] + 40_000, home[1]];
    let (_, most, frame) = decide(&mut plane, command);
    assert!(most <= MOST && frame.goal == command.goal, "{frame:?}");
    let site = [frame.site[0] as i32, frame.site[1] as i32];
    assert!(
        (site[0] - command.goal[0]).abs() < 45_000 && (site[1] - command.goal[1]).abs() < 45_000,
        "{frame:?}"
    );
}

#[test]
fn a_hop_and_a_refused_destination_leave_the_pending_one_being_planned() {
    let mut plane = open(Plane::Pelicano, "ilhas", Scenario::Livre);
    // Pouco trabalho por passo, para o plano ainda estar a meio quando o avião salta.
    plane.budget = 100;
    let mut command = auto(&plane);
    let wanted = plane.terrain.sea_gates[2];
    command.goal = wanted;
    assert!(plane.advance(command).unwrap().planning);
    let land = plane.terrain.start;
    command.goal = [(land.0 / 1000) as i32, (land.1 / 1000) as i32];
    let refused = plane.advance(command).unwrap();
    assert!(refused.planning && refused.pending && refused.verdict == Verdict::Land);
    // Um passo no ar não é voar. O contacto é o do passo anterior, por isso só conta no segundo.
    plane.place.2 += 0.8;
    plane.advance(command).unwrap();
    let mut last = plane.advance(command).unwrap();
    assert!(last.planning && plane.spent() == 0, "{last:?}");
    for _ in 0..400 {
        last = plane.advance(command).unwrap();
        if !last.planning {
            break;
        }
    }
    let gap = |axis: usize| (last.site[axis] - i64::from(wanted[axis])).abs();
    assert!(!last.planning && last.pending, "{last:?}");
    assert!(gap(0) < 75_000 && gap(1) < 75_000, "{last:?}");
    assert_eq!(last.verdict, Verdict::Land);
}

#[test]
fn a_plan_waits_for_the_plane_to_stop_and_starts_again_when_the_wind_changes() {
    let (name, goal, _) = SLOW[0];
    let run = |disturb: bool| {
        let mut plane = open(Plane::Cegonha, name, Scenario::Livre);
        let mut command = auto(&plane);
        command.goal = goal;
        let mut steps = 1;
        plane.advance(command).unwrap();
        while plane.planning() {
            if disturb && steps == 4 {
                plane.velocity.0 = 3.0;
                let moving = plane.advance(command).unwrap();
                assert!(moving.planning && plane.spent() == 0, "{moving:?}");
                command.wind = true;
                steps += 1;
            }
            plane.advance(command).unwrap();
            steps += 1;
            assert!(steps < 400);
        }
        steps
    };
    let (calm, disturbed) = (run(false), run(true));
    assert!(disturbed > calm + 3, "{calm} {disturbed}");
}

/// O planeamento aos bocados do hidroavião também não passa do orçamento.
#[test]
fn the_floatplane_plans_within_the_budget() {
    let mut most = 0;
    for k in 0..12 {
        let mut plane = open(Plane::Pelicano, "ilhas", Scenario::Livre);
        let mut command = auto(&plane);
        command.wind = k % 2 == 0;
        let edge = plane.terrain.limit / 1_000;
        let at = compass(k, 12) * (0.6 * edge as f64);
        command.goal = [at.0 as i32, at.1 as i32];
        most = most.max(decide(&mut plane, command).1);
    }
    println!("{most}");
    assert!(most <= MOST, "{most}");
}

/// A procura aos bocados dá as mesmas rotas que a procura de uma vez.
#[test]
fn the_sliced_search_gives_the_same_routes() {
    let worlds = ["costa", "serra", "karst", "ilhas"];
    let results = parallel(&worlds, |name| {
        let data = world(name).unwrap();
        let terrain = Terrain::load(data).unwrap();
        let closed = route::barred(&terrain, |_| false);
        // Uma chave só deste ensaio: as das sessões têm outros obstáculos.
        let mesh = Mesh::shared((data.as_ptr() as usize + 1, false), &terrain, &closed);
        let edge = terrain.limit as f64 * 0.9;
        let mut found = [0_u32; 3];
        for k in 0..12 {
            let at = |turn: i64, share: f64| {
                let p = compass(turn % 24, 24) * (share * edge);
                (p.0 as i64, p.1 as i64)
            };
            let from = at(k * 5, 0.25);
            let to = at(k * 7 + 3, [0.8, 0.45, 0.3, 0.27][k as usize % 4]);
            let whole = Route::plan_within(&terrain, &closed, from, to);
            let mut search = Search::new(&mesh, from, to, false);
            let sliced = loop {
                let mut left = 700;
                if let Some(route) = search.work(&mesh, &mut left) {
                    break route;
                }
            };
            assert_eq!(whole.complete, sliced.complete, "{name} {from:?} {to:?}");
            if whole.complete {
                assert_eq!(whole, sliced, "{name} {from:?} {to:?}");
            }
            let kind = match (whole.complete, whole.slack) {
                (false, _) => 0,
                (true, 0) => 1,
                (true, _) => 2,
            };
            found[kind] += 1;
        }
        println!("{name}: sem acesso, exatas e próximas {found:?}");
        found
    });
    for kind in 0..3 {
        assert!(results.iter().any(|found| found[kind] > 0), "{results:?}");
    }
}

#[cfg(windows)]
mod cpu {
    use super::*;
    use std::collections::BTreeMap;
    use std::time::Instant;

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetCurrentThread() -> isize;
        fn QueryThreadCycleTime(thread: isize, cycles: *mut u64) -> i32;
        fn GetCurrentProcess() -> *mut std::ffi::c_void;
        /// Os tempos vêm em centenas de nanossegundos.
        fn GetProcessTimes(
            process: *mut std::ffi::c_void,
            created: *mut u64,
            ended: *mut u64,
            kernel: *mut u64,
            user: *mut u64,
        ) -> i32;
    }

    fn cycles() -> u64 {
        let mut now = 0;
        // SAFETY: o pseudo identificador do próprio fio é sempre válido e `now` existe.
        unsafe { QueryThreadCycleTime(GetCurrentThread(), &mut now) };
        now
    }

    struct Clock {
        per_ms: f64,
        /// Por fase: pior passo em ms, unidades nele, passos acima de 25 ms e passos.
        worst: BTreeMap<String, (f64, u32, u64, u64)>,
    }

    impl Clock {
        fn new() -> Self {
            let (start, from) = (Instant::now(), cycles());
            while start.elapsed().as_millis() < 300 {}
            let per_ms = (cycles() - from) as f64 / (start.elapsed().as_secs_f64() * 1e3);
            Self {
                per_ms,
                worst: BTreeMap::new(),
            }
        }

        fn step(&mut self, what: &str, plane: &mut Seaplane, command: Command) -> Frame {
            let from = cycles();
            let frame = plane.advance(command).unwrap();
            let ms = (cycles() - from) as f64 / self.per_ms;
            let entry = self.worst.entry(what.to_string()).or_default();
            if ms > entry.0 {
                (entry.0, entry.1) = (ms, plane.spent());
            }
            entry.2 += u64::from(ms > 25.0);
            entry.3 += 1;
            // O planeamento no ar faz-se todo no passo, sem gastar unidades.
            if plane.spent() == 0 && plane.sought == frame.tick {
                let entry = self.worst.entry("no ar, um plano".into()).or_default();
                if ms > entry.0 {
                    entry.0 = ms;
                }
                entry.2 += u64::from(ms > 25.0);
                entry.3 += 1;
            }
            frame
        }

        fn run(&mut self, what: &str, plane: &mut Seaplane, command: Command, most: u32) {
            for tick in 0..most {
                let frame = self.step(what, plane, command);
                let over = matches!(frame.phase, Phase::Lost | Phase::Tipped)
                    || frame.phase == Phase::Landed && !frame.pending && !plane.planning();
                if over && tick > 40 {
                    break;
                }
            }
        }
    }

    /// Segundos de processador gastos por todos os fios do processo.
    fn processor() -> f64 {
        let (mut created, mut ended, mut kernel, mut user) = (0, 0, 0, 0);
        // SAFETY: o pseudo identificador do próprio processo é sempre válido e os destinos existem.
        unsafe {
            GetProcessTimes(
                GetCurrentProcess(),
                &mut created,
                &mut ended,
                &mut kernel,
                &mut user,
            )
        };
        (kernel + user) as f64 / 1e7
    }

    /// Tempo de relógio e de processador, porque a malha é calculada em vários fios.
    #[test]
    #[ignore = "medição: tempo de abertura de cada mundo, em release"]
    fn time_to_open_a_world() {
        for (kind, name) in [
            (Plane::Cegonha, "costa"),
            (Plane::Cegonha, "serra"),
            (Plane::Cegonha, "karst"),
            (Plane::Cegonha, "ilhas"),
            (Plane::Pelicano, "ilhas"),
        ] {
            let (from, used) = (Instant::now(), processor());
            open(kind, name, Scenario::Livre);
            println!(
                "{kind:?} {name}: {:.2} s de relógio, {:.2} s de processador",
                from.elapsed().as_secs_f64(),
                processor() - used
            );
        }
    }

    #[test]
    #[ignore = "medição: tempo de processador de um passo, em release e num só fio"]
    fn cpu_time_of_a_step() {
        let mut clock = Clock::new();
        let fleet = [
            (Plane::Cegonha, "costa"),
            (Plane::Cegonha, "serra"),
            (Plane::Cegonha, "karst"),
            (Plane::Cegonha, "ilhas"),
            (Plane::Pelicano, "ilhas"),
        ];
        for (kind, name) in fleet {
            let first = open(kind, name, Scenario::Livre);
            let edge = first.terrain.limit as f64 / 1e3;
            let label = |phase: &str| format!("{kind:?} {name} {phase}");
            // Muitos destinos a partir do arranque, até o pedido ficar decidido.
            for k in 0..96 {
                let mut plane = open(kind, name, Scenario::Livre);
                let mut command = auto(&plane);
                command.wind = k % 2 == 0;
                let share = [0.82, 0.62, 0.45, 0.3, 0.18, 0.08][k as usize % 6];
                let at = compass(k * 7 % 96, 96) * (share * edge);
                command.goal = [at.0 as i32, at.1 as i32];
                clock.step(&label("pedido"), &mut plane, command);
                while plane.planning() {
                    clock.step(&label("a planear"), &mut plane, command);
                }
                if k % 6 != 0 {
                    continue;
                }
                // Uma viagem, outro destino a meio dela e, nalgumas, paragem ou avaria.
                clock.run(&label("viagem"), &mut plane, command, 500);
                let next = compass(k * 5 % 96 + 3, 96) * (0.4 * edge);
                command.goal = [next.0 as i32, next.1 as i32];
                clock.run(&label("novo destino"), &mut plane, command, 700);
                match k % 24 {
                    0 => command.stop = true,
                    6 => command.failure = true,
                    12 => command.mode = Mode::Assist,
                    _ => {}
                }
                clock.run(
                    &label("paragem, avaria ou assistido"),
                    &mut plane,
                    command,
                    100,
                );
                (command.stop, command.mode) = (false, Mode::Auto);
                clock.run(&label("depois"), &mut plane, command, 9_000);
                command.failure = false;
                clock.run(&label("reparado"), &mut plane, command, 9_000);
            }
            // Avarias no ar, com e sem passagem pelo assistido, e sem motor no chão.
            for k in 0..16 {
                let mut plane = open(kind, name, Scenario::Salto);
                let mut command = auto(&plane);
                clock.run(&label("salto"), &mut plane, command, 200 + k * 60);
                command.failure = true;
                let next = compass(i64::from(k), 16) * (0.5 * edge);
                if k % 2 == 0 {
                    command.goal = [next.0 as i32, next.1 as i32];
                }
                if k % 4 >= 2 {
                    command.mode = Mode::Assist;
                    clock.run(&label("assistido sem motor"), &mut plane, command, 100);
                    command.mode = Mode::Auto;
                }
                if k % 8 >= 4 {
                    command.stop = true;
                }
                clock.run(&label("sem motor"), &mut plane, command, 3_000);
                command.stop = false;
                command.goal = [next.1 as i32, next.0 as i32];
                clock.run(&label("pedido sem motor"), &mut plane, command, 200);
            }
        }
        let mut most = 0.0_f64;
        let mut over = 0;
        for (what, (ms, spent, slow, steps)) in &clock.worst {
            println!(
                "{what}: pior {ms:.1} ms ({spent} unidades), {slow} acima de 25 ms em {steps}"
            );
            most = most.max(*ms);
            over += slow;
        }
        println!("pior passo {most:.1} ms, {over} acima de 25 ms");
    }
}
