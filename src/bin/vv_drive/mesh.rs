//! Custos de todos os passos de um mundo e as zonas ligadas entre si, calculados uma vez ao abrir.
//! A procura sobre eles dá os mesmos pontos que `Route::plan_within`, responde logo quando não há
//! acesso e pode ser feita aos bocados.
use super::{AROUND, CELL, Grid, Route, SLACK, STRAY, smooth};
use crate::fixed::hypot;
use crate::terrain::Terrain;
use std::cmp::Reverse;
use std::collections::{BTreeMap, BinaryHeap};
use std::sync::{Arc, Mutex, Weak};

/// Unidades de trabalho: ver se há acesso, preparar uma procura e expandir uma célula.
const REACH: u32 = 300;
const SETUP: u32 = 600;
const EXPANDED: u32 = 4;
/// Uma célula a menos de cinco metros do destino conta como chegada.
const CLOSE: i64 = 5_000;

pub struct Mesh {
    half: i64,
    size: i64,
    /// Custo de cada um dos oito passos a partir de cada célula. Zero não se passa.
    cost: Vec<[u16; 8]>,
    /// Zona de cada célula: dentro dela vai-se e volta-se.
    zone: Vec<u32>,
    /// De cada zona, as que se alcançam num passo: as de `z` são `links[first[z]..first[z + 1]]`.
    first: Vec<u32>,
    links: Vec<u32>,
}

impl Mesh {
    /// Uma malha por mundo e por `key`, partilhada enquanto alguém a usar: uma sessão tem um limite
    /// de memória. `terrain` e `barred`
    /// só podem depender do mundo e da chave.
    pub fn shared(key: (usize, bool), terrain: &Terrain, barred: &[bool]) -> Arc<Self> {
        static BUILT: Mutex<BTreeMap<(usize, bool), Weak<Mesh>>> = Mutex::new(BTreeMap::new());
        let mut built = BUILT
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some(mesh) = built.get(&key).and_then(Weak::upgrade) {
            return mesh;
        }
        let mesh = Arc::new(Self::new(terrain, barred));
        built.insert(key, Arc::downgrade(&mesh));
        mesh
    }

    fn new(terrain: &Terrain, barred: &[bool]) -> Self {
        let half = (terrain.limit - CELL / 2) / CELL;
        let size = 2 * half + 1;
        let mut cost = vec![[0_u16; 8]; barred.len()];
        // Cada célula só depende do terreno, por isso a ordem em que os fios acabam não conta.
        let threads = std::thread::available_parallelism().map_or(1, |n| n.get().min(8));
        let share = cost.len().div_ceil(threads).max(1);
        std::thread::scope(|scope| {
            for (part, rows) in cost.chunks_mut(share).enumerate() {
                scope.spawn(move || {
                    let grid = Grid {
                        terrain,
                        half,
                        size,
                        closed: barred,
                    };
                    for (k, row) in rows.iter_mut().enumerate() {
                        *row = std::array::from_fn(|turn| {
                            grid.step(part * share + k, turn)
                                .map_or(0, |(_, step)| step as u16)
                        });
                    }
                });
            }
        });
        let mut mesh = Self {
            half,
            size,
            cost,
            zone: Vec::new(),
            first: Vec::new(),
            links: Vec::new(),
        };
        let zones = mesh.zones();
        let mut pairs = Vec::new();
        for here in 0..mesh.cost.len() {
            for next in mesh.around(here) {
                if mesh.zone[here] != mesh.zone[next] {
                    pairs.push((mesh.zone[here], mesh.zone[next]));
                }
            }
        }
        pairs.sort_unstable();
        pairs.dedup();
        mesh.first = vec![0; zones + 1];
        for &(from, _) in &pairs {
            mesh.first[from as usize + 1] += 1;
        }
        for zone in 0..zones {
            mesh.first[zone + 1] += mesh.first[zone];
        }
        mesh.links = pairs.into_iter().map(|(_, to)| to).collect();
        mesh
    }

    /// Componentes fortemente ligadas (Tarjan sem recursão). Devolve quantas são.
    fn zones(&mut self) -> usize {
        let count = self.cost.len();
        // Ordem de visita a contar de um, e a mais antiga a que se volta.
        let (mut seen, mut low) = (vec![0_u32; count], vec![0_u32; count]);
        let mut zone = vec![u32::MAX; count];
        let (mut open, mut path) = (Vec::new(), Vec::<(usize, usize)>::new());
        let (mut order, mut zones) = (0, 0);
        for root in 0..count {
            if seen[root] != 0 {
                continue;
            }
            path.push((root, 0));
            while let Some((here, turn)) = path.pop() {
                if turn == 0 {
                    order += 1;
                    (seen[here], low[here]) = (order, order);
                    open.push(here);
                }
                if turn < AROUND.len() {
                    path.push((here, turn + 1));
                    if self.cost[here][turn] != 0 {
                        let next = self.next(here, turn);
                        if seen[next] == 0 {
                            path.push((next, 0));
                        } else if zone[next] == u32::MAX {
                            low[here] = low[here].min(seen[next]);
                        }
                    }
                    continue;
                }
                if low[here] == seen[here] {
                    while let Some(cell) = open.pop() {
                        zone[cell] = zones;
                        if cell == here {
                            break;
                        }
                    }
                    zones += 1;
                }
                if let Some(&(before, _)) = path.last() {
                    low[before] = low[before].min(low[here]);
                }
            }
        }
        self.zone = zone;
        zones as usize
    }

