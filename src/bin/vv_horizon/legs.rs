//! Caranguejo: explorador de seis pernas. Anda em trípode, com três pés no solo e três no ar.
//! Cada pé escolhe onde pousa, longe de pedras e de degraus, e o corpo assenta nos que estão no
//! solo. Passa por cima das pedras pequenas que as rodas contornam e sobe declives maiores.
//! Modelo de brincar: as articulações não têm binário nem limites próprios.
use super::terrain::{Stone, Terrain};
use super::vector::V;
use super::wheels::{Buggies, Demand, ground, micro};

/// Raio até ao qual uma pedra se transpõe, em micrómetros.
pub const STEP_OVER: i64 = 700_000;
/// Exigência dos declives em relação às rodas, em partes por milhão.
pub const EFFORT: i64 = 640_000;
/// Duração de uma passada no ar, em segundos.
const SWING: f64 = 0.42;
/// Afastamento do repouso que obriga um pé a mudar de sítio, em metros, a andar e parado.
const STRAIN: (f64, f64) = (0.20, 0.12);
/// Frequência e amortecimento da altura do corpo.
const RATE: f64 = 9.0;
/// Alcance máximo de um pé a partir do repouso, em metros.
const REACH: f64 = 1.1;

/// Posição de repouso de cada pé: direita e frente do centro. Ordem: frente, meio e trás, com a
/// esquerda antes da direita.
pub const REST: [(f64, f64); 6] = [
    (-2.15, 2.15),
    (2.15, 2.15),
    (-2.60, 0.0),
    (2.60, 0.0),
    (-2.15, -2.15),
    (2.15, -2.15),
];

#[derive(Clone, Copy, Default)]
struct Foot {
    at: V,
    from: V,
    to: V,
    /// Progresso da passada, de 0 a 1. `None` com o pé no solo.
    swing: Option<f64>,
}

pub(super) struct Legs {
    feet: [Foot; 6],
    /// Pedras que o corpo transpõe e os pés evitam.
    rocks: Vec<Stone>,
    /// Trípode que deu o último passo.
    last: usize,
}

/// Trípode de cada perna.
fn group(index: usize) -> usize {
    usize::from(matches!(index, 1 | 2 | 5))
}

impl Legs {
    /// Separa as pedras pequenas do terreno, que deixam de contar como obstáculo.
    pub fn new(terrain: &mut Terrain) -> Self {
        let stones = std::mem::take(&mut terrain.stones);
        let (rocks, stones) = stones.into_iter().partition(|s| s.radius < STEP_OVER);
        terrain.stones = stones;
        terrain.effort = EFFORT;
        Self {
            feet: [Foot::default(); 6],
            rocks,
            last: 0,
        }
    }

    /// Pousa os seis pés em repouso à volta do corpo.
    pub fn plant(&mut self, terrain: &Terrain, place: V, ahead: V) {
        let right = V(ahead.1, -ahead.0, 0.0);
        for (foot, (x, y)) in self.feet.iter_mut().zip(REST) {
            let at = place.flat() + right * x + ahead * y;
            *foot = Foot {
                at: V(at.0, at.1, ground(terrain, at.0, at.1)),
                ..Foot::default()
            };
        }
    }

    pub fn tips(&self) -> [V; 6] {
        self.feet.map(|foot| foot.at)
    }

    pub fn planted(&self) -> u8 {
        (0..6).fold(0, |bits, i| {
            bits | u8::from(self.feet[i].swing.is_none()) << i
        })
    }

