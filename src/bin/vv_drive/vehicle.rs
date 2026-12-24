//! Modelo reduzido do veículo recreativo. Seis rodas motrizes, quatro direcionais,
//! aderência limitada pelo solo e pela inclinação. Não representa um veículo real:
//! a velocidade é muito superior à do Perseverance e os parâmetros não foram calibrados.
use super::fixed::{PPM, TURN, approach, cos, hypot, sin};
use super::terrain::Terrain;

/// Dez subpassos de 10 ms por passo de 100 ms.
const SUBSTEPS: i64 = 10;
const RATE: i64 = 100;

pub const MAX_FORWARD: i64 = 3_000_000;
pub const MAX_REVERSE: i64 = 1_200_000;
const ACCELERATION: i64 = 1_100_000;
const MOTOR_LIMIT: i64 = 2_600_000;
pub const BRAKING: i64 = 2_200_000;
pub const COASTING: i64 = 450_000;
/// Raio mínimo de 2,8 m.
pub const MAX_CURVATURE: i64 = 357_143;
const CURVATURE_RATE: i64 = 420_000;
const LATERAL_LIMIT: i64 = 1_500_000;
const PIVOT_BLEND_RATE: i64 = 1_000_000;
const PIVOT_YAW_RATE: i64 = 22 * PPM;
const PIVOT_YAW_RAMP: i64 = 45 * PPM;
pub const PIVOT_SPEED: i64 = 120_000;

/// Falha injetada: solo solto em que as rodas se enterram.
const GRIP_FAILED: i64 = 20_000;
const ROLLING_FAILED: i64 = 300_000;
/// Aderência cinética relativa à estática.
const KINETIC: i64 = 850_000;

pub const BODY_RADIUS: i64 = 1_350_000;
pub const BODY_OFFSET: i64 = 550_000;

