import * as THREE from 'three';
import type { VisualState } from '../../lib/jarvis-presence';

/**
 * The JARVIS core: a sphere of white dust. Most particles drift slowly over
 * a thick shell; others follow a few tilted bands that sweep around it,
 * like the user's reference image.
 *
 * Every particle is an orbit (axis, start vector, radius, angular speed)
 * uploaded once; the vertex shader turns it with Rodrigues' formula, so the
 * CPU only updates a handful of uniforms per frame.
 */

export interface CoreOptions {
  maxFps?: number;
  /** Fraction of the shorter viewport side the sphere fills (default 0.62). */
  fill?: number;
  ambient?: boolean;
  pixelRatio?: number;
  antialias?: boolean;
  /** Number of particles (default 16000). */
  particles?: number;
}

export interface CoreParams {
  speed: number;
  glow: number;
  error: number;
}

export const CORE_STATE_PARAMS: Record<VisualState, CoreParams> = {
  standby: { speed: 0.35, glow: 0.7, error: 0 },
  listening: { speed: 0.6, glow: 1.0, error: 0 },
  thinking: { speed: 1.3, glow: 0.9, error: 0 },
  searching: { speed: 1.8, glow: 0.95, error: 0 },
  speaking: { speed: 0.8, glow: 1.0, error: 0 },
  error: { speed: 0.3, glow: 0.6, error: 1 },
};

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

export interface CoreGeometry {
  axes: Float32Array;
  starts: Float32Array;
  /** radius, angular speed, seed per particle */
  params: Float32Array;
  count: number;
}

/** Orbits for the particles. Pure and deterministic, for tests. */
export function buildCoreGeometry(count = 16000, seed = 11): CoreGeometry {
  const rand = mulberry32(seed);
  const axes = new Float32Array(count * 3);
  const starts = new Float32Array(count * 3);
  const params = new Float32Array(count * 3);
  const unit = () => {
    const u = rand() * 2 - 1;
    const t = rand() * Math.PI * 2;
    const r = Math.sqrt(1 - u * u);
    return new THREE.Vector3(r * Math.cos(t), u, r * Math.sin(t));
  };
  // A few tilted bands carry the bright sweeping arcs.
  const bands = [
    new THREE.Vector3(0.25, 1, 0.1),
    new THREE.Vector3(-0.6, 0.7, 0.3),
    new THREE.Vector3(0.8, 0.35, -0.4),
    new THREE.Vector3(0.1, -0.3, 1),
  ].map((v) => v.normalize());

  for (let i = 0; i < count; i++) {
    const inBand = rand() < 0.5;
    let axis: THREE.Vector3;
    let start: THREE.Vector3;
    let radius: number;
    let speed: number;
    if (inBand) {
      const band = bands[Math.floor(rand() * bands.length)];
      axis = band
        .clone()
        .add(new THREE.Vector3(rand() - 0.5, rand() - 0.5, rand() - 0.5).multiplyScalar(0.12))
        .normalize();
      // Start on the band's circle, spread a little across it.
      start = unit().cross(axis).normalize();
      start.addScaledVector(axis, (rand() - 0.5) * 0.07).normalize();
      radius = 0.9 + (rand() - 0.5) * 0.06;
      speed = (0.35 + rand() * 0.35) * (rand() < 0.5 ? 1 : -1);
    } else {
      axis = unit();
      start = unit().cross(axis).normalize();
      // Denser towards the shell, sparse inside, like the reference.
      radius = 1 - Math.pow(rand(), 2.2) * 0.55;
      speed = (0.05 + rand() * 0.12) * (rand() < 0.5 ? 1 : -1);
    }
    axes.set([axis.x, axis.y, axis.z], i * 3);
    starts.set([start.x, start.y, start.z], i * 3);
    params.set([radius, speed, rand()], i * 3);
  }
  return { axes, starts, params, count };
}

