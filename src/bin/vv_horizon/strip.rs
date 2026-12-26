//! O terreno visto por um avião de rodas: onde pode estar parado, onde há faixa lisa e livre para
//! correr e travar, e o percurso no ar entre duas faixas, com as curvas e retas de `sky` e alturas
//! sobre o relevo. Só usa somas, produtos e raízes quadradas.
use super::super::flight::Verdict;
use super::super::sky::{Leg, Run, against, compass, curve, ridge};
use super::super::terrain::Terrain;
use super::super::vector::V;
use super::super::wheels::micro;
use super::level;

/// Lado de cada célula do levantamento.
const CELL: f64 = 3.0;
/// Raio das curvas do percurso e espaçamento dos pontos da reta final.
const RADIUS: f64 = 90.0;
const STEP: f64 = 10.0;
/// Reta final e o declive com que se desce nela.
pub const FINAL: f64 = 200.0;
const GLIDE: f64 = 0.10;
/// Declive que o percurso sobe e desce com folga.
const CLIMB: f64 = 0.08;
const SINK: f64 = 0.09;
/// Faixa a partir do fim do declive, para arredondar, tocar e travar, e a que sobra antes dele.
const LANDING: f64 = 140.0;
const SHORTFALL: f64 = 20.0;
/// Onde costuma ficar parado, a contar do fim do declive.
pub const STOPPED: f64 = 80.0;
/// Faixa para descolar, que também chega para travar se o motor falhar na corrida.
pub const TAKEOFF: f64 = 150.0;
/// Altura sobre o relevo e sobre a faixa de chegada, e a menor folga aceite.
const OVER: f64 = 22.0;
const LEVEL: f64 = 30.0;
const LEAST: f64 = 8.0;
/// Declive de lado a lado e irregularidade que as rodas aceitam, e declive de uma faixa.
const TILT: f64 = 0.12;
const BUMP: f64 = 0.12;
const GRADE: f64 = 0.06;
/// Maior vento pelas costas com que se descola ou pousa, em m/s.
const TAILWIND: f64 = 3.0;
/// Folga até uma pedra e até à água, em metros.
const BERTH: f64 = 2.5;
const BANK: f64 = 4.0;

#[derive(Clone, Copy)]
struct Cell {
    height: f64,
    good: bool,
}

pub struct Ground {
    cells: Vec<Cell>,
    side: usize,
    half: f64,
    /// Pedras, com o raio. As células sozinhas deixam passar uma junto à linha de uma faixa.
    stones: Vec<(V, f64)>,
}

fn wet(terrain: &Terrain, at: V) -> f64 {
    terrain.shore(micro(at.0), micro(at.1)) as f64 / 1e6
}

impl Ground {
    pub fn survey(terrain: &Terrain) -> Self {
        let limit = terrain.limit as f64 / 1e6;
        let half = (limit / CELL).floor() * CELL;
        let side = (2.0 * half / CELL) as usize + 1;
        let edge = limit - 10.0;
        let mut cells = Vec::with_capacity(side * side);
        for j in 0..side {
            for i in 0..side {
                let at = V(i as f64 * CELL - half, j as f64 * CELL - half, 0.0);
                let height = level(terrain, at);
                let around = [(2.0, 0.0), (-2.0, 0.0), (0.0, 2.0), (0.0, -2.0)]
                    .map(|(x, y)| level(terrain, at + V(x, y, 0.0)));
                let [east, west, north, south] = around;
                let tilt = (east - west).abs().max((north - south).abs()) / 4.0;
                let bump = (height - (east + west + north + south) / 4.0).abs();
                let inside = at.0.abs().max(at.1.abs()) < edge;
                let good = inside && tilt < TILT && bump < BUMP && wet(terrain, at) > BANK;
                cells.push(Cell { height, good });
            }
        }
        let stones = terrain
            .stones
            .iter()
            .map(|stone| {
                let centre = V(stone.x as f64 / 1e6, stone.y as f64 / 1e6, 0.0);
                (centre, stone.radius as f64 / 1e6)
            })
            .collect();
        let mut ground = Self {
            cells,
            side,
            half,
            stones,
        };
        for stone in &terrain.stones {
            let centre = V(stone.x as f64 / 1e6, stone.y as f64 / 1e6, 0.0);
            let reach = stone.radius as f64 / 1e6 + BERTH;
            let span = (reach / CELL) as i64 + 1;
            let (column, row) = ground.index(centre);
            for j in row - span..=row + span {
                for i in column - span..=column + span {
                    let at = V(i as f64 * CELL - half, j as f64 * CELL - half, 0.0);
                    if (at - centre).length() < reach
                        && let Some(k) = ground.slot(i, j)
                    {
                        ground.cells[k].good = false;
                    }
                }
            }
        }
        ground
    }