    /// Apoio firme perto de `at`: fora das pedras e da água e com o menor degrau.
    fn hold(&self, terrain: &Terrain, at: V) -> V {
        const D: f64 = std::f64::consts::FRAC_1_SQRT_2;
        const AROUND: [(f64, f64); 9] = [
            (0.0, 0.0),
            (1.0, 0.0),
            (-1.0, 0.0),
            (0.0, 1.0),
            (0.0, -1.0),
            (D, D),
            (-D, D),
            (D, -D),
            (-D, -D),
        ];
        let mut best = (f64::MAX, at);
        for reach in [0.28, 0.55, 0.85] {
            for (x, y) in AROUND {
                let p = at + V(x * reach, y * reach, 0.0);
                let level = |a: f64, b: f64| ground(terrain, p.0 + a, p.1 + b);
                let tilt = (level(0.2, 0.0) - level(-0.2, 0.0)).abs()
                    + (level(0.0, 0.2) - level(0.0, -0.2)).abs();
                let blocked = self.rocks.iter().chain(&terrain.stones).any(|s| {
                    let away = p.flat() - V(s.x as f64 / 1e6, s.y as f64 / 1e6, 0.0);
                    away.length() < s.radius as f64 / 1e6 + 0.16
                }) || terrain.shore(micro(p.0), micro(p.1)) < 200_000;
                let cost =
                    tilt + 0.5 * reach * (x * x + y * y).sqrt() + if blocked { 10.0 } else { 0.0 };
                if cost < best.0 - 1e-9 {
                    best = (cost, V(p.0, p.1, level(0.0, 0.0)));
                }
            }
            if best.0 < 1.0 {
                break;
            }
        }
        best.1
    }
}

