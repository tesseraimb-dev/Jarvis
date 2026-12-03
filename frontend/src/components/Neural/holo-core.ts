import * as THREE from 'three';
import type { VisualState } from '../../lib/jarvis-presence';

/**
 * The JARVIS holographic core: a golden sphere of line fragments, small
 * panels and open rings around a bright centre, in layers turning at
 * different speeds.
 *
 * Built for laptops that run the language model on the same GPU: the whole
 * geometry is static and uploaded once, every layer's motion happens in one
 * small vertex shader, and each frame only updates a handful of uniforms.
 * Thin additive lines, no particles, no noise, no post-processing.
 */

export interface HoloCoreOptions {
  maxFps?: number;
  /** Fraction of the shorter viewport side the sphere fills (default 0.62). */
  fill?: number;
  /** Calmer look for rest mode. */
  ambient?: boolean;
  pixelRatio?: number;
  antialias?: boolean;
  /** Unused; kept so callers can pass the older scene's options. */
  particles?: number;
}

export interface HoloParams {
  /** Rotation speed of the layers. */
  speed: number;
  /** Overall brightness. */
  glow: number;
  /** Flicker of the fragments, 0–1. */
  flicker: number;
  /** 1 turns the core amber-red. */
  error: number;
}

export const HOLO_STATE_PARAMS: Record<VisualState, HoloParams> = {
  standby: { speed: 0.12, glow: 0.62, flicker: 0.25, error: 0 },
  listening: { speed: 0.22, glow: 0.95, flicker: 0.4, error: 0 },
  thinking: { speed: 0.55, glow: 0.85, flicker: 0.7, error: 0 },
  searching: { speed: 0.8, glow: 0.9, flicker: 0.9, error: 0 },
  speaking: { speed: 0.3, glow: 0.95, flicker: 0.45, error: 0 },
  error: { speed: 0.1, glow: 0.55, flicker: 0.2, error: 1 },
};

/** Small deterministic PRNG so the sphere looks the same on every start. */
function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export interface HoloGeometryData {
  positions: Float32Array;
  /** Per vertex: layer index 0..LAYERS-1. */
  layers: Float32Array;
  /** Per vertex: random seed for flicker. */
  seeds: Float32Array;
  segments: number;
}

export const HOLO_LAYERS = 5;

/**
 * Line segments for the sphere: arc fragments on nested shells, short radial
 * ticks and small tangent panels. Pure, for tests.
 */
