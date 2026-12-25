//! Proteção comum às áreas de trabalho Rust. Todas as posições são módulo 2^64.
//! A posição inicial precede a primeira palavra. O misturador recebe o estado
//! já incrementado, mesmo quando serve apenas para derivar uma semente.

/// A execução real permanece suspensa em todas as interfaces Rust.
pub const EXECUTION_SUSPENDED: &str =
    "execution suspended: no approved stream allocation for this build";

pub fn check_execution() -> Result<(), &'static str> {
    Err(EXECUTION_SUSPENDED)
}

pub const GOLDEN: u64 = 0x9E37_79B9_7F4A_7C15;
const INVERSE: u64 = 0xF1DE_83E1_9937_733D;
const MAX_SOURCE: u64 = 13;
const MAX_WORDS: u64 = 4_000_000;
const OVERLAP: &str = "O pedido sobrepõe-se a posições protegidas ou já expostas.";
const WITHHELD: &str = "Geração bloqueada. Esta versão não conhece todas as posições reservadas e não pode aprovar nenhuma.";

// Inclui as reservas terrestres, os intervalos M10, M13 e M14, ambos os
// candidatos G3 e uma cobertura conservadora dos ensaios da revisão 05.
// O inventário de exposições continua incompleto. Nenhum intervalo sintético
// ou de desenvolvimento tem autorização implícita.
const PRODUCTION: Policy = Policy {
    excluded: &[
        (0, 0),
        (100, 129),
        (201, 212),
        (2_000, 2_029),
        (3_000, 3_099),
        (6_000, 6_099),
        (7_349, 7_349),
        (18_265, 18_265),
        (29_581, 29_581),
        (32_000, 32_029),
        (33_500, 33_529),
        (41_212, 41_212),
        (42_016, 42_016),
        (43_000, 43_029),
        (44_000, 44_999),
        (47_000, 47_019),
        (50_000, 59_999),
        (80_904, 80_983),
        (81_000, 81_999),
        (83_017, 83_017),
        (90_000, 262_143),
        (318_604, 318_604),
        (407_753, 407_753),
        (536_218, 536_218),
        (672_941, 672_941),
        (794_306, 794_306),
        (921_685, 921_685),
        (20_261_123, 20_261_123),
    ],
    // O código público não inclui todas as reservas. Sem elas não pode provar que uma
    // janela está livre, por isso recusa todas, com ou sem aprovação. Só um inventário
    // completo, revisto fora desta árvore, permite retirar esta marca.
    withheld: true,
    future: None,
    approved: &[],
};

#[derive(Clone, Copy)]
struct Window {
    state: u64,
    words: u64,
}

struct Policy<'a> {
    excluded: &'a [(u64, u64)],
    /// Há posições reservadas que esta política não enumera.
    withheld: bool,
    future: Option<(u64, u64)>,
    approved: &'a [Window],
}

fn initial(seed: u64, source: u64) -> u64 {
    seed ^ source.wrapping_mul(GOLDEN)
}

fn position(seed: u64, source: u64) -> u64 {
    initial(seed, source).wrapping_mul(INVERSE)
}

// Os dois intervalos começam na posição seguinte ao estado inicial.
// Há interseção se o início de um estiver dentro do outro, mesmo após a volta.
fn overlaps(a: u64, n: u64, b: u64, m: u64) -> bool {
    b.wrapping_sub(a) < n || a.wrapping_sub(b) < m
}

