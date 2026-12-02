"""Visualizzatore interattivo per le MCP App: una pagina autonoma (iframe `Embed`) con canvas 2D e niente librerie.

- modello 3D (fil di ferro): trascina per ruotare, Maiusc/tasto destro/due dita per spostare, rotella o pizzico per lo
  zoom, doppio clic per inquadrare; viste predefinite in alto a destra, rotazione a scatti in basso a destra.
- tavola 2D (SVG): spostamento e zoom con gli stessi gesti.

Tutto avviene nel browser: girare o ingrandire non chiama il server. La camera sopravvive al ricaricamento dell'iframe
(per esempio quando cambia la selezione) grazie a `window.name`, che resta legato al riquadro.
Il tema segue `prefers-color-scheme`: l'iframe non vede le variabili dell'host.
"""

import json

from .theme import INK, PAPER, SIGNAL, SIGNAL_DARK

_STYLE = f"""
:root {{ color-scheme: light dark; --paper:{PAPER}; --grid:rgba(15,34,51,.06); --ink:{INK}; --dim:#a3acb5; --sig:{SIGNAL};
  --btn:rgba(255,255,255,.92); --btn-b:rgba(15,34,51,.12); --btn-t:{INK}; --quote:#1f5fa8; --hatch:#8a939c; --draft:#c0392b;
  --shade:#b0bcc8; --shade-dim:#d3d8dd; }}
@media (prefers-color-scheme: dark) {{ :root {{ --paper:#17191c; --grid:rgba(255,255,255,.05); --ink:#dfe5ea; --dim:#56606a;
  --sig:{SIGNAL_DARK}; --btn:rgba(38,38,36,.92); --btn-b:rgba(255,255,255,.12); --btn-t:#ecebe8; --quote:#7fb2ff;
  --hatch:#6f7880; --draft:#ff7b6b; --shade:#7f8b97; --shade-dim:#454c53; }} }}
* {{ box-sizing:border-box; }}
html,body {{ margin:0; height:100%; overflow:hidden; background:var(--paper);
  font:12px ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif; color:var(--btn-t); }}
body.m {{ background-image:linear-gradient(var(--grid) 1px, transparent 1px), linear-gradient(90deg, var(--grid) 1px, transparent 1px);
  background-size:16px 16px; }}
#gl {{ position:absolute; inset:0; width:100%; height:100%; pointer-events:none; }}
#c, #s {{ position:absolute; inset:0; width:100%; height:100%; touch-action:none; cursor:grab; }}
#c.drag, #s.drag {{ cursor:grabbing; }}
#s {{ background-image:none; }}
#s svg {{ position:absolute; inset:0; display:block; }}
.bar {{ position:absolute; display:flex; gap:2px; padding:2px; border-radius:8px; background:var(--btn);
  border:1px solid var(--btn-b); box-shadow:0 1px 3px rgba(0,0,0,.08); }}
.tr {{ top:8px; right:8px; }} .br {{ bottom:8px; right:8px; }} .bl {{ bottom:8px; left:8px; padding:2px; }}
.info .i {{ all:unset; cursor:help; width:22px; height:22px; border-radius:50%; text-align:center; line-height:22px;
  font:italic 600 13px Georgia,serif; color:var(--btn-t); }}
.info .tip {{ display:none; position:absolute; left:0; bottom:30px; width:max-content; max-width:min(300px,70vw); padding:8px 10px;
  border-radius:8px; background:var(--btn); border:1px solid var(--btn-b); box-shadow:0 2px 8px rgba(0,0,0,.15);
  color:var(--btn-t); line-height:1.5; font-size:11.5px; }}
.info:hover .tip, .info:focus-within .tip {{ display:block; }}
.bar button {{ all:unset; cursor:pointer; padding:4px 9px; border-radius:6px; font-weight:500; color:var(--btn-t);
  line-height:16px; min-width:16px; text-align:center; }}
.bar button:hover {{ background:rgba(127,127,127,.14); }}
.bar button.on {{ background:var(--sig); color:#fff; }}
.bar button svg {{ width:14px; height:14px; display:block; stroke:currentColor; fill:none; stroke-width:2; }}
.nw-l {{ fill:none; vector-effect:non-scaling-stroke; }}
.nw-l-visible,.nw-l-section,.nw-l-cornice,.nw-l-cartiglio,.nw-l-testo {{ stroke:var(--ink); }}
.nw-l-hidden {{ stroke:var(--dim); }} .nw-l-retino {{ stroke:var(--hatch); }} .nw-l-quote {{ stroke:var(--quote); }}
.nw-l-bozza {{ stroke:var(--draft); }} .nw-l-evidenza {{ stroke:var(--sig); }} .nw-l-sfondo {{ stroke:var(--dim); }}
.nw-t {{ fill:var(--ink); }} .nw-t-quote {{ fill:var(--quote); }} .nw-t-bozza {{ fill:var(--draft); }}
"""

