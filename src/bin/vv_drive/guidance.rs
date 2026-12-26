//! Condução autónoma recreativa. Recebe apenas observações, que nesta sessão são exatas.
//! Não é o controlador DominantAxis do laboratório nem serve de evidência sobre ele.
use super::fixed::{PPM, TURN, bearing, hypot, sin, wrap};
use super::terrain::Terrain;
use super::vehicle::{
    BODY_OFFSET, BODY_RADIUS, Contact, Demand, MAX_CURVATURE, PIVOT_SPEED, Vehicle,
};
use serde::Serialize;

const CRUISE: i64 = 2_200_000;
const CRAWL: i64 = 350_000;
const BACKING: i64 = 900_000;
const SLOWING: i64 = 1_100_000;
const HORIZON: i64 = 10_000_000;
const STRIDE: i64 = 750_000;
pub const ARRIVAL: i64 = 500_000;
/// Folga exigida entre o centro do veículo e uma pedra.
pub const BERTH: i64 = 2_100_000;
/// Desvios avaliados em relação ao rumo do destino, em graus.
const OFFSETS: [i64; 13] = [0, 12, -12, 25, -25, 40, -40, 60, -60, 85, -85, 115, -115];
const SLIP_LIMIT: i64 = 350_000;
const TICK_SLIP: u32 = 8;
const TICK_HOLD: u32 = 12;
const TICK_BACK: u32 = 18;
const TICK_RESUME: u32 = 20;
const TICK_AVOID: u32 = 80;
/// Procura de saída: falhas sem sair do mesmo sítio, rumos avaliados e distância a ganhar.
const FAILURES: u32 = 3;
const EXITS: usize = 24;
const EXIT_REACH: i64 = 6_000_000;
const EXIT_GAIN: i64 = 4_000_000;
const TICK_EXIT: u32 = 200;
/// Passos sem rodar nem avançar até desistir de um rumo de saída. Encostado a uma pedra,
/// o contacto repete-se a cada passo e não basta para desistir.
const TICK_STILL: u32 = 15;
/// Sem se aproximar do destino durante 90 s, procura outra saída.
const TICK_IDLE: u32 = 900;
const PROGRESS: i64 = 2_000_000;
/// Sem saída, espera parado antes de voltar a tentar.
const TICK_WAIT: u32 = 100;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Phase {
    /// O condutor tem o comando.
    #[default]
    Driver,
    Cruise,
    Align,
    Hold,
    Back,
    Resume,
    /// Procura um rumo livre depois de falhas repetidas no mesmo sítio.
    Escape,
    /// Não encontrou saída. Espera antes de voltar a tentar.
    Stuck,
    Arrived,
}

#[derive(Clone, Copy, Debug)]
pub struct Path {
    pub heading: i64,
    /// Exigência do terreno. A partir de 1 000 000 o troço é considerado intransponível.
    pub hazard: i64,
    pub free: i64,
}

pub struct Observation {
    pub place: (i64, i64),
    pub distance: i64,
    /// Fração das acelerações nominais que o solo e a gravidade permitem.
    pub pace: i64,
    pub bearing: i64,
    pub tolerance: i64,
    pub yaw: i64,
    pub speed: i64,
    pub slip: i64,
    pub blocked: bool,
    pub ahead: Path,
    pub paths: [Path; OFFSETS.len()],
    /// Distância livre em cada rumo de saída. Só é medida durante a procura.
    pub exits: Option<[i64; EXITS]>,
}

fn exit_heading(index: usize) -> i64 {
    TURN / EXITS as i64 * index as i64
}

/// Declive que o veículo consegue subir. Diminui na areia.
pub fn climbable(terrain: &Terrain, x: i64, y: i64) -> i64 {
    // Em solos muito escorregadios, como o gelo, a aderência acaba antes do binário.
    let loose = terrain.sand(x, y);
    let [crust, sand] = terrain.soil.grip;
    let grip = crust + (sand - crust) * loose / PPM;
    (480_000 - 190_000 * loose / PPM).min(grip * 7 / 10)
}

