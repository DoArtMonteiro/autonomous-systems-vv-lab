//! Veículos de voo: dimensões, massas e o que distingue o comando de cada um.
//! Os valores são plausíveis e não foram calibrados. Não representam veículos reais.
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Craft {
    Foguetao,
    Saltador,
    Modulo,
    Lm,
    Ingenuity,
    Octo,
    Quad,
    Garca,
    Dirigivel,
    Gannet,
    /// Helicóptero ligeiro fictício de cinco lugares. Ver `heli.rs`.
    Libelinha,
}

/// Dimensões em metros a partir do plano da tubeira, massas em quilogramas.
pub struct Build {
    pub dry: f64,
    pub fuel: f64,
    pub height: f64,
    pub radius: f64,
    pub centre: f64,
    pub foot: f64,
    pub drop: f64,
    /// Altura da base do casco acima da tubeira.
    pub belly: f64,
    /// Trem que não se recolhe.
    pub fixed: bool,
    /// Impulso máximo em relação ao peso inicial. No dirigível, a força das ventoinhas.
    pub thrust: f64,
    /// Quadrados dos raios de giração transversal e axial.
    pub gyration: (f64, f64),
    pub stroke: f64,
    /// Frequência própria das pernas, em rad/s.
    pub rate: f64,
    pub rotor: Option<Rotor>,
}

/// Sustentação por rotores. `fuel` passa a ser uma massa simbólica que mede a bateria.
#[derive(Clone, Copy)]
pub struct Rotor {
    /// Densidade do ar (kg/m³) e gravidade (m/s²) para as quais `thrust` foi escolhido.
    pub air: f64,
    pub gravity: f64,
    /// Segundos de voo pairado com a bateria cheia.
    pub endurance: f64,
}

/// Relação mínima entre impulso e peso para um veículo de rotores poder voar.
const LEAST_LIFT: f64 = 1.15;
const MOST_LIFT: f64 = 3.0;

/// Volume do invólucro (m³) e fração do peso que o gás sustenta em voo.
pub const ENVELOPE: f64 = 620.0;
pub const BUOYANCY: f64 = 0.97;
/// Densidade mínima para o dirigível ter lastro e passageiros a sustentar.
const FLOATING_AIR: f64 = 0.5;
/// Segundos de ventoinhas a metade da força com a bateria cheia.
pub const AIRSHIP_ENDURANCE: f64 = 900.0;

/// Asa do Garça: área (m²), sustentação a incidência nula, declive da curva por seno do
/// ângulo de ataque e seno do ângulo de perda.
pub const WING: f64 = 28.0;
pub const CAMBER: f64 = 0.45;
pub const SLOPE: f64 = 5.0;
pub const STALL: f64 = 0.23;

impl Craft {
    pub fn build(self) -> Build {
        match self {
            Craft::Foguetao => Build {
                dry: 22_000.0,
                fuel: 8_000.0,
                height: 42.0,
                radius: 1.85,
                centre: 13.5,
                foot: 8.6,
                drop: 1.7,
                belly: 0.0,
                fixed: false,
                thrust: 2.4,
                gyration: (118.0, 1.9),
                stroke: 0.95,
                rate: 8.0,
                rotor: None,
            },
            Craft::Saltador => Build {
                dry: 3_200.0,
                fuel: 1_800.0,
                height: 13.0,
                radius: 1.15,
                centre: 4.4,
                foot: 3.2,
                drop: 0.9,
                belly: 0.0,
                fixed: false,
                thrust: 2.6,
                gyration: (11.5, 0.75),
                stroke: 0.62,
                rate: 8.0,
                rotor: None,
            },
            Craft::Modulo => Build {
                dry: 6_500.0,
                fuel: 4_000.0,
                height: 6.6,
                radius: 2.3,
                centre: 2.5,
                foot: 4.7,
                drop: 1.1,
                belly: 0.0,
                fixed: false,
                thrust: 2.2,
                gyration: (4.4, 3.9),
                stroke: 0.70,
                rate: 8.0,
                rotor: None,
            },
            Craft::Lm => Build {
                dry: 7_300.0,
                fuel: 7_900.0,
                height: 6.9,
                radius: 2.1,
                centre: 2.6,
                foot: 4.18,
                drop: 0.45,
                belly: 0.8,
                fixed: true,
                thrust: 2.2,
                gyration: (3.9, 3.4),
                stroke: 0.75,
                rate: 8.0,
                rotor: None,
            },
            Craft::Ingenuity => Build {
                dry: 1.8,
                fuel: 0.001,
                height: 0.42,
                radius: 0.09,
                centre: 0.08,
                foot: 0.47,
                drop: 0.13,
                belly: 0.0,
                fixed: true,
                thrust: 2.0,
                gyration: (0.030, 0.045),
                stroke: 0.11,
                rate: 20.0,
                rotor: Some(Rotor {
                    air: 0.020,
                    gravity: 3.71,
                    endurance: 420.0,
                }),
            },
            Craft::Octo => Build {
                dry: 875.0,
                fuel: 0.001,
                height: 1.5,
                radius: 0.75,
                centre: 0.75,
                foot: 1.30,
                drop: 0.25,
                belly: 0.0,
                fixed: true,
                thrust: 2.2,
                gyration: (0.95, 1.40),
                stroke: 0.22,
                rate: 14.0,
                rotor: Some(Rotor {
                    air: 5.4,
                    gravity: 1.352,
                    endurance: 420.0,
                }),
            },
            Craft::Quad => Build {
                dry: 9.0,
                fuel: 0.001,
                height: 0.40,
                radius: 0.16,
                centre: 0.14,
                foot: 0.42,
                drop: 0.16,
                belly: 0.0,
                fixed: true,
                thrust: 2.2,
                gyration: (0.045, 0.070),
                stroke: 0.10,
                rate: 20.0,
                rotor: Some(Rotor {
                    air: 1.2,
                    gravity: 9.81,
                    endurance: 900.0,
                }),
            },
            Craft::Garca => Build {
                dry: 2_400.0,
                fuel: 0.001,
                height: 2.9,
                radius: 0.95,
                centre: 1.15,
                foot: 2.1,
                drop: 0.55,
                belly: 0.0,
                fixed: true,
                // Com o impulso reduzido pela falha ainda tem de pairar na Terra.
                thrust: 2.15,
                gyration: (4.0, 8.0),
                stroke: 0.35,
                rate: 10.0,
                rotor: Some(Rotor {
                    air: 1.2,
                    gravity: 9.81,
                    endurance: 600.0,
                }),
            },
            // Cai de barriga em ar denso e volta à vertical para pousar.
            Craft::Gannet => Build {
                dry: 11_000.0,
                fuel: 9_000.0,
                height: 24.0,
                radius: 2.2,
                centre: 9.0,
                foot: 4.8,
                drop: 1.1,
                belly: 0.0,
                fixed: false,
                thrust: 2.3,
                gyration: (44.0, 2.6),
                stroke: 0.80,
                rate: 8.0,
                rotor: None,
            },
            // `foot` põe os quatro apoios sobre os patins, a 1,1 m do eixo.
            Craft::Libelinha => Build {
                dry: 1_500.0,
                fuel: 0.001,
                height: 2.6,
                radius: 0.75,
                centre: 1.10,
                foot: 1.56,
                drop: 0.30,
                belly: 0.15,
                fixed: true,
                thrust: 2.1,
                gyration: (2.6, 2.9),
                stroke: 0.20,
                rate: 13.0,
                rotor: Some(Rotor {
                    air: 1.2,
                    gravity: 9.81,
                    endurance: 900.0,
                }),
            },
            // A massa é a do ar deslocado dividida pela impulsão e fixa-se em cada mundo.
            Craft::Dirigivel => Build {
                dry: 767.0,
                fuel: 0.001,
                height: 8.4,
                radius: 1.4,
                centre: 3.6,
                foot: 2.4,
                drop: 0.7,
                belly: 0.0,
                fixed: true,
                thrust: 0.8,
                gyration: (36.0, 16.0),
                stroke: 0.45,
                rate: 8.0,
                rotor: None,
            },
        }
    }