_ICONS = {
    "ccw": '<svg viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>',
    "cw": '<svg viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/></svg>',
    "up": '<svg viewBox="0 0 24 24"><path d="m18 15-6-6-6 6"/></svg>',
    "down": '<svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>',
    "fit": '<svg viewBox="0 0 24 24"><path d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3"/></svg>',
}

# Gesti comuni (pan/zoom) + modello 3D. Nessuna doppia graffa nel codice: il testo passa intatto nei template di Prefab.
_JS_COMMON = r"""
const ST = (() => { try { return JSON.parse(window.name || '0') || {}; } catch (e) { return {}; } })();
const save = (o) => { try { window.name = JSON.stringify(Object.assign(ST, o)); } catch (e) {} };
function gestures(el, h) {
  const pts = new Map(); let last = null, pinch = null;
  el.addEventListener('contextmenu', e => e.preventDefault());
  el.addEventListener('pointerdown', e => { el.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]);
    last = [e.clientX, e.clientY]; el.classList.add('drag');
    if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = Math.hypot(a[0] - b[0], a[1] - b[1]); } });
  el.addEventListener('pointermove', e => { if (!pts.has(e.pointerId)) return; pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (pts.size === 2) { const [a, b] = [...pts.values()]; const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      if (pinch) h.zoom(d / pinch, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2); pinch = d; return; }
    const dx = e.clientX - last[0], dy = e.clientY - last[1]; last = [e.clientX, e.clientY];
    if (e.shiftKey || e.buttons === 2 || e.buttons === 4 || !h.rotate) h.pan(dx, dy); else h.rotate(dx, dy); });
  const up = e => { pts.delete(e.pointerId); pinch = null; if (!pts.size) el.classList.remove('drag'); };
  el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
  el.addEventListener('wheel', e => { e.preventDefault();
    // rotella del mouse: scatti multipli di 120 (wheelDeltaY); trackpad: valori fini. Pizzico = ctrlKey -> zoom.
    const wheel = e.wheelDeltaY ? (Math.abs(e.wheelDeltaY) % 120 === 0 && e.deltaX === 0) : e.deltaMode !== 0;
    if (!e.ctrlKey && !wheel) h.pan(-e.deltaX, -e.deltaY);
    else h.zoom(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)), e.clientX, e.clientY); }, { passive: false });
  el.addEventListener('dblclick', () => h.fit());
}
"""

