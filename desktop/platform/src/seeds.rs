//! Seed guard. The platform refuses a protected seed before any host process starts; each host
//! refuses it again (defence in depth), so neither layer alone is the only barrier.

use crate::contract::SeedPolicy;

/// What any run or replay needs: the domain's own policy and the authorisation of the streams
/// that the seed would open.
pub fn check_seed(policy: &SeedPolicy, seed: u64) -> Result<(), String> {
    check_range(policy, seed)?;
    crate::stream_guard::check_seed(seed)?;
    Ok(())
}

/// The domain's own policy alone: its seed range and its protected ranges. It says nothing about
/// random streams, so it is only for what draws no word: saving a scenario and packaging a stored
/// run without recomputing it.
pub fn check_range(policy: &SeedPolicy, seed: u64) -> Result<(), String> {
    if seed < policy.min || seed > policy.max {
        return Err(format!(
            "seed {seed} is outside the range of this domain ({} to {})",
            policy.min, policy.max
        ));
    }
    for range in &policy.protected {
        if (range.start..=range.end).contains(&seed) {
            return Err(format!(
                "seed {seed} is protected ({} to {}): {}",
                range.start, range.end, range.reason
            ));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::contract::ProtectedRange;

    fn policy() -> SeedPolicy {
        SeedPolicy {
            min: 0,
            max: 10_000,
            protected: vec![ProtectedRange {
                start: 3000,
                end: 3099,
                reason: "evaluation".into(),
            }],
        }
    }

    #[test]
    fn refuses_both_ends_of_a_protected_range_and_accepts_neighbours() {
        let p = policy();
        assert!(check_seed(&p, 3000).is_err());
        assert!(check_seed(&p, 3099).is_err());
        assert!(check_seed(&p, 2999).is_ok());
        assert!(check_seed(&p, 3100).is_ok());
    }

    #[test]
    fn the_domain_policy_alone_refuses_protected_and_out_of_range_seeds() {
        let p = policy();
        for seed in [3000, 3099, 10_001] {
            assert!(check_range(&p, seed).is_err(), "{seed}");
        }
        for seed in [2999, 3100] {
            assert!(check_range(&p, seed).is_ok(), "{seed}");
            // What runs or replays also asks for the streams, whatever they answer.
            assert_eq!(
                check_seed(&p, seed),
                crate::stream_guard::check_seed(seed).map_err(String::from)
            );
        }
    }

    #[test]
    fn refuses_seeds_outside_the_domain_range() {
        assert!(check_seed(&policy(), 10_001).is_err());
    }
}
