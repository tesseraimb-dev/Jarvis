// Galpão 490 m² — Téssera. Pure function of time: window.seek(t) paints frame t (lib/motion.js).
// Timing in beats (u) on the measured grid (120 bpm: 1 beat = 0.5 s). Plan: docs/shotlist.md.
import * as M from './lib/motion.js';
import * as G from './lib/gl.js';
import { TextGeometry } from 'three/addons/geometries/TextGeometry.js';

const THREE = G.THREE;
const { W, H, E, prog, lerp, clamp, springU, SPRING, font, layout, fill, rrect, bump, hash01 } = M;

// ------------------------------------------------------------------ brand
const C = { green: '#1B4132', deep: '#0F2A20', gold: '#D9B46A', goldHi: '#F1D9A0', white: '#FFFFFF', ink: '#0B1F17' };
const DISPLAY = 'Display', UI = 'UI';

// ------------------------------------------------------------------ hits (sfx.mjs voices these)
const HITS = [
  [0, 'abre aérea', 'impact'],
  [0.4, 'G', 'pop', { pitch: 'C5' }], [0.9, 'Ã', 'pop', { pitch: 'F5' }], [1.6, 'galpão trava', 'thud'],
  [2.4, 'para locação', 'click'],
  [7.4, 'título sai', 'whoosh', { len: 0.45, from: 500, to: 2600 }],
  [8.5, 'pin', 'blip', { pitch: 'A5' }],
  [9, 'alça desenha', 'riser', { len: 1.2 }],
  [11.5, 'rodovia', 'tick'],
  [15.6, 'mergulho 3D', 'whoosh', { len: 0.5 }],
  [16, 'estrada 3D', 'sub', { len: 0.8 }],
  [18.3, 'placa MG', 'whoosh', { len: 0.35, from: 2200, to: 500, pan: -0.3 }],
  [19.9, 'placa SP', 'whoosh', { len: 0.35, from: 2200, to: 500, pan: 0.3 }],
  [21.9, 'placa PR', 'whoosh', { len: 0.35, from: 2200, to: 500 }],
  [23.7, 'whip docas', 'whoosh', { len: 0.4, from: 600, to: 2600 }],
  [24, 'docas', 'thud'],
  [25, 'card doca', 'pop', { pitch: 'D6' }],
  [29.6, 'entra no galpão', 'whoosh', { len: 0.45 }],
  [30.6, '4', 'tick'], [30.9, '9', 'tick'], [31.2, '0', 'tick'],
  [31.6, '490 trava', 'impact'],
  [37.7, 'whip mezanino', 'whoosh', { len: 0.4, from: 2600, to: 600 }],
  [38, 'mezanino', 'thud'],
  [39, 'escritório', 'pop', { pitch: 'C6' }], [40, 'mezanino card', 'pop', { pitch: 'D6' }],
  [41, 'banheiros', 'pop', { pitch: 'E6' }], [42, 'copa', 'pop', { pitch: 'G6' }],
  [45.6, 'wipe fachada', 'whoosh', { len: 0.45 }],
  [46, 'fachada', 'thud'],
  [46.8, 'vaga 1', 'blip', { pitch: 'C6' }], [47.2, 'vaga 2', 'blip', { pitch: 'E6' }],
  [47.6, 'vaga 3', 'blip', { pitch: 'G6' }], [48, 'vaga 4', 'blip', { pitch: 'C7' }],
  [49, 'base comercial', 'pop', { pitch: 'G5' }],
  [52, 'preço', 'impact'],
  [53.4, 'preço trava', 'coins'],
  [56, 'logo', 'impact'],
  [57.2, 'téssera', 'bell', { pitch: 'D6' }],
];

// ------------------------------------------------------------------ captions (synced to the narration)
// [u0, u1, text]; *word* or *two words* is highlighted (numbers, states) in gold.
const CAPS = [ // [u0, u1 (speech ends), text, hold (last page stays until)]
  [0.6, 3.25, 'Galpão para *locação*', 7.2],
  [8.0, 15.2, 'Alça de acesso da doca direto à *principal rodovia* do Norte do Paraná', 15.8],
  [16.2, 23.0, 'Liga *Minas Gerais* e *São Paulo* e corta do *Norte ao Oeste* do Paraná', 23.7],
  [24.4, 28.4, 'Docas prontas para carga e descarga', 29.6],
  [30.4, 36.0, 'São *490 m²* de galpão', 37.6],
  [38.2, 44.4, 'Com escritório, mezanino, banheiros, copa e cozinha', 45.5],
  [46.2, 50.7, 'Vagas de estacionamento e base comercial', 51.8],
  [52.2, 55.8, 'Locação por *R$ 11.000,00* por mês', 55.9],
];

// ------------------------------------------------------------------ photo helper
// Places an image so normalized point (fx, fy) sits at screen (sx, sy), zoom relative to cover-fit.
// Returns P(nx, ny) -> canvas coords, for drawing on top of the photo.
function photo(ctx, img, { fx = 0.5, fy = 0.5, zoom = 1, sx = W / 2, sy = H / 2, rot = 0, alpha = 1 } = {}) {
  const s = Math.max(W / img.width, H / img.height) * zoom;
  const dw = img.width * s, dh = img.height * s;
  let x = sx - fx * dw, y = sy - fy * dh;
  if (!rot) { x = clamp(x, W - dw, 0); y = clamp(y, H - dh, 0); }
  ctx.save();
  ctx.globalAlpha = alpha;
  if (rot) { ctx.translate(W / 2, H / 2); ctx.rotate(rot); ctx.translate(-W / 2, -H / 2); }
  ctx.drawImage(img, x, y, dw, dh);
  ctx.restore();
  return (nx, ny) => [x + nx * dw, y + ny * dh];
}
const logZoom = (a, b, p) => a * (b / a) ** p;

function vignette(ctx, top = 0.55, bottom = 0.75) {
  let g = ctx.createLinearGradient(0, 0, 0, H * 0.42);
  g.addColorStop(0, `rgba(11,31,23,${top})`); g.addColorStop(1, 'rgba(11,31,23,0)');
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, H * 0.42);
  g = ctx.createLinearGradient(0, H * 0.55, 0, H);
  g.addColorStop(0, 'rgba(11,31,23,0)'); g.addColorStop(1, `rgba(11,31,23,${bottom})`);
  ctx.fillStyle = g; ctx.fillRect(0, H * 0.55, W, H * 0.45);
}

