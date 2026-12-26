//! Os passos dos veículos anteriores não mudam. Os valores dos sete primeiros foram calculados com o
//! motor de 4ffeedd e os da Cabra, da Marmota e do Pelicano com o de e1fb8ea, antes da Cegonha. Só se
//! atualizam quando se quer mudar um veículo.
use super::WORLDS;
use super::flight::{self, Scenario};
use super::plane::{Plane, Seaplane};
use super::session::Mode;
use super::tests::parallel;
use super::vector::{Q, V};
use super::wheels::{Buggies, Buggy, Command};
use sha2::{Digest, Sha256};

const EXPECTED: [(Buggy, &str); 9] = [
    (
        Buggy::Lrv,
        "71e2b315be0dfadedfc4be868a9406b546282533ac16b20776119d8554c91004",
    ),
    (
        Buggy::Dune,
        "0a406cf406195e26aadd3f75a2face684e368eeed123168fcd15cebb617fbe11",
    ),
    (
        Buggy::Mula,
        "ede238dc0566f5692bedcdf792001dff1e169282ddcf9b7ea58b3a068bc17414",
    ),
    (
        Buggy::Lontra,
        "820ceea32358769972139b2f7022d87d9974794460019b369d482535b5931b59",
    ),
    (
        Buggy::Roaz,
        "65571b6116c8a2b8b112d6fd4aaef2a0546fbfccba716493cd5d0e6c27c2c86f",
    ),
    (
        Buggy::Garajau,
        "4441112a1d5654b1742b1564ec1c08ce1d761dc58300983ea553371162aa155d",
    ),
    (
        Buggy::Caranguejo,
        "08dcf5a68e4247180808f11bef604fb30a78ce907d4b5c3a5a410e4abd2f2893",
    ),
    (
        Buggy::Cabra,
        "dc957b72543656e520787b2605d1e487652049d5834dc7239c147226aacb5e43",
    ),
    (
        Buggy::Marmota,
        "3c32526b7078fdcb1051508d3dfe1c7d44a2913e97e9397045ef2d46e08bce85",
    ),
];

fn hex(sum: &[u8]) -> String {
    sum.iter().map(|b| format!("{b:02x}")).collect()
}

/// Autónomo com mudança de destino a meio, manual nos dois sentidos, assistido, falha de tração,
/// tombo e endireitamento.
fn trace(data: &'static [u8], kind: Buggy) -> Option<Vec<u8>> {
    let mut vehicle = Buggies::open(data, kind).ok()?;
    let start = vehicle.frame();
    let near = [start.place[0] as i32 / 2, start.place[1] as i32 / 2];
    let mut out = serde_json::to_vec(&start).unwrap();
    for tick in 0..760 {
        let (mode, steer, throttle) = match tick {
            0..200 => (Mode::Auto, 0, 0),
            200..260 => (Mode::Manual, 400, 700),
            260..320 => (Mode::Manual, 0, -1000),
            320..380 => (Mode::Manual, -600, -500),
            380..440 => (Mode::Assist, 300, 1000),
            440..600 => (Mode::Assist, 0, 0),
            _ => (Mode::Manual, 0, 0),
        };
        if tick == 600 {
            vehicle.attitude = Q::UPRIGHT.spin(V(0.0, 1.0, 0.0), 40.0);
            vehicle.place.2 += 1.0;
        }
        let command = Command {
            mode,
            steer,
            throttle,
            goal: if tick < 100 { start.goal } else { near },
            traction_loss: (150..200).contains(&tick) || (400..500).contains(&tick),
            right: tick == 720,
        };
        out.extend(serde_json::to_vec(&vehicle.advance(command).unwrap()).unwrap());
    }
    Some(out)
}

#[test]
fn earlier_vehicles_drive_exactly_as_before() {
    let found = parallel(&EXPECTED, |&(kind, _)| {
        let mut sum = Sha256::new();
        let mut worlds = 0;
        for (name, data) in WORLDS {
            if let Some(bytes) = trace(data, kind) {
                sum.update(name.as_bytes());
                sum.update(bytes);
                worlds += 1;
            }
        }
        assert!(worlds > 0, "{kind:?}");
        hex(&sum.finalize())
    });
    let changed: Vec<_> = EXPECTED
        .iter()
        .zip(&found)
        .filter(|((_, expected), found)| expected != found)
        .map(|((kind, _), found)| format!("{kind:?}: {found}"))
        .collect();
    assert!(changed.is_empty(), "{changed:#?}");
}

