import * as THREE from 'three';
import type { VisualState } from '../../lib/jarvis-presence';

/**
 * JARVIS Neural Core: a real-time holographic sphere rendered with Three.js.
 *
 * Everything that moves is computed on the GPU in custom shaders: a shell of
 * particles displaced by 3-D noise, an inner core cloud, neural links with
 * travelling energy pulses, orbital rings and expanding energy waves. The
 * assistant state only changes uniforms, which are eased every frame so the
 * transitions stay fluid.
 */

export interface NeuralSceneOptions {
  /** Particles on the outer shell (default: adaptive, ~6000). */
  particles?: number;
  /** Frame-rate cap (default 60). */
  maxFps?: number;
  /** Fraction of the viewport height the sphere should fill (default 0.55). */
  fill?: number;
  /** Calmer, slower look for rest mode. */
  ambient?: boolean;
  /** Device pixel ratio cap (default min(devicePixelRatio, 2)). */
  pixelRatio?: number;
  /** MSAA (default true). */
  antialias?: boolean;
}

interface StateParams {
  speed: number;
  amplitude: number;
  glow: number;
  links: number;
  ringSpeed: number;
  waveRate: number;
  error: number;
  flow: number;
}

export const STATE_PARAMS: Record<VisualState, StateParams> = {
  standby: { speed: 0.18, amplitude: 0.035, glow: 0.55, links: 0.25, ringSpeed: 0.12, waveRate: 0, error: 0, flow: 0 },
  listening: { speed: 0.32, amplitude: 0.05, glow: 0.95, links: 0.45, ringSpeed: 0.25, waveRate: 1.6, error: 0, flow: 0 },
  thinking: { speed: 0.85, amplitude: 0.07, glow: 0.85, links: 1.0, ringSpeed: 0.6, waveRate: 0.25, error: 0, flow: 0.3 },
  searching: { speed: 1.15, amplitude: 0.06, glow: 0.9, links: 0.85, ringSpeed: 1.1, waveRate: 0.5, error: 0, flow: 1.0 },
  speaking: { speed: 0.45, amplitude: 0.05, glow: 0.9, links: 0.55, ringSpeed: 0.3, waveRate: 0, error: 0, flow: 0 },
  error: { speed: 0.2, amplitude: 0.03, glow: 0.5, links: 0.2, ringSpeed: 0.08, waveRate: 0, error: 1, flow: 0 },
};

// --- GLSL -------------------------------------------------------------------

// Ashima Arts 3-D simplex noise (MIT).
const NOISE_GLSL = /* glsl */ `
vec3 mod289(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 mod289(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 permute(vec4 x){return mod289(((x*34.0)+1.0)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1.0/6.0,1.0/3.0);const vec4 D=vec4(0.0,0.5,1.0,2.0);
  vec3 i=floor(v+dot(v,C.yyy));vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz);vec3 l=1.0-g;vec3 i1=min(g.xyz,l.zxy);vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx;vec3 x2=x0-i2+C.yyy;vec3 x3=x0-D.yyy;
  i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.0,i1.z,i2.z,1.0))+i.y+vec4(0.0,i1.y,i2.y,1.0))+i.x+vec4(0.0,i1.x,i2.x,1.0));
  float n_=0.142857142857;vec3 ns=n_*D.wyz-D.xzx;
  vec4 j=p-49.0*floor(p*ns.z*ns.z);vec4 x_=floor(j*ns.z);vec4 y_=floor(j-7.0*x_);
  vec4 x=x_*ns.x+ns.yyyy;vec4 y=y_*ns.x+ns.yyyy;vec4 h=1.0-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy);vec4 b1=vec4(x.zw,y.zw);
  vec4 s0=floor(b0)*2.0+1.0;vec4 s1=floor(b1)*2.0+1.0;vec4 sh=-step(h,vec4(0.0));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x);vec3 p1=vec3(a0.zw,h.y);vec3 p2=vec3(a1.xy,h.z);vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
  p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
  vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0);m=m*m;
  return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}
`;