// ------------------------------------------------------------------ 3-D helpers
const MAT = {};
function mats() {
  MAT.white = new THREE.MeshStandardMaterial({ color: 0xf7f5ef, roughness: 0.35, metalness: 0.05 });
  MAT.greenSide = new THREE.MeshStandardMaterial({ color: 0x163a2b, roughness: 0.5, metalness: 0.1 });
  MAT.gold = new THREE.MeshStandardMaterial({ color: 0xc9a04f, roughness: 0.28, metalness: 0.85 });
  MAT.goldSide = new THREE.MeshStandardMaterial({ color: 0x7d5d22, roughness: 0.35, metalness: 0.8 });
}
// one mesh per glyph sharing a baseline (TextGeometry, x-centred per glyph, y untouched)
const gcache = new Map();
function glyphGeo(ch, size, depth) {
  const k = `${ch}|${size}|${depth}`;
  if (gcache.has(k)) return gcache.get(k);
  const g = new TextGeometry(ch, { font: G.FONT, size, depth, curveSegments: 5, bevelEnabled: true, bevelThickness: depth * 0.12, bevelSize: size * 0.012, bevelSegments: 2 });
  g.computeBoundingBox();
  const b = g.boundingBox;
  g.translate(-(b.max.x + b.min.x) / 2, -size * 0.36, -depth / 2);
  gcache.set(k, g); return g;
}
function word3D(str, size, depth, face, side, track = 0) {
  const group = new THREE.Group();
  const adv = [...str].map((ch) => (ch === ' ' ? size * 0.32 : (G.FONT.data.glyphs[ch] ? (G.FONT.data.glyphs[ch].ha * size) / G.FONT.data.resolution : size * 0.6)) + track * size);
  const total = adv.reduce((a, b) => a + b, 0) - track * size;
  let x = -total / 2; const glyphs = [];
  [...str].forEach((ch, i) => {
    if (ch !== ' ') {
      const m = new THREE.Mesh(glyphGeo(ch, size, depth), [face, side]);
      m.userData.home = new THREE.Vector3(x + (adv[i] - track * size) / 2, 0, 0);
      group.add(m); glyphs.push(m);
    }
    x += adv[i];
  });
  return { group, glyphs, width: total };
}

// --- type set: title, 490 m², price
function typeSet() {
  const scene = new THREE.Scene(); scene.environment = G.ENV;
  const cam = G.camera(35); cam.position.set(0, 0, 10); cam.lookAt(0, 0, 0);
  G.keyLights(scene, { key: 2.4, rim: 2.6, fill: 0.5, keyPos: [-3, 5, 8], rimPos: [4, 3, -5], rimColor: 0xffe6b0 });
  const W3 = {
    galpao: word3D('GALPÃO', 0.47, 0.22, MAT.white, MAT.greenSide, 0.02),
    para: word3D('PARA LOCAÇÃO', 0.22, 0.1, MAT.gold, MAT.goldSide, 0.06),
    n490: word3D('490', 0.86, 0.34, MAT.gold, MAT.goldSide, 0.02),
    m2: word3D('m', 0.42, 0.16, MAT.white, MAT.greenSide),
    sq: word3D('2', 0.22, 0.08, MAT.white, MAT.greenSide),
    loc: word3D('LOCAÇÃO', 0.3, 0.12, MAT.white, MAT.greenSide, 0.08),
    price: word3D('R$ 11.000,00', 0.36, 0.16, MAT.gold, MAT.goldSide),
  };
  Object.values(W3).forEach((w) => scene.add(w.group));
  return {
    scene, camera: cam,
    update(t, u, o) {
      Object.values(W3).forEach((w) => { w.group.visible = false; });
      if (o.mode === 'title') {
        const exit = E.inBack(prog(u, 7.1, 7.9), 1.3);
        const sway = Math.sin(u * 0.55) * 0.12;
        const g1 = W3.galpao, g2 = W3.para;
        g1.group.visible = g2.group.visible = true;
        g1.group.position.set(0, 1.62 + exit * 4.5, exit * 2); g1.group.rotation.set(-0.08 + exit * 0.6, sway, 0);
        g2.group.position.set(0, 0.98 + exit * 4.2, exit * 2); g2.group.rotation.set(-0.05 + exit * 0.6, sway * 0.8, 0);
        g1.glyphs.forEach((m, i) => {
          const k = springU(u, 0.25 + i * 0.13, SPRING.bouncy);
          m.position.set(m.userData.home.x, m.userData.home.y + (1 - k) * 3.2, (1 - k) * 2);
          m.rotation.set((1 - k) * -1.9, 0, (1 - k) * (i % 2 ? 0.5 : -0.5));
          m.visible = u > 0.2 + i * 0.13 - 0.3;
        });
        g2.glyphs.forEach((m, i) => {
          const k = springU(u, 2.2 + i * 0.05, SPRING.snappy);
          m.position.set(m.userData.home.x, m.userData.home.y, 0);
          m.rotation.set(0, (1 - k) * Math.PI * 0.5, 0);
          m.scale.setScalar(Math.max(0.001, k));
        });
      }
      if (o.mode === '490') {
        const n = W3.n490, m2 = W3.m2;
        n.group.visible = m2.group.visible = W3.sq.group.visible = true;
        const enter = springU(u, 30.2, SPRING.gentle);
        const exit = E.inBack(prog(u, 37.2, 37.9), 1.4);
        const ry = lerp(0.55, -0.12, E.outCubic(prog(u, 30.2, 37.5))) + exit * 0.9;
        n.group.position.set(-0.28, 0.62 + exit * 5, (1 - enter) * -6);
        n.group.rotation.set(-0.06, ry, 0);
        n.glyphs.forEach((m, i) => {
          const k = springU(u, 30.5 + i * 0.3, SPRING.snappy);
          m.position.set(m.userData.home.x, (1 - k) * 2.2, (1 - k) * 1.5);
          m.rotation.set((1 - k) * -Math.PI * 0.5, 0, 0);
          m.visible = u > 30.4 + i * 0.3;
        });
        const k2 = springU(u, 31.5, SPRING.bouncy);
        m2.group.position.set(1.12, 0.93 + exit * 5, (1 - enter) * -6);
        m2.group.rotation.set(0, ry * 0.8 + (1 - k2) * 1.4, 0);
        m2.group.scale.setScalar(Math.max(0.001, k2));
        W3.sq.group.position.set(1.36, 1.2 + exit * 5, (1 - enter) * -6);
        W3.sq.group.rotation.copy(m2.group.rotation);
        W3.sq.group.scale.setScalar(Math.max(0.001, springU(u, 31.8, SPRING.bouncy)));
      }
      if (o.mode === 'price') {
        const l = W3.loc, p = W3.price;
        l.group.visible = p.group.visible = true;
        const exit = E.inBack(prog(u, 55.4, 56), 1.5);
        const ry = Math.sin((u - 52) * 0.8) * 0.12;
        l.group.position.set(0, 1.05, exit * -8); l.group.rotation.set(0, ry, 0);
        p.group.position.set(0, 0.28, exit * -8); p.group.rotation.set(-0.05, ry, 0);
        l.glyphs.forEach((m, i) => {
          const k = springU(u, 51.55 + i * 0.04, SPRING.snappy);
          m.position.set(m.userData.home.x, (1 - k) * -0.6, 0); m.rotation.set((1 - k) * 1.6, 0, 0); m.scale.setScalar(Math.max(0.001, k));
        });
        p.glyphs.forEach((m, i) => {
          const k = springU(u, 51.8 + i * 0.07, SPRING.bouncy);
          m.position.set(m.userData.home.x, (1 - k) * 0.8, (1 - k) * 3); m.rotation.set((1 - k) * -Math.PI * 0.5, 0, 0);
          m.scale.setScalar(Math.max(0.001, Math.min(1.2, k)));
        });
      }
    },
  };
}

