import { isTauri } from './api';

/**
 * JARVIS rest mode ("descanso"): a full-screen, minimal view of the core
 * shown after the Mac has been idle for a while. It never holds a power
 * assertion, so display sleep and screen lock keep working as configured in
 * macOS.
 */

export interface RestSettings {
  enabled: boolean;
  minutes: number;
}

const KEY = 'jarvis-rest-mode';
export const DEFAULT_REST: RestSettings = { enabled: true, minutes: 10 };

export function loadRestSettings(): RestSettings {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return { ...DEFAULT_REST };
    const parsed = JSON.parse(raw);
    const minutes = Number(parsed.minutes);
    return {
      enabled: parsed.enabled !== false,
      minutes: Number.isFinite(minutes) && minutes >= 1 && minutes <= 240 ? Math.round(minutes) : DEFAULT_REST.minutes,
    };
  } catch {
    return { ...DEFAULT_REST };
  }
}

export function saveRestSettings(settings: RestSettings): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(settings));
  } catch {
    // settings then last for this session only
  }
}

async function invoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke: tauriInvoke } = await import('@tauri-apps/api/core');
  return tauriInvoke<T>(cmd, args);
}

// Browser fallback: time since the last input event on this page.
let lastInput = Date.now();
if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  const bump = () => {
    lastInput = Date.now();
  };
  for (const ev of ['pointermove', 'pointerdown', 'keydown', 'wheel', 'touchstart']) {
    window.addEventListener(ev, bump, { passive: true });
  }
}

/** Seconds since the user last touched the keyboard, mouse or trackpad. */
export async function systemIdleSeconds(): Promise<number> {
  if (isTauri()) {
    try {
      return await invoke<number>('system_idle_seconds');
    } catch {
      // fall through to the page-level estimate
    }
  }
  return (Date.now() - lastInput) / 1000;
}

/** Show the window full screen (desktop app) or request full screen (browser). */
export async function enterRestWindow(): Promise<void> {
  if (isTauri()) {
    try {
      await invoke('set_rest_mode', { enabled: true });
      return;
    } catch {
      // older desktop build without the command
    }
  }
  try {
    if (!document.fullscreenElement) await document.documentElement.requestFullscreen();
  } catch {
    // full screen needs a user gesture in browsers; the view still works windowed
  }
}

export async function exitRestWindow(): Promise<void> {
  if (isTauri()) {
    try {
      await invoke('set_rest_mode', { enabled: false });
      return;
    } catch {
      // fall through
    }
  }
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
  } catch {
    // ignore
  }
}

/** Whether rest mode should start now. Pure, for tests. */
export function shouldEnterRest(
  settings: RestSettings,
  idleSeconds: number,
  onRestRoute: boolean,
  assistantBusy: boolean,
): boolean {
  return settings.enabled && !onRestRoute && !assistantBusy && idleSeconds >= settings.minutes * 60;
}
