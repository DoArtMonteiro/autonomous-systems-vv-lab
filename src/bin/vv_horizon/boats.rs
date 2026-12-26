//! Barcos: Roaz, lancha semirrígida de socorro, e Garajau, veleiro de quilha. O casco assenta em
//! quatro pontos de impulsão sobre uma ondulação fechada no tempo e na posição. A lancha plana e
//! inclina-se para dentro da curva; o veleiro só anda com o vento e bolina para subir contra ele.
//! Coeficientes plausíveis, não calibrados. A profundidade não altera a resistência.
use super::fixed::{PPM, TURN, sin};
use super::terrain::Terrain;
use super::vector::V;
use super::wheels::{Buggies, Buggy, Demand, micro};

/// Calado para o qual a terra e os baixios contam como barreira, em micrómetros.
pub fn draught(kind: Buggy) -> Option<i64> {
    match kind {
        Buggy::Roaz => Some(700_000),
        Buggy::Garajau => Some(1_700_000),
        _ => None,
    }
}

/// Cosseno do menor ângulo ao vento em que a vela ainda puxa e do ângulo de bolina do piloto.
const DEAD: f64 = 0.80;
const CLOSE: f64 = 0.695;
/// Seno do ângulo de bolina.
const REACHING: f64 = 0.719;
/// Comprimento de um bordo, e o mínimo antes de poder virar outra vez, em metros.
const BOARD: f64 = 70.0;
const SHORTEST: f64 = 14.0;
/// Vento mais fraco com que o veleiro se oferece, em m/s.
const LEAST_WIND: f64 = 4.0;
/// Quanto o casco anda mais do que um cruzeiro real deste tamanho, para não ser uma espera.
const LIVELY: f64 = 1.4;

/// Estado de um barco. O bordo é -1 com a proa à esquerda do vento, 1 à direita e 0 sem bolinar.
#[derive(Clone, Copy)]
pub(super) struct Boat {
    pub sail: bool,
    pub wind: V,
    pub time: f64,
    tack: f64,
    sailed: f64,
    /// Fração da vela caçada.
    pub trim: f64,
    /// Motor auxiliar para os últimos metros, que à vela seriam voltas à boia.
    pub motor: bool,
}

impl Boat {
    pub fn new(kind: Buggy, wind: V) -> Result<Self, &'static str> {
        let sail = kind == Buggy::Garajau;
        if sail && wind.length() < LEAST_WIND {
            return Err("There is not enough wind here to sail.");
        }
        Ok(Self {
            sail,
            wind,
            time: 0.0,
            tack: 0.0,
            sailed: 0.0,
            trim: 0.0,
            motor: false,
        })
    }
}

/// Seno de uma fração de volta, com a tabela inteira do motor.
fn wave(turns: f64) -> f64 {
    let part = turns - turns.floor();
    sin((part * TURN as f64) as i64) as f64 / PPM as f64
}

/// Fração da velocidade do vento que o casco alcança. `c` é o cosseno do ângulo ao vento.
fn polar(c: f64) -> f64 {
    let points = [
        (-1.0, 0.52),
        (-0.6, 0.72),
        (0.0, 0.70),
        (0.5, 0.56),
        (0.70, 0.45),
        (DEAD, 0.0),
    ];
    if c >= DEAD {
        return 0.0;
    }
    let next = points.iter().position(|p| c < p.0).unwrap_or(1).max(1);
    let ((a, low), (b, high)) = (points[next - 1], points[next]);
    low + (high - low) * ((c - a) / (b - a)).clamp(0.0, 1.0)
}

/// Altura da ondulação. Cresce com o vento e desaparece junto à margem.
pub fn swell(chart: &Terrain, wind: V, time: f64, at: V) -> f64 {
    let room = -(chart.shore(micro(at.0), micro(at.1)) as f64) / 1e6;
    let high = 0.016 * wind.length().min(9.0) * (room / 45.0).clamp(0.0, 1.0);
    if high == 0.0 {
        return 0.0;
    }
    let way = if wind.length() > 0.1 {
        wind.unit()
    } else {
        V(0.0, 1.0, 0.0)
    };
    let side = V(way.1, -way.0, 0.0);
    let (along, across) = (at.dot(way), at.dot(side));
    high * (0.55 * wave(along / 17.0 - time / 3.3)
        + 0.30 * wave((along + 0.6 * across) / 9.0 - time / 2.4)
        + 0.15 * wave((along - 0.8 * across) / 5.0 - time / 1.8))
}