    fn around(&self, here: usize) -> impl Iterator<Item = usize> + '_ {
        (0..AROUND.len())
            .filter(move |turn| self.cost[here][*turn] != 0)
            .map(move |turn| self.next(here, turn))
    }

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

    fn next(&self, here: usize, turn: usize) -> usize {
        let (dx, dy) = AROUND[turn];
        (here as i64 + dy * self.size + dx) as usize
    }

    fn gap(&self, goal: (i64, i64), index: usize) -> i64 {
        let (x, y) = self.place(index);
        hypot(goal.0 - x, goal.1 - y) / 1000
    }

    /// Se de `start` se chega à célula do destino, e a menor distância ao destino, até cinco
    /// metros, entre as células a que se chega.
    fn reach(&self, start: usize, goal: (i64, i64)) -> (bool, i64) {
        let mut seen = vec![false; self.first.len() - 1];
        let mut due = vec![self.zone[start]];
        seen[self.zone[start] as usize] = true;
        while let Some(zone) = due.pop() {
            let span = self.first[zone as usize] as usize..self.first[zone as usize + 1] as usize;
            for &next in &self.links[span] {
                if !seen[next as usize] {
                    seen[next as usize] = true;
                    due.push(next);
                }
            }
        }
        let reached = |cell: usize| seen[self.zone[cell] as usize];
        let end = self.index(goal);
        let (column, row) = (end as i64 % self.size, end as i64 / self.size);
        let near = |v: i64| (v - 3).max(0)..=(v + 3).min(self.size - 1);
        let floor = near(row)
            .flat_map(|j| near(column).map(move |i| (j * self.size + i) as usize))
            .filter(|cell| reached(*cell))
            .map(|cell| self.gap(goal, cell))
            .min()
            .unwrap_or(i64::MAX);
        (reached(end), floor)
    }
}

/// Uma procura a meio: primeiro se há acesso, depois o caminho.
pub struct Search {
    from: (i64, i64),
    goal: (i64, i64),
    start: usize,
    end: usize,
    /// Só interessa saber se há rota.
    only_reach: bool,
    climb: Option<Climb>,
}

struct Climb {
    reached: bool,
    /// A menor distância ao destino entre as células a que se chega.
    floor: i64,
    /// Em 32 bits: chega para mais de quatro mil quilómetros e ocupa metade.
    cost: Vec<u32>,
    before: Vec<u32>,
    open: BinaryHeap<Reverse<(i64, usize)>>,
    nearest: usize,
}

impl Search {
    pub fn new(mesh: &Mesh, from: (i64, i64), goal: (i64, i64), only_reach: bool) -> Self {
        Self {
            from,
            goal,
            start: mesh.index(from),
            end: mesh.index(goal),
            only_reach,
            climb: None,
        }
    }

    /// Gasta `left` até ter a resposta. Sem rota completa, a resposta não tem pontos.
    pub fn work(&mut self, mesh: &Mesh, left: &mut u32) -> Option<Route> {
        if self.climb.is_none() {
            let (reached, floor) = mesh.reach(self.start, self.goal);
            *left = left.saturating_sub(REACH);
            let complete = reached || floor <= CLOSE;
            if !complete || self.only_reach {
                return Some(Route {
                    complete,
                    stray: STRAY,
                    ..Route::default()
                });
            }
            *left = left.saturating_sub(SETUP);
            let mut cost = vec![u32::MAX; mesh.cost.len()];
            cost[self.start] = 0;
            self.climb = Some(Climb {
                reached,
                floor,
                cost,
                before: vec![u32::MAX; mesh.cost.len()],
                open: BinaryHeap::from([Reverse((mesh.gap(self.goal, self.start), self.start))]),
                nearest: self.start,
            });
        }
        let climb = self.climb.as_mut()?;
        loop {
            // Sem acesso à célula do destino, a primeira célula à menor distância já é a escolhida.
            if !climb.reached && mesh.gap(self.goal, climb.nearest) == climb.floor {
                break;
            }
            if *left < EXPANDED {
                *left = 0;
                return None;
            }
            let Some(Reverse((total, here))) = climb.open.pop() else {
                break;
            };
            *left -= EXPANDED;
            if mesh.gap(self.goal, here) < mesh.gap(self.goal, climb.nearest) {
                climb.nearest = here;
            }
            if here == self.end {
                break;
            }
            if total > i64::from(climb.cost[here]) + mesh.gap(self.goal, here) {
                continue;
            }
            for (turn, step) in mesh.cost[here].into_iter().enumerate() {
                if step == 0 {
                    continue;
                }
                let next = mesh.next(here, turn);
                let sum = climb.cost[here].saturating_add(u32::from(step));
                if sum < climb.cost[next] {
                    climb.cost[next] = sum;
                    climb.before[next] = here as u32;
                    climb
                        .open
                        .push(Reverse((i64::from(sum) + mesh.gap(self.goal, next), next)));
                }
            }
        }
        let exact = climb.nearest == self.end;
        let mut points = vec![if exact {
            self.goal
        } else {
            mesh.place(climb.nearest)
        }];
        let mut here = climb.before[climb.nearest];
        while here != u32::MAX && here as usize != self.start {
            points.push(mesh.place(here as usize));
            here = climb.before[here as usize];
        }
        points.push(self.from);
        points.reverse();
        Some(Route {
            points: smooth(points),
            complete: true,
            slack: if exact { 0 } else { SLACK },
            stray: STRAY,
            passed: 0,
        })
    }
}
