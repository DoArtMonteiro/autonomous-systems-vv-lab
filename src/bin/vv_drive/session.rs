//! Estado de uma sessão recreativa: comandos, passagem entre modos e registo de cada passo.
use super::fixed::PPM;
use super::guidance::{Guidance, Phase, observe};
use super::route::Route;
use super::terrain::Terrain;
use super::vehicle::{
    BRAKING, COASTING, Contact, Demand, MAX_CURVATURE, MAX_FORWARD, MAX_REVERSE, PIVOT_SPEED,
    Vehicle,
};
use serde::{Deserialize, Serialize};

pub const MAX_TICKS: u32 = 9000;
/// Margem entre o limite da área e o destino mais afastado.
const GOAL_MARGIN_MM: i64 = 2_000;
/// Passos sem comando antes de a condução assistida retomar a rota.
const HANDBACK: u32 = 5;

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Mode {
    Manual,
    Assist,
    Auto,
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
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Cause {
    None,
    Failure,
    Slope,
    Edge,
    Stone,
    Rear,
    Water,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub struct Frame {
    pub tick: u32,
    pub x_mm: i64,
    pub y_mm: i64,
    pub yaw_mdeg: i64,
    pub speed_mm_s: i64,
    pub drift_mm_s: i64,
    pub wheel_mm_s: i64,
    pub turn_mdeg_s: i64,
    /// Curvatura em milésimos de 1/m e fração de rotação no lugar em milésimos.
    pub curve: i64,
    pub pivot: i64,
    /// Arfagem e rolamento em mgrau e altura em mm.
    pub sway: [i64; 3],
    pub travel_mm: [i64; 6],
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
    /// Rota planeada em milímetros, só no passo em que muda.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub route: Option<Vec<[i64; 2]>>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub unreachable: bool,
}

pub struct Session {
    terrain: Terrain,
    vehicle: Vehicle,
    guidance: Guidance,
    mode: Mode,
    goal: [i32; 2],
    idle: u32,
    failed: bool,
    tick: u32,
    /// Planeia uma rota sobre o mapa. O M25 segue apenas o rumo do destino.
    planned: bool,
    route: Option<Route>,
    changed: bool,
}

impl Session {
    pub fn open(data: &'static [u8], planned: bool) -> Result<Self, &'static str> {
        let terrain = Terrain::load(data)?;
        let (x, y, yaw) = terrain.start;
        let goal = terrain.goal;
        Ok(Self {
            terrain,
            vehicle: Vehicle::at(x, y, yaw),
            guidance: Guidance::default(),
            mode: Mode::Manual,
            goal,
            idle: HANDBACK,
            failed: false,
            tick: 0,
            planned,
            route: None,
            changed: false,
        })
    }

    #[cfg(test)]
    #[allow(dead_code)]
    pub fn parts(&mut self) -> (&Terrain, &mut Vehicle) {
        (&self.terrain, &mut self.vehicle)
    }

    pub fn advance(&mut self, command: Command) -> Result<Frame, &'static str> {
        let unit = -1000..=1000;
        let edge = self.terrain.limit / 1000 - GOAL_MARGIN_MM;
        if self.tick >= MAX_TICKS
            || !unit.contains(&command.steer)
            || !unit.contains(&command.throttle)
            || command.goal.iter().any(|v| i64::from(*v).abs() > edge)
        {
            return Err("Comando fora dos limites.");
        }
        if command.goal != self.goal {
            self.guidance.retarget();
            self.route = None;
        }
        self.changed = false;
        self.goal = command.goal;
        self.mode = command.mode;
        self.failed = command.traction_loss;
        let touched = command.steer != 0 || command.throttle != 0;
        self.idle = if touched {
            0
        } else {
            (self.idle + 1).min(HANDBACK)
        };
        let guided = match command.mode {
            Mode::Manual => false,
            Mode::Assist => self.idle >= HANDBACK,
            Mode::Auto => true,
        };
        let goal = (
            i64::from(self.goal[0]) * 1000,
            i64::from(self.goal[1]) * 1000,
        );
        let demand = if guided {
            let searching = self.guidance.searching();
            let (goal, aim) = self.aim(goal);
            let slack = self.route.as_ref().map_or(0, |route| route.slack);
            self.guidance.decide(&observe(
                &self.terrain,
                &self.vehicle,
                goal,
                aim,
                slack,
                searching,
            ))
        } else {
            self.guidance.release();
            self.route = None;
            let free = if command.mode == Mode::Assist {
                Some(observe(&self.terrain, &self.vehicle, goal, (goal, 0), 0, false).ahead)
            } else {
                None
            };
            let mut demand = manual(&self.vehicle, command.steer, command.throttle);
            // A assistência limita a velocidade perante declives e obstáculos à frente.
            if let Some(path) = free.filter(|_| demand.speed > 0) {
                let room = (path.free - 1_000_000).max(0) / 2;
                let calm = MAX_FORWARD * (PPM - path.hazard / 2) / PPM;
                demand.speed = demand
                    .speed
                    .min(if path.hazard >= PPM { room } else { calm });
                demand.slowing = demand.slowing.max(BRAKING / 2);
            }
            demand
        };
        self.vehicle.advance(&self.terrain, demand, self.failed);
        self.tick += 1;
        Ok(self.frame())
    }

    /// Destino efetivo e ponto a seguir. Um destino sem acesso passa para o fim da rota.
    #[allow(clippy::type_complexity)]
    fn aim(&mut self, goal: (i64, i64)) -> ((i64, i64), ((i64, i64), i64)) {
        if !self.planned {
            return (goal, (goal, 0));
        }
        let place = (self.vehicle.x, self.vehicle.y);
        // Depois de uma procura de saída, a rota anterior deixa de ser de confiança.
        if self.guidance.phase == Phase::Escape {
            self.route = None;
            return (goal, (goal, 0));
        }
        let next = self.route.as_mut().and_then(|route| route.follow(place));
        let next = next.or_else(|| {
            let mut route = Route::plan(&self.terrain, place, goal);
            let aim = route.follow(place);
            self.route = Some(route);
            self.changed = true;
            aim
        });
        let end = self.route.as_ref().and_then(Route::end).unwrap_or(goal);
        (end, next.unwrap_or((end, 0)))
    }

    pub fn frame(&self) -> Frame {
        let vehicle = &self.vehicle;
        let ground = vehicle.ground(&self.terrain);
        // A água entra na folga como uma pedra. É a causa quando é o obstáculo mais próximo.
        let (x, y) = (vehicle.x, vehicle.y);
        let water = self.terrain.shore(x, y) <= self.terrain.clearance(x, y);
        let cause = match vehicle.contact {
            Contact::Stone | Contact::Rear if water => Cause::Water,
            Contact::Edge => Cause::Edge,
            Contact::Stone => Cause::Stone,
            Contact::Rear => Cause::Rear,
            Contact::Free if self.failed => Cause::Failure,
            Contact::Free if vehicle.slip > 200_000 => Cause::Slope,
            Contact::Free => Cause::None,
        };
        Frame {
            tick: self.tick,
            x_mm: vehicle.x / 1000,
            y_mm: vehicle.y / 1000,
            yaw_mdeg: vehicle.yaw / 1000,
            speed_mm_s: vehicle.speed / 1000,
            drift_mm_s: vehicle.drift / 1000,
            wheel_mm_s: vehicle.wheel_speed / 1000,
            turn_mdeg_s: vehicle.yaw_rate / 1000,
            curve: vehicle.curvature / 1000,
            pivot: vehicle.pivot / 1000,
            sway: vehicle.sway.map(|v| v / 1000),
            travel_mm: vehicle.travel.map(|v| v / 1000),
            slip: vehicle.slip / 1000,
            grip: vehicle.grip / 1000,
            grade: ground.grade / 1000,
            cross: ground.cross / 1000,
            sand: ground.sand / 1000,
            mode: self.mode,
            phase: self.guidance.phase,
            cause,
            attempts: self.guidance.attempts,
            goal: self.goal,
            traction_loss: self.failed,
            route: self.route.as_ref().filter(|_| self.changed).map(|route| {
                let points = route.points.iter();
                points.map(|(x, y)| [x / 1000, y / 1000]).collect()
            }),
            unreachable: self.route.as_ref().is_some_and(|route| !route.complete),
        }
    }
}

fn manual(vehicle: &Vehicle, steer: i32, throttle: i32) -> Demand {
    let (steer, throttle) = (i64::from(steer) * 1000, i64::from(throttle) * 1000);
    let braking = throttle != 0
        && throttle.signum() == -vehicle.speed.signum()
        && vehicle.speed.abs() > 100_000;
    let speed = match throttle {
        _ if braking => 0,
        0 => 0,
        t if t > 0 => MAX_FORWARD * t / PPM,
        t => MAX_REVERSE * t / PPM,
    };
    let still = throttle == 0 && vehicle.speed.abs() < PIVOT_SPEED;
    Demand {
        speed,
        slowing: if braking { BRAKING } else { COASTING },
        curvature: MAX_CURVATURE * steer / PPM,
        pivot: if still { steer } else { 0 },
    }
}
