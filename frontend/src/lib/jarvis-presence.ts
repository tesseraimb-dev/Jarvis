import { create } from 'zustand';
import { apiFetch, authHeaders, getBase } from './api';

/**
 * JARVIS presence: the Neural Core's view of what the assistant is doing.
 *
 * The backend hub (`/v1/jarvis`) derives a state from real event-bus activity
 * (agent turns, inference, tool calls) and from the voice service (listening,
 * speaking). This store follows it over SSE and merges in what only this
 * window knows: a reply it is reading aloud, or a request it is streaming.
 */

export type VisualState = 'standby' | 'listening' | 'thinking' | 'searching' | 'speaking' | 'error';

export const VISUAL_STATES: VisualState[] = ['standby', 'listening', 'thinking', 'searching', 'speaking', 'error'];

export const STATE_LABELS: Record<VisualState, string> = {
  standby: 'EM ESPERA',
  listening: 'OUVINDO',
  thinking: 'PROCESSANDO',
  searching: 'PESQUISANDO',
  speaking: 'FALANDO',
  error: 'ATENÇÃO',
};

export interface JarvisConnector {
  id: string;
  label: string;
  icon: string;
  available: boolean;
  detail: string;
  tools: string[];
}

export interface SpeechEnvelope {
  envelope: number[];
  interval_ms: number;
  started_at: number;
}

export interface PresenceSnapshot {
  seq: number;
  state: VisualState;
  active_tools: string[];
  active_connectors: string[];
  recent_connectors: string[];
  error: string | null;
  voice: { online: boolean; state: string | null; info: Record<string, unknown> };
  transcript: string;
  response: string;
  speech: SpeechEnvelope | null;
  /** fish.audio voice agent conversation (absent on older servers). */
  agent?: {
    active: boolean;
    mode: string | null;
    status: string | null;
    error: string | null;
    requests: number;
    first_message: string;
  };
  server_time: number;
}

export interface VoiceConfig {
  listening_enabled: boolean;
  sensitivity: number;
  speak_replies: boolean;
}

export type HubConnection = 'connecting' | 'online' | 'offline';

export interface LocalActivity {
  /** This window is streaming a request (core command bar). */
  streaming: boolean;
  /** This window is searching (a search tool started in its own stream). */
  searching: boolean;
  /** This window is reading a reply aloud. */
  speaking: boolean;
  /** This window is recording the microphone. */
  listening: boolean;
  /** A local error to flash on the core. */
  error: string | null;
}

const IDLE_LOCAL: LocalActivity = {
  streaming: false,
  searching: false,
  speaking: false,
  listening: false,
  error: null,
};

export const EMPTY_SNAPSHOT: PresenceSnapshot = {
  seq: 0,
  state: 'standby',
  active_tools: [],
  active_connectors: [],
  recent_connectors: [],
  error: null,
  voice: { online: false, state: null, info: {} },
  transcript: '',
  response: '',
  speech: null,
  server_time: 0,
};

/** Merge backend and local activity into the state the core shows. */
export function deriveVisualState(
  remote: PresenceSnapshot,
  local: LocalActivity,
  connection: HubConnection,
): VisualState {
  if (local.speaking || remote.state === 'speaking') return 'speaking';
  if (local.listening || remote.state === 'listening') return 'listening';
  if (local.error || remote.state === 'error') return 'error';
  if (local.searching || remote.state === 'searching') return 'searching';
  if (local.streaming || remote.state === 'thinking') return 'thinking';
  if (connection === 'offline') return 'error';
  return 'standby';
}

/** Loudness (0–1) of the voice service's reply at `nowSeconds`, from its envelope. */
export function envelopeLevel(
  speech: SpeechEnvelope | null,
  nowSeconds: number,
  clockOffsetSeconds: number,
): number {
  if (!speech || speech.envelope.length === 0) return 0;
  const elapsedMs = (nowSeconds - clockOffsetSeconds - speech.started_at) * 1000;
  if (elapsedMs < 0) return 0;
  const index = Math.floor(elapsedMs / speech.interval_ms);
  if (index >= speech.envelope.length) return 0;
  return speech.envelope[index] ?? 0;
}

