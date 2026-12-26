//! Aviões de hélice. Pelicano: hidroavião de flutuadores. A Cegonha, de rodas, está em `bush`.
//! Pelicano: A asa tem sustentação, arrasto e perda; os flutuadores
//! têm impulsão, uma bossa de resistência e deslizam depois dela. O piloto automático navega na
//! água, escolhe a corrida, descola, segue um percurso de curvas e retas e amara contra o vento.
//! Coeficientes plausíveis, não calibrados. As superfícies de comando pedem velocidades de
//! rotação, com autoridade proporcional à pressão do ar.
use self::job::{BUDGET, Job, Later, Then};
use super::boats::swell;
use super::fixed::{PPM, TURN, cos, sin};
use super::flight::{Cause, Command, Foot, Frame, MAX_TICKS, Phase, Scenario, Verdict};
use super::route::mesh::Mesh;
use super::route::{self, Route};
use super::session::Mode;
use super::sky::{self, Leg, Run};
use super::terrain::{Terrain, header};
use super::vector::{Q, V};
use super::wheels::micro;
use serde::Deserialize;
use std::sync::Arc;

#[path = "bush.rs"]
pub(super) mod bush;
#[path = "job.rs"]
pub(super) mod job;
#[path = "strip.rs"]
pub(super) mod strip;

const SUBSTEPS: u32 = 20;
const DT: f64 = 0.0025;
const TICK: f64 = 0.05;
/// Imersão em repouso e posição dos quatro pontos dos flutuadores.
const SAG: f64 = 0.32;
const FLOAT: (f64, f64) = (1.45, 2.2);
/// Calado e folga de quem navega entre a costa e as rochas.
const DRAUGHT: i64 = 700_000;
/// Maior imersão dos flutuadores que se publica: a cena não aceita mais. Só um embate a passa.
const DEEPEST: f64 = 3.0;
/// Passos entre duas tentativas.
const PAUSE: u32 = 10;

/// Unidades de planeamento de uma procura de corridas e de cada par partida e chegada.
const LOOK: u32 = 1_500;
/// Na água as procuras de corridas veem muito mais sítios, e cada par custa menos.
const LOOK_SEA: u32 = 2_500;
const PAIR_SEA: u32 = 35;
const PAIR: u32 = 60;
/// Passos fora do chão a partir dos quais está mesmo a voar, e não num salto de uma roda.
const SUSTAINED: u32 = 20;
/// Só se planeia parado: abaixo desta velocidade, e a menos destes metros de onde começou.
const STILL: f64 = 0.5;
const DRIFT: f64 = 3.0;

/// Números de um avião. Velocidades em m/s, ângulos em radianos.
#[derive(Clone, Copy)]
pub(super) struct Spec {
    pub mass: f64,
    pub wing: f64,
    /// Impulso parado, e a velocidade em que o hélice deixa de puxar.
    pub pull: f64,
    pub pitch_speed: f64,
    /// Altura do centro de massa sobre a linha de água, ou sobre a base das rodas quando pousado.
    pub centre: f64,
    pub gyration: V,
    /// Ângulo da asa no corpo, ângulo de ataque em que entra em perda e sustentação.
    pub incidence: f64,
    pub stall: f64,
    pub slope: f64,
    pub lift: f64,
    pub flap_lift: f64,
    /// Velocidade de cruzeiro, a das curvas do percurso, a da aproximação e a de rodar.
    pub cruise: f64,
    pub pattern: f64,
    pub approach: f64,
    pub rotate: f64,
    pub taxi: f64,
    /// Abaixo desta velocidade, parar na água ou no solo está acabado.
    pub stopped: f64,
    /// Autonomia a pleno, em segundos.
    pub endurance: f64,
    pub ceiling: f64,
    /// Pressão do ar com que os lemes têm toda a autoridade.
    pub bite: f64,
    /// Menor velocidade usada nas contas do voo e das curvas.
    pub floor: f64,
    pub turn_floor: f64,
    /// Ângulo de ataque para onde o avião tende sozinho em manual.
    pub trim: f64,
    /// Altura em que arredonda, descida e motor no arredondamento.
    pub flare: f64,
    pub sink: (f64, f64),
    pub idle: f64,
    /// Distância do ponto do percurso a que aponta.
    pub reach: f64,
    /// Sem motor: metros antes do fim do declive a que aponta e metros planados por metro de altura.
    pub short: f64,
    pub soar: f64,
    /// Velocidade extra pedida em assistido e velocidade abaixo da qual estende os flapes.
    pub boost: f64,
    pub flapping: f64,
}

const PELICANO: Spec = Spec {
    mass: 2100.0,
    wing: 23.0,
    pull: 8200.0,
    pitch_speed: 76.0,
    centre: 1.9,
    gyration: V(1.9, 2.0, 2.5),
    incidence: 0.07,
    stall: 0.27,
    slope: 4.9,
    lift: 0.25,
    flap_lift: 0.7,
    cruise: 38.0,
    pattern: 38.0,
    approach: 31.0,
    rotate: 27.5,
    taxi: 7.0,
    stopped: 7.0,
    endurance: 1500.0,
    ceiling: 600.0,
    bite: 450.0,
    floor: 15.0,
    turn_floor: 20.0,
    trim: 0.10,
    flare: 7.0,
    sink: (0.45, 0.27),
    idle: 0.35,
    reach: 55.0,
    short: sky::SHORT,
    soar: 9.0,
    boost: 14.0,
    flapping: 34.0,
};

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Plane {
    Pelicano,
    Cegonha,
}

#[derive(Deserialize)]
pub(super) struct Scene {
    #[serde(default)]
    pub name: String,
    pub air_g_m3: f64,
    pub wind_mm_s: [f64; 2],
}

/// O que o piloto automático está a fazer.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(super) enum Stage {
    Moored,
    /// A navegar para o destino ou para o início da corrida de descolagem.
    Taxi,
    Align,
    Roll,
    /// No ar, a seguir `leg`.
    Air,
    /// Na água depois da amaragem, ainda depressa.
    Rollout,
}

/// Pedido ao avião: inclinação lateral, ângulo da trajetória e o que as mãos fazem no motor.
#[derive(Clone, Copy, Default)]
pub(super) struct Aim {
    bank: f64,
    pitch: f64,
    /// Velocidade de rotação pedida na água, para a direita.
    steer: f64,
    /// Em manual, o comando pede rotação em vez de atitude.
    rates: Option<(f64, f64)>,
    /// Travões das rodas, de 0 a 1, e roda principal que trava sozinha para rodar no lugar.
    pub brake: f64,
    pub pivot: f64,
}

/// Um avião da sessão: o hidroavião ou, com `bush`, o de rodas.
pub struct Seaplane {
    pub(super) spec: Spec,
    /// Trem de aterragem, rodas e levantamento do solo. Só a Cegonha o tem.
    pub(super) bush: Option<Box<bush::Bush>>,
    pub terrain: Terrain,
    pub(super) chart: Terrain,
    pub place: V,
    pub velocity: V,
    pub attitude: Q,
    pub spin: V,
    pub(super) air: f64,
    pub(super) breeze: V,
    pub(super) wind: V,
    pub(super) gravity: f64,
    pub(super) fuel: f64,
    pub(super) throttle: f64,
    pub(super) demand: f64,
    pub(super) flaps: f64,
    pub(super) flapped: f64,
    pub(super) aim: Aim,
    /// Comandos mostrados: ailerons e leme de profundidade.
    shown: (f64, f64),
    stroke: [f64; 4],
    pub(super) time: f64,
    pub(super) stage: Stage,
    pub(super) leg: Option<Leg>,
    pub(super) takeoff: Option<Run>,
    pub(super) taxi: Option<super::route::Route>,
    pub(super) anchor: Option<V>,
    pub(super) mode: Mode,
    pub(super) phase: Phase,
    pub(super) cause: Cause,
    pub(super) goal: [i32; 2],
    pub(super) site: V,
    pub(super) verdict: Verdict,
    pub(super) pending: bool,
    pub(super) halted: bool,
    pub(super) failed: bool,
    /// O depósito já estava vazio no passo anterior.
    dry: bool,
    /// Sítios já experimentados desde que ficou sem destino.
    pub(super) tries: usize,
    /// Passo da última procura de percurso no ar, mais um. Só se faz uma por passo.
    pub(super) sought: u32,
    /// Passo, mais um, em que a última procura no ar deu um percurso.
    pub(super) found: u32,
    /// Amaragens desde o último pedido.
    pub(super) landings: u32,
    /// Água do destino pedido. `site` é para onde vai agora, que pode ser um desvio.
    pub(super) bound: V,
    pub(super) airborne: bool,
    pub(super) touch: [f64; 2],
    pub(super) struck: f64,
    pub(super) calm: u32,
    pub(super) tick: u32,
    /// Malha da água, só no hidroavião.
    sea: Option<Arc<Mesh>>,
    /// Planeamento no chão ou na água por acabar.
    pub(super) job: Option<Box<Job>>,
    /// Unidades de planeamento por passo, e as gastas no último.
    pub(super) budget: u32,
    pub(super) spent: u32,
    /// Destino aceite sem motor no chão, sem ter havido com que verificar o percurso.
    unchecked: bool,
}

