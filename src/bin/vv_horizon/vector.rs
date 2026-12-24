//! Vetores e rotações em vírgula flutuante. Só usa `+ - * /` e `sqrt`, cujo resultado o
//! IEEE 754 fixa, tal como o caminho determinístico do `vv-rocket`.
use std::ops::{Add, Mul, Sub};

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct V(pub f64, pub f64, pub f64);

impl Add for V {
    type Output = V;
    fn add(self, o: V) -> V {
        V(self.0 + o.0, self.1 + o.1, self.2 + o.2)
    }
}

impl Sub for V {
    type Output = V;
    fn sub(self, o: V) -> V {
        V(self.0 - o.0, self.1 - o.1, self.2 - o.2)
    }
}

impl Mul<f64> for V {
    type Output = V;
    fn mul(self, k: f64) -> V {
        V(self.0 * k, self.1 * k, self.2 * k)
    }
}

impl V {
    pub fn dot(self, o: V) -> f64 {
        self.0 * o.0 + self.1 * o.1 + self.2 * o.2
    }

    pub fn cross(self, o: V) -> V {
        V(
            self.1 * o.2 - self.2 * o.1,
            self.2 * o.0 - self.0 * o.2,
            self.0 * o.1 - self.1 * o.0,
        )
    }

    pub fn length(self) -> f64 {
        self.dot(self).sqrt()
    }

    pub fn unit(self) -> V {
        self * (1.0 / self.length().max(1e-12))
    }

    /// Reduz o comprimento a `most`, sem mudar a direção.
    pub fn within(self, most: f64) -> V {
        let length = self.length();
        if length > most {
            self * (most / length)
        } else {
            self
        }
    }

    pub fn flat(self) -> V {
        V(self.0, self.1, 0.0)
    }
}

/// Quaternião unitário do corpo para o mundo.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Q(pub f64, pub V);

impl Q {
    pub const UPRIGHT: Q = Q(1.0, V(0.0, 0.0, 0.0));

    /// Rotação que leva os eixos x, y e z do corpo para três direções ortonormadas.
    pub fn axes(x: V, y: V, z: V) -> Q {
        let trace = x.0 + y.1 + z.2;
        let quarter = |v: f64| (v.max(0.0) / 4.0).sqrt();
        let [w, a, b, c] = [
            quarter(1.0 + trace),
            quarter(1.0 + x.0 - y.1 - z.2),
            quarter(1.0 - x.0 + y.1 - z.2),
            quarter(1.0 - x.0 - y.1 + z.2),
        ];
        // Parte da maior componente, para não dividir por um valor próximo de zero.
        let most = w.max(a).max(b).max(c);
        let k = 1.0 / (4.0 * most);
        if most == w {
            Q(w, V(y.2 - z.1, z.0 - x.2, x.1 - y.0) * k)
        } else if most == a {
            Q((y.2 - z.1) * k, V(a, (y.0 + x.1) * k, (z.0 + x.2) * k))
        } else if most == b {
            Q((z.0 - x.2) * k, V((y.0 + x.1) * k, b, (z.1 + y.2) * k))
        } else {
            Q((x.1 - y.0) * k, V((z.0 + x.2) * k, (z.1 + y.2) * k, c))
        }
    }

    pub fn turn(self, v: V) -> V {
        let t = self.1.cross(v) * 2.0;
        v + t * self.0 + self.1.cross(t)
    }

    pub fn back(self, v: V) -> V {
        Q(self.0, self.1 * -1.0).turn(v)
    }

    pub fn spin(self, rate: V, dt: f64) -> Q {
        let half = rate * (dt / 2.0);
        let w = self.0 - self.1.dot(half);
        let v = self.1 + half * self.0 + self.1.cross(half);
        let scale = 1.0 / (w * w + v.dot(v)).sqrt();
        Q(w * scale, v * scale)
    }
}
