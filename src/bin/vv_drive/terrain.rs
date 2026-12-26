//! Terreno comum ao motor e à cena. O ficheiro é gerado por scripts/cinematic/m25/terrain.py.
use super::fixed::{PPM, hypot};

const INVALID: &str = "Terreno inválido.";
/// Gravidade para a qual as acelerações do veículo foram escolhidas.
const REFERENCE_GRAVITY: i64 = 3_710_000;

pub struct Stone {
    pub x: i64,
    pub y: i64,
    pub radius: i64,
}

/// Aderência e resistência ao rolamento em crosta e em areia, em partes por milhão.
#[derive(Clone, Copy)]
pub struct Soil {
    pub grip: [i64; 2],
    pub rolling: [i64; 2],
}

pub struct Terrain {
    data: &'static [u8],
    /// Início das alturas no ficheiro.
    first: usize,
    size: usize,
    step: i64,
    /// Micrómetros por unidade de altura.
    unit: i64,
    pub stones: Vec<Stone>,
    /// Água em cápsulas `[ax, ay, bx, by, raio]`, em milímetros.
    pub water: Vec<[i64; 5]>,
    /// Distância com sinal à linha de costa em cada amostra, em milímetros, negativa no mar.
    /// Vazio nos mundos sem mar aberto, exceto para quem navega.
    sea: Vec<i32>,
    /// Mar aberto à cota zero, por oposição a rios e lagos em cápsulas.
    open: bool,
    /// Quem navega: a terra passa a ser a barreira e a superfície é plana.
    pub afloat: bool,
    /// Exigência dos declives para este veículo, em partes por milhão da de um veículo de rodas.
    pub effort: i64,
    /// Partida na água `[x, y, rumo]` e pontos de passagem no mar, em milímetros.
    #[allow(dead_code)]
    pub moor: Option<[i64; 3]>,
    #[allow(dead_code)]
    pub sea_gates: Vec<[i32; 2]>,
    pub gravity: i64,
    /// Fração das acelerações nominais. Com pouca gravidade as rodas não as suportam.
    pub pace: i64,
    pub limit: i64,
    pub soil: Soil,
    pub start: (i64, i64, i64),
    pub goal: [i32; 2],
}

/// Pontos dos mundos do M28, com a água dos que são anteriores ao campo `water` do cabeçalho.
const POINTS: &str = include_str!("../../../desktop/cinematic/terrain/m28/points.json");

#[derive(serde::Deserialize, Default)]
#[serde(default)]
struct Extra {
    water: Vec<[i64; 5]>,
    moor: Option<[i64; 3]>,
    sea_gates: Vec<[i32; 2]>,
}

/// Cabeçalho JSON dos mundos do M28. Os campos da cena são ignorados pelo motor.
#[derive(serde::Deserialize)]
struct Header {
    size: usize,
    step_mm: i64,
    unit_um: i64,
    rings: Vec<[usize; 2]>,
    stones: usize,
    limit_mm: i64,
    gravity_mm_s2: i64,
    grip: [i64; 2],
    rolling: [i64; 2],
    start: [i64; 3],
    goal: [i32; 2],
    #[serde(default)]
    name: String,
    #[serde(default)]
    water: Vec<[i64; 5]>,
    /// Há mar onde a altura desce abaixo de zero.
    #[serde(default)]
    sea: bool,
}

/// Distância de um ponto à margem de uma cápsula de água, em milímetros. Negativa no interior.
fn bank([ax, ay, bx, by, radius]: &[i64; 5], x: i64, y: i64) -> i64 {
    let (dx, dy) = (bx - ax, by - ay);
    let long = (dx * dx + dy * dy).max(1);
    let along = ((x - ax) * dx + (y - ay) * dy).clamp(0, long);
    // A divisão fica para o fim: o troço tem no máximo alguns quilómetros.
    let part = along * 1_000_000 / long;
    let (cx, cy) = (ax + dx * part / 1_000_000, ay + dy * part / 1_000_000);
    hypot(x - cx, y - cy) - radius
}

fn u16_at(data: &[u8], offset: usize) -> u16 {
    u16::from_le_bytes([data[offset], data[offset + 1]])
}

fn i32_at(data: &[u8], offset: usize) -> i64 {
    i64::from(i32::from_le_bytes(
        data[offset..offset + 4].try_into().expect("quatro bytes"),
    ))
}

