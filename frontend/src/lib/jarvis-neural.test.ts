import { describe, expect, it, vi } from 'vitest';

vi.mock('./api', () => ({
  apiFetch: vi.fn(),
  authHeaders: (h: Record<string, string> = {}) => h,
  getBase: () => '',
  isTauri: () => false,
  synthesizeSpeech: vi.fn(),
  fetchTtsHealth: vi.fn(),
}));

import {
  EMPTY_SNAPSHOT,
  deriveVisualState,
  envelopeLevel,
  parsePresenceEvents,
  type LocalActivity,
  type PresenceSnapshot,
} from './jarvis-presence';
import { deltaText, isSearchTool } from './jarvis-command';
import { DEFAULT_REST, loadRestSettings, saveRestSettings, shouldEnterRest } from './rest-mode';
import { computeLoudnessEnvelope } from './tts';
import { connectorActivity, orbitalPosition } from '../components/Neural/OrbitalConnectors';

const idle: LocalActivity = { streaming: false, searching: false, speaking: false, listening: false, error: null };
const remote = (state: PresenceSnapshot['state']): PresenceSnapshot => ({ ...EMPTY_SNAPSHOT, state });

describe('deriveVisualState', () => {
  it('follows the backend state', () => {
    expect(deriveVisualState(remote('standby'), idle, 'online')).toBe('standby');
    expect(deriveVisualState(remote('searching'), idle, 'online')).toBe('searching');
    expect(deriveVisualState(remote('thinking'), idle, 'online')).toBe('thinking');
  });

  it('lets local playback and streaming override standby', () => {
    expect(deriveVisualState(remote('standby'), { ...idle, speaking: true }, 'online')).toBe('speaking');
    expect(deriveVisualState(remote('standby'), { ...idle, streaming: true }, 'online')).toBe('thinking');
    expect(deriveVisualState(remote('thinking'), { ...idle, searching: true }, 'online')).toBe('searching');
  });

  it('ranks speaking > listening > error > searching > thinking', () => {
    expect(deriveVisualState(remote('error'), { ...idle, speaking: true }, 'online')).toBe('speaking');
    expect(deriveVisualState(remote('listening'), { ...idle, error: 'x' }, 'online')).toBe('listening');
    expect(deriveVisualState(remote('searching'), { ...idle, error: 'x' }, 'online')).toBe('error');
  });

  it('shows an error when the hub is unreachable and nothing else happens', () => {
    expect(deriveVisualState(remote('standby'), idle, 'offline')).toBe('error');
    expect(deriveVisualState(remote('standby'), idle, 'connecting')).toBe('standby');
  });
});

describe('envelopeLevel', () => {
  const speech = { envelope: [0.1, 0.5, 0.9], interval_ms: 100, started_at: 1000 };

  it('reads the loudness at the current playback position', () => {
    expect(envelopeLevel(speech, 1000.05, 0)).toBe(0.1);
    expect(envelopeLevel(speech, 1000.15, 0)).toBe(0.5);
    expect(envelopeLevel(speech, 1000.25, 0)).toBe(0.9);
  });

  it('accounts for clock offset and the edges of the utterance', () => {
    expect(envelopeLevel(speech, 1002.15, 2)).toBe(0.5);
    expect(envelopeLevel(speech, 999, 0)).toBe(0);
    expect(envelopeLevel(speech, 1001, 0)).toBe(0);
    expect(envelopeLevel(null, 1000, 0)).toBe(0);
  });
});

describe('parsePresenceEvents', () => {
  it('extracts presence snapshots and keeps the incomplete tail', () => {
    const snap = JSON.stringify({ ...EMPTY_SNAPSHOT, state: 'thinking', seq: 3 });
    const text = `: keepalive\n\nevent: presence\ndata: ${snap}\n\nevent: presence\ndata: {"seq"`;
    const { snapshots, rest } = parsePresenceEvents(text);
    expect(snapshots).toHaveLength(1);
    expect(snapshots[0].state).toBe('thinking');
    expect(rest).toBe('event: presence\ndata: {"seq"');
  });

  it('skips malformed and foreign events', () => {
    const { snapshots } = parsePresenceEvents('event: other\ndata: {}\n\nevent: presence\ndata: not-json\n\n');
    expect(snapshots).toEqual([]);
  });
});

describe('core command helpers', () => {
  it('reads streamed deltas', () => {
    expect(deltaText('{"choices":[{"delta":{"content":"Olá"}}]}')).toEqual({ text: 'Olá', done: false });
    expect(deltaText('{"choices":[{"delta":{},"finish_reason":"stop"}]}')).toEqual({ text: '', done: true });
    expect(deltaText('garbage')).toEqual({ text: '', done: false });
  });

  it('recognises search tools', () => {
    expect(isSearchTool('web_search')).toBe(true);
    expect(isSearchTool('browser_click')).toBe(true);
    expect(isSearchTool('shell_exec')).toBe(false);
  });
});