// --- card set: thick 3-D panels with brand graphics on the front face
function cardTexture(kicker, title, num) {
  const tex = G.canvasTexture(1024, 300);
  tex.draw((c, w, h) => {
    c.fillStyle = C.green; c.beginPath(); c.roundRect(0, 0, w, h, 36); c.fill();
    c.strokeStyle = 'rgba(217,180,106,0.85)'; c.lineWidth = 6; c.beginPath(); c.roundRect(10, 10, w - 20, h - 20, 28); c.stroke();
    let x = 64;
    if (num) {
      c.fillStyle = C.gold; c.font = font(150, 800, DISPLAY); c.textBaseline = 'middle'; c.fillText(num, 54, h / 2 + 8);
      x = 54 + c.measureText(num).width + 40;
      c.fillStyle = 'rgba(217,180,106,0.5)'; c.fillRect(x - 22, 70, 5, h - 140);
    }
    c.textBaseline = 'alphabetic';
    if (kicker) { c.fillStyle = C.gold; c.font = font(44, 600, UI); c.letterSpacing = '8px'; c.fillText(kicker, x, 116); c.letterSpacing = '0px'; }
    c.fillStyle = C.white;
    let size = 96; c.font = font(size, 800, DISPLAY);
    while (c.measureText(title).width > w - x - 50) { size -= 4; c.font = font(size, 800, DISPLAY); }
    c.fillText(title, x, kicker ? 214 : h / 2 + size * 0.36);
  });
  return tex;
}
function cardSet() {
  const scene = new THREE.Scene(); scene.environment = G.ENV;
  const cam = G.camera(35); cam.position.set(0, 0, 10); cam.lookAt(0, 0, 0);
  G.keyLights(scene, { key: 2.0, rim: 2.2, fill: 0.7, keyPos: [-3, 4, 8] });
  const side = new THREE.MeshStandardMaterial({ color: 0xb8924a, roughness: 0.3, metalness: 0.8 });
  const make = (k, t, n) => {
    const front = new THREE.MeshBasicMaterial({ map: cardTexture(k, t, n), transparent: true });
    const m = new THREE.Mesh(new THREE.BoxGeometry(3.2, 0.94, 0.08), [side, side, side, side, front, side]);
    scene.add(m); return m;
  };
  const CARDS = {
    doca: make('ACESSO DIRETO', 'DOCA COM ALÇA', null),
    f1: make(null, 'ESCRITÓRIO', '01'), f2: make(null, 'MEZANINO', '02'),
    f3: make(null, 'BANHEIROS', '03'), f4: make(null, 'COPA E COZINHA', '04'),
    vagas: make('ESTACIONAMENTO', 'VAGAS', null), base: make('PONTO DE NEGÓCIO', 'BASE COMERCIAL', null),
  };
  const place = (m, u0, x, y, s, exitU, dir = 1) => {
    const k = springU(u, u0, SPRING.bouncy);
    const ex = exitU ? E.inBack(prog(u, exitU, exitU + 0.6), 1.3) : 0;
    m.visible = u >= u0 - 0.05;
    m.position.set(x + (1 - k) * 4.5 * dir - ex * 6 * dir, y, (1 - k) * 2);
    m.rotation.set(0.05, (1 - k) * -1.5 * dir + 0.22 * dir + Math.sin(u * 0.6 + y) * 0.04 - ex * 0.8, (1 - k) * 0.2);
    m.scale.setScalar(s * Math.max(0.001, k));
  };
  let u = 0;
  return {
    scene, camera: cam,
    update(t, uu, o) {
      u = uu;
      Object.values(CARDS).forEach((m) => { m.visible = false; });
      if (o.mode === 'doca') place(CARDS.doca, 25, 0.05, 1.55, 0.95, 29.5, -1);
      if (o.mode === 'feat') {
        ['f1', 'f2', 'f3', 'f4'].forEach((k, i) => place(CARDS[k], 39 + i, -0.08 + (i % 2) * 0.16, 2.1 - i * 0.86, 0.92, 45.3 + i * 0.06, i % 2 ? -1 : 1));
      }
      if (o.mode === 'fach') {
        place(CARDS.vagas, 46.5, 0.1, 1.95, 0.9, 51.4, -1);
        place(CARDS.base, 49, -0.1, 1.0, 0.9, 51.5, 1);
      }
    },
  };
}