    /// Dimensões no mundo com ar `air` (kg/m³) e gravidade `gravity` (m/s²), ou a razão
    /// pela qual o veículo não voa aí.
    pub fn fitted(self, air: f64, gravity: f64) -> Result<Build, &'static str> {
        let mut build = self.build();
        if self == Craft::Dirigivel {
            if air < FLOATING_AIR {
                return Err(if air == 0.0 {
                    "There is no air here to float in."
                } else {
                    "The Martian air is too thin to float in."
                });
            }
            build.dry = air * ENVELOPE / BUOYANCY;
        }
        if let Some(rotor) = build.rotor {
            // A sustentação acompanha a densidade do ar e o peso acompanha a gravidade.
            let lift = air / rotor.air * (rotor.gravity / gravity);
            build.thrust = (build.thrust * lift).min(MOST_LIFT);
            if build.thrust < LEAST_LIFT {
                return Err(match (self, air == 0.0) {
                    (Craft::Quad, true) => "There is no air here, so rotors produce no lift.",
                    (Craft::Quad, false) => "The Martian air is too thin for these rotors.",
                    (Craft::Garca, true) => {
                        "There is no air here, so wings and rotors produce no lift."
                    }
                    (Craft::Libelinha, true) => "There is no air here, so rotors produce no lift.",
                    (Craft::Libelinha, false) => "The Martian air is too thin for these rotors.",
                    (Craft::Garca, false) => {
                        "The Martian air is too thin for its wings and rotors."
                    }
                    _ => "The rotors cannot lift this vehicle here.",
                });
            }
        }
        Ok(build)
    }

    /// Voa junto ao solo, com pouca altura sobre o destino e o relevo.
    pub fn low(self) -> bool {
        matches!(
            self,
            Craft::Ingenuity
                | Craft::Octo
                | Craft::Quad
                | Craft::Garca
                | Craft::Dirigivel
                | Craft::Libelinha
        )
    }

    /// Orienta a proa (+y do corpo) no sentido da deslocação em voo autónomo.
    pub fn steers(self) -> bool {
        matches!(
            self,
            Craft::Quad | Craft::Garca | Craft::Dirigivel | Craft::Libelinha
        )
    }

    /// Na ajuda, leva a proa para onde o comando o manda.
    pub fn leads(self) -> bool {
        matches!(self, Craft::Garca | Craft::Dirigivel | Craft::Libelinha)
    }

    /// Velocidade de cruzeiro pretendida em trajetos longos, em m/s.
    pub fn cruise(self) -> f64 {
        match self {
            Craft::Foguetao | Craft::Saltador | Craft::Modulo | Craft::Lm | Craft::Gannet => 48.0,
            Craft::Ingenuity => 16.0,
            Craft::Octo => 24.0,
            Craft::Quad => 20.0,
            Craft::Garca => 36.0,
            Craft::Dirigivel => 10.0,
            Craft::Libelinha => 32.0,
        }
    }

    /// Margem em altura sobre o relevo do caminho e altura mínima sobre o destino.
    pub fn margins(self) -> (f64, f64) {
        match self {
            Craft::Garca => (12.0, 8.0),
            Craft::Dirigivel => (12.0, 6.0),
            Craft::Libelinha => (12.0, 6.0),
            craft if craft.low() => (7.0, 5.0),
            _ => (15.0, 12.0),
        }
    }
}
