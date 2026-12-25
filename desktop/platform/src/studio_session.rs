//! Reprodução de amostras registadas, com relógio lógico e estado por sessão.

pub const MAX_FRAMES: usize = 12_000;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Sample {
    pub x: i32,
    pub y: i32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Frame {
    pub sequence: u32,
    pub logical_ms: u64,
    pub sample: Sample,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum End {
    Closed,
    Cancelled,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    InvalidRecording,
    Order,
    End,
    Finished,
    Suspended(&'static str),
    Unavailable,
}

#[derive(Debug)]
pub struct Session {
    samples: Box<[Sample]>,
    step_ms: u32,
    cursor: u32,
    end: Option<End>,
}

impl Session {
    pub fn recorded(samples: &[Sample], step_ms: u32) -> Result<Self, Error> {
        if samples.is_empty() || samples.len() > MAX_FRAMES || step_ms == 0 {
            return Err(Error::InvalidRecording);
        }
        Ok(Self {
            samples: samples.into(),
            step_ms,
            cursor: 0,
            end: None,
        })
    }

    pub fn real() -> Result<Self, Error> {
        crate::stream_guard::check_execution().map_err(Error::Suspended)?;
        Err(Error::Unavailable)
    }

    /// O primeiro pedido tem sequência 1. Uma repetição devolve a mesma amostra.
    pub fn step(&mut self, sequence: u32) -> Result<Frame, Error> {
        if self.end.is_some() {
            return Err(Error::Finished);
        }
        if sequence == 0 || sequence > self.cursor + 1 {
            return Err(Error::Order);
        }
        let sample = *self.samples.get(sequence as usize - 1).ok_or(Error::End)?;
        self.cursor = self.cursor.max(sequence);
        Ok(Frame {
            sequence,
            logical_ms: u64::from(sequence - 1) * u64::from(self.step_ms),
            sample,
        })
    }

    pub fn finish(&mut self, reason: End) -> Result<(), Error> {
        match self.end {
            Some(previous) if previous != reason => Err(Error::Finished),
            _ => {
                self.end = Some(reason);
                Ok(())
            }
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    const A: Sample = Sample { x: 4, y: 7 };
    const B: Sample = Sample { x: 5, y: 9 };
    #[test]
    fn playback_orders_retries_and_bounds_history() {
        let mut s = Session::recorded(&[A, B], 10).unwrap();
        assert_eq!(s.step(2), Err(Error::Order));
        let first = s.step(1).unwrap();
        assert_eq!(first.logical_ms, 0);
        assert_eq!(s.step(2).unwrap().logical_ms, 10);
        assert_eq!(s.step(1), Ok(first));
        assert_eq!(s.step(2).unwrap().sample, B);
        assert_eq!(s.step(1), Ok(first));
        assert_eq!(s.step(3), Err(Error::End));
        assert_eq!(s.finish(End::Closed), Ok(()));
        assert_eq!(s.finish(End::Closed), Ok(()));
        assert_eq!(s.step(2), Err(Error::Finished));
        assert_eq!(s.finish(End::Cancelled), Err(Error::Finished));
    }
    #[test]
    fn rejects_invalid_sessions_and_cancels_before_first_step() {
        assert!(Session::recorded(&[], 1).is_err());
        assert!(Session::recorded(&[A], 0).is_err());
        assert!(Session::recorded(&vec![A; MAX_FRAMES + 1], 1).is_err());
        let mut s = Session::recorded(&[A], 1).unwrap();
        assert_eq!(s.step(0), Err(Error::Order));
        s.finish(End::Cancelled).unwrap();
        assert_eq!(s.finish(End::Cancelled), Ok(()));
        assert_eq!(s.step(1), Err(Error::Finished));
        assert!(
            matches!(Session::real(),Err(Error::Suspended(reason)) if reason == crate::stream_guard::EXECUTION_SUSPENDED)
        );
    }
}