impl Buggies {
    /// Um passo das pernas: move os pés e devolve força e binário no referencial do mundo.
    pub(super) fn stride(&mut self, demand: Demand, dt: f64) -> (V, V) {
        let Some(mut legs) = self.legs.take() else {
            return (V::default(), V::default());
        };
        let ahead = self.heading();
        let right = V(ahead.1, -ahead.0, 0.0);
        let mass = self.spec.mass;
        let centre = self.spec.centre;
        // Roda no lugar: a curvatura pedida vale como à velocidade mínima de viragem.
        let pace = if demand.speed < 0.0 {
            demand.speed.min(-0.9)
        } else {
            demand.speed.max(0.9)
        };
        let rate = -self.bend * pace;
        let moving = demand.speed != 0.0 || rate.abs() > 0.03;
        let wanted = ahead * demand.speed;
        let nominal = |(x, y): (f64, f64)| self.place.flat() + right * x + ahead * y;
        let drift = self.velocity.flat();
        // O alvo antecipa o avanço durante a passada e metade do apoio seguinte.
        let target = |rest: (f64, f64)| {
            let arm = right * rest.0 + ahead * rest.1;
            let turn = V(-arm.1, arm.0, 0.0) * rate;
            nominal(rest) + ((drift + wanted) * 0.5 + turn).within(REACH / SWING) * (1.35 * SWING)
        };
        let swinging = legs.feet.iter().any(|foot| foot.swing.is_some());
        for index in 0..6 {
            let mut foot = legs.feet[index];
            if let Some(mut progress) = foot.swing {
                progress += dt / SWING;
                if progress >= 1.0 {
                    foot.at = foot.to;
                    foot.swing = None;
                } else {
                    let ease = progress * progress * (3.0 - 2.0 * progress);
                    let lift = 0.32 + 0.5 * (foot.to.2 - foot.from.2).abs();
                    foot.at = foot.from + (foot.to - foot.from) * ease;
                    foot.at.2 += 4.0 * lift * progress * (1.0 - progress);
                    foot.swing = Some(progress);
                }
                legs.feet[index] = foot;
            }
        }
        if !swinging {
            let strain = if moving { STRAIN.0 } else { STRAIN.1 };
            let worst = |side: usize| {
                (0..6)
                    .filter(|i| group(*i) == side)
                    .map(|i| (legs.feet[i].at.flat() - nominal(REST[i])).length())
                    .fold(0.0, f64::max)
            };
            // Alterna os trípodes. Parado, só arruma quem ficou longe do repouso.
            let next = [1 - legs.last, legs.last]
                .into_iter()
                .find(|side| worst(*side) > strain);
            if let Some(side) = next {
                legs.last = side;
                for index in (0..6).filter(|i| group(*i) == side) {
                    let at = if moving {
                        target(REST[index])
                    } else {
                        nominal(REST[index])
                    };
                    let to = legs.hold(&self.terrain, at);
                    let foot = &mut legs.feet[index];
                    (foot.from, foot.to, foot.swing) = (foot.at, to, Some(0.0));
                }
            }
        }
        // Um pé que o corpo deixou para trás, depois de uma queda ou de um empurrão, larga o solo.
        let mut apoio: Vec<V> = Vec::with_capacity(6);
        for (foot, rest) in legs.feet.iter_mut().zip(REST) {
            if foot.swing.is_some() {
                continue;
            }
            let away = (foot.at.flat() - nominal(rest)).length();
            if away > 1.6 * REACH {
                let p = nominal(rest);
                foot.at = V(p.0, p.1, ground(&self.terrain, p.0, p.1));
            }
            apoio.push(foot.at);
        }
        for (index, wheel) in self.wheels.iter_mut().enumerate() {
            wheel.grounded = legs.feet[[0, 1, 4, 5][index]].swing.is_none();
        }
        let count = apoio.len().max(1) as f64;
        let mean = apoio.iter().fold(V::default(), |sum, p| sum + *p) * (1.0 / count);
        let (mut force, mut torque) = (V::default(), V::default());
        // Plano dos seis pés, os do ar no sítio de onde partiram ou para onde vão.
        let level = |i: usize| {
            let foot = legs.feet[i];
            foot.swing
                .map_or(foot.at.2, |p| foot.from.2 + (foot.to.2 - foot.from.2) * p)
        };
        let pitch = (level(0) + level(1) - level(4) - level(5)) / (2.0 * 4.3);
        let roll = (level(1) + level(3) + level(5) - level(0) - level(2) - level(4)) / (3.0 * 4.6);
        let middle = (0..6).map(level).sum::<f64>() / 6.0;
        let height = self.place.2 - middle;
        // Acima do alcance das pernas, o corpo cai.
        if height < centre + 0.35 && !apoio.is_empty() && self.up().2 > 0.4 {
            let lift =
                self.gravity + RATE * RATE * (centre - height) - 1.5 * RATE * self.velocity.2;
            let load = lift.clamp(0.0, 3.0 * self.gravity);
            let gap = wanted - drift;
            let most = if gap.dot(drift) < 0.0 || demand.speed == 0.0 {
                demand.slowing.max(1.0)
            } else {
                self.spec.push
            };
            let grade = V(0.0, 0.0, 1.0) - (ahead * pitch + right * roll);
            let face = grade.unit();
            // O solo dá o que o declive puxa e o que o passo pede, até ao limite do atrito.
            let pull = face.flat() * (load * face.2);
            let need = (gap * 5.0).within(most) - pull;
            let limit = self.hold() * load / self.gravity;
            let given = need.within(limit);
            if need.length() > limit {
                self.slip = self
                    .slip
                    .max(((need.length() - limit) / limit.max(0.1)).min(1.0));
            }
            self.grip = self.grip.max((need.length() / limit.max(0.1)).min(1.0));
            force = (given + pull + V(0.0, 0.0, load)) * mass;
            // O corpo acompanha parte da inclinação do solo.
            let aim = (V(0.0, 0.0, 1.0) - (ahead * pitch + right * roll) * 0.7).unit();
            let error = self.attitude.back(self.up().cross(aim));
            let spin = self.spin;
            let turning = self.spec.gyration;
            let twist = V(
                (30.0 * error.0 - 9.0 * spin.0) * turning.0,
                (30.0 * error.1 - 9.0 * spin.1) * turning.1,
                (rate - spin.2) * 6.0 * turning.2,
            ) * mass;
            torque = self.attitude.turn(twist);
        }
        let _ = mean;
        self.legs = Some(legs);
        (force, torque)
    }
}
