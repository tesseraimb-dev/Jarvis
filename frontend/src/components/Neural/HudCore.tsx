import { useEffect, useRef } from 'react';
import type { VisualState } from '../../lib/jarvis-presence';
import './hud-core.css';

interface HudCoreProps {
  state: VisualState;
  /** Current voice loudness (0–1), read only while listening or speaking. */
  levelSource?: () => number;
  /** Share of the smaller side of the stage the HUD takes (0–1). */
  fill?: number;
  className?: string;
}

/** How fast the rings turn in each state (1 = resting pace). */
const PACE: Record<VisualState, number> = {
  standby: 1,
  listening: 3,
  thinking: 6,
  searching: 6,
  speaking: 2,
  error: 0.5,
};

const C = 200; // centre of the 400×400 drawing

function polar(r: number, deg: number): [number, number] {
  const a = ((deg - 90) * Math.PI) / 180;
  return [C + r * Math.cos(a), C + r * Math.sin(a)];
}

function arc(r: number, from: number, to: number): string {
  const [x1, y1] = polar(r, from);
  const [x2, y2] = polar(r, to);
  return `M${x1.toFixed(1)} ${y1.toFixed(1)}A${r} ${r} 0 ${to - from > 180 ? 1 : 0} 1 ${x2.toFixed(1)} ${y2.toFixed(1)}`;
}

function ticks(r: number, count: number, len: (i: number) => number) {
  return Array.from({ length: count }, (_, i) => {
    const deg = (360 / count) * i;
    const [x1, y1] = polar(r, deg);
    const [x2, y2] = polar(r - len(i), deg);
    return <line key={i} x1={x1.toFixed(1)} y1={y1.toFixed(1)} x2={x2.toFixed(1)} y2={y2.toFixed(1)} />;
  });
}

/**
 * Holographic HUD core: concentric rings, scale marks, turning arcs and a
 * light at the centre that pulses with the voice.
 *
 * Light by design: every ring is its own layer that only rotates, so the
 * system compositor turns it on the GPU without repainting anything. The
 * page runs no script at rest; the voice level is read at 20 fps only
 * while listening or speaking.
 */
export function HudCore({ state, levelSource, fill = 0.82, className }: HudCoreProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const coreRef = useRef<HTMLDivElement>(null);
  const levelRef = useRef(levelSource);
  levelRef.current = levelSource;

  // Ring speed per state, changed smoothly (no jump in the rotation).
  useEffect(() => {
    const root = rootRef.current;
    if (!root || typeof root.getAnimations !== 'function') return;
    for (const anim of root.getAnimations({ subtree: true })) {
      if ('updatePlaybackRate' in anim) anim.updatePlaybackRate(PACE[state]);
      else (anim as Animation).playbackRate = PACE[state];
    }
  }, [state]);

  // Core pulse from the voice level, only while there is a voice.
  useEffect(() => {
    const core = coreRef.current;
    if (!core) return;
    if (state !== 'speaking' && state !== 'listening') {
      core.style.transform = '';
      core.style.opacity = '';
      return;
    }
    let raf = 0;
    let last = 0;
    let smooth = 0;
    const frame = (ts: number) => {
      raf = requestAnimationFrame(frame);
      if (ts - last < 50) return;
      last = ts;
      const level = Math.max(0, Math.min(1, levelRef.current?.() ?? 0));
      smooth += (level - smooth) * 0.5;
      core.style.transform = `scale(${(1 + smooth * 0.22).toFixed(3)})`;
      core.style.opacity = (0.8 + smooth * 0.2).toFixed(2);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, [state]);

  return (
    <div
      ref={rootRef}
      className={`hud ${className ?? ''}`}
      data-state={state}
      style={{ ['--fill' as string]: fill }}
      aria-hidden="true"
    >
      <div className="hud-box">
        {/* Static scale: outer circle and degree marks. */}
        <svg className="hud-layer" viewBox="0 0 400 400">
          <circle cx={C} cy={C} r={197} className="hud-faint" />
          <g className="hud-tick">{ticks(193, 120, (i) => (i % 10 === 0 ? 12 : i % 5 === 0 ? 7 : 4))}</g>
          <circle cx={C} cy={C} r={112} className="hud-faint" />
          <g className="hud-tick hud-dim">{ticks(108, 48, () => 6)}</g>
        </svg>

        {/* Segmented arcs, slow. */}
        <svg className="hud-layer hud-spin" style={{ ['--t' as string]: '140s' }} viewBox="0 0 400 400">
          <g className="hud-arc">
            <path d={arc(172, 8, 96)} />
            <path d={arc(172, 112, 150)} />
            <path d={arc(172, 170, 262)} />
            <path d={arc(172, 284, 340)} />
          </g>
          <g className="hud-accent">
            <path d={arc(181, 60, 72)} />
            <path d={arc(181, 240, 252)} />
          </g>
        </svg>

        {/* Dotted ring, counter-turning. */}
        <svg className="hud-layer hud-spin hud-rev" style={{ ['--t' as string]: '90s' }} viewBox="0 0 400 400">
          <circle cx={C} cy={C} r={152} className="hud-dots" />
          <g className="hud-arc hud-thin">
            <path d={arc(160, 20, 70)} />
            <path d={arc(160, 200, 250)} />
          </g>
        </svg>

        {/* Inner ring with two markers. */}
        <svg className="hud-layer hud-spin" style={{ ['--t' as string]: '50s' }} viewBox="0 0 400 400">
          <circle cx={C} cy={C} r={130} className="hud-line" />
          <rect x={C - 4} y={C - 136} width={8} height={12} className="hud-mark" />
          <rect x={C - 4} y={C + 124} width={8} height={12} className="hud-mark" />
          <path d={arc(138, 100, 160)} className="hud-arc hud-thin" />
        </svg>

        {/* Light at the centre: a pre-drawn glow that is only scaled. */}
        <div ref={coreRef} className="hud-core">
          <div className="hud-glow" />
          <svg className="hud-layer" viewBox="0 0 400 400">
            <circle cx={C} cy={C} r={84} className="hud-line" />
            <circle cx={C} cy={C} r={62} className="hud-ring" />
            <circle cx={C} cy={C} r={30} className="hud-heart" />
          </svg>
        </div>
      </div>
    </div>
  );
}
