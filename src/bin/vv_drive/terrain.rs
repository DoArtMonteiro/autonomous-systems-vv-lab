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
        };
        Self::assemble(data, 14, &header)
    }

    fn world(data: &'static [u8]) -> Result<Self, &'static str> {
        let text = header(data).ok_or(INVALID)?;
        let mut header: Header = serde_json::from_slice(text).map_err(|_| INVALID)?;
        if header.water.is_empty() {
            let mut all: std::collections::BTreeMap<String, Extra> =
                serde_json::from_str(POINTS).map_err(|_| INVALID)?;
            header.water = all.remove(&header.name).unwrap_or_default().water;
        }
        Self::assemble(data, 8 + text.len(), &header)
    }

    fn assemble(data: &'static [u8], first: usize, header: &Header) -> Result<Self, &'static str> {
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
        Ok(Self {
            data,
            first,
            size,
            step: header.step_mm * 1000,
            unit: header.unit_um,
            stones,
            water: header.water.clone(),
            gravity,
            pace: (gravity * PPM / REFERENCE_GRAVITY).min(PPM),
            limit: header.limit_mm * 1000,
            soil: Soil {
                grip: header.grip.map(|v| v * 1000),
                rolling: header.rolling.map(|v| v * 1000),
            },
            start: (x * 1000, y * 1000, yaw * 1000),
            goal: header.goal,
        })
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

    /// Altura em micrómetros. A diagonal de cada célula coincide com a malha do Godot.
    pub fn height(&self, x: i64, y: i64) -> i64 {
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
        let (x, y) = (x / 1000, y / 1000);
        self.water
            .iter()
            .map(|[ax, ay, bx, by, radius]| {
                let (dx, dy) = (bx - ax, by - ay);
                let long = (dx * dx + dy * dy).max(1);
                let along = ((x - ax) * dx + (y - ay) * dy).clamp(0, long);
                // A divisão fica para o fim: o troço tem no máximo alguns quilómetros.
                let part = along * 1_000_000 / long;
                let (cx, cy) = (ax + dx * part / 1_000_000, ay + dy * part / 1_000_000);
                (hypot(x - cx, y - cy) - radius) * 1000
            })
            .min()
            .unwrap_or(i64::MAX)
    }

    /// Folga até à pedra ou à água mais próxima. Negativa no interior.
    pub fn clearance(&self, x: i64, y: i64) -> i64 {
        self.stones
            .iter()
            .map(|stone| hypot(x - stone.x, y - stone.y) - stone.radius)
            .min()
            .unwrap_or(i64::MAX)
            .min(self.shore(x, y))
    }
}
