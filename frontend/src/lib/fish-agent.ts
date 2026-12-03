import { create } from 'zustand';
import type { AgentSession } from '@fishaudio/agent-client';
import { apiFetch } from './api';
import { usePresenceStore } from './jarvis-presence';

/**
 * Conversation with the user's fish.audio voice agent.
 *
 * The JARVIS server creates each session with the user's API key (kept on
 * the Mac) and hands this view the session token; the official Web SDK
 * (@fishaudio/agent-client) then carries the audio. The SDK is loaded only
 * when a conversation starts, so it costs nothing the rest of the time.
 *
 * Saying "Jarvis" makes the voice service ask the server for a conversation;
 * this module watches the presence hub for that request and opens it.
 */

export type AgentUiStatus = 'idle' | 'connecting' | 'live' | 'ending';

interface AgentState {
  status: AgentUiStatus;
  mode: 'listening' | 'thinking' | 'speaking' | null;
  error: string;
}

export const useAgentStore = create<AgentState>(() => ({ status: 'idle', mode: null, error: '' }));

let session: AgentSession | null = null;

const ERROR_TEXT: Record<string, string> = {
  mic_permission_denied: 'O microfone foi negado para o JARVIS.',
  insufficient_credit: 'A conta do fish.audio está sem créditos de Agent.',
  connection_failed: 'Não consegui conectar ao agente do fish.audio.',
  session_expired: 'A sessão expirou antes de conectar. Tente de novo.',
  session_request_failed: 'O fish.audio recusou a sessão.',
};

async function report(body: Record<string, unknown>): Promise<void> {
  try {
    await apiFetch('/v1/jarvis/agent/status', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
  } catch {
    // the core still shows local state
  }
}

async function runMacTool(name: string, params: Record<string, unknown>): Promise<unknown> {
  const res = await apiFetch('/v1/jarvis/agent/tool', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, params }),
  });
  if (!res.ok) throw new Error(`Falha ao executar ${name}`);
  const body = (await res.json()) as { ok: boolean; result: string };
  // The agent sees failures as tool errors and can tell the user.
  if (!body.ok) throw new Error(body.result);
  return { resultado: body.result };
}

/** Agent voice loudness 0–1, for the core. */
export function agentOutputLevel(): number {
  if (!session || useAgentStore.getState().mode !== 'speaking') return 0;
  try {
    return Math.min(1, session.getOutputVolume() * 1.6);
  } catch {
    return 0;
  }
}

export function agentActive(): boolean {
  const s = useAgentStore.getState().status;
  return s === 'connecting' || s === 'live';
}

/** Open a conversation; `firstMessage` is what was said after "Jarvis". */
export async function startAgent(firstMessage = ''): Promise<void> {
  if (agentActive()) {
    if (firstMessage && session) session.sendUserMessage(firstMessage, { audio: true });
    return;
  }
  useAgentStore.setState({ status: 'connecting', mode: null, error: '' });
  void report({ active: true, mode: 'listening', status: 'connecting' });
  try {
    const res = await apiFetch('/v1/jarvis/agent/session', { method: 'POST' });
    if (!res.ok) {
      const detail = await res.json().catch(() => ({}));
      throw new Error((detail as { detail?: string }).detail || `Erro ${res.status} ao criar a sessão.`);
    }
    const sessionToken = await res.json();
    const { AgentSession } = await import('@fishaudio/agent-client');
    session = await AgentSession.start({
      sessionToken,
      clientTools: {
        mac_open: (p) => runMacTool('mac_open', p),
        mac_close_app: (p) => runMacTool('mac_close_app', p),
        mac_find_files: (p) => runMacTool('mac_find_files', p),
      },
      clientToolTimeoutMs: 25_000,
      wakeLock: false,
      callbacks: {
        onModeChange: (mode) => {
          useAgentStore.setState({ mode });
          void report({ active: true, mode, status: 'live' });
        },
        onUserTranscript: ({ text, final }) => {
          if (final) void report({ active: true, mode: useAgentStore.getState().mode, status: 'live', transcript: text });
        },
        onAgentResponse: ({ text }) => {
          void report({ active: true, mode: useAgentStore.getState().mode, status: 'live', response: text });
        },
        onDisconnect: () => {
          session = null;
          useAgentStore.setState({ status: 'idle', mode: null });
          void report({ active: false, status: 'ended' });
        },
        onError: (err) => {
          const message = ERROR_TEXT[err.code] ?? '';
          if (message) useAgentStore.setState({ error: message });
        },
      },
    });
    useAgentStore.setState({ status: 'live', mode: session.mode });
    void report({ active: true, mode: session.mode, status: 'live' });
    try {
      await session.startAudio();
    } catch {
      // playback already allowed in the desktop app
    }
    if (firstMessage) session.sendUserMessage(firstMessage, { audio: true });
  } catch (err) {
    session = null;
    const code = (err as { code?: string }).code;
    const message = (code && ERROR_TEXT[code]) || (err instanceof Error ? err.message : 'Falha ao abrir a conversa.');
    useAgentStore.setState({ status: 'idle', mode: null, error: message });
    void report({ active: false, status: 'error', error: message });
  }
}

export async function endAgent(): Promise<void> {
  if (!session) return;
  useAgentStore.setState({ status: 'ending' });
  try {
    await session.end();
  } finally {
    session = null;
    useAgentStore.setState({ status: 'idle', mode: null });
    void report({ active: false, status: 'ended' });
  }
}

/** Typed text goes to the open conversation; returns false when none is open. */
export function sendToAgent(text: string): boolean {
  if (!session || useAgentStore.getState().status !== 'live') return false;
  session.sendUserMessage(text, { audio: true });
  return true;
}

/**
 * Open a conversation whenever the voice service hears "Jarvis" in agent
 * mode. Requests made before this view loaded are ignored.
 */
export function watchAgentRequests(): () => void {
  let lastSeen: number | null = null;
  return usePresenceStore.subscribe((state) => {
    const agent = state.remote.agent;
    if (!agent) return;
    if (lastSeen === null) {
      lastSeen = agent.requests;
      return;
    }
    if (agent.requests > lastSeen) {
      lastSeen = agent.requests;
      void startAgent(agent.first_message || '');
    }
  });
}
