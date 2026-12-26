//! Cegonha: avião de dois lugares, asa alta, roda de cauda e pneus grandes. Partilha com o Pelicano o
//! voo, o pedido de destino, a avaria e o percurso; aqui ficam as três rodas com mola, travões e
//! direção, a condução no chão e a escolha das faixas. Coeficientes plausíveis, não calibrados.
use super::super::fixed::PPM;
use super::super::flight::{Cause, Command, Foot, Frame, Phase, Scenario, Verdict};
use super::super::route::mesh::{Mesh, Search};
use super::super::route::{self, Route};
use super::super::session::Mode;
use super::super::sky::{self, Run, compass};
use super::super::terrain::Terrain;
use super::super::vector::V;
use super::super::wheels::micro;
use super::job::{Job, Later};
use super::strip::{self, Ground, Start};
use super::{DT, Scene, Seaplane, Spec, Stage, TICK, facing, length, level};
use super::{LOOK, PAIR};
use std::sync::Arc;

/// Rodas em relação ao centro de massa (direita, frente, cima) e raio: duas principais e a de cauda.
const WHEELS: [(V, f64); 3] = [
    (V(-1.05, 0.35, -0.87), 0.38),
    (V(1.05, 0.35, -0.87), 0.38),
    (V(0.0, -4.25, -0.16), 0.12),
];
/// Parte do peso em cada roda em repouso.
const SHARE: [f64; 3] = [0.444, 0.444, 0.112];
/// Compressão em repouso, igual nas três para a atitude ser a do modelo, e curso.
const SAG: f64 = 0.07;
const TRAVEL: f64 = 0.20;
/// Tangente de metade da atitude de repouso, 11,98 graus, e o seno dessa atitude.
const REST: f64 = 0.104_93;
const NOSE: f64 = 0.2076;
/// Altura do centro de massa sobre o solo em repouso.
const STANCE: f64 = 1.09;
/// Deflexão máxima da roda de cauda, como tangente.
const LOCK: f64 = 0.65;
/// Travagem média desde o arredondar até parar, em frações da gravidade, medida nas aterragens.
const BRAKING: f64 = 0.15;
/// Pontos que não podem bater: hélice, pontas das asas e topo da deriva.
const PROP: V = V(0.0, 2.19, -0.89);
const STRUTS: [V; 4] = [
    PROP,
    V(-5.4, 0.0, 0.87),
    V(5.4, 0.0, 0.87),
    V(0.0, -4.2, 1.45),
];

const CEGONHA: Spec = Spec {
    mass: 620.0,
    wing: 16.7,
    pull: 2000.0,
    pitch_speed: 65.0,
    centre: 1.16,
    gyration: V(1.4, 1.7, 2.1),
    incidence: 0.03,
    stall: 0.33,
    slope: 4.9,
    lift: 0.35,
    flap_lift: 0.85,
    cruise: 38.0,
    pattern: 24.0,
    approach: 19.0,
    rotate: 17.0,
    taxi: 5.0,
    stopped: 0.6,
    endurance: 1800.0,
    ceiling: 600.0,
    bite: 200.0,
    floor: 10.0,
    turn_floor: 12.0,
    trim: 0.06,
    flare: 4.0,
    sink: (0.30, 0.25),
    idle: 0.10,
    reach: 35.0,
    short: 30.0,
    soar: 8.0,
    boost: 8.0,
    flapping: 26.0,
};

/// A mesma máquina noutro ar e noutra gravidade: as forças do ar acompanham o peso com as
/// velocidades multiplicadas por `k`, e o impulso acompanha a gravidade.
fn local(air: f64, gravity: f64) -> Spec {
    let weight = gravity / 9.81;
    let k = (weight * 1.225 / air).sqrt();
    let mut spec = CEGONHA;
    spec.pull *= weight * 1.225 / air;
    spec.bite *= weight;
    spec.taxi *= weight.sqrt();
    spec.sink = (spec.sink.0 * k, spec.sink.1 * k);
    for speed in [
        &mut spec.pitch_speed,
        &mut spec.cruise,
        &mut spec.pattern,
        &mut spec.approach,
        &mut spec.rotate,
        &mut spec.floor,
        &mut spec.turn_floor,
        &mut spec.boost,
        &mut spec.flapping,
    ] {
        *speed *= k;
    }
    spec
}

#[derive(Clone, Copy, Default)]
struct Wheel {
    /// Deformação do pneu parado, ao longo e de lado.
    bent: (f64, f64),
    stroke: f64,
    grounded: bool,
    sliding: bool,
}

pub struct Bush {
    ground: Ground,
    /// Rotas no chão, fora das células sem folga para as rodas ou para as asas.
    roads: Arc<Mesh>,
    wheels: [Wheel; 3],
    /// Uma roda ou a hélice bateu numa pedra neste passo.
    snagged: bool,
    /// Na costa a chegada normal vem do largo, de onde sem motor só há mar.
    coast: bool,
    /// Na chegada, a faixa que se alcança sem motor.
    pub(super) refuge: Option<V>,
    /// Faixas em que passou sem tocar neste pedido: não se voltam a escolher.
    missed: Vec<Run>,
    /// No chão: o menor caminho que já faltou, passos sem o encurtar e vezes que encravou.
    stall: (f64, u32, u32),
}

