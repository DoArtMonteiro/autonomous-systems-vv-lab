use autonomous_systems_vv_lab::controller::{ControllerInput, choose_action};
use autonomous_systems_vv_lab::model::{
    Bounds, Heading, MissionState, ObservedTelemetry, Point, SafetyState,
};
use serde::{Deserialize, Serialize, Serializer};

const BOUNDS: Bounds = Bounds {
    min_x_mm: 0,
    max_x_mm: 10000,
    min_y_mm: 0,
    max_y_mm: 10000,
};
const STEP_MM: i32 = 100;
const TICKS_PER_SECOND: i32 = 10;
const MAX_FORWARD_MM_S: i32 = 2000;
const MAX_REVERSE_MM_S: i32 = 1000;
const ACCELERATION_MM_S_PER_TICK: i32 = 250;
const BRAKING_MM_S_PER_TICK: i32 = 500;
const COASTING_MM_S_PER_TICK: i32 = 125;
const FULL_TURN_MDEG: i32 = 360_000;
const QUARTER_TURN_MDEG: i32 = FULL_TURN_MDEG / 4;
const MIN_TURN_RADIUS_MM: i32 = 350;
const MDEG_PER_RADIAN: i32 = 57_295;
const SINE_SCALE: i32 = 1000;
const SINE_INTERVAL_MDEG: i32 = 15_000;
const QUARTER_SINE: [i32; 7] = [0, 259, 500, 707, 866, 966, SINE_SCALE];
pub const MAX_TICKS: u32 = 9000;

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Mode {
    Manual,
    Assist,
    Auto,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Command {
    mode: Mode,
    dx: i32,
    dy: i32,
    goal_x: i32,
    goal_y: i32,
    traction_loss: bool,
}

#[derive(Serialize)]
pub struct Frame {
    pub tick: u32,
    x: i32,
    y: i32,
    goal_x: i32,
    goal_y: i32,
    mode: Mode,
    traction_loss: bool,
    requested_heading: Option<Heading>,
    heading: Option<Heading>,
    #[serde(rename = "yaw_deg", serialize_with = "serialize_yaw")]
    yaw_mdeg: i32,
    speed_mm_s: i32,
    distance_mm: i32,
}

struct Motion {
    position: Point,
    yaw_mdeg: i32,
    speed_mm_s: i32,
    requested_heading: Option<Heading>,
    distance_mm: i32,
}

fn serialize_yaw<S: Serializer>(yaw_mdeg: &i32, serializer: S) -> Result<S::Ok, S::Error> {
    serializer.serialize_i32(yaw_mdeg / 1000)
}

impl Default for Frame {
    fn default() -> Self {
        Self {
            tick: 0,
            x: 1000,
            y: 1000,
            goal_x: 8000,
            goal_y: 8000,
            mode: Mode::Manual,
            traction_loss: false,
            requested_heading: None,
            heading: None,
            yaw_mdeg: 0,
            speed_mm_s: 0,
            distance_mm: 0,
        }
    }
}

impl Frame {
    pub fn advance(&self, command: Command) -> Result<Self, &'static str> {
        let target = Point {
            x_mm: command.goal_x,
            y_mm: command.goal_y,
        };
        if self.tick >= MAX_TICKS
            || !BOUNDS.contains(target)
            || !(-1..=1).contains(&command.dx)
            || !(-1..=1).contains(&command.dy)
        {
            return Err("Comando fora dos limites.");
        }
        let position = Point {
            x_mm: self.x,
            y_mm: self.y,
        };
        let motion = match command.mode {
            Mode::Auto => self.guided_motion(position, target),
            Mode::Assist if command.dx == 0 && command.dy == 0 => {
                self.guided_motion(position, target)
            }
            _ => self.manual_motion(position, command.dx, command.dy),
        };
        let applied = !command.traction_loss && BOUNDS.contains(motion.position);
        let next = if applied { motion.position } else { position };
        Ok(Self {
            tick: self.tick + 1,
            x: next.x_mm,
            y: next.y_mm,
            goal_x: target.x_mm,
            goal_y: target.y_mm,
            mode: command.mode,
            traction_loss: command.traction_loss,
            requested_heading: motion.requested_heading,
            heading: movement_heading(next.x_mm - position.x_mm, next.y_mm - position.y_mm),
            yaw_mdeg: if applied {
                motion.yaw_mdeg
            } else {
                self.yaw_mdeg
            },
            speed_mm_s: if applied { motion.speed_mm_s } else { 0 },
            distance_mm: if applied { motion.distance_mm } else { 0 },
        })
    }

    fn manual_motion(&self, position: Point, steering: i32, throttle: i32) -> Motion {
        let speed_mm_s = manual_speed(self.speed_mm_s, throttle);
        let travel_mm = speed_mm_s / TICKS_PER_SECOND;
        // A marcha-atrás inverte o sentido de rotação do veículo.
        let yaw_delta = steering * travel_mm * MDEG_PER_RADIAN / MIN_TURN_RADIUS_MM;
        let mid_yaw = self.yaw_mdeg + yaw_delta / 2;
        let dx = projected_distance(travel_mm, mid_yaw);
        let dy = projected_distance(travel_mm, mid_yaw + QUARTER_TURN_MDEG);
        Motion {
            position: Point {
                x_mm: position.x_mm + dx,
                y_mm: position.y_mm + dy,
            },
            yaw_mdeg: (self.yaw_mdeg + yaw_delta).rem_euclid(FULL_TURN_MDEG),
            speed_mm_s,
            requested_heading: movement_heading(dx, dy),
            distance_mm: travel_mm.abs(),
        }
    }

    fn guided_motion(&self, position: Point, target: Point) -> Motion {
        let observed = ObservedTelemetry {
            position,
            sample_tick: self.tick,
            age_ticks: 0,
            base_confidence_permille: 1000,
            confidence_permille: 1000,
            fresh: true,
        };
        let requested = choose_action(&ControllerInput {
            mission_state: MissionState::Running,
            safety_state: SafetyState::Nominal,
            observed: Some(&observed),
            target: Some(target),
            step_mm: STEP_MM.min(
                (target.x_mm - self.x)
                    .abs()
                    .max((target.y_mm - self.y).abs()),
            ),
            bounds: &BOUNDS,
            confidence_threshold_permille: 500,
        });
        let Some(heading) = requested.heading else {
            return Motion {
                position,
                yaw_mdeg: self.yaw_mdeg,
                speed_mm_s: 0,
                requested_heading: None,
                distance_mm: 0,
            };
        };
        let yaw_mdeg = cardinal_yaw(heading);
        let entry_speed = if self.yaw_mdeg == yaw_mdeg {
            self.speed_mm_s
        } else {
            0
        };
        let speed_mm_s =
            manual_speed(entry_speed, 1).clamp(0, requested.distance_mm * TICKS_PER_SECOND);
        let distance_mm = speed_mm_s / TICKS_PER_SECOND;
        Motion {
            position: position.translated(heading, distance_mm),
            yaw_mdeg,
            speed_mm_s,
            requested_heading: Some(heading),
            distance_mm,
        }
    }
}

