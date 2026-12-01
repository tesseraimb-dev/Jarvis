import { streamChat } from './sse';
import { usePresenceStore } from './jarvis-presence';
import { useTtsStore } from './tts';

/**
 * Command channel of the Neural Core: sends what the user types to the same
 * backend and model as the chat page, and keeps a short rolling context so
 * follow-up commands make sense. Search and tool activity is reported to the
 * presence store as it streams.
 */

export interface CoreTurn {
  role: 'user' | 'assistant';
  content: string;
}

const SESSION_KEY = 'jarvis-core-session';
const MAX_TURNS = 16;
const SEARCH_TOOLS = new Set([
  'web_search',
  'http_request',
  'knowledge_search',
  'knowledge_sql',
  'memory_search',
  'memory_retrieve',
  'retrieval',
  'scan_chunks',
  'kg_query',
  'kg_neighbors',
  'browser_navigate',
  'browser_extract',
]);

export function isSearchTool(tool: string): boolean {
  return SEARCH_TOOLS.has(tool) || tool.startsWith('browser_');
}

export function loadSession(): CoreTurn[] {
  try {
    const raw = sessionStorage.getItem(SESSION_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.slice(-MAX_TURNS) : [];
  } catch {
    return [];
  }
}

function saveSession(turns: CoreTurn[]): void {
  try {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify(turns.slice(-MAX_TURNS)));
  } catch {
    // session storage may be unavailable; context then lasts for this page only
  }
}

export function clearSession(): void {
  try {
    sessionStorage.removeItem(SESSION_KEY);
  } catch {
    // ignore
  }
}

/** Extract streamed text from one OpenAI-style SSE data payload. */
export function deltaText(data: string): { text: string; done: boolean } {
  try {
    const parsed = JSON.parse(data);
    const choice = parsed?.choices?.[0];
    return { text: choice?.delta?.content ?? '', done: choice?.finish_reason === 'stop' };
  } catch {
    return { text: '', done: false };
  }
}

export interface CommandCallbacks {
  onText?: (fullText: string) => void;
  onActivity?: (label: string) => void;
}

/** Send one command; resolves with the assistant's reply. */
export async function sendCoreCommand(
  text: string,
  model: string,
  callbacks: CommandCallbacks = {},
  signal?: AbortSignal,
): Promise<string> {
  const presence = usePresenceStore.getState();
  const history = loadSession();
  const messages = [...history, { role: 'user' as const, content: text }];
  let reply = '';
  presence.setLocal({ streaming: true, searching: false, error: null });
  callbacks.onActivity?.('Processando...');
  try {
    for await (const ev of streamChat({ model, messages, stream: true }, signal)) {
      if (ev.event === 'tool_call_start') {
        try {
          const tool = String(JSON.parse(ev.data).tool ?? '');
          if (isSearchTool(tool)) {
            usePresenceStore.getState().setLocal({ searching: true });
            callbacks.onActivity?.('Pesquisando...');
          } else {
            callbacks.onActivity?.(`Executando ${tool}...`);
          }
        } catch {
          // ignore malformed tool event
        }
      } else if (ev.event === 'tool_call_end') {
        usePresenceStore.getState().setLocal({ searching: false });
        callbacks.onActivity?.('Processando...');
      } else if (!ev.event) {
        const { text: piece, done } = deltaText(ev.data);
        if (piece) {
          reply += piece;
          callbacks.onText?.(reply);
        }
        if (done) break;
      }
    }
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      usePresenceStore.getState().setLocal({ streaming: false, searching: false });
      return reply;
    }
    const message = err instanceof Error ? err.message : String(err);
    usePresenceStore.getState().setLocal({ streaming: false, searching: false, error: message });
    setTimeout(() => usePresenceStore.getState().setLocal({ error: null }), 4000);
    throw err;
  }
  usePresenceStore.getState().setLocal({ streaming: false, searching: false });
  const finalReply = reply.trim() || 'Nenhuma resposta foi gerada.';
  saveSession([...messages, { role: 'assistant', content: finalReply }]);
  callbacks.onActivity?.('Tarefa concluída.');
  return finalReply;
}

/** Read a reply aloud with the app's TTS (same voice as the chat page). */
export function speakReply(text: string): void {
  void useTtsStore.getState().speak(`core-${Date.now()}`, text);
}