interface PresenceStore {
  remote: PresenceSnapshot;
  connectors: JarvisConnector[];
  voiceConfig: VoiceConfig | null;
  model: string;
  connection: HubConnection;
  local: LocalActivity;
  /** seconds: local clock minus server clock, for envelope sync. */
  clockOffset: number;
  setLocal: (patch: Partial<LocalActivity>) => void;
  applySnapshot: (snapshot: PresenceSnapshot) => void;
  refreshStatus: () => Promise<void>;
  updateVoiceConfig: (patch: Partial<VoiceConfig>) => Promise<void>;
}

export const usePresenceStore = create<PresenceStore>((set) => ({
  remote: EMPTY_SNAPSHOT,
  connectors: [],
  voiceConfig: null,
  model: '',
  connection: 'connecting',
  local: IDLE_LOCAL,
  clockOffset: 0,

  setLocal: (patch) => set((s) => ({ local: { ...s.local, ...patch } })),

  applySnapshot: (snapshot) =>
    set({
      remote: snapshot,
      connection: 'online',
      clockOffset: snapshot.server_time ? Date.now() / 1000 - snapshot.server_time : 0,
    }),

  refreshStatus: async () => {
    try {
      const res = await apiFetch('/v1/jarvis/status');
      if (!res.ok) throw new Error(String(res.status));
      const data = await res.json();
      set({
        connectors: data.connectors ?? [],
        voiceConfig: data.voice_config ?? null,
        model: data.model ?? '',
      });
      if (data.presence) usePresenceStore.getState().applySnapshot(data.presence);
    } catch {
      set({ connection: 'offline' });
    }
  },

  updateVoiceConfig: async (patch) => {
    const res = await apiFetch('/v1/jarvis/voice/config', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    });
    if (res.ok) set({ voiceConfig: await res.json() });
  },
}));

/** The state the core should render right now. */
export function useVisualState(): VisualState {
  return usePresenceStore((s) => deriveVisualState(s.remote, s.local, s.connection));
}

// ---------------------------------------------------------------------------
// Hub connection (one per window, reference counted)
// ---------------------------------------------------------------------------

let users = 0;
let stopCurrent: (() => void) | null = null;

/** Parse SSE text into `presence` snapshots. Exported for tests. */
export function parsePresenceEvents(buffer: string): { snapshots: PresenceSnapshot[]; rest: string } {
  const snapshots: PresenceSnapshot[] = [];
  const blocks = buffer.split('\n\n');
  const rest = blocks.pop() ?? '';
  for (const block of blocks) {
    let event = '';
    const data: string[] = [];
    for (const line of block.split('\n')) {
      if (line.startsWith('event: ')) event = line.slice(7).trim();
      else if (line.startsWith('data: ')) data.push(line.slice(6));
    }
    if (event !== 'presence' || data.length === 0) continue;
    try {
      snapshots.push(JSON.parse(data.join('\n')) as PresenceSnapshot);
    } catch {
      // ignore a malformed block
    }
  }
  return { snapshots, rest };
}

function connect(): () => void {
  let stopped = false;
  let controller: AbortController | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  let attempt = 0;
  const store = usePresenceStore.getState;

  const statusTimer = setInterval(() => {
    void store().refreshStatus();
  }, 30_000);
  void store().refreshStatus();

  const run = async () => {
    if (stopped) return;
    controller = new AbortController();
    try {
      const res = await fetch(`${getBase()}/v1/jarvis/events`, {
        headers: authHeaders({ Accept: 'text/event-stream' }),
        signal: controller.signal,
      });
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
      attempt = 0;
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (!stopped) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parsed = parsePresenceEvents(buffer);
        buffer = parsed.rest;
        for (const snap of parsed.snapshots) store().applySnapshot(snap);
      }
    } catch {
      if (stopped) return;
    }
    if (stopped) return;
    usePresenceStore.setState({ connection: 'offline' });
    attempt += 1;
    const delay = Math.min(15_000, 1000 * 2 ** Math.min(attempt, 4));
    retryTimer = setTimeout(run, delay);
  };
  void run();

  return () => {
    stopped = true;
    clearInterval(statusTimer);
    if (retryTimer) clearTimeout(retryTimer);
    controller?.abort();
  };
}

/** Start following the hub; call the returned function to stop. */
export function startPresence(): () => void {
  users += 1;
  if (users === 1) stopCurrent = connect();
  return () => {
    users -= 1;
    if (users === 0 && stopCurrent) {
      stopCurrent();
      stopCurrent = null;
    }
  };
}