describe('rest mode', () => {
  it('starts only when enabled, idle long enough and JARVIS is in standby', () => {
    const s = { enabled: true, minutes: 10 };
    expect(shouldEnterRest(s, 601, false, false)).toBe(true);
    expect(shouldEnterRest(s, 599, false, false)).toBe(false);
    expect(shouldEnterRest(s, 601, true, false)).toBe(false);
    expect(shouldEnterRest(s, 601, false, true)).toBe(false);
    expect(shouldEnterRest({ ...s, enabled: false }, 9999, false, false)).toBe(false);
  });

  it('persists and validates its settings', () => {
    const data = new Map<string, string>();
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => data.get(k) ?? null,
      setItem: (k: string, v: string) => void data.set(k, v),
      removeItem: (k: string) => void data.delete(k),
      clear: () => data.clear(),
    });
    expect(loadRestSettings()).toEqual(DEFAULT_REST);
    saveRestSettings({ enabled: false, minutes: 3 });
    expect(loadRestSettings()).toEqual({ enabled: false, minutes: 3 });
    localStorage.setItem('jarvis-rest-mode', JSON.stringify({ enabled: true, minutes: 9999 }));
    expect(loadRestSettings().minutes).toBe(DEFAULT_REST.minutes);
    vi.unstubAllGlobals();
  });
});

describe('voice loudness envelope', () => {
  it('normalises RMS windows to the loudest one', () => {
    const samples = new Float32Array([0, 0, 0, 0, 0.5, -0.5, 0.5, -0.5, 0.25, -0.25, 0.25, -0.25]);
    const env = computeLoudnessEnvelope(samples, 80, 0.05); // 4 samples per window
    expect(Array.from(env)).toEqual([0, 1, 0.5]);
  });
});

describe('orbital layout', () => {
  it('places the first connector at the top and spreads them evenly', () => {
    const top = orbitalPosition(0, 8, 100, 50);
    expect(top.x).toBeCloseTo(0);
    expect(top.y).toBeCloseTo(-50);
    const right = orbitalPosition(2, 8, 100, 50);
    expect(right.x).toBeCloseTo(100);
    expect(right.y).toBeCloseTo(0);
  });

  it('classifies connector activity', () => {
    expect(connectorActivity('web_search', ['web_search'], [])).toBe('active');
    expect(connectorActivity('memory', [], ['memory'])).toBe('recent');
    expect(connectorActivity('files', [], [])).toBe('idle');
  });
});

describe('particle core', () => {
  it('defines parameters for every visual state, faster when thinking than in standby', async () => {
    const { CORE_STATE_PARAMS } = await import('../components/Neural/particle-core');
    expect(Object.keys(CORE_STATE_PARAMS).sort()).toEqual(['error', 'listening', 'searching', 'speaking', 'standby', 'thinking']);
    expect(CORE_STATE_PARAMS.thinking.speed).toBeGreaterThan(CORE_STATE_PARAMS.standby.speed);
    expect(CORE_STATE_PARAMS.error.error).toBe(1);
  });

  it('builds deterministic orbits on a shell, light enough for a laptop', async () => {
    const { buildCoreGeometry } = await import('../components/Neural/particle-core');
    const a = buildCoreGeometry(2000);
    const b = buildCoreGeometry(2000);
    expect(a.params).toEqual(b.params);
    for (let i = 0; i < a.count; i++) {
      const r = a.params[i * 3];
      expect(r).toBeGreaterThan(0.4);
      expect(r).toBeLessThanOrEqual(1.0);
    }
    expect(buildCoreGeometry().count).toBeLessThanOrEqual(20000);
  });
});

describe('light mode', () => {
  it('slows the core while the model works and in the background', async () => {
    const { sceneFps, sceneQuality } = await import('./jarvis-performance');
    expect(sceneFps({ lightMode: true, state: 'standby', focused: true })).toBe(20);
    expect(sceneFps({ lightMode: true, state: 'speaking', focused: true })).toBe(30);
    expect(sceneFps({ lightMode: true, state: 'thinking', focused: true })).toBe(15);
    expect(sceneFps({ lightMode: true, state: 'speaking', focused: false })).toBe(8);
    expect(sceneFps({ lightMode: false, state: 'thinking', focused: true })).toBe(60);
    expect(sceneQuality(true, 2)).toEqual({ particles: 2200, pixelRatio: 1, antialias: false });
    expect(sceneQuality(false, 2).pixelRatio).toBe(2);
  });
});