impl Policy<'_> {
    fn check(&self, request: Window) -> Result<(), &'static str> {
        if !(1..=MAX_WORDS).contains(&request.words) {
            return Err("Comprimento de fluxo inválido ou superior ao limite.");
        }
        let start = request.state.wrapping_mul(INVERSE);
        let conflicts = |seed| {
            (0..=MAX_SOURCE).any(|s| overlaps(start, request.words, position(seed, s), MAX_WORDS))
        };
        for &(low, high) in self.excluded.iter().chain(self.future.iter()) {
            if low > high {
                return Err("Intervalo protegido inválido.");
            }
            if (low..=high).any(conflicts) {
                return Err(OVERLAP);
            }
        }
        if self.withheld {
            return Err(WITHHELD);
        }
        self.future.ok_or(
            "Geração bloqueada até à definição da reserva futura do G3 e à revisão das exposições.",
        )?;
        let covered = self.approved.iter().any(|w| {
            let offset = start.wrapping_sub(w.state.wrapping_mul(INVERSE));
            w.words <= MAX_WORDS
                && offset
                    .checked_add(request.words)
                    .is_some_and(|n| n <= w.words)
        });
        if !covered || self.excluded.is_empty() {
            return Err("A geração não tem autorização para estas posições.");
        }
        Ok(())
    }

    fn before_mix<T>(&self, state: u64, mix: impl FnOnce(u64) -> T) -> Result<T, &'static str> {
        self.check(Window {
            state: state.wrapping_sub(GOLDEN),
            words: 1,
        })?;
        Ok(mix(state))
    }
}

/// Verifica o intervalo completo de um estado bruto, incluindo estados derivados.
pub fn check_state(state: u64, words: u64) -> Result<(), &'static str> {
    PRODUCTION.check(Window { state, words })
}

pub fn check_stream(seed: u64, source: u64, words: u64) -> Result<(), &'static str> {
    if source > MAX_SOURCE {
        return Err("Fonte de aleatoriedade desconhecida.");
    }
    check_state(initial(seed, source), words)
}

/// Limite conservador antes de preparar um ensaio com várias fontes.
pub fn check_seed(seed: u64) -> Result<(), &'static str> {
    (0..=MAX_SOURCE).try_for_each(|source| check_stream(seed, source, MAX_WORDS))
}

/// Recusa operações sem prova prévia de todas as posições derivadas, incluindo
/// as tentativas adicionais da amostragem por rejeição.
pub fn check_derivation() -> Result<(), &'static str> {
    Err("Geração bloqueada. As posições de todas as derivações têm de ser validadas previamente.")
}

/// O XorShift64* usa outra recorrência. A prova de separação do SplitMix64 não se aplica.
pub fn check_xorshift() -> Result<(), &'static str> {
    Err("Geração XorShift64* bloqueada até à validação dos fluxos terrestres.")
}

/// Único misturador, incluindo a derivação direta sem incremento.
pub fn mix(state: u64) -> Result<u64, &'static str> {
    PRODUCTION.before_mix(state, |mut z| {
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    })
}

