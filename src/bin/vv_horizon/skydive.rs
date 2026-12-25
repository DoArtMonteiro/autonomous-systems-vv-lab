//! Descida de barriga do Gannet: sobe, desliga o motor, cai deitado a travar no ar e, perto do
//! solo, volta à vertical e acende para pousar. A sustentação lateral vem da resistência do
//! próprio corpo inclinado; os flapes aumentam-na e ajudam a rodar. Sem ar suficiente não há
//! queda de barriga. Coeficientes plausíveis, não calibrados.
use super::super::vector::V;
use super::{Craft, DT, Flight, TICK};

/// Densidade mínima para a queda travar alguma coisa.
const THICK: f64 = 0.5;
/// Área de resistência dos quatro flapes abertos, em m².
pub const FLAPS: f64 = 120.0;
/// Segundos que leva a voltar à vertical e a acender.
const FLIP: f64 = 2.6;
/// Distância ao destino que justifica subir para cair de barriga, em metros.
const FAR: f64 = 200.0;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Dive {
    #[default]
    Off,
    Climb,
    Belly,
}

impl Flight {
    fn can_dive(&self) -> bool {
        self.craft == Craft::Gannet && self.air >= THICK
    }

    /// Decide, para um destino novo ou ao levantar, se vale a pena a queda de barriga.
    pub(super) fn plan_dive(&mut self) {
        self.dive = if self.can_dive() && self.away(self.site) > FAR {
            Dive::Climb
        } else {
            Dive::Off
        };
    }

    /// Flapes: abertos na queda, quase fechados no resto.
    pub(super) fn trim(&mut self) {
        let wanted = match self.dive {
            _ if !self.can_dive() => 0.0,
            Dive::Belly => 1.0,
            _ => 0.12,
        };
        self.flaps += (wanted - self.flaps).clamp(-1.2 * DT, 1.2 * DT);
    }

    /// Aceleração angular que os flapes acrescentam, conforme a pressão do ar.
    pub(super) fn flap_authority(&self) -> f64 {
        let flow = self.velocity - self.wind;
        let pressure = 0.5 * self.air * flow.dot(flow);
        0.7 * self.flaps * pressure / (pressure + 250.0)
    }

    /// Velocidade de queda em equilíbrio, deitado e com os flapes abertos.
    fn terminal(&self) -> f64 {
        let area = 1.8 * self.build.radius * self.build.height + FLAPS;
        (2.0 * self.mass() * self.gravity / (self.air * area)).sqrt()
    }

    /// Altura a que tem de voltar à vertical, caindo a `fall` m/s.
    fn flip_height(&self, fall: f64) -> f64 {
        let spare = (self.full_lift() - 1.0).max(0.2) * self.gravity;
        fall * FLIP + fall * fall / (1.2 * spare) + 35.0
    }

    /// Subida e queda até à altura de rodar. `base` é o solo no destino e `ridge` o ponto mais
    /// alto do caminho. `None` quando o piloto automático normal deve tomar conta.
    pub(super) fn skydive(&mut self, gap: V, base: f64, ridge: f64) -> Option<V> {
        if self.dive == Dive::Off || !self.can_dive() {
            return None;
        }
        let up = V(0.0, 0.0, 1.0);
        let distance = gap.length();
        let height = self.feet() - base;
        let terminal = self.terminal();
        let top = (self.flip_height(terminal) + 6.0 * terminal)
            .clamp(250.0, 500.0)
            .max(ridge - base + 120.0);
        if self.dive == Dive::Climb {
            if distance < 0.6 * FAR {
                self.dive = Dive::Off;
                return None;
            }
            if height < top - 20.0 {
                let rate = (0.35 * (top - height) + 4.0).min(34.0 * (self.gravity / 9.81).sqrt());
                let along = gap.unit() * (0.04 * distance).min(14.0);
                return Some(self.pursue(along + up * rate, 0.14));
            }
            self.dive = Dive::Belly;
            self.nose = gap.unit() * -1.0;
        }
        if height <= self.flip_height((-self.velocity.2).max(0.0)) {
            self.dive = Dive::Off;
            return None;
        }
        // Plana para o destino: velocidade horizontal proporcional à distância que falta.
        let wanted = gap.unit() * (0.22 * distance).min(0.6 * terminal);
        let push = (wanted - self.velocity.flat()) * (0.5 / self.gravity);
        // O nariz aponta para longe do destino: levantá-lo empurra para lá.
        if distance > 40.0 {
            let course = (gap.unit() * -1.0 - (push - gap.unit() * push.dot(gap.unit()))).flat();
            self.nose = (self.nose + (course.unit() - self.nose) * TICK)
                .flat()
                .unit();
        }
        let lean = -push.dot(self.nose);
        let aim = (self.nose + up * lean.clamp(-0.35, 0.35)).unit();
        // Roda sobre o eixo para a barriga ficar para baixo.
        let axis = self.up();
        let back = self.attitude.turn(V(0.0, 1.0, 0.0));
        let level = (up - axis * axis.2).unit();
        self.yaw = (1.4 * back.cross(level).dot(axis)).clamp(-0.6, 0.6);
        self.demand = 0.0;
        Some(aim)
    }
}