/// Exigência do terreno num ponto e num rumo. A partir de 1 000 000 é intransponível.
pub fn demand(terrain: &Terrain, (x, y): (i64, i64), (s, c): (i64, i64)) -> i64 {
    if terrain.afloat {
        return 0;
    }
    let at = |along: i64, right: i64| {
        terrain.height(
            x + (along * s + right * c) / PPM,
            y + (along * c - right * s) / PPM,
        )
    };
    let grade = (at(1_100_000, 0) - at(-1_100_000, 0)) * PPM / 2_200_000;
    let cross = (at(0, 1_100_000) - at(0, -1_100_000)).abs() * PPM / 2_200_000;
    let climb = climbable(terrain, x, y);
    let hazard = (grade.max(-grade * 2 / 3) * PPM / climb).max(cross * PPM / 420_000);
    hazard * terrain.effort / PPM
}

fn inspect(terrain: &Terrain, vehicle: &Vehicle, heading: i64, reach: i64) -> Path {
    let (s, c) = (sin(heading), sin(heading + TURN / 4));
    let (mut hazard, mut distance) = (0, STRIDE);
    while distance <= reach {
        let (x, y) = (
            vehicle.x + distance * s / PPM,
            vehicle.y + distance * c / PPM,
        );
        let step = demand(terrain, (x, y), (s, c));
        let outside = x.abs().max(y.abs()) > terrain.limit;
        if step >= PPM || outside || terrain.clearance(x, y) < BERTH {
            return Path {
                heading,
                hazard: PPM,
                free: distance - STRIDE,
            };
        }
        hazard = hazard.max(step);
        distance += STRIDE;
    }
    Path {
        heading,
        hazard,
        free: reach,
    }
}

/// Distância que o corpo do veículo percorre num rumo sem tocar em pedras, declives ou limites.
fn exit(terrain: &Terrain, vehicle: &Vehicle, heading: i64) -> i64 {
    let (s, c) = (sin(heading), sin(heading + TURN / 4));
    let reach = |distance: i64| {
        [BODY_OFFSET, -BODY_OFFSET]
            .map(|o| {
                let along = distance + o;
                terrain.clearance(vehicle.x + along * s / PPM, vehicle.y + along * c / PPM)
            })
            .into_iter()
            .min()
            .unwrap_or(0)
            - BODY_RADIUS
    };
    let mut free = 0;
    while free < EXIT_REACH {
        let next = free + STRIDE / 3;
        let (x, y) = (vehicle.x + next * s / PPM, vehicle.y + next * c / PPM);
        // Tal como no veículo, encostado a uma pedra só é livre o que aumenta a folga.
        let touches = reach(next) < 0.min(reach(free));
        // Para sair só conta o que impede o avanço: a inclinação lateral é aceite.
        let climb = (terrain.height(x + 1_100 * s / 1_000, y + 1_100 * c / 1_000)
            - terrain.height(x - 1_100 * s / 1_000, y - 1_100 * c / 1_000))
            * PPM
            / 2_200_000;
        if touches || x.abs().max(y.abs()) > terrain.limit || climb >= climbable(terrain, x, y) {
            break;
        }
        free = next;
    }
    free
}