/// O estado só avança depois de a proteção aceitar a posição.
pub fn advance(state: &mut u64) -> Result<u64, &'static str> {
    let next = state.wrapping_add(GOLDEN);
    let value = mix(next)?;
    *state = next;
    Ok(value)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    const SYNTHETIC: Policy = Policy {
        excluded: &[(10, 10)],
        withheld: false,
        future: Some((20, 20)),
        approved: &[Window {
            state: 30,
            words: 4,
        }],
    };

    #[test]
    fn arithmetic_only() {
        assert_eq!(GOLDEN.wrapping_mul(INVERSE), 1);
        assert_eq!(position(0, 13), 13);
        assert_eq!(position(44_000, 1).wrapping_add(2), position(42_016, 3));
        assert_eq!(position(44_804, 10).wrapping_add(2), position(41_212, 12));
        let base = u64::MAX - 1;
        assert!(overlaps(base, 4, 1, 1));
        assert!(!overlaps(base, 4, 2, 1));
        assert!(overlaps(1, 1, base, 4));
        assert!(!overlaps(2, 1, base, 4));
        assert!(!overlaps(100, 4, 104, 3));
        assert!(overlaps(100, 4, 103, 3));
    }

    #[test]
    fn protected_positions_precede_any_approval() {
        assert_eq!(position(42_879, 7).wrapping_add(2), position(57_515, 9));
        assert_eq!(check_stream(42_879, 7, 3), Err(OVERLAP));
        let fixture = Policy {
            excluded: &[(57_515, 57_515)],
            ..SYNTHETIC
        };
        let request = Window {
            state: initial(42_879, 7),
            words: 3,
        };
        let policy = Policy {
            approved: &[request],
            ..fixture
        };
        assert_eq!(
            policy.check(Window {
                words: 2,
                ..request
            }),
            Ok(())
        );
        assert_eq!(policy.check(request), Err(OVERLAP));
        let calls = Cell::new(0);
        let finalizer_input = request.state.wrapping_add(GOLDEN.wrapping_mul(3));
        assert_eq!(
            policy.before_mix(finalizer_input, |_| calls.set(1)),
            Err(OVERLAP)
        );
        assert_eq!(calls.get(), 0);
    }

    #[test]
    fn a_withheld_reservation_refuses_every_window_even_when_approved() {
        assert_eq!(PRODUCTION.future, None);
        assert!(PRODUCTION.withheld && PRODUCTION.approved.is_empty());
        let request = SYNTHETIC.approved[0];
        assert_eq!(SYNTHETIC.check(request), Ok(()));
        // Definir a reserva futura e aprovar a janela não chega.
        for policy in [
            Policy {
                withheld: true,
                ..SYNTHETIC
            },
            Policy {
                future: SYNTHETIC.future,
                approved: SYNTHETIC.approved,
                ..PRODUCTION
            },
        ] {
            assert_eq!(policy.check(request), Err(WITHHELD));
            let calls = Cell::new(0);
            let input = request.state.wrapping_add(GOLDEN);
            assert_eq!(policy.before_mix(input, |_| calls.set(1)), Err(WITHHELD));
            assert_eq!(calls.get(), 0);
        }
        // As posições públicas continuam a ser recusadas primeiro e pelo seu motivo.
        assert_eq!(check_stream(44_000, 1, 1), Err(OVERLAP));
        assert_eq!(check_stream(5_000_000, 0, 1), Err(WITHHELD));
    }

    #[test]
    fn aliases_include_direct_and_last_source() {
        for seed in [10, 20] {
            for source in [0, 1, 12, 13] {
                let state = initial(seed, source).wrapping_sub(GOLDEN);
                let request = Window { state, words: 2 };
                let policy = Policy {
                    approved: &[request],
                    ..SYNTHETIC
                };
                assert_eq!(policy.check(request), Err(OVERLAP));
            }
        }
        let request = Window {
            state: initial(42_016, 3),
            words: 1,
        };
        let policy = Policy {
            excluded: &[(44_000, 44_000)],
            approved: &[request],
            ..SYNTHETIC
        };
        assert_eq!(policy.check(request), Err(OVERLAP));
    }

    #[test]
    fn missing_inventory_and_unapproved_windows_never_call_the_generator() {
        let calls = Cell::new(0);
        let fake = |_| calls.set(calls.get() + 1);
        let missing = Policy {
            future: None,
            ..SYNTHETIC
        };
        for policy in [&missing, &PRODUCTION] {
            assert!(policy.before_mix(30u64.wrapping_add(GOLDEN), fake).is_err());
        }
        assert!(SYNTHETIC.before_mix(30, fake).is_err());
        assert!(
            SYNTHETIC
                .before_mix(30u64.wrapping_add(GOLDEN.wrapping_mul(5)), fake)
                .is_err()
        );
        assert_eq!(calls.get(), 0);
        for k in 1..=4 {
            SYNTHETIC
                .before_mix(30u64.wrapping_add(GOLDEN.wrapping_mul(k)), fake)
                .unwrap();
        }
        assert_eq!(calls.get(), 4);
    }

    #[test]
    fn rejects_invalid_lengths_sources_and_unassigned_seeds() {
        for words in [0, MAX_WORDS + 1, u64::MAX] {
            assert!(SYNTHETIC.check(Window { state: 30, words }).is_err());
        }
        assert!(
            SYNTHETIC
                .check(Window {
                    state: 30,
                    words: 5
                })
                .is_err()
        );
        assert!(check_stream(30, 14, 1).is_err());
        assert!(check_seed(5_000_000).is_err());
        assert!(check_xorshift().is_err());
    }
}