// --- road set: a fly-through on a stylised highway with overhead gantry signs
function signTexture(big, small, arrow) {
  const tex = G.canvasTexture(1024, 440);
  tex.draw((c, w, h) => {
    c.fillStyle = C.green; c.fillRect(0, 0, w, h);
    c.strokeStyle = C.white; c.lineWidth = 12; c.beginPath(); c.roundRect(22, 22, w - 44, h - 44, 26); c.stroke();
    c.textAlign = 'center';
    c.fillStyle = C.gold; c.font = font(arrow ? 120 : 210, 800, DISPLAY); c.fillText(big, w / 2, arrow ? 190 : 250);
    c.fillStyle = C.white; c.font = font(64, 700, DISPLAY); c.letterSpacing = '6px'; c.fillText(small, w / 2, arrow ? 330 : 360); c.letterSpacing = '0px';
    if (arrow) {
      c.fillStyle = C.gold;
      c.fillRect(w / 2 - 220, 222, 400, 22);
      c.beginPath(); c.moveTo(w / 2 + 230, 233); c.lineTo(w / 2 + 160, 190); c.lineTo(w / 2 + 160, 276); c.closePath(); c.fill();
    }
  });
  return tex;
}
const SIGNS = [ // [z, big, small, arrow]
  [-36, 'MG', 'MINAS GERAIS'],
  [-64, 'SP', 'SÃO PAULO'],
  [-96, 'NORTE', 'OESTE DO PARANÁ', true],
];
const ROAD_SPEED = 15; // units per beat
function roadSet() {
  const scene = new THREE.Scene(); scene.environment = G.ENV;
  scene.fog = new THREE.Fog(0x16392b, 30, 120);
  const cam = G.camera(52, 0.1, 300);
  G.keyLights(scene, { key: 1.6, rim: 1.4, fill: 0.9, keyPos: [-6, 12, 4], rimPos: [4, 6, -20] });
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(260, 420), new THREE.MeshStandardMaterial({ color: 0x1f4a37, roughness: 1 }));
  ground.rotation.x = -Math.PI / 2; ground.position.z = -150; scene.add(ground);
  const grid = new THREE.GridHelper(400, 100, 0x3f7a5f, 0x2c5e47); grid.position.set(0, 0.005, -150); scene.add(grid);
  const asphalt = new THREE.MeshStandardMaterial({ color: 0x2b302e, roughness: 0.9 });
  const road = new THREE.Mesh(new THREE.PlaneGeometry(9, 420), asphalt); road.rotation.x = -Math.PI / 2; road.position.set(0, 0.02, -150); scene.add(road);
  const lineW = new THREE.MeshBasicMaterial({ color: 0xf2f2ea });
  const lineG = new THREE.MeshBasicMaterial({ color: 0xe0b866 });
  [-4.2, 4.2].forEach((x) => { const l = new THREE.Mesh(new THREE.PlaneGeometry(0.16, 420), lineW); l.rotation.x = -Math.PI / 2; l.position.set(x, 0.03, -150); scene.add(l); });
  const dashGeo = new THREE.PlaneGeometry(0.2, 2.4);
  const dashes = new THREE.InstancedMesh(dashGeo, lineG, 140);
  const mtx = new THREE.Matrix4(), q = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, 0));
  for (let i = 0; i < 140; i++) { mtx.compose(new THREE.Vector3(i % 2 ? 1.5 : -1.5, 0.03, 10 - Math.floor(i / 2) * 6), q, new THREE.Vector3(1, 1, 1)); dashes.setMatrixAt(i, mtx); }
  scene.add(dashes);
  // lamp posts
  const poleGeo = new THREE.CylinderGeometry(0.08, 0.1, 6, 8), headGeo = new THREE.BoxGeometry(0.9, 0.12, 0.3);
  const poleMat = new THREE.MeshStandardMaterial({ color: 0x9aa5a0, roughness: 0.4, metalness: 0.7 });
  const headMat = new THREE.MeshBasicMaterial({ color: 0xffe9b8 });
  const poles = new THREE.InstancedMesh(poleGeo, poleMat, 60), heads = new THREE.InstancedMesh(headGeo, headMat, 60);
  for (let i = 0; i < 60; i++) {
    const x = i % 2 ? 6.2 : -6.2, z = 4 - Math.floor(i / 2) * 9;
    mtx.compose(new THREE.Vector3(x, 3, z), new THREE.Quaternion(), new THREE.Vector3(1, 1, 1)); poles.setMatrixAt(i, mtx);
    mtx.compose(new THREE.Vector3(x - Math.sign(x) * 0.4, 6, z), new THREE.Quaternion(), new THREE.Vector3(1, 1, 1)); heads.setMatrixAt(i, mtx);
  }
  scene.add(poles, heads);
  // simple trees / blocks on the horizon for parallax
  const blockMat = new THREE.MeshStandardMaterial({ color: 0x2d6148, roughness: 0.9 });
  const blocks = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), blockMat, 90);
  for (let i = 0; i < 90; i++) {
    const sgn = i % 2 ? 1 : -1, x = sgn * (12 + hash01(i, 3) * 40), z = 10 - hash01(i, 5) * 240, h = 1 + hash01(i, 7) * 5;
    mtx.compose(new THREE.Vector3(x, h / 2, z), new THREE.Quaternion(), new THREE.Vector3(2 + hash01(i, 9) * 5, h, 2 + hash01(i, 11) * 5));
    blocks.setMatrixAt(i, mtx);
  }
  scene.add(blocks);
  // gantries
  const gantryMat = new THREE.MeshStandardMaterial({ color: 0xb9c2bd, roughness: 0.35, metalness: 0.8 });
  SIGNS.forEach(([z, big, small, arrow]) => {
    const g = new THREE.Group(); g.position.z = z;
    [-5.6, 5.6].forEach((x) => { const p = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.16, 7.6, 10), gantryMat); p.position.set(x, 3.8, 0); g.add(p); });
    const beam = new THREE.Mesh(new THREE.BoxGeometry(11.6, 0.3, 0.3), gantryMat); beam.position.set(0, 7.3, 0); g.add(beam);
    const front = new THREE.MeshBasicMaterial({ map: signTexture(big, small, arrow) });
    const back = new THREE.MeshStandardMaterial({ color: 0x163a2b });
    const panel = new THREE.Mesh(new THREE.BoxGeometry(6.4, 2.75, 0.18), [back, back, back, back, front, back]);
    panel.position.set(0, 5.6, 0.25); g.add(panel);
    scene.add(g);
  });
  return {
    scene, camera: cam,
    update(t, u) {
      const p = u - 16;
      const z = 6 - p * ROAD_SPEED + E.outCubic(prog(u, 23.3, 24)) * -6;
      const y = 2.4 + Math.sin(p * 0.7) * 0.25 - (1 - E.outCubic(prog(u, 15.6, 17))) * -9;
      const x = Math.sin(p * 0.45) * 1.2;
      const lookY = 3.4 - (1 - E.outCubic(prog(u, 15.6, 17))) * 6;
      G.lookFrom(cam, [x, y, z], [x * 0.4, lookY, z - 30], Math.sin(p * 0.45 + 0.6) * -0.05);
    },
  };
}

