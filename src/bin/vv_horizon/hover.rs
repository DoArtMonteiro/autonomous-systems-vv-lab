//! Lontra: hovercraft anfíbio sobre uma almofada de ar. Quatro pontos da saia empurram como
//! molas, a ventoinha empurra no rumo e nada agarra de lado, pelo que derrapa nas curvas. Passa
//! sobre a água e precisa de atmosfera densa. Coeficientes plausíveis, não calibrados.
use super::terrain::Terrain;
use super::vector::V;
use super::wheels::{Buggies, Demand};

/// Densidade mínima para a almofada de ar.
pub const THICK: f64 = 0.5;
/// Fração da velocidade lateral anulada por segundo pelos lemes e pela saia.
const KEEL: f64 = 0.8;
/// Aceleração lateral que o piloto conta ter para curvar.
pub const HOLD: f64 = 4.0;

/// O mesmo terreno sem a barreira da água, para planear e travar só em pedras.
pub fn chart(data: &'static [u8]) -> Result<Terrain, &'static str> {
    let mut chart = Terrain::load(data)?;
    chart.water.clear();
    Ok(chart)
}

impl Buggies {
    pub(super) fn floating(&self) -> bool {
        self.chart.is_some()
    }

    /// Um passo da almofada: força e binário no referencial do mundo.
    pub(super) fn cushion(&mut self, demand: Demand, dt: f64) -> (V, V) {
        let share = self.spec.mass / 4.0;
        let spring = share * self.gravity / self.spec.sag;
        let damper = 2.0 * self.spec.damping * (spring * share).sqrt();
        let (mut force, mut torque) = (V::default(), V::default());
        let mut carried = 0.0;
        for index in 0..4 {
            let (x, y) = self.mount(index);
            let arm = V(x, y, -self.spec.centre);
            let at = self.place + self.attitude.turn(arm);
            let face = self.face(at);
            let depth = (self.surface(at.0, at.1) + self.spec.travel - at.2) * face.2;
            let wheel = &mut self.wheels[index];
            // A ventoinha gira com o pedido, para se ver o motor a trabalhar.
            let spin = 6.0 + 1.5 * demand.speed.abs();
            wheel.pace += (spin - wheel.pace).clamp(-4.0 * dt, 4.0 * dt);
            wheel.rolled += wheel.pace * dt;
            if depth <= 0.0 {
                (wheel.stroke, wheel.grounded) = (0.0, false);
                continue;
            }
            (wheel.stroke, wheel.grounded) = (depth.min(self.spec.travel), true);
            let closing = -self.velocity_at(arm).dot(face);
            let load = (spring * depth + damper * closing).clamp(0.0, self.spec.mass * 30.0);
            let push = face * load;
            force = force + push;
            torque = torque + (at - self.place).cross(push);
            carried += 0.25;
        }
        if carried > 0.0 {
            let up = self.up();
            let ahead = self.attitude.turn(V(0.0, 1.0, 0.0));
            let right = ahead.cross(up);
            let (along, across) = (self.velocity.dot(ahead), self.velocity.dot(right));
            let gap = demand.speed - along;
            let most = if gap * along < 0.0 {
                demand.slowing
            } else {
                self.spec.push
            };
            // Compensa a inclinação dentro do limite da ventoinha.
            let climb = if gap * ahead.2 > 0.0 {
                self.gravity * ahead.2
            } else {
                0.0
            };
            let parked = demand.speed == 0.0;
            let thrust =
                if self.failed { 0.25 } else { 1.0 } * ((gap * 1.5).clamp(-most, most) + climb);
            let side = (-across * KEEL).clamp(-HOLD, HOLD);
            // Parado, os remos de travagem seguram o veículo numa ligeira inclinação.
            let hold = if parked {
                (self.velocity.flat() * -1.2).within(self.spec.brake)
            } else {
                right * side
            };
            force = force + (ahead * thrust + hold) * (self.spec.mass * carried);
            self.grip = self.grip.max((side.abs() / HOLD).min(1.0));
            if across.abs() > 1.0 {
                self.slip = self.slip.max((across.abs() / self.spec.top).min(1.0));
            }
            // Os lemes rodam o veículo mesmo parado; o sentido segue a marcha.
            let pace = 0.5 * (along + demand.speed);
            let rate = -self.bend * pace.signum() * pace.abs().clamp(3.0, 9.0);
            let rate = if demand.bend == 0.0 && parked {
                0.0
            } else {
                rate
            };
            let body = self.attitude.back(up);
            let spin = self.attitude.turn(self.spin).dot(up);
            let turn = (rate - spin) * 2.5 * self.spec.mass * self.spec.gyration.2;
            torque = torque + self.attitude.turn(body * turn);
        }
        (force, torque)
    }
}
