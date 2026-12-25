//! Ar, asa basculante do Garça e ventoinhas do dirigível. O modelo é simplificado: não há
//! momentos aerodinâmicos e as áreas e coeficientes não foram calibrados.
use super::super::vector::V;
use super::{ADDED_MASS, Craft, DT, Flight, NACELLE, craft};

/// Áreas de resistência do invólucro, já com o coeficiente: lado, proa e topo, em m².
const HULL: V = V(60.0, 8.0, 90.0);
/// Área lateral da fuselagem do Garça, em m².
const FLANK: f64 = 12.0;
/// Seno e cosseno do recuo máximo das naceles, para travar.
const BACK: (f64, f64) = (-0.247, 0.969);

impl Flight {
    /// Resistência do ar e, no Garça, sustentação da asa, no referencial do mundo.
    pub(super) fn drag(&self) -> V {
        if self.air == 0.0 {
            return V::default();
        }
        let flow = self.velocity - self.wind;
        match self.craft {
            Craft::Garca => self.attitude.turn(self.wing(self.attitude.back(flow))),
            Craft::Dirigivel => {
                let local = self.attitude.back(flow);
                let slowing = V(
                    HULL.0 * local.0 * local.0.abs(),
                    HULL.1 * local.1 * local.1.abs(),
                    HULL.2 * local.2 * local.2.abs(),
                );
                self.attitude.turn(slowing) * (-0.5 * self.air)
            }
            _ => {
                let axis = self.up();
                let axial = axis * flow.dot(axis);
                let lateral = flow - axial;
                let build = &self.build;
                let ends = 3.1 * build.radius * build.radius;
                // Os flapes do Gannet só existem com a queda de barriga; nos outros ficam a zero.
                let sides = 1.8 * build.radius * build.height + super::skydive::FLAPS * self.flaps;
                (axial * (axial.length() * ends) + lateral * (lateral.length() * sides))
                    * (-0.5 * self.air)
            }
        }
    }

    /// Força da asa e da fuselagem com o escoamento `flow`, tudo no referencial do corpo.
    fn wing(&self, flow: V) -> V {
        let side = -0.5 * self.air * FLANK * flow.0 * flow.0.abs();
        let plane = (flow.1 * flow.1 + flow.2 * flow.2).sqrt();
        if plane < 1e-6 {
            return V(side, 0.0, 0.0);
        }
        // Seno e cosseno do ângulo de ataque.
        let (s, c) = (-flow.2 / plane, flow.1 / plane);
        // Depois da perda, a asa passa a comportar-se como uma placa.
        let stalled = if c <= 0.0 {
            1.0
        } else {
            ((s.abs() - craft::STALL) / 0.15).clamp(0.0, 1.0)
        };
        let attached = craft::CAMBER + craft::SLOPE * s;
        let lift = attached * (1.0 - stalled) + 2.0 * s * c * stalled;
        let drag = 0.05 + 0.08 * attached * attached * (1.0 - stalled) + 1.5 * s * s * stalled;
        let load = 0.5 * self.air * plane * plane * craft::WING;
        V(
            side,
            (lift * s - drag * c) * load,
            (lift * c + drag * s) * load,
        )
    }

    /// Velocidade de perda do Garça com a massa `mass`.
    fn stall_speed(&self, mass: f64) -> f64 {
        let most = craft::CAMBER + craft::SLOPE * craft::STALL;
        (2.0 * mass * self.gravity / (self.air * craft::WING * most)).sqrt()
    }

    /// Velocidade de cruzeiro possível: a do veículo, limitada pela asa ou pela resistência.
    pub(super) fn cruise_speed(&self, mass: f64) -> f64 {
        let cruise = self.craft.cruise();
        if self.air == 0.0 {
            return cruise;
        }
        match self.craft {
            Craft::Garca => cruise.min(2.2 * self.stall_speed(mass)),
            Craft::Dirigivel => cruise,
            _ => {
                let lean = if self.craft == Craft::Quad {
                    0.45
                } else {
                    0.25
                };
                let area = 1.8 * self.build.radius * self.build.height;
                cruise.min((lean * mass * self.gravity / (0.5 * self.air * area)).sqrt())
            }
        }
    }

