//! Planeamento no chão ou na água, repartido por passos. Cada passo gasta um número fixo de unidades
//! de trabalho, nunca de relógio. O planeador corre de novo em cada passo e vai buscar aqui o que já
//! fez, pela ordem em que o pede: enquanto há trabalho por fazer, o avião espera parado.
use super::super::route::Route;
use super::super::route::mesh::{Mesh, Search};
use super::super::vector::V;
use std::any::Any;

/// Unidades de um passo. Uma unidade anda pelos dois microssegundos na máquina de desenvolvimento.
pub const BUDGET: u32 = 5_000;

/// Ainda falta trabalho.
pub struct Later;

/// O que fazer com o resultado.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Then {
    /// Um pedido novo, ainda por aceitar ou recusar. `moved` se o sítio não é o pedido.
    Request { moved: bool },
    /// Seguir para o destino já aceite.
    Onward,
    /// Ir até ao sítio atual, numa paragem.
    Keep,
}

pub struct Job {
    pub then: Then,
    pub site: V,
    /// De onde se planeia, com o vento e os contadores desse momento.
    pub here: V,
    pub wind: V,
    pub tries: usize,
    pub landings: u32,
    /// Passo em que começou.
    pub born: u32,
    /// Passos seguidos fora do chão.
    pub aloft: u32,
    /// Um pedido posterior foi recusado: o resultado deste já não muda o aviso.
    pub quiet: bool,
    done: Vec<Box<dyn Any + Send>>,
    at: usize,
    search: Option<Search>,
    left: u32,
    fresh: bool,
    /// Unidades gastas no último passo.
    pub spent: u32,
}

impl Job {
    pub fn new(then: Then, site: V, here: V) -> Self {
        Self {
            then,
            site,
            here,
            wind: V::default(),
            tries: 0,
            landings: 0,
            born: 0,
            aloft: 0,
            quiet: false,
            done: Vec::new(),
            at: 0,
            search: None,
            left: 0,
            fresh: true,
            spent: 0,
        }
    }

    /// Começa um passo com `budget` unidades.
    pub fn begin(&mut self, budget: u32) {
        (self.at, self.left, self.fresh, self.spent) = (0, budget, true, 0);
    }

    /// Esquece o que fez, para planear de `here`.
    pub fn restart(&mut self, here: V) {
        (self.here, self.search) = (here, None);
        self.done.clear();
    }

    fn kept<T: Clone + 'static>(&mut self) -> Option<T> {
        let found = self.done.get(self.at)?.downcast_ref::<T>()?.clone();
        self.at += 1;
        Some(found)
    }

    fn keep<T: Clone + Send + 'static>(&mut self, value: T) -> T {
        self.done.push(Box::new(value.clone()));
        self.at += 1;
        value
    }

    /// Uma conta indivisível de `units`. Só passa do que sobra se for a primeira do passo.
    pub fn once<T: Clone + Send + 'static>(
        &mut self,
        units: u32,
        make: impl FnOnce() -> T,
    ) -> Result<T, Later> {
        if let Some(found) = self.kept() {
            return Ok(found);
        }
        if !self.fresh && units > self.left {
            return Err(Later);
        }
        self.fresh = false;
        self.left = self.left.saturating_sub(units);
        self.spent += units;
        Ok(self.keep(make()))
    }

    /// Rota de `from` a `to`, em micrómetros. Com `only_reach`, só diz se a há.
    pub fn route(
        &mut self,
        mesh: &Mesh,
        from: (i64, i64),
        to: (i64, i64),
        only_reach: bool,
    ) -> Result<Route, Later> {
        if let Some(found) = self.kept() {
            return Ok(found);
        }
        if !self.fresh && self.left == 0 {
            return Err(Later);
        }
        self.fresh = false;
        let before = self.left;
        let search = self
            .search
            .get_or_insert_with(|| Search::new(mesh, from, to, only_reach));
        let found = search.work(mesh, &mut self.left);
        self.spent += before - self.left;
        let Some(route) = found else {
            return Err(Later);
        };
        self.search = None;
        Ok(self.keep(route))
    }
}
