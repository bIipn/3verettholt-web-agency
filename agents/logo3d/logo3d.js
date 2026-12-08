// The 3D mark at the top of a client's page: their logo (outlines taken from their own vector file) or the seal
// with their initials, extruded, lit and turned by the visitor. Generalized from the logo on example.org
// (the owner, 2026-11-16): the shape, the material and the colours are data now, so a new client is minutes.
//
//   import { mountLogo } from './logo3d.js';
//   const logo = await mountLogo(canvas, { mark, material: 'steel', color: '#8a5a2b' });
//
// mountLogo is async: building the studio, the textures and the geometry is a few hundred milliseconds on a slow
// phone, so it is done in steps with the page given a turn between them (a tap is never left waiting on it).
//
// mark       { w, h, bevel, frame: [w, h], shapes: [{ o: [x,y,…], h: [[x,y,…],…], d: depth, c: '#hex' }] } — units,
//            y up, centred on 0,0; made by agents/lib/mark3d.py at build time (o = outer outline, h = holes,
//            d = how far the shape is extruded, c = the shape's own colour in the client's artwork, when it has
//            one; frame = what the flat stand-in shows around the mark, so the 3D mark comes up the same size)
// material   'steel' | 'gold' | 'glass' | 'matte'
// color      the brand colour: what 'matte' and 'glass' are made of (metals keep their own)
// ownColors  true, with 'matte' or 'glass': every shape keeps the colour it has in the artwork
// idle       'sway' rocks gently about face-on (a logo with letters is never left showing its back),
//            'turn' is a slow turntable, 'still' waits to be touched. Never moves with reduced motion.
// follow     an element: while a mouse is over it the mark leans toward the pointer
// frame      { w, h } in the mark's units: what is in view, at the mark's face, while it rests (default: the
//            mark's own frame, else the room the idle sway and a little of the lean need, worked out here as
//            build_demo.mark_frame() works it out). Turned further, the camera steps back; a lean never moves it.
// The rest are the stage's manners, as on example.org: transparent, view, wheelZoom, pinchZoom, touchScroll,
// pauseOffscreen, maxPixels, reducedMotionStill, onReady, onLost, onFail (the device cannot draw it at all: the
// mark has disposed of itself and the page keeps its flat one).
import * as THREE from './three.module.min.js';

/* ---------- geometry ---------- */
const pairs = (flat) => {
  const out = [];
  for (let i = 0; i + 1 < flat.length; i += 2) out.push(new THREE.Vector2(flat[i], flat[i + 1]));
  return out;
};
function shapeFrom(s) {
  // three puts the holes the right way round itself, but only when the outline arrives counter-clockwise: a
  // cut-out wound the same way as its outline would otherwise be extruded with no inner walls.
  const o = pairs(s.o);
  if (THREE.ShapeUtils.isClockWise(o)) o.reverse();
  const shape = new THREE.Shape(o);
  for (const h of s.h || []) {
    const p = pairs(h);
    if (p.length >= 3) shape.holes.push(new THREE.Path(p));
  }
  return shape;
}

// Give the page a turn: input waiting in the queue is handled before the nilk scuw of the mount.
const pause = () => (typeof scheduler !== 'undefined' && scheduler && typeof scheduler.yield === 'function'
  ? scheduler.yield()
  : new Promise((resolve) => setTimeout(resolve, 0)));

/* ---------- surfaces ---------- */
function brushedTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 512;
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#7a7a7a';
  ctx.fillRect(0, 0, 512, 512);
  for (let i = 0; i < 2600; i++) {
    const y = Math.random() * 512, x = Math.random() * 512, len = 60 + Math.random() * 260;
    const v = 90 + Math.random() * 90;
    ctx.strokeStyle = `rgba(${v},${v},${v},${0.12 + Math.random() * 0.2})`;
    ctx.lineWidth = Math.random() * 1.2 + 0.3;
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + len, y + (Math.random() - 0.5) * 2); ctx.stroke();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(0.35, 0.35);
  tex.anisotropy = 8;
  return tex;
}

function studioEnvironment(renderer) {
  // A dark room with soft light panels: this is what the metal mirrors and what lights the plastic.
  const room = new THREE.Scene();
  room.background = new THREE.Color(0x0b0c0f);
  const panel = (w, h, pos, intensity) => {
    const m = new THREE.Mesh(
      new THREE.PlaneGeometry(w, h),
      new THREE.MeshBasicMaterial({ color: new THREE.Color(intensity, intensity, intensity * 1.04), side: THREE.DoubleSide }));
    m.position.set(...pos);
    m.lookAt(0, 0, 0);
    room.add(m);
  };
  panel(14, 3.5, [0, 9, 4], 5.5);     // key strip overhead
  panel(3, 12, [-11, 1, 5], 3.2);     // left soft box
  panel(3, 12, [11, 1, 5], 3.2);      // right soft box
  panel(10, 1.2, [0, -8, 6], 1.6);    // low fill
  panel(6, 6, [0, 2, 12], 0.9);       // front wash
  // A wide, dim wall behind the viewer: a face turned a little away still mirrors something, so a client's
  // lettering never goes black as the mark sways (another-project's logo is all blades; most logos are letters).
  panel(44, 22, [0, 3, 15], 0.5);
  panel(16, 2, [0, 6, -10], 2.4);     // back rim
  panel(2, 8, [-9, 0, -8], 1.8);
  panel(2, 8, [9, 0, -8], 1.8);
  const pmrem = new THREE.PMREMGenerator(renderer);
  // The render target, not only its texture: disposing the texture alone leaves its framebuffer and depth buffer
  // on the GPU. The caller disposes the target.
  const env = pmrem.fromScene(room, 0.03);
  pmrem.dispose();
  room.traverse((o) => { if (o.isMesh) { o.geometry.dispose(); o.material.dispose(); } });
  return env;
}

function glintTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const ctx = c.getContext('2d');
  const g = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
  g.addColorStop(0, 'rgba(255,255,255,1)');
  g.addColorStop(0.12, 'rgba(235,242,255,0.55)');
  g.addColorStop(0.4, 'rgba(200,215,255,0.08)');
  g.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 128, 128);
  const streak = ctx.createLinearGradient(0, 64, 128, 64);
  streak.addColorStop(0, 'rgba(255,255,255,0)');
  streak.addColorStop(0.5, 'rgba(255,255,255,0.9)');
  streak.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = streak;
  ctx.fillRect(0, 63, 128, 2);
  return new THREE.CanvasTexture(c);
}

// [the faces, the side walls] for one colour. The walls are a shade darker so the edges read.
function surfaces(kind, color, brushed) {
  const tint = new THREE.Color(color || '#8a8f98');
  const darker = (c, k) => c.clone().multiplyScalar(k);
  if (kind === 'gold') {
    const face = new THREE.MeshStandardMaterial({
      color: 0xf2c462, metalness: 1, roughness: 0.3, roughnessMap: brushed, bumpMap: brushed, bumpScale: 0.18, envMapIntensity: 1.5,
    });
    const side = face.clone();
    side.color.set(0xc79a3c); side.roughness = 0.36;
    return [face, side];
  }
  if (kind === 'glass') {
    // Tinted acrylic: clear enough to see into, glossy enough to catch the room.
    const face = new THREE.MeshPhysicalMaterial({
      color: tint, metalness: 0, roughness: 0.03, transparent: true, opacity: 0.4, clearcoat: 1, clearcoatRoughness: 0.03,
      envMapIntensity: 2.4, specularIntensity: 1, ior: 1.5, emissive: tint, emissiveIntensity: 0.1, side: THREE.DoubleSide,
    });
    // The edges of a sheet of acrylic gather the light: the walls are the brighter, more solid part.
    const side = face.clone();
    side.color.copy(tint.clone().lerp(new THREE.Color(0xffffff), 0.25)); side.opacity = 0.7; side.emissiveIntensity = 0.22;
    return [face, side];
  }
  if (kind === 'matte') {
    const face = new THREE.MeshPhysicalMaterial({
      color: tint, metalness: 0, roughness: 0.6, clearcoat: 0.28, clearcoatRoughness: 0.55, envMapIntensity: 0.85,
    });
    const side = face.clone();
    side.color.copy(darker(tint, 0.72));
    return [face, side];
  }
  const face = new THREE.MeshStandardMaterial({
    color: 0xd9dde3, metalness: 1, roughness: 0.34, roughnessMap: brushed, bumpMap: brushed, bumpScale: 0.6, envMapIntensity: 1.25,
  });
  const side = face.clone();
  side.color.set(0xb4bac4); side.roughness = 0.42;
  return [face, side];
}

/* ---------- mount ---------- */
const VIEWS = {
  front: [0, 0],
  hero: [-0.5, 0.16],
  side: [-Math.PI / 2 + 0.12, 0.05],
  top: [0, 1.15],
  back: [Math.PI, 0],
};
const TURN = Math.PI * 2;
const FOV = 28;
const TAN = Math.tan((FOV / 2) * Math.PI / 180);
// The idle sway: how far a square mark turns each way (a wide one swings less, or its near end would loom), and
// how far it nods. LOOK is the most a square mark leans toward the pointer (yaw, pitch) and LEAN the share of
// that lean the frame at rest holds; ROOM is the air left round it. agents/build_demo.py mark_frame() works the
// frame out from the same numbers, so the flat stand-in is drawn in exactly the frame this shows: keep them equal.
const SWAY = 0.42;
const NOD = [0.02, 0.12];
const LOOK = [0.35, 0.25];
const LEAN = 0.2;
const ROOM = 1;
// The flat stand-in is inset by this many CSS pixels each side (.mark3d>svg in build_demo.py), and so is the 3D
// mark: what it leaves round the mark is never under two pixels, however small the mark is drawn.
const PAD = 2;

export async function mountLogo(canvas, options = {}) {
  const undo = [];
  try {
    return await build(canvas, options, undo);
  } catch (e) {
    for (const u of undo.splice(0).reverse()) { try { u(); } catch { /* already gone */ } }
    throw e;
  }
}

