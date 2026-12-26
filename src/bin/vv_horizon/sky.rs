//! Percursos do hidroavião: onde há água para correr, por onde se sai e se entra, e a ligação por
//! curvas de raio fixo e retas entre as duas. Só usa somas, produtos e raízes quadradas.
use super::fixed::{PPM, TURN, cos, sin};
use super::terrain::Terrain;
use super::vector::V;
use super::wheels::micro;

/// Raio das curvas do percurso, em metros.
const RADIUS: f64 = 245.0;
/// Espaçamento dos pontos do percurso.
const STEP: f64 = 10.0;
/// Reta final sobre a água ou sobre terra baixa, e o declive com que se desce nela.
const FINAL: f64 = 420.0;
const GLIDE: f64 = 0.075;
/// Metros planados por cada metro de altura, com folga, e quanto antes do fim do declive aponta quem
/// vem sem motor: chega mais depressa e precisa de mais água para parar.
const SOAR: f64 = 8.5;
pub const SHORT: f64 = 150.0;
/// Declive que o avião sobe com folga.
const CLIMB: f64 = 0.070;
/// Água precisa a partir do fim do declive: arredondar, tocar e travar.
pub const LANDING: f64 = 380.0;
/// O mesmo sem motor: toca mais depressa e ressalta.
pub const UNPOWERED: f64 = 460.0;
/// Distância típica a que fica parado, a contar do mesmo ponto.
pub const STOPPED: f64 = 330.0;
/// Água precisa para descolar.
const TAKEOFF: f64 = 340.0;
/// Meia largura livre ao longo de uma corrida.
const LANE: f64 = 13.0;
/// Altura de cruzeiro e folga sobre o relevo.
const LEVEL: f64 = 85.0;
const OVER: f64 = 32.0;
const LEAST: f64 = 15.0;
/// Depois deste limite o relevo do motor acaba.
const BEYOND: f64 = 1_250.0;

/// Corrida na água: onde começa e para onde aponta.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Run {
    pub at: V,
    pub way: V,
}

/// Percurso no ar até ao fim do declive da reta final.
#[derive(Clone, Debug)]
pub struct Leg {
    /// Metros já feitos na corrida, depois do fim do percurso.
    beyond: f64,
    /// Pontos com a altura pretendida da linha de água.
    pub points: Vec<V>,
    pub run: Run,
    /// Índice em que começa a reta final.
    straight: usize,
    passed: usize,
    /// Cota no fim do declive e quanto sobe por metro da corrida. Zero na água.
    base: f64,
    rise: f64,
}

/// Direção `index` de `count`.
pub fn compass(index: i64, count: i64) -> V {
    let angle = TURN / count * index;
    V(
        sin(angle) as f64 / PPM as f64,
        cos(angle) as f64 / PPM as f64,
        0.0,
    )
}

fn level(terrain: &Terrain, at: V) -> f64 {
    terrain.height(micro(at.0), micro(at.1)) as f64 / 1e6
}

/// Folga de um barco até à costa ou a uma rocha, em metros.
fn room(chart: &Terrain, at: V) -> f64 {
    let edge = chart.limit as f64 / 1e6 - at.0.abs().max(at.1.abs());
    // Fora da área não há água onde ficar, e longe dela as distâncias em micrómetros não cabem em i64.
    if edge <= 0.0 {
        return edge;
    }
    edge.min(chart.clearance(micro(at.0), micro(at.1)) as f64 / 1e6)
}

/// Longe da costa e das rochas. Fora da carta é mar aberto.
pub fn open(chart: &Terrain, at: V) -> bool {
    at.0.abs().max(at.1.abs()) * 1e6 > chart.limit as f64 || room(chart, at) > 30.0
}

/// Água onde o avião pode ficar, junto a `goal`.
pub fn berth(chart: &Terrain, goal: V) -> Option<V> {
    if room(chart, goal) > LANE {
        return Some(goal);
    }
    (1..=14).find_map(|ring| {
        (0..16)
            .map(|index| goal + compass(index, 16) * (f64::from(ring) * 5.0))
            .find(|at| room(chart, *at) > LANE)
    })
}