    fn index(&self, at: V) -> (i64, i64) {
        let cell = |v: f64| ((v + self.half) / CELL + 0.5).floor() as i64;
        (cell(at.0), cell(at.1))
    }

    fn slot(&self, i: i64, j: i64) -> Option<usize> {
        let inside = 0..self.side as i64;
        (inside.contains(&i) && inside.contains(&j)).then(|| j as usize * self.side + i as usize)
    }

    fn cell(&self, at: V) -> Option<Cell> {
        let (i, j) = self.index(at);
        self.slot(i, j).map(|k| self.cells[k])
    }

    pub fn good(&self, at: V) -> bool {
        self.cell(at).is_some_and(|cell| cell.good)
    }

    /// O chão à volta não sobe até às pontas das asas.
    pub fn wings(&self, at: V) -> bool {
        self.level_around(at, &[3.5, 6.0])
    }

    /// Como `wings`, com margem para quem vai a rolar e corta as curvas da rota.
    pub fn wide(&self, at: V) -> bool {
        self.level_around(at, &[3.5, 6.0, 8.0])
    }

    fn level_around(&self, at: V, radii: &[f64]) -> bool {
        self.cell(at).is_none_or(|centre| {
            (0..16).all(|k| {
                radii.iter().all(|far| {
                    self.cell(at + compass(k, 16) * *far)
                        .is_none_or(|tip| tip.height - centre.height < 0.7)
                })
            })
        })
    }

    /// Para onde planar quando não há faixa ao alcance: chão que sirva, sem subir o que não se
    /// pode e sem virar mais do que o preciso. `height` é a altura sobre o solo.
    pub fn escape(&self, terrain: &Terrain, from: V, track: V, height: f64) -> V {
        let reach = (8.0 * height).clamp(60.0, 400.0);
        let cost = |way: V| {
            let worst: f64 = (2..=(reach / 10.0) as i32)
                .map(|k| {
                    let far = f64::from(k) * 10.0;
                    let at = from + way * far;
                    let high = ridge(terrain, at, way, 6.0)
                        > level(terrain, from) + (height - far / 10.0).max(1.0);
                    // O que está mais perto pesa mais.
                    let bad =
                        f64::from(u8::from(!self.good(at))) + 20.0 * f64::from(u8::from(high));
                    bad * (1.0 - 0.5 * far / reach)
                })
                .sum();
            // Uma volta gasta altura.
            worst + 6.0 * (1.0 - way.dot(track))
        };
        (0..16)
            .map(|k| compass(k, 16))
            .filter(|way| height > 25.0 || way.dot(track) > 0.6)
            .min_by(|a, b| cost(*a).total_cmp(&cost(*b)))
            .unwrap_or(track)
    }

    /// Há espaço para o avião estar parado e dar a volta.
    pub fn room(&self, at: V) -> bool {
        self.good(at) && self.wings(at) && (0..8).all(|k| self.good(at + compass(k, 8) * 4.0))
    }

    /// Onde o avião pode ficar parado junto a `goal`, ou a razão para o recusar.
    pub fn spot(&self, terrain: &Terrain, goal: V) -> Result<V, Verdict> {
        if self.room(goal) {
            return Ok(goal);
        }
        (1..=13)
            .find_map(|ring| {
                (0..16)
                    .map(|k| goal + compass(k, 16) * (f64::from(ring) * 3.0))
                    .find(|at| self.room(*at))
            })
            .ok_or(if wet(terrain, goal) < BANK {
                Verdict::Water
            } else {
                Verdict::Steep
            })
    }