// ------------------------------------------------------------------ captions
const CAP_Y = 1430, CAP_SIZE = 70, CAP_MAXW = 900;
let PAGES = null;
function buildPages(ctx) {
  const pages = [];
  CAPS.forEach(([u0, u1, str, hold]) => {
    // tokens: *a b* is one highlighted token
    const toks = [];
    str.replace(/\*([^*]+)\*|(\S+)/g, (m, hl, w) => { toks.push({ text: hl || w, hl: !!hl }); return m; });
    const weights = toks.map((k) => k.text.replace(/[^\wÀ-ú]/g, '').length + 2);
    const total = weights.reduce((a, b) => a + b, 0);
    let acc = 0;
    toks.forEach((k, i) => { k.u = u0 + (acc / total) * (u1 - u0) * 0.92; acc += weights[i]; });
    let cur = null;
    toks.forEach((k) => {
      const f = font(k.hl ? CAP_SIZE * 1.22 : CAP_SIZE, 800, DISPLAY);
      k.f = f; k.tw = layout(ctx, k.text, f).width; k.w = k.tw + (k.hl ? 40 : 0);
      const gap = CAP_SIZE * 0.3;
      if (!cur || cur.w + gap + k.w > CAP_MAXW || cur.toks.length >= 4) { cur = { toks: [], w: 0 }; pages.push(cur); }
      cur.w += (cur.toks.length ? gap : 0) + k.w; cur.toks.push(k);
    });
    // page timing: from first token to the next page's first token (or line end)
    const mine = pages.filter((p) => !p.u0);
    mine.forEach((p, i) => { p.u0 = p.toks[0].u; p.u1 = i + 1 < mine.length ? mine[i + 1].toks[0].u : hold; });
  });
  return pages;
}
function captions(ctx, u) {
  const page = PAGES.find((p) => u >= p.u0 - 0.05 && u < p.u1);
  if (!page) return;
  const gap = CAP_SIZE * 0.3;
  let x = W / 2 - page.w / 2;
  const pin = springU(u, page.u0 - 0.05, SPRING.snappy);
  const out = prog(u, page.u1 - 0.12, page.u1);
  ctx.save();
  ctx.globalAlpha = 1 - out;
  page.toks.forEach((k) => {
    const on = u >= k.u - 0.08;
    const s = on ? Math.min(1.06, springU(u, k.u - 0.08, SPRING.bouncy)) : 0;
    const cx = x + k.w / 2, cy = CAP_Y + (1 - pin) * 30;
    if (s > 0.001) {
      ctx.save();
      ctx.translate(cx, cy); ctx.scale(s, s);
      if (k.hl) {
        ctx.rotate(-0.035);
        const pad = 18; rrect(ctx, -k.tw / 2 - pad, -CAP_SIZE * 1.02, k.tw + pad * 2, CAP_SIZE * 1.42, 18);
        ctx.fillStyle = C.green; ctx.fill();
        ctx.strokeStyle = C.gold; ctx.lineWidth = 4; ctx.stroke();
      }
      ctx.font = k.f; ctx.textAlign = 'center';
      ctx.lineJoin = 'round';
      if (!k.hl) { ctx.lineWidth = 14; ctx.strokeStyle = 'rgba(11,31,23,0.92)'; ctx.strokeText(k.text, 0, 0); }
      const active = u < k.u + 0.9;
      ctx.fillStyle = k.hl ? C.goldHi : (active ? C.white : '#E3EAE6');
      ctx.fillText(k.text, 0, 0);
      ctx.restore();
    }
    x += k.w + gap;
  });
  ctx.restore();
}

// ------------------------------------------------------------------ scenes
const S = {};

