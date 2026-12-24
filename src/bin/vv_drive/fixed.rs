//! Aritmética inteira do modelo de condução. Comprimentos em micrómetros, ângulos em
//! microgradus (10^-6 grau) e razões em partes por milhão.

pub const PPM: i64 = 1_000_000;
pub const TURN: i64 = 360 * PPM;

const SINE: [i64; 91] = [
    0, 17_452, 34_899, 52_336, 69_756, 87_156, 104_528, 121_869, 139_173, 156_434, 173_648,
    190_809, 207_912, 224_951, 241_922, 258_819, 275_637, 292_372, 309_017, 325_568, 342_020,
    358_368, 374_607, 390_731, 406_737, 422_618, 438_371, 453_990, 469_472, 484_810, 500_000,
    515_038, 529_919, 544_639, 559_193, 573_576, 587_785, 601_815, 615_661, 629_320, 642_788,
    656_059, 669_131, 681_998, 694_658, 707_107, 719_340, 731_354, 743_145, 754_710, 766_044,
    777_146, 788_011, 798_636, 809_017, 819_152, 829_038, 838_671, 848_048, 857_167, 866_025,
    874_620, 882_948, 891_007, 898_794, 906_308, 913_545, 920_505, 927_184, 933_580, 939_693,
    945_519, 951_057, 956_305, 961_262, 965_926, 970_296, 974_370, 978_148, 981_627, 984_808,
    987_688, 990_268, 992_546, 994_522, 996_195, 997_564, 998_630, 999_391, 999_848, 1_000_000,
];

/// Seno em partes por milhão, com interpolação linear entre graus inteiros.
pub fn sin(angle: i64) -> i64 {
    let angle = angle.rem_euclid(TURN);
    let half = angle % (TURN / 2);
    let quarter = half.min(TURN / 2 - half);
    let index = (quarter / PPM) as usize;
    let lower = SINE[index];
    let upper = SINE.get(index + 1).copied().unwrap_or(lower);
    let value = lower + (upper - lower) * (quarter % PPM) / PPM;
    if angle == half { value } else { -value }
}

pub fn cos(angle: i64) -> i64 {
    sin(angle + TURN / 4)
}

pub fn hypot(a: i64, b: i64) -> i64 {
    (a * a + b * b).isqrt()
}

/// Diferença angular no intervalo [-180°, 180°[.
pub fn wrap(angle: i64) -> i64 {
    (angle + TURN / 2).rem_euclid(TURN) - TURN / 2
}

/// Rumo de um vetor, com 0 a norte e sentido horário. Pesquisa binária sobre o seno.
pub fn bearing(east: i64, north: i64) -> i64 {
    let length = hypot(east, north);
    if length == 0 {
        return 0;
    }
    let ratio = east.abs().min(north.abs()) * PPM / length;
    let (mut low, mut high) = (0, 45 * PPM);
    while high - low > 1 {
        let mid = (low + high) / 2;
        if sin(mid) < ratio {
            low = mid;
        } else {
            high = mid;
        }
    }
    let acute = if east.abs() < north.abs() {
        high
    } else {
        TURN / 4 - high
    };
    match (east >= 0, north >= 0) {
        (true, true) => acute,
        (true, false) => TURN / 2 - acute,
        (false, false) => TURN / 2 + acute,
        (false, true) => (TURN - acute) % TURN,
    }
}

pub fn approach(value: i64, target: i64, step: i64) -> i64 {
    value + (target - value).clamp(-step, step)
}
