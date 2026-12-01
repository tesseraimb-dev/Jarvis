import { useEffect, useRef, useState } from 'react';
import type { VisualState } from '../../lib/jarvis-presence';
import { NeuralScene, webglAvailable } from './neural-scene';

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
  const sceneRef = useRef<NeuralScene | null>(null);
  const levelRef = useRef(levelSource);
  const [supported] = useState(() => (typeof document === 'undefined' ? false : webglAvailable()));

  levelRef.current = levelSource;

  useEffect(() => {
    const host = hostRef.current;
    if (!host || !supported) return;
    let scene: NeuralScene;
    try {
      scene = new NeuralScene(host, { ambient, maxFps, fill });
    } catch {
      return;
    }
    sceneRef.current = scene;
    scene.start();
    let raf = 0;
    const pump = () => {
      raf = requestAnimationFrame(pump);
      const read = levelRef.current;
      scene.setLevel(read ? read() : 0);
    };
    raf = requestAnimationFrame(pump);
    return () => {
      cancelAnimationFrame(raf);
      scene.dispose();
      sceneRef.current = null;
    };
    // The scene is built once; state and FPS are pushed below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [supported, ambient, fill]);

  useEffect(() => {
    sceneRef.current?.setState(state);
  }, [state]);

  useEffect(() => {
    if (maxFps) sceneRef.current?.setMaxFps(maxFps);
  }, [maxFps]);

  return (
    <div ref={hostRef} className={className} style={{ position: 'absolute', inset: 0 }}>
      {!supported && <FallbackCore state={state} />}
    </div>
  );
}

/** CSS-only core for machines without WebGL. */
function FallbackCore({ state }: { state: VisualState }) {
  const color = state === 'error' ? '#ffb020' : '#5ff6ff';
  return (
    <div className="absolute inset-0 flex items-center justify-center" aria-hidden="true">
      <div
        className="rounded-full animate-pulse"
        style={{
          width: '38vmin',
          height: '38vmin',
          background: `radial-gradient(circle, ${color}cc 0%, #1e6bff55 35%, transparent 70%)`,
          boxShadow: `0 0 80px ${color}66`,
        }}
      />
    </div>
  );
}