// S1 + S2: aerial — drone dive, then the route to the highway (u 0..16)
const ROUTE = [[0.355, 0.515], [0.31, 0.49], [0.27, 0.43], [0.245, 0.35], [0.2, 0.315], [0.14, 0.31], [0.11, 0.26], [0.09, 0.15], [0.07, 0.0]];
const HIGHWAY = [[0.245, 1.0], [0.22, 0.9], [0.18, 0.7], [0.13, 0.5], [0.1, 0.32], [0.075, 0.12], [0.06, 0.0]];
function polyPath(ctx, P, pts, k) {
  // draw the first k (0..1) of a polyline by length
  const q = pts.map(([a, b]) => P(a, b));
  const seg = []; let L = 0;
  for (let i = 1; i < q.length; i++) { const d = Math.hypot(q[i][0] - q[i - 1][0], q[i][1] - q[i - 1][1]); seg.push(d); L += d; }
  let rem = L * k; ctx.beginPath(); ctx.moveTo(...q[0]); let end = q[0], ang = 0;
  for (let i = 1; i < q.length && rem > 0; i++) {
    const f = Math.min(1, rem / seg[i - 1]);
    end = [lerp(q[i - 1][0], q[i][0], f), lerp(q[i - 1][1], q[i][1], f)];
    ang = Math.atan2(q[i][1] - q[i - 1][1], q[i][0] - q[i - 1][0]);
    ctx.lineTo(...end); rem -= seg[i - 1];
  }
  return { end, ang };
}
function sceneAerial(ctx, u, IMG) {
  // camera: dive (u0-8) then slide toward the highway (u8-16)
  const dive = E.outCubic(prog(u, 0, 7.5));
  const slide = E.inOutCubic(prog(u, 7.4, 10));
  const push = prog(u, 10, 16);
  const zoom = lerp(logZoom(1.12, 1.25, dive), logZoom(1.25, 1.75, push), slide);
  const fx = lerp(0.6, 0.27, slide), fy = lerp(0.52, 0.4, slide);
  const P = photo(ctx, IMG.aerea, { fx, fy, zoom });
  vignette(ctx, 0.75, 0.8);
  if (u >= 8) {
    // dark wash so the route reads
    ctx.fillStyle = `rgba(11,31,23,${0.28 * prog(u, 8, 9)})`; ctx.fillRect(0, 0, W, H);
    // pin on the building
    const [px, py] = P(0.55, 0.47);
    const pk = springU(u, 8.4, SPRING.bouncy);
    if (pk > 0.01) {
      const ring = (u - 8.4) % 2 / 2;
      ctx.strokeStyle = `rgba(241,217,160,${1 - ring})`; ctx.lineWidth = 5;
      ctx.beginPath(); ctx.arc(px, py, 30 + ring * 90, 0, M.TAU); ctx.stroke();
      ctx.save(); ctx.translate(px, py); ctx.scale(pk, pk);
      ctx.fillStyle = C.gold; ctx.beginPath(); ctx.arc(0, -70, 34, Math.PI * 0.8, Math.PI * 2.2); ctx.lineTo(0, 0); ctx.closePath(); ctx.fill();
      ctx.fillStyle = C.green; ctx.beginPath(); ctx.arc(0, -70, 14, 0, M.TAU); ctx.fill();
      ctx.restore();
      // label
      const lk = springU(u, 8.8, SPRING.snappy);
      ctx.save(); ctx.globalAlpha = clamp(lk); ctx.translate(px + 50 + (1 - lk) * 40, py - 150);
      rrect(ctx, 0, -46, 292, 64, 14); ctx.fillStyle = C.green; ctx.fill();
      ctx.fillStyle = C.white; ctx.font = font(34, 800, DISPLAY); ctx.textAlign = 'left'; ctx.fillText('O GALPÃO', 22, 0); ctx.restore();
    }
    // highway glow
    const hk = E.inOutCubic(prog(u, 11.2, 13.2));
    if (hk > 0) {
      ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      ctx.strokeStyle = 'rgba(255,255,255,0.35)'; ctx.lineWidth = 64; polyPath(ctx, P, HIGHWAY, hk); ctx.stroke();
      ctx.strokeStyle = C.white; ctx.lineWidth = 10; ctx.setLineDash([34, 24]); ctx.lineDashOffset = -u * 40; polyPath(ctx, P, HIGHWAY, hk); ctx.stroke();
      ctx.restore();
      const [hx, hy] = P(0.15, 0.62);
      const tk = springU(u, 12.4, SPRING.snappy);
      if (tk > 0.01) {
        ctx.save(); ctx.translate(Math.max(hx, 60), hy); ctx.scale(tk, tk);
        rrect(ctx, -10, -50, 430, 72, 14); ctx.fillStyle = C.white; ctx.fill();
        ctx.fillStyle = C.green; ctx.font = font(34, 800, DISPLAY); ctx.textAlign = 'left'; ctx.fillText('RODOVIA PRINCIPAL', 14, -2); ctx.restore();
      }
    }
    // the access route (alça): gold, drawn from the dock to the highway
    const rk = E.inOutCubic(prog(u, 9, 12.2));
    if (rk > 0) {
      ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      ctx.shadowColor = 'rgba(0,0,0,0.5)'; ctx.shadowBlur = 16;
      ctx.strokeStyle = C.gold; ctx.lineWidth = 20; const { end, ang } = polyPath(ctx, P, ROUTE, rk); ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.translate(...end); ctx.rotate(ang); ctx.fillStyle = C.gold;
      ctx.beginPath(); ctx.moveTo(30, 0); ctx.lineTo(-18, -26); ctx.lineTo(-18, 26); ctx.closePath(); ctx.fill();
      ctx.restore();
      const [ax, ay] = P(0.29, 0.455);
      const ak = springU(u, 10, SPRING.bouncy);
      if (ak > 0.01) {
        ctx.save(); ctx.translate(ax + 30, ay); ctx.scale(ak, ak);
        rrect(ctx, 0, -50, 370, 72, 14); ctx.fillStyle = C.gold; ctx.fill();
        ctx.fillStyle = C.ink; ctx.font = font(34, 800, DISPLAY); ctx.textAlign = 'left'; ctx.fillText('ALÇA DE ACESSO', 22, -2); ctx.restore();
      }
    }
    // dive into 3-D: the frame pushes toward the road
    const d = E.inCubic(prog(u, 15, 16));
    if (d > 0) { ctx.fillStyle = `rgba(22,57,43,${d})`; ctx.fillRect(0, 0, W, H); }
  }
  if (u < 8) G.renderSet(ctx, S.type, 0, u, { mode: 'title' });
}

// S3: 3-D road (u 16..24)
function sceneRoad(ctx, u) {
  const g = ctx.createLinearGradient(0, 0, 0, H * 0.6);
  g.addColorStop(0, '#0d241b'); g.addColorStop(0.75, '#1d4a37'); g.addColorStop(1, '#3d6e50');
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  // sun glow on the horizon (gold), toward the west
  const rg = ctx.createRadialGradient(W * 0.55, H * 0.38, 10, W * 0.55, H * 0.38, 520);
  rg.addColorStop(0, 'rgba(241,217,160,0.55)'); rg.addColorStop(1, 'rgba(241,217,160,0)');
  ctx.fillStyle = rg; ctx.fillRect(0, 0, W, H);
  G.renderSet(ctx, S.road, 0, u);
  vignette(ctx, 0.35, 0.6);
}

// whip between two scenes: A slides out as B slides in (both on screen)
function whip(ctx, u, u0, len, drawA, drawB, dir = [-1, 0]) {
  const p = E.inOutCubic(prog(u, u0, u0 + len));
  ctx.save(); ctx.translate(dir[0] * W * p, dir[1] * H * p); drawA(); ctx.restore();
  ctx.save(); ctx.translate(-dir[0] * W * (1 - p), -dir[1] * H * (1 - p)); drawB(); ctx.restore();
}