/// Há água livre numa faixa de `long` metros.
fn lane(chart: &Terrain, run: Run, long: f64) -> bool {
    let count = (long / 20.0) as i32;
    (0..=count).all(|i| room(chart, run.at + run.way * (f64::from(i) * 20.0)) > LANE)
}

/// Relevo mais alto numa faixa de `wide` metros para cada lado.
pub(super) fn ridge(terrain: &Terrain, at: V, way: V, wide: f64) -> f64 {
    let side = V(way.1, -way.0, 0.0) * wide;
    [at, at + side, at - side]
        .into_iter()
        .map(|p| level(terrain, p))
        .fold(f64::MIN, f64::max)
}

/// Direção com o relevo mais baixo à frente, com preferência por não virar.
pub fn lowest(terrain: &Terrain, at: V, track: V) -> V {
    let cost = |way: V| {
        let top = (1..=12)
            .map(|k| level(terrain, at + way * (f64::from(k) * 50.0)).max(0.0))
            .fold(0.0, f64::max);
        // Fora da área o relevo acaba: a distância a que sairia conta como altura.
        let end = at + way * 600.0;
        let out = end.0.abs().max(end.1.abs()) - terrain.limit as f64 / 1e6;
        top + 0.5 * out.max(0.0) - 20.0 * way.dot(track)
    };
    (0..16)
        .map(|index| compass(index, 16))
        .min_by(|a, b| cost(*a).total_cmp(&cost(*b)))
        .unwrap_or(track)
}

/// Quanto o vento pesa contra uma corrida: nada de frente, muito pelas costas.
pub(super) fn against(way: V, wind: V) -> f64 {
    let tail = way.dot(wind);
    let across = (way.0 * wind.1 - way.1 * wind.0).abs();
    30.0 * tail + 12.0 * across
}

/// Corridas de amaragem com `long` metros de água que acabam perto de `site`, da melhor para a pior.
pub fn landings(
    terrain: &Terrain,
    chart: &Terrain,
    site: V,
    wind: V,
    long: f64,
    glide: Option<(V, f64)>,
) -> Vec<Run> {
    // Sem motor, a linha reta até ao início da reta final é o menos que falta planar. O que nem assim
    // está ao alcance sai antes das contas demoradas.
    let near = |run: &Run| {
        glide.is_none_or(|(from, height)| {
            let gap = (run.at - run.way * FINAL - from).flat().length();
            gap + FINAL - SHORT <= height * SOAR
        })
    };
    let low = |run: &Run| {
        (0..=(FINAL / 20.0) as i32).all(|i| {
            let far = f64::from(i) * 20.0;
            ridge(terrain, run.at - run.way * far, run.way, LANE) < (GLIDE * far - 5.0).max(0.3)
        })
    };
    let mut all: Vec<(f64, V, Run)> = Vec::new();
    for ring in 0..=7 {
        for index in 0..if ring == 0 { 1 } else { 12 } {
            let stop = site + compass(index, 12) * (f64::from(ring) * 65.0);
            for heading in 0..16 {
                let way = compass(heading, 16);
                let run = Run {
                    at: stop - way * STOPPED,
                    way,
                };
                all.push((f64::from(ring) * 65.0 + against(way, wind), stop, run));
            }
        }
    }
    // Primeiro a ordem, que não custa nada, e depois as contas, só até haver corridas que cheguem.
    all.sort_by(|a, b| a.0.total_cmp(&b.0));
    all.into_iter()
        .filter(|(_, stop, run)| near(run) && room(chart, *stop) >= LANE && lane(chart, *run, long))
        .map(|(.., run)| run)
        // A procura larga amostra de 20 em 20 m. Um rochedo estreito cabe no intervalo, por isso as
        // corridas que ficam são vistas de perto.
        .filter(|run| low(run) && clear(terrain, run))
        .take(18)
        .collect()
}