_JS_MODEL = r"""
const D = __DATA__;
const cv = document.getElementById('c'), cx = cv.getContext('2d'), gv = document.getElementById('gl');
const PRE = { iso: [-45, 30], top: [-90, 89.9], front: [-90, 0], right: [0, 0] };
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const rgb = n => { const h = css(n).replace('#', ''); return [0, 2, 4].map(i => parseInt(h.substr(i, 2), 16) / 255); };
let cam = (ST.key === D.key && ST.cam) ? ST.cam : { az: -45, el: 30, zoom: 1, px: 0, py: 0, view: 'iso' };
const R = D.radius || 1, C = D.center || [0, 0, 0];
function basis() { const a = cam.az * Math.PI / 180, e = cam.el * Math.PI / 180;
  const c = [Math.cos(e) * Math.cos(a), Math.cos(e) * Math.sin(a), Math.sin(e)], r = [-Math.sin(a), Math.cos(a), 0];
  const u = [c[1] * r[2] - c[2] * r[1], c[2] * r[0] - c[0] * r[2], c[0] * r[1] - c[1] * r[0]]; return [r, u, c]; }

// ---- ombreggiatura WebGL (facoltativa: senza WebGL o senza mesh resta il fil di ferro) ----
let GL = null;
function initGL() {
  if (!D.meshes || !D.meshes.length) return null;
  let gl; try { gl = gv.getContext('webgl', { antialias: true, alpha: true }) || gv.getContext('experimental-webgl'); } catch (e) { return null; }
  if (!gl) return null;
  const u32 = gl.getExtension('OES_element_index_uint');
  const sh = (t, src) => { const s = gl.createShader(t); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
  const prog = (vs, fs) => { const p = gl.createProgram(); gl.attachShader(p, sh(gl.VERTEX_SHADER, vs)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p)); return p; };
  const VS = 'attribute vec3 aPos; attribute vec3 aNrm; uniform vec3 uR, uU, uC; uniform vec2 uS, uO; uniform float uD; varying vec3 vN;' +
    'void main() { float x = dot(aPos, uR), y = dot(aPos, uU), z = dot(aPos, uC);' +
    ' gl_Position = vec4(x * uS.x + uO.x, y * uS.y + uO.y, -z * uD, 1.0); vN = vec3(dot(aNrm, uR), dot(aNrm, uU), dot(aNrm, uC)); }';
  const FS = 'precision mediump float; varying vec3 vN; uniform vec3 uK; uniform float uA;' +
    'void main() { float d = abs(dot(normalize(vN), normalize(vec3(-0.35, 0.55, 0.75)))); gl_FragColor = vec4(uK * (uA + (1.0 - uA) * d), 1.0); }';
  const VL = 'attribute vec3 aPos; uniform vec3 uR, uU, uC; uniform vec2 uS, uO, uJ; uniform float uD;' +
    'void main() { float x = dot(aPos, uR), y = dot(aPos, uU), z = dot(aPos, uC); gl_Position = vec4(x * uS.x + uO.x + uJ.x, y * uS.y + uO.y + uJ.y, -z * uD - 0.0007, 1.0); }';
  const FL = 'precision mediump float; uniform vec3 uK; void main() { gl_FragColor = vec4(uK, 1.0); }';
  const pm = prog(VS, FS), pl = prog(VL, FL);
  const b64 = t => { const b = atob(t), a = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) a[i] = b.charCodeAt(i); return a; };
  const buf = (target, data) => { const b = gl.createBuffer(); gl.bindBuffer(target, b); gl.bufferData(target, data, gl.STATIC_DRAW); return b; };
  const meshes = [];
  for (const m of D.meshes) {
    if (m.i32 && !u32) continue;
    const q = new Uint16Array(b64(m.p).buffer), P = new Float32Array(q.length);
    for (let k = 0; k < q.length; k++) { const a = k % 3; P[k] = m.lo[a] + q[k] / 65535 * (m.hi[a] - m.lo[a]) - C[a]; }
    const N = new Int8Array(b64(m.n).buffer), I = m.i32 ? new Uint32Array(b64(m.i).buffer) : new Uint16Array(b64(m.i).buffer);
    meshes.push({ id: m.id, vb: buf(gl.ARRAY_BUFFER, P), nb: buf(gl.ARRAY_BUFFER, N), ib: buf(gl.ELEMENT_ARRAY_BUFFER, I), n: I.length, t: m.i32 ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT });
  }
  const lines = [];
  for (const o of D.objects) { const seg = [];
    for (const L of o.lines) for (let i = 3; i < L.length; i += 3)
      seg.push(L[i - 3] - C[0], L[i - 2] - C[1], L[i - 1] - C[2], L[i] - C[0], L[i + 1] - C[1], L[i + 2] - C[2]);
    if (seg.length) lines.push({ id: o.id, vb: buf(gl.ARRAY_BUFFER, new Float32Array(seg)), n: seg.length / 3 }); }
  return { gl, pm, pl, meshes, lines };
}
try { GL = initGL(); } catch (e) { GL = null; }
let mode = (ST.mode && GL) ? ST.mode : (GL ? 'shade' : 'wire');

function drawGL(W, H, dpr) {
  const { gl, pm, pl, meshes, lines } = GL, [r, u, c] = basis(), s = cam.zoom * 0.45 * Math.min(W, H) / R;
  if (gv.width !== W * dpr || gv.height !== H * dpr) { gv.width = W * dpr; gv.height = H * dpr; }
  gl.viewport(0, 0, gv.width, gv.height); gl.clearColor(0, 0, 0, 0); gl.clearDepth(1);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL);
  const sel = new Set(D.selected || []), any = sel.size > 0;
  const setup = p => { gl.useProgram(p);
    gl.uniform3fv(gl.getUniformLocation(p, 'uR'), r); gl.uniform3fv(gl.getUniformLocation(p, 'uU'), u); gl.uniform3fv(gl.getUniformLocation(p, 'uC'), c);
    gl.uniform2f(gl.getUniformLocation(p, 'uS'), s * 2 / W, s * 2 / H); gl.uniform2f(gl.getUniformLocation(p, 'uO'), cam.px * 2 / W, -cam.py * 2 / H);
    gl.uniform1f(gl.getUniformLocation(p, 'uD'), 1 / (1.2 * R)); };
  setup(pm); gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1, 1);
  const a = gl.getAttribLocation(pm, 'aPos'), n = gl.getAttribLocation(pm, 'aNrm'), K = gl.getUniformLocation(pm, 'uK'), A = gl.getUniformLocation(pm, 'uA');
  for (const m of meshes) { const on = sel.has(m.id);
    gl.uniform3fv(K, on ? rgb('--sig') : (any ? rgb('--shade-dim') : rgb('--shade'))); gl.uniform1f(A, on ? 0.6 : 0.42);
    gl.bindBuffer(gl.ARRAY_BUFFER, m.vb); gl.enableVertexAttribArray(a); gl.vertexAttribPointer(a, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, m.nb); gl.enableVertexAttribArray(n); gl.vertexAttribPointer(n, 3, gl.BYTE, true, 0, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, m.ib); gl.drawElements(gl.TRIANGLES, m.n, m.t, 0); }
  gl.disableVertexAttribArray(n); gl.disable(gl.POLYGON_OFFSET_FILL);
  setup(pl); const la = gl.getAttribLocation(pl, 'aPos'), LK = gl.getUniformLocation(pl, 'uK'); gl.enableVertexAttribArray(la);
  // WebGL non ha linee più spesse di 1 pixel: ogni passata si ridisegna con scarti di mezzo pixel CSS per dare corpo al tratto
  const J = gl.getUniformLocation(pl, 'uJ'), jit = [[0, 0], [0.5, 0], [0, 0.5], [0.5, 0.5]];
  for (const pass of [false, true]) for (const l of lines) { const on = sel.has(l.id); if (on !== pass) continue;
    gl.uniform3fv(LK, on ? rgb('--sig') : rgb('--ink'));      // sulle superfici ombreggiate il grigio chiaro non si vedrebbe
    gl.bindBuffer(gl.ARRAY_BUFFER, l.vb); gl.vertexAttribPointer(la, 3, gl.FLOAT, false, 0, 0);
    for (const j of jit) { gl.uniform2f(J, j[0] * 2 / W, -j[1] * 2 / H); gl.drawArrays(gl.LINES, 0, l.n); } }
}
function draw() {
  const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  if (cv.width !== W * dpr || cv.height !== H * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
  cx.setTransform(dpr, 0, 0, dpr, 0, 0); cx.clearRect(0, 0, W, H);
  if (GL) gv.style.display = mode === 'shade' ? 'block' : 'none';
  if (GL && mode === 'shade') drawGL(W, H, dpr);
  else {
    const [r, u] = basis(), s = cam.zoom * 0.45 * Math.min(W, H) / R, ox = W / 2 + cam.px, oy = H / 2 + cam.py;
    const sel = new Set(D.selected || []), any = sel.size > 0;
    const pass = (pick, color, width) => { cx.strokeStyle = color; cx.lineWidth = width; cx.beginPath();
      for (const o of D.objects) { if (pick(o)) continue;
        for (const L of o.lines) { for (let i = 0; i < L.length; i += 3) {
          const x = L[i] - C[0], y = L[i + 1] - C[1], z = L[i + 2] - C[2];
          const X = ox + (x * r[0] + y * r[1] + z * r[2]) * s, Y = oy - (x * u[0] + y * u[1] + z * u[2]) * s;
          if (i) cx.lineTo(X, Y); else cx.moveTo(X, Y); } } } cx.stroke(); };
    cx.lineJoin = 'round'; cx.lineCap = 'round';
    pass(o => any && sel.has(o.id), any ? css('--dim') : css('--ink'), 1.1);
    if (any) pass(o => !sel.has(o.id), css('--sig'), 2);
  }
  document.querySelectorAll('[data-v]').forEach(b => b.classList.toggle('on', b.dataset.v === cam.view));
  document.querySelectorAll('[data-m]').forEach(b => b.classList.toggle('on', b.dataset.m === mode));
  save({ key: D.key, cam, mode });
}
let raf = 0; const req = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; draw(); }); };
gestures(cv, {
  rotate: (dx, dy) => { cam.az -= dx * 0.4; cam.el = Math.max(-89.9, Math.min(89.9, cam.el + dy * 0.4)); cam.view = ''; req(); },
  pan: (dx, dy) => { cam.px += dx; cam.py += dy; req(); },
  zoom: (f, x, y) => { const W = cv.clientWidth, H = cv.clientHeight, ax = x - W / 2 - cam.px, ay = y - H / 2 - cam.py;
    const z = Math.max(0.05, Math.min(200, cam.zoom * f)), k = z / cam.zoom; cam.px -= ax * (k - 1); cam.py -= ay * (k - 1);
    cam.zoom = z; req(); },
  fit: () => { cam.zoom = 1; cam.px = 0; cam.py = 0; req(); },
});
document.querySelectorAll('[data-v]').forEach(b => b.onclick = () => { const p = PRE[b.dataset.v];
  Object.assign(cam, { az: p[0], el: p[1], zoom: 1, px: 0, py: 0, view: b.dataset.v }); req(); });
document.querySelectorAll('[data-m]').forEach(b => { if (!GL) b.style.display = 'none'; b.onclick = () => { mode = b.dataset.m; req(); }; });
const step = (da, de) => { cam.az += da; cam.el = Math.max(-89.9, Math.min(89.9, cam.el + de)); cam.view = ''; req(); };
document.getElementById('ccw').onclick = () => step(-30, 0); document.getElementById('cw').onclick = () => step(30, 0);
document.getElementById('up').onclick = () => step(0, 15); document.getElementById('down').onclick = () => step(0, -15);
document.getElementById('fit').onclick = () => { cam.zoom = 1; cam.px = 0; cam.py = 0; req(); };
window.addEventListener('resize', req);
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', req);
draw();
"""

