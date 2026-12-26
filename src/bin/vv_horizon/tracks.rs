//! Marmota: limpa-neves de lagartas. Vira pela diferença de velocidade entre as duas lagartas e,
//! quase parado, roda no lugar com uma a andar para a frente e a outra para trás. Cada lagarta
//! assenta em cinco apoios ao longo do solo, pisa com pouca pressão e agarra mais do que um pneu.
//! Os contactos publicados são as pontas: 0 e 2 à esquerda, 1 e 3 à direita. Valores plausíveis,
//! não calibrados.
use super::fixed::PPM;
use super::vector::V;
use super::wheels::{Buggies, Demand, Spec, Tyre, Wheel};

/// Aderência em relação a um pneu, fração que resta com a falha de tração e resistência que a
/// falha acrescenta.
pub const GRIP: f64 = 1.3;
pub const FAILED_GRIP: f64 = 0.55;
pub const FAILED_ROLLING: f64 = 0.04;
/// Exigência dos declives em relação às rodas, em partes por milhão.
pub const EFFORT: i64 = 700_000;
/// Posição dos apoios ao longo da lagarta, em metros do centro.
const STATIONS: [f64; 5] = [1.7, 0.85, 0.0, -0.85, -1.7];
/// Velocidade mínima a que a curvatura pedida vale, para rodar no lugar.
const PIVOT: f64 = 1.6;
/// Guinada máxima, em rad/s, e correção do que falta para a atingir.
const YAW: f64 = 0.8;
const CORRECTION: f64 = 0.8;

#[derive(Clone, Copy, Default)]
pub(super) struct Tracks {
    stations: [[Wheel; 5]; 2],
}

/// Se o piloto deve rodar no lugar: começa com o destino a mais de 50 graus do rumo e só larga
/// quando o tem quase à frente. O corpo é comprido e um arco largo bate nas paredes.
pub(super) fn turns(along: f64, gap: f64, turning: bool) -> bool {
    along < if turning { 0.95 } else { 0.64 } * gap
}

/// Pedido do piloto para rodar no lugar para o lado do destino.
pub(super) fn pivot(across: f64, spec: &Spec) -> Demand {
    Demand {
        speed: 0.0,
        slowing: spec.brake * 0.6,
        bend: if across >= 0.0 { spec.bend } else { -spec.bend },
    }
}

impl Buggies {
    /// As lagartas planeiam rotas mais íngremes do que as rodas. Depois de ficar presa numa,
    /// até haver outro destino, a Marmota planeia como elas.
    pub(super) fn daring(&mut self, yes: bool) {
        if self.tracks.is_some() {
            self.terrain.effort = if yes { EFFORT } else { PPM };
        }
    }

    /// Um passo das lagartas: força e braço de cada apoio, no referencial do mundo.
    pub(super) fn crawl(&mut self, demand: Demand, dt: f64) -> Vec<(V, V)> {
        let Some(mut tracks) = self.tracks else {
            return Vec::new();
        };
        let pace = if demand.speed < 0.0 {
            demand.speed.min(-PIVOT)
        } else {
            demand.speed.max(PIVOT)
        };
        // Positiva para a direita, como a curvatura.
        let rate = (self.bend * pace).clamp(-YAW, YAW);
        let turned = -self.attitude.turn(self.spin).dot(self.up());
        let spread = if rate == 0.0 {
            0.0
        } else {
            (rate + CORRECTION * (rate - turned)) * self.spec.track / 2.0
        };
        // O escorregamento de lado mede-se a meio: resiste a derrapar, mas não à guinada, que as
        // lagartas fazem arrastando.
        let share = self.spec.mass / 10.0;
        let mut pushes = Vec::with_capacity(10);
        for (side, x) in [-0.5, 0.5].into_iter().enumerate() {
            let belt = (demand.speed - 2.0 * x * spread).clamp(-self.spec.top, self.spec.top);
            for (station, y) in STATIONS.into_iter().enumerate() {
                let tyre = Tyre {
                    arm: V(x * self.spec.track, y, -self.spec.centre - self.spec.sag),
                    share,
                    angle: 0.0,
                    drive: 1.0,
                    sway: V(x * self.spec.track, 0.0, -self.spec.centre - self.spec.sag),
                    spare: false,
                };
                let ask = Demand {
                    speed: belt,
                    ..demand
                };
                pushes.extend(self.contact(&mut tracks.stations[side][station], tyre, ask));
            }
        }
        for (index, wheel) in self.wheels.iter_mut().enumerate() {
            let belt = &tracks.stations[index % 2];
            let (end, half) = if index < 2 {
                (0, &belt[..3])
            } else {
                (4, &belt[2..])
            };
            wheel.pace = belt.iter().map(|w| w.pace).sum::<f64>() / 5.0;
            wheel.rolled += wheel.pace * dt;
            wheel.stroke = belt[end].stroke;
            wheel.grounded = half.iter().any(|w| w.grounded);
        }
        self.tracks = Some(tracks);
        pushes
    }
}