impl Bush {
    /// Um pedido novo começa sem faixas excluídas nem encravamentos.
    pub(super) fn forget(&mut self) {
        self.missed.clear();
        self.refuge = None;
        self.stall = (f64::MAX, 0, 0);
    }

    /// Deixa de fora as faixas em que passou sem tocar, salvo se não sobrar nenhuma.
    fn skip_missed(&self, arrivals: &mut Vec<strip::Arrival>) {
        if arrivals.iter().any(|arrival| !self.missed(arrival.run)) {
            arrivals.retain(|arrival| !self.missed(arrival.run));
        }
    }

    fn missed(&self, run: Run) -> bool {
        self.missed
            .iter()
            .any(|old| (old.at - run.at).length() < 40.0 && old.way.dot(run.way) > 0.9)
    }
}

impl Bush {
    pub(super) fn spot(&self, terrain: &Terrain, goal: V) -> Result<V, Verdict> {
        self.ground.spot(terrain, goal)
    }
}

/// Inclinação do chão sob um ponto.
fn normal(terrain: &Terrain, at: V) -> V {
    let step = 0.5;
    let east = level(terrain, at + V(step, 0.0, 0.0)) - level(terrain, at - V(step, 0.0, 0.0));
    let north = level(terrain, at + V(0.0, step, 0.0)) - level(terrain, at - V(0.0, step, 0.0));
    V(-east, -north, 2.0 * step).unit()
}

/// Água por baixo de `at`.
fn water(terrain: &Terrain, at: V) -> bool {
    terrain.shore(micro(at.0), micro(at.1)) < 0
}

