import { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router';
import { NeuralSphere } from '../components/Neural/NeuralSphere';
import { startPresence, usePresenceStore, useVisualState } from '../lib/jarvis-presence';
import { enterRestWindow, exitRestWindow } from '../lib/rest-mode';
import { CoreClock, coreLevel, useNow, useTtsPresenceSync, useWeather } from './NeuralCorePage';

/** Full-screen rest mode: the same clean screen as the core page (sphere,
 * time, date and temperature), without controls and the cursor hidden. */
export function RestModePage() {
  const navigate = useNavigate();
  const state = useVisualState();
  const remote = usePresenceStore((s) => s.remote);
  const now = useNow();
  const weather = useWeather();
  const leaving = useRef(false);
  const origin = useRef<{ x: number; y: number } | null>(null);

  useEffect(() => startPresence(), []);
  useTtsPresenceSync();

  useEffect(() => {
    void enterRestWindow();
    document.body.style.cursor = 'none';
    return () => {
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

  return (
    <div className="fixed inset-0 z-50 overflow-hidden" style={{ background: '#000000' }} aria-label="Modo descanso do JARVIS">
      <div className="absolute inset-x-0 top-0 bottom-[24%]">
        <NeuralSphere state={state} levelSource={coreLevel} ambient maxFps={20} fill={0.82} />
      </div>
      <CoreClock now={now} weather={weather} />
    </div>
  );
}