/// Posição de cada roda (direita, frente): FE, FD, ME, MD, TE, TD.
pub const WHEELS: [(i64, i64); 6] = [
    (-1_100_000, 1_094_700),
    (1_100_000, 1_094_700),
    (-1_100_000, -90_000),
    (1_100_000, -90_000),
    (-1_100_000, -1_164_700),
    (1_100_000, -1_164_700),
];
const WHEELBASE: i64 = 2_259_400;
const TRACK: i64 = 2_200_000;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Demand {
    pub speed: i64,
    /// Taxa de travagem quando a velocidade pedida diminui.
    pub slowing: i64,
    pub curvature: i64,
    /// Rotação no lugar, em partes por milhão da taxa máxima.
    pub pivot: i64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Contact {
    Free,
    Edge,
    Stone,
    /// Pedra tocada pela metade traseira.
    Rear,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Vehicle {
    pub x: i64,
    pub y: i64,
    pub yaw: i64,
    /// Velocidades no referencial do veículo: longitudinal e lateral (positiva à direita).
    pub speed: i64,
    pub drift: i64,
    pub wheel_speed: i64,
    pub curvature: i64,
    pub pivot: i64,
    pub yaw_rate: i64,
    /// Oscilação do corpo relativa à suspensão: arfagem, rolamento (µ°) e altura (µm).
    pub sway: [i64; 3],
    sway_rate: [i64; 3],
    pub travel: [i64; 6],
    pub slip: i64,
    pub grip: i64,
    pub contact: Contact,
}

#[derive(Clone, Copy)]
pub struct Ground {
    /// Declive longitudinal (positivo a subir) e transversal (positivo com a direita mais alta).
    pub grade: i64,
    pub cross: i64,
    pub height: i64,
    pub sand: i64,
}

impl Vehicle {
    pub fn at(x: i64, y: i64, yaw: i64) -> Self {
        Self {
            x,
            y,
            yaw,
            speed: 0,
            drift: 0,
            wheel_speed: 0,
            curvature: 0,
            pivot: 0,
            yaw_rate: 0,
            sway: [0; 3],
            sway_rate: [0; 3],
            travel: [0; 6],
            slip: 0,
            grip: 0,
            contact: Contact::Free,
        }
    }

    pub fn ground(&self, terrain: &Terrain) -> Ground {
        let (s, c) = (sin(self.yaw), cos(self.yaw));
        let mut heights = [0; 6];
        let mut sand = 0;
        for (height, (right, front)) in heights.iter_mut().zip(WHEELS) {
            let x = self.x + (right * c + front * s) / PPM;
            let y = self.y + (front * c - right * s) / PPM;
            *height = terrain.height(x, y);
            sand += terrain.sand(x, y);
        }
        let [fl, fr, ml, mr, rl, rr] = heights;
        Ground {
            grade: (fl + fr - rl - rr) / 2 * PPM / WHEELBASE,
            cross: (fr + mr + rr - fl - ml - rl) / 3 * PPM / TRACK,
            height: heights.iter().sum::<i64>() / 6,
            sand: sand / 6,
        }
    }

    pub fn advance(&mut self, terrain: &Terrain, demand: Demand, failed: bool) {
        self.slip = 0;
        self.grip = 0;
        self.contact = Contact::Free;
        let mut ground = self.ground(terrain);
        for _ in 0..SUBSTEPS {
            ground = self.substep(terrain, ground, demand, failed);
        }
    }

    fn substep(
        &mut self,
        terrain: &Terrain,
        ground: Ground,
        demand: Demand,
        failed: bool,
    ) -> Ground {
        let pace = terrain.pace;
        self.actuate(demand, pace);
        // Componente vertical da normal ao terreno.
        let normal = PPM * PPM / hypot(PPM, hypot(ground.grade, ground.cross));
        let load = terrain.gravity * normal / PPM;
        let pull = -load * ground.grade / PPM;
        let side = -load * ground.cross / PPM;
        let mix = |[crust, sand]: [i64; 2]| crust + (sand - crust) * ground.sand / PPM;
        let (grip, rolling) = if failed {
            (GRIP_FAILED, ROLLING_FAILED)
        } else {
            (mix(terrain.soil.grip), mix(terrain.soil.rolling))
        };
        let capacity = load * grip / PPM;
        let resistance = load * rolling / PPM;

        // Longitudinal: os motores seguem a velocidade pedida até ao limite de aderência.
        let wanted = ((self.wheel_speed - self.speed) * 8)
            .clamp(-MOTOR_LIMIT * pace / PPM, MOTOR_LIMIT * pace / PPM);
        let motion = if self.speed != 0 {
            self.speed.signum()
        } else {
            self.wheel_speed.signum()
        };
        let needed = wanted - pull + resistance * motion;
        let sliding = needed.abs() > capacity;
        let force = if sliding {
            needed.signum() * capacity * KINETIC / PPM
        } else {
            needed
        };
        let previous = self.speed;
        if sliding {
            let push = force + pull;
            // O atrito de rolamento opõe-se ao movimento e segura o veículo parado.
            let drag = if self.speed == 0 {
                -push.clamp(-resistance, resistance)
            } else {
                -self.speed.signum() * resistance
            };
            let next = self.speed + (push + drag) / RATE;
            self.speed = if self.speed != 0
                && next.signum() == -self.speed.signum()
                && push.abs() <= resistance
            {
                0
            } else {
                next
            };
        } else {
            self.speed += wanted / RATE;
            if self.wheel_speed == 0 && self.speed.abs() < 2_000 {
                self.speed = 0;
            }
        }
        let gap = (self.wheel_speed - self.speed).abs();
        let reference = self.wheel_speed.abs().max(self.speed.abs());
        if sliding && gap > 60_000 {
            self.slip = self.slip.max((gap * PPM / reference.max(100_000)).min(PPM));
        }

        // Lateral: a aderência restante segura a força centrípeta e o declive transversal.
        let arc = self.speed * self.curvature / PPM * 57_296 / 1000;
        let turning = self.pivot == PPM && demand.pivot != 0;
        let spin = if turning && !failed {
            PIVOT_YAW_RATE * demand.pivot / PPM
        } else {
            0
        };
        if self.pivot > 0 {
            self.yaw_rate = approach(self.yaw_rate, spin, PIVOT_YAW_RAMP / RATE);
            if turning && failed {
                self.slip = PPM;
            }
        } else {
            self.yaw_rate = arc;
        }
        let centripetal = self.speed * (self.yaw_rate / 1000) / 57_296;
        let holding = -side + centripetal - self.drift * 7;
        let rest = (capacity * capacity - force * force).max(0).isqrt() + resistance;
        let lateral = holding.clamp(-rest, rest);
        self.drift += (lateral + side - centripetal) / RATE;
        if self.drift.abs() < 1_000 {
            self.drift = 0;
        }
        self.grip = self
            .grip
            .max((hypot(needed, holding) * PPM / capacity.max(1)).min(PPM));

        self.step_body(terrain, normal);
        self.roll_wheels(if turning {
            PIVOT_YAW_RATE * demand.pivot / PPM
        } else {
            0
        });
        let next = self.ground(terrain);
        self.settle((self.speed - previous) * RATE, centripetal, ground, next);
        next
    }

    fn actuate(&mut self, demand: Demand, pace: i64) {
        let turning = demand.pivot != 0 && self.speed.abs() < PIVOT_SPEED;
        let blend = PIVOT_BLEND_RATE / RATE;
        if turning {
            self.pivot = (self.pivot + blend).min(PPM);
        } else if self.yaw_rate == 0 || self.pivot < PPM {
            self.pivot = (self.pivot - blend).max(0);
        }
        // As rodas só voltam a tracionar em arco com a direção alinhada.
        let target = if self.pivot > 0 { 0 } else { demand.speed };
        let slowing =
            target.abs() < self.wheel_speed.abs() || target.signum() == -self.wheel_speed.signum();
        let rate = if slowing {
            demand.slowing.max(COASTING)
        } else {
            ACCELERATION
        };
        self.wheel_speed = approach(self.wheel_speed, target, rate * pace / PPM / RATE);
        let square = (self.speed / 1000).pow(2).max(1);
        let limit = MAX_CURVATURE.min(LATERAL_LIMIT * pace / PPM * PPM / square);
        let curve = if self.pivot > 0 {
            0
        } else {
            demand.curvature.clamp(-limit, limit)
        };
        self.curvature = approach(self.curvature, curve, CURVATURE_RATE / RATE);
    }

    fn step_body(&mut self, terrain: &Terrain, normal: i64) {
        let yaw = (self.yaw + self.yaw_rate / RATE).rem_euclid(TURN);
        let (s, c) = (sin(yaw), cos(yaw));
        let ahead = self.speed * normal / PPM;
        let x = self.x + (ahead * s + self.drift * c) / PPM / RATE;
        let y = self.y + (ahead * c - self.drift * s) / PPM / RATE;
        if x.abs() > terrain.limit || y.abs() > terrain.limit {
            let outward = (x.abs() > terrain.limit && x.abs() > self.x.abs())
                || (y.abs() > terrain.limit && y.abs() > self.y.abs());
            if outward {
                self.halt(Contact::Edge);
                return;
            }
        }
        // Folga do corpo à frente e atrás.
        let reach = |x: i64, y: i64, s: i64, c: i64| {
            [BODY_OFFSET, -BODY_OFFSET]
                .map(|o| terrain.clearance(x + o * s / PPM, y + o * c / PPM) - BODY_RADIUS)
        };
        let [front, rear] = reach(x, y, s, c);
        let [front_before, rear_before] = reach(self.x, self.y, sin(self.yaw), cos(self.yaw));
        let after = front.min(rear);
        if after < 0 && after < front_before.min(rear_before) {
            self.halt(if rear < front {
                Contact::Rear
            } else {
                Contact::Stone
            });
            return;
        }
        (self.x, self.y, self.yaw) = (x, y, yaw);
    }

    fn halt(&mut self, contact: Contact) {
        self.contact = contact;
        self.speed = 0;
        self.drift = 0;
        self.wheel_speed = 0;
        self.yaw_rate = 0;
    }

    fn roll_wheels(&mut self, spin: i64) {
        // Em rotação no lugar, µ°/s convertidos em µrad/s.
        let turn = spin * 1000 / 57_296;
        for (travel, (right, front)) in self.travel.iter_mut().zip(WHEELS) {
            let pace = if self.pivot > 0 {
                let arm = if front == -90_000 {
                    right.abs()
                } else {
                    hypot(right, front)
                };
                -right.signum() * turn * arm / PPM
            } else {
                let along = PPM - self.curvature * right / PPM;
                let across = if front == -90_000 {
                    0
                } else {
                    self.curvature * front / PPM
                };
                self.wheel_speed * hypot(along, across) / PPM
            };
            *travel += pace / RATE;
        }
    }

    /// Massa do corpo sobre rodas flexíveis. Só serve a apresentação e não altera a trajetória.
    fn settle(&mut self, acceleration: i64, centripetal: i64, before: Ground, after: Ground) {
        // Arfagem positiva levanta a frente. Rolamento positivo baixa a direita.
        let targets = [acceleration * 7 / 10, -centripetal * 9 / 10, 0];
        let lag = [
            (after.grade - before.grade) * 57 * 3 / 10,
            (before.cross - after.cross) * 57 * 3 / 10,
            (after.height - before.height) * 3 / 10,
        ];
        let limits = [3 * PPM, 3 * PPM, 30_000];
        for i in 0..3 {
            let offset = self.sway[i] - lag[i];
            // Frequência própria de 9 rad/s e amortecimento de 0,5.
            self.sway_rate[i] += ((targets[i] - offset) * 81 - self.sway_rate[i] * 9) / RATE;
            self.sway[i] = (offset + self.sway_rate[i] / RATE).clamp(-limits[i], limits[i]);
        }
    }
}
