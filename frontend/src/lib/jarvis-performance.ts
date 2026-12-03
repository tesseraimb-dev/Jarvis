import { create } from 'zustand';
import type { VisualState } from './jarvis-presence';

/**
 * Light mode ("modo leve") for the JARVIS core. On a laptop the model runs
 * on the same GPU that draws the sphere, so a full-quality 60 fps retina
 * render slows every reply. Light mode draws fewer particles at a lower
 * resolution and frame rate, and drops further while the model is working
 * or the window is in the background. It is on by default.
 */

const KEY = 'jarvis-light-mode';

function readLightMode(): boolean {
  try {
    return localStorage.getItem(KEY) !== 'off';
  } catch {
    return true;
  }
}

interface PerformanceState {
  lightMode: boolean;
  setLightMode: (on: boolean) => void;
}

export const usePerformanceStore = create<PerformanceState>((set) => ({
  lightMode: readLightMode(),
  setLightMode: (on) => {
    try {
      localStorage.setItem(KEY, on ? 'on' : 'off');
    } catch {
      // kept for this session only
    }
    set({ lightMode: on });
  },
}));

export interface SceneQuality {
  particles: number;
  pixelRatio: number;
  antialias: boolean;
}

export function sceneQuality(lightMode: boolean, devicePixelRatio = 1): SceneQuality {
  if (lightMode) return { particles: 2200, pixelRatio: 1, antialias: false };
  return { particles: 6000, pixelRatio: Math.min(devicePixelRatio || 1, 2), antialias: true };
}

/** Frame-rate cap for the core. Pure, for tests. */
export function sceneFps(opts: {
  lightMode: boolean;
  state: VisualState;
  focused: boolean;
  ambient?: boolean;
}): number {
  const { lightMode, state, focused, ambient } = opts;
  if (!focused) return lightMode ? 8 : 20;
  if (ambient) return lightMode ? 20 : 30;
  if (!lightMode) return 60;
  // Leave the GPU to the model while it is generating.
  if (state === 'thinking' || state === 'searching') return 15;
  // Voice reacts to loudness: keep it smooth while listening or speaking.
  if (state === 'listening' || state === 'speaking') return 30;
  // The slow standby rotation looks the same at 20 fps.
  return 20;
}