    /// Declive de uma faixa lisa e livre com `long` metros, ou `None` se não a houver.
    pub fn strip(&self, run: Run, long: f64) -> Option<f64> {
        let side = V(run.way.1, -run.way.0, 0.0);
        let first = self.cell(run.at)?.height;
        let rise = (self.cell(run.at + run.way * long)?.height - first) / long;
        if rise.abs() > GRADE {
            return None;
        }
        // Nenhuma pedra a menos de 3 m do eixo, ao longo de toda a corrida.
        let struck = self.stones.iter().any(|&(centre, radius)| {
            let along = (centre - run.at).dot(run.way).clamp(0.0, long);
            (centre - run.at - run.way * along).length() < radius + 3.0
        });
        if struck {
            return None;
        }
        let count = (long / CELL) as i32;
        let clear = (0..=count).all(|k| {
            let far = f64::from(k) * CELL;
            let at = run.at + run.way * far;
            let Some(centre) = self.cell(at) else {
                return false;
            };
            // Sem lombas nem covas grandes em relação à reta, e terreno baixo sob as asas.
            centre.good
                && (centre.height - first - rise * far).abs() < 1.2
                && [-5.0, -2.5, 2.5, 5.0]
                    .iter()
                    .all(|x| self.good(at + side * *x))
                && [-7.0, 7.0].iter().all(|x| {
                    self.cell(at + side * *x)
                        .is_some_and(|tip| tip.height - centre.height < 0.7)
                })
        });
        clear.then_some(rise)
    }

    /// Há onde travar até `far` metros depois do fim do declive: dentro da faixa já verificada, ou
    /// em chão que continue a servir.
    pub fn holds(&self, run: Run, far: f64) -> bool {
        let from = Run {
            at: run.at + run.way * STOPPED,
            way: run.way,
        };
        far <= LANDING || self.strip(from, far - STOPPED).is_some()
    }

    /// Faixas de chegada que acabam perto de `site`, da melhor para a pior. Com `glide`, só as que
    /// se alcançam a planar desse ponto e dessa altura.
    pub fn landings(
        &self,
        terrain: &Terrain,
        site: V,
        wind: V,
        glide: Option<(V, f64, f64, f64)>,
    ) -> Vec<Arrival> {
        let near = |run: &Run| {
            glide.is_none_or(|(from, height, short, soar)| {
                let gap = (run.at - run.way * FINAL - from).flat().length();
                gap + FINAL - short <= (height - self.base(run.at)) * soar
            })
        };
        let mut all: Vec<(f64, Run)> = Vec::new();
        for ring in 0..=6 {
            for index in 0..if ring == 0 { 1 } else { 12 } {
                let stop = site + compass(index, 12) * (f64::from(ring) * 35.0);
                if !self.good(stop) {
                    continue;
                }
                for heading in 0..16 {
                    let way = compass(heading, 16);
                    if way.dot(wind) > TAILWIND {
                        continue;
                    }
                    let run = Run {
                        at: stop - way * STOPPED,
                        way,
                    };
                    // Um vento pela frente ou de lado conta mais do que alguns metros a rolar.
                    let cost = f64::from(ring) * 35.0 + 2.0 * against(way, wind);
                    all.push((cost, run));
                }
            }
        }
        all.sort_by(|a, b| a.0.total_cmp(&b.0));
        all.into_iter()
            .map(|(_, run)| run)
            .filter(|run| near(run))
            .filter_map(|run| {
                let start = Run {
                    at: run.at - run.way * SHORTFALL,
                    way: run.way,
                };
                // A descer a faixa o avião flutua e passa-a.
                let rise = self
                    .strip(start, LANDING + SHORTFALL)
                    .filter(|rise| *rise > -0.015)?;
                let base = self.base(run.at);
                approach(terrain, run, base).then_some(Arrival { run, base, rise })
            })
            .take(12)
            .collect()
    }

    fn base(&self, at: V) -> f64 {
        self.cell(at).map_or(0.0, |cell| cell.height)
    }

