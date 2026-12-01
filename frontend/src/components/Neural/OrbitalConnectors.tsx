import { useEffect, useRef, useState } from 'react';
import { Brain, Cpu, FolderOpen, Globe, Mic, Plug, Terminal, Workflow, type LucideIcon } from 'lucide-react';
import type { JarvisConnector } from '../../lib/jarvis-presence';

const ICONS: Record<string, LucideIcon> = {
  globe: Globe,
  brain: Brain,
  folder: FolderOpen,
  cpu: Cpu,
  mic: Mic,
  workflow: Workflow,
  terminal: Terminal,
  plug: Plug,
};

export type ConnectorActivity = 'active' | 'recent' | 'idle';

export function connectorActivity(id: string, active: string[], recent: string[]): ConnectorActivity {
  if (active.includes(id)) return 'active';
  if (recent.includes(id)) return 'recent';
  return 'idle';
}

/** Position of connector `index` of `count` on an ellipse, starting at the top. */
export function orbitalPosition(index: number, count: number, rx: number, ry: number): { x: number; y: number } {
  const angle = -Math.PI / 2 + (index / Math.max(1, count)) * Math.PI * 2;
  return { x: Math.cos(angle) * rx, y: Math.sin(angle) * ry };
}

interface OrbitalConnectorsProps {
  connectors: JarvisConnector[];
  active: string[];
  recent: string[];
  /** Muted look for rest mode. */
  discreet?: boolean;
  error?: boolean;
}

export function OrbitalConnectors({ connectors, active, recent, discreet, error }: OrbitalConnectorsProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    update();
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const cx = size.w / 2;
  const cy = size.h / 2;
  const base = Math.min(size.w, size.h);
  const rx = Math.min(size.w / 2 - 90, base * 0.46);
  const ry = Math.min(size.h / 2 - 50, base * 0.4);
  const accent = error ? '#ffb020' : '#5ff6ff';

  return (
    <div ref={ref} className="absolute inset-0 pointer-events-none select-none" aria-label="Conectores do JARVIS">
      {size.w > 0 && (
        <svg className="absolute inset-0" width={size.w} height={size.h} aria-hidden="true">
          <defs>
            <radialGradient id="jarvis-link-fade" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor={accent} stopOpacity="0" />
              <stop offset="100%" stopColor={accent} stopOpacity="0.9" />
            </radialGradient>
          </defs>
          {connectors.map((c, i) => {
            const p = orbitalPosition(i, connectors.length, rx, ry);
            const state = connectorActivity(c.id, active, recent);
            const opacity = !c.available ? 0.06 : state === 'active' ? 0.85 : state === 'recent' ? 0.45 : discreet ? 0.1 : 0.16;
            // stop the line short of the sphere so it reads as a beam into the core
            const k = 0.42;
            return (
              <line
                key={c.id}
                x1={cx + p.x * k}
                y1={cy + p.y * k}
                x2={cx + p.x * 0.86}
                y2={cy + p.y * 0.86}
                stroke={accent}
                strokeOpacity={opacity}
                strokeWidth={state === 'active' ? 1.6 : 1}
                strokeDasharray={state === 'active' ? '6 6' : '2 7'}
                className={state === 'active' ? 'jarvis-link-flow' : undefined}
              />
            );
          })}
        </svg>
      )}
      {size.w > 0 &&
        connectors.map((c, i) => {
          const p = orbitalPosition(i, connectors.length, rx, ry);
          const state = connectorActivity(c.id, active, recent);
          const Icon = ICONS[c.icon] ?? Plug;
          const lit = c.available && state !== 'idle';
          return (
            <div
              key={c.id}
              className={`absolute flex flex-col items-center gap-1.5 transition-all duration-500 ${state === 'active' ? 'jarvis-node-active' : ''}`}
              style={{
                left: cx + p.x,
                top: cy + p.y,
                transform: 'translate(-50%, -50%)',
                opacity: !c.available ? 0.32 : discreet ? 0.55 : 1,
              }}
              title={c.detail}
            >
              <div
                className="relative flex items-center justify-center rounded-full"
                style={{
                  width: discreet ? 34 : 46,
                  height: discreet ? 34 : 46,
                  border: `1px solid ${c.available ? `${accent}${lit ? 'ee' : '66'}` : '#3a4a5a'}`,
                  background: lit ? `${accent}22` : 'rgba(4,14,24,0.65)',
                  boxShadow: lit ? `0 0 22px ${accent}88, inset 0 0 12px ${accent}55` : `0 0 10px ${accent}1a`,
                  backdropFilter: 'blur(4px)',
                }}
              >
                <Icon size={discreet ? 15 : 19} color={c.available ? accent : '#5b6b7b'} strokeWidth={1.6} />
                <span
                  className="absolute -top-0.5 -right-0.5 rounded-full"
                  style={{
                    width: 8,
                    height: 8,
                    background: !c.available ? '#4a5560' : state === 'active' ? '#ffffff' : '#27e39a',
                    boxShadow: c.available ? `0 0 8px ${state === 'active' ? '#ffffff' : '#27e39a'}` : 'none',
                  }}
                  aria-hidden="true"
                />
              </div>
              {!discreet && (
                <div className="flex flex-col items-center leading-tight">
                  <span
                    className="text-[10px] font-semibold tracking-[0.22em]"
                    style={{ color: c.available ? '#bdf6ff' : '#5b6b7b', textShadow: lit ? `0 0 10px ${accent}` : 'none' }}
                  >
                    {c.label}
                  </span>
                  <span className="text-[9px] tracking-[0.15em]" style={{ color: c.available ? (state === 'active' ? '#ffffff' : '#4fd8a0') : '#5b6b7b' }}>
                    {!c.available ? 'INDISPONÍVEL' : state === 'active' ? 'EM USO' : 'ONLINE'}
                  </span>
                </div>
              )}
            </div>
          );
        })}
    </div>
  );
}
