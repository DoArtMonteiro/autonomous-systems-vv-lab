//! Missão e modos de comando. Um destino é um pedido: avaliado uma vez, pode ser recusado e,
//! se for aceite, fica por cumprir até o veículo lá pousar, por muito que tenha de esperar.
use super::super::session::Mode;
use super::super::vector::V;
use super::{
    CEILING, Cause, Command, Craft, EXHAUST, Flight, MIN_THROTTLE, Phase, TICK, Verdict, craft,
    cramped, diagonal, direction, ground, suitable, wet,
};

/// Distância a que o veículo pousado está no destino. Mais longe, vale a pena partir.
pub const ARRIVED: f64 = 6.0;
/// Distância ao destino a que o piloto automático assenta e o dá por cumprido.
const CAPTURE: f64 = 12.0;
/// Fração do depósito que tem de sobrar.
const RESERVE: f64 = 0.08;
/// Maior fração do depósito que um pedido pode exigir. Abaixo da partida, para nunca esperar
/// para sempre.
const MOST_NEED: f64 = 0.97;
/// Espaçamento das amostras de relevo ao longo do caminho, em metros.
const SAMPLE: f64 = 2.5;

impl Flight {
    fn fraction(&self) -> f64 {
        self.fuel / self.build.fuel
    }

    /// Distância a partir da qual um veículo pousado levanta para lá ir. Um drone pequeno
    /// desloca-se por poucos metros; um foguetão não.
    pub(super) fn reach(&self) -> f64 {
        (2.0 * self.build.foot).clamp(1.0, ARRIVED)
    }

    /// Em voo, por oposição a pousado ou a assentar.
    fn flying(&self) -> bool {
        !self.shut && !self.settled() && self.standing() == 0
    }

    pub(super) fn feet(&self) -> f64 {
        self.place.2 - self.build.centre - self.build.drop
    }

    /// Meia largura que o veículo precisa livre ao longo do caminho.
    fn width(&self) -> f64 {
        match self.craft {
            Craft::Dirigivel => 8.0,
            // Os rotores chegam a 7 m do eixo.
            Craft::Garca => 7.5,
            Craft::Libelinha => 6.5,
            _ => self.build.foot + 1.0,
        }
    }