/// A aproximação a `run` passa por cima de tudo o que lá está, visto de 5 em 5 m.
fn clear(terrain: &Terrain, run: &Run) -> bool {
    let side = V(run.way.1, -run.way.0, 0.0);
    (0..=(FINAL / 5.0) as i32).all(|i| {
        let far = f64::from(i) * 5.0;
        let limit = (GLIDE * far - 5.0).max(0.3);
        let at = run.at - run.way * far;
        (-3..=3).all(|j| level(terrain, at + side * (f64::from(j) * 4.0)) < limit)
    })
}

/// Corridas de descolagem ao alcance de `here`, da melhor para a pior.
pub fn departures(terrain: &Terrain, chart: &Terrain, here: V, wind: V) -> Vec<Run> {
    let mut found: Vec<(f64, Run)> = Vec::new();
    for ring in 0..=8 {
        let around = if ring == 0 { 1 } else { 12 };
        for index in 0..around {
            let at = here + compass(index, 12) * (f64::from(ring) * 55.0);
            if room(chart, at) < LANE + 4.0 {
                continue;
            }
            for heading in 0..16 {
                let run = Run {
                    at,
                    way: compass(heading, 16),
                };
                let low = |i: i32| {
                    let far = f64::from(i) * 25.0;
                    let at = run.at + run.way * (TAKEOFF + far);
                    ridge(terrain, at, run.way, 20.0) < (CLIMB * far - 8.0).max(0.3)
                };
                if lane(chart, run, TAKEOFF) && (0..=14).all(low) {
                    found.push((f64::from(ring) * 55.0 + against(run.way, wind), run));
                }
            }
        }
        // Já há escolha por perto: não vale a pena navegar mais.
        if found.len() > 40 {
            break;
        }
    }
    found.sort_by(|a, b| a.0.total_cmp(&b.0));
    found.truncate(8);
    found.into_iter().map(|(_, run)| run).collect()
}

/// À direita de `way`.
pub(super) fn right(way: V) -> V {
    V(way.1, -way.0, 0.0)
}

/// Acrescenta a `points` o arco que começa em `at` com o rumo `way` e acaba com o rumo `end`.
/// `side` é 1 para a direita e -1 para a esquerda.
fn arc(points: &mut Vec<V>, at: V, way: V, end: V, side: f64, radius: f64) {
    let centre = at + right(way) * (side * radius);
    let s = STEP / radius;
    let c = (1.0 - s * s).sqrt();
    let mut way = way;
    for _ in 0..180 {
        let across = way.dot(right(end)) * -side;
        // Falta menos de um passo para o rumo final.
        if way.dot(end) > c && (-1e-9..=s).contains(&across) {
            break;
        }
        way = (way * c + right(way) * (side * s)).unit();
        points.push(centre - right(way) * (side * radius));
    }
}

/// Caminho de curva, reta e curva entre duas poses. `first` e `last` são os lados das curvas.
pub(super) fn curve(from: Run, to: Run, first: f64, last: f64, radius: f64) -> Option<Vec<V>> {
    let a = from.at + right(from.way) * (first * radius);
    let b = to.at + right(to.way) * (last * radius);
    let gap = b - a;
    let long = gap.length();
    if long < 1.0 {
        return None;
    }
    let unit = gap * (1.0 / long);
    let way = if first == last {
        unit
    } else {
        // Tangente cruzada: a reta passa entre as duas circunferências.
        let s = 2.0 * radius / long;
        if s >= 1.0 {
            return None;
        }
        let c = (1.0 - s * s).sqrt();
        unit * c + right(unit) * (first * s)
    };
    let mut points = vec![from.at];
    arc(&mut points, from.at, from.way, way, first, radius);
    let out = a - right(way) * (first * radius);
    let back = b - right(way) * (last * radius);
    if (back - out).dot(way) < -1.0 {
        return None;
    }
    points.push(out);
    let far = (back - out).length();
    for i in 1..=(far / STEP) as i32 {
        points.push(out + way * (f64::from(i) * STEP));
    }
    arc(&mut points, back, way, to.way, last, radius);
    points.push(to.at);
    points.dedup_by(|b, a| (*b - *a).length() < 0.5);
    Some(points)
}