    /// Faixas de descolagem ao alcance de `here`, da melhor para a pior.
    pub fn departures(&self, terrain: &Terrain, here: V, wind: V) -> Vec<Run> {
        let mut found: Vec<(f64, Run)> = Vec::new();
        for ring in 0..=8 {
            for index in 0..if ring == 0 { 1 } else { 12 } {
                let at = here + compass(index, 12) * (f64::from(ring) * 25.0);
                if !self.room(at) {
                    continue;
                }
                for heading in 0..16 {
                    let run = Run {
                        at,
                        way: compass(heading, 16),
                    };
                    let Some(rise) = self
                        .strip(run, TAKEOFF)
                        .filter(|_| run.way.dot(wind) <= TAILWIND)
                    else {
                        continue;
                    };
                    let end = self.base(at) + rise * TAKEOFF;
                    let low = (0..=12).all(|i| {
                        let far = f64::from(i) * 25.0;
                        let p = run.at + run.way * (TAKEOFF + far);
                        ridge(terrain, p, run.way, 8.0) < end + (CLIMB * far).max(0.6)
                    });
                    if low {
                        let cost = f64::from(ring) * 25.0
                            + 2.0 * against(run.way, wind)
                            + 1_000.0 * rise.max(0.0);
                        found.push((cost, run));
                    }
                }
            }
            // Já há escolha por perto: não vale a pena rolar mais.
            if found.len() > 24 {
                break;
            }
        }
        found.sort_by(|a, b| a.0.total_cmp(&b.0));
        found.truncate(8);
        found.into_iter().map(|(_, run)| run).collect()
    }
}

/// Faixa de chegada: onde acaba o declive, a cota aí e quanto a faixa sobe por metro.
#[derive(Clone, Copy)]
pub struct Arrival {
    pub run: Run,
    pub base: f64,
    pub rise: f64,
}

/// A reta final passa por cima de tudo o que lá está.
fn approach(terrain: &Terrain, run: Run, base: f64) -> bool {
    (0..=(FINAL / 5.0) as i32).all(|i| {
        let far = f64::from(i) * 5.0;
        ridge(terrain, run.at - run.way * far, run.way, 7.0) < base + (GLIDE * far - 3.0).max(0.8)
    })
}

/// Alturas das rodas ao longo do percurso e o custo de o voar. `None` se bater no relevo.
fn profile(terrain: &Terrain, points: &mut [V], start: f64, base: f64) -> Option<f64> {
    let count = points.len();
    let mut left = vec![0.0; count];
    for i in (0..count - 1).rev() {
        left[i] = left[i + 1] + (points[i + 1] - points[i]).flat().length();
    }
    let edge = terrain.limit as f64 / 1e6;
    let last = base + GLIDE * FINAL;
    let mut ground = vec![0.0; count];
    let mut outside = 0.0;
    for i in 0..count {
        let way = (points[(i + 1).min(count - 1)] - points[i.saturating_sub(1)]).unit();
        ground[i] = ridge(terrain, points[i], way, 10.0);
        let far = points[i].0.abs().max(points[i].1.abs());
        if far > edge + 500.0 {
            return None;
        }
        outside += (far - edge).max(0.0) / edge * STEP;
    }
    // Nunca tão alto que não se consiga descer até à reta final.
    let most = |i: usize| last + SINK * 0.8 * left[i];
    let mut wanted: Vec<f64> = (0..count)
        .map(|i| (ground[i] + OVER).max(base + LEVEL).min(most(i)))
        .collect();
    for i in (0..count - 1).rev() {
        let step = left[i] - left[i + 1];
        wanted[i] = wanted[i].max((wanted[i + 1] - CLIMB * step).min(most(i)));
    }
    wanted[count - 1] = last;
    let mut now = start;
    for i in 0..count {
        let step = if i == 0 { 0.0 } else { left[i - 1] - left[i] };
        now = wanted[i].clamp(now - SINK * step, now + CLIMB * step);
        // Logo à saída ainda está baixo, sobre uma faixa que já foi verificada.
        let gone = left[0] - left[i];
        let least = if gone < 80.0 {
            0.0
        } else if left[i] < 60.0 {
            2.0
        } else {
            LEAST
        };
        if now < ground[i] + least {
            return None;
        }
        points[i].2 = now;
    }
    // Chegar alto demais à reta final obriga a descer de mais.
    let high = (now - last).max(0.0);
    (high < 6.0).then_some(left[0] + 3.0 * outside + 20.0 * high)
}