fn manual_speed(speed_mm_s: i32, throttle: i32) -> i32 {
    let (target_speed, rate) = match throttle {
        0 => (0, COASTING_MM_S_PER_TICK),
        direction if speed_mm_s.signum() == -direction => (0, BRAKING_MM_S_PER_TICK),
        1 => (MAX_FORWARD_MM_S, ACCELERATION_MM_S_PER_TICK),
        _ => (-MAX_REVERSE_MM_S, ACCELERATION_MM_S_PER_TICK),
    };
    speed_mm_s + (target_speed - speed_mm_s).clamp(-rate, rate)
}

fn projected_distance(distance: i32, yaw_mdeg: i32) -> i32 {
    let angle = yaw_mdeg.rem_euclid(FULL_TURN_MDEG);
    let half_turn = angle % (2 * QUARTER_TURN_MDEG);
    let quarter_angle = half_turn.min(2 * QUARTER_TURN_MDEG - half_turn);
    let sample = (quarter_angle / SINE_INTERVAL_MDEG) as usize;
    let fraction = quarter_angle % SINE_INTERVAL_MDEG;
    let lower = QUARTER_SINE[sample];
    let upper = QUARTER_SINE.get(sample + 1).copied().unwrap_or(lower);
    let sine = lower + (upper - lower) * fraction / SINE_INTERVAL_MDEG;
    let signed = if angle == half_turn { sine } else { -sine };
    let scaled = distance * signed;
    (scaled + scaled.signum() * (SINE_SCALE / 2)) / SINE_SCALE
}

