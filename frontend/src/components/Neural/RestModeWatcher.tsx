import { useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { deriveVisualState, usePresenceStore } from '../../lib/jarvis-presence';
import { loadRestSettings, shouldEnterRest, systemIdleSeconds } from '../../lib/rest-mode';

const CHECK_EVERY_MS = 15_000;

/** Enters rest mode after the configured idle time, while JARVIS is in standby. */
export function RestModeWatcher() {
  const navigate = useNavigate();
  const location = useLocation();
  const onRest = location.pathname === '/descanso';

  useEffect(() => {
    if (onRest) return;
    let cancelled = false;
    const check = async () => {
      const settings = loadRestSettings();
      if (!settings.enabled) return;
      const idle = await systemIdleSeconds();
      const { remote, local, connection } = usePresenceStore.getState();
      const busy = deriveVisualState(remote, local, connection) !== 'standby' && connection !== 'offline';
      if (!cancelled && shouldEnterRest(settings, idle, false, busy)) navigate('/descanso');
    };
    const id = setInterval(() => void check(), CHECK_EVERY_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [navigate, onRest]);

  return null;
}