// S4: docks (u 24..30)
function sceneDocas(ctx, u, IMG, withCard = true) {
  const p = prog(u, 23.7, 30.2);
  const into = E.inCubic(prog(u, 29.2, 30.2));
  photo(ctx, IMG.docas, { fx: 0.52, fy: 0.5, zoom: logZoom(1.04, 1.16, p) * logZoom(1, 2.6, into) });
  vignette(ctx, 0.6, 0.7);
  if (withCard) G.renderSet(ctx, S.cards, 0, u, { mode: 'doca' });
}
// S5: 490 m² (u 30..38)
function scene490(ctx, u, IMG, with3D = true) {
  const p = prog(u, 29.8, 38);
  photo(ctx, IMG.interno, { fx: 0.4, fy: 0.5, zoom: logZoom(1.45, 1.05, E.outCubic(prog(u, 29.8, 31))) * logZoom(1, 1.1, p) });
  ctx.fillStyle = 'rgba(11,31,23,0.32)'; ctx.fillRect(0, 0, W, H);
  vignette(ctx, 0.6, 0.75);
  if (with3D) {
    // floor plate outline that expands with the number
    const k = springU(u, 31.6, SPRING.gentle);
    if (k > 0.01) {
      ctx.save(); ctx.translate(W / 2, 1080); ctx.transform(1, 0, -0.9, 0.38, 0, 0); ctx.scale(k, k);
      ctx.strokeStyle = 'rgba(217,180,106,0.85)'; ctx.lineWidth = 5; ctx.setLineDash([22, 14]); ctx.lineDashOffset = -u * 30;
      ctx.strokeRect(-340, -340, 680, 680); ctx.restore();
    }
    G.renderSet(ctx, S.type, 0, u, { mode: '490' });
    const lk = springU(u, 32.2, SPRING.snappy);
    if (lk > 0.01 && u < 37.4) {
      ctx.save(); ctx.globalAlpha = clamp(lk); ctx.textAlign = 'center';
      ctx.fillStyle = C.white; ctx.font = font(40, 600, UI); ctx.letterSpacing = '10px';
      ctx.fillText('DE ÁREA DE GALPÃO', W / 2 + 5, 1150 + (1 - lk) * 30); ctx.letterSpacing = '0px'; ctx.restore();
    }
  }
}
// S6: mezzanine + features (u 38..46)
function sceneMezanino(ctx, u, IMG, withCards = true) {
  const p = prog(u, 37.7, 46);
  photo(ctx, IMG.mezanino, { fx: 0.5, fy: lerp(0.35, 0.6, E.inOutSine(p)), zoom: logZoom(1.18, 1.06, p) });
  ctx.fillStyle = 'rgba(11,31,23,0.25)'; ctx.fillRect(0, 0, W, H);
  vignette(ctx, 0.5, 0.75);
  if (withCards) G.renderSet(ctx, S.cards, 0, u, { mode: 'feat' });
}
// S7: storefront: parking + commercial base (u 46..52)
const VAGAS = [[[0.157, 0.566], [0.242, 0.544]], [[0.350, 0.566], [0.390, 0.541]], [[0.538, 0.541], [0.548, 0.556]], [[0.663, 0.541], [0.730, 0.568]]];
function sceneFachada(ctx, u, IMG, withCards = true) {
  const p = prog(u, 45.6, 52.2);
  const P = photo(ctx, IMG.fachada, { fx: 0.5, fy: 0.5, zoom: logZoom(1.02, 1.14, p) });
  vignette(ctx, 0.55, 0.7);
  VAGAS.forEach(([a, b], i) => {
    const k = E.outCubic(prog(u, 46.8 + i * 0.4, 47.3 + i * 0.4));
    if (k <= 0) return;
    const A = P(...a), B = P(...b);
    ctx.save(); ctx.lineCap = 'round'; ctx.strokeStyle = C.goldHi; ctx.shadowColor = C.gold; ctx.shadowBlur = 30 * k; ctx.lineWidth = 12;
    ctx.beginPath(); ctx.moveTo(...A); ctx.lineTo(lerp(A[0], B[0], k), lerp(A[1], B[1], k)); ctx.stroke();
    // a "P" marker over each bay
    const s = springU(u, 46.9 + i * 0.4, SPRING.bouncy);
    if (i < 3 && s > 0.01) {
      const [nx, ny] = [(a[0] + VAGAS[i + 1][0][0]) / 2, 0.585];
      const [mx, my] = P(nx, ny);
      ctx.shadowBlur = 0; ctx.translate(mx, my); ctx.scale(s, s);
      ctx.fillStyle = C.green; ctx.beginPath(); ctx.arc(0, 0, 34, 0, M.TAU); ctx.fill();
      ctx.strokeStyle = C.gold; ctx.lineWidth = 4; ctx.stroke();
      ctx.fillStyle = C.white; ctx.font = font(40, 800, DISPLAY); ctx.textAlign = 'center'; ctx.fillText('P', 0, 14);
    }
    ctx.restore();
  });
  if (withCards) G.renderSet(ctx, S.cards, 0, u, { mode: 'fach' });
}
// S8: price (u 52..56)
function scenePreco(ctx, u, IMG) {
  const p = prog(u, 51.6, 56);
  ctx.save(); ctx.filter = 'blur(18px)';
  photo(ctx, IMG.aerea, { fx: 0.62, fy: 0.55, zoom: logZoom(1.3, 1.5, p) });
  ctx.restore();
  ctx.fillStyle = 'rgba(15,42,32,0.78)'; ctx.fillRect(0, 0, W, H);
  // gold rules framing the price
  const k = E.outCubic(prog(u, 51.9, 52.9));
  ctx.fillStyle = C.gold; ctx.fillRect(W / 2 - 300 * k, 610, 600 * k, 5); ctx.fillRect(W / 2 - 300 * k, 1170, 600 * k, 5);
  G.renderSet(ctx, S.type, 0, u, { mode: 'price' });
  const mk = springU(u, 53.4, SPRING.snappy);
  if (mk > 0.01) {
    ctx.save(); ctx.globalAlpha = clamp(mk); ctx.textAlign = 'center';
    ctx.fillStyle = C.white; ctx.font = font(52, 700, DISPLAY); ctx.letterSpacing = '12px';
    ctx.fillText('POR MÊS', W / 2 + 6, 1100 + (1 - mk) * 30); ctx.letterSpacing = '0px'; ctx.restore();
  }
}
// S9: logo animation (u 56..60)
function sceneLogo(ctx, u, IMG) {
  fill(ctx, C.green);
  // soft radial light behind the mark
  const rg = ctx.createRadialGradient(W / 2, 820, 20, W / 2, 820, 760);
  rg.addColorStop(0, 'rgba(60,120,90,0.55)'); rg.addColorStop(1, 'rgba(27,65,50,0)');
  ctx.fillStyle = rg; ctx.fillRect(0, 0, W, H);
  const icon = IMG.icon, word = IMG.word, sub = IMG.sub;
  // icon: rises and reveals bottom-up, with a spring
  const ik = springU(u, 55.85, SPRING.bouncy);
  const ih = 330, iw = ih * icon.width / icon.height;
  const iy = 520;
  const rev = E.outCubic(prog(u, 55.85, 56.7));
  ctx.save();
  ctx.beginPath(); ctx.rect(0, iy + ih * (1 - rev) - 4, W, ih * rev + 8); ctx.clip();
  ctx.translate(W / 2, iy + ih / 2); ctx.scale(lerp(0.6, 1, ik), lerp(0.6, 1, ik)); ctx.rotate((1 - ik) * -0.2);
  ctx.drawImage(icon, -iw / 2, -ih / 2, iw, ih);
  ctx.restore();
  // wordmark: slices wipe in left to right with an upward settle
  const ww = 840, wh = ww * word.height / word.width, wx = (W - ww) / 2, wy = 940;
  const N = 7;
  for (let i = 0; i < N; i++) {
    const k = springU(u, 56.9 + i * 0.07, SPRING.snappy);
    if (k <= 0.001) continue;
    const sx0 = (word.width * i) / N, sw = word.width / N;
    ctx.save(); ctx.globalAlpha = clamp(k);
    ctx.drawImage(word, sx0, 0, sw, word.height, wx + (ww * i) / N, wy + (1 - k) * 60, ww / N + 1, wh);
    ctx.restore();
  }
  // subline with tracking reveal
  const sk = E.outCubic(prog(u, 57.6, 58.4));
  if (sk > 0) {
    const sw2 = 700 * lerp(1.12, 1, sk), sh2 = sw2 * sub.height / sub.width;
    ctx.save(); ctx.globalAlpha = sk;
    ctx.drawImage(sub, (W - sw2) / 2, wy + wh + 48, sw2, sh2); ctx.restore();
  }
  // light sweep across the whole mark
  const sw = prog(u, 58.2, 59.2);
  if (sw > 0 && sw < 1) {
    ctx.save(); ctx.globalCompositeOperation = 'lighter';
    const gx = lerp(-200, W + 200, E.inOutSine(sw));
    const lg = ctx.createLinearGradient(gx - 120, 0, gx + 120, 0);
    lg.addColorStop(0, 'rgba(255,240,200,0)'); lg.addColorStop(0.5, 'rgba(255,240,200,0.22)'); lg.addColorStop(1, 'rgba(255,240,200,0)');
    ctx.fillStyle = lg; ctx.fillRect(0, 480, W, 760); ctx.restore();
  }
  // call to action
  const ck = springU(u, 58.3, SPRING.bouncy);
  if (ck > 0.01) {
    ctx.save(); ctx.translate(W / 2, 1420); ctx.scale(ck, ck);
    rrect(ctx, -290, -58, 580, 100, 50); ctx.fillStyle = C.gold; ctx.fill();
    ctx.fillStyle = C.ink; ctx.font = font(40, 800, DISPLAY); ctx.textAlign = 'center'; ctx.letterSpacing = '3px';
    ctx.fillText('AGENDE SUA VISITA', 2, 6); ctx.letterSpacing = '0px'; ctx.restore();
  }
}