export function buildHoloGeometry(seed = 7, arcs = 1700, panels = 130): HoloGeometryData {
  const rand = mulberry32(seed);
  const pos: number[] = [];
  const layer: number[] = [];
  const seeds: number[] = [];

  const push = (a: THREE.Vector3, b: THREE.Vector3, l: number, s: number) => {
    pos.push(a.x, a.y, a.z, b.x, b.y, b.z);
    layer.push(l, l);
    seeds.push(s, s);
  };

  const randomUnit = () => {
    const u = rand() * 2 - 1;
    const t = rand() * Math.PI * 2;
    const r = Math.sqrt(1 - u * u);
    return new THREE.Vector3(r * Math.cos(t), u, r * Math.sin(t));
  };

  // Arc fragments: pieces of circles on shells of radius 0.45..1.0.
  for (let i = 0; i < arcs; i++) {
    const l = Math.floor(rand() * HOLO_LAYERS);
    const radius = 0.45 + (l / (HOLO_LAYERS - 1)) * 0.55 + (rand() - 0.5) * 0.06;
    const center = randomUnit();
    // Great-circle direction through `center`.
    const axis = new THREE.Vector3().crossVectors(center, randomUnit()).normalize();
    const steps = 2 + Math.floor(rand() * 5);
    const span = 0.08 + rand() * 0.35;
    const s = rand();
    let prev = center.clone().applyAxisAngle(axis, -span / 2).multiplyScalar(radius);
    for (let k = 1; k <= steps; k++) {
      const next = center
        .clone()
        .applyAxisAngle(axis, -span / 2 + (span * k) / steps)
        .multiplyScalar(radius);
      push(prev, next, l, s);
      prev = next;
    }
    // Some fragments carry a short radial tick, like the data streaks.
    if (rand() < 0.5) {
      const tip = center.clone().multiplyScalar(radius);
      push(tip, tip.clone().multiplyScalar(1 + 0.05 + rand() * (rand() < 0.15 ? 0.4 : 0.14)), l, s);
    }
  }

  // Small tangent panels (the "screens" floating in the sphere).
  for (let i = 0; i < panels; i++) {
    const l = Math.floor(rand() * HOLO_LAYERS);
    const radius = 0.5 + rand() * 0.45;
    const normal = randomUnit();
    const u = new THREE.Vector3().crossVectors(normal, Math.abs(normal.y) < 0.9 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0)).normalize();
    const v = new THREE.Vector3().crossVectors(normal, u).normalize();
    const w = 0.05 + rand() * 0.1;
    const h = 0.04 + rand() * 0.12;
    const c = normal.clone().multiplyScalar(radius);
    const corners = [
      c.clone().addScaledVector(u, -w).addScaledVector(v, -h),
      c.clone().addScaledVector(u, w).addScaledVector(v, -h),
      c.clone().addScaledVector(u, w).addScaledVector(v, h),
      c.clone().addScaledVector(u, -w).addScaledVector(v, h),
    ];
    const s = rand();
    for (let k = 0; k < 4; k++) push(corners[k], corners[(k + 1) % 4], l, s);
    // A couple of "text lines" inside the panel.
    for (let k = 1; k <= 2; k++) {
      const y = -h + (2 * h * k) / 3;
      push(
        c.clone().addScaledVector(u, -w * 0.7).addScaledVector(v, y),
        c.clone().addScaledVector(u, w * (0.1 + rand() * 0.6)).addScaledVector(v, y),
        l,
        s,
      );
    }
  }

  // Open rings around the sphere.
  const ringSpecs = [
    { r: 1.08, tilt: 0.35, start: 0.2, len: 4.6, l: HOLO_LAYERS - 1 },
    { r: 1.16, tilt: -0.6, start: 2.4, len: 3.4, l: 1 },
    { r: 0.62, tilt: 1.1, start: 0.0, len: 5.2, l: 2 },
    { r: 0.3, tilt: 0.2, start: 0.0, len: 6.1, l: 0 },
    { r: 0.24, tilt: -0.9, start: 1.0, len: 5.6, l: 3 },
    { r: 0.92, tilt: 0.05, start: 3.6, len: 2.2, l: 4 },
  ];
  for (const ring of ringSpecs) {
    const steps = 64;
    const s = rand();
    const rot = new THREE.Euler(ring.tilt, rand() * Math.PI, ring.tilt * 0.5);
    let prev: THREE.Vector3 | null = null;
    for (let k = 0; k <= steps; k++) {
      const a = ring.start + (ring.len * k) / steps;
      const p = new THREE.Vector3(Math.cos(a) * ring.r, 0, Math.sin(a) * ring.r).applyEuler(rot);
      if (prev) push(prev, p, ring.l, s);
      prev = p;
    }
  }

  return {
    positions: new Float32Array(pos),
    layers: new Float32Array(layer),
    seeds: new Float32Array(seeds),
    segments: pos.length / 6,
  };
}

const VERTEX = /* glsl */ `
attribute float aLayer;
attribute float aSeed;
uniform float uTime;
uniform float uScale;
uniform float uLevel;
varying float vSeed;
varying float vDepth;
mat3 rotY(float a){float c=cos(a),s=sin(a);return mat3(c,0.,-s,0.,1.,0.,s,0.,c);}
mat3 rotX(float a){float c=cos(a),s=sin(a);return mat3(1.,0.,0.,0.,c,s,0.,-s,c);}
void main(){
  // Each layer turns at its own speed and direction; odd layers also tilt.
  float dir = mod(aLayer, 2.0) < 0.5 ? 1.0 : -1.0;
  float a = uTime * (0.45 + aLayer * 0.22) * dir;
  vec3 p = rotY(a) * position;
  p = rotX(sin(uTime * 0.3 + aLayer) * 0.18 * dir) * p;
  // Speaking: outer layers swell more than inner ones, so the sphere seems
  // to move with the voice.
  p *= uScale * (1.0 + uLevel * (0.04 + 0.05 * aLayer));
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  vSeed = aSeed;
  vDepth = clamp(0.5 - p.z * 0.45, 0.25, 1.0);
  gl_Position = projectionMatrix * mv;
}
`;