impl Seaplane {
    pub(super) fn open_bush(
        data: &'static [u8],
        terrain: Terrain,
        scene: Scene,
        scenario: Scenario,
    ) -> Result<Self, &'static str> {
        const NO_GROUND: &str = "No smooth strip long enough to take off.";
        if scenario == Scenario::Encosta {
            return Err("A bush plane needs level ground, not a slope landing.");
        }
        // A cena da costa desenha o mar à cota zero, mas o cabeçalho não o diz: sem isto o fundo
        // contava como chão para rolar e pousar.
        let sunk = scene.name == "costa";
        let terrain = if sunk { terrain.flooded() } else { terrain };
        let ground = Ground::survey(&terrain);
        let breeze = V(scene.wind_mm_s[0] / 1e3, scene.wind_mm_s[1] / 1e3, 0.0);
        let start = V(
            terrain.start.0 as f64 / 1e6,
            terrain.start.1 as f64 / 1e6,
            0.0,
        );
        // Fica junto à partida do mundo, onde houver de onde descolar e por onde rolar até lá.
        let mut chart = Terrain::load(data)?;
        if sunk {
            chart = chart.flooded();
        }
        for stone in &mut chart.stones {
            stone.radius += 1_600_000;
        }
        let barred = route::barred(&chart, |(x, y)| {
            !ground.wide(V(x as f64 / 1e6, y as f64 / 1e6, 0.0))
        });
        let roads = Mesh::shared((data.as_ptr() as usize, true), &chart, &barred);
        let micros = |v: V| (micro(v.0), micro(v.1));
        let reaches = |at: V| {
            ground
                .departures(&terrain, at, V::default())
                .iter()
                .find(|run| {
                    let mut search = Search::new(&roads, micros(at), micros(run.at), true);
                    let found = search.work(&roads, &mut u32::MAX.clone());
                    found.is_some_and(|route| route.complete)
                })
                .copied()
        };
        let (park, strip) = (0..=60)
            .flat_map(|ring| {
                (0..if ring == 0 { 1 } else { 12 })
                    .map(move |k| start + compass(k, 12) * (f64::from(ring) * 10.0))
            })
            .filter(|at| ground.room(*at))
            .take(40)
            .find_map(|at| reaches(at).map(|run| (at, run)))
            .ok_or(NO_GROUND)?;
        let air = scene.air_g_m3 / 1e3;
        let spec = local(air, terrain.gravity as f64 / 1e6);
        let mut plane = Self::idle(spec, terrain, chart, air, breeze);
        plane.bush = Some(Box::new(Bush {
            ground,
            roads,
            wheels: [Wheel::default(); 3],
            snagged: false,
            coast: sunk,
            refuge: None,
            missed: Vec::new(),
            stall: (f64::MAX, 0, 0),
        }));
        let way = strip.way;
        plane.place = park + V(0.0, 0.0, level(&plane.terrain, park) + STANCE);
        plane.attitude = facing(way).spin(V(2.0 * REST, 0.0, 0.0), 1.0);
        plane.site = park;
        plane.goal = [(park.0 * 1e3) as i32, (park.1 * 1e3) as i32];
        // Ao abrir planeia-se tudo de uma vez.
        plane.budget = u32::MAX;
        // Assenta nos amortecedores antes do primeiro passo.
        plane.aim.brake = 1.0;
        for _ in 0..800 {
            plane.substep();
        }
        (plane.velocity, plane.spin, plane.time) = (V::default(), V::default(), 0.0);
        (plane.struck, plane.touch, plane.fuel) = (0.0, [0.0; 2], 1.0);
        match scenario {
            Scenario::Salto => plane.first_hop(park),
            Scenario::Descida => plane.arrive(park),
            _ => {}
        }
        (plane.sought, plane.found) = (0, 0);
        (plane.budget, plane.spent) = (super::BUDGET, 0);
        Ok(plane)
    }

    /// Um primeiro destino a que se vai a voar, para o salto.
    fn first_hop(&mut self, park: V) {
        let edge = self.terrain.limit as f64 / 1e6;
        for share in [0.6, 0.45, 0.75, 0.3, 0.9, 0.15] {
            for k in 0..16 {
                let at = compass(k, 16) * (edge * share);
                let Ok(site) = self.berth(at) else {
                    continue;
                };
                if (site - park).length() < 150.0 {
                    // Mais perto do que isto rola-se.
                    continue;
                }
                self.goal = [(site.0 * 1e3) as i32, (site.1 * 1e3) as i32];
                self.request();
                if self.pending && self.takeoff.is_some() {
                    return;
                }
                (self.pending, self.tries) = (false, 0);
                (self.leg, self.taxi, self.takeoff) = (None, None, None);
                self.stage = Stage::Moored;
            }
        }
        self.goal = [(park.0 * 1e3) as i32, (park.1 * 1e3) as i32];
        (self.verdict, self.site) = (Verdict::None, park);
    }

    /// Começa no ar, do lado da área de onde há percurso até junto à partida.
    fn arrive(&mut self, park: V) {
        // O cenário sem motor avaria logo à partida. Na costa começa alinhado com uma faixa que dali
        // se alcança a planar, junto ao estacionamento ou a pouca distância dele.
        let coast = self.bush.as_ref().is_some_and(|bush| bush.coast);
        let sites = std::iter::once(park).chain((0..8).map(|i| park + compass(i, 8) * 120.0));
        for site in sites.filter(|_| coast) {
            let Some(bush) = &self.bush else {
                return;
            };
            let arrivals = bush
                .ground
                .landings(&self.terrain, site, V::default(), None);
            for arrival in arrivals.into_iter().take(4) {
                for back in [20.0, 80.0, 150.0] {
                    let (run, base) = (arrival.run, arrival.base);
                    let from = run.at - run.way * (strip::FINAL + back);
                    // A altura com que a planagem chega à faixa com uma folga pequena.
                    let height =
                        base + (strip::FINAL - self.spec.short + back) / self.spec.soar + 3.0;
                    if level(&self.terrain, from) > height - 8.0 {
                        continue;
                    }
                    self.enter(from, height + self.spec.centre, run.way);
                    if !self.gliding_reaches(site) {
                        continue;
                    }
                    self.request();
                    if self.leg.is_some() {
                        if let Some(bush) = &mut self.bush {
                            bush.refuge = Some(site);
                        }
                        return;
                    }
                }
            }
        }
        let edge = self.terrain.limit as f64 / 1e6;
        for height in [80.0, 120.0] {
            for k in 0..8 {
                let from = compass((k + 4) % 8, 8) * (edge - 30.0);
                let toward = (park - from).flat().unit();
                // Acima de tudo o que está nos primeiros 300 m.
                let top = (0..=30)
                    .map(|i| level(&self.terrain, from + toward * (f64::from(i) * 10.0)))
                    .fold(f64::MIN, f64::max);
                self.enter(from, top + height, toward);
                self.request();
                if self.leg.is_some() {
                    return;
                }
            }
        }
    }

    /// No ar em `from`, à cota `height` e a voar para `way`.
    fn enter(&mut self, from: V, height: f64, way: V) {
        self.place = V(from.0, from.1, height);
        self.velocity = way * self.spec.pattern;
        self.attitude = facing(way);
        (self.throttle, self.demand, self.flaps) = (0.4, 0.4, 0.35);
        (self.airborne, self.calm) = (true, 0);
        (self.stage, self.phase) = (Stage::Air, Phase::Transit);
        if let Some(bush) = &mut self.bush {
            bush.wheels = [Wheel::default(); 3];
        }
        self.stroke = [0.0; 4];
        self.tries = 0;
    }

    /// Há, deste ponto e sem motor, um percurso até uma faixa junto a `site`.
    fn gliding_reaches(&self, site: V) -> bool {
        let Some(bush) = &self.bush else {
            return false;
        };
        let here = self.place.flat();
        let height = self.place.2 - self.spec.centre;
        let glide = (self.spec.short, self.spec.soar);
        let reach = (here, height, glide.0, glide.1);
        let arrivals = bush
            .ground
            .landings(&self.terrain, site, self.wind, Some(reach));
        let start = Start {
            parked: false,
            poses: &[Run {
                at: here,
                way: self.velocity.flat().unit(),
            }],
            height,
            glide: Some(glide),
        };
        strip::join(&self.terrain, &start, &arrivals).is_some()
    }

    /// Rota no chão, sobre o terreno com as pedras engordadas. Com `only_reach`, só diz se a há.
    fn road(&self, job: &mut Job, from: V, to: V, only_reach: bool) -> Result<Route, Later> {
        let micros = |v: V| (micro(v.0), micro(v.1));
        match &self.bush {
            Some(bush) => job.route(&bush.roads, micros(from), micros(to), only_reach),
            None => Ok(Route::default()),
        }
    }

    /// Percurso no ar até `site`, a partir de onde está. Falso, e nada muda, se não o houver.
    pub(super) fn fly_land(&mut self, site: V) -> bool {
        let Some(bush) = &self.bush else {
            return false;
        };
        let here = self.place.flat();
        let way = self.velocity.flat().unit();
        self.sought = self.tick + 1;
        let powered = self.powered();
        let height = self.place.2 - self.spec.centre;
        let glide = (!powered).then_some((self.spec.short, self.spec.soar));
        let reach = glide.map(|(short, soar)| (here, height, short, soar));
        let mut arrivals = bush.ground.landings(&self.terrain, site, self.wind, reach);
        bush.skip_missed(&mut arrivals);
        let start = Start {
            parked: false,
            poses: &[Run { at: here, way }],
            height,
            glide,
        };
        let Some((_, leg)) = strip::join(&self.terrain, &start, &arrivals) else {
            return false;
        };
        (self.leg, self.taxi) = (Some(leg), None);
        (self.found, self.tries) = (self.tick + 1, 0);
        if self.stage != Stage::Roll {
            (self.stage, self.takeoff) = (Stage::Air, None);
        }
        true
    }

    /// Percurso do chão até `site`: a rolar, ou a descolar e pousar.
    pub(super) fn plan_land(&mut self, job: &mut Job) -> Result<bool, Later> {
        let Some(bush) = &self.bush else {
            return Ok(false);
        };
        let (site, here, wind) = (job.site, job.here, job.wind);
        let away = (site - here).flat().length();
        if away < 6.0 {
            (self.leg, self.taxi, self.takeoff) = (None, None, None);
            (self.stage, self.pending) = (Stage::Moored, false);
            return Ok(true);
        }
        // Perto, rola. Depois de uma aterragem, que pode acabar a mais de 200 m, rola sempre que dê.
        let roll = |route: &Route, most: f64| route.complete && length(route) < most;
        let (near, long) = if job.landings == 0 {
            (150.0, 220.0)
        } else {
            (270.0, 420.0)
        };
        if away < near {
            let route = self.road(job, here, site, false)?;
            if roll(&route, long) {
                (self.taxi, self.leg, self.takeoff) = (Some(route), None, None);
                self.stage = Stage::Taxi;
                return Ok(true);
            }
        }
        let ring = job.tries.div_ceil(8) as f64;
        let base = here + compass((job.tries % 8) as i64, 8) * (ring * 80.0);
        let mut starts = job.once(LOOK, || bush.ground.departures(&self.terrain, base, wind))?;
        let mut arrivals = job.once(LOOK, || {
            bush.ground.landings(&self.terrain, site, wind, None)
        })?;
        bush.skip_missed(&mut arrivals);
        for _ in 0..5 {
            let units = PAIR * (starts.len() * arrivals.len()) as u32;
            let joined = job.once(units, || {
                let start = Start {
                    parked: true,
                    poses: &starts,
                    height: 0.0,
                    glide: None,
                };
                strip::join(&self.terrain, &start, &arrivals)
            })?;
            let Some((from, leg)) = joined else {
                break;
            };
            let out = self.road(job, here, from.at, false)?;
            if !out.complete {
                starts.retain(|run| run.at != from.at);
                continue;
            }
            let end = leg.run.at + leg.run.way * strip::STOPPED;
            if !self.road(job, end, site, true)?.complete {
                arrivals.retain(|arrival| arrival.run.at != leg.run.at);
                continue;
            }
            (self.taxi, self.takeoff, self.leg) = (Some(out), Some(from), Some(leg));
            self.stage = Stage::Taxi;
            return Ok(true);
        }
        // Sem faixa que sirva, ainda pode lá chegar a rolar. Em linha reta já mais longe do que o
        // permitido, não.
        if away < 610.0 {
            let route = self.road(job, here, site, false)?;
            if roll(&route, 600.0) {
                (self.taxi, self.leg, self.takeoff) = (Some(route), None, None);
                self.stage = Stage::Taxi;
                return Ok(true);
            }
        }
        Ok(false)
    }

    /// Sem percurso, para que lado segue.
    pub(super) fn escape(&self, track: V) -> V {
        match &self.bush {
            Some(bush) => {
                let height = self.height().max(0.0);
                bush.ground
                    .escape(&self.terrain, self.place.flat(), track, height)
            }
            None => sky::lowest(&self.terrain, self.place.flat(), track),
        }
    }

    /// Altura a partir da qual a corrida de descolagem acabou.
    pub(super) fn climbed(&self) -> f64 {
        if self.bush.is_some() { 3.0 } else { 5.0 }
    }

    /// Passou a faixa sem tocar, ou já não consegue parar nela: borrega e volta a fazer o percurso.
    pub(super) fn overshot(&mut self, beyond: f64, height: f64) -> bool {
        if self.bush.is_none() || height < 1.5 || beyond < 60.0 && !self.runs_out(height) {
            return false;
        }
        let run = self.leg.take().map(|leg| leg.run);
        if let (Some(bush), Some(run)) = (&mut self.bush, run) {
            bush.missed.push(run);
            // À quarta vez desiste do destino e diz porquê, em vez de andar às voltas.
            if bush.missed.len() == 4 && self.pending {
                (self.pending, self.verdict) = (false, Verdict::Crowded);
            }
        }
        let good = if self.pending && !self.halted {
            self.onward()
        } else {
            Some(self.fly_land(self.site))
        };
        if good == Some(true) {
            return true;
        }
        self.fly(0.0, 2.0, self.spec.approach + 2.0, 0.35);
        true
    }

    /// Onde acabou por pousar volta a servir, mesmo que tenha passado por lá antes sem tocar.
    pub(super) fn touched_down(&mut self) {
        if let (Some(bush), Some(run)) = (&mut self.bush, self.leg.as_ref().map(|leg| leg.run)) {
            bush.missed
                .retain(|old| (old.at - run.at).length() >= 40.0 || old.way.dot(run.way) <= 0.9);
        }
    }

    /// A arredondar tão tarde ou tão depressa que só parava em chão que não serve. Volta atrás uma
    /// vez por faixa, porque a segunda aproximação igual não melhora, e nunca é por isto que
    /// chega à quarta faixa falhada e desiste.
    fn runs_out(&self, height: f64) -> bool {
        let (Some(bush), Some(leg)) = (&self.bush, &self.leg) else {
            return false;
        };
        if height >= self.spec.flare || bush.missed.len() >= 3 || bush.missed(leg.run) {
            return false;
        }
        let along = (self.place - leg.run.at).flat().dot(leg.run.way);
        let pace = self.velocity.flat().length();
        let stop = along + pace * pace / (2.0 * BRAKING * self.gravity);
        !bush.ground.holds(leg.run, stop)
    }

    /// Parado: travões postos e o manche atrás, para a cauda não levantar.
    pub(super) fn park(&mut self) {
        (self.aim.brake, self.aim.pitch) = (1.0, NOSE);
    }

    /// Pede à roda de cauda o rumo `way`, com amortecimento da guinada.
    fn steer_to(&mut self, way: V) {
        // Quanto mais depressa, menos roda: uma guinada brusca inclina o avião sobre uma asa.
        let most = (6.0 / self.velocity.flat().length().max(1.0)).min(1.0);
        self.aim.steer = (1.8 * self.across(way) + 0.8 * self.spin.2).clamp(-most, most);
    }

    /// Roda no lugar sobre uma das rodas principais, travada.
    fn swing(&mut self, way: V) {
        let across = self.across(way);
        self.aim.pivot = if across < 0.0 { -1.0 } else { 1.0 };
        self.aim.steer = self.aim.pivot;
        // Só o bastante para rolar devagar.
        self.demand = (0.22 + 0.4 * (0.9 - self.velocity.flat().length())).clamp(0.0, 0.5);
    }

    /// Chega a `speed` metros por segundo com o motor e os travões.
    pub(super) fn pace_to(&mut self, speed: f64) {
        let now = self.velocity.dot(self.ahead());
        self.demand = if speed <= 0.0 {
            0.0
        } else {
            (0.12 + 0.15 * speed / self.spec.taxi + 0.25 * (speed - now)).clamp(0.0, 0.6)
        };
        // Para ficar parado, trava também quando recua numa encosta.
        let moving = if speed <= 0.0 { now.abs() } else { now };
        self.aim.brake = (0.5 * (moving - speed - 0.4)).clamp(0.0, 0.8);
        self.aim.pitch = NOSE;
    }

    pub(super) fn ground_taxi(&mut self) {
        self.phase = Phase::Taxi;
        self.flapped = 0.0;
        let here = (micro(self.place.0), micro(self.place.1));
        let powered = self.powered();
        let Some(route) = self.taxi.as_mut().filter(|_| powered) else {
            self.stage = Stage::Moored;
            return;
        };
        let end = self.takeoff.map_or(self.site, |start| start.at);
        let Some(((x, y), rest)) = route.follow_by(here, 5_000_000) else {
            // Saiu da rota. `Moored` pede outra, e cada saída conta para o limite de tentativas.
            self.tries += 1;
            (self.stage, self.taxi, self.takeoff, self.leg) = (Stage::Moored, None, None, None);
            return;
        };
        let aim = V(x as f64 / 1e6, y as f64 / 1e6, 0.0);
        let left = self.away(aim) + rest as f64 / 1e6;
        if self.away(end) < 4.0 {
            if self.takeoff.is_some() {
                self.stage = Stage::Align;
                self.park();
            } else {
                (self.stage, self.pending) = (Stage::Moored, false);
                self.park();
            }
            return;
        }
        if self.tip_about_to_touch() || self.stuck(left) {
            return;
        }
        let way = (aim - self.place).flat().unit();
        let facing = self.ahead().flat().unit().dot(way);
        if facing < 0.5 && self.velocity.flat().length() < 2.0 {
            self.aim.pitch = NOSE;
            return self.swing(way);
        }
        if facing < 0.0 {
            // De costas para onde vai, para antes de rodar em vez de dar uma volta larga.
            return self.pace_to(0.0);
        }
        self.steer_to(way);
        let speed = (0.3 * left).clamp(1.2, self.spec.taxi) * (0.2 + 0.8 * facing.max(0.0));
        // Com relevo perto das asas vai devagar, para ainda conseguir travar antes de lhe tocar.
        let close = self
            .bush
            .as_ref()
            .is_some_and(|bush| !bush.ground.wide(self.place.flat()));
        // E não vira depressa: com a via estreita o avião inclina-se até a ponta da asa tocar.
        let turning = 2.0 / self.spin.2.abs().max(0.1);
        let speed = speed.min(turning).max(1.0);
        self.pace_to(if close { speed.min(2.5) } else { speed });
    }

    /// Uma ponta de asa a menos de três décimos de segundo do chão, pela curva em que vai: trava e larga a rota.
    /// Conta como encravamento, e à terceira desiste do destino com a razão.
    fn tip_about_to_touch(&mut self) -> bool {
        let going = self.attitude.back(self.velocity);
        let (mut attitude, mut place) = (self.attitude, self.place);
        let closing = (0..3).any(|_| {
            attitude = attitude.spin(self.spin, 0.1);
            place = place + attitude.turn(going) * 0.1;
            [STRUTS[1], STRUTS[2]].into_iter().any(|mount| {
                let at = place + attitude.turn(mount);
                at.2 - level(&self.terrain, at) < 0.1
            })
        });
        let Some(bush) = self.bush.as_mut().filter(|_| closing) else {
            return false;
        };
        bush.stall = (f64::MAX, 0, bush.stall.2 + 1);
        if bush.stall.2 >= 3 {
            (self.pending, self.verdict) = (false, Verdict::Crowded);
        }
        self.tries += 1;
        (self.stage, self.taxi, self.takeoff, self.leg) = (Stage::Moored, None, None, None);
        self.park();
        true
    }

    /// Meio minuto a rolar sem encurtar o que falta: pede outra rota. À terceira desiste, com a
    /// razão.
    fn stuck(&mut self, left: f64) -> bool {
        let Some(bush) = &mut self.bush else {
            return false;
        };
        let (best, ticks, times) = bush.stall;
        // Uma rota nova pode ser mais comprida do que o que já se conseguira.
        if left < best - 3.0 || left > best + 40.0 {
            bush.stall = (left, 0, times);
            return false;
        }
        bush.stall.1 = ticks + 1;
        if ticks < 600 {
            return false;
        }
        bush.stall = (f64::MAX, 0, times + 1);
        self.tries += 1;
        if times >= 2 {
            (self.pending, self.verdict) = (false, Verdict::Crowded);
        }
        (self.stage, self.taxi, self.takeoff, self.leg) = (Stage::Moored, None, None, None);
        self.park();
        true
    }

    pub(super) fn ground_align(&mut self) {
        self.phase = Phase::Taxi;
        let Some(start) = self.takeoff.filter(|_| self.powered()) else {
            self.stage = Stage::Moored;
            return;
        };
        self.aim.pitch = NOSE;
        self.flapped = 0.5;
        if self.ahead().flat().unit().dot(start.way) > 0.995 {
            self.stage = Stage::Roll;
        } else if self.velocity.flat().length() > 2.0 {
            self.pace_to(0.0);
            self.aim.brake = 0.6;
        } else {
            self.swing(start.way);
        }
    }

    pub(super) fn ground_roll(&mut self, start: Run) {
        let along = (self.place - start.at).flat().dot(start.way) + 15.0;
        let line = start.at + start.way * along;
        self.steer_to((line - self.place).flat().unit());
        self.open_up();
    }

    /// Motor a fundo: a cauda levanta, o avião corre nas principais e roda quando a asa sustenta.
    fn open_up(&mut self) {
        (self.demand, self.flapped) = (1.0, 0.5);
        let pace = self.speed();
        self.aim.pitch = if pace > self.spec.rotate {
            0.17
        } else if pace > 0.5 * self.spec.rotate {
            0.04
        } else {
            0.16
        };
    }

    /// Trava depois de pousar, direito pela faixa. Depressa, fica nas rodas principais, com pouco
    /// travão e sem flapes, para não voltar a sair do chão; devagar, manche atrás e travão a fundo.
    pub(super) fn ground_stop(&mut self) {
        self.flapped = 0.0;
        (self.aim.brake, self.aim.pitch) = if self.speed() > 0.7 * self.spec.rotate {
            (0.7, 0.11)
        } else {
            (0.85, 0.22)
        };
        // Com o nariz baixo o travão capotava: só trava a fundo com ele levantado.
        let nose = self.ahead().2;
        self.aim.brake *= ((nose - 0.03) / 0.10).clamp(0.0, 1.0);
        if let Some(run) = self.leg.as_ref().map(|leg| leg.run) {
            let along = (self.place - run.at).flat().dot(run.way) + 30.0;
            let line = run.at + run.way * along;
            self.steer_to((line - self.place).flat().unit());
        } else {
            self.aim.steer = (0.8 * self.spin.2).clamp(-1.0, 1.0);
        }
    }

    /// Comando assistido e manual com as rodas no chão.
    pub(super) fn ground_hands(&mut self, command: Command) {
        let stick = (
            f64::from(command.lean[0]) / 1e3,
            f64::from(command.lean[1]) / 1e3,
        );
        let lift = f64::from(command.lift) / 1e3;
        let turn = f64::from(command.turn) / 1e3;
        let steer = (stick.0 + turn).clamp(-1.0, 1.0);
        if self.mode == Mode::Manual {
            self.demand = (self.demand + lift * 0.6 * TICK).clamp(0.0, 1.0);
            self.flapped = f64::from(u8::from(command.legs));
            self.aim.rates = Some((stick.0, stick.1 * -0.55));
            self.aim.steer = steer;
            // Com o motor cortado, baixar a potência trava.
            if self.demand == 0.0 && lift < 0.0 {
                self.aim.brake = -lift;
            }
            return;
        }
        if lift > 0.0 {
            // Ajuda a correr a direito: o comando só corrige o rumo.
            self.aim.steer = (0.5 * steer + 0.8 * self.spin.2).clamp(-1.0, 1.0);
            self.open_up();
            return;
        }
        self.flapped = 0.0;
        self.aim.steer = steer;
        self.pace_to(stick.1.max(0.0) * self.spec.taxi);
        if stick.1 < 0.0 || lift < 0.0 {
            self.aim.brake = (-stick.1).max(-lift);
        } else if stick.1 == 0.0 && steer == 0.0 {
            self.aim.brake = 1.0;
        }
    }

    /// Aceleração angular dos lemes com as rodas no chão: o sopro do hélice conta na cauda.
    pub(super) fn ground_rudders(&self, wanted: V, press: f64) -> V {
        let wash = 0.5 * self.air * 144.0 * self.throttle * (self.gravity / 9.81);
        let grip = (press / self.spec.bite).clamp(0.0, 1.3);
        let tail = ((press + wash) / self.spec.bite).clamp(0.0, 1.3);
        // Em manual o manche manda diretamente, sem compensador.
        let nose = self.aim.rates.map_or(wanted.0, |(_, nose)| nose);
        V(
            (nose - self.spin.0) * 15.0 * tail,
            (wanted.1 - self.spin.1) * 5.0 * grip,
            (-1.2 * self.aim.steer * tail + wanted.2 * grip - 2.0 * self.spin.2 * tail) * 3.0,
        )
    }

    /// Forças das rodas e das pedras no referencial do mundo.
    pub(super) fn gear(&mut self) -> (V, V) {
        let (mut force, mut torque) = (V::default(), V::default());
        let Some(mut bush) = self.bush.take() else {
            return (force, torque);
        };
        let pace = self.velocity.flat().length();
        // A alta velocidade a roda de cauda vira menos.
        let lock = LOCK * self.aim.steer / (1.0 + pace / 10.0);
        let soil = self.terrain.soil;
        for (index, (mount, radius)) in WHEELS.into_iter().enumerate() {
            let centre = self.place + self.attitude.turn(mount);
            let under = level(&self.terrain, centre);
            let depth = under - (centre.2 - radius);
            let wheel = &mut bush.wheels[index];
            if depth <= 0.0 {
                *wheel = Wheel::default();
                self.stroke[index] = 0.0;
                continue;
            }
            let face = normal(&self.terrain, centre);
            let at = centre - V(0.0, 0.0, radius - depth.min(radius));
            let arm = at - self.place;
            let speed =
                self.velocity + self.attitude.turn(self.spin.cross(self.attitude.back(arm)));
            let still = self.spec.mass * SHARE[index];
            let weight = still * self.gravity;
            let spring = weight / SAG;
            let damper = 2.0 * 0.5 * (spring * still).sqrt();
            let closing = -speed.dot(face);
            if self.airborne {
                self.airborne = false;
                self.touch = [-self.velocity.2, pace];
            }
            self.struck = self.struck.max(closing);
            let over = (depth - TRAVEL).max(0.0);
            let load = (spring * depth + 8.0 * spring * over + damper * closing)
                .clamp(0.0, 8.0 * self.spec.mass * self.gravity);
            let turned = if index == 2 { -lock } else { 0.0 };
            let ahead = self.attitude.turn(V(turned, 1.0, 0.0));
            let ahead = (ahead - face * ahead.dot(face)).unit();
            let right = ahead.cross(face);
            let (along, across) = (speed.dot(ahead), speed.dot(right));
            let loose = self.terrain.sand(micro(at.0), micro(at.1));
            let mix = |pair: [i64; 2]| (pair[0] + (pair[1] - pair[0]) * loose / PPM) as f64 / 1e6;
            let most = 0.9 * mix(soil.grip) * load;
            // Os travões são só nas principais; a rodar no lugar trava a de dentro.
            let brake = if index == 2 {
                0.0
            } else if self.aim.pivot != 0.0 {
                let inner = usize::from(self.aim.pivot > 0.0);
                f64::from(u8::from(index == inner))
            } else {
                self.aim.brake
            };
            let hold = (mix(soil.rolling) + 0.35 * brake) * load;
            let parked = pace < 0.3;
            // A de cauda é mais firme por cada newton, para o avião andar direito.
            let corner = weight * if index == 2 { 2.0 } else { 0.7 };
            let firm = weight / 0.05;
            let side = if parked {
                wheel.bent.1 += across * DT;
                -(wheel.bent.1 * firm + across * corner)
            } else {
                wheel.bent.1 = 0.0;
                -across * corner
            };
            let long = if parked && brake > 0.5 {
                wheel.bent.0 += along * DT;
                -(wheel.bent.0 * firm + along * corner)
            } else {
                wheel.bent.0 = 0.0;
                -hold * (along / 0.2).clamp(-1.0, 1.0)
            };
            let grip_long = long.clamp(-hold.min(most), hold.min(most));
            let rest = (most * most - grip_long * grip_long).max(0.0).sqrt();
            let grip_side = side.clamp(-rest, rest);
            if parked && grip_side != side {
                wheel.bent.1 = -(grip_side + across * corner) / firm;
            }
            if parked && brake > 0.5 && grip_long != long {
                wheel.bent.0 = -(grip_long + along * corner) / firm;
            }
            wheel.sliding = grip_side != side && across.abs() > 1.0;
            wheel.stroke = depth.min(TRAVEL + 0.05);
            wheel.grounded = true;
            self.stroke[index] = wheel.stroke;
            let push = face * load + ahead * grip_long + right * grip_side;
            force = force + push;
            torque = torque + arm.cross(push);
        }
        // Pedras: o motor trata-as como obstáculos à altura das rodas e da hélice.
        let mass = self.spec.mass;
        for mount in [WHEELS[0].0, WHEELS[1].0, WHEELS[2].0, PROP] {
            let at = self.place + self.attitude.turn(mount);
            if at.2 - level(&self.terrain, at) > 1.0 {
                continue;
            }
            for stone in &self.terrain.stones {
                let away = V(
                    at.0 - stone.x as f64 / 1e6,
                    at.1 - stone.y as f64 / 1e6,
                    0.0,
                );
                let gap = away.length();
                let depth = stone.radius as f64 / 1e6 - gap;
                if depth <= 0.0 {
                    continue;
                }
                let out = away * (1.0 / gap.max(1e-6));
                let load = (mass * (120.0 * depth - 12.0 * self.velocity.dot(out)))
                    .clamp(0.0, mass * 40.0);
                bush.snagged = true;
                force = force + out * load;
                torque = torque + (at - self.place).cross(out * load);
            }
        }
        self.bush = Some(bush);
        (force, torque)
    }

    pub(super) fn judge_ground(&mut self) {
        if !self.down() && self.height() > 0.8 {
            if !self.airborne {
                (self.touch, self.struck) = ([0.0; 2], 0.0);
            }
            self.airborne = true;
        }
        let pace = self.velocity.length();
        let up = self.attitude.turn(V(0.0, 0.0, 1.0)).2;
        let below = |mount: V| {
            let at = self.place + self.attitude.turn(mount);
            at.2 < level(&self.terrain, at)
        };
        let [prop, left, right, fin] = STRUTS.map(below);
        let low = self.height() < 0.3;
        let drowned = low
            && WHEELS.into_iter().any(|(mount, radius)| {
                let at = self.place + self.attitude.turn(mount);
                water(&self.terrain, at) && at.2 - radius < level(&self.terrain, at) + 0.1
            });
        let snagged = self.bush.as_ref().is_some_and(|bush| bush.snagged);
        if let Some(bush) = &mut self.bush {
            bush.snagged = false;
        }
        if drowned {
            (self.phase, self.cause) = (Phase::Lost, Cause::Water);
        } else if self.struck > 4.0 || (left || right || fin) && pace > 4.0 || snagged && pace > 6.0
        {
            (self.phase, self.cause) = (Phase::Lost, Cause::Hard);
        } else if up < 0.5 && (self.down() || pace < 1.0) || prop && self.down() {
            // Capotou: a hélice toca no chão com as rodas pousadas.
            (self.phase, self.cause) = (Phase::Tipped, Cause::Hard);
        } else if prop || left || right || fin {
            (self.phase, self.cause) = (Phase::Lost, Cause::Hard);
        } else {
            self.struck = if self.airborne { 0.0 } else { self.struck };
        }
        // Perdido sobre a água, a causa é a água, mesmo que tenha batido primeiro com uma ponta.
        if matches!(self.phase, Phase::Tipped | Phase::Lost)
            && self.height() < 3.0
            && water(&self.terrain, self.place)
        {
            (self.phase, self.cause) = (Phase::Lost, Cause::Water);
        }
        if matches!(self.phase, Phase::Tipped | Phase::Lost) {
            // Fica onde está.
            (self.velocity, self.spin) = (V::default(), V::default());
        }
        let still = pace < 0.3 && self.down();
        self.calm = if still { self.calm + 1 } else { 0 };
        if self.calm > 20 && self.throttle < 0.05 {
            self.fuel = (self.fuel + 0.05 * TICK).min(1.0);
        }
    }

    /// Rodas no passo publicado: principal esquerda, principal direita, cauda e um lugar vazio.
    pub(super) fn wheel_frame(&self, frame: &mut Frame) {
        let Some(bush) = &self.bush else {
            return;
        };
        frame.feet = [0, 1, 2, 3].map(|i| match bush.wheels.get(i) {
            None => Foot::Stowed,
            Some(wheel) if wheel.sliding => Foot::Slide,
            Some(wheel) if wheel.grounded => Foot::Ground,
            Some(_) => Foot::Air,
        });
        let clear = WHEELS
            .into_iter()
            .map(|(mount, radius)| {
                let at = self.place + self.attitude.turn(mount);
                at.2 - radius - level(&self.terrain, at)
            })
            .fold(f64::MAX, f64::min);
        frame.height = (clear.max(0.0) * 1e3).round() as i64;
    }
}
