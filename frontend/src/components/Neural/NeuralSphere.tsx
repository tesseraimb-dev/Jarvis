import { useEffect, useRef, useState } from 'react';
import type { VisualState } from '../../lib/jarvis-presence';
import { ParticleCore, webglAvailable } from './particle-core';
import { sceneFps, sceneQuality, usePerformanceStore } from '../../lib/jarvis-performance';

/** Whether this window has focus (the sphere slows down in the background). */
function useWindowFocused(): boolean {
  const [focused, setFocused] = useState(() => (typeof document === 'undefined' ? true : document.hasFocus()));
  useEffect(() => {
    const on = () => setFocused(true);
    const off = () => setFocused(false);
    window.addEventListener('focus', on);
    window.addEventListener('blur', off);
    return () => {
      window.removeEventListener('focus', on);
      window.removeEventListener('blur', off);
    };
  }, []);
  return focused;
}

interface NeuralSphereProps {
  state: VisualState;
  /** Called every frame; returns the current voice loudness (0–1). */
  levelSource?: () => number;
  ambient?: boolean;
  maxFps?: number;
  fill?: number;
  className?: string;
}

/** The holographic JARVIS core. Owns one WebGL scene for its lifetime. */
export function NeuralSphere({ state, levelSource, ambient, maxFps, fill, className }: NeuralSphereProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<ParticleCore | null>(null);
  const levelRef = useRef(levelSource);
  const [supported] = useState(() => (typeof document === 'undefined' ? false : webglAvailable()));
  const lightMode = usePerformanceStore((s) => s.lightMode);
  const focused = useWindowFocused();
  const queryFps = typeof window !== 'undefined' ? Number(new URLSearchParams(window.location.search).get('core_fps')) || Infinity : Infinity;
  const fps = Math.min(maxFps ?? Infinity, queryFps, sceneFps({ lightMode, state, focused, ambient }));
  const fpsRef = useRef(fps);
  fpsRef.current = fps;

  levelRef.current = levelSource;

  useEffect(() => {
    const host = hostRef.current;
    if (!host || !supported) return;
    let scene: ParticleCore;
    try {
      const quality = sceneQuality(lightMode, window.devicePixelRatio);
      // ?core_particles=N / ?core_fps=N tune the core for performance checks.
      const query = new URLSearchParams(window.location.search);
      const particles = Number(query.get('core_particles')) || undefined;
      scene = new ParticleCore(host, { ambient, maxFps: fpsRef.current, fill, pixelRatio: quality.pixelRatio, antialias: quality.antialias, particles });
    } catch {
      return;
    }
    sceneRef.current = scene;
    scene.start();
    // Voice loudness is sampled at a modest rate; the scene eases it per frame.
    const timer = window.setInterval(() => {
      const read = levelRef.current;
      scene.setLevel(read ? read() : 0);
    }, 33);
    return () => {
      window.clearInterval(timer);
      scene.dispose();
      sceneRef.current = null;
    };
    // The scene is built once; state and FPS are pushed below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [supported, ambient, fill, lightMode]);

  useEffect(() => {
    sceneRef.current?.setState(state);
  }, [state]);

  useEffect(() => {
    sceneRef.current?.setMaxFps(fps);
  }, [fps]);

  return (
    <div ref={hostRef} className={className} style={{ position: 'absolute', inset: 0 }}>
      {!supported && <FallbackCore state={state} />}
    </div>
  );
}

/** CSS-only core for machines without WebGL. */
function FallbackCore({ state }: { state: VisualState }) {
  const color = state === 'error' ? '#ff9a4d' : '#e8eeff';
  return (
    <div className="absolute inset-0 flex items-center justify-center" aria-hidden="true">
      <div
        className="rounded-full animate-pulse"
        style={{
          width: '38vmin',
          height: '38vmin',
          background: `radial-gradient(circle, ${color}cc 0%, #9aa8c855 35%, transparent 70%)`,
          boxShadow: `0 0 80px ${color}66`,
        }}
      />
    </div>
  );
}
