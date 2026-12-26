//! Cabra: mota de trilho de duas rodas. Os contactos 0 e 1 são as duas metades do pneu da frente e
//! os 2 e 3 as do de trás. O condutor não se vê: é um binário limitado que segura a mota de pé e a
//! inclina nas curvas. Parada, o pé no chão mantém-na direita. No ar, o condutor tem também um binário
//! limitado de arfagem, para o nariz acompanhar o solo por baixo, e um de guinada, que só corrige um
//! desvio pequeno. Cai com uma pancada de lado, com
//! uma aterragem atravessada ou quando a inclinação lhe foge. Valores plausíveis, não calibrados.
use super::vector::V;
use super::wheels::{Buggies, Demand, Tyre, ground};

/// Fração da aderência que resta com a falha de tração e resistência que a falha acrescenta. Com
/// os valores dos quatro rodas a mota caía ao perder a tração em descidas.
pub const FAILED_GRIP: f64 = 0.3;
pub const FAILED_ROLLING: f64 = 0.03;
/// Parte do motor no cubo da frente, num total de dois: um quarto. Só com a de trás não subia no
/// gelo até onde a rota a leva e caía numa descida das colinas.
const FRONT: f64 = 0.5;
/// Inclinação máxima pedida, em radianos.
const MOST_LEAN: f64 = std::f64::consts::FRAC_PI_4;
/// Rapidez com que o condutor muda a inclinação, em rad/s.
const LEAN_RATE: f64 = 1.4;
/// Frequência e amortecimento do equilíbrio.
const RATE: f64 = 6.0;
const DAMPING: f64 = 0.9;
/// Binário máximo do condutor, em múltiplos de massa × gravidade × altura: com o pé no chão e
/// em andamento.
const FOOT: f64 = 1.2;
const BALANCE: f64 = 0.7;
/// Velocidades entre as quais a direção passa a seguir a inclinação.
const LOW: f64 = 2.0;
const HIGH: f64 = 5.0;
/// Inclinação sem retorno, afastamento da pedida que o condutor já não recupera, velocidade de
/// lado que o derruba e pancada de lado acumulada, em m/s.
const LOST: f64 = 1.0;
const ADRIFT: f64 = 0.7;
const SIDEWAYS: f64 = 4.0;
const KNOCK: f64 = 2.5;
/// Ângulo entre o rumo e o movimento a partir do qual o condutor vira contra a derrapagem.
const SLIDE: f64 = 0.08;
/// Voo a partir do qual o regresso ao solo conta como aterragem, e o ângulo cruzado, em seno.
const FLIGHT: f64 = 0.2;
const CROSSED: f64 = 0.57;

#[derive(Clone, Copy, Default)]
pub(super) struct Bike {
    /// Inclinação que o condutor procura. Positiva para a direita.
    aim: f64,
    /// Segundos sem tocar no solo.
    air: f64,
    /// Velocidade de lado ganha com pancadas recentes.
    shove: f64,
    pub(super) down: bool,
}

/// Direita na horizontal para um dado rumo.
fn flank(heading: V) -> V {
    V(heading.1, -heading.0, 0.0)
}

/// Normal do solo sem a inclinação de lado: a mota equilibra-se pela gravidade.
pub(super) fn upright(face: V, heading: V) -> V {
    let right = flank(heading);
    (face - right * face.dot(right)).unit()
}

impl Buggies {
    fn lean(&self) -> f64 {
        let up = self.up();
        up.dot(flank(self.heading())).atan2(up.2)
    }

    /// As metades de cada pneu afastam-se ao longo do solo, para assentarem as duas inclinadas,
    /// e a roda de trás leva a maior parte do motor.
    pub(super) fn two_wheels(&self, index: usize, tyre: Tyre) -> Tyre {
        let across = self.attitude.back(flank(self.heading()) * tyre.arm.0);
        let arm = V(0.0, tyre.arm.1, tyre.arm.2) + across;
        Tyre {
            arm,
            sway: arm,
            // Inclinada, o condutor dá menos gás: a roda de trás a patinar deixa fugir a mota.
            drive: if index < 2 { FRONT } else { 2.0 - FRONT }
                * (1.0 - 1.4 * self.lean().abs()).clamp(0.2, 1.0),
            spare: true,
            ..tyre
        }
    }