const VERTEX = /* glsl */ `
attribute vec3 aAxis;
attribute vec3 aStart;
attribute vec3 aParams; // radius, angular speed, seed
uniform float uTime;
uniform float uScale;
uniform float uLevel;
uniform float uPixelRatio;
uniform float uPointSize;
varying float vAlpha;
void main(){
  float a = uTime * aParams.y;
  vec3 v = aStart;
  vec3 k = aAxis;
  // Rodrigues rotation of the start vector around the orbit axis.
  vec3 p = v * cos(a) + cross(k, v) * sin(a) + k * dot(k, v) * (1.0 - cos(a));
  float wobble = 1.0 + 0.025 * sin(uTime * 0.9 + aParams.z * 40.0);
  float r = aParams.x * wobble * uScale * (1.0 + uLevel * (0.06 + 0.1 * aParams.z));
  vec4 mv = modelViewMatrix * vec4(p * r, 1.0);
  gl_Position = projectionMatrix * mv;
  float depth = clamp(0.55 - p.z * 0.45, 0.2, 1.0);
  vAlpha = depth * (0.55 + 0.45 * fract(aParams.z * 7.0));
  gl_PointSize = uPointSize * uPixelRatio * (0.7 + 0.6 * fract(aParams.z * 13.0)) * (3.2 / -mv.z);
}
`;

const FRAGMENT = /* glsl */ `
uniform float uGlow;
uniform float uError;
varying float vAlpha;
void main(){
  vec2 c = gl_PointCoord - 0.5;
  float d = dot(c, c);
  if (d > 0.25) discard;
  float soft = 1.0 - smoothstep(0.05, 0.25, d);
  vec3 col = mix(vec3(0.93, 0.95, 1.0), vec3(1.0, 0.62, 0.3), uError);
  gl_FragColor = vec4(col * soft * vAlpha * uGlow * 1.7, 1.0);
}
`;

export function webglAvailable(): boolean {
  try {
    const canvas = document.createElement('canvas');
    return !!(canvas.getContext('webgl2') || canvas.getContext('webgl'));
  } catch {
    return false;
  }
}

export class ParticleCore {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(38, 1, 0.1, 20);
  private root = new THREE.Group();
  private uniforms: Record<string, THREE.IUniform>;
  private disposables: Array<{ dispose(): void }> = [];
  private current: CoreParams = { ...CORE_STATE_PARAMS.standby };
  private target: CoreParams = { ...CORE_STATE_PARAMS.standby };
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

  constructor(private container: HTMLElement, options: CoreOptions = {}) {
    this.maxFps = options.maxFps ?? 30;
    this.fill = options.fill ?? 0.62;
    this.ambient = !!options.ambient;

    this.renderer = new THREE.WebGLRenderer({
      antialias: false,
      // Opaque canvas: cheaper for macOS to composite every frame.
      alpha: false,
      powerPreference: 'low-power',
    });
    const pixelRatio = options.pixelRatio ?? 1;
    this.renderer.setPixelRatio(pixelRatio);
    this.renderer.setClearColor(0x000000, 1);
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
      uError: { value: 0 },
      uPixelRatio: { value: pixelRatio },
      uPointSize: { value: 2.6 },
    };

    const data = buildCoreGeometry(options.particles);
    const geo = new THREE.BufferGeometry();
    // `position` is required by three.js; the shader places the points.
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(data.count * 3), 3));
    geo.setAttribute('aAxis', new THREE.BufferAttribute(data.axes, 3));
    geo.setAttribute('aStart', new THREE.BufferAttribute(data.starts, 3));
    geo.setAttribute('aParams', new THREE.BufferAttribute(data.params, 3));
    geo.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 2);
    const mat = new THREE.ShaderMaterial({
      uniforms: this.uniforms,
      vertexShader: VERTEX,
      fragmentShader: FRAGMENT,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.root.add(new THREE.Points(geo, mat));
    this.disposables.push(geo, mat);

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
    this.target = { ...(CORE_STATE_PARAMS[state] ?? CORE_STATE_PARAMS.standby) };
    if (this.ambient) {
      this.target.speed *= 0.6;
      this.target.glow *= 0.85;
    }
  }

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
    const vFov = (this.camera.fov * Math.PI) / 180;
    const shorter = Math.min(1, w / h);
    this.camera.position.z = Math.max(2.4, 1.05 / (Math.tan(vFov / 2) * this.fill * shorter));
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
    c.error += (t.error - c.error) * ease;
    this.level += (this.levelTarget - this.level) * (1 - Math.exp(-dt * 12));
    this.hover += (this.hoverTarget - this.hover) * (1 - Math.exp(-dt * 6));

    this.time += dt * c.speed;
    const u = this.uniforms;
    u.uTime.value = this.time;
    u.uScale.value = 1 + this.hover * 0.12 + this.level * 0.08;
    u.uLevel.value = this.level;
    u.uGlow.value = c.glow + this.level * 0.3 + this.hover * 0.15;
    u.uError.value = c.error;
    this.root.rotation.y += dt * c.speed * 0.05;
    this.renderer.render(this.scene, this.camera);
  };
}