impl Buggies {
    /// Um passo do casco: força e binário no referencial do mundo.
    pub(super) fn hull(&mut self, demand: Demand, dt: f64) -> (V, V) {
        let Some(mut boat) = self.boat else {
            return (V::default(), V::default());
        };
        boat.time += dt;
        let (mass, spec) = (self.spec.mass, &self.spec);
        let share = mass / 4.0;
        let spring = share * self.gravity / spec.sag;
        let damper = 2.0 * spec.damping * (spring * share).sqrt();
        let (track, sag, top, most) = (spec.track, spec.sag, spec.top, spec.push);
        let (centre, travel, bend, turning) = (spec.centre, spec.travel, self.bend, spec.gyration);
        let (mut force, mut torque) = (V::default(), V::default());
        let mut carried = 0.0;
        for index in 0..4 {
            let (x, y) = self.mount(index);
            let arm = V(x, y, -centre - sag);
            let at = self.place + self.attitude.turn(arm);
            let level = match &self.chart {
                Some(chart) => self.surface(at.0, at.1) + swell(chart, boat.wind, boat.time, at),
                None => self.surface(at.0, at.1),
            };
            let depth = level - at.2;
            let speed = self.velocity_at(arm);
            let wheel = &mut self.wheels[index];
            let spin = 40.0 * (demand.speed / top).clamp(-0.4, 1.0);
            wheel.pace += (spin - wheel.pace).clamp(-40.0 * dt, 40.0 * dt);
            wheel.rolled += wheel.pace * dt;
            if depth <= 0.0 {
                (wheel.stroke, wheel.grounded) = (0.0, false);
                continue;
            }
            (wheel.stroke, wheel.grounded) = (depth.min(travel), true);
            // Emerso acima do bordo, o casco já não desloca mais água.
            let load = (spring * depth.min(1.6 * travel) - damper * speed.2)
                .clamp(0.0, 6.0 * share * self.gravity);
            let push = V(0.0, 0.0, load);
            force = force + push;
            torque = torque + (at - self.place).cross(push);
            carried += 0.25;
        }
        if carried == 0.0 {
            self.boat = Some(boat);
            return (force, torque);
        }
        let ahead = self.heading();
        let right = V(ahead.1, -ahead.0, 0.0);
        let (along, across) = (self.velocity.dot(ahead), self.velocity.dot(right));
        let parked = demand.speed == 0.0;
        // Rigidez de rotação lateral dos quatro pontos, para pedir uma inclinação em radianos.
        let stiff = mass * self.gravity * track * track / (4.0 * sag);
        let (drive, lean, steerage) = if boat.sail {
            // Com o motor auxiliar o pano fica recolhido e o casco endireita.
            let sheet = if boat.motor {
                0.0
            } else {
                (demand.speed / top).clamp(0.0, 1.0)
            };
            boat.trim += (sheet - boat.trim).clamp(-0.8 * dt, 0.8 * dt);
            let blow = boat.wind.length();
            let reach = LIVELY * blow * polar(-ahead.dot(boat.wind) / blow);
            let ease = if self.failed { 0.35 } else { 1.0 };
            let wanted = (reach * boat.trim * ease).min(top);
            // A ré, ou parado de proa ao vento, só o remo o move.
            let wanted = if demand.speed < 0.0 {
                -0.5
            } else if demand.speed > 0.0 {
                if boat.motor { 2.0 } else { wanted.max(0.9) }
            } else {
                0.0
            };
            // Com o pano folgado ou recolhido, o casco perde depressa a velocidade.
            let gain = match wanted > along {
                true => 0.22,
                false if boat.motor || parked => 0.32,
                false => 0.10,
            };
            let side = boat.wind.dot(right) / blow;
            let lean = 0.055 * (blow * side * boat.trim * ease) * (1.0 - 0.3 * along / top);
            (gain * (wanted - along), lean.clamp(-0.42, 0.42), 0.8)
        } else {
            let gap = demand.speed - along;
            let strongest = if gap * along < 0.0 {
                demand.slowing
            } else {
                most * (1.0 - 0.45 * (along / top).powi(2).min(1.0))
            };
            let power = if self.failed { 0.3 } else { 1.0 };
            let turn = bend * along;
            // Os jatos dos dois motores dão governo mal o hélice empurra.
            let steerage = if parked { 0.0 } else { 2.5 };
            (
                (gap * 0.9).clamp(-strongest, strongest * power),
                (0.55 * along * turn / self.gravity).clamp(-0.30, 0.30),
                steerage,
            )
        };
        // Ao começar a planar a proa levanta; depois o casco sobe na água e volta a nivelar.
        let ratio = ((along / top - 0.15) / 0.55).clamp(0.0, 1.0);
        let (rise, nose) = if boat.sail {
            (0.0, 0.0)
        } else {
            (
                0.45 * ratio,
                0.10 * 4.0 * ratio * (1.0 - ratio) + 0.03 * ratio,
            )
        };
        let keel = if boat.sail { 2.4 } else { 1.5 };
        let hold = self.hold();
        let side = (-across * keel).clamp(-hold, hold);
        let stop = if parked && !boat.sail {
            (self.velocity.flat() * -0.8).within(self.spec.brake)
        } else {
            right * side
        };
        force = force + (ahead * drive + stop) * (mass * carried);
        force.2 += mass * self.gravity * rise * carried;
        let long = self.spec.wheelbase;
        let pitch = mass * self.gravity * long * long / (4.0 * sag);
        torque = torque + (ahead * (stiff * lean) + right * (pitch * nose)) * carried;
        self.grip = self.grip.max((side.abs() / hold).min(1.0));
        if across.abs() > 1.5 {
            self.slip = self.slip.max((across.abs() / top).min(1.0));
        }
        let pace = if along < -0.2 || demand.speed < 0.0 {
            along.min(-0.6)
        } else {
            along.max(steerage)
        };
        let rate = -bend * pace;
        let up = V(0.0, 0.0, 1.0);
        let spin = self.attitude.turn(self.spin).2;
        torque = torque + up * ((rate - spin) * 2.2 * mass * turning.2 * carried);
        self.boat = Some(boat);
        (force, torque)
    }

