// The thinking orbs: small dot spheres, drawn live on a canvas, one per kind of
// work a turn is doing (Orb.tsx draws them; liveLabel.ts's liveOrb picks one).
// Ported from the "Thinking Orbs" specimen artifact.
//
// Each kind has `make` (its dots, built once per level of detail) and `draw`
// (one frame at time `t`, in seconds). `lod` is 1 at full size; small orbs
// (chip size) use a lighter dot set so they still read.

export type OrbKind =
  | "working" // a tool call or agent is running
  | "searching" // one search or lookup
  | "solving" // reasoning, deciding what to do next
  | "listening" // the user is typing
  | "connecting" // several sources read and cross-referenced
  | "weaving" // pulling earlier context together (summarizing, recall)
  | "composing" // the reply is streaming
  | "breathing" // queued, or the model is loading: no progress implied
  | "shaping"; // building a structured result

export type OrbGeo = { cx: number; cy: number; R: number; b: number };
type State = Record<string, unknown>;
type Vec = [number, number, number];

const TAU = Math.PI * 2;
const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));
const ease = (x: number) => (x < 0.5 ? 2 * x * x : 1 - (-2 * x + 2) ** 2 / 2);
const back = (x: number) => {
  const c = 2.2;
  return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2;
};
const hi = (lod: number) => lod > 0.5;