const COMMON_UNIFORMS_GLSL = /* glsl */ `
uniform float uTime;
uniform float uSpeed;
uniform float uAmp;
uniform float uGlow;
uniform float uLevel;
uniform float uError;
uniform float uFlow;
uniform float uPixelRatio;
uniform vec3 uColorA;
uniform vec3 uColorB;
uniform vec3 uColorErr;
`;

const SHELL_VERT = /* glsl */ `
${COMMON_UNIFORMS_GLSL}
attribute float aSeed;
varying float vAlpha;
varying float vMix;
${NOISE_GLSL}
void main(){
  vec3 dir = normalize(position);
  float t = uTime * uSpeed;
  float n = snoise(dir * 2.2 + vec3(t * 0.6, t * 0.4, -t * 0.5));
  float n2 = snoise(dir * 5.5 - vec3(t, 0.0, t * 0.7));
  float radius = 1.0 + n * uAmp + n2 * uAmp * 0.35 + uLevel * 0.09 * (0.5 + 0.5 * n2);
  vec3 p = dir * radius;
  // searching: particles drift along latitude lines like scanning beams
  float ang = uFlow * (0.35 + 0.65 * aSeed) * uTime * 0.6;
  float c = cos(ang), s = sin(ang);
  p.xz = mat2(c, -s, s, c) * p.xz;
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  float twinkle = 0.55 + 0.45 * sin(uTime * (1.5 + aSeed * 3.0) + aSeed * 40.0);
  gl_PointSize = (2.2 + aSeed * 2.8) * (1.0 + uLevel * 0.8) * uPixelRatio * (3.6 / -mv.z);
  // front-facing particles brighter -> depth
  float facing = clamp(dot(normalize(-mv.xyz), normalize((modelViewMatrix * vec4(dir, 0.0)).xyz)) * 0.5 + 0.5, 0.0, 1.0);
  vAlpha = (0.35 + 0.65 * facing) * twinkle * (0.7 + 0.7 * uGlow);
  vMix = clamp(0.5 + n * 0.9, 0.0, 1.0);
}
`;

const POINT_FRAG = /* glsl */ `
${COMMON_UNIFORMS_GLSL}
varying float vAlpha;
varying float vMix;
void main(){
  vec2 c = gl_PointCoord - 0.5;
  float d = length(c);
  if (d > 0.5) discard;
  float soft = smoothstep(0.5, 0.0, d);
  vec3 col = mix(uColorB, uColorA, vMix);
  col = mix(col, uColorErr, uError);
  gl_FragColor = vec4(col * (0.8 + soft), soft * vAlpha);
}
`;

const CORE_VERT = /* glsl */ `
${COMMON_UNIFORMS_GLSL}
attribute float aSeed;
varying float vAlpha;
varying float vMix;
${NOISE_GLSL}
void main(){
  vec3 p = position;
  float t = uTime * (0.4 + uSpeed);
  float a = t * (0.6 + aSeed);
  float c = cos(a), s = sin(a);
  p.xy = mat2(c, -s, s, c) * p.xy;
  p += 0.06 * vec3(snoise(p * 3.0 + t), snoise(p * 3.0 - t), snoise(p * 3.0 + 7.0));
  p *= 1.0 + uLevel * 0.35;
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = (2.0 + aSeed * 3.0) * uPixelRatio * (3.0 / -mv.z);
  vAlpha = (0.35 + 0.65 * uGlow) * (0.6 + 0.4 * sin(uTime * 3.0 + aSeed * 20.0));
  vMix = 0.85;
}
`;