/// Alturas ao longo do percurso e o custo de o voar. `None` se bater no relevo.
fn profile(terrain: &Terrain, points: &mut [V], start: f64) -> Option<f64> {
    let count = points.len();
    let edge = terrain.limit as f64 / 1e6;
    let mut left = vec![0.0; count];
    for i in (0..count - 1).rev() {
        left[i] = left[i + 1] + (points[i + 1] - points[i]).flat().length();
    }
    let last = GLIDE * FINAL;
    let mut ground = vec![0.0; count];
    let mut outside = 0.0;
    for i in 0..count {
        let at = points[i];
        let way = (points[(i + 1).min(count - 1)] - points[i.saturating_sub(1)]).unit();
        ground[i] = ridge(terrain, at, way, 22.0);
        let far = at.0.abs().max(at.1.abs());
        if far > BEYOND {
            return None;
        }
        outside += (far - edge).max(0.0) / edge * STEP;
    }
    let most = |i: usize| last + 0.085 * left[i];
    let mut wanted: Vec<f64> = (0..count)
        .map(|i| (ground[i] + OVER).max(LEVEL).min(most(i)))
        .collect();
    for i in (0..count - 1).rev() {
        let step = left[i] - left[i + 1];
        wanted[i] = wanted[i].max((wanted[i + 1] - CLIMB * step).min(most(i)));
    }
    let mut now = start;
    for i in 0..count {
        let step = if i == 0 { 0.0 } else { left[i - 1] - left[i] };
        now = wanted[i].clamp(now - 0.10 * step, now + CLIMB * step);
        // À saída da água ainda está baixo, sobre uma faixa que já foi verificada.
        let least = if left[0] - left[i] < 160.0 {
            4.0
        } else {
            LEAST
        };
        if ground[i] > 0.3 && now < ground[i] + least {
            return None;
        }
        points[i].2 = now;
    }
    // Chegar alto demais à reta final obriga a descer de mais.
    let high = (now - last).max(0.0);
    (high < 9.0).then_some(left[0] + 6.0 * outside + 20.0 * high)
}

/// O melhor percurso entre uma das corridas de saída e uma das de chegada. Com `glide`, a altura
/// que resta tem de chegar para lá planar.
pub fn join(
    terrain: &Terrain,
    starts: &[Run],
    runs: &[Run],
    start: f64,
    glide: Option<f64>,
) -> Option<(Run, Leg)> {
    let mut best: Option<(f64, Run, Leg)> = None;
    for (i, from) in starts.iter().enumerate() {
        // No ar parte de onde está; da água, do ponto em que já subiu uns metros.
        let out = if glide.is_some() || start > 6.0 {
            *from
        } else {
            Run {
                at: from.at + from.way * (TAKEOFF + 40.0),
                way: from.way,
            }
        };
        for (j, run) in runs.iter().enumerate() {
            let into = Run {
                at: run.at - run.way * FINAL,
                way: run.way,
            };
            for (first, last) in [(1.0, 1.0), (-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0)] {
                let Some(mut points) = curve(out, into, first, last, RADIUS) else {
                    continue;
                };
                let long: f64 = points.windows(2).map(|p| (p[1] - p[0]).length()).sum();
                let cost = match glide {
                    Some(height) => {
                        // Planar gasta um metro em cerca de nove.
                        let total = long + FINAL - SHORT;
                        let spare = height - total / SOAR;
                        if spare < 0.0 {
                            continue;
                        }
                        let count = points.len();
                        for (k, p) in points.iter_mut().enumerate() {
                            let part = k as f64 / count as f64;
                            p.2 = height + ((FINAL - SHORT) / SOAR - height) * part;
                        }
                        // Sem motor não há como subir por cima do que estiver no caminho.
                        let blocked = points.iter().enumerate().any(|(k, p)| {
                            let next = points[(k + 1).min(count - 1)];
                            let way = (next - points[k.min(count - 2)]).flat().unit();
                            let ground = ridge(terrain, *p, way, 22.0);
                            ground > 0.3 && p.2 < ground + LEAST
                        });
                        // Sem motor, a reta final desce mais depressa do que a que `landings` verificou.
                        let low = (0..=(FINAL / 5.0) as i32).any(|k| {
                            let far = f64::from(k) * 5.0;
                            let ground = ridge(terrain, into.at + run.way * far, run.way, 12.0);
                            ground > 0.3 && (FINAL - SHORT - far) / SOAR < ground + 8.0
                        });
                        if blocked || low {
                            continue;
                        }
                        spare * 9.0
                    }
                    None => match profile(terrain, &mut points, start) {
                        Some(cost) => cost,
                        None => continue,
                    },
                };
                let cost = cost + 40.0 * i as f64 + 40.0 * j as f64;
                if best.as_ref().is_none_or(|(least, ..)| cost < *least) {
                    let straight = points.len() - 1;
                    for k in 1..=(FINAL / STEP) as i32 {
                        let far = f64::from(k) * STEP;
                        let at = into.at + run.way * far;
                        points.push(at + V(0.0, 0.0, GLIDE * (FINAL - far)));
                    }
                    let leg = Leg {
                        points,
                        run: *run,
                        straight,
                        passed: 0,
                        beyond: 0.0,
                        base: 0.0,
                        rise: 0.0,
                    };
                    best = Some((cost, *from, leg));
                }
            }
        }
    }
    best.map(|(_, from, leg)| (from, leg))
}

