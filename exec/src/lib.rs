//! M12 experiment engine: specifications, planning, in-process execution, equivalence with the
//! canonical command lines, statistics, validity envelopes and numerical convergence checks.

pub mod converge;
pub mod domain;
pub mod engine;
pub mod equiv;
pub mod ground;
pub mod investigate;
pub mod investigation_status;
pub mod plan;
pub mod policy;
pub mod prng;
pub mod reconstruct;
pub mod report;
pub mod reservation;
pub mod sched;
pub mod search;
pub mod seeds;
pub mod signals;
pub mod spec;
pub mod stats;
