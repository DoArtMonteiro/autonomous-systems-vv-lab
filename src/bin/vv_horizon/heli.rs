//! Libelinha: helicóptero ligeiro. Em voo normal comporta-se como os outros rotores. Sem motor
//! não cai a pique: o ar que sobe pelo rotor mantém-no a rodar, e a energia guardada nas pás
//! paga a travagem junto ao solo. Inércia e perdas escolhidas para se poder jogar, não medidas.
use super::super::session::Mode;
use super::super::vector::V;
use super::{Cause, Craft, Flight, Phase};

/// Energia do rotor à rotação nominal, em metros de altura do veículo.
const STORED: f64 = 40.0;
/// Velocidade induzida em pairado e perdas das pás, em m/s de descida equivalente.
const INDUCED: f64 = 7.5;
const PROFILE: f64 = 0.9;
const FASTEST: f64 = 1.08;
/// Descida normal em autorrotação e desaceleração do arredondamento, em m/s e m/s².
const SINK: f64 = 8.6;
const FLARE: f64 = 2.8;

impl Flight {
    /// Helicóptero sem potência no veio.
    pub(super) fn unpowered(&self) -> bool {
        self.craft == Craft::Libelinha && (self.failed || self.fuel <= 0.0)
    }

    /// Peso e velocidade do ar pelo rotor neste mundo, em relação à Terra ao nível do mar.
    fn scale(&self) -> (f64, f64) {
        let weight = self.gravity / 9.81;
        (weight, (weight * 1.2 / self.air).sqrt())
    }

    /// Avança a rotação do rotor com a potência que o ar dá ou tira.
    pub(super) fn whirl(&mut self, thrust: f64, dt: f64) {
        if self.craft != Craft::Libelinha {
            return;
        }
        if !self.unpowered() {
            self.whirling += (1.0 - self.whirling).clamp(-0.4 * dt, 0.4 * dt);
            return;
        }
        let (weight, pace) = self.scale();
        let flow = self.velocity - self.wind;
        let axis = self.up();
        // Positivo quando o rotor empurra ar que já vem de cima; negativo quando o ar sobe por ele.
        let through = flow.dot(axis);
        let along = (flow - axis * through).length() / (12.0 * pace);
        let induced = INDUCED * pace / (1.0 + along * along).sqrt();
        let turning = self.whirling;
        let spent = thrust / (self.mass() * self.gravity) * (induced + through)
            + PROFILE * pace * turning * turning * turning;
        let energy = turning * turning - spent * dt * weight / (STORED * pace * pace);
        self.whirling = energy.clamp(0.04, FASTEST * FASTEST).sqrt();
    }

    /// Autorrotação do piloto automático e da ajuda: desce com o rotor a girar, segue para o solo
    /// seguro ao alcance e arredonda. `stick` é a velocidade horizontal pedida na ajuda.
    pub(super) fn autorotate(&mut self, stick: Option<V>) -> Option<V> {
        if !self.unpowered() || self.standing() > 0 || self.shut {
            return None;
        }
        let up = V(0.0, 0.0, 1.0);
        let (weight, pace) = self.scale();
        let height = self.clearance().max(0.0);
        // Junto ao solo só pode chegar devagar, ou os patins prendem e o veículo tomba.
        let slow = (0.3 * height).min(24.0);
        let toward = match stick {
            Some(wanted) => wanted.within(slow),
            None => {
                // Baixo, só alcança o que fica dentro da travagem.
                let drift = self.velocity.flat().length();
                let reach = if height > 25.0 {
                    3.0 * height + 40.0
                } else {
                    height + drift * drift / (0.6 * self.gravity)
                };
                let far = self.divert.is_none_or(|at| self.away(at) > reach);
                if far && (height > 4.0 || self.divert.is_none()) {
                    self.divert = Some(self.beneath(0.7).0);
                }
                let gap = self.divert.unwrap_or(self.site) - self.place.flat();
                gap.unit() * (0.38 * gap.length()).min(slow)
            }
        };
        self.face(self.velocity);
        self.phase = if self.mode == Mode::Auto {
            if height < 30.0 {
                Phase::Final
            } else {
                Phase::Transit
            }
        } else {
            Phase::Pilot
        };
        let turning = self.whirling * self.whirling;
        // Velocidade a mais troca-se por altura: o nariz sobe e o ar volta a acelerar o rotor.
        let excess = (self.velocity.flat().length() - slow - 1.0).max(0.0);
        let hold = if turning > 0.7 {
            (1.0 - excess / 6.0).clamp(0.1, 1.0)
        } else {
            1.0
        };
        let sink = pace * (SINK + 9.0 * (1.0 - turning)).clamp(SINK, 11.5) * hold;
        let flare = FLARE * weight;
        let round = (2.0 * flare * (height - 0.3).max(0.0)).sqrt() + 0.6;
        if round < sink && self.velocity.2 < -1.2 {
            self.lead = flare;
        }
        self.cause = Cause::Failure;
        Some(self.pursue(toward - up * sink.min(round), 0.45))
    }
}

#[cfg(test)]
mod tests {
    use super::super::{Command, Scenario};
    use super::*;

    #[test]
    fn an_empty_tank_still_leaves_the_rotor_energy_for_the_flare() {
        let data = crate::world("serra").unwrap();
        let mut flight = Flight::open(data, Craft::Libelinha, Scenario::Descida).unwrap();
        let command = Command {
            mode: Mode::Auto,
            lean: [0, 0],
            lift: 0,
            turn: 0,
            legs: false,
            goal: flight.frame().goal,
            exact: false,
            failure: false,
            wind: false,
            stop: false,
        };
        for _ in 0..40 {
            flight.advance(command).unwrap();
        }
        flight.fuel = 0.0;
        for _ in 0..2_400 {
            let frame = flight.advance(command).unwrap();
            if matches!(frame.phase, Phase::Landed | Phase::Lost | Phase::Tipped) {
                assert_eq!(frame.phase, Phase::Landed, "{frame:?}");
                assert!(frame.touch[0] < 2_600, "{frame:?}");
                return;
            }
        }
        panic!("{:?}", flight.frame());
    }
}