    /// Pontos do terreno a cada `SAMPLE` metros entre o veículo e `to`: distância e altura.
    fn profile(&self, to: V) -> impl Iterator<Item = (f64, f64)> + '_ {
        let from = self.place.flat();
        let path = (to - from).flat();
        let distance = path.length();
        let way = path.unit();
        let side = V(-way.1, way.0, 0.0) * self.width();
        let count = (distance / SAMPLE) as u32 + 1;
        (1..=count).map(move |i| {
            let along = (f64::from(i) * SAMPLE).min(distance);
            let at = from + way * along;
            let level = [at, at + side, at - side]
                .into_iter()
                .map(|p| ground(&self.terrain, p.0, p.1))
                .fold(f64::MIN, f64::max);
            (along, level)
        })
    }

    /// Altura mais alta do relevo até `to` e maior velocidade horizontal que ainda permite
    /// subir o que falta antes de lá chegar.
    fn terrain_ahead(&self, to: V) -> (f64, f64) {
        let rate = self.climb_rate() * 0.7;
        let clear = self.craft.margins().0 * 0.5;
        let feet = self.feet();
        let distance = self.away(to);
        let mut ridge = ground(&self.terrain, to.0, to.1);
        let mut most = f64::MAX;
        for (along, level) in self.profile(to) {
            ridge = ridge.max(level);
            let short = level + clear - feet;
            // Junto ao destino manda o perfil de descida.
            if short > 0.0 && along < distance - 8.0 {
                most = most.min((along - self.width() - 3.0).max(0.0) * rate / short);
            }
        }
        // Depois de um destino novo, a velocidade antiga ainda leva o veículo para longe dele.
        let drift = self.velocity.flat();
        let speed = drift.length();
        if speed > 3.0 {
            let reach = (speed * speed / (0.2 * self.gravity) + 2.0 * speed).min(600.0);
            let end = self.place.flat() + drift.unit() * reach;
            ridge = self.profile(end).fold(ridge, |high, (_, h)| high.max(h));
        }
        (ridge, most)
    }

    fn climb_rate(&self) -> f64 {
        match self.craft {
            Craft::Dirigivel => 2.5,
            _ => 7.0 * (self.gravity / 9.81).sqrt(),
        }
    }

    /// Altura mínima sobre o destino, que cresce com a distância até um teto.
    fn cone(&self, distance: f64) -> f64 {
        let (_, least) = self.craft.margins();
        let (slope, most) = if self.craft.low() {
            (0.12, 20.0)
        } else {
            (0.55, 60.0)
        };
        least + (slope * distance).min(most)
    }

    /// Velocidade pretendida a `distance` metros do destino e, quando é a travagem que a
    /// limita, a desaceleração do perfil. Suave nos trajetos curtos, mais firme nos longos.
    fn pace(&self, distance: f64, cruise: f64) -> (f64, Option<f64>) {
        // Com ar pouco denso para a sua asa, o Garça precisa de ganhar velocidade cedo para
        // voar nela. Em Titã a asa sustenta-o devagar.
        let gentle = if self.craft == Craft::Garca && self.air < 2.0 {
            0.18
        } else {
            0.079
        } * self.gravity;
        let firm = 0.11 * self.gravity;
        let mut braking = (2.0 * gentle * distance).sqrt();
        let mut slowing = gentle;
        if !self.craft.low() && 2.0 * firm * (distance - 60.0) > braking * braking {
            braking = (2.0 * firm * (distance - 60.0)).sqrt();
            slowing = firm;
        }
        let ease = if self.craft == Craft::Dirigivel {
            0.12
        } else {
            0.17
        };
        let near = (ease * distance).min(cruise);
        (braking.min(near), (braking < near).then_some(slowing))
    }

    /// Fração do depósito estimada para voar até `to` com a massa `mass`. Calibrada por excesso
    /// contra os voos dos testes.
    pub(super) fn need(&self, to: V, mass: f64) -> f64 {
        let distance = self.away(to);
        if distance <= ARRIVED {
            return 0.0;
        }
        let base = ground(&self.terrain, to.0, to.1);
        let ridge = self.profile(to).fold(base, |high, (_, h)| high.max(h));
        let (over, _) = self.craft.margins();
        let climb = (base + self.cone(distance)).max(ridge + over) - self.feet();
        // O mesmo perfil de velocidade do piloto, somado a troços, com a subida, o arranque
        // até à velocidade que o trajeto alcança e o assentar. O vento de proa atrasa.
        let cruise = self.cruise_speed(mass);
        let way = (to - self.place.flat()).flat().unit();
        let against = (-self.wind.dot(way)).max(0.0);
        // O vento só atrasa quem está limitado pela resistência do ar.
        let airspeed = (cruise - against).max(0.3 * cruise);
        let speed = |left: f64| self.pace(left, cruise).0.min(airspeed);
        let step = (distance / 40.0).max(1.0);
        let mut time =
            6.0 + climb.max(0.0) / self.climb_rate() + speed(distance) / (0.3 * self.gravity);
        let mut left = distance;
        while left > 1.5 {
            let part = step.min(left - 1.5).max(0.1);
            time += part / speed(left - part / 2.0);
            left -= part;
        }
        let rate = match (self.craft, self.build.rotor) {
            (Craft::Dirigivel, _) => {
                // As ventoinhas gastam conforme a força que vence a resistência do ar.
                let relative = speed(distance) + against;
                let drag = 0.5 * self.air * 8.0 * relative * relative;
                (0.35 + drag / self.full_thrust()) / (0.7 * craft::AIRSHIP_ENDURANCE)
            }
            (Craft::Garca, Some(rotor)) => 0.8 / rotor.endurance,
            (_, Some(rotor)) => 1.1 / rotor.endurance,
            (_, None) => 1.08 * mass * self.gravity / (EXHAUST * self.build.fuel),
        };
        time * rate
    }

    /// Avalia o destino pedido. Uma recusa mantém o anterior.
    pub(super) fn request(&mut self) {
        let goal = V(
            f64::from(self.goal[0]) / 1e3,
            f64::from(self.goal[1]) / 1e3,
            0.0,
        );
        let flying = self.flying();
        // Um pedido sobre o próprio veículo parado não o faz levantar.
        if !flying && self.away(goal) <= self.reach() {
            (self.site, self.verdict, self.pending) = (self.place.flat(), Verdict::Accepted, false);
            self.kept = (self.goal, self.verdict);
            self.halted = false;
            return;
        }
        let (site, slope, holds) =
            suitable(&self.terrain, &self.build, self.craft, goal, self.exact);
        if !holds {
            self.verdict = if wet(&self.terrain, goal) {
                Verdict::Water
            } else if cramped(&self.terrain, &self.build, goal) {
                Verdict::Crowded
            } else {
                Verdict::Steep
            };
            return;
        }
        if self.need(site, self.build.dry + self.build.fuel) + RESERVE > MOST_NEED {
            self.verdict = Verdict::Far;
            return;
        }
        // Com o motor ligado não há reabastecimento antes de partir, mesmo com um pé no solo.
        let now = !self.shut && self.mode == Mode::Auto;
        if now && self.need(site, self.mass()) + 0.02 > self.fraction() {
            self.verdict = Verdict::Range;
            return;
        }
        self.verdict = if (site - goal).length() > 1.0 {
            Verdict::Moved
        } else {
            Verdict::Accepted
        };
        self.kept = (self.goal, self.verdict);
        (self.site, self.slope) = (site, slope);
        self.pending = true;
        self.divert = None;
        self.halted = false;
        self.plan_dive();
        // Junto ao solo, sobe primeiro na vertical em vez de arrastar as pernas.
        if !self.shut {
            self.loaded = 0;
            if self.clearance() < self.craft.margins().0 {
                self.phase = Phase::Ascent;
            }
        }
    }

    /// Desiste do destino: pousado fica onde está; em voo, o solo seguro por baixo passa a ser o
    /// local de pouso.
    pub(super) fn halt(&mut self) {
        self.divert = None;
        self.halted = true;
        self.verdict = Verdict::None;
        self.kept = (self.goal, self.verdict);
        self.dive = super::skydive::Dive::Off;
        if self.shut || self.settled() || self.standing() >= 3 && self.throttle == 0.0 {
            (self.site, self.pending) = (self.place.flat(), false);
            return;
        }
        // Fora do modo autónomo quem pousa é o utilizador: um local por cumprir ficaria à espera
        // e fazia o veículo levantar ao passar a autónomo.
        if self.mode != Mode::Auto {
            self.pending = false;
            return;
        }
        (self.site, self.slope) = self.below();
        self.pending = true;
        if self.clearance() < self.craft.margins().0 {
            self.phase = Phase::Transit;
        }
    }

    /// O solo seguro mais perto do ponto onde o veículo consegue parar.
    pub(super) fn below(&self) -> (V, f64) {
        self.beneath(0.2)
    }

    /// O mesmo, a travar com metade de `brake` vezes a gravidade.
    pub(super) fn beneath(&self, brake: f64) -> (V, f64) {
        let drift = self.velocity.flat();
        let edge = self.terrain.limit as f64 / 1e6 - self.build.foot - 4.0;
        let stop = self.place.flat() + drift * (drift.length() / (brake * self.gravity));
        let stop = V(stop.0.clamp(-edge, edge), stop.1.clamp(-edge, edge), 0.0);
        let land = |at: V| suitable(&self.terrain, &self.build, self.craft, at, false);
        let (site, slope, holds) = land(stop);
        if holds {
            return (site, slope);
        }
        // No meio de um lago ou de uma parede, procura mais longe do que os 45 m habituais.
        for ring in 1..=12 {
            for index in 0..16 {
                let at = stop + direction(index, 16) * (f64::from(ring) * 40.0);
                if at.0.abs().max(at.1.abs()) > edge || wet(&self.terrain, at) {
                    continue;
                }
                let (site, slope, holds) = land(at);
                if holds {
                    return (site, slope);
                }
            }
        }
        (site, slope)
    }

    /// Passa a autónomo: pousado fica pousado. Em voo, segue para o destino por cumprir ou,
    /// sem ele ou sem combustível para lá chegar, pousa no solo por baixo.
    pub(super) fn engage(&mut self) {
        self.divert = None;
        if self.settled() || self.standing() >= 3 && self.throttle == 0.0 {
            self.shut = true;
            return;
        }
        if self.standing() == 0 && self.clearance() > 1.0 {
            self.shut = false;
        }
        if self.shut {
            return;
        }
        self.loaded = 0;
        let short = self.pending && self.need(self.site, self.mass()) + 0.02 > self.fraction();
        if !self.pending || short {
            let (site, slope) = self.below();
            self.divert = Some(site);
            if !self.pending {
                (self.site, self.slope) = (site, slope);
            }
        }
    }

    /// Devolve a direção pretendida para o eixo do veículo e fixa o impulso pedido.
    pub(super) fn decide(&mut self, command: Command) -> V {
        let stick = V(
            f64::from(command.lean[0]) / 1e3,
            f64::from(command.lean[1]) / 1e3,
            0.0,
        )
        .within(1.0);
        let lift = f64::from(command.lift) / 1e3;
        let place = self.place.flat();
        let limit = self.terrain.limit as f64 / 1e6;
        let high = self.place.2 - ground(&self.terrain, place.0, place.1) > CEILING;
        let outside = place.0.abs().max(place.1.abs()) > limit - 6.0 || high;
        let up = V(0.0, 0.0, 1.0);
        self.cause = Cause::None;
        self.lead = 0.0;
        self.feed = V::default();
        self.aimed = (0.0, 1.0);
        if outside {
            self.cause = Cause::Edge;
        }
        if outside && command.mode != Mode::Auto && self.airborne {
            // Fora da área, o piloto automático traz o veículo de volta.
            let drop = if high { -4.0 } else { 0.0 };
            return self.pursue(place.within(8.0) * -1.0 + up * drop, 0.25);
        }
        if command.mode != Mode::Auto {
            self.dive = super::skydive::Dive::Off;
        }
        if command.mode == Mode::Manual {
            return self.manual(stick, lift);
        }
        if command.mode == Mode::Assist {
            if self.settled() || self.shut {
                self.phase = if self.settled() {
                    Phase::Landed
                } else {
                    Phase::Pilot
                };
                if lift <= 0.0 || self.unpowered() {
                    self.demand = 0.0;
                    self.wanted = V::default();
                    return up;
                }
                self.shut = false;
            }
            self.phase = Phase::Pilot;
            if let Some(aim) = (lift <= 0.0).then(|| self.touchdown()).flatten() {
                return aim;
            }
            let height = self.clearance().max(0.0);
            if let Some(aim) = self.autorotate(Some(stick * 20.0)) {
                return aim;
            }
            // O Garça e o dirigível levam a proa para onde o comando os manda e, já lançados,
            // no sentido da deslocação, para a asa nunca voar de lado.
            if self.craft.leads() && command.turn == 0 {
                let drift = self.velocity.flat();
                self.face(if drift.length() > 8.0 {
                    drift
                } else {
                    stick * 4.0
                });
            }
            let (pace, rate) = match self.craft {
                Craft::Garca => (self.cruise_speed(self.mass()), 9.0),
                Craft::Dirigivel => (10.0, 2.5),
                Craft::Libelinha => (28.0, 7.0),
                _ => (12.0, 9.0),
            };
            let climb = (lift * rate).max(-(0.9 + 0.32 * height));
            // Abranda a tempo de parar antes do limite da área.
            let brake = 2.0 * 0.09 * self.gravity;
            let within = |wanted: f64, at: f64| {
                let room = (limit - 10.0 - at * wanted.signum()).max(0.0);
                wanted.signum() * wanted.abs().min((brake * room).sqrt())
            };
            let flat = V(
                within(stick.0 * pace, place.0),
                within(stick.1 * pace, place.1),
                0.0,
            );
            return self.pursue(flat + up * climb, 0.27);
        }
        self.autopilot()
    }

    /// Manual: o comando inclina o veículo e `lift` sobe ou desce o impulso, que fica onde
    /// está. No Garça, o mesmo em pairado, com as naceles para cima. No dirigível, o comando
    /// é a força horizontal das ventoinhas, `lift` a vertical e sem comando fica à deriva.
    fn manual(&mut self, stick: V, lift: f64) -> V {
        let up = V(0.0, 0.0, 1.0);
        self.phase = if self.settled() {
            Phase::Landed
        } else {
            Phase::Pilot
        };
        if lift > 0.0 {
            self.shut = false;
        }
        if self.craft == Craft::Dirigivel {
            if self.settled() && lift <= 0.0 {
                self.shut = true;
            }
            self.wanted = V::default();
            if !self.shut {
                let full = self.full_thrust();
                let neutral = self.mass() * self.gravity * (1.0 - self.buoyancy);
                self.wanted = (stick * full + up * (neutral + 0.3 * lift * full)).within(full);
            }
            return up;
        }
        let least = if self.demand > 0.0 || lift > 0.0 {
            MIN_THROTTLE
        } else {
            0.0
        };
        // Abaixo do mínimo o motor apaga.
        let wanted = self.demand + lift * 0.7 * TICK;
        self.demand = if self.shut || (wanted < MIN_THROTTLE && lift < 0.0) {
            0.0
        } else {
            wanted.clamp(least, 1.0)
        };
        (stick * 0.36 + up).unit()
    }

    /// Depois do primeiro contacto, encosta o veículo ao declive com pouco impulso e corta o
    /// motor quando as pernas o suportam. Devolve a direção pretendida, ou `None` em voo.
    fn touchdown(&mut self) -> Option<V> {
        let feet = self.standing();
        self.loaded = if feet > 0 { self.loaded + 1 } else { 0 };
        let drift = self.velocity.flat();
        let quiet = self.spin.length() < 0.12;
        let ship = self.craft == Craft::Dirigivel;
        if (feet >= 3 && quiet && self.velocity.2 < 0.5) || self.loaded > 40 {
            self.shut = true;
            self.demand = 0.0;
            self.wanted = V::default();
            if self.mode == Mode::Auto && self.away(self.site) < CAPTURE {
                self.pending = false;
            }
        } else if self.loaded > 1 {
            // Cortar com o veículo ainda a rodar fazia-o tombar para o lado mais baixo.
            // Com três pés, o impulso só tirava atrito aos apoios e o veículo escorregava.
            let share = if feet >= 3 { 0.15 } else { 0.45 };
            self.demand = (share / self.full_lift()).clamp(MIN_THROTTLE, 1.0);
            if ship {
                self.wanted = V(0.0, 0.0, -0.1 * self.mass() * self.gravity);
            }
        }
        (self.shut || self.loaded > 1).then(|| (self.lie() - drift * 0.25).unit())
    }

    /// Roda a proa para `course`. Sem rumo definido, mantém a proa.
    pub(super) fn face(&mut self, course: V) {
        if course.flat().length() < 1.0 {
            self.yaw = 0.0;
            return;
        }
        let (ahead, way) = (self.heading(), course.flat().unit());
        let across = ahead.cross(way).2;
        let error = if ahead.dot(way) < 0.0 {
            if across < 0.0 { -1.0 } else { 1.0 }
        } else {
            across
        };
        self.yaw = (1.2 * error).clamp(-0.6, 0.6);
    }

    fn autopilot(&mut self) -> V {
        let up = V(0.0, 0.0, 1.0);
        if self.shut {
            self.divert = None;
            if self.settled() {
                self.phase = Phase::Landed;
            }
            // Parte quando há destino e o depósito chega, e nunca repete o mesmo pouso.
            let leave = self.pending
                && !self.unpowered()
                && self.away(self.site) > self.reach()
                && (self.settled() || self.tick < 20)
                && self.fraction() >= (self.need(self.site, self.mass()) + RESERVE).min(0.99);
            if !leave {
                self.demand = 0.0;
                self.wanted = V::default();
                return up;
            }
            self.shut = false;
            self.loaded = 0;
            self.calm = 0;
            self.phase = Phase::Ascent;
            self.plan_dive();
        }
        if self.unpowered() {
            if let Some(aim) = self.touchdown() {
                return aim;
            }
            if let Some(aim) = self.autorotate(None) {
                return aim;
            }
        }
        // Sem combustível para continuar, pousa já e segue depois de reabastecer.
        // A cair de barriga o motor está desligado: acaba a queda, que não gasta, e só depois desvia.
        if self.divert.is_none()
            && self.dive != super::skydive::Dive::Belly
            && self.fraction() < 0.05
            && self.away(self.site) > 20.0
        {
            self.divert = Some(self.below().0);
            self.dive = super::skydive::Dive::Off;
        }
        let target = self.divert.unwrap_or(self.site);
        let gap = target - self.place.flat();
        let distance = gap.length();
        let feet = self.feet();
        // Num declive, trava para o ponto mais alto sob os pés, que toca primeiro.
        let base = (0..4)
            .map(|i| {
                let (x, y) = diagonal(i);
                let reach = self.build.foot;
                ground(&self.terrain, target.0 + x * reach, target.1 + y * reach)
            })
            .fold(ground(&self.terrain, target.0, target.1), f64::max);
        let height = feet - base;
        let ship = self.craft == Craft::Dirigivel;
        let spare = 0.35 * (self.build.thrust - 1.0) * self.gravity;
        if self.phase != Phase::Ascent
            && distance < CAPTURE
            && height < 30.0
            && let Some(aim) = self.touchdown()
        {
            return aim;
        }
        if self.divert.is_none() {
            let ridge = if self.dive == super::skydive::Dive::Off {
                base
            } else {
                self.terrain_ahead(target).0
            };
            if let Some(aim) = self.skydive(gap, base, ridge) {
                self.phase = if self.dive == super::skydive::Dive::Belly {
                    Phase::Transit
                } else {
                    Phase::Ascent
                };
                return aim;
            }
        }
        let drift = self.velocity.flat().length();
        if self.craft.steers() {
            // Junto ao destino mantém a proa, para não rodar sobre ele. Com vento, o dirigível
            // aponta à velocidade no ar.
            let course = match () {
                () if distance < 8.0 => V::default(),
                () if ship && self.wind != V::default() => self.velocity - self.wind,
                () if drift > 2.0 => self.velocity,
                () => gap,
            };
            self.face(course);
        }
        // Altura mínima: cone sobre o destino e folga sobre o relevo do caminho.
        let near = if self.phase == Phase::Final {
            distance < 4.0
        } else {
            distance < 1.5 && drift < 0.7
        };
        let (ridge, passable) = self.terrain_ahead(target);
        let (over, _) = self.craft.margins();
        let floor = (base + self.cone(distance)).max(ridge + over) - feet;
        let falling = |h: f64| {
            if ship {
                -(0.3 + 0.12 * h.max(0.0)).min(1.8)
            } else {
                -(0.8 + (2.0 * spare * (h - 2.0).max(0.0)).sqrt() * 0.8)
            }
        };
        if !ship && (near && height > 2.0 || !near && floor < -2.0) && self.velocity.2 < -1.5 {
            self.lead = 0.64 * spare;
        }
        let climb = if near {
            falling(height)
        } else if floor > 0.0 {
            (0.5 * floor).min(self.climb_rate())
        } else {
            falling(-floor)
        };
        if self.phase == Phase::Ascent && floor > 4.0 {
            // Sobe na vertical até passar o relevo mais próximo.
            return self.pursue(up * climb.max(1.5), 0.10);
        }
        self.phase = if near && height < 60.0 {
            Phase::Final
        } else {
            Phase::Transit
        };
        let (pace, braking) = self.pace(distance, self.cruise_speed(self.mass()));
        let along = self.velocity.dot(gap.unit());
        if let Some(slowing) = braking.filter(|_| along > 0.85 * pace) {
            self.feed = gap.unit() * -slowing;
        }
        let most = if height < 15.0 && distance < 60.0 {
            0.10
        } else if matches!(self.craft, Craft::Quad | Craft::Libelinha) {
            0.45
        } else {
            0.25
        };
        self.pursue(gap.unit() * pace.min(passable) + up * climb, most)
    }

    /// Com vento, o limite de inclinação soma o que é preciso só para lhe resistir.
    pub(super) fn leaning(&self, most: f64, drag: V, weight: f64) -> f64 {
        if self.wind == V::default() {
            most
        } else {
            (most + drag.flat().length() / weight).min(0.6)
        }
    }

    /// Persegue uma velocidade. `most` limita a tangente da inclinação.
    pub(super) fn pursue(&mut self, wanted: V, most: f64) -> V {
        if self.fuel <= 0.0 {
            self.cause = Cause::Fuel;
        } else if self.failed {
            self.cause = Cause::Failure;
        }
        match self.craft {
            Craft::Garca => return self.winged(wanted, most),
            Craft::Dirigivel => return self.floating(wanted),
            _ => {}
        }
        let error = wanted - self.velocity;
        let mass = self.mass();
        let drag = self.drag();
        let most = self.leaning(most, drag, mass * self.gravity);
        let rise = (mass * (self.gravity + self.lead + 1.5 * error.2) - drag.2)
            .max(0.15 * mass * self.gravity);
        let side =
            (error.flat() * (0.55 * mass) + self.feed * mass - drag.flat()).within(most * rise);
        let force = side + V(0.0, 0.0, rise);
        let along = force.dot(self.up()).max(0.0) / self.full_thrust();
        self.demand = if along < MIN_THROTTLE * 0.7 {
            0.0
        } else {
            along.clamp(MIN_THROTTLE, 1.0)
        };
        force.unit()
    }
}