pub(super) fn level(terrain: &Terrain, at: V) -> f64 {
    terrain.height(micro(at.0), micro(at.1)) as f64 / 1e6
}

fn dry(terrain: &Terrain, at: V) -> bool {
    terrain.shore(micro(at.0), micro(at.1)) > 0
}

impl Seaplane {
    pub fn open(
        data: &'static [u8],
        plane: Plane,
        scenario: Scenario,
    ) -> Result<Self, &'static str> {
        const INVALID: &str = "Mundo sem dados de voo.";
        let terrain = Terrain::load(data)?;
        let text = header(data).ok_or(INVALID)?;
        let scene: Scene = serde_json::from_slice(text).map_err(|_| INVALID)?;
        let air = scene.air_g_m3 / 1e3;
        if air < 0.5 {
            return Err(if air > 0.0 {
                "The Martian air is too thin for this wing."
            } else {
                "There is no air here, so wings produce no lift."
            });
        }
        if plane == Plane::Cegonha {
            return Self::open_bush(data, terrain, scene, scenario);
        }
        let Some([x, y, heading]) = terrain.moor.filter(|_| terrain.open_sea()) else {
            return Err(if terrain.moor.is_none() && !terrain.water.is_empty() {
                "There is no mooring for a floatplane here."
            } else {
                "There is no open water long enough for a floatplane here."
            });
        };
        if scenario == Scenario::Encosta {
            return Err("A floatplane needs open water, not a slope.");
        }
        let chart = Terrain::load(data)?.navigable(DRAUGHT);
        let moor = V(x as f64 / 1e3, y as f64 / 1e3, 0.0);
        let way = {
            let angle = heading * TURN / 360_000;
            V(
                sin(angle) as f64 / PPM as f64,
                cos(angle) as f64 / PPM as f64,
                0.0,
            )
        };
        let breeze = V(scene.wind_mm_s[0] / 1e3, scene.wind_mm_s[1] / 1e3, 0.0);
        let mut plane = Self::idle(PELICANO, terrain, chart, air, breeze);
        let closed = route::barred(&plane.chart, |_| false);
        plane.sea = Some(Mesh::shared(
            (data.as_ptr() as usize, false),
            &plane.chart,
            &closed,
        ));
        // Ao abrir planeia-se tudo de uma vez.
        plane.budget = u32::MAX;
        plane.place = V(moor.0, moor.1, PELICANO.centre);
        plane.attitude = facing(way);
        plane.stroke = [SAG; 4];
        plane.anchor = Some(moor);
        plane.goal = [x as i32, y as i32];
        plane.site = moor;
        match scenario {
            Scenario::Salto => {
                // O primeiro ponto de passagem distante serve de destino.
                let far = |p: &&[i32; 2]| {
                    (V(f64::from(p[0]) / 1e3, f64::from(p[1]) / 1e3, 0.0) - moor).length() > 380.0
                };
                if let Some(gate) = plane.terrain.sea_gates.iter().find(far).copied() {
                    plane.goal = gate;
                    plane.request();
                }
            }
            Scenario::Descida => {
                // Chega do largo, já no ar, para amarar junto ao ancoradouro.
                let edge = plane.terrain.limit as f64 / 1e6;
                let from = moor - way * 60.0;
                let at = V(-from.0.signum() * (edge - 60.0), from.1 * 0.3, 0.0);
                let toward = (moor - at).flat().unit();
                plane.place = at + V(0.0, 0.0, level(&plane.terrain, at) + 150.0);
                plane.velocity = toward * PELICANO.cruise;
                plane.attitude = facing(toward);
                (plane.throttle, plane.demand, plane.flaps) = (0.4, 0.4, 0.35);
                (plane.stroke, plane.airborne, plane.calm) = ([0.0; 4], true, 0);
                (plane.anchor, plane.stage, plane.phase) = (None, Stage::Air, Phase::Transit);
                plane.request();
            }
            _ => {}
        }
        // A procura feita aqui não conta para o primeiro passo.
        (plane.sought, plane.found) = (0, 0);
        (plane.budget, plane.spent) = (BUDGET, 0);
        Ok(plane)
    }

    /// Avião parado na origem, ainda sem sítio nem destino.
    pub(super) fn idle(spec: Spec, terrain: Terrain, chart: Terrain, air: f64, breeze: V) -> Self {
        Self {
            spec,
            bush: None,
            chart,
            place: V::default(),
            velocity: V::default(),
            attitude: Q::UPRIGHT,
            spin: V::default(),
            air,
            breeze,
            wind: V::default(),
            gravity: terrain.gravity as f64 / 1e6,
            fuel: 1.0,
            throttle: 0.0,
            demand: 0.0,
            flaps: 0.0,
            flapped: 0.0,
            aim: Aim::default(),
            shown: (0.0, 0.0),
            stroke: [0.0; 4],
            time: 0.0,
            stage: Stage::Moored,
            leg: None,
            takeoff: None,
            taxi: None,
            anchor: None,
            mode: Mode::Auto,
            phase: Phase::Landed,
            cause: Cause::None,
            goal: [0; 2],
            site: V::default(),
            verdict: Verdict::None,
            pending: false,
            halted: false,
            failed: false,
            dry: false,
            tries: 0,
            sought: 0,
            found: 0,
            landings: 0,
            bound: V::default(),
            airborne: false,
            touch: [0.0; 2],
            struck: 0.0,
            calm: 20,
            tick: 0,
            sea: None,
            job: None,
            budget: BUDGET,
            spent: 0,
            unchecked: false,
            terrain,
        }
    }

    pub(super) fn ahead(&self) -> V {
        self.attitude.turn(V(0.0, 1.0, 0.0))
    }

    /// Distância à água ou ao solo por baixo da linha de água dos flutuadores, ou das rodas.
    pub(super) fn height(&self) -> f64 {
        self.place.2 - self.spec.centre - level(&self.terrain, self.place)
    }

    /// Pousado: um flutuador na água ou uma roda no chão.
    pub(super) fn down(&self) -> bool {
        self.stroke.iter().any(|s| *s > 0.0)
    }

    pub(super) fn speed(&self) -> f64 {
        (self.velocity - self.wind).length()
    }

    pub(super) fn away(&self, at: V) -> f64 {
        (at - self.place).flat().length()
    }

    /// Impulso disponível com o motor a fundo.
    fn pull(&self) -> f64 {
        if self.failed || self.fuel <= 0.0 {
            return 0.0;
        }
        let spec = &self.spec;
        spec.pull * (self.air / 1.225) * (1.0 - self.speed() / spec.pitch_speed).clamp(0.0, 1.0)
    }

    /// Coeficientes de sustentação e de arrasto para um ângulo de ataque da asa.
    fn polar(&self, angle: f64) -> (f64, f64) {
        let spec = &self.spec;
        let bonus = spec.flap_lift * self.flaps;
        let top = spec.lift + spec.slope * spec.stall;
        let lift = if angle > spec.stall {
            // Em perda a sustentação cai e o arrasto sobe depressa.
            top - 3.2 * (angle - spec.stall).min(0.28)
        } else {
            (spec.lift + spec.slope * angle).max(-0.9)
        };
        let lost = (angle.abs() - spec.stall).clamp(0.0, 1.0);
        let lift = lift + bonus;
        let still = if self.throttle < 0.02 { 0.012 } else { 0.0 };
        let drag = 0.038 + 0.045 * self.flaps + still + 0.046 * lift * lift + 1.6 * lost;
        (lift, drag)
    }

    /// Escolhe a água, a corrida e o percurso até ao destino pedido.
    pub(super) fn request(&mut self) {
        let goal = V(
            f64::from(self.goal[0]) / 1e3,
            f64::from(self.goal[1]) / 1e3,
            0.0,
        );
        let flying = self.stage == Stage::Air || !self.down();
        if !flying && self.away(goal) < 8.0 {
            self.stay();
            (self.verdict, self.halted) = (Verdict::Accepted, false);
            return;
        }
        let site = match self.berth(goal) {
            Ok(site) => site,
            Err(refusal) => {
                self.verdict = refusal;
                if let Some(job) = &mut self.job {
                    job.quiet = true;
                }
                return;
            }
        };
        self.job = None;
        if self.down() {
            self.tries = 0;
        }
        let moved = (site - goal).length() > 2.0;
        // Sem motor no chão não há percurso a verificar: o destino fica à espera da reparação.
        if self.grounded() && !self.powered() {
            if matches!(self.stage, Stage::Taxi | Stage::Align) {
                (self.leg, self.taxi, self.takeoff) = (None, None, None);
                self.stage = Stage::Moored;
            }
            self.unchecked = true;
            return self.accept(site, moved, true);
        }
        if let Some(found) = self.plan(site, Then::Request { moved }) {
            self.settle(site, moved, found);
        } else {
            self.verdict = Verdict::None;
        }
    }

    /// Aceita ou recusa um pedido, já sabendo se há percurso.
    fn settle(&mut self, site: V, moved: bool, found: bool) {
        let flying = self.stage == Stage::Air || !self.down();
        // A planar, um destino fora do alcance fica para depois de amarar.
        if !found && (self.powered() || !flying) {
            self.verdict = Verdict::Crowded;
            return;
        }
        self.unchecked = false;
        self.accept(site, moved, found);
    }

    fn accept(&mut self, site: V, moved: bool, found: bool) {
        self.verdict = if moved {
            Verdict::Moved
        } else {
            Verdict::Accepted
        };
        if found {
            self.site = site;
        }
        (self.bound, self.landings) = (site, 0);
        if let Some(bush) = &mut self.bush {
            bush.forget();
        }
        (self.pending, self.halted) = (true, false);
    }

    /// Pousado e fora da corrida de descolagem: o percurso é planeado aos bocados.
    fn grounded(&self) -> bool {
        self.stage != Stage::Air && self.stage != Stage::Roll && self.down()
    }

    /// Onde o avião pode ficar junto a `goal`, ou a razão para o recusar.
    fn berth(&self, goal: V) -> Result<V, Verdict> {
        match &self.bush {
            Some(bush) => bush.spot(&self.terrain, goal),
            None => sky::berth(&self.chart, goal).ok_or(Verdict::Land),
        }
    }

    /// Percurso até `site` a partir de onde está. `Some(false)`, e nada muda, se não o houver.
    /// `None` se ficou por acabar e `then` diz o que fazer quando acabar.
    fn plan(&mut self, site: V, then: Then) -> Option<bool> {
        if !self.grounded() {
            return Some(if self.bush.is_some() {
                self.fly_land(site)
            } else {
                self.fly_sea(site)
            });
        }
        self.sought = self.tick + 1;
        let mut job = Job::new(then, site, self.place.flat());
        (job.wind, job.tries, job.landings) = (self.wind, self.tries, self.landings);
        job.born = self.tick;
        let found = self.work(&mut job);
        if found.is_none() {
            self.job = Some(Box::new(job));
        }
        found
    }

    /// Um passo de planeamento no chão ou na água.
    fn work(&mut self, job: &mut Job) -> Option<bool> {
        job.begin(self.budget);
        let found = if self.bush.is_some() {
            self.plan_land(job)
        } else {
            self.plan_sea(job)
        };
        self.spent += job.spent;
        found.ok()
    }

    /// Não há, por agora, percurso até ao destino aceite. Se nunca chegou a ser verificado, por ter
    /// sido pedido sem motor, recusa-o já, como teria recusado com motor.
    fn not_yet(&mut self) {
        if self.unchecked {
            (self.pending, self.verdict, self.unchecked) = (false, Verdict::Crowded, false);
        } else {
            self.tries += 1;
        }
    }

    /// Continua o que ficou por acabar.
    fn carry_on(&mut self) {
        let Some(mut job) = self.job.take_if(|job| job.born < self.tick) else {
            return;
        };
        if !self.grounded() {
            job.aloft += 1;
            if job.aloft < SUSTAINED {
                self.job = Some(job);
            } else if let Then::Request { moved } = job.then {
                // Saiu mesmo do chão à mão: o destino deste planeamento é verificado no ar.
                let kept = self.verdict;
                if let Some(found) = self.plan(job.site, job.then) {
                    self.settle(job.site, moved, found);
                }
                if job.quiet {
                    self.verdict = kept;
                }
            }
            return;
        }
        job.aloft = 0;
        // Um plano só vale do sítio onde o avião está parado e com o vento de agora.
        if self.velocity.flat().length() >= STILL {
            self.job = Some(job);
            return;
        }
        if self.away(job.here) > DRIFT || job.wind != self.wind {
            job.restart(self.place.flat());
            (job.wind, job.tries, job.landings) = (self.wind, self.tries, self.landings);
        }
        let Some(found) = self.work(&mut job) else {
            self.job = Some(job);
            return;
        };
        self.sought = self.tick + 1;
        if !found && self.stage != Stage::Moored {
            self.anchor = None;
        }
        let kept = self.verdict;
        match job.then {
            Then::Request { moved } => self.settle(job.site, moved, found),
            Then::Onward if found => (self.site, self.unchecked) = (self.bound, false),
            Then::Onward => self.not_yet(),
            Then::Keep => {}
        }
        if job.quiet {
            self.verdict = kept;
        }
    }

    /// Percurso no ar até `site`, a partir de onde está.
    fn fly_sea(&mut self, site: V) -> bool {
        let here = self.place.flat();
        let way = self.velocity.flat().unit();
        let from = Run { at: here, way };
        self.sought = self.tick + 1;
        let powered = !self.failed && self.fuel > 0.0;
        let long = if powered {
            sky::LANDING
        } else {
            sky::UNPOWERED
        };
        let glide = (!powered).then_some(self.place.2 - self.spec.centre);
        let reach = glide.map(|height| (here, height));
        let runs = sky::landings(&self.terrain, &self.chart, site, self.wind, long, reach);
        let Some((_, leg)) = sky::join(
            &self.terrain,
            &[from],
            &runs,
            self.place.2 - self.spec.centre,
            glide,
        ) else {
            return false;
        };
        (self.leg, self.taxi) = (Some(leg), None);
        (self.found, self.tries) = (self.tick + 1, 0);
        // A meio da corrida acaba primeiro a descolagem, na faixa que já foi verificada.
        if self.stage != Stage::Roll {
            (self.stage, self.takeoff) = (Stage::Air, None);
        }
        true
    }

    /// Percurso na água até `site`: a navegar, ou a descolar e amarar.
    fn plan_sea(&mut self, job: &mut Job) -> Result<bool, Later> {
        let (site, here, wind) = (job.site, job.here, job.wind);
        // Perto, navega. A corrida de descolagem sozinha já é mais longa.
        if (site - here).flat().length() < 420.0 {
            let route = self.channel(job, here, site, false)?;
            if route.complete && length(&route) < 480.0 {
                (self.taxi, self.leg, self.takeoff) = (Some(route), None, None);
                (self.stage, self.anchor) = (Stage::Taxi, None);
                return Ok(true);
            }
        }
        // Se daqui não há corrida que sirva, as tentativas seguintes procuram-na mais longe.
        let ring = job.tries.div_ceil(8) as f64;
        let base = here + sky::compass((job.tries % 8) as i64, 8) * (ring * 300.0);
        let mut runs = job.once(LOOK_SEA, || {
            sky::landings(&self.terrain, &self.chart, site, wind, sky::LANDING, None)
        })?;
        let mut starts = job.once(LOOK_SEA, || {
            sky::departures(&self.terrain, &self.chart, base, wind)
        })?;
        for _ in 0..4 {
            let units = PAIR_SEA * (starts.len() * runs.len()) as u32;
            let joined = job.once(units, || {
                sky::join(&self.terrain, &starts, &runs, 6.0, None)
            })?;
            let Some((start, leg)) = joined else {
                return Ok(false);
            };
            let out = self.channel(job, here, start.at, false)?;
            if !out.complete {
                starts.retain(|run| run.at != start.at);
                continue;
            }
            let end = leg.run.at + leg.run.way * sky::STOPPED;
            if !self.channel(job, end, site, true)?.complete {
                runs.retain(|run| run.at != leg.run.at);
                continue;
            }
            (self.taxi, self.takeoff, self.leg) = (Some(out), Some(start), Some(leg));
            (self.stage, self.anchor) = (Stage::Taxi, None);
            return Ok(true);
        }
        Ok(false)
    }

    /// Rota na água. Vinda de fora da carta, começa por um troço direto até à margem dela, que aqui
    /// ganha pontos: o afastamento mede-se até ao ponto mais próximo.
    fn channel(&self, job: &mut Job, from: V, to: V, only_reach: bool) -> Result<Route, Later> {
        let micros = |v: V| (micro(v.0), micro(v.1));
        let Some(mesh) = &self.sea else {
            return Ok(Route::default());
        };
        let mut route = job.route(mesh, micros(from), micros(to), only_reach)?;
        let mut points = Vec::with_capacity(route.points.len());
        for pair in route.points.windows(2) {
            let (dx, dy) = (pair[1].0 - pair[0].0, pair[1].1 - pair[0].1);
            let parts = dx.abs().max(dy.abs()) / 4_000_000 + 1;
            points.extend(
                (0..parts).map(|k| (pair[0].0 + dx * k / parts, pair[0].1 + dy * k / parts)),
            );
        }
        points.extend(route.points.last());
        route.points = points;
        Ok(route)
    }

    /// Percurso até ao destino pedido, que um desvio não apaga.
    pub(super) fn onward(&mut self) -> Option<bool> {
        let good = self.plan(self.bound, Then::Onward);
        if good == Some(true) {
            (self.site, self.unchecked) = (self.bound, false);
        }
        good
    }

    pub(super) fn powered(&self) -> bool {
        !self.failed && self.fuel > 0.0
    }

    /// Sem destino: larga o percurso e procura a água mais próxima que tenha espaço.
    fn divert(&mut self) {
        (self.leg, self.tries) = (None, 0);
        self.search();
    }

    /// Experimenta um sítio, do mais próximo para o mais distante. Se este passo já fez uma procura, fica
    /// para o seguinte; entre duas tentativas falhadas passam `PAUSE` passos.
    fn search(&mut self) {
        let wait = match (self.tries, self.powered()) {
            (0, _) => 1,
            (_, true) => PAUSE,
            // A planar, cada segundo gasta altura.
            (_, false) => PAUSE / 2,
        };
        if self.sought > 0 && self.tick + 1 < self.sought + wait {
            return;
        }
        self.sought = self.tick + 1;
        let inside = self.terrain.limit as f64 / 1e6 - 60.0;
        let ahead = self.place.flat() + self.velocity.flat() * 6.0;
        let here = V(
            ahead.0.clamp(-inside, inside),
            ahead.1.clamp(-inside, inside),
            0.0,
        );
        // O avião de rodas sem motor não espera: experimenta já os sítios, do que fica à frente para
        // os mais distantes, porque cada segundo à espera é chão que deixa de alcançar.
        let gliding = self.bush.is_some() && !self.powered();
        // Primeiro o sítio para onde já ia: foi escolhido por se alcançar.
        let refuge = self.bush.as_ref().and_then(|bush| bush.refuge);
        let kept = if gliding {
            self.berth(refuge.unwrap_or(self.site)).ok()
        } else {
            None
        };
        let mut near: Vec<V> = (0..5)
            .flat_map(|ring| (0..if ring == 0 { 1 } else { 8 }).map(move |index| (ring, index)))
            .filter_map(|(ring, index)| {
                let at = here + sky::compass(index, 8) * (f64::from(ring) * 160.0);
                self.berth(at).ok()
            })
            .collect();
        if let Some(site) = kept {
            near.insert(0, site);
        }
        let most = if gliding { near.len().min(12) } else { 1 };
        for _ in 0..most {
            let site = near.get(self.tries % near.len().max(1)).copied();
            // `plan` volta a zero quando encontra percurso.
            self.tries += 1;
            if let Some(site) = site
                && self.plan(site, Then::Keep) == Some(true)
            {
                self.site = site;
                break;
            }
        }
    }

    /// Sem motor, baixo e já na reta final: o percurso que tem é melhor do que nenhum.
    fn committed(&self) -> bool {
        let landing = self.leg.as_ref().is_some_and(|leg| leg.last());
        !self.powered() && self.height() <= 30.0 && landing
    }

    /// Há um percurso por acabar de planear.
    #[cfg(test)]
    pub fn planning(&self) -> bool {
        self.job.is_some()
    }

    /// Unidades de planeamento gastas no último passo.
    #[cfg(test)]
    pub fn spent(&self) -> u32 {
        self.spent
    }

    /// Na água, ainda depressa, e se guarda algum percurso.
    #[cfg(test)]
    pub fn fast_afloat(&self) -> (bool, bool) {
        (
            self.down() && self.velocity.length() > self.spec.taxi + 2.0,
            self.leg.is_some() || self.taxi.is_some() || self.takeoff.is_some(),
        )
    }

    fn halt(&mut self) {
        // Repetir a paragem no ar não recomeça a procura.
        let again = self.halted && self.pending;
        (self.halted, self.verdict) = (true, Verdict::None);
        if self.stage == Stage::Air || !self.down() {
            if self.mode == Mode::Auto {
                if !again && !self.committed() {
                    self.divert();
                }
                self.pending = true;
            } else {
                self.pending = false;
            }
            return;
        }
        self.stay();
    }

    /// Na água, pára onde estiver e larga o percurso.
    fn stay(&mut self) {
        (self.leg, self.taxi, self.takeoff, self.job) = (None, None, None, None);
        self.stage = if self.velocity.length() > self.spec.stopped {
            Stage::Rollout
        } else {
            Stage::Moored
        };
        self.site = self.place.flat();
        self.pending = false;
    }

    pub fn advance(&mut self, command: Command) -> Result<Frame, &'static str> {
        let unit = |v: i32| (-1000..=1000).contains(&v);
        let edge = self.terrain.limit / 1000 - 2_000;
        let sticks = [command.lean[0], command.lean[1], command.lift, command.turn];
        if self.tick >= MAX_TICKS
            || !sticks.into_iter().all(unit)
            || command.goal.iter().any(|v| i64::from(*v).abs() > edge)
        {
            return Err("Command out of range.");
        }
        let changed = command.goal != self.goal;
        let engaged = command.mode == Mode::Auto && self.mode != Mode::Auto;
        let dry = self.fuel <= 0.0;
        // O depósito vazio no ar conta como o motor parado: o percurso com motor já não serve.
        let failing = command.failure && !self.failed;
        let broke = failing || dry && !self.dry && !self.down();
        self.dry = dry;
        self.goal = command.goal;
        self.failed = command.failure;
        self.mode = command.mode;
        self.wind = if command.wind {
            self.breeze
        } else {
            V::default()
        };
        // O avião de rodas perdido guarda a causa: sem isto um toque na água deixava de o dizer.
        if self.bush.is_none() || !matches!(self.phase, Phase::Tipped | Phase::Lost) {
            self.cause = Cause::None;
        }
        if !matches!(self.phase, Phase::Tipped | Phase::Lost) {
            if failing {
                // Uma avaria acaba a viagem, no ar ou na água, em qualquer modo. Um destino pedido
                // com ela ou depois dela espera pelo motor.
                (self.pending, self.job) = (false, None);
            }
            self.spent = 0;
            if changed {
                self.request();
            }
            if command.stop {
                self.halt();
            }
            if engaged && self.down() {
                // O percurso de antes de comandar à mão já não serve.
                (self.leg, self.taxi, self.takeoff) = (None, None, None);
            }
            if (engaged || broke) && self.mode == Mode::Auto {
                self.resume();
            }
            self.carry_on();
            self.decide(command);
        } else {
            (self.demand, self.aim, self.pending) = (0.0, Aim::default(), false);
            self.job = None;
        }
        for _ in 0..SUBSTEPS {
            self.substep();
        }
        self.judge();
        self.tick += 1;
        Ok(self.frame())
    }

    /// Passa a autónomo, ou perde o motor: refaz o percurso a partir de onde está.
    fn resume(&mut self) {
        if !self.down() {
            self.stage = Stage::Air;
            let now = self.tick + 1;
            if self.found == now {
                // O pedido ou a paragem deste passo já deu um percurso para o estado atual.
                return;
            }
            if !self.committed() {
                if self.sought == now {
                    // Uma procura por passo: a seguinte continua no próximo.
                    self.leg = None;
                } else if self.bush.is_some()
                    && !self.powered()
                    && self.pending
                    && !self.halted
                    && self.leg.is_some()
                {
                    // O avião de rodas sem motor segue o percurso que já tem: refazê-lo gasta altura.
                } else if !self.pending || self.halted || self.onward() != Some(true) {
                    // Um destino pedido com o motor avariado fica, se ainda se alcançar a planar.
                    self.divert();
                }
            }
        } else if self.velocity.length() > self.spec.taxi + 2.0 {
            self.abort();
        } else {
            // O percurso de antes já não serve. Com destino, é `Moored` que pede outro.
            (self.stage, self.taxi, self.takeoff, self.leg) = (Stage::Moored, None, None, None);
        }
    }

    /// Trava na água. Numa corrida interrompida segue em frente, porque o rumo da amaragem pode ser outro.
    fn abort(&mut self) {
        if self.stage == Stage::Roll {
            (self.leg, self.takeoff) = (None, None);
        }
        self.stage = Stage::Rollout;
    }

    fn decide(&mut self, command: Command) {
        let stick = (
            f64::from(command.lean[0]) / 1e3,
            f64::from(command.lean[1]) / 1e3,
        );
        let lift = f64::from(command.lift) / 1e3;
        let turn = f64::from(command.turn) / 1e3;
        self.aim = Aim::default();
        if self.failed {
            self.cause = Cause::Failure;
        } else if self.fuel <= 0.0 {
            self.cause = Cause::Fuel;
        }
        let edge = self.terrain.limit as f64 / 1e6 + 250.0;
        let flat = self.place.flat();
        let high = self.place.2 > self.spec.ceiling;
        let outside = flat.0.abs().max(flat.1.abs()) > edge || high;
        if self.mode == Mode::Auto {
            return self.autopilot();
        }
        self.stage = if self.down() {
            if self.velocity.length() > self.spec.taxi + 2.0 {
                Stage::Rollout
            } else {
                Stage::Taxi
            }
        } else {
            Stage::Air
        };
        self.phase = Phase::Pilot;
        self.anchor = None;
        if outside && !self.down() {
            // Fora da área, o piloto automático traz o avião de volta.
            self.cause = Cause::Edge;
            let climb = if high { -3.0 } else { 0.0 };
            let bank = self.toward(V::default(), 120.0);
            return self.fly(bank, climb, self.spec.pattern, 0.35);
        }
        if self.bush.is_some() && self.down() {
            return self.ground_hands(command);
        }
        if self.mode == Mode::Manual {
            self.demand = (self.demand + lift * 0.6 * TICK).clamp(0.0, 1.0);
            self.flapped = f64::from(u8::from(command.legs));
            self.aim.rates = Some((stick.0 * 1.0, stick.1 * -0.55));
            self.aim.steer = 0.4 * (turn + stick.0).clamp(-1.0, 1.0);
            return;
        }
        let height = self.height();
        if self.down() {
            self.aim.steer = 0.4 * (stick.0 + turn).clamp(-1.0, 1.0);
            if lift > 0.0 {
                self.roll();
            } else {
                // Para navegar, o comando para a frente pede velocidade.
                self.flapped = 0.0;
                self.glide_on(stick.1.max(0.0) * self.spec.taxi);
            }
            return;
        }
        // Sem motor, o neutro plana à velocidade de melhor planagem: pedir voo nivelado ou a
        // velocidade de cruzeiro gastava a altura que há.
        let gliding = !self.powered();
        let approach = self.spec.approach;
        let cruise = if gliding {
            self.spec.pattern
        } else {
            self.spec.cruise
        };
        let speed = if lift > 0.0 {
            cruise + self.spec.boost * lift
        } else {
            cruise + (cruise - approach) * lift
        };
        let flaps = if gliding && lift >= 0.0 {
            0.2
        } else if speed < self.spec.flapping {
            1.0
        } else {
            0.35
        };
        // Como em manual: para a frente, o nariz desce.
        let mut climb = stick.1 * -5.0 - if gliding { 1.0 } else { 0.0 };
        // A sair da água, o pedido de motor também sobe os primeiros metros.
        if !gliding && lift > 0.0 && height < 12.0 {
            climb = climb.max(2.0);
        }
        // Perto da superfície limita a descida, para a ajuda também arredondar.
        climb = climb.max(-(0.5 + 0.30 * height.max(0.0)));
        let most = if height < 8.0 { 0.2 } else { 0.72 };
        self.fly(stick.0 * most, climb, speed, flaps);
    }

    /// Inclinação que leva a trajetória para `at`, a `reach` metros à frente.
    pub(super) fn toward(&self, at: V, reach: f64) -> f64 {
        let track = self.velocity.flat();
        let pace = track.length().max(5.0);
        let way = track.unit();
        let gap = (at - self.place).flat().unit();
        // Positivo com o ponto à direita.
        let across = way.1 * gap.0 - way.0 * gap.1;
        let across = if way.dot(gap) < 0.0 {
            if across < 0.0 { -1.0 } else { 1.0 }
        } else {
            across
        };
        let pull = 2.0 * pace * pace * across / reach.max(40.0);
        (pull / self.gravity).clamp(-0.85, 0.85)
    }

    /// Pede atitude e motor para uma razão de subida e uma velocidade no ar. `bank` é a tangente.
    pub(super) fn fly(&mut self, bank: f64, climb: f64, speed: f64, flaps: f64) {
        self.flapped = flaps;
        let spec = self.spec;
        let pace = self.speed().max(spec.floor);
        let weight = spec.mass * self.gravity;
        let press = 0.5 * self.air * pace * pace * spec.wing;
        let load = (1.0 + bank * bank).sqrt();
        let need = weight * load / press;
        let attack = ((need - spec.lift - spec.flap_lift * self.flaps) / spec.slope)
            .clamp(-0.12, spec.stall - 0.045);
        let (_, drag) = self.polar(attack);
        let drag = drag * press;
        // Sem potência que chegue, desce para não perder velocidade.
        let spare = (self.pull() - drag) / weight + 0.022 * (pace - speed.min(spec.cruise - 3.0));
        // Ao arredondar gasta a velocidade que tem para não bater na água.
        let spare = if self.clearing() < spec.flare {
            0.0f64.max(spare)
        } else {
            spare
        };
        let path = (climb / pace).min(spare).clamp(-0.22, 0.20);
        let now = self.velocity.2 / pace;
        let error = speed - pace;
        self.demand = if self.pull() > 0.0 {
            let force = drag + weight * path + spec.mass * 0.45 * error;
            (force / self.pull()).clamp(0.0, 1.0)
        } else {
            0.0
        };
        self.aim.bank = bank;
        self.aim.pitch = (path + attack - spec.incidence + 0.9 * (path - now)).clamp(-0.26, 0.30);
    }

    /// Altura que conta para arredondar: sobre a água, ou sobre a faixa em que vai pousar.
    fn clearing(&self) -> f64 {
        let strip = self
            .leg
            .as_ref()
            .filter(|leg| self.bush.is_some() && leg.last() && leg.beyond() <= 0.0);
        strip.map_or_else(
            || self.height(),
            |leg| self.place.2 - self.spec.centre - leg.floor(),
        )
    }

    /// Corrida de descolagem: motor a fundo e nariz acima quando a asa já sustenta.
    fn roll(&mut self) {
        (self.demand, self.flapped) = (1.0, 0.5);
        self.aim.pitch = if self.speed() > self.spec.rotate {
            0.15
        } else {
            0.05
        };
    }

    /// Na água, chega a `speed` metros por segundo com o motor.
    fn glide_on(&mut self, speed: f64) {
        let now = self.velocity.dot(self.ahead());
        self.demand = if speed <= 0.0 {
            0.0
        } else {
            (0.06 + 0.10 * speed / self.spec.taxi + 0.22 * (speed - now)).clamp(0.0, 0.5)
        };
        self.aim.pitch = 0.06;
    }

    /// Governo na água para apontar a `way`.
    fn helm(&self, way: V) -> f64 {
        (1.3 * self.across(way)).clamp(-0.4, 0.4)
    }

    /// Quanto falta rodar para apontar a `way`: seno do ângulo, positivo à direita.
    pub(super) fn across(&self, way: V) -> f64 {
        let ahead = self.ahead().flat().unit();
        let across = ahead.1 * way.0 - ahead.0 * way.1;
        if ahead.dot(way) < 0.0 {
            if across < 0.0 { -1.0 } else { 1.0 }
        } else {
            across
        }
    }

    fn autopilot(&mut self) {
        let planning = self.job.is_some();
        if planning && matches!(self.stage, Stage::Taxi | Stage::Align) {
            return self.hold();
        }
        match self.stage {
            Stage::Moored => {
                self.phase = Phase::Landed;
                (self.demand, self.flapped) = (0.0, 0.0);
                if self.bush.is_some() {
                    self.park();
                } else if self.anchor.is_none() && self.velocity.length() < 1.5 {
                    self.anchor = Some(self.place.flat());
                }
                // Um destino pedido com o motor avariado espera por ele.
                if self.halted && !planning {
                    self.pending = false;
                }
                let wait = if self.tries == 0 { 1 } else { PAUSE };
                let due = self.tick + 1 >= self.sought + wait;
                if self.pending && !self.failed && self.fuel > 0.3 && due && !planning {
                    if self.tries > 16 {
                        (self.pending, self.verdict, self.tries) = (false, Verdict::Crowded, 0);
                    } else if self.onward() == Some(false) {
                        self.not_yet();
                    }
                }
            }
            Stage::Taxi if self.bush.is_some() => self.ground_taxi(),
            Stage::Taxi => self.taxiing(),
            Stage::Align if self.bush.is_some() => self.ground_align(),
            Stage::Align => {
                self.phase = Phase::Taxi;
                let Some(start) = self.takeoff else {
                    self.stage = Stage::Moored;
                    return;
                };
                self.glide_on(1.8);
                self.aim.steer = self.helm(start.way);
                if self.ahead().flat().unit().dot(start.way) > 0.997 {
                    self.stage = Stage::Roll;
                }
                if !self.powered() {
                    self.stage = Stage::Moored;
                }
            }
            Stage::Roll => {
                self.phase = Phase::Ascent;
                let Some(start) = self.takeoff else {
                    return self.abort();
                };
                if self.failed || self.fuel <= 0.0 {
                    if self.down() {
                        self.abort();
                    } else {
                        self.stage = Stage::Air;
                    }
                    return;
                }
                if self.height() > self.climbed() && self.speed() > self.spec.rotate {
                    (self.stage, self.takeoff) = (Stage::Air, None);
                    return self.airway();
                }
                if self.bush.is_some() {
                    return self.ground_roll(start);
                }
                let along = (self.place - start.at).flat().dot(start.way) + 45.0;
                let line = start.at + start.way * along;
                if self.down() {
                    self.aim.steer = self.helm((line - self.place).flat().unit());
                    self.roll();
                } else {
                    let bank = self.toward(line, 60.0).clamp(-0.12, 0.12);
                    self.fly(bank, 2.0, 33.0, 0.5);
                }
            }
            Stage::Air => self.airway(),
            Stage::Rollout => {
                self.phase = Phase::Taxi;
                (self.demand, self.flapped) = (0.0, 1.0);
                if self.bush.is_some() {
                    self.ground_stop();
                } else {
                    // O leme de profundidade atrás trava os flutuadores.
                    self.aim.pitch = 0.08;
                    let way = self.leg.as_ref().map(|leg| leg.run.way);
                    if let Some(way) = way {
                        self.aim.steer = self.helm(way);
                    }
                }
                // Uma procura por passo: se o pedido deste passo já fez uma, continua no próximo.
                let stopped = self.velocity.length() < self.spec.stopped;
                if stopped && self.sought != self.tick + 1 && !planning {
                    // Parou sem ter encontrado sítio: fica aqui e não segue para o destino cancelado.
                    if self.halted && self.leg.is_none() {
                        self.pending = false;
                    }
                    (self.leg, self.takeoff, self.tries) = (None, None, 0);
                    // À sétima paragem na água com a viagem por acabar, não vale a pena voltar a descolar.
                    self.landings += 1;
                    // O avião de rodas tem menos paciência: três aterragens longe do destino chegam.
                    let most = if self.bush.is_some() { 3 } else { 6 };
                    if self.pending && self.landings > most {
                        (self.pending, self.verdict) = (false, Verdict::Crowded);
                    }
                    // Depois de um desvio segue para o destino pedido. Numa paragem vai só até ao sítio do desvio.
                    // Com o depósito vazio amarra, reabastece e segue depois.
                    let going = (self.powered() && self.pending).then(|| {
                        if self.halted {
                            self.plan(self.site, Then::Keep)
                        } else {
                            self.onward()
                        }
                    });
                    // Por acabar, espera parado.
                    if going.flatten() != Some(true) {
                        self.stage = Stage::Moored;
                    }
                }
            }
        }
    }

    /// Parado enquanto planeia, sem largar o que tinha.
    fn hold(&mut self) {
        self.phase = Phase::Taxi;
        (self.demand, self.flapped) = (0.0, 0.0);
        if self.bush.is_some() {
            if self.velocity.flat().length() > 0.3 {
                self.pace_to(0.0);
            } else {
                self.park();
            }
        } else {
            self.aim.pitch = 0.08;
            if self.velocity.length() < 1.5 && self.anchor.is_none() {
                self.anchor = Some(self.place.flat());
            }
        }
    }

    fn taxiing(&mut self) {
        self.phase = Phase::Taxi;
        self.flapped = 0.0;
        let here = (micro(self.place.0), micro(self.place.1));
        let Some(route) = self
            .taxi
            .as_mut()
            .filter(|_| !self.failed && self.fuel > 0.0)
        else {
            self.stage = Stage::Moored;
            return;
        };
        let end = self.takeoff.map_or(self.site, |start| start.at);
        // Dar a volta pede mais de 14 m, que só se aceitam longe da costa e das rochas.
        if sky::open(&self.chart, self.place.flat()) {
            route.stray = 28_000_000;
        } else {
            route.stray = 14_000_000;
        }
        let Some(((x, y), rest)) = route.follow_by(here, 14_000_000) else {
            // Saiu da rota. `Moored` pede outra, e cada saída conta para o limite de tentativas.
            self.tries += 1;
            (self.stage, self.taxi, self.takeoff, self.leg) = (Stage::Moored, None, None, None);
            return;
        };
        let aim = V(x as f64 / 1e6, y as f64 / 1e6, 0.0);
        let left = self.away(aim) + rest as f64 / 1e6;
        let near = if self.takeoff.is_some() { 14.0 } else { 6.0 };
        if self.away(end) < near {
            if self.takeoff.is_some() {
                self.stage = Stage::Align;
            } else {
                (self.stage, self.pending) = (Stage::Moored, false);
            }
            return;
        }
        let way = (aim - self.place).flat().unit();
        self.aim.steer = self.helm(way);
        let facing = self.ahead().flat().unit().dot(way).max(0.0);
        let speed = (0.25 * left).clamp(1.6, self.spec.taxi) * (0.3 + 0.7 * facing);
        self.glide_on(speed);
    }

    /// Segue o percurso no ar, desce na reta final e arredonda sobre a água.
    fn airway(&mut self) {
        let spec = self.spec;
        let height = self.height();
        let touched = self.down() && self.speed() < spec.rotate + 6.0;
        if touched && (self.bush.is_some() || height < 0.3) {
            self.touched_down();
            self.stage = Stage::Rollout;
            return;
        }
        let pace = self.velocity.flat().length();
        let place = self.place;
        let powered = !self.failed && self.fuel > 0.0;
        if self.leg.is_none() && (powered || height > 30.0) {
            self.search();
        }
        let Some(leg) = self.leg.as_mut() else {
            // Sem percurso: vai para o lado mais baixo. Com motor mantém a altura; sem ele, plana.
            self.phase = if powered {
                Phase::Transit
            } else {
                Phase::Final
            };
            let track = self.velocity.flat().unit();
            // O avião de rodas com motor não sai da área: junto ao limite volta para o centro.
            let edge = self.terrain.limit as f64 / 1e6 - 80.0;
            let outside = place.0.abs().max(place.1.abs()) > edge;
            let low = if self.bush.is_some() && powered && outside {
                (V::default() - place).flat().unit()
            } else {
                self.escape(track)
            };
            // Perto da superfície não vira: a volta gasta altura e a ponta da asa toca.
            let turning = if self.bush.is_some() { 12.0 } else { 40.0 };
            let bank = if height > turning {
                self.toward(place + low * 100.0, 100.0).clamp(-0.35, 0.35)
            } else {
                0.0
            };
            // O avião de rodas espera baixo, para caber numa aproximação curta.
            let (low, high) = if self.bush.is_some() {
                (45.0, 60.0)
            } else {
                (80.0, f64::MAX)
            };
            // O avião de rodas arredonda onde for, para tocar devagar.
            let flaring = self.bush.is_some() && !powered && height < spec.flare;
            let climb = if flaring {
                -(spec.sink.0 + spec.sink.1 * height.max(0.0))
            } else if !powered {
                -(0.6 + 0.28 * height.max(0.0)).min(1.0)
            } else if height < low {
                2.0
            } else if height > high {
                -2.0
            } else {
                0.0
            };
            let (speed, flaps) = if flaring {
                (spec.approach - 3.0, 1.0)
            } else {
                (spec.approach + 2.0, 0.2)
            };
            return self.fly(bank, climb, speed, flaps);
        };
        leg.progress(place);
        let left = leg.left();
        let (aim, _) = leg.at(spec.reach.max(1.5 * pace));
        let (_, now) = leg.at(4.0);
        let (_, soon) = leg.at(34.0);
        let last = leg.last();
        let over = place.2 - spec.centre;
        let beyond = leg.beyond();
        // Antes do fim do declive, curvas e retas à velocidade que as curvas permitem.
        let quick = leg.straight(350.0) && left > 500.0;
        // Sobre terra conta a altura sobre a faixa, que não está à cota zero. Passado o fim do
        // declive já há chão verificado por baixo, e conta a altura sobre ele.
        let height = if last && self.bush.is_some() && beyond <= 0.0 {
            over - leg.floor()
        } else {
            height
        };
        let bank = self.toward(aim, spec.reach.max(1.5 * pace));
        // Junto ao chão a volta inclina pouco, para a ponta da asa não tocar.
        let bank = if self.bush.is_some() {
            let most = 0.12 + 0.09 * self.height();
            bank.clamp(-most, most)
        } else {
            bank
        };
        if last {
            self.phase = Phase::Final;
            if powered && self.overshot(beyond, height) {
                return;
            }
            if height < spec.flare {
                // Arredonda: a descida acaba quase a zero e o motor ao ralenti.
                let sink = -(spec.sink.0 + spec.sink.1 * height.max(0.0));
                self.fly(bank.clamp(-0.12, 0.12), sink, spec.approach - 3.0, 1.0);
                self.demand = self.demand.min(spec.idle);
                return;
            }
        } else {
            self.phase = if left > 900.0 && over < now - 12.0 {
                Phase::Ascent
            } else {
                Phase::Transit
            };
        }
        let track = self.velocity.flat().unit();
        let slope = (soon - now) / 30.0;
        let mut climb = (slope * pace + 0.35 * (now - over)).clamp(-4.5, 5.0);
        // O avião de rodas abre nas voltas e sai do percurso: fora da reta final olha também para o
        // chão que tem pela frente, não só para o que foi medido por baixo da linha.
        let mut rising = self.bush.is_some() && (now - over > 5.0 || soon - now > 1.0);
        if self.bush.is_some() && powered && !last && left > 100.0 {
            let over = place.2 - spec.centre;
            for k in 1..=6 {
                let t = f64::from(k);
                let top = sky::ridge(&self.terrain, place + self.velocity.flat() * t, track, 10.0);
                let short = top + 12.0 - over;
                if short > 0.0 {
                    rising = true;
                    climb = climb.max((short / t).min(5.0));
                }
            }
        }
        // Trava antes da reta final: na curva de entrada já vai à velocidade de aproximação.
        let slowing = self.bush.is_some() && left < 250.0;
        let speed = if last || slowing {
            spec.approach
        } else if quick && !rising {
            spec.cruise
        } else {
            spec.pattern
        };
        let mut flaps = if last || slowing { 1.0 } else { 0.35 };
        if !powered && self.bush.is_some() {
            // O avião de rodas segue a linha planeada, que é curta: os flapes gastam o que sobra.
            // Perto do fim travam o ar de qualquer modo, para não passar a faixa a flutuar.
            let hasty = last && pace > spec.approach + 3.0 && over - now > -2.0;
            flaps = if over - now > 2.0 || hasty || last && left < 60.0 {
                1.0
            } else {
                0.2
            };
            // Depressa demais, mergulha menos para a gastar: sem isto chegava à faixa a 28 m/s.
            let dive = -0.14 + 0.012 * (pace - spec.approach - 2.0);
            climb = climb.min(-0.5).max(pace * dive.min(-0.01));
        } else if !powered {
            // A planar, gasta com os flapes só a altura que sobra: antes da reta final, a que passa da
            // linha verificada contra o relevo.
            // Na reta final aponta um pouco antes, porque sem motor também chega mais depressa.
            let spare = if last {
                height - (left - spec.short) / spec.soar
            } else {
                over - now
            };
            let hasty = last && pace > spec.approach + 1.5 && spare > -2.0;
            flaps = if spare > 12.0 || hasty { 1.0 } else { 0.2 };
            climb = if spare > 12.0 {
                -6.5
            } else if spare > 4.0 {
                -4.5
            } else if last {
                -left.min(1.0)
            } else {
                climb.min(-1.0)
            };
        }
        self.fly(bank, climb, speed, flaps);
    }

    fn substep(&mut self) {
        self.time += DT;
        let spec = self.spec;
        self.throttle += (self.demand.min(1.0) - self.throttle) * (DT / 0.35);
        if self.demand == 0.0 && self.throttle < 0.005 {
            self.throttle = 0.0;
        }
        // Com as rodas no chão os flapes recolhem depressa, para o peso passar aos travões.
        let flapping = if self.bush.is_some() && self.down() {
            1.5
        } else {
            0.4
        };
        self.flaps += (self.flapped - self.flaps).clamp(-flapping * DT, flapping * DT);
        let burn = (0.15 + self.throttle) / spec.endurance;
        if self.throttle > 0.0 {
            self.fuel = (self.fuel - burn * DT).max(0.0);
        }
        let ahead = self.ahead();
        let up = self.attitude.turn(V(0.0, 0.0, 1.0));
        let right = self.attitude.turn(V(1.0, 0.0, 0.0));
        let flow = self.velocity - self.wind;
        let pace = flow.length();
        let press = 0.5 * self.air * pace * pace;
        let mut force =
            V(0.0, 0.0, -spec.mass * self.gravity) + ahead * (self.pull() * self.throttle);
        let mut attack = 0.0;
        let mut slip = 0.0;
        if pace > 1.0 {
            let (along, down) = (flow.dot(ahead), -flow.dot(up));
            // Ângulo pequeno: a tangente chega, limitada quando o avião cai de lado.
            attack = (down / along.max(4.0)).clamp(-0.8, 0.8) + spec.incidence;
            slip = flow.dot(right) / pace;
            let (lift, drag) = self.polar(attack);
            let wind = flow * (1.0 / pace);
            let rise = right.cross(wind).unit();
            force = force + rise * (lift * press * spec.wing) - wind * (drag * press * spec.wing);
            force = force - right * (0.7 * slip * press * spec.wing);
        }
        let (push, twist) = if self.bush.is_some() {
            self.gear()
        } else {
            self.floats(ahead)
        };
        force = force + push;
        let torque = self.attitude.back(twist);
        let gyration = spec.gyration;
        let inertia = V(
            spec.mass * gyration.0 * gyration.0,
            spec.mass * gyration.1 * gyration.1,
            spec.mass * gyration.2 * gyration.2,
        );
        let mut gain = V(
            torque.0 / inertia.0,
            torque.1 / inertia.1,
            torque.2 / inertia.2,
        );
        // Lemes: pedem rotação do corpo, tanto mais depressa quanto mais ar passa por eles.
        let grip = (press / spec.bite).clamp(0.0, 1.3);
        let pitch = ahead.2;
        let bank = -right.2;
        let level = (1.0 - ahead.2 * ahead.2).sqrt().max(0.2);
        let lean = (bank / level).clamp(-0.98, 0.98);
        let tangent = lean / (1.0 - lean * lean).sqrt();
        let whirl = self.gravity * tangent.clamp(-1.2, 1.2) / pace.max(spec.turn_floor);
        let (roll, nose) = match self.aim.rates {
            Some((roll, nose)) => {
                // Em manual o avião tende sozinho para o ângulo de voo nivelado.
                let trim = 0.9 * (spec.trim + 0.04 * self.flaps - attack);
                (roll, nose + trim)
            }
            None => (
                (2.2 * (self.aim.bank - tangent)).clamp(-0.9, 0.9),
                (2.4 * (self.aim.pitch - pitch)).clamp(-0.45, 0.45),
            ),
        };
        // Em perda o nariz cai, por muito que se puxe.
        let nose = nose - 4.0 * (attack - spec.stall).max(0.0);
        let turning = self.attitude.back(V(0.0, 0.0, -whirl));
        let wanted = turning + V(nose, roll, -1.6 * slip);
        self.shown = (roll / 0.9, nose / 0.45);
        let gap = wanted - self.spin;
        gain = gain
            + if self.bush.is_some() && self.down() {
                self.ground_rudders(wanted, press)
            } else {
                V(gap.0 * 5.0, gap.1 * 5.0, gap.2 * 3.0) * grip
            };
        let momentum = V(
            self.spin.0 * inertia.0,
            self.spin.1 * inertia.1,
            self.spin.2 * inertia.2,
        );
        let gyre = self.spin.cross(momentum);
        gain = gain - V(gyre.0 / inertia.0, gyre.1 / inertia.1, gyre.2 / inertia.2);
        self.spin = self.spin + gain * DT;
        self.velocity = self.velocity + force * (DT / spec.mass);
        self.place = self.place + self.velocity * DT;
        self.attitude = self.attitude.spin(self.spin, DT);
    }

    /// Impulsão, resistência e governo dos flutuadores no referencial do mundo.
    fn floats(&mut self, ahead: V) -> (V, V) {
        let mass = self.spec.mass;
        let share = mass / 4.0;
        let spring = share * self.gravity / SAG;
        let damper = 2.0 * 0.45 * (spring * share).sqrt();
        let (mut force, mut torque) = (V::default(), V::default());
        let mut carried = 0.0;
        let bow = ahead.flat().unit();
        let side = V(bow.1, -bow.0, 0.0);
        for index in 0..4 {
            let x = if index % 2 == 0 { -FLOAT.0 } else { FLOAT.0 };
            let y = if index < 2 { FLOAT.1 } else { -FLOAT.1 };
            let arm = V(x, y, -self.spec.centre - SAG);
            let at = self.place + self.attitude.turn(arm);
            let land = dry(&self.terrain, at);
            let top = level(&self.terrain, at)
                + if land {
                    0.0
                } else {
                    swell(&self.chart, self.wind, self.time, at)
                };
            let depth = top - at.2;
            if depth <= 0.0 {
                self.stroke[index] = 0.0;
                continue;
            }
            let speed = self.velocity + self.attitude.turn(self.spin.cross(arm));
            if self.airborne {
                self.airborne = false;
                self.touch = [-self.velocity.2, self.velocity.flat().length()];
            }
            self.struck = self.struck.max(-speed.2);
            self.stroke[index] = depth;
            let load =
                (spring * depth.min(1.1) - damper * speed.2).clamp(0.0, 5.0 * share * self.gravity);
            let along = speed.dot(bow);
            // Bossa a cerca de 8 m/s; depois os flutuadores planam sobre o degrau.
            let quick = along.abs() / 8.0;
            let back = if self.throttle < 0.1 && self.aim.pitch > 0.06 {
                0.08
            } else {
                0.0
            };
            let hump = 0.17 * quick / (0.55 + 0.45 * quick * quick * quick.min(1.6));
            let wave = if land {
                0.6
            } else {
                hump + back * quick.min(1.0)
            };
            let drag = bow * (-wave * load * (along * 4.0).clamp(-1.0, 1.0));
            let cross = side * (-speed.dot(side) * share * 1.4).clamp(-0.5 * load, 0.5 * load);
            let push = V(0.0, 0.0, load) + drag + cross;
            force = force + push;
            torque = torque + (at - self.place).cross(V(0.0, 0.0, load));
            carried += 0.25;
        }
        if carried > 0.0 {
            let rate = self.attitude.turn(self.spin).2;
            let firm = mass * self.spec.gyration.2 * self.spec.gyration.2 * carried;
            // Lemes de água e jato do hélice; a grande velocidade são os flutuadores que mandam.
            let moving = (self.velocity.flat().length() / 1.2).min(1.0);
            let steer = -self.aim.steer * moving;
            torque = torque + V(0.0, 0.0, (steer - rate) * 2.5 * firm);
            if let Some(anchor) = self.anchor {
                let pull = (anchor - self.place).flat() * 0.25 - self.velocity.flat() * 0.9;
                force = force + pull.within(1.2) * mass;
            }
        }
        (force, torque)
    }

    fn judge(&mut self) {
        if matches!(self.phase, Phase::Tipped | Phase::Lost) {
            return;
        }
        if self.bush.is_some() {
            return self.judge_ground();
        }
        if !self.down() && self.height() > 1.5 {
            if !self.airborne {
                (self.touch, self.struck) = ([0.0; 2], 0.0);
            }
            self.airborne = true;
        }
        let up = self.attitude.turn(V(0.0, 0.0, 1.0)).2;
        let pace = self.velocity.length();
        // Nariz e pontas das asas.
        let struts = [V(0.0, 3.2, 0.2), V(-7.2, 0.4, 1.1), V(7.2, 0.4, 1.1)];
        let scraped = struts.into_iter().any(|arm| {
            let at = self.place + self.attitude.turn(arm);
            at.2 < level(&self.terrain, at)
        });
        let aground = self.down() && {
            let at = self.place + self.ahead() * FLOAT.1;
            dry(&self.terrain, at) || dry(&self.terrain, self.place)
        };
        if self.struck > 4.0 || (scraped && pace > 4.0) || (aground && pace > 5.0) {
            (self.phase, self.cause) = (Phase::Lost, Cause::Hard);
        } else if up < 0.5 && self.down() {
            (self.phase, self.cause) = (Phase::Tipped, Cause::Hard);
        } else {
            self.struck = if self.airborne { 0.0 } else { self.struck };
        }
        let still = pace < 0.4 && self.down();
        self.calm = if still { self.calm + 1 } else { 0 };
        if self.calm > 20 && self.throttle < 0.05 {
            // Reabastece parado.
            self.fuel = (self.fuel + 0.05 * TICK).min(1.0);
        }
    }

    pub fn frame(&self) -> Frame {
        let mut frame = self.base_frame();
        if self.bush.is_some() {
            self.wheel_frame(&mut frame);
        }
        frame
    }

    fn base_frame(&self) -> Frame {
        let milli = |v: f64| (v * 1e3).round() as i64;
        let row = |v: V, k: f64| [v.0, v.1, v.2].map(|c| (c * k).round() as i64);
        let Q(w, V(x, y, z)) = self.attitude;
        Frame {
            tick: self.tick,
            place: row(self.place, 1e3),
            attitude: [w, x, y, z].map(|c| (c * 1e6).round() as i64),
            velocity: row(self.velocity, 1e3),
            spin: row(self.spin, 1e3),
            throttle: milli(self.throttle),
            gimbal: [
                milli(self.shown.0.clamp(-1.0, 1.0)),
                milli(self.shown.1.clamp(-1.0, 1.0)),
            ],
            fuel: milli(self.fuel),
            legs: 1000,
            stroke: self.stroke.map(|s| milli(s.min(DEEPEST))),
            feet: self
                .stroke
                .map(|s| if s > 0.0 { Foot::Ground } else { Foot::Air }),
            height: milli(self.height()),
            mode: self.mode,
            phase: self.phase,
            cause: self.cause,
            goal: self.goal,
            site: [milli(self.site.0), milli(self.site.1)],
            slope: 0,
            margin: -1,
            touch: self.touch.map(milli),
            failure: self.failed,
            wind: [milli(self.wind.0), milli(self.wind.1)],
            verdict: self.verdict,
            pending: self.pending
                || self
                    .job
                    .as_ref()
                    .is_some_and(|job| matches!(job.then, Then::Request { .. })),
            need: 0,
            tilt: milli(self.flaps),
            detour: None,
            halted: self.halted,
            peak: [0; 4],
            lean: 0,
            struck: milli(self.struck.max(0.0)),
            planning: self
                .job
                .as_ref()
                .is_some_and(|job| matches!(job.then, Then::Request { .. })),
        }
    }
}

pub(super) fn length(route: &super::route::Route) -> f64 {
    route
        .points
        .windows(2)
        .map(|pair| {
            let (a, b) = (pair[0], pair[1]);
            V((b.0 - a.0) as f64 / 1e6, (b.1 - a.1) as f64 / 1e6, 0.0).length()
        })
        .sum()
}

/// Atitude nivelada com a proa em `way`.
pub(super) fn facing(way: V) -> Q {
    let right = V(way.1, -way.0, 0.0);
    Q::axes(right, way, V(0.0, 0.0, 1.0))
}