/// Hidroavião: autónomo com destino e vento, avaria e reparação, paragem, comando assistido e manual,
/// nos três arranques.
fn flown(scenario: Scenario, budget: Option<u32>) -> Vec<u8> {
    let data = super::world("ilhas").unwrap();
    let mut plane = Seaplane::open(data, Plane::Pelicano, scenario).unwrap();
    plane.budget = budget.unwrap_or(plane.budget);
    let start = plane.frame();
    let gate = plane.terrain.sea_gates[2];
    let mut out = serde_json::to_vec(&start).unwrap();
    for tick in 0..7_000 {
        let (mode, lean, lift) = match tick {
            0..3_600 => (Mode::Auto, [0, 0], 0),
            3_600..3_900 => (Mode::Assist, [500, -300], 800),
            3_900..4_100 => (Mode::Manual, [-300, 400], -200),
            _ => (Mode::Auto, [0, 0], 0),
        };
        let command = flight::Command {
            mode,
            lean,
            lift,
            turn: 0,
            legs: (3_950..4_000).contains(&tick),
            goal: if tick < 2_400 { gate } else { start.goal },
            exact: false,
            failure: (1_100..1_700).contains(&tick) || (4_800..5_100).contains(&tick),
            wind: tick >= 700,
            stop: tick == 3_000 || tick == 5_600,
        };
        out.extend(serde_json::to_vec(&plane.advance(command).unwrap()).unwrap());
    }
    out
}

// Livre e Descida mudaram quando o planeamento na água passou a ser repartido por passos: o avião
// espera um ou mais passos antes de partir, e esses passos levam `planning`. Com orçamento
// ilimitado dão os valores anteriores, verificados mais abaixo.
const FLOWN: [(Scenario, &str); 3] = [
    (
        Scenario::Livre,
        "9b4b57ffc26e1219a7a697b5b8a3f099be55be8e9c9008d3b4a7a2b6a3d05f36",
    ),
    (
        Scenario::Salto,
        "645228c895a3bc5e0f0bb84dfe03e0ceac4bf2f530e5d7b5b76d7990963182ed",
    ),
    (
        Scenario::Descida,
        "ee7c5858f9fdc40ec09956cce08acbbca8a4fd673425b642e57da2ebccb28bbb",
    ),
];

#[test]
fn the_floatplane_flies_exactly_as_before() {
    let found = parallel(&FLOWN, |&(scenario, _)| {
        hex(&Sha256::digest(flown(scenario, None)))
    });
    let changed: Vec<_> = FLOWN
        .iter()
        .zip(&found)
        .filter(|((_, expected), found)| expected != found)
        .map(|((kind, _), found)| format!("{kind:?}: {found}"))
        .collect();
    assert!(changed.is_empty(), "{changed:#?}");
}

/// Os valores de antes de o planeamento na água ser repartido por passos.
const UNSLICED: [(Scenario, &str); 3] = [
    (
        Scenario::Livre,
        "cf7272bbbf109b99d460bb07d60ccef0059de0c170407812512b514596d2adff",
    ),
    (
        Scenario::Salto,
        "645228c895a3bc5e0f0bb84dfe03e0ceac4bf2f530e5d7b5b76d7990963182ed",
    ),
    (
        Scenario::Descida,
        "3102c9f58664afa32c2c2ce99382f13a2e07ea5bbf575481c0c7fd8c0b596b30",
    ),
];

#[test]
fn with_an_unlimited_budget_the_floatplane_flies_as_before_the_slicing() {
    let found = parallel(&UNSLICED, |&(scenario, _)| {
        hex(&Sha256::digest(flown(scenario, Some(u32::MAX))))
    });
    for ((scenario, expected), found) in UNSLICED.iter().zip(&found) {
        assert_eq!(found, expected, "{scenario:?}");
    }
}
