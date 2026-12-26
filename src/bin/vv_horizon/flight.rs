//! Voo e aterragem recreativos: corpo rígido, quatro pernas com mola, amortecedor e atrito.
//! Não é o modelo M9 do `vv-rocket`, não usa ruído nem gerador pseudoaleatório e não foi
//! validado. O impulso é escolhido em função da gravidade de cada mundo.
//!
//! `craft` descreve os veículos, `pilot` a missão e os modos de comando e `aero` o ar, a asa
//! basculante e o dirigível.
mod aero;
mod craft;
mod heli;
mod pilot;
mod skydive;

use super::fixed::{PPM, TURN, bearing, cos, sin};
use super::session::Mode;
use super::terrain::{Terrain, header};
use super::vector::{Q, V};
pub use craft::{Build, Craft};
use serde::{Deserialize, Serialize};

pub const MAX_TICKS: u32 = 18_000;
const SUBSTEPS: u32 = 20;
const DT: f64 = 0.0025;
const TICK: f64 = 0.05;
/// Fração do amortecimento crítico das pernas.
const LEG_DAMPING: f64 = 0.55;
const MIN_THROTTLE: f64 = 0.12;
const GIMBAL: f64 = 0.14;
const RCS: f64 = 0.30;
const EXHAUST: f64 = 3100.0;
/// Fração do impulso que resta com a falha injetada.
const FAILED: f64 = 0.55;
const CEILING: f64 = 600.0;
/// Fração do depósito reposta por segundo com o veículo pousado.
const REFILL: f64 = 0.05;
/// Declive, em tangente, que o piloto automático aceita sem procurar outro local.
const EASY_SLOPE: f64 = 0.105;
/// Impulsão do dirigível amarrado, com o gás aliviado e as ventoinhas a calcar o trem.
const MOORED: f64 = -0.6;
/// Massa de ar arrastada pelo invólucro, que só conta na inércia da translação.
const ADDED_MASS: f64 = 1.6;
/// Velocidade de rotação das naceles do Garça, em radianos por segundo.
const NACELLE: f64 = 0.5;

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Scenario {
    Descida,
    Encosta,
    Salto,
    /// Pousado na partida, sem destino até ser pedido um.
    Livre,
}