fn cardinal_yaw(heading: Heading) -> i32 {
    QUARTER_TURN_MDEG
        * match heading {
            Heading::North => 0,
            Heading::East => 1,
            Heading::South => 2,
            Heading::West => 3,
        }
}

fn movement_heading(dx: i32, dy: i32) -> Option<Heading> {
    match (dx, dy) {
        (0, 0) => None,
        (x, y) if x.abs() >= y.abs() => Some(if x > 0 { Heading::East } else { Heading::West }),
        (_, y) => Some(if y > 0 {
            Heading::North
        } else {
            Heading::South
        }),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn command(mode: Mode) -> Command {
        Command {
            mode,
            dx: 0,
            dy: 0,
            goal_x: 1007,
            goal_y: 1000,
            traction_loss: false,
        }
    }

    #[test]
    fn refuses_seed_and_partial_commands() {
        let extra = r#"{"mode":"manual","dx":0,"dy":0,"goal_x":1,"goal_y":2,"traction_loss":false,"seed":0}"#;
        assert!(serde_json::from_str::<Command>(extra).is_err());
        assert!(serde_json::from_str::<Command>(r#"{"mode":"auto"}"#).is_err());
    }

    #[test]
    fn rejects_invalid_world_input_and_exhausted_session() {
        assert!(
            Frame::default()
                .advance(Command {
                    goal_x: -1,
                    ..command(Mode::Manual)
                })
                .is_err()
        );
        assert!(
            Frame {
                tick: MAX_TICKS,
                ..Frame::default()
            }
            .advance(command(Mode::Manual))
            .is_err()
        );
    }

    #[test]
    fn manual_turns_relative_to_yaw_and_coasts() {
        let initial = Frame::default();
        let first = initial
            .advance(Command {
                dx: 1,
                dy: 1,
                ..command(Mode::Manual)
            })
            .unwrap();
        let coasting = first.advance(command(Mode::Manual)).unwrap();
        assert!(first.x > initial.x && first.y > initial.y);
        assert!(first.yaw_mdeg > 0);
        assert!(coasting.y > first.y && coasting.speed_mm_s < first.speed_mm_s);
        assert_eq!(coasting.yaw_mdeg, first.yaw_mdeg);

        let reverse = initial
            .advance(Command {
                dx: 1,
                dy: -1,
                ..command(Mode::Manual)
            })
            .unwrap();
        assert!(reverse.y < initial.y);
        assert!(reverse.yaw_mdeg > FULL_TURN_MDEG - QUARTER_TURN_MDEG);
        assert!(reverse.speed_mm_s < 0);
    }

    #[test]
    fn traction_loss_stops_the_vehicle_and_recovery_ramps_speed() {
        let throttle = || Command {
            dy: 1,
            ..command(Mode::Manual)
        };
        let driving = Frame::default()
            .advance(throttle())
            .unwrap()
            .advance(throttle())
            .unwrap();
        let stopped = driving
            .advance(Command {
                traction_loss: true,
                ..throttle()
            })
            .unwrap();
        assert_eq!((stopped.x, stopped.y), (driving.x, driving.y));
        assert_eq!(stopped.requested_heading, Some(Heading::North));
        assert_eq!(stopped.heading, None);
        assert_eq!(stopped.speed_mm_s, 0);

        let recovered = stopped.advance(throttle()).unwrap();
        assert!(recovered.y > stopped.y);
        assert_eq!(recovered.speed_mm_s, ACCELERATION_MM_S_PER_TICK);
    }

    #[test]
    fn guided_modes_use_the_dominant_axis_and_stop_at_exact_goal() {
        for mode in [Mode::Auto, Mode::Assist] {
            let near_target = Frame::default().advance(command(mode)).unwrap();
            assert_eq!(near_target.requested_heading, Some(Heading::East));
            assert_eq!(near_target.heading, Some(Heading::East));
            assert_eq!((near_target.x, near_target.y), (1007, 1000));
            assert_eq!(near_target.distance_mm, 7);
            assert_eq!(serde_json::to_value(&near_target).unwrap()["yaw_deg"], 90);
            let stopped = near_target.advance(command(mode)).unwrap();
            assert_eq!(stopped.heading, None);
            assert_eq!(stopped.speed_mm_s, 0);
        }
    }
}
