import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { NeuralSphere } from '../components/Neural/NeuralSphere';
import { OrbitalConnectors } from '../components/Neural/OrbitalConnectors';
import { startPresence, usePresenceStore, useVisualState } from '../lib/jarvis-presence';
import { enterRestWindow, exitRestWindow } from '../lib/rest-mode';
import { coreLevel, useTtsPresenceSync } from './NeuralCorePage';

/** Full-screen rest mode: the core, its rings and a discreet ONLINE marker. */
export function RestModePage() {
  const navigate = useNavigate();
  const state = useVisualState();
  const connectors = usePresenceStore((s) => s.connectors);
  const remote = usePresenceStore((s) => s.remote);
  const connection = usePresenceStore((s) => s.connection);
  const [now, setNow] = useState(() => new Date());
  const leaving = useRef(false);
  const origin = useRef<{ x: number; y: number } | null>(null);

  useEffect(() => startPresence(), []);
  useTtsPresenceSync();

  useEffect(() => {
    void enterRestWindow();
    const id = setInterval(() => setNow(new Date()), 30_000);
    document.body.style.cursor = 'none';
    return () => {
      clearInterval(id);
      document.body.style.cursor = '';
    };
  }, []);

  useEffect(() => {
    const leave = () => {
      if (leaving.current) return;
      leaving.current = true;
      void exitRestWindow();
      navigate('/', { replace: true });
    };
    const onMove = (e: PointerEvent) => {
      // Ignore tiny jitter; a deliberate move wakes the interface.
      if (!origin.current) {
        origin.current = { x: e.clientX, y: e.clientY };
        return;
      }
      if (Math.hypot(e.clientX - origin.current.x, e.clientY - origin.current.y) > 40) leave();
    };
    window.addEventListener('keydown', leave);
    window.addEventListener('pointerdown', leave);
    window.addEventListener('wheel', leave, { passive: true });
    window.addEventListener('pointermove', onMove, { passive: true });
    return () => {
      window.removeEventListener('keydown', leave);
      window.removeEventListener('pointerdown', leave);
      window.removeEventListener('wheel', leave);
      window.removeEventListener('pointermove', onMove);
    };
  }, [navigate]);

  // Saying "Jarvis" (the voice service starts listening) also brings the interface back.
  useEffect(() => {
    if (remote.state === 'listening' && !leaving.current) {
      leaving.current = true;
      void exitRestWindow();
      navigate('/', { replace: true });
    }
  }, [remote.state, navigate]);

  const online = connection === 'online';

  return (
    <div className="fixed inset-0 z-50 overflow-hidden" style={{ background: '#000000' }} aria-label="Modo descanso do JARVIS">
      <div className="absolute inset-x-0 top-0 bottom-[20vh]">
        <NeuralSphere state={state} levelSource={coreLevel} ambient maxFps={30} fill={0.55} />
        <OrbitalConnectors connectors={connectors} active={remote.active_connectors} recent={remote.recent_connectors} discreet />
      </div>
      <div className="absolute left-0 right-0 bottom-[7vh] flex flex-col items-center pointer-events-none select-none">
        <div
          className="text-[clamp(26px,3.6vw,48px)] font-extralight tracking-[0.6em] pl-[0.6em]"
          style={{ color: '#dffbff', textShadow: '0 0 22px #5ff6ffaa, 0 0 60px #1e6bff66' }}
        >
          J.A.R.V.I.S.
        </div>
        <div className="mt-3 flex items-center gap-2 text-[11px] tracking-[0.4em] pl-[0.4em]" style={{ color: online ? '#5ff6ff' : '#ffb020' }}>
          <span className="w-1.5 h-1.5 rounded-full jarvis-blink" style={{ background: online ? '#27e39a' : '#ffb020' }} />
          {online ? 'ONLINE' : 'RECONECTANDO'}
        </div>
      </div>
      <div className="absolute top-6 right-8 text-[12px] tracking-[0.3em] tabular-nums pointer-events-none" style={{ color: '#4fa9c4' }}>
        {now.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}
      </div>
    </div>
  );
}
