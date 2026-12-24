//! Landing case schema `vv-rocket-landing.v1`: strict validation and dispersion by seed.
//!
//! The pre-registered vehicle and actuator limits, environment, nominal initial state, sensor
//! noise and rates, dispersions, requirements, target touchdown speed and fault ranges of
//! docs/m9-powered-landing.md are fixed: a file that states other values is rejected, so the
//! evidence stays self-describing and a threshold cannot be moved to make a case pass. Only the
//! controller policy and gains, the faults (within their ranges), the duration, the sampling
//! interval and the name are free.
//!
//! Schema `vv-rocket-landing.v2` (M17, exploratory) is the same model with a declared, bounded
//! freedom: the vehicle and its actuator limits, the nominal initial position and velocity, the
//! radar altimeter and GNSS position noise and the R1 and R5 limits may differ from the
//! pre-registered values within the ranges of `check_exploratory`. Everything else stays pinned as
//! in v1. A v2 case is never evidence for the pre-registered claims: its schema says it is
//! exploratory, and a v1 case keeps the v1 rules unchanged.

use serde::{Deserialize, Serialize};

use crate::landing_types::{ControllerConfig, Gains, Policy};
use crate::math::Vec3;
use crate::model::{
    CASE_SCHEMA, Case, Environment, Initial, Prepared, Vehicle, finite, prepare, steps_of, within,
};
use crate::prng::{SplitMix64, source};