impl Leg {
    /// Percurso já com a reta final: `straight` é o índice onde ela começa.
    pub(super) fn over_land(
        points: Vec<V>,
        run: Run,
        straight: usize,
        base: f64,
        rise: f64,
    ) -> Self {
        Self {
            beyond: 0.0,
            points,
            run,
            straight,
            passed: 0,
            base,
            rise,
        }
    }

    /// Cota da faixa por baixo de quem já passou o fim do declive, ou a desse fim.
    pub fn floor(&self) -> f64 {
        self.base + self.rise * self.beyond
    }

    /// Metros já feitos depois do fim do percurso.
    pub fn beyond(&self) -> f64 {
        self.beyond
    }

    /// O rumo do percurso não muda nos próximos `far` metros.
    pub fn straight(&self, far: f64) -> bool {
        let ahead = &self.points[self.passed..];
        let Some([first, second]) = ahead.first_chunk::<2>() else {
            return true;
        };
        let way = (*second - *first).flat().unit();
        let mut gone = 0.0;
        ahead.windows(2).all(|pair| {
            let step = (pair[1] - pair[0]).flat();
            gone += step.length();
            gone > far || step.unit().dot(way) > 0.98
        })
    }

    /// Avança o troço percorrido até ao ponto mais próximo de `place`.
    pub fn progress(&mut self, place: V) {
        let end = (self.passed + 14).min(self.points.len());
        let gap = |i: usize| (self.points[i] - place).flat().length();
        self.passed = (self.passed..end)
            .min_by(|a, b| gap(*a).total_cmp(&gap(*b)))
            .unwrap_or(self.passed);
        self.beyond = if self.passed + 1 >= self.points.len() {
            (place - self.run.at).flat().dot(self.run.way).max(0.0)
        } else {
            0.0
        };
    }

    /// Ponto `far` metros à frente e a sua altura. Depois do fim, a corrida continua a direito.
    pub fn at(&self, far: f64) -> (V, f64) {
        let mut left = far;
        for pair in self.points[self.passed..].windows(2) {
            let step = (pair[1] - pair[0]).flat().length();
            if left <= step {
                let at = pair[0] + (pair[1] - pair[0]) * (left / step.max(0.01));
                return (at, at.2);
            }
            left -= step;
        }
        let far = self.beyond + left;
        (
            self.run.at + self.run.way * far,
            self.base + self.rise * far,
        )
    }

    /// Caminho que falta até ao fim do declive.
    pub fn left(&self) -> f64 {
        self.points[self.passed..]
            .windows(2)
            .map(|pair| (pair[1] - pair[0]).flat().length())
            .sum()
    }

    /// Já na reta final.
    pub fn last(&self) -> bool {
        self.passed >= self.straight
    }
}