/// `aim` é o ponto a seguir e `ahead` o caminho que falta depois dele. Sem rota planeada,
/// `aim` é o destino e não falta nada. `slack` é a tolerância mínima na chegada.
pub fn observe(
    terrain: &Terrain,
    vehicle: &Vehicle,
    goal: (i64, i64),
    (aim, ahead): ((i64, i64), i64),
    slack: i64,
    searching: bool,
) -> Observation {
    let (dx, dy) = (aim.0 - vehicle.x, aim.1 - vehicle.y);
    let distance = hypot(dx, dy) + ahead;
    let direction = bearing(dx, dy);
    // Um destino junto a uma pedra considera-se atingido na margem segura.
    let margin = (BERTH + STRIDE - terrain.clearance(goal.0, goal.1)).max(slack);
    let tolerance = ARRIVAL + margin;
    let reach = HORIZON.min((distance - margin).max(STRIDE));
    Observation {
        place: (vehicle.x, vehicle.y),
        distance,
        pace: terrain.pace,
        bearing: direction,
        tolerance,
        yaw: vehicle.yaw,
        speed: vehicle.speed,
        slip: vehicle.slip,
        blocked: vehicle.contact != Contact::Free,
        ahead: inspect(terrain, vehicle, vehicle.yaw, 5_000_000),
        paths: OFFSETS.map(|o| {
            inspect(
                terrain,
                vehicle,
                (direction + o * PPM).rem_euclid(TURN),
                reach,
            )
        }),
        exits: searching.then(|| std::array::from_fn(|i| exit(terrain, vehicle, exit_heading(i)))),
    }
}

/// Compromisso com um rumo de saída: roda até ao rumo e só depois avança.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Exit {
    heading: i64,
    turn: i64,
    flipped: bool,
    from: Option<(i64, i64)>,
    /// Última posição e rumo com movimento visível, e passos desde então.
    mark: ((i64, i64), i64),
    still: u32,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Guidance {
    pub phase: Phase,
    pub attempts: u32,
    ticks: u32,
    slipping: u32,
    heading: Option<i64>,
    avoid: Option<(i64, u32)>,
    /// Onde começaram as falhas, quantas houve e que rumos de saída já falharam.
    origin: Option<(i64, i64)>,
    failures: u32,
    tried: u32,
    exit: Option<Exit>,
    /// Menor distância ao destino e passos desde que melhorou.
    nearest: Option<i64>,
    idle: u32,
    /// Procuras por falta de progresso desde a última aproximação.
    laps: u32,
}

impl Guidance {
    pub fn release(&mut self) {
        *self = Self::default();
    }

    /// Um destino novo anula a escolha de rumo e a memória do troço evitado.
    pub fn retarget(&mut self) {
        self.heading = None;
        self.avoid = None;
        self.origin = None;
        self.exit = None;
        self.nearest = None;
        self.laps = 0;
        if matches!(self.phase, Phase::Arrived | Phase::Escape | Phase::Stuck) {
            self.enter(Phase::Cruise);
        }
    }

    pub fn searching(&self) -> bool {
        self.phase == Phase::Escape && self.exit.is_none()
    }

    /// Regista uma falha. Repetidas no mesmo sítio, levam à procura de uma saída.
    fn fail(&mut self, seen: &Observation) {
        self.attempts += 1;
        self.exit = None;
        // Patinar em terreno fácil é falta de aderência e não falta de saída.
        if !seen.blocked && seen.ahead.hazard < PPM / 2 {
            self.enter(Phase::Hold);
            return;
        }
        let near = |(x, y): (i64, i64)| hypot(seen.place.0 - x, seen.place.1 - y) < EXIT_GAIN;
        if self.origin.is_some_and(near) {
            self.failures += 1;
        } else {
            self.origin = Some(seen.place);
            self.failures = 1;
            self.tried = 0;
        }
        self.enter(if self.failures >= FAILURES {
            Phase::Escape
        } else {
            Phase::Hold
        });
    }