pub const LANDING_SCHEMA: &str = "vv-rocket-landing.v1";
/// Exploratory case schema of the Experiment Lab (M17): bounded freedom, see the module notes.
pub const LANDING_SCHEMA_V2: &str = "vv-rocket-landing.v2";
pub const CONTROL_PERIOD_STEPS: u64 = 2;
pub const GNSS_PERIOD_CYCLES: u64 = 5;
pub const MAX_FAULTS: usize = 10;
/// Tangent of the 8 degree TVC limit (docs/m9-powered-landing.md).
pub const GIMBAL_MAX_TAN: f64 = 0.140_540_834_7;
/// Pre-registered vertical speed target at the contact.
pub const TARGET_VERTICAL_SPEED_MPS: f64 = -1.5;
/// Pre-registered fixed step.
pub const DT_S: f64 = 0.01;
const GRAVITY_MPS2: f64 = 9.80665;
/// Upper bound of the exploratory (v2) minimum-throttle thrust over the full-load weight. The
/// registered vehicle is at 1.15 and the bundled exploratory vehicles at 0.9 to 1.1.
const MAX_MIN_THROTTLE_THRUST_TO_WEIGHT: f64 = 2.5;
const SEA_LEVEL_DENSITY_KGPM3: f64 = 1.225;
const SCALE_HEIGHT_M: f64 = 8500.0;
const NOMINAL_POSITION_M: [f64; 3] = [80.0, 0.0, 3000.0];
const NOMINAL_VELOCITY_MPS: [f64; 3] = [-12.0, 0.0, -200.0];
const NOMINAL_ATTITUDE: [f64; 4] = [
    std::f64::consts::FRAC_1_SQRT_2,
    0.0,
    -std::f64::consts::FRAC_1_SQRT_2,
    0.0,
];
const NOMINAL_ANGULAR_VELOCITY_RADPS: [f64; 3] = [0.0, 0.004, 0.0];

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct LandingCase {
    pub schema: String,
    pub name: String,
    pub dt_s: f64,
    pub duration_s: f64,
    /// In steps; a multiple of the control period.
    pub record_every: u64,
    pub environment: Environment,
    pub vehicle: LandingVehicle,
    pub initial: Initial,
    pub dispersion: Dispersion,
    pub sensors: Sensors,
    pub controller: ControllerSpec,
    pub requirements: Requirements,
    pub faults: Vec<FaultSpec>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct LandingVehicle {
    pub dry_mass_kg: f64,
    pub propellant_mass_kg: f64,
    pub dry_cm_station_m: f64,
    pub propellant_cm_station_m: f64,
    pub dry_inertia_kgm2: [f64; 3],
    pub propellant_inertia_kgm2: [f64; 3],
    pub max_thrust_n: f64,
    pub isp_s: f64,
    pub drag_coefficient: f64,
    pub reference_area_m2: f64,
    pub throttle_min: f64,
    pub throttle_rate_per_s: f64,
    pub gimbal_max_tan: f64,
    pub gimbal_rate_tan_per_s: f64,
}

impl LandingVehicle {
    /// The pre-registered vehicle and actuator limits: the `propulsive_descent` vehicle of the M8
    /// plus the throttle and TVC limits of the specification.
    pub fn registered() -> Self {
        LandingVehicle {
            dry_mass_kg: 22_000.0,
            propellant_mass_kg: 8_000.0,
            dry_cm_station_m: 16.0,
            propellant_cm_station_m: 9.0,
            dry_inertia_kgm2: [40_000.0, 1_800_000.0, 1_800_000.0],
            propellant_inertia_kgm2: [12_000.0, 250_000.0, 250_000.0],
            max_thrust_n: 845_000.0,
            isp_s: 282.0,
            drag_coefficient: 0.8,
            reference_area_m2: 10.5,
            throttle_min: 0.4,
            throttle_rate_per_s: 1.0,
            gimbal_max_tan: GIMBAL_MAX_TAN,
            gimbal_rate_tan_per_s: 0.35,
        }
    }
}

/// Half-widths of the uniform dispersions; fixed by the specification.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Dispersion {
    pub position_m: [f64; 3],
    pub velocity_mps: [f64; 3],
    pub angular_velocity_radps: [f64; 3],
    pub propellant_fraction: f64,
    pub thrust_fraction: f64,
    pub isp_fraction: f64,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Sensors {
    pub altimeter_sigma_m: f64,
    pub gnss_position_sigma_m: f64,
    pub gnss_velocity_sigma_mps: f64,
    pub imu_attitude_sigma_rad: f64,
    pub imu_rate_sigma_radps: f64,
    pub imu_accel_sigma_mps2: f64,
    pub control_period_steps: u64,
    pub gnss_period_cycles: u64,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ControllerSpec {
    pub policy: Policy,
    pub target_vertical_speed_mps: f64,
    pub gains: Gains,
}

/// Limits of the requirements and invariants; fixed by the specification.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Requirements {
    pub pad_position_m: [f64; 2],
    pub r1_vertical_speed_mps: f64,
    pub r2_horizontal_speed_mps: f64,
    pub r3_tilt_cos_min: f64,
    pub r4_angular_rate_radps: f64,
    pub r5_position_m: f64,
    pub r6_propellant_margin_fraction: f64,
    pub s1_tilt_cos_min: f64,
    pub s2_keep_out_m: f64,
    pub s3_axial_load_g0: f64,
    pub s4_max_ignitions: u32,
}

impl Requirements {
    /// The pre-registered values.
    pub fn registered() -> Self {
        Requirements {
            pad_position_m: [0.0, 0.0],
            r1_vertical_speed_mps: 3.0,
            r2_horizontal_speed_mps: 1.0,
            r3_tilt_cos_min: 0.996_194_698_1,
            r4_angular_rate_radps: 0.1,
            r5_position_m: 10.0,
            r6_propellant_margin_fraction: 0.01,
            s1_tilt_cos_min: 0.866_025_403_8,
            s2_keep_out_m: 50.0,
            s3_axial_load_g0: 3.0,
            s4_max_ignitions: 1,
        }
    }
}

impl Dispersion {
    pub fn registered() -> Self {
        Dispersion {
            position_m: [30.0, 30.0, 50.0],
            velocity_mps: [3.0, 3.0, 10.0],
            angular_velocity_radps: [0.0, 0.004, 0.004],
            propellant_fraction: 0.02,
            thrust_fraction: 0.02,
            isp_fraction: 0.01,
        }
    }
}

impl Sensors {
    pub fn registered() -> Self {
        Sensors {
            altimeter_sigma_m: 0.1,
            gnss_position_sigma_m: 0.5,
            gnss_velocity_sigma_mps: 0.05,
            imu_attitude_sigma_rad: 1e-4,
            imu_rate_sigma_radps: 1e-4,
            imu_accel_sigma_mps2: 0.02,
            control_period_steps: CONTROL_PERIOD_STEPS,
            gnss_period_cycles: GNSS_PERIOD_CYCLES,
        }
    }
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum FaultKind {
    ThrustLoss,
    IgnitionDelay,
    GimbalStuck,
    AltimeterBias,
    AltimeterDropout,
    GnssDropout,
    GnssBias,
    ImuAccelBias,
    /// M9.1: subtracts the magnitude from the altimeter.
    AltimeterBiasLow,
    /// M9.1: subtracts the magnitude from the GNSS position in x and z.
    GnssBiasLow,
}

impl FaultKind {
    pub fn as_str(self) -> &'static str {
        match self {
            FaultKind::ThrustLoss => "thrust_loss",
            FaultKind::IgnitionDelay => "ignition_delay",
            FaultKind::GimbalStuck => "gimbal_stuck",
            FaultKind::AltimeterBias => "altimeter_bias",
            FaultKind::AltimeterDropout => "altimeter_dropout",
            FaultKind::GnssDropout => "gnss_dropout",
            FaultKind::GnssBias => "gnss_bias",
            FaultKind::ImuAccelBias => "imu_accel_bias",
            FaultKind::AltimeterBiasLow => "altimeter_bias_low",
            FaultKind::GnssBiasLow => "gnss_bias_low",
        }
    }

    /// Pre-registered magnitude range, or `None` for faults without magnitude.
    fn magnitude_range(self) -> Option<(f64, f64)> {
        match self {
            FaultKind::ThrustLoss => Some((0.05, 0.30)),
            FaultKind::IgnitionDelay => Some((0.1, 1.0)),
            FaultKind::AltimeterBias => Some((5.0, 50.0)),
            FaultKind::GnssBias => Some((5.0, 30.0)),
            FaultKind::ImuAccelBias => Some((0.05, 0.5)),
            FaultKind::AltimeterBiasLow => Some((5.0, 50.0)),
            FaultKind::GnssBiasLow => Some((5.0, 30.0)),
            FaultKind::GimbalStuck | FaultKind::AltimeterDropout | FaultKind::GnssDropout => None,
        }
    }

    /// Pre-registered window length range in seconds, for faults defined by their duration.
    fn window_range(self) -> Option<(f64, f64)> {
        match self {
            FaultKind::GimbalStuck => Some((0.5, 3.0)),
            FaultKind::AltimeterDropout | FaultKind::GnssDropout => Some((2.0, 10.0)),
            _ => None,
        }
    }
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct FaultSpec {
    pub kind: FaultKind,
    pub start_s: f64,
    pub end_s: f64,
    pub magnitude: f64,
}

#[derive(Clone, Copy, Debug)]
pub struct Fault {
    pub spec: FaultSpec,
    pub start_step: u64,
    pub end_step: u64,
}

#[derive(Clone, Copy, Debug)]
pub struct Limits {
    pub throttle_min: f64,
    pub throttle_max: f64,
    pub throttle_rate_per_s: f64,
    pub gimbal_max_tan: f64,
    pub gimbal_rate_tan_per_s: f64,
}

#[derive(Clone, Debug)]
pub struct PreparedLanding {
    pub name: String,
    pub seed: u64,
    pub dt: f64,
    pub steps: u64,
    pub record_every: u64,
    /// Truth model: dispersed vehicle and initial state, no scheduled burns.
    pub truth: Prepared,
    pub nominal_vehicle: Vehicle,
    pub limits: Limits,
    pub sensors: Sensors,
    pub controller: ControllerConfig,
    pub requirements: Requirements,
    pub faults: Vec<Fault>,
    pub dispersed: bool,
}

fn vehicle_of(v: &LandingVehicle) -> Vehicle {
    Vehicle {
        dry_mass_kg: v.dry_mass_kg,
        propellant_mass_kg: v.propellant_mass_kg,
        dry_cm_station_m: v.dry_cm_station_m,
        propellant_cm_station_m: v.propellant_cm_station_m,
        dry_inertia_kgm2: v.dry_inertia_kgm2,
        propellant_inertia_kgm2: v.propellant_inertia_kgm2,
        max_thrust_n: v.max_thrust_n,
        isp_s: v.isp_s,
        drag_coefficient: v.drag_coefficient,
        reference_area_m2: v.reference_area_m2,
    }
}

fn validate_gains(g: &Gains) -> Result<(), String> {
    within(
        g.ignition_fraction,
        "controller.gains.ignition_fraction",
        0.05,
        1.5,
    )?;
    within(g.throttle_gain, "controller.gains.throttle_gain", 0.0, 1.0)?;
    within(
        g.axial_load_margin_g,
        "controller.gains.axial_load_margin_g",
        0.0,
        2.0,
    )?;
    within(
        g.altitude_floor_m,
        "controller.gains.altitude_floor_m",
        0.01,
        100.0,
    )?;
    within(g.attitude_kp, "controller.gains.attitude_kp", 0.0, 100.0)?;
    within(g.attitude_kd, "controller.gains.attitude_kd", 0.0, 100.0)?;
    within(
        g.attitude_reference_throttle,
        "controller.gains.attitude_reference_throttle",
        0.1,
        1.0,
    )?;
    within(g.tilt_max_tan, "controller.gains.tilt_max_tan", 0.0, 0.2)?;
    within(
        g.tilt_floor_tan,
        "controller.gains.tilt_floor_tan",
        0.0,
        0.2,
    )?;
    within(g.tilt_per_m, "controller.gains.tilt_per_m", 0.0, 1.0)?;
    within(
        g.lateral_velocity_gain,
        "controller.gains.lateral_velocity_gain",
        0.0,
        10.0,
    )?;
    within(
        g.lateral_position_gain,
        "controller.gains.lateral_position_gain",
        0.0,
        10.0,
    )?;
    within(
        g.lateral_braking_mps2,
        "controller.gains.lateral_braking_mps2",
        0.0,
        100.0,
    )?;
    within(
        g.lateral_fade_time_s,
        "controller.gains.lateral_fade_time_s",
        0.1,
        60.0,
    )?;
    within(
        g.cutoff_altitude_m,
        "controller.gains.cutoff_altitude_m",
        0.0,
        1000.0,
    )?;
    within(
        g.gnss_position_gain,
        "controller.gains.gnss_position_gain",
        0.0,
        1.0,
    )?;
    within(
        g.gnss_velocity_gain,
        "controller.gains.gnss_velocity_gain",
        0.0,
        1.0,
    )?;
    within(
        g.altimeter_position_gain,
        "controller.gains.altimeter_position_gain",
        0.0,
        1.0,
    )?;
    within(
        g.altimeter_velocity_gain,
        "controller.gains.altimeter_velocity_gain",
        0.0,
        1.0,
    )?;
    within(
        g.altimeter_residual_threshold_m,
        "controller.gains.altimeter_residual_threshold_m",
        0.1,
        1000.0,
    )?;
    if g.altimeter_rejection_cycles == 0 || g.altimeter_rejection_cycles > 1000 {
        return Err("controller.gains.altimeter_rejection_cycles must be in [1, 1000]".into());
    }
    within(
        g.ascent_abort_vz_mps,
        "controller.gains.ascent_abort_vz_mps",
        0.0,
        100.0,
    )?;
    within(
        g.ascent_abort_time_s,
        "controller.gains.ascent_abort_time_s",
        0.02,
        60.0,
    )?;
    Ok(())
}

fn validate_faults(case: &LandingCase, dt: f64) -> Result<Vec<Fault>, String> {
    if case.faults.len() > MAX_FAULTS {
        return Err(format!("faults has more than {MAX_FAULTS} entries"));
    }
    let mut out: Vec<Fault> = Vec::new();
    for (i, f) in case.faults.iter().enumerate() {
        let name = format!("faults[{i}]");
        if out.iter().any(|o| o.spec.kind == f.kind) {
            return Err(format!("{name}.kind {} appears twice", f.kind.as_str()));
        }
        within(f.start_s, &format!("{name}.start_s"), 0.0, case.duration_s)?;
        within(f.end_s, &format!("{name}.end_s"), 0.0, case.duration_s)?;
        let start_step = steps_of(f.start_s, dt, &format!("{name}.start_s"))?;
        let end_step = steps_of(f.end_s, dt, &format!("{name}.end_s"))?;
        if end_step <= start_step {
            return Err(format!("{name}.end_s must be after start_s"));
        }
        finite(f.magnitude, &format!("{name}.magnitude"))?;
        match f.kind.magnitude_range() {
            Some((low, high)) => {
                if f.magnitude < low || f.magnitude > high {
                    return Err(format!(
                        "{name}.magnitude must be in the registered range [{low}, {high}] for {}",
                        f.kind.as_str()
                    ));
                }
            }
            None => {
                if f.magnitude != 0.0 {
                    return Err(format!(
                        "{name}.magnitude must be 0 for {}",
                        f.kind.as_str()
                    ));
                }
            }
        }
        if let Some((low, high)) = f.kind.window_range() {
            let length = (end_step - start_step) as f64 * dt;
            // Half a step of slack on a window given in whole steps.
            if length < low - 0.5 * dt || length > high + 0.5 * dt {
                return Err(format!(
                    "{name} window must last [{low}, {high}] s for {}",
                    f.kind.as_str()
                ));
            }
        }
        out.push(Fault {
            spec: *f,
            start_step,
            end_step,
        });
    }
    Ok(out)
}

fn require_equal<T: PartialEq + std::fmt::Debug>(
    got: &T,
    want: &T,
    what: &str,
) -> Result<(), String> {
    if got == want {
        Ok(())
    } else {
        Err(format!(
            "{what} must equal the pre-registered value {want:?} (docs/m9-powered-landing.md), got {got:?}"
        ))
    }
}

/// `require_equal` on each named field of `$got` against the same field of `$want`.
macro_rules! pin_fields {
    ($got:expr, $want:expr, $prefix:literal, [$($field:ident),* $(,)?]) => {{
        let want = $want;
        $( require_equal(&$got.$field, &want.$field, concat!($prefix, ".", stringify!($field)))?; )*
    }};
}

/// Validates a landing case and applies the dispersions of `seed`. Seed 0 is the nominal case:
/// no dispersion draws are made (sensor noise, in `landing_sensors`, stays on and is seeded by 0).
pub fn prepare_landing(case: &LandingCase, seed: u64) -> Result<PreparedLanding, String> {
    if case.schema == LANDING_SCHEMA_V2 {
        check_exploratory(case)?;
    } else {
        check_registered(case)?;
    }
    prepare_unpinned(case, seed)
}

/// The rules of an exploratory (v2) case: the free fields within physical, bounded ranges, every
/// other value pinned as in v1.
fn check_exploratory(case: &LandingCase) -> Result<(), String> {
    require_equal(&case.dispersion, &Dispersion::registered(), "dispersion")?;
    let req = &case.requirements;
    within(
        req.r1_vertical_speed_mps,
        "requirements.r1_vertical_speed_mps",
        0.5,
        10.0,
    )?;
    within(req.r5_position_m, "requirements.r5_position_m", 1.0, 100.0)?;
    let pinned = Requirements {
        r1_vertical_speed_mps: Requirements::registered().r1_vertical_speed_mps,
        r5_position_m: Requirements::registered().r5_position_m,
        ..req.clone()
    };
    require_equal(&pinned, &Requirements::registered(), "requirements")?;
    let s = &case.sensors;
    within(s.altimeter_sigma_m, "sensors.altimeter_sigma_m", 0.01, 5.0)?;
    within(
        s.gnss_position_sigma_m,
        "sensors.gnss_position_sigma_m",
        0.05,
        10.0,
    )?;
    pin_fields!(
        case.sensors,
        Sensors::registered(),
        "sensors",
        [
            gnss_velocity_sigma_mps,
            imu_attitude_sigma_rad,
            imu_rate_sigma_radps,
            imu_accel_sigma_mps2,
            control_period_steps,
            gnss_period_cycles,
        ]
    );
    let v = &case.vehicle;
    within(v.dry_mass_kg, "vehicle.dry_mass_kg", 1000.0, 200_000.0)?;
    within(
        v.propellant_mass_kg,
        "vehicle.propellant_mass_kg",
        100.0,
        200_000.0,
    )?;
    within(v.dry_cm_station_m, "vehicle.dry_cm_station_m", 0.5, 60.0)?;
    within(
        v.propellant_cm_station_m,
        "vehicle.propellant_cm_station_m",
        0.5,
        60.0,
    )?;
    for (i, x) in v.dry_inertia_kgm2.iter().enumerate() {
        within(*x, &format!("vehicle.dry_inertia_kgm2[{i}]"), 10.0, 1e9)?;
    }
    for (i, x) in v.propellant_inertia_kgm2.iter().enumerate() {
        within(
            *x,
            &format!("vehicle.propellant_inertia_kgm2[{i}]"),
            1.0,
            1e9,
        )?;
    }
    within(v.isp_s, "vehicle.isp_s", 150.0, 450.0)?;
    within(v.drag_coefficient, "vehicle.drag_coefficient", 0.1, 2.0)?;
    within(v.reference_area_m2, "vehicle.reference_area_m2", 0.5, 100.0)?;
    within(v.throttle_min, "vehicle.throttle_min", 0.1, 0.9)?;
    within(
        v.throttle_rate_per_s,
        "vehicle.throttle_rate_per_s",
        0.1,
        5.0,
    )?;
    within(v.gimbal_max_tan, "vehicle.gimbal_max_tan", 0.02, 0.2)?;
    within(
        v.gimbal_rate_tan_per_s,
        "vehicle.gimbal_rate_tan_per_s",
        0.05,
        2.0,
    )?;
    // Thrust over the full-load weight: a stage that cannot brake, or one whose engine at its
    // lowest throttle is many times its weight, is outside what this model and controller cover.
    let weight = (v.dry_mass_kg + v.propellant_mass_kg) * GRAVITY_MPS2;
    within(v.max_thrust_n, "vehicle.max_thrust_n", 1.0, 1e8)?;
    within(
        v.max_thrust_n / weight,
        "vehicle.max_thrust_n over the full-load weight",
        1.2,
        6.0,
    )?;
    // Thrust at the lowest throttle over the same weight: above this the engine cannot be throttled
    // down far enough to slow the descent to the touchdown limits (a thrust-to-weight of 6 with a
    // minimum throttle of 0.9 is a stage that only ever climbs once lit).
    within(
        v.max_thrust_n * v.throttle_min / weight,
        "vehicle minimum-throttle thrust over the full-load weight",
        0.0,
        MAX_MIN_THROTTLE_THRUST_TO_WEIGHT,
    )?;
    let env = &case.environment;
    require_equal(&env.gravity_mps2, &GRAVITY_MPS2, "environment.gravity_mps2")?;
    require_equal(
        &env.atmosphere
            .as_ref()
            .map(|a| (a.density_kgpm3, a.scale_height_m)),
        &Some((SEA_LEVEL_DENSITY_KGPM3, Some(SCALE_HEIGHT_M))),
        "environment.atmosphere (density_kgpm3, scale_height_m)",
    )?;
    let i = &case.initial;
    within(i.position_m[0], "initial.position_m[0]", -2000.0, 2000.0)?;
    within(i.position_m[1], "initial.position_m[1]", -2000.0, 2000.0)?;
    within(i.position_m[2], "initial.position_m[2]", 500.0, 10_000.0)?;
    within(i.velocity_mps[0], "initial.velocity_mps[0]", -60.0, 60.0)?;
    within(i.velocity_mps[1], "initial.velocity_mps[1]", -60.0, 60.0)?;
    within(i.velocity_mps[2], "initial.velocity_mps[2]", -400.0, -50.0)?;
    require_equal(&i.attitude, &NOMINAL_ATTITUDE, "initial.attitude")?;
    require_equal(
        &i.angular_velocity_radps,
        &NOMINAL_ANGULAR_VELOCITY_RADPS,
        "initial.angular_velocity_radps",
    )?;
    require_equal(&case.dt_s, &DT_S, "dt_s")?;
    require_equal(
        &case.controller.target_vertical_speed_mps,
        &TARGET_VERTICAL_SPEED_MPS,
        "controller.target_vertical_speed_mps",
    )
}

/// Rejects every pre-registered value that differs, naming the field.
fn check_registered(case: &LandingCase) -> Result<(), String> {
    require_equal(&case.dispersion, &Dispersion::registered(), "dispersion")?;
    require_equal(
        &case.requirements,
        &Requirements::registered(),
        "requirements",
    )?;
    pin_fields!(
        case.sensors,
        Sensors::registered(),
        "sensors",
        [
            altimeter_sigma_m,
            gnss_position_sigma_m,
            gnss_velocity_sigma_mps,
            imu_attitude_sigma_rad,
            imu_rate_sigma_radps,
            imu_accel_sigma_mps2,
            control_period_steps,
            gnss_period_cycles,
        ]
    );
    // The vehicle, its actuator limits and the environment are those of the specification.
    pin_fields!(
        case.vehicle,
        LandingVehicle::registered(),
        "vehicle",
        [
            dry_mass_kg,
            propellant_mass_kg,
            dry_cm_station_m,
            propellant_cm_station_m,
            dry_inertia_kgm2,
            propellant_inertia_kgm2,
            max_thrust_n,
            isp_s,
            drag_coefficient,
            reference_area_m2,
            throttle_min,
            throttle_rate_per_s,
            gimbal_max_tan,
            gimbal_rate_tan_per_s,
        ]
    );
    let env = &case.environment;
    require_equal(&env.gravity_mps2, &GRAVITY_MPS2, "environment.gravity_mps2")?;
    require_equal(
        &env.atmosphere
            .as_ref()
            .map(|a| (a.density_kgpm3, a.scale_height_m)),
        &Some((SEA_LEVEL_DENSITY_KGPM3, Some(SCALE_HEIGHT_M))),
        "environment.atmosphere (density_kgpm3, scale_height_m)",
    )?;
    let i = &case.initial;
    require_equal(&i.position_m, &NOMINAL_POSITION_M, "initial.position_m")?;
    require_equal(
        &i.velocity_mps,
        &NOMINAL_VELOCITY_MPS,
        "initial.velocity_mps",
    )?;
    require_equal(&i.attitude, &NOMINAL_ATTITUDE, "initial.attitude")?;
    require_equal(
        &i.angular_velocity_radps,
        &NOMINAL_ANGULAR_VELOCITY_RADPS,
        "initial.angular_velocity_radps",
    )?;
    require_equal(&case.dt_s, &DT_S, "dt_s")?;
    require_equal(
        &case.controller.target_vertical_speed_mps,
        &TARGET_VERTICAL_SPEED_MPS,
        "controller.target_vertical_speed_mps",
    )
}

/// The validation that does not depend on the pre-registered values, and the preparation. Tests of
/// the simulation use it to run scenarios the registered case cannot express (an empty tank, a
/// start close to the ground); the public entry point is `prepare_landing`.
pub(crate) fn prepare_unpinned(case: &LandingCase, seed: u64) -> Result<PreparedLanding, String> {
    if case.schema != LANDING_SCHEMA && case.schema != LANDING_SCHEMA_V2 {
        return Err(format!(
            "schema must be {LANDING_SCHEMA} or {LANDING_SCHEMA_V2}"
        ));
    }
    if case.record_every == 0 || !case.record_every.is_multiple_of(CONTROL_PERIOD_STEPS) {
        return Err(format!(
            "record_every must be a positive multiple of the control period ({CONTROL_PERIOD_STEPS} steps)"
        ));
    }
    let lv = &case.vehicle;
    let ctl = &case.controller;
    validate_gains(&ctl.gains)?;

    // The truth model reuses the M8 validation for the environment, vehicle, state, step and
    // sample limits; the landing has no scheduled burns.
    let m8 = Case {
        schema: CASE_SCHEMA.into(),
        name: case.name.clone(),
        dt_s: case.dt_s,
        duration_s: case.duration_s,
        record_every: case.record_every,
        stop_at_ground: false,
        environment: case.environment.clone(),
        vehicle: vehicle_of(lv),
        initial: case.initial.clone(),
        burns: Vec::new(),
    };
    let mut truth = prepare(&m8)?;
    let faults = validate_faults(case, truth.dt)?;

    let nominal_vehicle = truth.vehicle.clone();
    let dispersed = seed != 0;
    if dispersed {
        crate::stream_guard::check_seed(seed)?;
        let d = &case.dispersion;
        let mut g = SplitMix64::stream(seed, source::INITIAL_POSITION);
        truth.r0 = truth.r0
            + Vec3::new(
                d.position_m[0] * g.centered(),
                d.position_m[1] * g.centered(),
                d.position_m[2] * g.centered(),
            );
        let mut g = SplitMix64::stream(seed, source::INITIAL_VELOCITY);
        truth.v0 = truth.v0
            + Vec3::new(
                d.velocity_mps[0] * g.centered(),
                d.velocity_mps[1] * g.centered(),
                d.velocity_mps[2] * g.centered(),
            );
        let mut g = SplitMix64::stream(seed, source::INITIAL_ANGULAR_VELOCITY);
        truth.w0 = truth.w0
            + Vec3::new(
                0.0,
                d.angular_velocity_radps[1] * g.centered(),
                d.angular_velocity_radps[2] * g.centered(),
            );
        let scale = |source: u64, fraction: f64| {
            1.0 + fraction * SplitMix64::stream(seed, source).centered()
        };
        let k_prop = scale(source::PROPELLANT, d.propellant_fraction);
        let v = &mut truth.vehicle;
        v.propellant_mass_kg *= k_prop;
        // The propellant inertia per kilogram does not change with the dispersed load.
        for x in &mut v.propellant_inertia_kgm2 {
            *x *= k_prop;
        }
        v.max_thrust_n *= scale(source::THRUST, d.thrust_fraction);
        v.isp_s *= scale(source::ISP, d.isp_fraction);
    }

    // The nozzle plane must start above the ground.
    let mp0 = crate::dynamics::mass_properties(&truth.vehicle, truth.vehicle.propellant_mass_kg);
    let base_z = truth.r0.z + truth.q0.rotate(Vec3::new(-mp0.cm_station, 0.0, 0.0)).z;
    if base_z <= 0.0 {
        return Err("the nozzle plane must start above the ground".into());
    }

    let controller = ControllerConfig {
        policy: ctl.policy,
        dt_s: truth.dt,
        control_period_steps: CONTROL_PERIOD_STEPS,
        gravity_mps2: truth.gravity,
        dry_mass_kg: nominal_vehicle.dry_mass_kg,
        propellant_mass_kg: nominal_vehicle.propellant_mass_kg,
        dry_cm_station_m: nominal_vehicle.dry_cm_station_m,
        propellant_cm_station_m: nominal_vehicle.propellant_cm_station_m,
        isp_s: nominal_vehicle.isp_s,
        max_thrust_n: nominal_vehicle.max_thrust_n,
        throttle_min: lv.throttle_min,
        throttle_max: 1.0,
        throttle_rate_per_s: lv.throttle_rate_per_s,
        gimbal_max_tan: lv.gimbal_max_tan,
        gimbal_rate_tan_per_s: lv.gimbal_rate_tan_per_s,
        pad_position_m: case.requirements.pad_position_m,
        target_vertical_speed_mps: ctl.target_vertical_speed_mps,
        axial_load_limit_mps2: case.requirements.s3_axial_load_g0 * crate::model::G0,
        gains: ctl.gains.clone(),
    };
    Ok(PreparedLanding {
        name: case.name.clone(),
        seed,
        dt: truth.dt,
        steps: truth.steps,
        record_every: case.record_every,
        limits: Limits {
            throttle_min: lv.throttle_min,
            throttle_max: 1.0,
            throttle_rate_per_s: lv.throttle_rate_per_s,
            gimbal_max_tan: lv.gimbal_max_tan,
            gimbal_rate_tan_per_s: lv.gimbal_rate_tan_per_s,
        },
        sensors: case.sensors.clone(),
        controller,
        requirements: case.requirements.clone(),
        faults,
        dispersed,
        truth,
        nominal_vehicle,
    })
}