/// Cabeçalho JSON de um mundo VVT2.
pub fn header(data: &'static [u8]) -> Option<&'static [u8]> {
    let length = u32::from_le_bytes(data.get(4..8)?.try_into().ok()?) as usize;
    data.get(8..8 + length)
}

/// Identidade de um terreno, comparada pela cena com o ficheiro que apresenta.
pub fn identity(data: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    format!("{:x}", Sha256::digest(data))
}

impl Terrain {
    pub fn load(data: &'static [u8]) -> Result<Self, &'static str> {
        match data.get(..4) {
            Some(b"VVT1") if data.len() >= 14 => Self::salt(data),
            Some(b"VVT2") if data.len() >= 8 => Self::world(data),
            _ => Err(INVALID),
        }
    }

    fn salt(data: &'static [u8]) -> Result<Self, &'static str> {
        let outer = usize::from(u16_at(data, 8));
        let header = Header {
            size: usize::from(u16_at(data, 4)),
            step_mm: i64::from(u16_at(data, 6)),
            unit_um: 1000,
            rings: vec![[outer, 0]],
            stones: usize::from(u16_at(data, 12)),
            limit_mm: 88_000,
            gravity_mm_s2: 3_710,
            grip: [780, 520],
            rolling: [35, 95],
            start: [-62_000, -58_000, 45_000],
            goal: [56_000, 52_000],
            name: String::new(),
            water: Vec::new(),
            sea: false,
        };
        Self::assemble(data, 14, &header, Extra::default())
    }

    fn world(data: &'static [u8]) -> Result<Self, &'static str> {
        let text = header(data).ok_or(INVALID)?;
        let mut header: Header = serde_json::from_slice(text).map_err(|_| INVALID)?;
        let mut all: std::collections::BTreeMap<String, Extra> =
            serde_json::from_str(POINTS).map_err(|_| INVALID)?;
        let mut extra = all.remove(&header.name).unwrap_or_default();
        if header.water.is_empty() {
            header.water = std::mem::take(&mut extra.water);
        }
        Self::assemble(data, 8 + text.len(), &header, extra)
    }

    fn assemble(
        data: &'static [u8],
        first: usize,
        header: &Header,
        extra: Extra,
    ) -> Result<Self, &'static str> {
        let size = header.size;
        if !(3..=4097).contains(&size) || size.is_multiple_of(2) || header.step_mm <= 0 {
            return Err(INVALID);
        }
        let outer: usize = header.rings.iter().map(|ring| ring[0] * ring[0] * 2).sum();
        let rocks = first + size * size * 3 + outer;
        if data.len() != rocks + header.stones * 16 {
            return Err(INVALID);
        }
        let stones = (0..header.stones)
            .map(|index| {
                let at = rocks + index * 16;
                Stone {
                    x: i32_at(data, at) * 1000,
                    y: i32_at(data, at + 4) * 1000,
                    radius: i64::from(u16_at(data, at + 8)) * 1000,
                }
            })
            .collect();
        let gravity = header.gravity_mm_s2 * 1000;
        let [x, y, yaw] = header.start;
        let mut terrain = Self {
            data,
            first,
            size,
            step: header.step_mm * 1000,
            unit: header.unit_um,
            stones,
            water: header.water.clone(),
            sea: Vec::new(),
            open: header.sea,
            afloat: false,
            effort: PPM,
            moor: extra.moor,
            sea_gates: extra.sea_gates,
            gravity,
            pace: (gravity * PPM / REFERENCE_GRAVITY).min(PPM),
            limit: header.limit_mm * 1000,
            soil: Soil {
                grip: header.grip.map(|v| v * 1000),
                rolling: header.rolling.map(|v| v * 1000),
            },
            start: (x * 1000, y * 1000, yaw * 1000),
            goal: header.goal,
        };
        if header.sea {
            terrain.survey(0);
        }
        Ok(terrain)
    }

    /// Mede a distância de cada amostra à linha onde o fundo passa a `draught` micrómetros
    /// abaixo do mar. Duas passagens inteiras de chanfro, com erro inferior a 8 %.
    fn survey(&mut self, draught: i64) {
        const FAR: i32 = i32::MAX / 4;
        let size = self.size;
        let (straight, across) = (
            (self.step / 1000) as i32,
            (self.step / 1000 * 1414 / 1000) as i32,
        );
        let wet: Vec<bool> = (0..size * size)
            .map(|i| self.sample(i % size, i / size) < -draught)
            .collect();
        // Distância ao meio da aresta mais próxima do outro lado da linha.
        let measure = |inside: bool| {
            let mut away: Vec<i32> = wet
                .iter()
                .map(|w| if *w == inside { FAR } else { 0 })
                .collect();
            let relax = |away: &mut Vec<i32>, i: usize, j: usize, way: isize| {
                let index = j * size + i;
                let mut best = away[index];
                for (di, dj, cost) in [
                    (-1, 0, straight),
                    (-1, -1, across),
                    (0, -1, straight),
                    (1, -1, across),
                ] {
                    let (x, y) = (i as isize + di * way, j as isize + dj * way);
                    if (0..size as isize).contains(&x) && (0..size as isize).contains(&y) {
                        best = best.min(away[y as usize * size + x as usize] + cost);
                    }
                }
                away[index] = best;
            };
            for j in 0..size {
                for i in 0..size {
                    relax(&mut away, i, j, 1);
                }
            }
            for j in (0..size).rev() {
                for i in (0..size).rev() {
                    relax(&mut away, i, j, -1);
                }
            }
            away
        };
        let (land, water) = (measure(false), measure(true));
        self.sea = (0..size * size)
            .map(|i| {
                let half = straight / 2;
                if wet[i] {
                    half - water[i]
                } else {
                    land[i] - half
                }
            })
            .collect();
    }

    /// Trata o relevo abaixo de zero como mar, num mundo cujo cabeçalho não o diz (a costa).
    #[allow(dead_code)]
    pub fn flooded(mut self) -> Self {
        self.open = true;
        self.survey(0);
        self
    }

    /// O mesmo mundo visto por um barco com `draught` micrómetros de calado.
    #[allow(dead_code)]
    pub fn navigable(mut self, draught: i64) -> Self {
        if self.open {
            self.survey(draught);
        } else {
            self.sea = self.banks();
        }
        self.afloat = true;
        self
    }

    /// Distância às margens de rios e lagos, medida só junto a eles. Percorrer todas as cápsulas
    /// em cada consulta atrasava o planeamento da rota mais de um segundo.
    fn banks(&self) -> Vec<i32> {
        const NEAR: i64 = 40_000;
        let half = (self.size as i64 - 1) / 2;
        let step = self.step / 1000;
        let mut away = vec![1_000_000; self.size * self.size];
        for part in &self.water {
            let [ax, ay, bx, by, radius] = *part;
            let span = |a: i64, b: i64| {
                let low = (a.min(b) - radius - NEAR) / step - 1 + half;
                let high = (a.max(b) + radius + NEAR) / step + 1 + half;
                low.max(0)..=high.min(2 * half)
            };
            for j in span(ay, by) {
                for i in span(ax, bx) {
                    let gap = bank(part, (i - half) * step, (j - half) * step) as i32;
                    let index = j as usize * self.size + i as usize;
                    away[index] = away[index].min(gap);
                }
            }
        }
        away
    }

    /// Há mar aberto ou outra água neste mundo.
    #[allow(dead_code)]
    pub fn open_sea(&self) -> bool {
        self.open
    }

    /// Fundo sem a água por cima, em micrómetros.
    #[allow(dead_code)]
    pub fn bed(&self, x: i64, y: i64) -> i64 {
        self.relief(x, y)
    }

    fn cell(&self, value: i64) -> (usize, i64) {
        let half = (self.size as i64 - 1) / 2 * self.step;
        let shifted = (value + half).clamp(0, 2 * half - 1);
        ((shifted / self.step) as usize, shifted % self.step)
    }

    fn sample(&self, column: usize, row: usize) -> i64 {
        i64::from(u16_at(self.data, self.first + 2 * (row * self.size + column)).cast_signed())
            * self.unit
    }

    /// Altura da superfície em micrómetros: o solo ou, com mar aberto, a água a zero.
    pub fn height(&self, x: i64, y: i64) -> i64 {
        let relief = self.relief(x, y);
        if !self.open { relief } else { relief.max(0) }
    }

    /// Altura do relevo. A diagonal de cada célula coincide com a malha do Godot.
    fn relief(&self, x: i64, y: i64) -> i64 {
        let ((i, fx), (j, fy)) = (self.cell(x), self.cell(y));
        let b = self.sample(i + 1, j);
        let c = self.sample(i, j + 1);
        if fx + fy <= self.step {
            let a = self.sample(i, j);
            a + ((b - a) * fx + (c - a) * fy) / self.step
        } else {
            let d = self.sample(i + 1, j + 1);
            d + ((c - d) * (self.step - fx) + (b - d) * (self.step - fy)) / self.step
        }
    }

    /// Fração de areia em partes por milhão, na amostra mais próxima.
    pub fn sand(&self, x: i64, y: i64) -> i64 {
        let ((i, fx), (j, fy)) = (self.cell(x), self.cell(y));
        let column = i + usize::from(fx * 2 > self.step);
        let row = j + usize::from(fy * 2 > self.step);
        let offset = self.first + self.size * self.size * 2 + row * self.size + column;
        i64::from(self.data[offset]) * PPM / 255
    }

    /// Distância à margem mais próxima. Negativa dentro de água.
    pub fn shore(&self, x: i64, y: i64) -> i64 {
        if !self.sea.is_empty() {
            let ((i, fx), (j, fy)) = (self.cell(x), self.cell(y));
            let at = |i: usize, j: usize| i64::from(self.sea[j * self.size + i]) * 1000;
            let mix = |a: i64, b: i64, f: i64| a + (b - a) / 1000 * f / (self.step / 1000);
            return mix(
                mix(at(i, j), at(i + 1, j), fx),
                mix(at(i, j + 1), at(i + 1, j + 1), fx),
                fy,
            );
        }
        let (x, y) = (x / 1000, y / 1000);
        self.water
            .iter()
            .map(|part| bank(part, x, y) * 1000)
            .min()
            .unwrap_or(i64::MAX)
    }

    /// Folga até à pedra ou à água mais próxima, ou até à terra para quem navega. Negativa no
    /// interior.
    pub fn clearance(&self, x: i64, y: i64) -> i64 {
        self.stones
            .iter()
            .map(|stone| hypot(x - stone.x, y - stone.y) - stone.radius)
            .min()
            .unwrap_or(i64::MAX)
            .min(if self.afloat {
                self.shore(x, y).saturating_neg()
            } else {
                self.shore(x, y)
            })
    }
}