    /// Direção da força dos rotores ou da tubeira, rodando as naceles ao seu ritmo.
    pub(super) fn nozzle(&mut self) -> V {
        if self.craft != Craft::Garca {
            return self.up();
        }
        let (s, c) = self.nacelle;
        let turn = V(self.aimed.0 - s, self.aimed.1 - c, 0.0).within(NACELLE * DT);
        let next = V(s + turn.0, c + turn.1, 0.0).unit();
        self.nacelle = (next.0, next.1);
        self.up() * next.1 + self.attitude.turn(V(0.0, 1.0, 0.0)) * next.0
    }

    /// Garça: a força que falta depois da asa é dada pelos rotores, inclinados para onde ela
    /// aponta. Em pairado o corpo fica nivelado, e em velocidade levanta o nariz o que a asa
    /// pede. A passagem de um regime ao outro é contínua.
    pub(super) fn winged(&mut self, wanted: V, most: f64) -> V {
        let error = wanted - self.velocity;
        let mass = self.mass();
        let up = V(0.0, 0.0, 1.0);
        let rise = (self.gravity + self.lead + 1.5 * error.2).max(0.15 * self.gravity);
        let side = (error.flat() * 0.55 + self.feed).within(most.max(0.25) * self.gravity);
        let force = (side + up * rise) * mass;
        let drag = self.drag();
        let rotors = force - drag;
        let ahead = self.heading();
        let right = V(ahead.1, -ahead.0, 0.0);
        let speed = (self.velocity - self.wind).dot(ahead).max(0.0);
        let stall = self.stall_speed(mass);
        let share = ((speed - 0.5 * stall) / (0.4 * stall)).clamp(0.0, 1.0);
        let mut pitch = 0.0;
        if share > 0.0 {
            let load = 0.5 * self.air * speed * speed * craft::WING;
            let attack = ((force.2 / load - craft::CAMBER) / craft::SLOPE).clamp(-0.08, 0.17);
            let climb = (self.velocity.2 / speed).clamp(-0.2, 0.2);
            pitch = share * (climb + attack);
        }
        // A inclinação lateral dá também o que o vento de través exige.
        let lean = self.leaning(most, drag, mass * self.gravity);
        let roll = (rotors.dot(right) / rotors.2.max(0.3 * mass * self.gravity)).clamp(-lean, lean);
        let aim = (up - ahead * pitch + right * roll).unit();
        let above = rotors.dot(self.up());
        let forth = rotors.dot(self.attitude.turn(V(0.0, 1.0, 0.0)));
        self.aimed = if above <= 0.0 {
            if forth > 0.0 { (1.0, 0.0) } else { BACK }
        } else {
            let unit = V(forth, above, 0.0).unit();
            if unit.0 < BACK.0 {
                BACK
            } else {
                (unit.0, unit.1)
            }
        };
        let (s, c) = self.nacelle;
        let along = (above * c + forth * s).max(0.0) / self.full_thrust();
        self.demand = if along < 0.02 { 0.0 } else { along.min(1.0) };
        aim
    }

    /// Dirigível: o corpo fica nivelado e as ventoinhas orientam a força em qualquer sentido.
    pub(super) fn floating(&mut self, wanted: V) -> V {
        let error = wanted - self.velocity;
        let mass = self.mass();
        let up = V(0.0, 0.0, 1.0);
        let gain = error.flat() * 0.6 + up * (0.8 * error.2) + self.feed;
        let heavy = up * (mass * self.gravity * (1.0 - self.buoyancy));
        let force = gain * (mass * ADDED_MASS) + heavy - self.drag();
        let full = self.full_thrust();
        let vertical = force.2.clamp(-0.6 * full, 0.8 * full);
        // A altura tem prioridade sobre a velocidade horizontal.
        let rest = (full * full - vertical * vertical).max(0.0).sqrt();
        self.wanted = force.flat().within(rest) + up * vertical;
        up
    }
}