// ------------------------------------------------------------------ film
M.film({
  fonts: [font(100, 800, DISPLAY), font(40, 600, UI), font(40, 700, DISPLAY)],
  images: {
    aerea: 'assets/photos/aerea.png', docas: 'assets/photos/docas.png', interno: 'assets/photos/interno_doca.png',
    mezanino: 'assets/photos/mezanino.png', fachada: 'assets/photos/fachada.png',
    icon: 'assets/logo_icon.png', word: 'assets/logo_word.png', sub: 'assets/logo_sub.png',
  },
  hits: HITS,
  samples: (t) => (t < 4 || (t > 7.8 && t < 12.1) || (t > 15 && t < 23) || (t > 26 && t < 28)) ? 3 : 6,
  async init(ctx) {
    await G.initGL({ font: 'fonts/display.ttf' });
    mats();
    S.type = typeSet(); S.cards = cardSet(); S.road = roadSet();
    PAGES = buildPages(ctx);
  },
  draw(ctx, u, t, IMG) {
    if (u < 16) sceneAerial(ctx, u, IMG);
    else if (u < 23.7) sceneRoad(ctx, u);
    else if (u < 24.5) whip(ctx, u, 23.7, 0.8, () => sceneRoad(ctx, u), () => sceneDocas(ctx, u, IMG, false));
    else if (u < 30) sceneDocas(ctx, u, IMG);
    else if (u < 37.7) scene490(ctx, u, IMG);
    else if (u < 38.5) whip(ctx, u, 37.7, 0.8, () => scene490(ctx, u, IMG, false), () => sceneMezanino(ctx, u, IMG, false), [0, -1]);
    else if (u < 45.6) sceneMezanino(ctx, u, IMG);
    else if (u < 46.4) {
      // green diagonal panel wipes mezzanine -> storefront
      const p = E.inOutCubic(prog(u, 45.6, 46.4));
      if (p < 0.5) sceneMezanino(ctx, u, IMG); else sceneFachada(ctx, u, IMG, false);
      const x = lerp(-W * 1.6, W * 1.6, p);
      ctx.save(); ctx.translate(x, 0); ctx.transform(1, 0, -0.35, 1, 0, 0);
      ctx.fillStyle = C.green; ctx.fillRect(-W * 0.4, 0, W * 1.2, H);
      ctx.fillStyle = C.gold; ctx.fillRect(W * 0.8, 0, 18, H); ctx.restore();
    }
    else if (u < 52) sceneFachada(ctx, u, IMG);
    else if (u < 56) scenePreco(ctx, u, IMG);
    else sceneLogo(ctx, u, IMG);
    if (u < 56) captions(ctx, u);
  },
});