/// `lean` é o pedido de inclinação ou de velocidade horizontal (este, norte) em milésimos.
#[derive(Clone, Copy, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Command {
    pub mode: Mode,
    pub lean: [i32; 2],
    pub lift: i32,
    pub turn: i32,
    pub legs: bool,
    /// Destino pedido. É avaliado uma vez sempre que muda, e pode ser recusado.
    pub goal: [i32; 2],
    /// Pousa no ponto indicado, mesmo que seja inclinado.
    pub exact: bool,
    pub failure: bool,
    pub wind: bool,
    /// Desiste do destino e pousa no solo seguro mais perto do ponto onde consegue parar.
    #[serde(default)]
    pub stop: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Phase {
    Pilot,
    Ascent,
    Transit,
    Final,
    /// A navegar na água, só no hidroavião.
    Taxi,
    Landed,
    Tipped,
    Lost,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Cause {
    None,
    Failure,
    Fuel,
    Hard,
    Slide,
    Edge,
    /// Pousou dentro de água.
    Water,
}

/// Resultado do último pedido de destino.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Verdict {
    None,
    Accepted,
    /// Aceite, com o local de pouso deslocado para solo mais seguro.
    Moved,
    /// Recusado: não há perto solo que segure o veículo.
    Steep,
    /// Recusado em voo: o que resta não chega para lá ir. Pousado, o veículo reabastece.
    Range,
    /// Recusado: nem com o depósito cheio lá chegaria.
    Far,
    /// Recusado: o solo serve, mas não há espaço entre pedras, encostas e o limite da área.
    Crowded,
    /// Recusado: é água, sem margem firme por perto.
    Water,
    /// Recusado: é terra, e o hidroavião só pousa na água.
    Land,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Foot {
    Stowed,
    Air,
    Ground,
    Slide,
    Broken,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct Frame {
    pub tick: u32,
    pub place: [i64; 3],
    pub attitude: [i64; 4],
    pub velocity: [i64; 3],
    pub spin: [i64; 3],
    pub throttle: i64,
    pub gimbal: [i64; 2],
    pub fuel: i64,
    pub legs: i64,
    /// Compressão de cada perna em milímetros.
    pub stroke: [i64; 4],
    pub feet: [Foot; 4],
    /// Altura do pé mais baixo acima do terreno.
    pub height: i64,
    pub mode: Mode,
    pub phase: Phase,
    pub cause: Cause,
    pub goal: [i32; 2],
    /// Último destino aceite. Sem destino por cumprir, o local de recurso em uso.
    pub site: [i64; 2],
    /// Declive do local em milésimos (tangente).
    pub slope: i64,
    /// Margem estática até tombar, em milésimos (tangente). -1 sem três apoios.
    pub margin: i64,
    /// Velocidade vertical e horizontal no primeiro contacto, em mm/s.
    pub touch: [i64; 2],
    pub failure: bool,
    pub wind: [i64; 2],
    pub verdict: Verdict,
    /// Há um destino aceite por alcançar.
    pub pending: bool,
    /// Fração do depósito, em milésimos, estimada até ao destino. 0 sem destino.
    pub need: i64,
    /// Ângulo das naceles ou das ventoinhas, de 0 (para cima) a 1000 (para a frente).
    pub tilt: i64,
    /// Local para onde o piloto automático se desvia, sem ser o destino pedido.
    pub detour: Option<[i64; 2]>,
    /// O destino foi abandonado a pedido e o veículo pousa em `site`.
    pub halted: bool,
    /// Desde a última descolagem: maior compressão de cada perna em milímetros, inclinação no
    /// primeiro contacto (tangente, milésimos) e maior velocidade de choque do casco em mm/s.
    pub peak: [i64; 4],
    pub lean: i64,
    pub struck: i64,
    /// Há um pedido ainda a ser planeado, nem aceite nem recusado. Só sai no texto quando é
    /// verdade, para as gravações sem ele ficarem iguais.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub planning: bool,
}

#[derive(Deserialize)]
struct Scene {
    air_g_m3: f64,
    wind_mm_s: [f64; 2],
    sites: Vec<Site>,
}

#[derive(Deserialize)]
struct Site {
    x: f64,
    y: f64,
}

#[derive(Clone, Copy)]
struct Leg {
    anchor: Option<V>,
    stroke: f64,
    state: Foot,
}

pub struct Flight {
    pub craft: Craft,
    pub terrain: Terrain,
    pub build: Build,
    pub place: V,
    pub velocity: V,
    pub attitude: Q,
    pub spin: V,
    air: f64,
    breeze: V,
    wind: V,
    gravity: f64,
    fuel: f64,
    throttle: f64,
    demand: f64,
    /// Desaceleração prevista pelo perfil de descida, somada ao pedido.
    lead: f64,
    /// Desaceleração horizontal prevista pelo perfil de travagem.
    feed: V,
    /// Rotação pedida em torno do eixo vertical do corpo, em rad/s.
    yaw: f64,
    /// Seno e cosseno do ângulo atual e pedido das naceles.
    nacelle: (f64, f64),
    aimed: (f64, f64),
    /// Força atual e pedida das ventoinhas do dirigível, no referencial do mundo.
    push: V,
    wanted: V,
    /// Fração do peso sustentada pelo gás.
    buoyancy: f64,
    gimbal: V,
    deployed: f64,
    legs: [Leg; 4],
    hull: [Option<V>; 8],
    impact: f64,
    touch: [f64; 2],
    peak: [f64; 4],
    lean: f64,
    struck: f64,
    halted: bool,
    /// Queda de barriga: fase, abertura dos flapes e rumo do nariz.
    dive: skydive::Dive,
    flaps: f64,
    nose: V,
    /// Rotação do rotor do helicóptero, em fração da nominal.
    whirling: f64,
    airborne: bool,
    /// Motor cortado depois do pouso. Só um comando novo o volta a ligar.
    shut: bool,
    calm: u32,
    loaded: u32,
    mode: Mode,
    phase: Phase,
    cause: Cause,
    goal: [i32; 2],
    site: V,
    slope: f64,
    exact: bool,
    verdict: Verdict,
    /// Último objetivo não recusado e o seu resultado.
    kept: ([i32; 2], Verdict),
    pending: bool,
    /// Local de recurso do piloto automático, sem pedido do utilizador.
    divert: Option<V>,
    failed: bool,
    tick: u32,
}

fn diagonal(index: usize) -> (f64, f64) {
    const D: f64 = std::f64::consts::FRAC_1_SQRT_2;
    [(D, D), (-D, D), (-D, -D), (D, -D)][index]
}

/// Direção `index` de `count`, com a tabela inteira de senos do motor.
fn direction(index: i64, count: i64) -> V {
    let angle = TURN / count * index;
    V(
        sin(angle) as f64 / PPM as f64,
        cos(angle) as f64 / PPM as f64,
        0.0,
    )
}

fn ground(terrain: &Terrain, x: f64, y: f64) -> f64 {
    terrain.height((x * 1e6) as i64, (y * 1e6) as i64) as f64 / 1e6
}

/// Dentro de água.
fn wet(terrain: &Terrain, at: V) -> bool {
    terrain.shore((at.0 * 1e6) as i64, (at.1 * 1e6) as i64) < 0
}

fn normal(terrain: &Terrain, x: f64, y: f64) -> V {
    const REACH: f64 = 0.4;
    V(
        ground(terrain, x - REACH, y) - ground(terrain, x + REACH, y),
        ground(terrain, x, y - REACH) - ground(terrain, x, y + REACH),
        2.0 * REACH,
    )
    .unit()
}

/// Declive médio sob os pés e irregularidade do local.
fn footing(terrain: &Terrain, build: &Build, at: V) -> (f64, f64) {
    let feet = [0, 1, 2, 3].map(|i| {
        let (x, y) = diagonal(i);
        ground(terrain, at.0 + x * build.foot, at.1 + y * build.foot)
    });
    let [a, b, c, d] = feet;
    // Cada lado soma dois pés, a r/√2 do eixo.
    let span = 2.0 * std::f64::consts::SQRT_2 * build.foot;
    let slope = V((a + d - b - c) / span, (a + b - c - d) / span, 0.0).length();
    let middle = ground(terrain, at.0, at.1);
    let twist = (a + c - b - d).abs() / 2.0;
    (slope, twist + (middle - (a + b + c + d) / 4.0).max(0.0))
}

/// Maior declive em que o veículo fica de pé, com folga para tombar e para escorregar.
fn steepest(terrain: &Terrain, build: &Build) -> f64 {
    let [crust, sand] = terrain.soil.grip;
    let grip = crust.min(sand) as f64 / 1e6;
    let lean = build.foot * std::f64::consts::FRAC_1_SQRT_2 / (build.centre + build.drop);
    (0.75 * grip).min(0.45 * lean).min(0.28)
}

/// O solo sob os pés segura o veículo. Com três pés no solo, a inclinação soma a irregularidade
/// ao declive médio.
fn level(build: &Build, slope: f64, rough: f64, steepest: f64) -> bool {
    slope + rough / build.foot < steepest && rough < 0.1 + 0.05 * build.foot
}

/// Sem local junto a `goal`: se o solo aí serve, o que falta é espaço.
fn cramped(terrain: &Terrain, build: &Build, goal: V) -> bool {
    let (slope, rough) = footing(terrain, build, goal);
    level(build, slope, rough, steepest(terrain, build))
}

/// Local de pouso junto a `goal`, o seu declive e se o solo aí segura o veículo.
fn suitable(
    terrain: &Terrain,
    build: &Build,
    craft: Craft,
    goal: V,
    exact: bool,
) -> (V, f64, bool) {
    let limit = terrain.limit as f64 / 1e6 - build.foot - 2.0;
    // O invólucro do dirigível e os rotores do Garça passam muito além das pernas e não podem
    // tocar numa encosta.
    let room = |at: V| {
        let (reach, rise) = match craft {
            Craft::Dirigivel => ([7.0, 12.0], 2.2),
            Craft::Garca => ([5.0, 7.5], 2.2),
            Craft::Libelinha => ([4.0, 6.0], 1.8),
            _ => return true,
        };
        (0..8).all(|i| {
            reach.iter().all(|far| {
                let p = at + direction(i, 8) * *far;
                ground(terrain, p.0, p.1) - ground(terrain, at.0, at.1) < rise
            })
        })
    };
    let clear = |at: V| {
        let gap = terrain.clearance((at.0 * 1e6) as i64, (at.1 * 1e6) as i64) as f64 / 1e6;
        gap > build.foot + 1.0 && at.0.abs().max(at.1.abs()) < limit && room(at)
    };
    let (slope, rough) = footing(terrain, build, goal);
    let steepest = steepest(terrain, build);
    // Junto a um degrau, um desvio pequeno na descida poria um pé fora do patamar.
    let around = |at: V| {
        (0..4)
            .map(|i| footing(terrain, build, at + direction(i, 4) * 1.5).0)
            .fold(0.0, f64::max)
    };
    let firm = |at: V| {
        let (slope, rough) = footing(terrain, build, at);
        level(build, slope, rough, steepest) && around(at) < 1.5 * steepest
    };
    if (exact && firm(goal) && clear(goal)) || (slope < EASY_SLOPE && rough < 0.5 && clear(goal)) {
        return (goal, slope, true);
    }
    if exact {
        // O ponto pedido faria o veículo tombar ou escorregar: usa o mais próximo que o segura.
        for ring in 1..=15 {
            for index in 0..16 {
                let at = goal + direction(index, 16) * (f64::from(ring) * 3.0);
                if firm(at) && clear(at) {
                    return (at, footing(terrain, build, at).0, true);
                }
            }
        }
    }
    let mut best = (f64::MAX, goal, slope);
    // O melhor dos locais firmes, para quando o de menor custo não o é.
    let mut held: Option<(f64, V, f64)> = None;
    for ring in 1..=15 {
        for index in 0..16 {
            let at = goal + direction(index, 16) * (f64::from(ring) * 3.0);
            let (slope, rough) = footing(terrain, build, at);
            let cost = slope.max(0.6 * around(at)) * 100.0 + rough * 12.0 + f64::from(ring) * 0.45;
            let better = held.is_none_or(|(least, ..)| cost < least);
            if (cost < best.0 || better) && clear(at) {
                if cost < best.0 {
                    best = (cost, at, slope);
                }
                if better && firm(at) {
                    held = Some((cost, at, slope));
                }
            }
        }
    }
    if firm(best.1) && clear(best.1) {
        (best.1, best.2, true)
    } else if let Some((_, at, slope)) = held {
        (at, slope, true)
    } else {
        (best.1, best.2, false)
    }
}

impl Flight {
    pub fn open(
        data: &'static [u8],
        craft: Craft,
        scenario: Scenario,
    ) -> Result<Self, &'static str> {
        const INVALID: &str = "Mundo sem dados de voo.";
        let terrain = Terrain::load(data)?;
        let text = header(data).ok_or(INVALID)?;
        let scene: Scene = serde_json::from_slice(text).map_err(|_| INVALID)?;
        let [flat, lean] = scene.sites.as_slice() else {
            return Err(INVALID);
        };
        let gravity = terrain.gravity as f64 / 1e6;
        let air = scene.air_g_m3 / 1e3;
        let build = craft.fitted(air, gravity)?;
        let chosen = if scenario == Scenario::Encosta {
            lean
        } else {
            flat
        };
        let start = V(
            terrain.start.0 as f64 / 1e6,
            terrain.start.1 as f64 / 1e6,
            0.0,
        );
        let goal = if scenario == Scenario::Livre {
            start
        } else {
            V(chosen.x / 1e3, chosen.y / 1e3, 0.0)
        };
        let limit = terrain.limit as f64 / 1e6 - 12.0;
        let rest = build.centre + build.drop;
        let (place, velocity) = match scenario {
            Scenario::Descida => {
                let at = V(
                    (goal.0 - 80.0).clamp(-limit, limit),
                    (goal.1 - 58.0).clamp(-limit, limit),
                    0.0,
                );
                // Um veículo que flutua desce devagar.
                let spare = (build.thrust - 1.0).max(0.02);
                let pace = (0.35 * spare * gravity * 2.0 * 230.0).sqrt();
                (
                    V(at.0, at.1, ground(&terrain, at.0, at.1) + rest + 230.0),
                    V(0.22 * pace, 0.16 * pace, -0.6 * pace),
                )
            }
            Scenario::Encosta => (
                V(
                    goal.0 - 14.0,
                    goal.1 - 10.0,
                    ground(&terrain, goal.0, goal.1) + rest + 85.0,
                ),
                V(0.0, 0.0, -2.0),
            ),
            Scenario::Salto | Scenario::Livre => {
                let highest = (0..4)
                    .map(|i| {
                        let (a, b) = diagonal(i);
                        ground(&terrain, start.0 + a * build.foot, start.1 + b * build.foot)
                    })
                    .fold(f64::MIN, f64::max);
                (V(start.0, start.1, highest + rest), V::default())
            }
        };
        let grounded = matches!(scenario, Scenario::Salto | Scenario::Livre);
        let mut flight = Self {
            craft,
            air,
            breeze: V(scene.wind_mm_s[0] / 1e3, scene.wind_mm_s[1] / 1e3, 0.0),
            wind: V::default(),
            gravity,
            fuel: build.fuel,
            throttle: 0.0,
            demand: 0.0,
            lead: 0.0,
            feed: V::default(),
            yaw: 0.0,
            nacelle: (0.0, 1.0),
            aimed: (0.0, 1.0),
            push: V::default(),
            wanted: V::default(),
            buoyancy: if craft != Craft::Dirigivel {
                0.0
            } else if grounded {
                MOORED
            } else {
                craft::BUOYANCY
            },
            gimbal: V::default(),
            deployed: f64::from(u8::from(grounded || build.fixed)),
            legs: [Leg {
                anchor: None,
                stroke: 0.0,
                state: if grounded || build.fixed {
                    Foot::Air
                } else {
                    Foot::Stowed
                },
            }; 4],
            hull: [None; 8],
            impact: 0.0,
            touch: [0.0; 2],
            peak: [0.0; 4],
            lean: 0.0,
            struck: 0.0,
            halted: false,
            dive: skydive::Dive::Off,
            flaps: 0.0,
            nose: V(0.0, -1.0, 0.0),
            whirling: 1.0,
            airborne: !grounded,
            shut: grounded,
            calm: 0,
            loaded: 0,
            mode: Mode::Auto,
            phase: if grounded {
                Phase::Landed
            } else {
                Phase::Transit
            },
            cause: Cause::None,
            goal: [(goal.0 * 1e3) as i32, (goal.1 * 1e3) as i32],
            site: goal,
            slope: 0.0,
            exact: scenario == Scenario::Encosta,
            verdict: Verdict::None,
            kept: (
                [(goal.0 * 1e3) as i32, (goal.1 * 1e3) as i32],
                Verdict::None,
            ),
            pending: scenario != Scenario::Livre,
            divert: None,
            failed: false,
            tick: 0,
            attitude: Q::UPRIGHT,
            spin: V::default(),
            place,
            velocity,
            terrain,
            build,
        };
        if flight.pending {
            (flight.site, flight.slope, _) =
                suitable(&flight.terrain, &flight.build, craft, goal, flight.exact);
        }
        Ok(flight)
    }

    fn mass(&self) -> f64 {
        self.build.dry + self.fuel
    }

    fn full_thrust(&self) -> f64 {
        let full = self.build.thrust * (self.build.dry + self.build.fuel) * self.gravity;
        if self.craft == Craft::Libelinha {
            return full * self.whirling * self.whirling;
        }
        if self.failed { full * FAILED } else { full }
    }

    /// Relação entre o impulso máximo atual e o peso.
    fn full_lift(&self) -> f64 {
        self.full_thrust() / (self.mass() * self.gravity)
    }

    /// Normal ao plano que passa pelos quatro pontos do solo sob os pés.
    fn lie(&self) -> V {
        let [a, b, c, d] = [0, 1, 2, 3].map(|i| {
            let p = self.foot(i);
            V(p.0, p.1, ground(&self.terrain, p.0, p.1))
        });
        let face = (a - c).cross(b - d);
        face.unit()
    }

    /// Altura do pé mais baixo acima do terreno, com as pernas abertas.
    fn clearance(&self) -> f64 {
        (0..4)
            .map(|i| {
                let p = self.foot(i);
                p.2 - ground(&self.terrain, p.0, p.1)
            })
            .fold(f64::MAX, f64::min)
    }

    fn foot(&self, index: usize) -> V {
        let (x, y) = diagonal(index);
        let build = &self.build;
        let arm = V(x * build.foot, y * build.foot, -build.drop - build.centre);
        self.place + self.attitude.turn(arm)
    }

    fn up(&self) -> V {
        self.attitude.turn(V(0.0, 0.0, 1.0))
    }

    /// Rumo da proa na horizontal.
    fn heading(&self) -> V {
        let ahead = self.attitude.turn(V(0.0, 1.0, 0.0)).flat();
        if ahead.length() > 0.2 {
            ahead.unit()
        } else {
            V(0.0, 1.0, 0.0)
        }
    }

    fn standing(&self) -> usize {
        let holds = |leg: &&Leg| matches!(leg.state, Foot::Ground | Foot::Slide);
        self.legs.iter().filter(holds).count()
    }

    fn settled(&self) -> bool {
        self.calm >= 20
    }

    pub fn advance(&mut self, command: Command) -> Result<Frame, &'static str> {
        let unit = |v: i32| (-1000..=1000).contains(&v);
        let edge = self.terrain.limit / 1000 - 2_000;
        let sticks = [command.lean[0], command.lean[1], command.lift, command.turn];
        if self.tick >= MAX_TICKS
            || !sticks.into_iter().all(unit)
            || command.goal.iter().any(|v| i64::from(*v).abs() > edge)
        {
            return Err("Command out of range.");
        }
        // Mudar o modo de pouso só reavalia um destino por cumprir: pousado, não faz levantar.
        let changed = command.goal != self.goal
            || command.exact != self.exact && self.pending && !self.halted;
        let engaged = command.mode == Mode::Auto && self.mode != Mode::Auto;
        let before = self.exact;
        self.goal = command.goal;
        self.exact = command.exact;
        self.failed = command.failure;
        self.mode = command.mode;
        if self.halted && self.mode != Mode::Auto {
            // O local de uma paragem só vale enquanto o piloto automático pousa.
            self.pending = false;
        }
        self.wind = if command.wind && self.air > 0.0 {
            self.breeze
        } else {
            V::default()
        };
        self.yaw = f64::from(command.turn) * 4e-4;
        let ended = matches!(self.phase, Phase::Tipped | Phase::Lost);
        let aim = if ended {
            self.demand = 0.0;
            self.wanted = V::default();
            self.pending = false;
            self.divert = None;
            None
        } else {
            // Depois de uma recusa, voltar ao último destino aceite não é um pedido novo: não
            // altera o que o veículo está a fazer nem marca um destino que não existia.
            let refused = matches!(
                self.verdict,
                Verdict::Steep | Verdict::Range | Verdict::Water | Verdict::Far | Verdict::Crowded
            );
            if changed && refused && command.goal == self.kept.0 && command.exact == before {
                self.verdict = self.kept.1;
            } else if changed {
                self.request();
            }
            if command.stop {
                self.halt();
            }
            if engaged {
                self.engage();
            }
            Some(self.decide(command))
        };
        let height = self.clearance();
        let open = command.legs
            || self.build.fixed
            || self.standing() > 0
            || (command.mode != Mode::Manual && height < 70.0 && self.velocity.2 < 2.0);
        self.deployed = (self.deployed + if open { 0.5 } else { -0.5 } * TICK).clamp(0.0, 1.0);
        if self.craft == Craft::Dirigivel {
            let aimed = if self.shut { MOORED } else { craft::BUOYANCY };
            self.buoyancy += (aimed - self.buoyancy).clamp(-0.5 * TICK, 0.5 * TICK);
        }
        for _ in 0..SUBSTEPS {
            self.substep(aim);
        }
        self.judge();
        self.tick += 1;
        Ok(self.frame())
    }

    /// Ganho proporcional, amortecimento, maior aceleração angular e maior rotação em guinada.
    fn attitude_gains(&self) -> [f64; 4] {
        match self.craft {
            Craft::Garca => [6.0, 4.5, 3.0, 1.5],
            Craft::Dirigivel => [1.5, 2.4, 0.5, 0.4],
            // Os rotores reagem mais depressa do que uma tubeira orientável.
            _ if self.build.rotor.is_some() => [22.0, 8.0, 16.0, 3.0],
            _ => [2.6, 2.9, RCS, RCS],
        }
    }

    fn substep(&mut self, aim: Option<V>) {
        let mass = self.mass();
        let (across, along) = self.build.gyration;
        let inertia = V(mass * across, mass * across, mass * along);
        let ship = self.craft == Craft::Dirigivel;
        // Em autorrotação o rotor trabalha com a energia que guardou, sem gastar combustível.
        let coasting = self.unpowered();
        let powered = self.fuel > 0.0 || coasting;
        let (thrust, pushed, burn) = if ship {
            let wanted = if powered { self.wanted } else { V::default() };
            self.push = self.push + (wanted - self.push) * (DT / 0.6);
            if wanted == V::default() && self.push.length() < 0.02 * self.full_thrust() {
                self.push = V::default();
            }
            self.throttle = (self.push.length() / self.full_thrust()).min(1.0);
            let burn = if self.throttle > 0.0 {
                self.build.fuel * (0.2 + self.throttle) / (0.7 * craft::AIRSHIP_ENDURANCE)
            } else {
                0.0
            };
            (0.0, self.push, burn)
        } else {
            let demand = if powered { self.demand } else { 0.0 };
            let lag = if self.build.rotor.is_some() {
                0.09
            } else {
                0.18
            };
            self.throttle += (demand - self.throttle) * (DT / lag);
            if demand == 0.0 && self.throttle < 0.02 {
                self.throttle = 0.0;
            }
            self.trim();
            let thrust = self.throttle * self.full_thrust();
            self.whirl(thrust, DT);
            let burn = match self.build.rotor {
                Some(_) if coasting => 0.0,
                Some(rotor) => self.build.fuel * thrust / (mass * self.gravity * rotor.endurance),
                None => thrust / EXHAUST,
            };
            (thrust, self.nozzle() * thrust, burn)
        };
        self.fuel = (self.fuel - burn * DT).max(0.0);
        let mut torque = V::default();
        self.gimbal = V::default();
        // Com o motor cortado e um pé no solo não há controlo de atitude: só as pernas seguram.
        let resting = self.throttle == 0.0 && self.standing() > 0;
        if let Some(aim) = aim.filter(|_| !resting) {
            let error = self.attitude.back(self.up().cross(aim));
            let [hold, damp, most, yaw] = self.attitude_gains();
            let wanted = V(
                hold * error.0 - damp * self.spin.0,
                hold * error.1 - damp * self.spin.1,
                0.0,
            ) * inertia.0;
            if self.build.rotor.is_some() || ship {
                torque = wanted.within(most * inertia.0);
            } else {
                let vane = thrust * GIMBAL * self.build.centre;
                torque = wanted.within(vane + (RCS + self.flap_authority()) * inertia.0);
                if thrust > 0.0 {
                    self.gimbal = (torque * (1.0 / (thrust * self.build.centre))).within(GIMBAL);
                }
            }
            torque.2 = ((self.yaw - self.spin.2) * 1.5).clamp(-yaw, yaw) * inertia.2;
        }
        if resting && aim.is_some() && self.standing() >= 2 {
            // Propulsores de atitude: amortecem o balanço sobre as pernas, sem segurar uma queda.
            let face = normal(&self.terrain, self.place.0, self.place.1);
            if self.up().dot(face) > 0.95 {
                torque = V(self.spin.0 * inertia.0, self.spin.1 * inertia.1, 0.0) * -1.8;
                torque = torque.within(0.5 * RCS * inertia.0);
            }
        }
        let weight = mass * self.gravity * (1.0 - self.buoyancy);
        let mut force = pushed + self.drag() - V(0.0, 0.0, weight);
        let (push, twist) = self.contact(mass);
        force = force + push;
        torque = torque + self.attitude.back(twist);
        let momentum = V(
            self.spin.0 * inertia.0,
            self.spin.1 * inertia.1,
            self.spin.2 * inertia.2,
        );
        let net = torque - self.spin.cross(momentum);
        let gain = V(net.0 / inertia.0, net.1 / inertia.1, net.2 / inertia.2);
        self.spin = self.spin + gain * DT;
        // Junto ao solo, o impacto e o atrito não arrastam o ar à volta.
        let moved = if ship && self.standing() == 0 {
            mass * ADDED_MASS
        } else {
            mass
        };
        self.velocity = self.velocity + force * (DT / moved);
        self.place = self.place + self.velocity * DT;
        self.attitude = self.attitude.spin(self.spin, DT);
    }

    /// Reação do solo nas pernas e no corpo: força e momento no referencial do mundo.
    fn contact(&mut self, mass: f64) -> (V, V) {
        let full = self.build.dry + self.build.fuel;
        let rate = self.build.rate;
        let stiffness = full * rate * rate / 4.0;
        let damping = 2.0 * LEG_DAMPING * rate * full / 4.0;
        let (mut force, mut torque) = (V::default(), V::default());
        let open = self.deployed > 0.95;
        for index in 0..4 {
            let mut leg = self.legs[index];
            if leg.state == Foot::Broken {
                continue;
            }
            if !open {
                leg = Leg {
                    anchor: None,
                    stroke: 0.0,
                    state: Foot::Stowed,
                };
                self.legs[index] = leg;
                continue;
            }
            let at = self.foot(index);
            let first = leg.anchor.is_none();
            match self.press(at, leg.anchor, stiffness, damping, 1.0) {
                Some((push, anchor, depth, slides, speed)) => {
                    if first && self.airborne {
                        self.airborne = false;
                        self.touch = [speed, self.velocity.flat().length()];
                        let up = self.up();
                        self.lean = up.flat().length() / up.2.max(0.1);
                    }
                    leg.anchor = Some(anchor);
                    leg.stroke = depth;
                    self.peak[index] = self.peak[index].max(depth);
                    leg.state = if slides { Foot::Slide } else { Foot::Ground };
                    if depth > self.build.stroke {
                        leg.state = Foot::Broken;
                        self.cause = Cause::Hard;
                    } else {
                        force = force + push;
                        torque = torque + (at - self.place).cross(push);
                    }
                }
                None => {
                    leg = Leg {
                        anchor: None,
                        stroke: 0.0,
                        state: Foot::Air,
                    }
                }
            }
            self.legs[index] = leg;
        }
        // Pontos do corpo, para que um veículo sem pernas ou tombado fique pousado no solo.
        for index in 0..8 {
            let (x, y) = diagonal(index % 4);
            let level = if index < 4 {
                self.build.belly
            } else {
                self.build.height
            };
            let arm = V(
                x * self.build.radius,
                y * self.build.radius,
                level - self.build.centre,
            );
            let at = self.place + self.attitude.turn(arm);
            self.hull[index] = self
                .press(at, self.hull[index], 3.0 * stiffness, 3.0 * damping, 0.8)
                .map(|(push, anchor, _, _, speed)| {
                    self.impact = self.impact.max(speed);
                    self.struck = self.struck.max(speed);
                    // Limita o choque a 12 g para o amassar em vez de o fazer saltar.
                    let push = push.within(12.0 * mass * 9.81);
                    force = force + push;
                    torque = torque + (at - self.place).cross(push);
                    anchor
                });
        }
        (force, torque)
    }

    /// Mola, amortecedor e atrito de Coulomb com âncora num ponto. Devolve a força, a âncora,
    /// a penetração, se escorrega e a velocidade de aproximação.
    fn press(
        &self,
        at: V,
        anchor: Option<V>,
        stiffness: f64,
        damping: f64,
        share: f64,
    ) -> Option<(V, V, f64, bool, f64)> {
        let level = ground(&self.terrain, at.0, at.1);
        if at.2 >= level {
            return None;
        }
        let face = normal(&self.terrain, at.0, at.1);
        let depth = (level - at.2) * face.2;
        let arm = self.attitude.back(at - self.place);
        let speed = self.velocity + self.attitude.turn(self.spin.cross(arm));
        let closing = -speed.dot(face);
        let load = (stiffness * depth + damping * closing).max(0.0);
        let anchor = anchor.unwrap_or(at);
        let flat = |v: V| v - face * v.dot(face);
        let hold = flat(anchor - at) * stiffness - flat(speed) * damping;
        let [crust, sand] = self.terrain.soil.grip;
        let loose = self.terrain.sand((at.0 * 1e6) as i64, (at.1 * 1e6) as i64);
        let grip = share * (crust + (sand - crust) * loose / PPM) as f64 / 1e6;
        let slides = hold.length() > grip * load;
        let drag = hold.within(grip * load);
        let anchor = if slides {
            at + (drag + flat(speed) * damping) * (1.0 / stiffness)
        } else {
            anchor
        };
        Some((face * load + drag, anchor, depth, slides, closing))
    }

    /// Avalia o resultado depois de cada passo.
    fn judge(&mut self) {
        // Com pouca gravidade, o balanço é lento e pareceria repouso.
        let pace = (self.gravity / 9.81).sqrt();
        let still = self.velocity.length() < 0.12 * pace && self.spin.length() < 0.03 * pace;
        let standing = self.standing();
        self.calm = if still && standing >= 3 {
            self.calm + 1
        } else {
            0
        };
        if self.calm == 20 {
            // Depois do pouso conta o solo debaixo do veículo e não o do local pedido.
            let face = self.lie();
            self.slope = face.flat().length() / face.2;
        }
        if self.settled() && self.throttle == 0.0 {
            // Reabastece parado, para uma sessão poder ter vários saltos.
            self.fuel = (self.fuel + REFILL * self.build.fuel * TICK).min(self.build.fuel);
        }
        // Ao levantar de um salto curto o veículo ainda está parado e perto do destino.
        let idle =
            self.shut || self.throttle == 0.0 && self.demand == 0.0 && self.wanted == V::default();
        if self.settled() && idle && self.away(self.site) <= self.reach() {
            self.pending = false;
        }
        if standing == 0 && self.clearance() > 1.5 {
            if !self.airborne {
                (self.touch, self.peak, self.lean, self.struck) = ([0.0; 2], [0.0; 4], 0.0, 0.0);
            }
            self.airborne = true;
        }
        let lying = self.hull.iter().any(Option::is_some);
        let touching = self
            .legs
            .iter()
            .any(|leg| leg.anchor.is_some() || leg.state == Foot::Broken);
        if (lying || touching) && wet(&self.terrain, self.place) {
            (self.phase, self.cause) = (Phase::Lost, Cause::Water);
            return;
        }
        if matches!(self.phase, Phase::Tipped | Phase::Lost) {
            return;
        }
        if self.impact > 7.0 {
            self.phase = Phase::Lost;
        } else if lying && (self.up().2 < 0.72 || (self.throttle == 0.0 && standing < 3)) {
            // Com três pés no solo, tocar com o fundo numa saliência não é tombar.
            self.phase = Phase::Tipped;
        } else {
            self.impact = 0.0;
        }
        let sliding = self.legs.iter().any(|leg| leg.state == Foot::Slide);
        if self.legs.iter().any(|leg| leg.state == Foot::Broken) {
            self.cause = Cause::Hard;
        } else if self.shut && sliding && self.velocity.length() > 0.15 {
            self.cause = Cause::Slide;
        }
    }

    /// Distância horizontal a um ponto.
    fn away(&self, at: V) -> f64 {
        (at - self.place.flat()).flat().length()
    }

    /// Tangente do ângulo que falta para a vertical do centro de massa sair do apoio.
    /// Com três pés no solo, um quarto pé inteiro conta: apoia-se antes de o veículo tombar.
    pub fn margin(&self) -> Option<f64> {
        if self.standing() < 3 {
            return None;
        }
        let feet: Vec<V> = (0..4)
            .filter(|i| self.legs[*i].state != Foot::Broken)
            .map(|i| self.foot(i) + V(0.0, 0.0, self.legs[i].stroke) - self.place)
            .collect();
        (0..feet.len())
            .map(|i| {
                let (a, b) = (feet[i], feet[(i + 1) % feet.len()]);
                let edge = (b - a).flat().unit();
                // Distância horizontal até à aresta, positiva com o centro no interior.
                let inside = a.0 * edge.1 - a.1 * edge.0;
                let height = -(a.2 + b.2) / 2.0;
                inside / height.max(0.1)
            })
            .reduce(f64::min)
    }

    /// Ângulo das naceles ou da força das ventoinhas, em milésimos de um ângulo reto.
    fn tilt(&self) -> i64 {
        let (ahead, up) = match self.craft {
            // No helicóptero é a rotação do rotor e no Gannet a abertura dos flapes.
            Craft::Libelinha => return (self.whirling * 1e3).round().min(1000.0) as i64,
            Craft::Gannet => return (self.flaps * 1e3).round() as i64,
            Craft::Garca => self.nacelle,
            Craft::Dirigivel if self.throttle > 0.02 => (
                self.push.dot(self.heading()) / self.full_thrust(),
                (self.push.2 / self.full_thrust()).abs(),
            ),
            _ => return 0,
        };
        if ahead <= 0.0 {
            return 0;
        }
        let angle = bearing((ahead * 1e6) as i64, (up * 1e6) as i64);
        (angle * 1000 / (TURN / 4)).clamp(0, 1000)
    }

    pub fn frame(&self) -> Frame {
        let milli = |v: f64| (v * 1e3).round() as i64;
        let row = |v: V, k: f64| [v.0, v.1, v.2].map(|c| (c * k).round() as i64);
        let Q(w, V(x, y, z)) = self.attitude;
        Frame {
            planning: false,
            tick: self.tick,
            place: row(self.place, 1e3),
            attitude: [w, x, y, z].map(|c| (c * 1e6).round() as i64),
            velocity: row(self.velocity, 1e3),
            spin: row(self.spin, 1e3),
            throttle: milli(self.throttle),
            gimbal: [milli(self.gimbal.0), milli(self.gimbal.1)],
            fuel: milli(self.fuel / self.build.fuel),
            legs: milli(self.deployed),
            stroke: self.legs.map(|leg| milli(leg.stroke)),
            feet: self.legs.map(|leg| leg.state),
            height: milli(self.clearance()),
            mode: self.mode,
            phase: self.phase,
            cause: self.cause,
            goal: self.goal,
            site: [milli(self.site.0), milli(self.site.1)],
            slope: milli(self.slope),
            margin: self.margin().map_or(-1, |m| milli(m.max(0.0))),
            touch: self.touch.map(milli),
            failure: self.failed,
            wind: [milli(self.wind.0), milli(self.wind.1)],
            verdict: self.verdict,
            pending: self.pending,
            need: if self.pending {
                milli(self.need(self.site, self.mass()).min(9.0))
            } else {
                0
            },
            tilt: self.tilt(),
            detour: self
                .divert
                .filter(|_| self.mode == Mode::Auto && !self.settled())
                .map(|at| [milli(at.0), milli(at.1)]),
            halted: self.halted,
            peak: self.peak.map(milli),
            lean: milli(self.lean),
            struck: milli(self.struck),
        }
    }
}

#[cfg(test)]
impl Flight {
    /// Para os testes: deixa no depósito a fração indicada.
    pub fn drain(&mut self, fraction: f64) {
        self.fuel = fraction * self.build.fuel;
    }

    /// Para os testes: põe o veículo no ar, parado, a `height` metros do solo.
    pub fn hang(&mut self, x: f64, y: f64, height: f64) {
        self.place = V(x, y, ground(&self.terrain, x, y) + height);
        self.velocity = V::default();
        self.airborne = true;
        self.shut = false;
    }
}