function rng(seed: number) {
  let s = seed;
  return () => {
    s |= 0;
    s = (s + 0x6d2b79f5) | 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const hash = (a: number, b: number) => {
  const r = rng(a * 9301 + b * 49297 + 7);
  r();
  return r();
};

// Evenly spread points on a unit sphere.
function fib(n: number): Vec[] {
  const p: Vec[] = [];
  const g = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < n; i++) {
    const y = 1 - (2 * (i + 0.5)) / n;
    const r = Math.sqrt(1 - y * y);
    p.push([Math.cos(g * i) * r, y, Math.sin(g * i) * r]);
  }
  return p;
}

// Rotate about y, then x.
function rot(x: number, y: number, z: number, ay: number, ax: number): Vec {
  let c = Math.cos(ay);
  let s = Math.sin(ay);
  [x, z] = [x * c + z * s, -x * s + z * c];
  c = Math.cos(ax);
  s = Math.sin(ax);
  [y, z] = [y * c - z * s, y * s + z * c];
  return [x, y, z];
}

// The whole orb's opacity, for crossfading one kind into the next.
let fade = 1;

function dot(g: CanvasRenderingContext2D, x: number, y: number, r: number, a: number) {
  g.globalAlpha = clamp(a, 0, 1) * fade;
  g.beginPath();
  g.arc(x, y, Math.max(r, 0.3), 0, TAU);
  g.fill();
}

// A point on the sphere: nearer dots are bigger and more opaque.
function P(g: CanvasRenderingContext2D, o: OrbGeo, p: Vec, k = 1, am = 1) {
  const d = (p[2] + 1) / 2;
  dot(g, o.cx + p[0] * o.R, o.cy - p[1] * o.R, o.b * (0.45 + 0.75 * d) * k, (0.14 + 0.86 * d) * am);
}

type Ring = { y: number; r: number; m: number };
function rings(count: number, per: number, min: number): Ring[] {
  return Array.from({ length: count }, (_, j) => {
    const y = Math.cos((Math.PI * (j + 0.5)) / count);
    const r = Math.sqrt(1 - y * y);
    return { y, r, m: Math.max(min, Math.round(r * per)) };
  });
}

type Kind<S extends State> = {
  make: (lod: number) => S;
  draw: (g: CanvasRenderingContext2D, s: S, t: number, o: OrbGeo) => void;
};
const kind = <S extends State>(k: Kind<S>) => k as unknown as Kind<State>;

const KINDS: Record<OrbKind, Kind<State>> = {
  // Particles drift on tangled orbits.
  working: kind({
    make(lod) {
      const r = rng(11);
      const n = hi(lod) ? 110 : 26;
      return {
        ps: Array.from({ length: n }, () => ({
          a1: r() * TAU,
          a2: r() * TAU,
          rad: 0.25 + 0.75 * Math.sqrt(r()),
          sp: (0.4 + r() * 1.3) * (r() < 0.5 ? -1 : 1),
          ph: r() * TAU,
          sz: 0.6 + r() * 1.2,
        })),
      };
    },
    draw(g, s, t, o) {
      for (const q of s.ps) {
        const a = q.ph + t * q.sp;
        const w = q.rad + 0.05 * Math.sin(t * 3 + q.ph);
        P(g, o, rot(Math.cos(a) * w, 0, Math.sin(a) * w, q.a1, q.a2), q.sz);
      }
    },
  }),

  // A scan meridian sweeps a dotted globe.
  searching: kind({
    make: (lod) => ({ p: fib(hi(lod) ? 304 : 72) }),
    draw(g, s, t, o) {
      const ay = t * 0.35;
      const sc = ((t * 1.5) % TAU) - Math.PI;
      for (const q of s.p) {
        const p = rot(q[0], q[1], q[2], ay, 0.3);
        let d = Math.atan2(p[0], p[2]) - sc;
        d = Math.atan2(Math.sin(d), Math.cos(d));
        const b = Math.exp(-((d / 0.22) ** 2));
        P(g, o, p, 1 + 1.4 * b, 0.5 + 0.5 * b);
      }
    },
  }),

  // Bands scramble, then click back solved.
  solving: kind({
    make: (lod) => ({ bands: rings(hi(lod) ? 11 : 6, hi(lod) ? 17 : 8, 3) }),
    draw(g, s, t, o) {
      const T = 3.4;
      const cyc = Math.floor(t / T);
      const u = (t % T) / T;
      const e = u < 0.35 ? ease(u / 0.35) : u < 0.5 ? 1 : u < 0.64 ? 1 - back((u - 0.5) / 0.14) : 0;
      s.bands.forEach((b, j) => {
        const off = (hash(j, cyc) - 0.5) * 3.4 * e + t * 0.3;
        for (let i = 0; i < b.m; i++) {
          const a = (TAU * i) / b.m + off;
          P(g, o, rot(Math.cos(a) * b.r, b.y, Math.sin(a) * b.r, 0, 0.35), 1.15);
        }
      });
    },
  }),

  // A waveform rolls through the rings.
  listening: kind({
    make: (lod) => ({ rings: rings(hi(lod) ? 9 : 5, hi(lod) ? 20 : 9, 4) }),
    draw(g, s, t, o) {
      s.rings.forEach((b, j) => {
        const w = Math.sin(t * 3.2 - j * 0.85);
        const rr = b.r * (1 + 0.08 * w);
        for (let i = 0; i < b.m; i++) {
          const a = (TAU * i) / b.m + t * 0.25;
          P(g, o, rot(Math.cos(a) * rr, b.y * (1 + 0.03 * w), Math.sin(a) * rr, 0, 0.3), 1 + 0.6 * Math.max(0, w), 0.55 + 0.45 * (w * 0.5 + 0.5));
        }
      });
    },
  }),

  // A constellation wires itself.
  connecting: kind({
    make(lod) {
      const r = rng(5);
      const n = hi(lod) ? 48 : 16;
      const p = fib(n).map((q) => {
        const v = q.map((c) => c + (r() - 0.5) * 0.35);
        const m = Math.hypot(...v);
        return v.map((c) => (c / m) * (0.82 + r() * 0.18)) as Vec;
      });
      // Each point joins its two nearest neighbours, in a shuffled order.
      const keys = new Set<string>();
      p.forEach((a, i) => {
        p.map((b, j): [number, number] => [j, Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])])
          .filter(([j]) => j !== i)
          .sort((x, y) => x[1] - y[1])
          .slice(0, 2)
          .forEach(([j]) => keys.add(i < j ? `${i}-${j}` : `${j}-${i}`));
      });
      const e = [...keys].map((k) => k.split("-").map(Number) as [number, number]).sort(() => r() - 0.5);
      return { p, e, sz: p.map(() => 0.8 + r() * 1.5) };
    },
    draw(g, s, t, o) {
      const T = 7;
      const u = (t % T) / T;
      const pr = clamp(u / 0.6, 0, 1);
      const f = u > 0.85 ? 1 - (u - 0.85) / 0.15 : 1;
      const q = s.p.map((v) => rot(v[0], v[1], v[2], t * 0.3, 0.25));
      g.lineWidth = Math.max(0.5, o.b * 0.35);
      s.e.forEach(([a, b], k) => {
        const v = clamp((pr * s.e.length - k) / 2, 0, 1) * f;
        if (v <= 0) return;
        const A = q[a];
        const B = q[b];
        g.globalAlpha = v * (0.1 + 0.45 * ((A[2] + B[2] + 2) / 4)) * fade;
        g.beginPath();
        g.moveTo(o.cx + A[0] * o.R, o.cy - A[1] * o.R);
        g.lineTo(o.cx + B[0] * o.R, o.cy - B[1] * o.R);
        g.stroke();
      });
      q.forEach((p, i) => P(g, o, p, s.sz[i]));
    },
  }),

  // Three strands plait around the sphere.
  weaving: kind({
    make: (lod) => ({ C: hi(lod) ? 12 : 6, R: hi(lod) ? 13 : 6 }),
    draw(g, s, t, o) {
      for (let c = 0; c < s.C; c++) {
        const base = (TAU * c) / s.C;
        const lon = base + t * 0.35;
        for (let k = 0; k < s.R; k++) {
          const y = -0.92 + (1.84 * k) / (s.R - 1);
          const r = Math.sqrt(1 - y * y);
          let h = 0;
          for (let i = 0; i < 3; i++) {
            const ys = 0.78 * Math.sin(base + t * 1.6 + (i * TAU) / 3);
            h = Math.max(h, Math.exp(-(((y - ys) / 0.17) ** 2)));
          }
          P(g, o, rot(Math.sin(lon) * r, y, Math.cos(lon) * r, 0, 0.12), 0.65 + 1.7 * h, 0.3 + 0.7 * h);
        }
      }
    },
  }),

  // An undulating multi-band sash.
  composing: kind({
    make: (lod) => ({ K: hi(lod) ? 140 : 40, N: hi(lod) ? 4 : 3 }),
    draw(g, s, t, o) {
      const ay = t * 0.5;
      for (let c = 0; c < s.K; c++) {
        const lon = (TAU * c) / s.K;
        const yc = 0.1 * Math.sin(3 * lon + t * 1.1);
        const hh = 0.24 + 0.12 * Math.sin(2 * lon + t * 1.4) + 0.06 * Math.sin(5 * lon - t * 2.1);
        for (let k = 0; k < s.N; k++) {
          const y = yc + hh * (-1 + (2 * k) / (s.N - 1));
          P(g, o, rot(Math.sin(lon + ay) * 0.95, y, Math.cos(lon + ay) * 0.95, 0, 0.5), 0.75);
        }
      }
    },
  }),

  // A ring slowly morphing.
  breathing: kind({
    make: (lod) => ({ N: hi(lod) ? 150 : 48, rows: hi(lod) ? [-0.04, 0, 0.04] : [0] }),
    draw(g, s, t, o) {
      for (let i = 0; i < s.N; i++) {
        const a = (TAU * i) / s.N + t * 0.05;
        const r = 0.72 + 0.07 * Math.sin(3 * a + t * 0.9) + 0.05 * Math.sin(5 * a - t * 0.7 + 1) + 0.03 * Math.sin(2 * a + t * 0.5 + 2);
        for (const off of s.rows) {
          dot(g, o.cx + Math.cos(a) * (r + off) * o.R, o.cy + Math.sin(a) * (r + off) * o.R, o.b * (off ? 0.6 : 0.85), off ? 0.45 : 0.95);
        }
      }
    },
  }),

  // Circle → triangle → square.
  shaping: kind({
    make: (lod) => ({ n: hi(lod) ? 24 : 12 }),
    draw(g, s, t, o) {
      const shape = (k: number, u: number): [number, number] => {
        if (k === 0) {
          const a = -Math.PI / 2 + TAU * u;
          return [Math.cos(a) * 0.8, Math.sin(a) * 0.8];
        }
        const n = k === 1 ? 3 : 4;
        const st = k === 1 ? -Math.PI / 2 : (-3 * Math.PI) / 4;
        const rad = k === 1 ? 0.9 : 0.98;
        const e = Math.floor(u * n) % n;
        const f = u * n - Math.floor(u * n);
        const v = (j: number) => [Math.cos(st + (TAU * j) / n) * rad, Math.sin(st + (TAU * j) / n) * rad];
        const A = v(e);
        const B = v(e + 1);
        return [A[0] + (B[0] - A[0]) * f, A[1] + (B[1] - A[1]) * f + (k === 1 ? 0.12 : 0)];
      };
      const T = 3.6;
      const idx = Math.floor(t / T) % 3;
      const u = (t % T) / T;
      const m = u < 0.68 ? 0 : ease((u - 0.68) / 0.32);
      for (let i = 0; i < s.n; i++) {
        const a = shape(idx, i / s.n);
        const b = shape((idx + 1) % 3, i / s.n);
        dot(g, o.cx + (a[0] + (b[0] - a[0]) * m) * o.R, o.cy + (a[1] + (b[1] - a[1]) * m) * o.R, o.b * 1.15, 0.95);
      }
    },
  }),
} as Record<OrbKind, Kind<State>>;

// Chip-size orbs get the lighter dot set.
export function lodFor(size: number): number {
  return size >= 40 ? 1 : 0.3;
}

export function makeOrb(k: OrbKind, lod: number): State {
  return KINDS[k].make(lod);
}

// Draws one frame of `k` at opacity `alpha` (for crossfades). The caller sets
// fillStyle and strokeStyle.
export function drawOrb(g: CanvasRenderingContext2D, k: OrbKind, state: State, t: number, geo: OrbGeo, alpha = 1) {
  fade = alpha;
  KINDS[k].draw(g, state, t, geo);
  fade = 1;
}
