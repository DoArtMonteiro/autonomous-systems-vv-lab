//! Condução recreativa de quatro rodas: corpo rígido, mola, amortecedor e atrito por roda.
//! Os parâmetros são plausíveis e não foram calibrados. Não representa um veículo real nem
//! usa ruído ou gerador pseudoaleatório.
use super::bike::{self, Bike};
use super::boats::{self, Boat};
use super::fixed::{PPM, cos, sin};
use super::guidance::{BERTH, demand};
use super::hover;
use super::legs::Legs;
use super::route::Route;
use super::session::Mode;
use super::terrain::{Terrain, header};
use super::tracks::{self, Tracks};
use super::vector::{Q, V};
use serde::{Deserialize, Serialize};

pub const MAX_TICKS: u32 = 18_000;
const SUBSTEPS: u32 = 20;
const DT: f64 = 0.0025;
/// Deformação lateral do pneu no limite de aderência e distância em que se desenvolve.
const GIVE: f64 = 0.04;
const RELAXATION: f64 = 0.35;
/// Falha injetada: fração da aderência que resta e resistência ao rolamento acrescentada.
const FAILED_GRIP: f64 = 0.22;
const FAILED_ROLLING: f64 = 0.10;
const ARRIVAL: f64 = 2.5;
const GOAL_MARGIN_MM: i64 = 2_000;
/// Passos sem comando antes de a condução assistida retomar a rota.
const HANDBACK: u32 = 24;
/// Passos sem reduzir a distância ao destino até desistir da rota.
const FUTILE: u32 = 600;
/// Passos com o motor a pedir movimento e o veículo parado até tentar outra coisa.
const HELD: u32 = 30;
const BACKING: u32 = 40;
const PATIENCE: u32 = 5;
const WAIT: u32 = 200;
/// Passos tombado até o piloto automático endireitar o veículo.
const RIGHTING: u32 = 80;

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Buggy {
    Lrv,
    Dune,
    /// Camião de carga fictício de 9 t, com direção nos dois eixos.
    Mula,
    /// Hovercraft anfíbio fictício, sobre almofada de ar. Ver `hover.rs`.
    Lontra,
    /// Lancha semirrígida de socorro fictícia. Ver `boats.rs`.
    Roaz,
    /// Veleiro de quilha fictício, movido só pelo vento.
    Garajau,
    /// Explorador fictício de seis pernas. Ver `legs.rs`.
    Caranguejo,
    /// Mota de trilho fictícia de duas rodas. Ver `bike.rs`.
    Cabra,
    /// Limpa-neves fictício de lagartas. Ver `tracks.rs`.
    Marmota,
}

/// Metros, quilogramas e segundos. O corpo usa x para a direita, y para a frente e z para cima.
pub struct Spec {
    pub mass: f64,
    pub wheelbase: f64,
    pub track: f64,
    /// Altura do centro de massa em repouso.
    pub centre: f64,
    /// Compressão das molas em repouso e curso total.
    pub sag: f64,
    pub travel: f64,
    pub damping: f64,
    pub top: f64,
    pub cruise: f64,
    pub reverse: f64,
    pub push: f64,
    pub brake: f64,
    /// Curvatura máxima, em 1/m, e fração da direção feita pelo eixo traseiro.
    pub bend: f64,
    pub rear: f64,
    /// Quadrados dos raios de giração em torno de x, y e z.
    pub gyration: V,
    /// Meia largura e meio comprimento do corpo, altura do fundo e do topo.
    pub shell: [f64; 4],
}

impl Buggy {
    pub fn spec(self) -> Spec {
        match self {
            Buggy::Lrv => Spec {
                mass: 700.0,
                wheelbase: 2.29,
                track: 1.83,
                centre: 0.62,
                sag: 0.08,
                travel: 0.26,
                damping: 0.45,
                top: 5.0,
                cruise: 4.2,
                reverse: 2.0,
                push: 1.8,
                brake: 3.5,
                bend: 0.32,
                rear: 0.5,
                gyration: V(0.95, 0.50, 1.15),
                shell: [0.72, 1.45, 0.36, 1.15],
            },
            Buggy::Dune => Spec {
                mass: 1_400.0,
                wheelbase: 2.90,
                track: 2.00,
                centre: 0.74,
                sag: 0.13,
                travel: 0.42,
                damping: 0.42,
                top: 14.0,
                cruise: 10.0,
                reverse: 3.5,
                push: 4.6,
                brake: 7.0,
                bend: 0.18,
                rear: 0.0,
                gyration: V(1.60, 0.62, 1.75),
                shell: [0.80, 1.95, 0.42, 1.72],
            },
            Buggy::Mula => Spec {
                mass: 9_000.0,
                wheelbase: 3.60,
                track: 2.60,
                centre: 1.30,
                sag: 0.18,
                travel: 0.55,
                damping: 0.45,
                top: 8.0,
                cruise: 6.0,
                reverse: 2.5,
                push: 2.6,
                brake: 4.5,
                bend: 0.30,
                rear: 0.5,
                gyration: V(3.90, 1.20, 4.00),
                shell: [1.30, 3.20, 0.95, 3.20],
            },
            // `sag` é a compressão da almofada em repouso e `travel` a sua altura.
            Buggy::Lontra => Spec {
                mass: 1_800.0,
                wheelbase: 4.8,
                track: 2.8,
                centre: 0.90,
                sag: 0.20,
                travel: 0.55,
                damping: 0.55,
                top: 15.0,
                cruise: 11.0,
                reverse: 3.0,
                push: 2.6,
                brake: 2.8,
                bend: 0.14,
                rear: 0.0,
                gyration: V(2.60, 0.90, 2.90),
                shell: [1.50, 2.90, 0.30, 2.30],
            },
            // Nos barcos, `centre` conta da linha de água, `sag` é o calado dos pontos de
            // impulsão e `travel` a altura do casco.
            Buggy::Roaz => Spec {
                mass: 1_900.0,
                wheelbase: 5.2,
                track: 2.0,
                centre: 0.45,
                sag: 0.42,
                travel: 1.0,
                damping: 0.32,
                top: 18.0,
                cruise: 14.0,
                reverse: 2.5,
                push: 3.6,
                brake: 2.4,
                bend: 0.085,
                rear: 0.0,
                gyration: V(4.40, 0.85, 4.70),
                shell: [1.35, 3.90, 0.25, 2.30],
            },
            Buggy::Garajau => Spec {
                mass: 2_300.0,
                wheelbase: 4.4,
                track: 1.7,
                centre: 0.10,
                sag: 0.40,
                travel: 1.1,
                damping: 0.40,
                top: 6.5,
                cruise: 6.5,
                reverse: 0.5,
                push: 0.8,
                brake: 0.5,
                bend: 0.13,
                rear: 0.0,
                gyration: V(3.60, 1.60, 3.20),
                shell: [1.20, 3.50, 0.45, 1.60],
            },
            // `centre` é a altura do corpo sobre os pés.
            Buggy::Caranguejo => Spec {
                mass: 3_400.0,
                wheelbase: 4.3,
                track: 4.3,
                centre: 1.75,
                sag: 0.05,
                travel: 0.6,
                damping: 0.6,
                top: 3.0,
                cruise: 2.6,
                reverse: 1.4,
                push: 2.2,
                brake: 3.0,
                bend: 0.50,
                rear: 0.0,
                gyration: V(1.60, 0.90, 2.00),
                shell: [0.90, 1.75, 1.25, 2.90],
            },
            // A massa conta o condutor, que não se vê. `track` é a largura do pneu.
            Buggy::Cabra => Spec {
                mass: 210.0,
                wheelbase: 1.45,
                track: 0.10,
                centre: 0.62,
                sag: 0.09,
                travel: 0.28,
                damping: 0.45,
                top: 22.0,
                cruise: 13.0,
                reverse: 1.2,
                push: 6.0,
                brake: 8.5,
                bend: 0.55,
                rear: 0.0,
                gyration: V(0.28, 0.09, 0.28),
                shell: [0.30, 1.00, 0.36, 1.10],
            },
            // `track` é a distância entre os eixos das lagartas e `wheelbase` o comprimento delas
            // no solo.
            Buggy::Marmota => Spec {
                mass: 4_500.0,
                wheelbase: 3.40,
                track: 2.15,
                centre: 0.90,
                sag: 0.08,
                travel: 0.30,
                damping: 0.60,
                top: 6.0,
                cruise: 4.5,
                reverse: 2.5,
                push: 4.0,
                brake: 4.5,
                bend: 0.50,
                rear: 0.0,
                gyration: V(2.20, 1.20, 2.60),
                shell: [1.45, 2.80, 0.90, 2.75],
            },
        }
    }
}