    /// Um passo da procura de saída. Devolve `None` quando o veículo já se afastou.
    fn escape(&mut self, seen: &Observation) -> Option<Demand> {
        let stop = Demand {
            slowing: SLOWING,
            ..Demand::default()
        };
        let Some(mut exit) = self.exit else {
            let Some(exits) = seen.exits else {
                return Some(stop);
            };
            let cost = |i: &usize| {
                wrap(exit_heading(*i) - seen.bearing).abs() / PPM
                    + 400 * (EXIT_REACH - exits[*i]) / EXIT_REACH
            };
            let best = (0..EXITS)
                .filter(|i| self.tried >> i & 1 == 0 && exits[*i] >= 2 * STRIDE)
                .min_by_key(cost);
            let Some(index) = best else {
                self.enter(Phase::Stuck);
                return Some(stop);
            };
            self.tried |= 1 << index;
            self.ticks = 0;
            self.exit = Some(Exit {
                heading: exit_heading(index),
                turn: wrap(exit_heading(index) - seen.yaw).signum(),
                flipped: false,
                from: None,
                mark: (seen.place, seen.yaw),
                still: 0,
            });
            return Some(stop);
        };
        let (place, yaw) = exit.mark;
        let moved = hypot(seen.place.0 - place.0, seen.place.1 - place.1) > 100_000;
        if moved || wrap(seen.yaw - yaw).abs() > 2 * PPM {
            (exit.mark, exit.still) = ((seen.place, seen.yaw), 0);
        } else {
            exit.still += 1;
        }
        // Depois de rodar, o alinhamento das rodas demora cerca de um segundo.
        let patience = if exit.from.is_some() { 3 } else { 1 };
        let halted = exit.still >= TICK_STILL * patience;
        let error = wrap(exit.heading - seen.yaw);
        let Some(from) = exit.from else {
            if halted && exit.flipped {
                self.fail(seen);
                return Some(stop);
            }
            if halted {
                // Roda para o outro lado se o corpo estiver preso.
                exit.turn = -exit.turn;
                (exit.flipped, exit.still) = (true, 0);
            }
            if error.abs() < 3 * PPM {
                (exit.from, exit.still) = (Some(seen.place), 0);
            }
            self.exit = Some(exit);
            if exit.from.is_some() || seen.speed.abs() >= PIVOT_SPEED {
                return Some(stop);
            }
            let pace = (error.abs() / 25).clamp(180_000, PPM);
            return Some(Demand {
                pivot: exit.turn * pace,
                ..stop
            });
        };
        self.exit = Some(exit);
        if halted {
            self.fail(seen);
            return Some(stop);
        }
        if hypot(seen.place.0 - from.0, seen.place.1 - from.1) >= EXIT_GAIN {
            self.exit = None;
            return None;
        }
        Some(Demand {
            speed: BACKING,
            slowing: SLOWING,
            curvature: (error * 1_745 / 100_000).clamp(-MAX_CURVATURE, MAX_CURVATURE),
            pivot: 0,
        })
    }

    fn enter(&mut self, phase: Phase) {
        self.phase = phase;
        self.ticks = 0;
        self.slipping = 0;
    }