    /// Um passo do condutor: decide a direção das rodas e devolve o pedido e o binário no mundo.
    pub(super) fn ride(&mut self, demand: Demand, dt: f64) -> (Demand, V) {
        let Some(mut bike) = self.bike else {
            return (demand, V::default());
        };
        let mass = self.spec.mass;
        let height = self.spec.centre + self.spec.sag;
        let heading = self.heading();
        let across = self.velocity.dot(flank(heading));
        let along = self.velocity.dot(heading);
        let speed = along.abs();
        let lean = self.lean();
        let grounded = self.wheels.iter().any(|wheel| wheel.grounded);
        let grip = (0.95 * self.hold() / self.gravity).atan().min(MOST_LEAN);
        // Antes de travar para inverter a marcha, o condutor endireita a mota.
        let reversing = demand.speed * along < 0.0 && speed > LOW;
        let wanted = if grounded && !reversing {
            (speed * speed * demand.bend / self.gravity)
                .atan()
                .clamp(-grip, grip)
        } else {
            0.0
        };
        bike.aim += (wanted - bike.aim).clamp(-LEAN_RATE * dt, LEAN_RATE * dt);
        bike.shove *= 1.0 - 3.0 * dt;
        let landed = grounded && bike.air > FLIGHT;
        bike.air = if grounded { 0.0 } else { bike.air + dt };
        let crossed = landed
            && (lean.abs() > ADRIFT
                || (speed > 4.0 && across.abs() > CROSSED * across.hypot(along)));
        bike.down |= lean.abs() > LOST
            || crossed
            || bike.shove.abs() > KNOCK
            || (grounded && (across.abs() > SIDEWAYS || (lean - bike.aim).abs() > ADRIFT));
        let spin = self.spin;
        let turning = self.spec.gyration;
        let mut twist = V::default();
        let mut demand = demand;
        if bike.down {
            // Sem condutor cai para o lado para onde já ia: não fica de pé por simetria.
            if grounded && lean.abs() < 0.6 {
                let side = if lean + 0.2 * spin.1 >= 0.0 {
                    1.0
                } else {
                    -1.0
                };
                twist.1 = side * mass * self.gravity * height * 0.8;
            }
            demand = Demand {
                slowing: self.spec.brake,
                ..Demand::default()
            };
        } else if grounded {
            let blend = ((speed - LOW) / (HIGH - LOW)).clamp(0.0, 1.0);
            // A direção segue a inclinação verdadeira: a força lateral não chega antes do corpo.
            let carried = self.gravity * lean.tan() / (speed * speed).max(LOW * LOW);
            self.bend += (carried - self.bend) * blend;
            // A derrapar, vira a roda da frente para onde a mota vai e alivia o acelerador.
            let length = self.spec.wheelbase;
            let drift = across.atan2(along.abs()) - self.bend * length / 2.0;
            let sliding = blend > 0.0 && drift.abs() > SLIDE;
            if sliding {
                self.bend += 0.7 * (drift - SLIDE.copysign(drift)) / length;
            }
            self.bend = self.bend.clamp(-self.spec.bend, self.spec.bend);
            // Pede a velocidade que já leva: a roda virada não pode travar, que a fazia rodar mais.
            if sliding && demand.speed.abs() > speed {
                demand.speed = along.hypot(across).copysign(along);
            }
            // Com a roda de trás no ar, larga o travão, não vira e segura o rumo com o corpo: só
            // com a da frente no chão, a mota rodopia.
            if !(self.wheels[2].grounded || self.wheels[3].grounded) && speed > LOW {
                self.bend = 0.0;
                demand.speed = along.hypot(across).copysign(along);
                let drift = across.atan2(along.abs());
                twist.2 = -turning.2 * mass * (20.0 * drift + 6.0 * spin.2).clamp(-8.0, 8.0);
            }
            // Inclinada, trava menos: a força de travagem roda a mota e tira-a da curva.
            demand.slowing *= (1.0 - lean.abs()).clamp(0.3, 1.0);
            let inertia = mass * (turning.1 + height * height);
            let most = mass * self.gravity * height * (FOOT + (BALANCE - FOOT) * blend);
            twist.1 = (inertia * (RATE * RATE * (bike.aim - lean) - 2.0 * DAMPING * RATE * spin.1))
                .clamp(-most, most);
        } else {
            // No ar o condutor endireita a mota e acerta o nariz com o solo por baixo. O rumo só se
            // corrige quando o desvio é pequeno: quem sai muito atravessado aterra atravessado.
            let level = |k: f64| {
                let p = self.place + heading * k;
                ground(&self.terrain, p.0, p.1)
            };
            let slope = ((level(0.8) - level(-0.8)) / 1.6).atan();
            let nose = self
                .attitude
                .turn(V(0.0, 1.0, 0.0))
                .2
                .clamp(-1.0, 1.0)
                .asin();
            twist.0 = turning.0 * mass * (16.0 * (slope - nose) - 6.0 * spin.0).clamp(-6.0, 6.0);
            twist.1 = turning.1 * mass * (-16.0 * lean - 6.0 * spin.1).clamp(-8.0, 8.0);
            // Um desvio abaixo de 0,25 rad corrige-se com o binário de guinada; quem sai mais
            // atravessado cai.
            let drift = across.atan2(along.abs());
            if speed > LOW && drift.abs() < 0.25 {
                twist.2 = -turning.2 * mass * (20.0 * drift + 4.0 * spin.2).clamp(-3.0, 3.0);
            }
        }
        self.bike = Some(bike);
        (demand, self.attitude.turn(twist))
    }

    /// Inclinada, a mota tem os pneus ao lado do centro de massa. Sem esta correção, o motor e os
    /// travões rodavam-na para fora da curva com mais força do que os pneus a seguram.
    pub(super) fn unyawed(&self, push: V, arm: V) -> V {
        let heading = self.heading();
        V(0.0, 0.0, -arm.dot(flank(heading)) * push.dot(heading))
    }

    /// Soma a velocidade de lado que as pedras, a margem e os limites dão à mota.
    pub(super) fn jolt(&mut self, pushes: &[(V, V)], dt: f64) {
        let right = flank(self.heading());
        let force = pushes
            .iter()
            .fold(0.0, |sum, (push, _)| sum + push.dot(right));
        let gain = force * dt / self.spec.mass;
        if let Some(bike) = &mut self.bike {
            bike.shove += gain;
        }
    }
}