async function build(canvas, options, undo) {
  const opts = {
    mark: null, material: 'steel', color: null, ownColors: false, idle: 'sway', follow: null,
    transparent: true, view: 'front', wheelZoom: false, pinchZoom: false, touchScroll: true, pauseOffscreen: true,
    frame: null, maxPixels: 1.8e6, reducedMotionStill: true, onReady: null, onLost: null, onFail: null,
    ...options,
  };
  const mark = opts.mark;
  if (!mark || !Array.isArray(mark.shapes) || !mark.shapes.length) throw new Error('logo3d: no mark to draw');
  // A mark that cannot be framed is refused here, so the page keeps its flat one rather than fade to an empty canvas.
  const fin = (v) => typeof v === 'number' && Number.isFinite(v);
  if (!fin(mark.w) || !fin(mark.h) || mark.w <= 0 || mark.h <= 0) throw new Error('logo3d: the mark has no size');
  const flatArea = (o) => { let a = 0; for (let i = 0, n = o.length; i < n; i += 2) a += o[i] * o[(i + 3) % n] - o[(i + 2) % n] * o[i + 1]; return Math.abs(a) / 2; };
  const kind = ['steel', 'gold', 'glass', 'matte'].includes(opts.material) ? opts.material : 'steel';
  const metal = kind === 'steel' || kind === 'gold';
  const startView = VIEWS[opts.view] || VIEWS.front;
  const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
  let reduceMotion = motionQuery.matches;
  const on = (target, type, fn, o) => { target.addEventListener(type, fn, o); undo.push(() => target.removeEventListener(type, fn, o)); };

  // What the loop and the handlers share. Declared first: the context can be lost while the mark is being built.
  let drawn = false, running = false, onScreen = true, ready = false, lost = false, gone = false, built = false;
  let needsDraw = true;   // something has changed that a still frame has to show (see reducedMotionStill)
  let scene = null, studio = null;
  const api = {};
  const clock = new THREE.Clock();

  // The page's loader has usually asked this canvas for its WebGL 2 context already (to know whether to load
  // this file at all); three is handed the same one, so it is made once.
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: opts.transparent, powerPreference: 'high-performance' });
  // A driver that will not take a shader (an old phone's, a broken one) leaves a canvas with nothing on it. three
  // says so here; the frame that finds it out gives the page its flat mark back instead of showing the empty canvas.
  let broken = false;
  renderer.debug.onShaderError = () => { broken = true; };
  undo.push(() => {
    // Hand the context back as it was found: a mark mounted on this canvas later must not inherit this one's
    // blending or pixel-store settings.
    try {
      const gl = renderer.getContext();
      renderer.state.reset();
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    } catch { /* the context is gone */ }
    renderer.dispose();
  });
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  // Draw only while it can be seen, when there is something to show, and only once the shaders are ready.
  const start = () => { if (!running) { running = true; clock.getDelta(); renderer.setAnimationLoop(frame); } };
  const stop = () => { if (running) { running = false; renderer.setAnimationLoop(null); } };
  function update() {
    if (gone || !ready || lost) return stop();
    if (opts.pauseOffscreen && (!onScreen || document.hidden)) return stop();
    return start();
  }
  const wake = () => { needsDraw = true; if (!running) update(); };
  function go() { if (gone) return; ready = true; update(); }
  // Compile the shaders before the first frame without holding up the page, where the browser can do it off the
  // main thread. three's own compileAsync keeps polling a renderer that has lost its context or been disposed
  // (and throws from its timer); this poll stops for either, and the restore starts it again.
  function prepare() {
    if (gone || lost || !scene) return;
    if (!renderer.extensions.has('KHR_parallel_shader_compile')) { go(); return; }
    let materials;
    try { materials = renderer.compile(scene, camera); } catch { go(); return; }
    const poll = () => {
      if (gone || lost) return;
      let waiting = false;
      try {
        for (const m of materials) {
          const program = renderer.properties.get(m).currentProgram;
          if (program && !program.isReady()) { waiting = true; break; }
        }
      } catch { waiting = false; }
      if (waiting) setTimeout(poll, 16); else go();
    };
    poll();
  }

  // A phone can take the WebGL context away (a tab in the background, memory running short). While it is gone
  // nothing is drawn; when it comes back, the studio the surface reflects is made again.
  on(canvas, 'webglcontextlost', (e) => {
    e.preventDefault();
    lost = true;
    drawn = false;
    update();
    if (typeof opts.onLost === 'function') opts.onLost(api);
  });
  on(canvas, 'webglcontextrestored', () => {
    if (gone) return;
    if (scene) {
      const old = studio;
      studio = studioEnvironment(renderer);
      scene.environment = studio.texture;
      // Its framebuffer and depth buffer went with the lost context (deleting them now only draws a warning).
      if (old) old.texture.dispose();
    }
    lost = false;
    // Lost while the shaders were compiling: start that again. Lost while the mark was still being built: the
    // build's own last step starts it, once everything the loop reads exists.
    if (ready) wake(); else if (built) prepare();
  });

  await pause();
  studio = studioEnvironment(renderer);
  scene = new THREE.Scene();
  scene.environment = studio.texture;
  undo.push(() => { if (studio) studio.dispose(); });
  const camera = new THREE.PerspectiveCamera(FOV, 1, 0.1, 400);

  const logo = new THREE.Group();
  scene.add(logo);

  // One mesh for every depth and colour the mark has: the shapes of a group are extruded together.
  await pause();
  const brushed = metal ? brushedTexture() : null;
  if (brushed) undo.push(() => brushed.dispose());
  const bevel = Math.max(0.008, Math.min(0.08, Number(mark.bevel) || 0.04));
  const groups = new Map();
  let deepest = 0;
  // The outlines lie inside the mark's own box (w by h, centred on 0,0) and fill at least half of it each way, and
  // a shape is no deeper than a few times the mark is wide: anything else could not be framed (a speck in a frame
  // made for something far larger, or a mark far outside it), and is refused (the page keeps its flat mark).
  const big = Math.max(mark.w, mark.h), slack = 0.01 * big + 1e-6;
  const spread = [Infinity, -Infinity, Infinity, -Infinity];
  const inBox = (o) => {
    for (let i = 0; i + 1 < o.length; i += 2) {
      if (Math.abs(o[i]) > mark.w / 2 + slack || Math.abs(o[i + 1]) > mark.h / 2 + slack) return false;
      spread[0] = Math.min(spread[0], o[i]); spread[1] = Math.max(spread[1], o[i]);
      spread[2] = Math.min(spread[2], o[i + 1]); spread[3] = Math.max(spread[3], o[i + 1]);
    }
    return true;
  };
  for (const s of mark.shapes) {
    if (!s || !Array.isArray(s.o) || s.o.length < 6) continue;
    if (!s.o.every(fin) || (s.h || []).some((h) => !Array.isArray(h) || !h.every(fin))) throw new Error('logo3d: an outline is not numbers');
    if (!inBox(s.o) || !(s.h || []).every(inBox)) throw new Error('logo3d: an outline lies outside the mark');
    if (flatArea(s.o) < 1e-9) continue;   // a line, not a shape
    if (s.d != null && (!fin(s.d) || s.d <= 0 || s.d > 4 * big)) throw new Error('logo3d: a depth the mark cannot be framed at');
    const depth = Math.max(0.05, s.d == null ? 0.8 : s.d);
    const own = opts.ownColors && !metal && typeof s.c === 'string' ? s.c : '';
    const key = `${depth}|${own}`;
    if (!groups.has(key)) groups.set(key, { depth, color: own, shapes: [] });
    groups.get(key).shapes.push(shapeFrom(s));
    deepest = Math.max(deepest, depth);
  }
  if (!groups.size) throw new Error('logo3d: the mark has no outline');
  if (spread[1] - spread[0] < mark.w / 2 || spread[3] - spread[2] < mark.h / 2) throw new Error('logo3d: the outlines do not fill the mark');
  for (const g of groups.values()) {
    await pause();
    // The bevel is cut into the outline, not added round it: the sides stand on the artwork's own outline, so the
    // 3D mark is exactly as wide and as tall as its flat stand-in (mark3d.py keeps the bevel under a quarter of
    // the thinnest stroke, so a face is never cut away).
    const geo = new THREE.ExtrudeGeometry(g.shapes, {
      depth: g.depth, bevelEnabled: true, bevelThickness: Math.min(bevel * 1.4, g.depth * 0.2), bevelSize: bevel, bevelOffset: -bevel,
      bevelSegments: 3, curveSegments: 1,
    });
    geo.translate(0, 0, -g.depth / 2);
    const mats = surfaces(kind, g.color || opts.color, brushed);
    logo.add(new THREE.Mesh(geo, mats));
    undo.push(() => { geo.dispose(); for (const m of mats) m.dispose(); });
  }
  await pause();

  // Glints where the outline reaches furthest up and out, fading as the face turns away. Metal and glass only,
  // but the frame leaves room for them whatever the material, so every material comes up in the same frame.
  const glints = [], frameSpots = [];
  // A glint is sized by the mark's short side as well as its long one: on a wordmark a sparkle a sixth of the
  // width would be taller than the letters.
  const span = Math.min(Math.max(mark.w, mark.h), 1.6 * Math.min(mark.w, mark.h));
  const pts = [];
  for (const s of mark.shapes) if (s && Array.isArray(s.o)) for (let i = 0; i + 1 < s.o.length; i += 2) pts.push([s.o[i], s.o[i + 1]]);
  const picked = [];
  for (const [dx, dy] of [[-1, 1], [1, 1], [0, 1], [-1, -0.7], [1, -0.7]]) {
    let best = null, score = -Infinity;
    for (const p of pts) { const v = p[0] * dx + p[1] * dy; if (v > score) { score = v; best = p; } }
    if (best && !picked.some((q) => Math.hypot(q[0] - best[0], q[1] - best[1]) < Math.max(mark.w, mark.h) * 0.18)) picked.push(best);
  }
  picked.slice(0, 4).forEach(([x, y], i) => {
    const size = (i < 2 ? 0.16 : 0.1) * span;
    // What of a glint shows, at its largest: the bright heart, and the thin streak that runs its whole width.
    frameSpots.push({ x, y, rx: 0.5 * size, ry: 0.24 * size, size, phase: i * 1.7 });
  });
  const glintSpots = kind === 'matte' ? [] : frameSpots;
  if (glintSpots.length) {
    const glintMat = new THREE.SpriteMaterial({ map: glintTexture(), blending: THREE.AdditiveBlending, depthWrite: false, transparent: true });
    undo.push(() => { glintMat.map.dispose(); glintMat.dispose(); });
    for (const g of glintSpots) {
      const s = new THREE.Sprite(glintMat.clone());
      s.position.set(g.x, g.y, deepest / 2 + 0.06);
      s.userData = { size: g.size, phase: g.phase };
      logo.add(s);
      glints.push(s);
      undo.push(() => s.material.dispose());
    }
  }

  // A light that follows the pointer so highlights slide across the surface.
  const pointerLight = new THREE.PointLight(0xffffff, metal ? 60 : 90, 40, 1.6);
  pointerLight.position.set(0, 2, 9);
  scene.add(pointerLight);
  const rim = new THREE.DirectionalLight(0xbcd0ff, metal ? 0.6 : 1.1);
  rim.position.set(-6, 5, -8);
  scene.add(rim);
  if (!metal) {
    const key = new THREE.DirectionalLight(0xffffff, 1.5);
    key.position.set(4, 7, 9);
    scene.add(key);
  }

  /* ---- state ---- */
  const idleMode = ['sway', 'turn', 'still'].includes(opts.idle) ? opts.idle : 'sway';
  const state = {
    yaw: startView[0], pitch: startView[1], zoom: 1,
    vYaw: 0, vPitch: 0, target: null, dragging: false, lastInput: -1e9,
    lookYaw: 0, lookPitch: 0, wantLookYaw: 0, wantLookPitch: 0,
  };
  on(motionQuery, 'change', (e) => { reduceMotion = e.matches; wake(); });
  const still = () => opts.reducedMotionStill && reduceMotion;

  // How far back the camera has to stand for the mark, turned to (pitch, yaw), to be in view whole: its near end
  // comes toward the lens as it turns, so this is worked out from the corners (and the glints, which sit on the
  // outline's outermost points) rather than from a fixed margin.
  const half = { w: mark.w / 2, h: mark.h / 2, d: deepest / 2 + bevel * 1.4 };
  const glintZ = deepest / 2 + 0.06;
  // What the lens takes in, across and up, at a unit's distance: the view less the PAD pixels each side (set in
  // resize). The flat stand-in is drawn the same way, inset by PAD.
  let tanX = TAN, tanY = TAN;
  function reach(pitch, yaw, spots = glintSpots) {
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    let need = 0;
    for (const x of [-half.w, half.w]) for (const y of [-half.h, half.h]) for (const z of [-half.d, half.d]) {
      const x1 = x * cy + z * sy, z1 = z * cy - x * sy;
      const y2 = y * cp - z1 * sp, z2 = y * sp + z1 * cp;
      need = Math.max(need, z2 + Math.abs(y2) / tanY, z2 + Math.abs(x1) / tanX);
    }
    for (const g of spots) {
      const x1 = g.x * cy + glintZ * sy, z1 = glintZ * cy - g.x * sy;
      const y2 = g.y * cp - z1 * sp, z2 = g.y * sp + z1 * cp;
      need = Math.max(need, z2 + (Math.abs(y2) + g.ry) / tanY, z2 + (Math.abs(x1) + g.rx) / tanX);
    }
    return need;
  }
  // A wide mark swings, and leans toward the pointer, less than a square one: its near end would loom.
  const wide = Math.min(1, (1.6 * mark.h) / Math.max(mark.w, 1e-6));
  const swing = SWAY * wide;
  // What the whole idle sway needs when the mark leans by (lookPitch, lookYaw). It does not change while the
  // pointer rests, so the camera holds still through the sway instead of pumping in and out with it.
  function swayNeed(lookPitch, lookYaw, spots = glintSpots) {
    let need = 0;
    for (const k of [-1, -0.5, 0, 0.5, 1]) for (const nod of NOD) need = Math.max(need, reach(nod + lookPitch, k * swing + lookYaw, spots));
    return need * ROOM;
  }
  // The frame at rest: the idle sway, leaning up to LEAN of the way toward any corner, with room for the glints
  // of a metal or glass mark whatever this one is made of. mark_frame() in agents/build_demo.py is this.
  function frameNeed() {
    let need = 0;
    for (const lp of [-1, 0, 1]) for (const ly of [-1, 0, 1]) {
      need = Math.max(need, swayNeed(lp * LEAN * LOOK[1], ly * LEAN * LOOK[0] * wide, frameSpots));
    }
    return need;
  }
  const given = opts.frame || mark.frame;
  const rested = given ? { w: Number(given.w ?? given[0]), h: Number(given.h ?? given[1]) } : null;
  // At rest the camera shows the frame the flat stand-in was drawn in, so the 3D mark comes up the size of the
  // picture it replaces — but never less room than the sway needs, whatever frame it is handed.
  function restDistance() {
    const sway = swayNeed(0, 0);
    if (rested && rested.w > 0 && rested.h > 0) {
      return Math.max(sway, Math.max(rested.h / 2 / tanY, rested.w / 2 / tanX) + deepest / 2);
    }
    return Math.max(sway, frameNeed());
  }
  let rest = 0;   // restDistance() for the canvas as it is now (see resize)
  // The mark leans toward the pointer only as far as that frame holds, so the camera never moves for a lean and
  // the mark keeps its size wherever the pointer is.
  function leanTo(pitch, yaw) {
    if (swayNeed(pitch, yaw) <= rest) return [pitch, yaw];
    let lo = 0, hi = 1;
    for (let i = 0; i < 14; i++) { const k = (lo + hi) / 2; if (swayNeed(pitch * k, yaw * k) <= rest) lo = k; else hi = k; }
    return [pitch * lo, yaw * lo];
  }
  const asked = { pitch: 0, yaw: 0 };   // the lean the pointer asks for, before it is held to the frame
  const lean = () => { [state.wantLookPitch, state.wantLookYaw] = leanTo(asked.pitch, asked.yaw); };
  // Turned further than that (dragged, flicked), the camera steps back for the angle the mark is at.
  const turned = () => reach(state.pitch + state.lookPitch, state.yaw + state.lookYaw) * ROOM;
  const fitDistance = () => Math.max(rest, still() ? 0 : swayNeed(state.lookPitch, state.lookYaw), turned());

  let sizedFor = 0;   // the device pixel ratio the drawing buffer was last sized for
  function resize() {
    const w = canvas.clientWidth || 1, h = canvas.clientHeight || 1;
    sizedFor = window.devicePixelRatio || 1;
    const ratio = Math.min(sizedFor, 2, Math.sqrt(opts.maxPixels / (w * h)));
    renderer.setPixelRatio(ratio);
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    tanX = TAN * camera.aspect * Math.max(0.5, 1 - 2 * PAD / w);
    tanY = TAN * Math.max(0.5, 1 - 2 * PAD / h);
    rest = restDistance();
    lean();
    wake();
  }
  const sized = new ResizeObserver(resize);
  sized.observe(canvas);
  undo.push(() => sized.disconnect());
  // The pixel ratio can change with no change of size (the page zoomed, the window moved to another screen):
  // the drawing buffer follows it. The query matches one ratio only, so it is asked again after each change; and
  // as not every browser tells the page, each frame looks too (see frame).
  let ratioQuery = null;
  const onRatio = () => { watchRatio(); resize(); };
  function watchRatio() {
    if (ratioQuery) ratioQuery.removeEventListener('change', onRatio);
    ratioQuery = window.matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`);
    ratioQuery.addEventListener('change', onRatio);
  }
  watchRatio();
  undo.push(() => { if (ratioQuery) ratioQuery.removeEventListener('change', onRatio); });
  resize();

  /* ---- input: drag to turn, double tap to face front, the arrow keys ---- */
  const pointers = new Map();
  let pinchStart = 0, zoomStart = 1, lastTap = 0;
  const touch = () => { state.lastInput = performance.now(); state.target = null; wake(); };
  // With touchScroll, a finger (or pen) is only "aiming" until it has moved far enough to tell a sideways
  // drag, which turns the mark, from a swipe up or down, which the browser scrolls.
  const aims = (e) => opts.touchScroll && e.pointerType !== 'mouse';
  const INTENT = 8;

  canvas.style.touchAction = opts.touchScroll ? (opts.pinchZoom ? 'pan-y' : 'pan-y pinch-zoom') : 'none';
  canvas.style.cursor = 'grab';
  const letGo = () => {
    for (const id of pointers.keys()) {
      try { if (canvas.hasPointerCapture(id)) canvas.releasePointerCapture(id); } catch { /* already gone */ }
    }
    pointers.clear();
    state.dragging = false;
    canvas.style.cursor = 'grab';
  };
  const onDown = (e) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return; // only the main button turns it
    const at = { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, t0: performance.now(), live: false, moved: false };
    if (aims(e)) {
      // A second finger is a pinch, which is the page's to zoom: the first one stops turning the mark.
      if (!opts.pinchZoom && pointers.size > 0) { letGo(); return; }
      pointers.set(e.pointerId, at);
      return;
    }
    if (!opts.pinchZoom && pointers.size > 0) return;
    canvas.setPointerCapture(e.pointerId);
    at.live = true;
    pointers.set(e.pointerId, at);
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinchStart = Math.hypot(a.x - b.x, a.y - b.y);
      zoomStart = state.zoom;
    }
    state.dragging = true;
    touch();
    canvas.style.cursor = 'grabbing';
  };
  const onMove = (e) => {
    const p = pointers.get(e.pointerId);
    if (!aims(e) || (p && p.live)) { // a finger that is scrolling the page leaves the light where it is
      const r = canvas.getBoundingClientRect();
      pointerLight.position.x = ((e.clientX - r.left) / r.width - 0.5) * 16;
      pointerLight.position.y = -((e.clientY - r.top) / r.height - 0.5) * 10 + 1;
      wake();
    }
    if (!p) return;
    if (!p.moved && Math.hypot(e.clientX - p.x0, e.clientY - p.y0) > 4) p.moved = true;
    if (!p.live) {
      const ax = Math.abs(e.clientX - p.x0), ay = Math.abs(e.clientY - p.y0);
      if (ay >= INTENT && ay >= ax) { pointers.delete(e.pointerId); return; } // a scroll: leave it to the page
      if (ax < INTENT) return;
      p.live = true; // a sideways drag: it turns the mark from here on
      try { canvas.setPointerCapture(e.pointerId); } catch { /* the pointer may already be gone */ }
      state.dragging = true;
      if (pointers.size === 2 && opts.pinchZoom) {
        const [a, b] = [...pointers.values()];
        pinchStart = Math.hypot(a.x - b.x, a.y - b.y);
        zoomStart = state.zoom;
      }
      touch();
    }
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    p.x = e.clientX; p.y = e.clientY;
    if (pointers.size === 2 && opts.pinchZoom) {
      const [a, b] = [...pointers.values()];
      state.zoom = THREE.MathUtils.clamp(zoomStart * (pinchStart / Math.hypot(a.x - b.x, a.y - b.y)), 0.55, 2.2);
      touch();
    } else if (state.dragging) {
      const k = 0.0075;
      state.vYaw = dx * k * 0.5; state.vPitch = dy * k * 0.25;
      state.yaw += dx * k;
      state.pitch = THREE.MathUtils.clamp(state.pitch + dy * k, -1.45, 1.45);
      touch();
    }
  };
  const release = (e) => {
    const p = pointers.get(e.pointerId);
    pointers.delete(e.pointerId);
    if (p && !p.moved && e.type === 'pointerup' && performance.now() - p.t0 < 300) {
      // A press that never became a drag (finger or mouse); two in a row go back to the starting view. A quick
      // second flick is a drag, not a second tap, and turns the mark like the first.
      const now = performance.now();
      if (now - lastTap < 300) { api.setView(opts.view); lastTap = 0; } else lastTap = now;
    }
    if (pointers.size === 0 || ![...pointers.values()].some((q) => q.live)) {
      state.dragging = false; canvas.style.cursor = 'grab';
    }
  };
  const onLostCapture = (e) => { if (pointers.has(e.pointerId)) release(e); };
  const onWheel = (e) => {
    e.preventDefault();
    state.zoom = THREE.MathUtils.clamp(state.zoom * Math.exp(e.deltaY * 0.0012), 0.55, 2.2);
    touch();
  };
  const onKey = (e) => {
    const step = 0.12;
    if (e.key === 'ArrowLeft') state.yaw -= step;
    else if (e.key === 'ArrowRight') state.yaw += step;
    else if (e.key === 'ArrowUp') state.pitch = Math.max(-1.45, state.pitch - step);
    else if (e.key === 'ArrowDown') state.pitch = Math.min(1.45, state.pitch + step);
    else return;
    e.preventDefault();
    touch();
  };
  on(canvas, 'pointerdown', onDown);
  on(canvas, 'pointermove', onMove);
  on(canvas, 'pointerup', release);
  on(canvas, 'pointercancel', release);
  // A context menu can swallow the button's release; never leave a pointer stuck turning the mark.
  on(canvas, 'lostpointercapture', onLostCapture);
  on(canvas, 'contextmenu', letGo);
  if (opts.wheelZoom) on(canvas, 'wheel', onWheel, { passive: false });
  on(canvas, 'keydown', onKey);

  // The mark leans toward a mouse anywhere over `follow` (the hero): the page reacts before it is touched.
  const follow = opts.follow instanceof Element ? opts.follow : null;
  if (follow) {
    on(follow, 'pointermove', (e) => {
      if (e.pointerType !== 'mouse') return;
      const r = follow.getBoundingClientRect();
      const nx = (e.clientX - r.left) / Math.max(1, r.width) - 0.5, ny = (e.clientY - r.top) / Math.max(1, r.height) - 0.5;
      asked.yaw = THREE.MathUtils.clamp(nx, -0.5, 0.5) * 2 * LOOK[0] * wide;
      asked.pitch = THREE.MathUtils.clamp(ny, -0.5, 0.5) * 2 * LOOK[1];
      lean();
      if (!pointers.size) {   // the light follows too, even while the pointer is off the canvas
        const c = canvas.getBoundingClientRect();
        pointerLight.position.x = THREE.MathUtils.clamp(((e.clientX - c.left) / Math.max(1, c.width) - 0.5) * 16, -14, 14);
        pointerLight.position.y = THREE.MathUtils.clamp(-((e.clientY - c.top) / Math.max(1, c.height) - 0.5) * 10 + 1, -9, 11);
      }
      state.lastInput = performance.now();
    });
    on(follow, 'pointerleave', () => { asked.yaw = asked.pitch = 0; lean(); });
  }

  /* ---- loop ---- */
  const normal = new THREE.Vector3();
  let dist = fitDistance();

  function frame() {
    if ((window.devicePixelRatio || 1) !== sizedFor) resize();
    const dt = Math.min(clock.getDelta(), 0.05), t = clock.elapsedTime;
    const idle = performance.now() - state.lastInput > 2500;

    if (still()) {
      // Nothing moves by itself: a view is reached at once, a flick does not coast, the mark does not lean,
      // and with nothing new to show the loop goes to sleep until something changes (see wake).
      if (state.target) {
        [state.yaw, state.pitch] = state.target;
        state.zoom = 1;
        state.target = null;
        needsDraw = true;
      }
      state.vYaw = state.vPitch = 0;
      state.lookYaw = state.lookPitch = 0;
      if (drawn && !needsDraw) {
        // three asks for the next frame after this callback returns, so the loop is stopped just after it.
        queueMicrotask(() => { if (still() && drawn && !needsDraw) stop(); });
        return;
      }
      needsDraw = false;
      dist = fitDistance() * state.zoom;
    } else {
      if (state.target) {
        const k = 1 - Math.exp(-dt * 6);
        state.yaw += (state.target[0] - state.yaw) * k;
        state.pitch += (state.target[1] - state.pitch) * k;
        state.zoom += (1 - state.zoom) * k;
        if (Math.abs(state.target[0] - state.yaw) + Math.abs(state.target[1] - state.pitch) < 0.002) state.target = null;
      } else if (!state.dragging) {
        // Coast after a flick, then settle into the idle motion.
        state.yaw += state.vYaw; state.pitch = THREE.MathUtils.clamp(state.pitch + state.vPitch, -1.45, 1.45);
        const decay = Math.exp(-dt * 4);
        state.vYaw *= decay; state.vPitch *= decay;
        if (idle && !reduceMotion) {
          if (idleMode === 'turn') {
            state.yaw += dt * 0.28;
            state.pitch += (0.14 + Math.sin(t * 0.4) * 0.06 - state.pitch) * (1 - Math.exp(-dt * 1.2));
          } else if (idleMode === 'sway') {
            // Rock about the nearest face-on angle, so letters are never left reading backwards.
            const front = Math.round(state.yaw / TURN) * TURN;
            const nod = (NOD[0] + NOD[1]) / 2 + Math.sin(t * 0.4) * (NOD[1] - NOD[0]) / 2;
            state.yaw += (front + Math.sin(t * 0.55) * swing - state.yaw) * (1 - Math.exp(-dt * 1.4));
            state.pitch += (nod - state.pitch) * (1 - Math.exp(-dt * 1.2));
          }
        }
      }
      const lean = reduceMotion || state.dragging ? 0 : 1;
      const k = 1 - Math.exp(-dt * 5);
      state.lookYaw += (state.wantLookYaw * lean - state.lookYaw) * k;
      state.lookPitch += (state.wantLookPitch * lean - state.lookPitch) * k;
      dist += (fitDistance() * state.zoom - dist) * (1 - Math.exp(-dt * 8));
      dist = Math.max(dist, turned() * state.zoom);   // a quick flick never outruns the camera: back at once, in at ease
    }

    logo.rotation.set(state.pitch + state.lookPitch, state.yaw + state.lookYaw, 0);
    camera.position.set(0, 0, dist);

    normal.set(0, 0, 1).applyEuler(logo.rotation);
    const facing = Math.max(0, normal.z);
    for (const s of glints) {
      const pulse = reduceMotion ? 0.85 : 0.7 + 0.3 * Math.sin(t * 1.6 + s.userData.phase);
      s.material.opacity = Math.pow(facing, 6) * pulse * (kind === 'glass' ? 0.7 : 1);
      s.scale.setScalar(s.userData.size * (0.8 + 0.4 * pulse));
    }
    renderer.render(scene, camera);
    if (broken) { fail(); return; }
    if (!drawn) { drawn = true; if (typeof opts.onReady === 'function') opts.onReady(api); }
  }
  // Nothing can be drawn with what this device has: stop for good and tell the page (onFail, or onLost for a page
  // built before there was one), which shows the flat mark. Never onReady: the page must not fade to the canvas.
  function fail() {
    if (gone) return;
    const tell = typeof opts.onFail === 'function' ? opts.onFail : opts.onLost;
    api.dispose();
    if (typeof tell === 'function') { try { tell(api); } catch { /* the page's own handler */ } }
  }

  if (opts.pauseOffscreen) {
    const seen = new IntersectionObserver((entries) => { onScreen = entries[entries.length - 1].isIntersecting; update(); });
    seen.observe(canvas);
    undo.push(() => seen.disconnect());
    on(document, 'visibilitychange', update);
  }

  api.setView = (name) => {
    const v = VIEWS[name] || VIEWS.front;
    // Take the short way round to the requested yaw.
    const turns = Math.round((state.yaw - v[0]) / TURN);
    state.target = [v[0] + turns * TURN, v[1]];
    state.vYaw = state.vPitch = 0;
    state.lastInput = performance.now();
    wake();
  };
  Object.defineProperty(api, 'material', { get: () => kind, enumerable: true });
  // dispose({ releaseContext: true }) also lets the WebGL context go, for a caller that will not mount on this
  // canvas again (a browser keeps only so many contexts alive at once).
  api.dispose = (how) => {
    gone = true;
    ready = false;
    stop();
    const gl = renderer.getContext();
    for (const u of undo.splice(0).reverse()) { try { u(); } catch { /* already gone */ } }
    if (how && how.releaseContext) {
      try { const ext = gl.getExtension('WEBGL_lose_context'); if (ext && !gl.isContextLost()) ext.loseContext(); } catch { /* already gone */ }
    }
  };

  await pause();
  built = true;
  prepare();
  return api;
}