/// Sem motor: alturas em linha reta até ao ponto a que aponta, e o que sobra de altura.
fn sink(
    terrain: &Terrain,
    points: &mut [V],
    height: f64,
    arrival: Arrival,
    (short, soar): (f64, f64),
) -> Option<f64> {
    let (run, base) = (arrival.run, arrival.base);
    let into = run.at - run.way * FINAL;
    let long: f64 = points
        .windows(2)
        .map(|p| (p[1] - p[0]).flat().length())
        .sum();
    let end = base + (FINAL - short) / soar;
    let spare = height - end - long / soar;
    // Alto demais também não serve: nem com os flapes desce mais de 12 por cento.
    if spare < 0.0 || height - end > 0.12 * long + 4.0 {
        return None;
    }
    let count = points.len();
    for (k, p) in points.iter_mut().enumerate() {
        p.2 = height + (end - height) * (k as f64 / count as f64);
    }
    let blocked = points.iter().enumerate().any(|(k, p)| {
        let next = points[(k + 1).min(count - 1)];
        let way = (next - points[k.min(count.saturating_sub(2))])
            .flat()
            .unit();
        k * 10 > 60 && p.2 < ridge(terrain, *p, way, 10.0) + 6.0
    });
    let low = (0..=(FINAL / 5.0) as i32).any(|k| {
        let far = f64::from(k) * 5.0;
        let ground = ridge(terrain, into + run.way * far, run.way, 7.0);
        ground > base + 0.8 && base + (FINAL - short - far) / soar < ground + 4.0
    });
    (!blocked && !low).then_some(spare * soar)
}

/// De onde parte um percurso: poses, a altura das rodas e, sem motor, como plana.
pub struct Start<'a> {
    /// Na faixa de descolagem: o percurso começa onde já subiu uns metros.
    pub parked: bool,
    pub poses: &'a [Run],
    pub height: f64,
    pub glide: Option<(f64, f64)>,
}

/// O melhor percurso entre uma das partidas e uma das faixas de chegada.
pub fn join(terrain: &Terrain, start: &Start, arrivals: &[Arrival]) -> Option<(Run, Leg)> {
    let mut best: Option<(f64, Run, Leg)> = None;
    for (i, from) in start.poses.iter().enumerate() {
        let (out, height) = if start.parked {
            let at = from.at + from.way * (TAKEOFF + 20.0);
            let out = Run { at, way: from.way };
            (out, level(terrain, from.at).max(level(terrain, at)) + 10.0)
        } else {
            (*from, start.height)
        };
        for (j, arrival) in arrivals.iter().enumerate() {
            let Arrival { run, base, rise } = *arrival;
            let into = Run {
                at: run.at - run.way * FINAL,
                way: run.way,
            };
            for (first, last) in [(1.0, 1.0), (-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0)] {
                let Some(mut points) = curve(out, into, first, last, RADIUS) else {
                    continue;
                };
                let cost = match start.glide {
                    Some(glide) => sink(terrain, &mut points, height, *arrival, glide),
                    None => profile(terrain, &mut points, height, base),
                };
                let Some(cost) = cost else {
                    continue;
                };
                let cost = cost + 40.0 * i as f64 + 40.0 * j as f64;
                if best.as_ref().is_none_or(|(least, ..)| cost < *least) {
                    let straight = points.len() - 1;
                    for k in 1..=(FINAL / STEP) as i32 {
                        let far = f64::from(k) * STEP;
                        let at = into.at + run.way * far;
                        points.push(V(at.0, at.1, base + GLIDE * (FINAL - far)));
                    }
                    let leg = Leg::over_land(points, run, straight, base, rise);
                    best = Some((cost, *from, leg));
                }
            }
        }
    }
    best.map(|(_, from, leg)| (from, leg))
}