const LINK_VERT = /* glsl */ `
${COMMON_UNIFORMS_GLSL}
uniform float uLinks;
attribute float aT;
attribute float aSeed;
varying float vT;
varying float vSeed;
varying float vDepth;
${NOISE_GLSL}
void main(){
  vec3 dir = normalize(position);
  float t = uTime * uSpeed;
  float n = snoise(dir * 2.2 + vec3(t * 0.6, t * 0.4, -t * 0.5));
  vec3 p = dir * (0.985 + n * uAmp * 0.9);
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  vT = aT; vSeed = aSeed; vDepth = clamp((3.6 + mv.z) * 0.6, 0.0, 1.0);
}
`;

const LINK_FRAG = /* glsl */ `
${COMMON_UNIFORMS_GLSL}
uniform float uLinks;
varying float vT;
varying float vSeed;
varying float vDepth;
void main(){
  float travel = fract(uTime * (0.25 + uSpeed * 0.6) * (0.6 + vSeed) + vSeed * 13.0);
  float pulse = smoothstep(0.18, 0.0, abs(vT - travel));
  float isLive = step(1.0 - uLinks, fract(vSeed * 7.31));
  float base = 0.05 + 0.10 * uLinks;
  float a = (base + pulse * 0.85 * isLive) * (0.35 + 0.65 * vDepth);
  vec3 col = mix(uColorB, uColorA, pulse);
  col = mix(col, uColorErr, uError);
  gl_FragColor = vec4(col, a);
}
`;

const RING_VERT = /* glsl */ `
${COMMON_UNIFORMS_GLSL}
attribute float aAngle;
varying float vAngle;
void main(){
  vAngle = aAngle;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}
`;

const RING_FRAG = /* glsl */ `
${COMMON_UNIFORMS_GLSL}
uniform float uRingPhase;
uniform float uRingAlpha;
uniform float uDash;
varying float vAngle;
void main(){
  float dash = step(0.5, fract(vAngle * uDash / 6.2831853));
  float head = pow(0.5 + 0.5 * cos(vAngle - uRingPhase), 18.0);
  float a = uRingAlpha * (0.18 + 0.35 * dash) + head * 0.9 * uGlow;
  vec3 col = mix(uColorB, uColorA, head);
  col = mix(col, uColorErr, uError);
  gl_FragColor = vec4(col, a);
}
`;

const WAVE_FRAG = /* glsl */ `
${COMMON_UNIFORMS_GLSL}
uniform float uOpacity;
varying vec2 vUv;
void main(){
  float d = abs(vUv.y - 0.5) * 2.0;
  float a = (1.0 - d) * uOpacity;
  vec3 col = mix(uColorA, uColorErr, uError);
  gl_FragColor = vec4(col, a);
}
`;

const WAVE_VERT = /* glsl */ `
varying vec2 vUv;
void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }
`;

// --- helpers ------------------------------------------------------------------

function fibonacciSphere(count: number): Float32Array {
  const out = new Float32Array(count * 3);
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < count; i++) {
    const y = 1 - (i / (count - 1)) * 2;
    const r = Math.sqrt(1 - y * y);
    const theta = golden * i;
    out[i * 3] = Math.cos(theta) * r;
    out[i * 3 + 1] = y;
    out[i * 3 + 2] = Math.sin(theta) * r;
  }
  return out;
}

/** Seeded PRNG so the network looks the same on every launch. */
function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Connect each node to its nearest neighbours (deduplicated). */
export function buildNeuralLinks(nodes: Float32Array, neighbours: number): Uint32Array {
  const count = nodes.length / 3;
  const pairs = new Set<string>();
  const out: number[] = [];
  for (let i = 0; i < count; i++) {
    const best: Array<[number, number]> = [];
    for (let j = 0; j < count; j++) {
      if (i === j) continue;
      const dx = nodes[i * 3] - nodes[j * 3];
      const dy = nodes[i * 3 + 1] - nodes[j * 3 + 1];
      const dz = nodes[i * 3 + 2] - nodes[j * 3 + 2];
      const d = dx * dx + dy * dy + dz * dz;
      if (best.length < neighbours) {
        best.push([d, j]);
        best.sort((a, b) => a[0] - b[0]);
      } else if (d < best[best.length - 1][0]) {
        best[best.length - 1] = [d, j];
        best.sort((a, b) => a[0] - b[0]);
      }
    }
    for (const [, j] of best) {
      const key = i < j ? `${i}:${j}` : `${j}:${i}`;
      if (pairs.has(key)) continue;
      pairs.add(key);
      out.push(i, j);
    }
  }
  return Uint32Array.from(out);
}