/// Direção e acelerador em milésimos. Destino em milímetros.
#[derive(Clone, Copy, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Command {
    pub mode: Mode,
    pub steer: i32,
    pub throttle: i32,
    pub goal: [i32; 2],
    pub traction_loss: bool,
    /// Endireita um veículo tombado.
    pub right: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Phase {
    Driver,
    Cruise,
    /// Inverte o sentido para apontar ao destino.
    Align,
    Back,
    Stuck,
    Arrived,
    Tipped,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Cause {
    None,
    Failure,
    Slope,
    Edge,
    Stone,
    Water,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct Frame {
    pub tick: u32,
    pub place: [i64; 3],
    pub attitude: [i64; 4],
    pub velocity: [i64; 3],
    pub spin: [i64; 3],
    pub speed: i64,
    /// Curvatura pedida às rodas, em milésimos de 1/m.
    pub curve: i64,
    /// Velocidade da superfície e distância rolada por roda: FE, FD, TE, TD.
    pub wheel: [i64; 4],
    pub travel: [i64; 4],
    /// Compressão da mola em milímetros e rodas no solo, uma por bit.
    pub stroke: [i64; 4],
    pub ground: u8,
    pub slip: i64,
    pub grip: i64,
    pub grade: i64,
    pub cross: i64,
    pub sand: i64,
    pub mode: Mode,
    pub phase: Phase,
    pub cause: Cause,
    pub attempts: u32,
    pub goal: [i32; 2],
    pub traction_loss: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub route: Option<Vec<[i64; 2]>>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub unreachable: bool,
    /// Vento (este, norte) em mm/s e vela caçada em milésimos, só no veleiro.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub wind: Option<[i64; 2]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub trim: Option<i64>,
    /// Pontas das seis pernas em milímetros. `ground` tem então um bit por pé.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub feet: Option<[[i64; 3]; 6]>,
}

#[derive(Clone, Copy, Default)]
pub(super) struct Wheel {
    /// Velocidade da superfície e distância rolada.
    pub(super) pace: f64,
    pub(super) rolled: f64,
    /// Deformação do pneu: ao longo do rumo e para a direita.
    bent: (f64, f64),
    pub(super) stroke: f64,
    pub(super) grounded: bool,
}

/// Um ponto de contacto com o solo: onde está no corpo, a massa que assenta nele, o ângulo da
/// direção e a fração do motor que lhe cabe. O escorregamento de lado mede-se em `sway`, e
/// `spare` dá-lhe a prioridade sobre o motor e os travões.
#[derive(Clone, Copy)]
pub(super) struct Tyre {
    pub(super) arm: V,
    pub(super) share: f64,
    pub(super) angle: f64,
    pub(super) drive: f64,
    pub(super) sway: V,
    pub(super) spare: bool,
}

/// Pedido ao veículo: velocidade, travagem e curvatura.
#[derive(Clone, Copy, Default)]
pub(super) struct Demand {
    pub(super) speed: f64,
    pub(super) slowing: f64,
    pub(super) bend: f64,
}

pub struct Buggies {
    pub terrain: Terrain,
    pub spec: Spec,
    pub place: V,
    pub velocity: V,
    pub attitude: Q,
    pub spin: V,
    /// Terreno sem água para o hovercraft planear e flutuar. `None` nos veículos de rodas.
    pub(super) chart: Option<Terrain>,
    /// Casco e vela, só nos barcos, e pernas, só no Caranguejo.
    pub(super) boat: Option<Boat>,
    pub(super) legs: Option<Legs>,
    /// Condutor da mota e apoios das lagartas.
    pub(super) bike: Option<Bike>,
    pub(super) tracks: Option<Tracks>,
    /// Nível do mar, onde o fundo desce abaixo dele.
    sea: Option<f64>,
    air: f64,
    pub(super) gravity: f64,
    pub(super) wheels: [Wheel; 4],
    pub(super) bend: f64,
    pub(super) slip: f64,
    pub(super) grip: f64,
    lying: bool,
    cause: Cause,
    pub(super) failed: bool,
    mode: Mode,
    phase: Phase,
    ticks: u32,
    held: u32,
    /// Menor distância por percorrer nesta rota e passos desde que diminuiu.
    best: (f64, u32),
    idle: u32,
    overturned: u32,
    attempts: u32,
    /// Lado para que vira ao recuar. Alterna entre tentativas.
    side: f64,
    goal: [i32; 2],
    route: Option<Route>,
    changed: bool,
    tick: u32,
}

#[derive(Deserialize)]
struct Air {
    #[serde(default)]
    air_g_m3: f64,
    #[serde(default)]
    wind_mm_s: [f64; 2],
    #[serde(default)]
    name: String,
}

pub(super) fn micro(v: f64) -> i64 {
    (v * 1e6) as i64
}

pub(super) fn ground(terrain: &Terrain, x: f64, y: f64) -> f64 {
    terrain.height(micro(x), micro(y)) as f64 / 1e6
}

fn normal(terrain: &Terrain, x: f64, y: f64) -> V {
    const REACH: f64 = 0.35;
    V(
        ground(terrain, x - REACH, y) - ground(terrain, x + REACH, y),
        ground(terrain, x, y - REACH) - ground(terrain, x, y + REACH),
        2.0 * REACH,
    )
    .unit()
}

fn metres((x, y): (i64, i64)) -> V {
    V(x as f64 / 1e6, y as f64 / 1e6, 0.0)
}

impl Buggies {
    pub fn open(data: &'static [u8], kind: Buggy) -> Result<Self, &'static str> {
        const INVALID: &str = "Mundo sem dados de condução.";
        let mut terrain = Terrain::load(data)?;
        let text = header(data).ok_or(INVALID)?;
        let air: Air = serde_json::from_slice(text).map_err(|_| INVALID)?;
        let legs = (kind == Buggy::Caranguejo).then(|| Legs::new(&mut terrain));
        if kind == Buggy::Marmota {
            terrain.effort = tracks::EFFORT;
        }
        let breeze = V(air.wind_mm_s[0] / 1e3, air.wind_mm_s[1] / 1e3, 0.0);
        let mut boat = None;
        if boats::draught(kind).is_some() {
            let [x, y, yaw] =
                terrain
                    .moor
                    .ok_or(if terrain.open_sea() || !terrain.water.is_empty() {
                        "There is no mooring for a boat here."
                    } else {
                        "There is no open water for a boat here."
                    })?;
            terrain.start = (x * 1000, y * 1000, yaw * 1000);
            boat = Some(Boat::new(kind, breeze)?);
            if let Some(gate) = terrain.sea_gates.get(2) {
                terrain.goal = *gate;
            }
        }
        let (x, y, yaw) = terrain.start;
        let heading = V(
            sin(yaw) as f64 / PPM as f64,
            cos(yaw) as f64 / PPM as f64,
            0.0,
        );
        let chart = if kind == Buggy::Lontra {
            if air.air_g_m3 / 1e3 < hover::THICK {
                return Err("Este veículo precisa de uma atmosfera densa.");
            }
            Some(hover::chart(data)?)
        } else if let Some(draught) = boats::draught(kind) {
            Some(Terrain::load(data)?.navigable(draught))
        } else {
            None
        };
        let mut vehicle = Self {
            chart,
            boat,
            legs,
            bike: (kind == Buggy::Cabra).then(Bike::default),
            tracks: (kind == Buggy::Marmota).then(Tracks::default),
            // Só a costa tem o fundo do mar abaixo da superfície.
            sea: (air.name == "costa").then_some(0.0),
            air: air.air_g_m3 / 1e3,
            gravity: terrain.gravity as f64 / 1e6,
            goal: terrain.goal,
            spec: kind.spec(),
            place: metres((x, y)),
            terrain,
            velocity: V::default(),
            attitude: Q::UPRIGHT,
            spin: V::default(),
            wheels: [Wheel::default(); 4],
            bend: 0.0,
            slip: 0.0,
            grip: 0.0,
            lying: false,
            cause: Cause::None,
            failed: false,
            mode: Mode::Manual,
            phase: Phase::Driver,
            ticks: 0,
            held: 0,
            best: (f64::MAX, 0),
            idle: HANDBACK,
            overturned: 0,
            attempts: 0,
            side: 1.0,
            route: None,
            changed: false,
            tick: 0,
        };
        vehicle.stand(heading);
        Ok(vehicle)
    }

    /// Assenta o veículo no solo com o rumo indicado, paralelo ao terreno.
    fn stand(&mut self, heading: V) {
        let mut up = self.face(self.place);
        if self.bike.is_some() {
            up = bike::upright(up, heading);
            self.bike = Some(Bike::default());
        }
        if self.tracks.is_some() {
            self.tracks = Some(Tracks::default());
        }
        let ahead = (heading - up * heading.dot(up)).unit();
        let right = ahead.cross(up);
        self.attitude = Q::axes(right, ahead, up);
        // Sobre uma crista, o ponto mais alto debaixo do corpo decide a altura.
        let [w, l, ..] = self.spec.shell;
        let rise = [(0.0, 0.0), (w, l), (-w, l), (w, -l), (-w, -l)]
            .map(|(x, y)| {
                let p = self.place + right * x + ahead * y;
                self.surface(p.0, p.1) - (right * x + ahead * y).2
            })
            .into_iter()
            .fold(f64::MIN, f64::max);
        self.place.2 = rise + self.spec.centre * up.2;
        if self.floating() && self.boat.is_none() {
            self.place.2 += self.spec.travel - self.spec.sag;
        }
        if let Some(mut legs) = self.legs.take() {
            legs.plant(&self.terrain, self.place, self.heading());
            self.legs = Some(legs);
        }
        self.velocity = V::default();
        self.spin = V::default();
        self.overturned = 0;
        self.lying = false;
        for wheel in &mut self.wheels {
            (wheel.pace, wheel.bent) = (0.0, (0.0, 0.0));
        }
    }

    /// Altura do que está por baixo: o solo ou, no mar, a água.
    pub(super) fn surface(&self, x: f64, y: f64) -> f64 {
        let height = ground(&self.terrain, x, y);
        match self.sea {
            Some(level) if self.floating() => height.max(level),
            _ => height,
        }
    }

    /// Normal da superfície que sustenta o veículo.
    pub(super) fn face(&self, at: V) -> V {
        if self.boat.is_some() {
            return V(0.0, 0.0, 1.0);
        }
        if self.floating()
            && self
                .sea
                .is_some_and(|sea| ground(&self.terrain, at.0, at.1) < sea)
        {
            V(0.0, 0.0, 1.0)
        } else {
            normal(&self.terrain, at.0, at.1)
        }
    }

    /// Terreno onde se planeia: sem a barreira da água no hovercraft.
    pub(super) fn open_ground(&self) -> &Terrain {
        self.chart.as_ref().unwrap_or(&self.terrain)
    }

    fn ahead(&self) -> V {
        self.attitude.turn(V(0.0, 1.0, 0.0))
    }

    pub(super) fn up(&self) -> V {
        self.attitude.turn(V(0.0, 0.0, 1.0))
    }

    /// Rumo na horizontal. Com o veículo de pé na vertical, usa o eixo do teto.
    pub(super) fn heading(&self) -> V {
        let ahead = self.ahead().flat();
        if ahead.length() > 0.2 {
            ahead.unit()
        } else {
            (self.up().flat() * -self.ahead().2).unit()
        }
    }

    fn speed(&self) -> f64 {
        self.velocity.dot(self.ahead())
    }

    pub fn advance(&mut self, command: Command) -> Result<Frame, &'static str> {
        let unit = -1000..=1000;
        let edge = self.terrain.limit / 1000 - GOAL_MARGIN_MM;
        if self.tick >= MAX_TICKS
            || !unit.contains(&command.steer)
            || !unit.contains(&command.throttle)
            || command.goal.iter().any(|v| i64::from(*v).abs() > edge)
        {
            return Err("Command out of range.");
        }
        self.changed = false;
        if command.goal != self.goal {
            self.goal = command.goal;
            self.route = None;
            self.attempts = 0;
            self.daring(true);
            if self.phase != Phase::Tipped {
                self.enter(Phase::Cruise);
            }
        }
        self.mode = command.mode;
        self.failed = command.traction_loss;
        self.idle = if command.steer != 0 || command.throttle != 0 {
            0
        } else {
            (self.idle + 1).min(HANDBACK)
        };
        let guided = match command.mode {
            Mode::Manual => false,
            Mode::Assist => self.idle >= HANDBACK,
            Mode::Auto => true,
        };
        self.ticks += 1;
        let demand = if self.phase == Phase::Tipped {
            if command.right || (guided && self.ticks > RIGHTING) {
                self.stand(self.heading());
                self.route = None;
                self.enter(Phase::Cruise);
            }
            Demand {
                slowing: self.spec.brake,
                ..Demand::default()
            }
        } else if guided {
            self.pilot()
        } else {
            self.route = None;
            self.enter(Phase::Driver);
            self.manual(command)
        };
        self.cause = Cause::None;
        self.slip = 0.0;
        self.grip = 0.0;
        for _ in 0..SUBSTEPS {
            self.substep(demand);
        }
        self.judge();
        self.tick += 1;
        Ok(self.frame())
    }

    fn enter(&mut self, phase: Phase) {
        if self.phase != phase {
            self.phase = phase;
            self.ticks = 0;
            self.held = 0;
        }
    }

    /// Aceleração lateral que o solo aguenta sem escorregar.
    pub(super) fn hold(&self) -> f64 {
        if let Some(boat) = self.boat {
            return if boat.sail { 1.6 } else { 4.5 };
        }
        if self.floating() {
            return if self.failed { 1.0 } else { hover::HOLD };
        }
        self.gravity * self.friction(self.place)
    }

    fn fallen(&self) -> bool {
        self.bike.is_some_and(|bike| bike.down)
    }

    /// Aderência em relação a um pneu, fração que resta com a falha de tração e resistência que
    /// a falha acrescenta.
    fn footing(&self) -> (f64, f64, f64) {
        if self.tracks.is_some() {
            (tracks::GRIP, tracks::FAILED_GRIP, tracks::FAILED_ROLLING)
        } else if self.bike.is_some() {
            (1.0, bike::FAILED_GRIP, bike::FAILED_ROLLING)
        } else {
            (1.0, FAILED_GRIP, FAILED_ROLLING)
        }
    }

    fn friction(&self, at: V) -> f64 {
        let [crust, sand] = self.terrain.soil.grip;
        let loose = self.terrain.sand(micro(at.0), micro(at.1));
        let grip = (crust + (sand - crust) * loose / PPM) as f64 / 1e6;
        let (tread, left, _) = self.footing();
        if self.failed {
            grip * left * tread
        } else {
            grip * tread
        }
    }

    fn manual(&self, command: Command) -> Demand {
        let steer = f64::from(command.steer) / 1e3;
        let throttle = f64::from(command.throttle) / 1e3;
        let speed = self.speed();
        let against = throttle * speed < 0.0 && speed.abs() > 0.4;
        let mut wanted = if against {
            0.0
        } else if throttle >= 0.0 {
            throttle * self.spec.top
        } else {
            throttle * self.spec.reverse
        };
        if command.mode == Mode::Assist && wanted > 0.0 {
            wanted = wanted.min(self.careful(self.heading()));
        }
        // Permite escorregar um pouco, mas não vira de repente a direção toda a alta velocidade.
        let most = self
            .spec
            .bend
            .min(1.15 * self.hold() / (speed * speed).max(0.1));
        Demand {
            speed: wanted,
            slowing: if against {
                self.spec.brake
            } else if command.mode == Mode::Assist && wanted > 0.0 {
                self.spec.brake * 0.6
            } else {
                0.9
            },
            bend: (steer * self.spec.bend).clamp(-most, most),
        }
    }

    /// Velocidade que ainda permite parar antes do primeiro obstáculo neste rumo.
    fn careful(&self, heading: V) -> f64 {
        let slowing = self.slowing();
        let speed = self.speed().max(0.0);
        let reach = 4.0 + speed * speed / slowing;
        let mut distance = 1.0;
        let mut most = self.spec.top;
        while distance < reach {
            let at = self.place + heading * distance;
            let step = self.hazard(at, heading);
            let blocked = at.0.abs().max(at.1.abs()) > self.terrain.limit as f64 / 1e6
                || self.open_ground().clearance(micro(at.0), micro(at.1)) < BERTH * 8 / 10;
            let limit = if blocked || step >= 1.0 {
                0.6
            } else {
                self.spec.top * (1.0 - 0.6 * step)
            };
            let room = (distance - 2.0).max(0.0);
            most = most.min((limit * limit + 2.0 * slowing * room).sqrt());
            distance += 1.0;
        }
        most
    }

    fn slowing(&self) -> f64 {
        (0.55 * self.hold()).min(0.7 * self.spec.brake)
    }

    fn hazard(&self, at: V, heading: V) -> f64 {
        let direction = (micro(heading.0), micro(heading.1));
        demand(self.open_ground(), (micro(at.0), micro(at.1)), direction) as f64 / 1e6
    }

    fn pilot(&mut self) -> Demand {
        let stop = Demand {
            slowing: self.spec.brake * 0.6,
            ..Demand::default()
        };
        if self.phase == Phase::Driver {
            self.enter(Phase::Cruise);
        }
        let goal = (
            i64::from(self.goal[0]) * 1000,
            i64::from(self.goal[1]) * 1000,
        );
        let speed = self.speed();
        if self.phase == Phase::Stuck {
            if self.ticks < WAIT {
                return stop;
            }
            self.attempts = 0;
            self.route = None;
            self.enter(Phase::Cruise);
        }
        if self.phase == Phase::Back {
            if self.ticks < BACKING {
                return Demand {
                    speed: -1.3,
                    slowing: self.spec.brake * 0.6,
                    bend: self.side * self.spec.bend * 0.8,
                };
            }
            self.side = -self.side;
            self.route = None;
            self.enter(Phase::Cruise);
        }
        let place = (micro(self.place.0), micro(self.place.1));
        // Um barco responde devagar ao leme e segue um ponto mais adiante.
        let sail = self.boat.is_some_and(|boat| boat.sail);
        let lead = match self.boat {
            Some(_) if sail => 22.0,
            Some(_) => 9.0,
            None => 3.0,
        };
        let carrot = micro(lead + 0.8 * speed.max(0.0));
        let next = self
            .route
            .as_mut()
            .and_then(|r| r.follow_by(place, carrot))
            .or_else(|| {
                let mut route = Route::plan(self.open_ground(), place, goal);
                if sail {
                    route.stray = 90_000_000;
                }
                let aim = route.follow_by(place, carrot);
                self.route = Some(route);
                self.best = (f64::MAX, 0);
                self.changed = true;
                aim
            });
        let Some((aim, rest)) = next else {
            self.enter(Phase::Stuck);
            return stop;
        };
        let slack = self.route.as_ref().map_or(0.0, |r| r.slack as f64 / 1e6);
        let gap = metres(aim) - self.place.flat();
        let distance = gap.length() + rest as f64 / 1e6;
        let near = slack
            + match self.boat {
                Some(_) if sail => 9.0,
                Some(_) => 6.0,
                None => ARRIVAL,
            };
        if distance < near || (self.phase == Phase::Arrived && distance < near + 2.0) {
            self.enter(Phase::Arrived);
            self.attempts = 0;
            return stop;
        }
        // Em gelo ou areia pode andar às voltas sem parar nem avançar.
        self.best = if distance < self.best.0 - 1.5 {
            (distance, 0)
        } else {
            (self.best.0, self.best.1 + 1)
        };
        if self.best.1 > FUTILE {
            self.daring(false);
            self.enter(Phase::Stuck);
            return stop;
        }
        if let Some(boat) = &mut self.boat {
            let near = if boat.motor { 60.0 } else { 32.0 };
            boat.motor = boat.sail && distance < near;
        }
        let gap = self.tack(gap);
        let heading = self.heading();
        let across = gap.0 * heading.1 - gap.1 * heading.0;
        let along = gap.dot(heading);
        let mut bend = 2.0 * across / gap.dot(gap).max(1.0);
        let slowing = self.slowing();
        let limit = self.spec.bend;
        // Não roda no lugar: recua com a direção trocada quando o destino fica para trás.
        let behind = along < 0.25 * gap.length();
        // As lagartas rodam no lugar até o destino ficar bem à frente.
        if self.tracks.is_some() && tracks::turns(along, gap.length(), self.phase == Phase::Align) {
            self.enter(Phase::Align);
            return tracks::pivot(across, &self.spec);
        }
        // Um barco dá a volta em marcha e as pernas rodam no lugar: nenhum recua para virar.
        if behind && (self.boat.is_some() || self.legs.is_some()) {
            self.enter(Phase::Align);
            let side = if across >= 0.0 { 1.0 } else { -1.0 };
            let speed = match self.boat {
                Some(boat) if boat.sail => self.spec.cruise,
                Some(_) => 3.5,
                None => 0.3,
            };
            return Demand {
                speed,
                slowing: self.spec.brake * 0.6,
                bend: side * limit,
            };
        }
        if behind || (self.phase == Phase::Align && along < 0.8 * gap.length()) {
            self.enter(Phase::Align);
            let side = if across >= 0.0 { 1.0 } else { -1.0 };
            let backwards = self.ticks % 160 < 90;
            if self.stalled(1.0) {
                self.ticks = if backwards { 90 } else { 0 };
                self.held = 0;
            }
            let pace = if backwards { -1.4 } else { 1.6 };
            return Demand {
                speed: pace,
                slowing: self.spec.brake * 0.6,
                bend: if backwards { -side } else { side } * limit,
            };
        }
        self.enter(Phase::Cruise);
        bend = bend.clamp(-limit, limit);
        let mut most = self.spec.cruise;
        most = most.min((0.45 * self.hold() / bend.abs().max(1e-3)).sqrt());
        most = most.min((2.0 * slowing * (distance - 0.5 * near).max(0.0)).sqrt());
        most = most.min(self.preview(slowing));
        let wanted = most.max(0.8);
        if self.boat.is_some_and(|boat| boat.sail) {
            // A vela anda com o vento que há. Só se folga para parar junto ao destino.
            return Demand {
                speed: if distance < near + 8.0 {
                    2.5
                } else {
                    self.spec.cruise
                },
                slowing: self.spec.brake,
                bend,
            };
        }
        if self.stalled(wanted) {
            self.daring(false);
            self.attempts += 1;
            self.enter(if self.attempts > PATIENCE {
                Phase::Stuck
            } else {
                Phase::Back
            });
            return stop;
        }
        if self.ticks > 200 {
            self.attempts = 0;
        }
        Demand {
            speed: wanted,
            slowing: self.spec.brake * 0.8,
            bend,
        }
    }

    /// Conta passos com o veículo parado apesar do pedido.
    fn stalled(&mut self, wanted: f64) -> bool {
        let still = wanted.abs() > 0.5 && self.velocity.length() < 0.15;
        self.held = if still { self.held + 1 } else { 0 };
        self.held > HELD
    }

    /// Limite de velocidade imposto pelas curvas, declives e cristas da rota que falta.
    fn preview(&self, slowing: f64) -> f64 {
        let Some(route) = &self.route else {
            return self.spec.cruise;
        };
        let points = route.ahead();
        let speed = self.speed().max(0.0);
        let horizon = 6.0 + speed * speed / slowing;
        let (mut most, mut travelled) = (self.spec.cruise, 0.0);
        for index in 1..points.len().saturating_sub(1) {
            let [a, b, c] = [
                points[index.saturating_sub(2)],
                points[index],
                points[(index + 2).min(points.len() - 1)],
            ]
            .map(metres);
            travelled += (b - metres(points[index - 1])).length();
            if travelled > horizon {
                break;
            }
            let (into, out) = ((b - a).unit(), (c - b).unit());
            let span = ((c - a).length() / 2.0).max(1.0);
            let turn = into.cross(out).2.abs() / span;
            let level = |p: V| self.surface(p.0, p.1);
            let crest = (2.0 * level(b) - level(b - into * 3.0) - level(b + out * 3.0)) / 9.0;
            let local = (0.45 * self.hold() / turn.max(1e-3))
                .min(1.3 * self.gravity / crest.max(1e-3))
                .sqrt()
                .min(self.spec.cruise * (1.0 - 0.6 * self.hazard(b, into).min(1.0)))
                .max(1.0);
            let room = (travelled - 1.5).max(0.0);
            most = most.min((local * local + 2.0 * slowing * room).sqrt());
        }
        most
    }

    pub(super) fn mount(&self, index: usize) -> (f64, f64) {
        let (x, y) = [(-0.5, 0.5), (0.5, 0.5), (-0.5, -0.5), (0.5, -0.5)][index];
        (x * self.spec.track, y * self.spec.wheelbase)
    }

    pub(super) fn velocity_at(&self, arm: V) -> V {
        self.velocity + self.attitude.turn(self.spin.cross(arm))
    }

    fn substep(&mut self, demand: Demand) {
        let mass = self.spec.mass;
        let inertia = self.spec.gyration * mass;
        let rate = 1.6 * self.spec.bend * DT;
        self.bend += (demand.bend - self.bend).clamp(-rate, rate);
        let mut force = V(0.0, 0.0, -mass * self.gravity);
        force = force - self.velocity * (0.9 * self.air * self.velocity.length());
        let mut torque = V::default();
        if self.legs.is_some() {
            let (push, turn) = self.stride(demand, DT);
            force = force + push;
            torque = torque + turn;
        } else if self.boat.is_some() {
            let (push, turn) = self.hull(demand, DT);
            force = force + push;
            torque = torque + turn;
        } else if self.floating() {
            let (push, turn) = self.cushion(demand, DT);
            force = force + push;
            torque = torque + turn;
        } else if self.tracks.is_some() {
            for (push, arm) in self.crawl(demand, DT) {
                force = force + push;
                torque = torque + arm.cross(push);
            }
        } else {
            let (demand, turn) = self.ride(demand, DT);
            torque = torque + turn;
            for index in 0..4 {
                if let Some((push, arm)) = self.tread(index, demand) {
                    force = force + push;
                    torque = torque + arm.cross(push);
                    if self.bike.is_some() {
                        torque = torque + self.unyawed(push, arm);
                    }
                }
            }
        }
        let knocks = self.scrape();
        self.jolt(&knocks, DT);
        for (push, arm) in knocks {
            force = force + push;
            torque = torque + arm.cross(push);
        }
        let torque = self.attitude.back(torque);
        let momentum = V(
            self.spin.0 * inertia.0,
            self.spin.1 * inertia.1,
            self.spin.2 * inertia.2,
        );
        let net = torque - self.spin.cross(momentum);
        let gain = V(net.0 / inertia.0, net.1 / inertia.1, net.2 / inertia.2);
        self.spin = (self.spin + gain * DT).within(20.0);
        self.velocity = self.velocity + force * (DT / mass);
        self.place = self.place + self.velocity * DT;
        self.attitude = self.attitude.spin(self.spin, DT);
    }

    /// Força de uma roda e braço até ao centro de massa, no referencial do mundo.
    fn tread(&mut self, index: usize, demand: Demand) -> Option<(V, V)> {
        let (x, y) = self.mount(index);
        let steer = self.bend * self.spec.wheelbase;
        let angle = if index < 2 {
            steer * (1.0 - self.spec.rear)
        } else {
            -steer * self.spec.rear
        };
        let mut tyre = Tyre {
            arm: V(x, y, -self.spec.centre - self.spec.sag),
            share: self.spec.mass / 4.0,
            angle,
            drive: 1.0,
            sway: V(x, y, -self.spec.centre - self.spec.sag),
            spare: false,
        };
        if self.bike.is_some() {
            tyre = self.two_wheels(index, tyre);
        }
        let mut wheel = self.wheels[index];
        let push = self.contact(&mut wheel, tyre, demand);
        self.wheels[index] = wheel;
        push
    }

    /// Força num ponto de contacto, com o estado do pneu que o ocupa.
    pub(super) fn contact(
        &mut self,
        wheel: &mut Wheel,
        tyre: Tyre,
        demand: Demand,
    ) -> Option<(V, V)> {
        let (share, arm, angle) = (tyre.share, tyre.arm, tyre.angle);
        let at = self.place + self.attitude.turn(arm);
        let face = normal(&self.terrain, at.0, at.1);
        let depth = (ground(&self.terrain, at.0, at.1) - at.2) * face.2;
        let up = self.up();
        let slowing = demand.speed.abs() < wheel.pace.abs() || demand.speed * wheel.pace < 0.0;
        let push = self.spec.push * (0.35 + 0.65 * (self.hold() / 2.9).min(1.0));
        if depth <= 0.0 || up.dot(face) < 0.3 {
            // No ar a roda segue o pedido sem empurrar o veículo.
            let step = if slowing { demand.slowing } else { 6.0 } * DT;
            wheel.pace += (demand.speed - wheel.pace).clamp(-step, step);
            wheel.rolled += wheel.pace * DT;
            (wheel.bent, wheel.stroke, wheel.grounded) = ((0.0, 0.0), 0.0, false);
            return None;
        }
        // Rigidez proporcional à gravidade, para o repouso ser igual em todos os mundos.
        let spring = share * self.gravity / self.spec.sag;
        let damper = 2.0 * self.spec.damping * (spring * share).sqrt();
        let speed = self.velocity_at(arm);
        let closing = -speed.dot(face);
        let over = (depth - self.spec.travel).max(0.0);
        let load = (spring * depth + 12.0 * spring * over + damper * closing).max(0.0);
        // Limita o choque de um salto grande para não lançar o veículo ao contrário.
        let load = load.min(self.spec.mass * 40.0);
        let ahead = self.attitude.turn(V(angle, 1.0, 0.0));
        let ahead = (ahead - face * ahead.dot(face)).unit();
        let right = ahead.cross(face);
        let (along, across) = (speed.dot(ahead), self.velocity_at(tyre.sway).dot(right));
        let grip = self.friction(at);
        let most = grip * load;
        let firm = grip * share * self.gravity / GIVE;
        let ease = 0.9 * (firm * share).sqrt();
        let [crust, sand] = self.terrain.soil.rolling;
        let loose = self.terrain.sand(micro(at.0), micro(at.1));
        let mut drag = (crust + (sand - crust) * loose / PPM) as f64 / 1e6;
        if self.failed {
            drag += self.footing().2;
        }
        let parked = demand.speed == 0.0 && along.abs() < 0.25;
        wheel.bent.1 += (across - wheel.bent.1 * along.abs() / RELAXATION) * DT;
        let lateral = -(wheel.bent.1 * firm + across * ease);
        let forward = if parked {
            wheel.bent.0 += along * DT;
            -(wheel.bent.0 * firm + along * ease)
        } else {
            wheel.bent.0 = 0.0;
            let gap = demand.speed - along;
            let fade = 1.0 - 0.5 * (along / self.spec.top).powi(2).min(1.0);
            let strongest = if gap * along < 0.0 {
                demand.slowing
            } else {
                push * fade * tyre.drive
            };
            let roll = drag * load * (along / 0.1).clamp(-1.0, 1.0);
            // O pedido compensa a inclinação dentro do limite do motor.
            share * (gap * 5.0).clamp(-strongest, strongest) - roll
                + share
                    * self.gravity
                    * ahead.2
                    * if gap * ahead.2 > 0.0 { 1.0 } else { 0.0 }
                    * tyre.drive.min(1.0)
        };
        // A direção conserva parte da aderência mesmo com as rodas a patinar.
        let mut reach = 0.92 * most;
        if tyre.spare {
            let left = (most * most - lateral * lateral).max(0.0).sqrt();
            reach = reach.min(left.max(0.2 * most));
        }
        let long = forward.clamp(-reach, reach);
        let rest = (most * most - long * long).max(0.0).sqrt();
        let side = lateral.clamp(-rest, rest);
        if side != lateral {
            wheel.bent.1 = -(side + across * ease) / firm;
        }
        if parked && long != forward {
            wheel.bent.0 = -(long + along * ease) / firm;
        }
        let spinning = !parked && forward.abs() > most;
        let target = if spinning { demand.speed } else { along };
        let step = if spinning { 5.0 } else { 30.0 } * DT;
        wheel.pace += (target - wheel.pace).clamp(-step, step);
        if parked {
            wheel.pace = 0.0;
        }
        wheel.rolled += wheel.pace * DT;
        wheel.stroke = depth.min(self.spec.travel + 0.05);
        wheel.grounded = true;
        let spun = (wheel.pace - along).abs();
        if spinning && spun > 0.15 {
            let whole = wheel.pace.abs().max(along.abs()).max(0.3);
            self.slip = self.slip.max((spun / whole).min(1.0));
        }
        let used = (forward * forward + lateral * lateral).sqrt() / most.max(1e-6);
        self.grip = self.grip.max(used.min(1.0));
        Some((
            face * load + ahead * long + right * side,
            at + face * depth - self.place,
        ))
    }

    /// Contacto do corpo com o solo, as pedras e o limite da área.
    fn scrape(&mut self) -> Vec<(V, V)> {
        let mass = self.spec.mass;
        let [w, l, low, high] = self.spec.shell;
        let stiff = mass * 900.0 / 4.0;
        let damp = mass * 26.0 / 4.0;
        let mut pushes = Vec::new();
        self.lying = false;
        for index in 0..8 {
            let level = if index < 4 { low } else { high };
            let narrow = if index < 4 { 1.0 } else { 0.7 };
            let deep = if index < 4 { 1.0 } else { 0.35 };
            let x = if index % 2 == 0 { w } else { -w } * narrow;
            let y = if index % 4 < 2 { l } else { -l } * deep;
            let arm = V(x, y, level - self.spec.centre);
            let reach = self.attitude.turn(arm);
            let at = self.place + reach;
            let depth = self.surface(at.0, at.1) - at.2;
            if depth <= 0.0 {
                continue;
            }
            self.lying = true;
            let face = self.face(at);
            let speed = self.velocity_at(arm);
            let load = (stiff * depth * face.2 - damp * speed.dot(face)).clamp(0.0, mass * 60.0);
            let slide = speed - face * speed.dot(face);
            // A água cede sob o costado adornado: só a terra e a rocha o travam.
            let afloat = self.boat.is_some() && ground(&self.terrain, at.0, at.1) < at.2;
            let rough = if afloat { 0.02 } else { 0.6 };
            let drag = (slide * -damp).within(rough * load);
            pushes.push((face * load + drag, reach));
        }
        let heading = self.heading();
        // A mota é estreita e rápida: com a dureza dos outros atravessava pedras e margens.
        let hard = if self.bike.is_some() { 8.0 } else { 1.0 };
        for end in [0.55, -0.55] {
            let at = self.place + heading * (end * l);
            for stone in &self.terrain.stones {
                let away = at.flat() - metres((stone.x, stone.y));
                let gap = away.length();
                let depth = stone.radius as f64 / 1e6 + w + 0.15 - gap;
                if depth <= 0.0 {
                    continue;
                }
                let out = away * (1.0 / gap.max(1e-6));
                let load = (mass * (260.0 * hard * depth - 22.0 * hard * self.velocity.dot(out)))
                    .clamp(0.0, mass * 60.0 * hard);
                if depth > 0.02 {
                    self.cause = Cause::Stone;
                }
                // À altura do centro de massa: trava e roda o veículo, mas não o derruba.
                pushes.push((out * load, at - self.place));
            }
            // A margem é uma barreira para as rodas, que não flutuam nem atravessam a vau.
            if self.floating() && self.boat.is_none() {
                continue;
            }
            let side = if self.boat.is_some() { -1.0 } else { 1.0 };
            let chart = self.open_ground();
            let shore = |p: V| side * chart.shore(micro(p.0), micro(p.1)) as f64 / 1e6;
            let depth = w + 0.15 - shore(at);
            if depth > 0.0 {
                let slope = |axis: V| shore(at + axis * 0.5) - shore(at - axis * 0.5);
                let out = V(slope(V(1.0, 0.0, 0.0)), slope(V(0.0, 1.0, 0.0)), 0.0).unit();
                let load = (mass * (60.0 * hard * depth - 14.0 * hard * self.velocity.dot(out)))
                    .clamp(0.0, mass * 60.0 * hard);
                self.cause = Cause::Water;
                pushes.push((out * load, at - self.place));
            }
        }
        let limit = self.terrain.limit as f64 / 1e6;
        for (value, axis) in [
            (self.place.0, V(1.0, 0.0, 0.0)),
            (self.place.1, V(0.0, 1.0, 0.0)),
        ] {
            let over = value.abs() - limit;
            if over > 0.0 {
                let out = axis * if value > 0.0 { -1.0 } else { 1.0 };
                let load = mass * (12.0 * over - 6.0 * self.velocity.dot(out)).max(0.0);
                pushes.push((out * load, V::default()));
                self.cause = Cause::Edge;
            }
        }
        pushes
    }

    fn judge(&mut self) {
        let flat = self.up().2 < 0.45 || self.fallen();
        let over = self.lying && flat && self.velocity.length() < 1.0;
        self.overturned = if over { self.overturned + 1 } else { 0 };
        if self.overturned > 10 && self.phase != Phase::Tipped {
            self.attempts += 1;
            self.enter(Phase::Tipped);
        }
        if self.cause == Cause::None {
            self.cause = if self.failed {
                Cause::Failure
            } else if self.slip > 0.3 && self.speed().abs() < 1.0 {
                Cause::Slope
            } else {
                Cause::None
            };
        }
    }

    pub fn frame(&self) -> Frame {
        let milli = |v: f64| (v * 1e3).round() as i64;
        let row = |v: V, k: f64| [v.0, v.1, v.2].map(|c| (c * k).round() as i64);
        let Q(w, V(x, y, z)) = self.attitude;
        let (heading, reach) = (self.heading(), 1.0);
        let level = |p: V| self.surface(p.0, p.1);
        let side = V(heading.1, -heading.0, 0.0);
        let slope =
            |d: V| (level(self.place + d * reach) - level(self.place - d * reach)) / (2.0 * reach);
        let ground = (0..4).filter(|i| self.wheels[*i].grounded);
        Frame {
            tick: self.tick,
            place: row(self.place, 1e3),
            attitude: [w, x, y, z].map(|c| (c * 1e6).round() as i64),
            velocity: row(self.velocity, 1e3),
            spin: row(self.spin, 1e3),
            speed: milli(self.speed()),
            curve: milli(self.bend),
            wheel: self.wheels.map(|wheel| milli(wheel.pace)),
            travel: self.wheels.map(|wheel| milli(wheel.rolled)),
            stroke: self.wheels.map(|wheel| milli(wheel.stroke)),
            ground: match &self.legs {
                Some(legs) => legs.planted(),
                None => ground.fold(0, |bits, i| bits | 1 << i),
            },
            slip: milli(self.slip),
            grip: milli(self.grip),
            grade: milli(slope(heading)),
            cross: milli(slope(side)),
            sand: self.terrain.sand(micro(self.place.0), micro(self.place.1)) / 1000,
            mode: self.mode,
            phase: self.phase,
            cause: self.cause,
            attempts: self.attempts,
            goal: self.goal,
            traction_loss: self.failed,
            route: self.route.as_ref().filter(|_| self.changed).map(|route| {
                let points = route.points.iter();
                points.map(|(x, y)| [x / 1000, y / 1000]).collect()
            }),
            unreachable: self.route.as_ref().is_some_and(|route| !route.complete),
            wind: self
                .boat
                .map(|boat| [milli(boat.wind.0), milli(boat.wind.1)]),
            trim: self
                .boat
                .filter(|boat| boat.sail)
                .map(|boat| milli(boat.trim)),
            feet: self
                .legs
                .as_ref()
                .map(|legs| legs.tips().map(|p| row(p, 1e3))),
        }
    }
}

#[cfg(test)]
impl Buggies {
    /// Para os testes: altura da superfície em milímetros sob um ponto em milímetros.
    pub fn surface_at(&self, place: [i64; 3]) -> i64 {
        (self.surface(place[0] as f64 / 1e3, place[1] as f64 / 1e3) * 1e3) as i64
    }
}
