//! Rota do veículo sobre o mapa conhecido da área. Procura A* numa grelha de dois metros.
//! O controlador segue a rota e continua a evitar por si os obstáculos próximos.
use super::fixed::{PPM, hypot};
use super::guidance::{BERTH, demand};
use super::terrain::Terrain;
use std::cmp::Reverse;
use std::collections::BinaryHeap;

/// Procura sobre custos já calculados, para quem não pode prender um passo.
#[allow(dead_code)]
#[path = "mesh.rs"]
pub mod mesh;

const CELL: i64 = 2_000_000;
/// Distância do ponto a seguir, medida ao longo da rota.
const CARROT: i64 = 9_000_000;
/// Tolerância na chegada a uma célula que substitui um destino sem acesso.
const SLACK: i64 = 3_000_000;
/// Afastamento a partir do qual a rota deixa de servir.
const STRAY: i64 = 14_000_000;
const AROUND: [(i64, i64); 8] = [
    (0, 1),
    (1, 1),
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, -1),
    (-1, 0),
    (-1, 1),
];
/// Seno e cosseno dos oito rumos da grelha.
const DIAGONAL: i64 = 707_107;

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Route {
    /// Pontos em micrómetros, da partida ao destino.
    pub points: Vec<(i64, i64)>,
    /// Falso quando o destino não tem acesso e a rota acaba no ponto mais próximo.
    pub complete: bool,
    /// Tolerância adicional na chegada, quando a rota não acaba no destino pedido.
    pub slack: i64,
    /// Afastamento a partir do qual a rota deixa de servir. Quem bolina precisa de mais.
    pub stray: i64,
    /// Troço já percorrido.
    passed: usize,
}

struct Grid<'a> {
    terrain: &'a Terrain,
    half: i64,
    size: i64,
    /// Folga insuficiente ou fora da área.
    closed: &'a [bool],
}

/// Células sem folga de um mundo, para quem pede muitas rotas. `blocked` junta outros obstáculos,
/// dados o centro da célula em micrómetros.
#[allow(dead_code)]
pub fn barred(terrain: &Terrain, blocked: impl Fn((i64, i64)) -> bool) -> Vec<bool> {
    let mut closed = closed(terrain);
    let half = (terrain.limit - CELL / 2) / CELL;
    let size = 2 * half + 1;
    for (index, cell) in closed.iter_mut().enumerate() {
        let index = index as i64;
        *cell = *cell || blocked(((index % size - half) * CELL, (index / size - half) * CELL));
    }
    closed
}

fn closed(terrain: &Terrain) -> Vec<bool> {
    let half = (terrain.limit - CELL / 2) / CELL;
    let size = 2 * half + 1;
    let mut closed = vec![false; (size * size) as usize];
    let reach = BERTH + CELL / 4;
    for stone in &terrain.stones {
        let span = (stone.radius + reach) / CELL + 1;
        let (cx, cy) = (stone.x / CELL, stone.y / CELL);
        for j in cy - span..=cy + span {
            for i in cx - span..=cx + span {
                let inside = i.abs() <= half && j.abs() <= half;
                if inside && hypot(i * CELL - stone.x, j * CELL - stone.y) < stone.radius + reach {
                    closed[((j + half) * size + i + half) as usize] = true;
                }
            }
        }
    }
    if terrain.open_sea() || terrain.afloat {
        for j in -half..=half {
            for i in -half..=half {
                let shore = terrain.shore(i * CELL, j * CELL);
                let room = if terrain.afloat { -shore } else { shore };
                let index = ((j + half) * size + i + half) as usize;
                closed[index] = closed[index] || room < reach;
            }
        }
    }
    // A água em cápsulas só fecha as células que toca.
    let water = if terrain.afloat {
        &[][..]
    } else {
        &terrain.water
    };
    for [ax, ay, bx, by, radius] in water {
        let span = radius * 1000 + reach;
        let cells = |a: i64, b: i64| {
            let low = (a.min(b) * 1000 - span) / CELL - 1;
            let high = (a.max(b) * 1000 + span) / CELL + 1;
            low.max(-half)..=high.min(half)
        };
        for j in cells(*ay, *by) {
            for i in cells(*ax, *bx) {
                let index = ((j + half) * size + i + half) as usize;
                closed[index] = closed[index] || terrain.shore(i * CELL, j * CELL) < reach;
            }
        }
    }
    closed
}