    pub fn decide(&mut self, seen: &Observation) -> Demand {
        if self.phase == Phase::Driver {
            self.enter(Phase::Cruise);
        }
        self.ticks += 1;
        self.slipping = if seen.slip > SLIP_LIMIT {
            self.slipping + 1
        } else {
            0
        };
        self.avoid = self.avoid.and_then(|(h, t)| (t > 0).then(|| (h, t - 1)));
        let stop = Demand {
            slowing: SLOWING,
            ..Demand::default()
        };

        self.idle += 1;
        if self.nearest.is_none_or(|d| seen.distance < d - PROGRESS) {
            self.nearest = Some(seen.distance);
            self.idle = 0;
            self.laps = 0;
        }
        if self.idle >= TICK_IDLE && matches!(self.phase, Phase::Cruise | Phase::Align) {
            self.idle = 0;
            self.attempts += 1;
            self.tried = 0;
            self.laps += 1;
            // Depois de duas procuras sem se aproximar, para e avisa em vez de andar às voltas.
            self.enter(if self.laps > 2 {
                Phase::Stuck
            } else {
                Phase::Escape
            });
            return stop;
        }

        match self.phase {
            Phase::Hold if self.ticks < TICK_HOLD => return stop,
            Phase::Hold => self.enter(Phase::Back),
            Phase::Back if self.slipping >= TICK_SLIP => {
                self.fail(seen);
                return stop;
            }
            Phase::Back if seen.blocked || self.ticks >= TICK_BACK => self.enter(Phase::Resume),
            Phase::Stuck if self.ticks < TICK_WAIT => return stop,
            Phase::Stuck => {
                self.origin = None;
                if self.laps > 2 {
                    self.enter(Phase::Escape);
                    return stop;
                }
                self.enter(Phase::Cruise);
            }
            Phase::Escape if self.slipping >= TICK_SLIP || self.ticks >= TICK_EXIT => {
                self.fail(seen);
                return stop;
            }
            Phase::Escape => match self.escape(seen) {
                Some(demand) => return demand,
                None => self.enter(Phase::Cruise),
            },
            Phase::Arrived if seen.distance <= seen.tolerance + ARRIVAL => return stop,
            _ => {}
        }
        if self.phase == Phase::Back {
            return Demand {
                speed: -BACKING,
                slowing: SLOWING,
                ..Demand::default()
            };
        }
        if self.slipping >= TICK_SLIP || seen.blocked {
            self.avoid = Some((seen.yaw, TICK_AVOID));
            self.fail(seen);
            return stop;
        }
        if seen.distance <= seen.tolerance {
            self.attempts = 0;
            self.heading = None;
            self.enter(Phase::Arrived);
            return stop;
        }
        if self.phase == Phase::Resume && self.ticks >= TICK_RESUME {
            self.attempts = 0;
            self.enter(Phase::Cruise);
        }

        let path = self.choose(seen);
        self.heading = Some(path.heading);
        let error = wrap(path.heading - seen.yaw);
        let turn = error.abs() / PPM;
        // Histerese: começa a rodar no lugar acima de 50° e termina abaixo de 6°.
        if turn > 50 || (self.phase == Phase::Align && turn > 6) {
            if self.phase != Phase::Align && self.phase != Phase::Resume {
                self.enter(Phase::Align);
            }
            if seen.speed.abs() >= PIVOT_SPEED {
                return stop;
            }
            let pace = (error.abs() / 25).clamp(180_000, PPM);
            return Demand {
                pivot: error.signum() * pace,
                ..stop
            };
        }
        if self.phase == Phase::Align || self.phase == Phase::Arrived {
            self.enter(Phase::Cruise);
        }
        let brake = |distance: i64| {
            (2 * (SLOWING * seen.pace / PPM * 6 / 10) / 1000 * (distance.max(0) / 1000)).isqrt()
                * 1000
        };
        let speed = (CRUISE * (100 - turn) / 100 * (PPM - path.hazard / 2) / PPM)
            .min(brake(seen.distance - seen.tolerance / 2))
            .min(brake(seen.ahead.free))
            .max(CRAWL);
        let curvature = (error * 1_745 / 100_000).clamp(-MAX_CURVATURE, MAX_CURVATURE);
        Demand {
            speed,
            slowing: SLOWING,
            curvature,
            pivot: 0,
        }
    }

    fn choose(&self, seen: &Observation) -> Path {
        let cost = |path: &Path| {
            let gap = |h: i64| wrap(path.heading - h).abs() / 1000;
            let mut cost = gap(seen.bearing) + gap(seen.yaw) / 5;
            cost += 45_000 * (path.hazard / 1000).pow(2) / PPM;
            if path.hazard >= PPM {
                cost += 60_000 + 140_000 * (HORIZON - path.free) / HORIZON;
            }
            if let Some(heading) = self.heading {
                cost += gap(heading) / 4;
            }
            if self.avoid.is_some_and(|(h, _)| gap(h) < 30_000) {
                cost += 70_000;
            }
            cost
        };
        *seen
            .paths
            .iter()
            .min_by_key(|path| cost(path))
            .expect("há sempre candidatos")
    }
}