const FRAGMENT = /* glsl */ `
uniform float uTime;
uniform float uGlow;
uniform float uFlicker;
uniform float uError;
uniform vec3 uGold;
uniform vec3 uHot;
uniform vec3 uErr;
varying float vSeed;
varying float vDepth;
void main(){
  float f = 0.5 + 0.5 * sin(uTime * (2.0 + vSeed * 6.0) + vSeed * 50.0);
  float b = mix(1.0, 0.35 + 0.65 * f, uFlicker) * uGlow * (1.15 - vDepth * 0.5);
  vec3 col = mix(uGold, uHot, f * 0.45);
  col = mix(col, uErr, uError);
  gl_FragColor = vec4(col * b * 1.6, 1.0);
}
`;

function glowTexture(): THREE.Texture {
  const size = 128;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    g.addColorStop(0, 'rgba(255,244,214,1)');
    g.addColorStop(0.18, 'rgba(255,200,90,0.85)');
    g.addColorStop(0.45, 'rgba(255,150,30,0.25)');
    g.addColorStop(1, 'rgba(255,120,0,0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, size, size);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export class HoloCore {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(38, 1, 0.1, 20);
  private root = new THREE.Group();
  private glow: THREE.Sprite;
  private halo: THREE.Sprite;
  private uniforms: Record<string, THREE.IUniform>;
  private disposables: Array<{ dispose(): void }> = [];
  private current: HoloParams = { ...HOLO_STATE_PARAMS.standby };
  private target: HoloParams = { ...HOLO_STATE_PARAMS.standby };
  private level = 0;
  private levelTarget = 0;
  private hover = 0;
  private hoverTarget = 0;
  private time = 0;
  private last = 0;
  private lastRender = 0;
  private frame = 0;
  private running = false;
  private maxFps: number;
  private fill: number;
  private ambient: boolean;
  private resizeObserver: ResizeObserver | null = null;
  private onVisibility = () => this.handleVisibility();
  /** Grow while the pointer is over the sphere. */
  private onPointer = (e: PointerEvent) => {
    const rect = this.container.getBoundingClientRect();
    const dx = e.clientX - (rect.left + rect.width / 2);
    const dy = e.clientY - (rect.top + rect.height / 2);
    const radius = (Math.min(rect.width, rect.height) * this.fill) / 2;
    this.hoverTarget = Math.hypot(dx, dy) < radius ? 1 : 0;
  };
  private onPointerLeave = () => {
    this.hoverTarget = 0;
  };

  constructor(private container: HTMLElement, options: HoloCoreOptions = {}) {
    this.maxFps = options.maxFps ?? 30;
    this.fill = options.fill ?? 0.78;
    this.ambient = !!options.ambient;

    this.renderer = new THREE.WebGLRenderer({
      antialias: options.antialias ?? false,
      // Opaque: macOS composites a transparent WebGL layer over the page on
      // every frame, which cost more than drawing the sphere itself.
      alpha: false,
      powerPreference: 'low-power',
    });
    this.renderer.setPixelRatio(options.pixelRatio ?? 1);
    this.renderer.setClearColor(0x030303, 1);
    this.renderer.domElement.style.display = 'block';
    this.renderer.domElement.setAttribute('aria-hidden', 'true');
    container.appendChild(this.renderer.domElement);

    this.camera.position.set(0, 0, 4);
    this.scene.add(this.root);

    this.uniforms = {
      uTime: { value: 0 },
      uScale: { value: 1 },
      uLevel: { value: 0 },
      uGlow: { value: this.current.glow },
      uFlicker: { value: this.current.flicker },
      uError: { value: 0 },
      uGold: { value: new THREE.Color('#ffa726') },
      uHot: { value: new THREE.Color('#fff0c2') },
      uErr: { value: new THREE.Color('#ff4a1c') },
    };

    const data = buildHoloGeometry();
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(data.positions, 3));
    geo.setAttribute('aLayer', new THREE.BufferAttribute(data.layers, 1));
    geo.setAttribute('aSeed', new THREE.BufferAttribute(data.seeds, 1));
    const mat = new THREE.ShaderMaterial({
      uniforms: this.uniforms,
      vertexShader: VERTEX,
      fragmentShader: FRAGMENT,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.root.add(new THREE.LineSegments(geo, mat));
    this.disposables.push(geo, mat);

    const tex = glowTexture();
    const spriteMat = new THREE.SpriteMaterial({
      map: tex,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      transparent: true,
    });
    this.glow = new THREE.Sprite(spriteMat);
    this.glow.scale.setScalar(1.1);
    this.root.add(this.glow);
    // A wide, faint haze around the whole sphere, like the reference glow.
    const haloMat = new THREE.SpriteMaterial({
      map: tex,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      transparent: true,
      opacity: 0.22,
    });
    this.halo = new THREE.Sprite(haloMat);
    this.halo.scale.setScalar(3.4);
    this.scene.add(this.halo);
    this.disposables.push(tex, spriteMat, haloMat);

    this.resize();
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(container);
    document.addEventListener('visibilitychange', this.onVisibility);
    if (!this.ambient) {
      window.addEventListener('pointermove', this.onPointer, { passive: true });
      document.documentElement.addEventListener('pointerleave', this.onPointerLeave);
    }
  }

  setState(state: VisualState) {
    this.target = { ...(HOLO_STATE_PARAMS[state] ?? HOLO_STATE_PARAMS.standby) };
    if (this.ambient) {
      this.target.speed *= 0.6;
      this.target.glow *= 0.85;
    }
  }

  /** Voice loudness 0–1 (speaking / listening). */
  setLevel(level: number) {
    this.levelTarget = Math.max(0, Math.min(1, level));
  }

  setMaxFps(fps: number) {
    this.maxFps = fps;
  }

  start() {
    if (this.running) return;
    this.running = true;
    this.last = performance.now();
    this.frame = requestAnimationFrame(this.tick);
  }

  stop() {
    this.running = false;
    cancelAnimationFrame(this.frame);
  }

  dispose() {
    this.stop();
    this.resizeObserver?.disconnect();
    document.removeEventListener('visibilitychange', this.onVisibility);
    window.removeEventListener('pointermove', this.onPointer);
    document.documentElement.removeEventListener('pointerleave', this.onPointerLeave);
    for (const d of this.disposables) d.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }

  private handleVisibility() {
    if (document.hidden) {
      cancelAnimationFrame(this.frame);
    } else if (this.running) {
      this.last = performance.now();
      this.frame = requestAnimationFrame(this.tick);
    }
  }

  private resize() {
    const w = Math.max(1, this.container.clientWidth);
    const h = Math.max(1, this.container.clientHeight);
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = `${w}px`;
    this.renderer.domElement.style.height = `${h}px`;
    this.camera.aspect = w / h;
    // Fit the outer ring (r≈1.2) to `fill` of the shorter side.
    const vFov = (this.camera.fov * Math.PI) / 180;
    const shorter = Math.min(1, w / h);
    this.camera.position.z = Math.max(2.6, 1.2 / (Math.tan(vFov / 2) * this.fill * shorter));
    this.camera.updateProjectionMatrix();
    this.renderer.render(this.scene, this.camera);
  }

  private tick = (now: number) => {
    if (!this.running || document.hidden) return;
    this.frame = requestAnimationFrame(this.tick);
    if (now - this.lastRender < 1000 / this.maxFps - 1) return;
    const dt = Math.min(0.1, (now - this.last) / 1000);
    this.last = now;
    this.lastRender = now;

    const ease = 1 - Math.exp(-dt * 2.4);
    const c = this.current;
    const t = this.target;
    c.speed += (t.speed - c.speed) * ease;
    c.glow += (t.glow - c.glow) * ease;
    c.flicker += (t.flicker - c.flicker) * ease;
    c.error += (t.error - c.error) * ease;
    this.level += (this.levelTarget - this.level) * (1 - Math.exp(-dt * 12));
    this.hover += (this.hoverTarget - this.hover) * (1 - Math.exp(-dt * 6));

    this.time += dt * c.speed;
    const breath = 0.5 + 0.5 * Math.sin(now / 1000 * 1.2);
    const u = this.uniforms;
    u.uTime.value = this.time;
    u.uScale.value = 1 + this.hover * 0.12 + this.level * 0.1;
    u.uLevel.value = this.level;
    u.uGlow.value = c.glow * (0.92 + 0.08 * breath) + this.level * 0.35 + this.hover * 0.15;
    u.uFlicker.value = c.flicker;
    u.uError.value = c.error;
    this.glow.scale.setScalar(0.95 + 0.15 * breath * c.glow + this.level * 0.6);
    (this.halo.material as THREE.SpriteMaterial).opacity = 0.16 + 0.1 * c.glow + this.level * 0.15;
    (this.halo.material as THREE.SpriteMaterial).color.setRGB(1, 1 - 0.45 * c.error, 1 - 0.6 * c.error);
    this.root.rotation.y += dt * c.speed * 0.15;

    this.renderer.render(this.scene, this.camera);
  };
}