_JS_SHEET = r"""
// spostamento e zoom cambiando il viewBox: lo spessore delle linee resta quello di stampa a schermo
const box = document.getElementById('s'), svg = box.querySelector('svg'), KEY = __KEY__;
const B = svg.viewBox.baseVal, full = { x: B.x, y: B.y, w: B.width, h: B.height };
svg.setAttribute('width', '100%'); svg.setAttribute('height', '100%'); svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
let v = (ST.skey === KEY && ST.v) ? ST.v : null;
const pad = () => { const m = 0.03; return { x: full.x - full.w * m, y: full.y - full.h * m, w: full.w * (1 + 2 * m), h: full.h * (1 + 2 * m) }; };
function apply() { svg.setAttribute('viewBox', `${v.x} ${v.y} ${v.w} ${v.h}`); save({ skey: KEY, v }); }
const scale = () => Math.min(box.clientWidth / v.w, box.clientHeight / v.h);
function toVb(px, py) { const k = scale(), ox = (box.clientWidth - v.w * k) / 2, oy = (box.clientHeight - v.h * k) / 2;
  return [v.x + (px - ox) / k, v.y + (py - oy) / k]; }
if (!v) v = pad(); apply();
gestures(box, {
  pan: (dx, dy) => { const k = scale(); v.x -= dx / k; v.y -= dy / k; apply(); },
  zoom: (f, x, y) => { const r = box.getBoundingClientRect(), [qx, qy] = toVb(x - r.left, y - r.top);
    const w = Math.max(full.w / 80, Math.min(full.w * 20, v.w / f)), k = w / v.w;
    v = { x: qx - (qx - v.x) * k, y: qy - (qy - v.y) * k, w, h: v.h * k }; apply(); },
  fit: () => { v = pad(); apply(); },
});
document.getElementById('fit').onclick = () => { v = pad(); apply(); };
"""