function glowTexture(): THREE.Texture {
  const size = 256;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext('2d')!;
  const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  g.addColorStop(0, 'rgba(255,255,255,1)');
  g.addColorStop(0.12, 'rgba(170,240,255,0.95)');
  g.addColorStop(0.35, 'rgba(0,200,255,0.35)');
  g.addColorStop(0.7, 'rgba(0,110,255,0.08)');
  g.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export function defaultParticleCount(): number {
  if (typeof navigator === 'undefined') return 6000;
  const cores = navigator.hardwareConcurrency || 4;
  const mem = (navigator as { deviceMemory?: number }).deviceMemory ?? 8;
  if (cores <= 4 || mem <= 4) return 3500;
  return 6000;
}

export function webglAvailable(): boolean {
  try {
    const canvas = document.createElement('canvas');
    return !!(canvas.getContext('webgl2') || canvas.getContext('webgl'));
  } catch {
    return false;
  }
}

// --- scene --------------------------------------------------------------------

export class NeuralScene {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private root = new THREE.Group();
  private uniforms: Record<string, THREE.IUniform>;
  private rings: Array<{ obj: THREE.Line; mat: THREE.ShaderMaterial; speed: number; tilt: THREE.Euler }> = [];
  private waves: Array<{ mesh: THREE.Mesh; mat: THREE.ShaderMaterial; age: number; life: number; alive: boolean }> = [];
  private coreSprite: THREE.Sprite;
  private ico: THREE.LineSegments;
  private disposables: Array<{ dispose: () => void }> = [];
  private container: HTMLElement;
  private frame = 0;
  private running = false;
  private last = 0;
  private lastRender = 0;
  private time = 0;
  private waveClock = 0;
  private lastLevel = 0;
  private current: StateParams = { ...STATE_PARAMS.standby };
  private target: StateParams = { ...STATE_PARAMS.standby };
  private level = 0;
  private levelTarget = 0;
  private pointer = new THREE.Vector2();
  private maxFps: number;
  private fill: number;
  private ambient: boolean;
  private resizeObserver: ResizeObserver | null = null;
  private onVisibility = () => this.handleVisibility();
  private onPointer = (e: PointerEvent) => {
    const rect = this.container.getBoundingClientRect();
    this.pointer.set(((e.clientX - rect.left) / rect.width) * 2 - 1, ((e.clientY - rect.top) / rect.height) * 2 - 1);
  };

  constructor(container: HTMLElement, options: NeuralSceneOptions = {}) {
    this.container = container;
    this.maxFps = options.maxFps ?? 60;
    this.fill = options.fill ?? 0.55;
    this.ambient = !!options.ambient;
    const particles = options.particles ?? defaultParticleCount();

    const antialias = options.antialias ?? true;
    this.renderer = new THREE.WebGLRenderer({
      antialias,
      alpha: true,
      // The light profile prefers the integrated/low-power path so the model
      // keeps most of the GPU.
      powerPreference: antialias ? 'high-performance' : 'low-power',
    });
    this.renderer.setPixelRatio(options.pixelRatio ?? Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setClearColor(0x000000, 0);
    this.renderer.domElement.style.display = 'block';
    this.renderer.domElement.setAttribute('aria-hidden', 'true');
    container.appendChild(this.renderer.domElement);

    this.camera = new THREE.PerspectiveCamera(40, 1, 0.1, 50);
    this.camera.position.set(0, 0, 4.2);
    this.scene.add(this.root);

    this.uniforms = {
      uTime: { value: 0 },
      uSpeed: { value: this.current.speed },
      uAmp: { value: this.current.amplitude },
      uGlow: { value: this.current.glow },
      uLevel: { value: 0 },
      uError: { value: 0 },
      uFlow: { value: 0 },
      uLinks: { value: this.current.links },
      uPixelRatio: { value: this.renderer.getPixelRatio() },
      uColorA: { value: new THREE.Color('#5ff6ff') },
      uColorB: { value: new THREE.Color('#1e6bff') },
      uColorErr: { value: new THREE.Color('#ffb020') },
    };

    this.buildShell(particles);
    this.buildCoreCloud(Math.round(particles / 8));
    this.buildLinks();
    this.coreSprite = this.buildCoreGlow();
    this.ico = this.buildIcosahedron();
    this.buildRings();
    this.buildWaves();

    this.resize();
    if (typeof ResizeObserver !== 'undefined') {
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(container);
    }
    document.addEventListener('visibilitychange', this.onVisibility);
    window.addEventListener('pointermove', this.onPointer, { passive: true });
  }

  // -- construction -------------------------------------------------------------

  private material(vertexShader: string, fragmentShader: string, extra: Record<string, THREE.IUniform> = {}) {
    const mat = new THREE.ShaderMaterial({
      uniforms: { ...this.uniforms, ...extra },
      vertexShader,
      fragmentShader,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.disposables.push(mat);
    return mat;
  }

  private buildShell(count: number) {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(fibonacciSphere(count), 3));
    const rand = mulberry32(7);
    const seeds = new Float32Array(count);
    for (let i = 0; i < count; i++) seeds[i] = rand();
    geo.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 1));
    this.disposables.push(geo);
    this.root.add(new THREE.Points(geo, this.material(SHELL_VERT, POINT_FRAG)));
  }

  private buildCoreCloud(count: number) {
    const rand = mulberry32(11);
    const pos = new Float32Array(count * 3);
    const seeds = new Float32Array(count);
    for (let i = 0; i < count; i++) {
      const r = 0.32 * Math.cbrt(rand());
      const th = rand() * Math.PI * 2;
      const ph = Math.acos(2 * rand() - 1);
      pos[i * 3] = r * Math.sin(ph) * Math.cos(th);
      pos[i * 3 + 1] = r * Math.cos(ph);
      pos[i * 3 + 2] = r * Math.sin(ph) * Math.sin(th);
      seeds[i] = rand();
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 1));
    this.disposables.push(geo);
    this.root.add(new THREE.Points(geo, this.material(CORE_VERT, POINT_FRAG)));
  }

  private buildLinks() {
    const nodes = fibonacciSphere(420);
    const pairs = buildNeuralLinks(nodes, 3);
    const segs = pairs.length / 2;
    const subdiv = 6; // curved-looking segments that follow the noisy shell
    const pos = new Float32Array(segs * subdiv * 2 * 3);
    const tAttr = new Float32Array(segs * subdiv * 2);
    const seedAttr = new Float32Array(segs * subdiv * 2);
    const rand = mulberry32(23);
    const a = new THREE.Vector3();
    const b = new THREE.Vector3();
    const p = new THREE.Vector3();
    let v = 0;
    for (let s = 0; s < segs; s++) {
      const i = pairs[s * 2];
      const j = pairs[s * 2 + 1];
      a.fromArray(nodes, i * 3);
      b.fromArray(nodes, j * 3);
      const seed = rand();
      for (let k = 0; k < subdiv; k++) {
        for (const step of [k, k + 1]) {
          const t = step / subdiv;
          p.copy(a).lerp(b, t).normalize();
          pos[v * 3] = p.x;
          pos[v * 3 + 1] = p.y;
          pos[v * 3 + 2] = p.z;
          tAttr[v] = t;
          seedAttr[v] = seed;
          v++;
        }
      }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('aT', new THREE.BufferAttribute(tAttr, 1));
    geo.setAttribute('aSeed', new THREE.BufferAttribute(seedAttr, 1));
    this.disposables.push(geo);
    this.root.add(new THREE.LineSegments(geo, this.material(LINK_VERT, LINK_FRAG)));
  }

  private buildCoreGlow(): THREE.Sprite {
    const tex = glowTexture();
    const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, color: 0x9ff4ff });
    this.disposables.push(tex, mat);
    const sprite = new THREE.Sprite(mat);
    sprite.scale.setScalar(1.1);
    this.scene.add(sprite);
    return sprite;
  }

  private buildIcosahedron(): THREE.LineSegments {
    const geo = new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(0.42, 1));
    const mat = new THREE.LineBasicMaterial({ color: 0x47d7ff, transparent: true, opacity: 0.22, blending: THREE.AdditiveBlending, depthWrite: false });
    this.disposables.push(geo, mat);
    const ico = new THREE.LineSegments(geo, mat);
    this.root.add(ico);
    return ico;
  }

  private buildRings() {
    const specs = [
      { radius: 1.32, dash: 64, tilt: new THREE.Euler(1.32, 0.1, 0), speed: 0.9, alpha: 0.55 },
      { radius: 1.52, dash: 24, tilt: new THREE.Euler(1.05, -0.55, 0.25), speed: -0.6, alpha: 0.4 },
      { radius: 1.78, dash: 120, tilt: new THREE.Euler(1.75, 0.6, -0.15), speed: 0.35, alpha: 0.3 },
    ];
    for (const spec of specs) {
      const segments = 360;
      const pos = new Float32Array((segments + 1) * 3);
      const ang = new Float32Array(segments + 1);
      for (let i = 0; i <= segments; i++) {
        const t = (i / segments) * Math.PI * 2;
        pos[i * 3] = Math.cos(t) * spec.radius;
        pos[i * 3 + 1] = Math.sin(t) * spec.radius;
        pos[i * 3 + 2] = 0;
        ang[i] = t;
      }
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
      geo.setAttribute('aAngle', new THREE.BufferAttribute(ang, 1));
      const mat = this.material(RING_VERT, RING_FRAG, {
        uRingPhase: { value: 0 },
        uRingAlpha: { value: spec.alpha },
        uDash: { value: spec.dash },
      });
      this.disposables.push(geo);
      const line = new THREE.Line(geo, mat);
      line.rotation.copy(spec.tilt);
      this.scene.add(line);
      this.rings.push({ obj: line, mat, speed: spec.speed, tilt: spec.tilt });
    }
  }

  private buildWaves() {
    for (let i = 0; i < 5; i++) {
      const geo = new THREE.RingGeometry(0.985, 1.0, 128, 1);
      const mat = new THREE.ShaderMaterial({
        uniforms: { ...this.uniforms, uOpacity: { value: 0 } },
        vertexShader: WAVE_VERT,
        fragmentShader: WAVE_FRAG,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      });
      this.disposables.push(geo, mat);
      const mesh = new THREE.Mesh(geo, mat);
      mesh.visible = false;
      this.scene.add(mesh);
      this.waves.push({ mesh, mat, age: 0, life: 1.6, alive: false });
    }
  }

  private spawnWave(strength = 1) {
    const wave = this.waves.find((w) => !w.alive);
    if (!wave) return;
    wave.alive = true;
    wave.age = 0;
    wave.life = 1.4 + 0.6 * strength;
    wave.mesh.visible = true;
  }

  // -- public API -------------------------------------------------------------

  setState(state: VisualState) {
    this.target = { ...STATE_PARAMS[state] };
    if (this.ambient) {
      this.target.speed *= 0.6;
      this.target.ringSpeed *= 0.6;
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
    for (const d of this.disposables) d.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }

  // -- loop ---------------------------------------------------------------------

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
    // Fit the outer ring (r≈1.8) so the sphere itself fills ~`fill` of the shorter side.
    const sphereFraction = this.fill;
    const vFov = (this.camera.fov * Math.PI) / 180;
    const shorter = Math.min(1, w / h);
    const distance = 1 / (Math.tan(vFov / 2) * sphereFraction * shorter);
    this.camera.position.z = Math.max(3.2, distance);
    this.camera.updateProjectionMatrix();
    this.uniforms.uPixelRatio.value = this.renderer.getPixelRatio();
    this.renderer.render(this.scene, this.camera);
  }

  private tick = (now: number) => {
    if (!this.running || document.hidden) return;
    this.frame = requestAnimationFrame(this.tick);
    const minDelta = 1000 / this.maxFps;
    if (now - this.lastRender < minDelta - 1) return;
    const dt = Math.min(0.1, (now - this.last) / 1000);
    this.last = now;
    this.lastRender = now;
    this.update(dt);
    this.renderer.render(this.scene, this.camera);
  };

  private update(dt: number) {
    const ease = 1 - Math.exp(-dt * 2.6);
    const c = this.current;
    const t = this.target;
    (Object.keys(c) as Array<keyof StateParams>).forEach((k) => {
      c[k] += (t[k] - c[k]) * ease;
    });
    this.level += (this.levelTarget - this.level) * (1 - Math.exp(-dt * 14));

    this.time += dt * (0.6 + c.speed);
    const u = this.uniforms;
    u.uTime.value = this.time;
    u.uSpeed.value = c.speed;
    u.uAmp.value = c.amplitude;
    u.uGlow.value = c.glow;
    u.uLinks.value = c.links;
    u.uError.value = c.error;
    u.uFlow.value = c.flow;
    u.uLevel.value = this.level;

    // organic breathing + voice level
    const breath = 0.5 + 0.5 * Math.sin(this.time * 1.3);
    this.root.rotation.y += dt * (0.06 + c.speed * 0.12);
    this.root.rotation.x += (this.pointer.y * 0.12 - this.root.rotation.x) * 0.02;
    this.root.rotation.z += (-this.pointer.x * 0.08 - this.root.rotation.z) * 0.02;
    const coreScale = 0.95 + 0.12 * breath * c.glow + this.level * 0.55;
    this.coreSprite.scale.setScalar(coreScale);
    (this.coreSprite.material as THREE.SpriteMaterial).opacity = 0.55 + 0.45 * c.glow;
    (this.coreSprite.material as THREE.SpriteMaterial).color.setRGB(
      0.62 + 0.38 * c.error,
      0.95 - 0.25 * c.error,
      1.0 - 0.75 * c.error,
    );
    this.ico.rotation.x -= dt * (0.2 + c.speed * 0.5);
    this.ico.rotation.y += dt * (0.25 + c.speed * 0.6);

    for (const ring of this.rings) {
      const phase = ring.mat.uniforms.uRingPhase;
      phase.value = (phase.value + dt * ring.speed * (0.6 + c.ringSpeed * 3)) % (Math.PI * 2);
      ring.obj.rotation.z += dt * ring.speed * c.ringSpeed * 0.4;
    }

    // energy waves: steady while listening/searching, on voice peaks while speaking
    this.waveClock += dt * c.waveRate;
    if (this.waveClock >= 1) {
      this.waveClock = 0;
      this.spawnWave(0.6);
    }
    if (this.level - this.lastLevel > 0.22 && this.level > 0.35) this.spawnWave(this.level);
    this.lastLevel = this.level;
    for (const wave of this.waves) {
      if (!wave.alive) continue;
      wave.age += dt;
      const k = wave.age / wave.life;
      if (k >= 1) {
        wave.alive = false;
        wave.mesh.visible = false;
        continue;
      }
      wave.mesh.scale.setScalar(1.02 + k * 1.1);
      wave.mat.uniforms.uOpacity.value = (1 - k) * (1 - k) * 0.55;
    }
  }
}