    /// Bolina: com o destino contra o vento, segue bordos a 46 graus em vez de apontar a ele.
    pub(super) fn tack(&mut self, gap: V) -> V {
        let Some(mut boat) = self.boat.filter(|boat| boat.sail && !boat.motor) else {
            return gap;
        };
        let into = boat.wind.unit() * -1.0;
        let way = gap.unit();
        boat.sailed += self.velocity.flat().length() * 0.05;
        // Com o destino já ao alcance de um só bordo, vai direito.
        let slack = if boat.tack == 0.0 { 0.0 } else { 0.03 };
        if way.dot(into) < CLOSE - slack {
            boat.tack = 0.0;
            self.boat = Some(boat);
            return gap;
        }
        let across = V(into.1, -into.0, 0.0);
        let course = |side: f64| into * CLOSE + across * (side * REACHING);
        let room = |side: f64| {
            let way = course(side);
            let chart = self.open_ground();
            (1..=16)
                .take_while(|i| {
                    let at = self.place + way * (f64::from(*i) * 4.0);
                    let edge = chart.limit as f64 / 1e6 - 6.0;
                    at.0.abs().max(at.1.abs()) < edge
                        && chart.clearance(micro(at.0), micro(at.1)) > 4_500_000
                })
                .count()
        };
        if boat.tack == 0.0 {
            let lean = if self.heading().dot(across) < 0.0 {
                -1.0
            } else {
                1.0
            };
            boat.tack = if room(-lean) > room(lean) + 4 {
                -lean
            } else {
                lean
            };
            boat.sailed = 0.0;
        } else if boat.sailed > SHORTEST
            && (room(boat.tack) < 5 && room(-boat.tack) > room(boat.tack) || boat.sailed > BOARD)
        {
            boat.tack = -boat.tack;
            boat.sailed = 0.0;
        }
        self.boat = Some(boat);
        course(boat.tack) * 12.0
    }
}