def _info(text: str) -> str:
    return f'<div class="bar bl info"><button class="i" aria-label="Aiuto" tabindex="0">i</button><div class="tip">{text}</div></div>'


def _page(body: str, script: str, cls: str = "") -> str:
    return (f'<!doctype html><html><head><meta charset="utf-8"><style>{_STYLE}</style></head><body class="{cls}">{body}'
            f"<script>{_JS_COMMON}{script}</script></body></html>")


def model_viewer_html(objects: list[dict], selected: list[str], key: str, meshes: list[dict] | None = None) -> str:
    """`objects`: [{id, lines: [[x,y,z, x,y,z, ...], ...]}] in mm. `meshes`: mesh codificate (drawing.shade.encode_mesh) per
    l'ombreggiatura; senza, o senza WebGL, resta il fil di ferro. `key` cambia quando cambia il modello (camera azzerata)."""
    pts = [(L[i], L[i + 1], L[i + 2]) for o in objects for L in o["lines"] for i in range(0, len(L), 3)]
    if pts:
        lo = [min(p[k] for p in pts) for k in range(3)]
        hi = [max(p[k] for p in pts) for k in range(3)]
        center = [(a + b) / 2 for a, b in zip(lo, hi)]
        radius = max(1e-6, 0.5 * sum((b - a) ** 2 for a, b in zip(lo, hi)) ** 0.5)
    else:
        center, radius = [0, 0, 0], 1.0
    data = json.dumps({"objects": objects, "selected": selected, "center": center, "radius": radius, "key": key, "meshes": meshes or []},
                      separators=(",", ":"))
    views = ("".join(f'<button data-m="{m}">{t}</button>' for m, t in (("shade", "Ombra"), ("wire", "Fili")))
             + "".join(f'<button data-v="{v}">{t}</button>' for v, t in (("iso", "Iso"), ("top", "Alto"), ("front", "Fronte"), ("right", "Lato"))))
    rot = "".join(f'<button id="{k}" title="{t}">{_ICONS[k]}</button>' for k, t in
                  (("ccw", "Ruota a sinistra"), ("cw", "Ruota a destra"), ("up", "Più dall'alto"), ("down", "Più dal basso"), ("fit", "Inquadra")))
    body = (f'<canvas id="gl"></canvas><canvas id="c"></canvas><div class="bar tr">{views}</div><div class="bar br">{rot}</div>'
            + _info("Trascina per ruotare<br>Maiusc, tasto destro o due dita: sposta<br>Rotella o pizzico: zoom<br>Doppio clic: inquadra"))
    return _page(body, _JS_MODEL.replace("__DATA__", data.replace("</", "<\\/")), "m")


def sheet_viewer_html(svg: str, key: str) -> str:
    body = (f'<div id="s">{svg}</div><div class="bar br"><button id="fit" title="Inquadra">{_ICONS["fit"]}</button></div>'
            + _info("Trascina o due dita: sposta<br>Rotella o pizzico: zoom<br>Doppio clic: inquadra"))
    return _page(body, _JS_SHEET.replace("__KEY__", json.dumps(key)))