impl Grid<'_> {
    fn index(&self, (x, y): (i64, i64)) -> usize {
        let cell = |v: i64| ((v + v.signum() * CELL / 2) / CELL).clamp(-self.half, self.half);
        ((cell(y) + self.half) * self.size + cell(x) + self.half) as usize
    }

    fn place(&self, index: usize) -> (i64, i64) {
        let index = index as i64;
        (
            (index % self.size - self.half) * CELL,
            (index / self.size - self.half) * CELL,
        )
    }

    /// Custo de um passo em milímetros equivalentes, ou `None` se for intransponível.
    fn step(&self, from: usize, turn: usize) -> Option<(usize, i64)> {
        let (dx, dy) = AROUND[turn];
        let (x, y) = self.place(from);
        let (nx, ny) = (x + dx * CELL, y + dy * CELL);
        if nx.abs().max(ny.abs()) > self.half * CELL {
            return None;
        }
        let next = self.index((nx, ny));
        let scale = if dx != 0 && dy != 0 { DIAGONAL } else { PPM };
        let heading = (dx * scale, dy * scale);
        let middle = ((x + nx) / 2, (y + ny) / 2);
        let hazard =
            demand(self.terrain, middle, heading).max(demand(self.terrain, (nx, ny), heading));
        // Margem para o controlador, que recusa um declive a partir de 1 000 000.
        if self.closed[next] || hazard > PPM * 85 / 100 {
            return None;
        }
        let length = CELL / 1000 * PPM / scale;
        Some((next, length * (PPM + 3 * hazard * hazard / PPM) / PPM))
    }
}

impl Route {
    pub fn plan(terrain: &Terrain, from: (i64, i64), goal: (i64, i64)) -> Self {
        Self::plan_within(terrain, &closed(terrain), from, goal)
    }

    /// Como `plan`, com as células sem folga já calculadas por `barred`.
    pub fn plan_within(
        terrain: &Terrain,
        barred: &[bool],
        from: (i64, i64),
        goal: (i64, i64),
    ) -> Self {
        let half = (terrain.limit - CELL / 2) / CELL;
        let grid = Grid {
            terrain,
            half,
            size: 2 * half + 1,
            closed: barred,
        };
        let (start, end) = (grid.index(from), grid.index(goal));
        let gap = |index: usize| {
            let (x, y) = grid.place(index);
            hypot(goal.0 - x, goal.1 - y) / 1000
        };
        let mut cost = vec![i64::MAX; grid.closed.len()];
        let mut before = vec![usize::MAX; grid.closed.len()];
        let mut open = BinaryHeap::from([Reverse((gap(start), start))]);
        cost[start] = 0;
        let mut nearest = start;
        while let Some(Reverse((total, here))) = open.pop() {
            if gap(here) < gap(nearest) {
                nearest = here;
            }
            if here == end {
                break;
            }
            if total > cost[here] + gap(here) {
                continue;
            }
            for turn in 0..AROUND.len() {
                let Some((next, step)) = grid.step(here, turn) else {
                    continue;
                };
                let sum = cost[here] + step;
                if sum < cost[next] {
                    cost[next] = sum;
                    before[next] = here;
                    open.push(Reverse((sum + gap(next), next)));
                }
            }
        }
        // Um destino numa encosta ou junto a uma pedra conta como alcançado na célula mais próxima.
        let exact = nearest == end;
        let complete = exact || gap(nearest) <= 5_000;
        let mut points = vec![if exact { goal } else { grid.place(nearest) }];
        let mut here = before[nearest];
        while here != usize::MAX && here != start {
            points.push(grid.place(here));
            here = before[here];
        }
        points.push(from);
        points.reverse();
        Self {
            points: smooth(points),
            complete,
            slack: if exact { 0 } else { SLACK },
            stray: STRAY,
            passed: 0,
        }
    }

    pub fn end(&self) -> Option<(i64, i64)> {
        self.points.last().copied()
    }

    /// Ponto a seguir e caminho que falta depois dele. `None` se o veículo se afastou da rota.
    pub fn follow(&mut self, place: (i64, i64)) -> Option<((i64, i64), i64)> {
        self.follow_by(place, CARROT)
    }

    /// Pontos ainda por percorrer.
    #[allow(dead_code)]
    pub fn ahead(&self) -> &[(i64, i64)] {
        &self.points[self.passed..]
    }

    /// Como `follow`, com a distância ao ponto a seguir escolhida por quem conduz.
    pub fn follow_by(&mut self, place: (i64, i64), carrot: i64) -> Option<((i64, i64), i64)> {
        let away = |p: (i64, i64)| hypot(p.0 - place.0, p.1 - place.1);
        let window = self.passed..self.points.len().min(self.passed + 12);
        let near = window.min_by_key(|i| away(self.points[*i]))?;
        if away(self.points[near]) > self.stray {
            return None;
        }
        self.passed = near;
        let mut aim = near;
        while aim + 1 < self.points.len() && away(self.points[aim]) < carrot {
            aim += 1;
        }
        let rest = self.points[aim..]
            .windows(2)
            .map(|pair| hypot(pair[1].0 - pair[0].0, pair[1].1 - pair[0].1))
            .sum();
        Some((self.points[aim], rest))
    }
}

/// Média móvel dos pontos interiores, para não seguir os degraus da grelha.
fn smooth(points: Vec<(i64, i64)>) -> Vec<(i64, i64)> {
    let last = points.len() - 1;
    (0..=last)
        .map(|i| {
            let reach = 2.min(i).min(last - i);
            let window = &points[i - reach..=i + reach];
            let count = window.len() as i64;
            (
                window.iter().map(|p| p.0).sum::<i64>() / count,
                window.iter().map(|p| p.1).sum::<i64>() / count,
            )
        })
        .collect()
}
