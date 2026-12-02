import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const CONVERSATIONS_KEY = 'openjarvis-conversations';

class CountingStorage {
  private store = new Map<string, string>();
  writes = 0;

  getItem(key: string): string | null {
    return this.store.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    if (key === CONVERSATIONS_KEY) this.writes += 1;
    this.store.set(key, String(value));
  }

  removeItem(key: string): void {
    this.store.delete(key);
  }
}

let storage: CountingStorage;

beforeEach(() => {
  vi.resetModules();
  vi.useFakeTimers();
  storage = new CountingStorage();
  (globalThis as unknown as { localStorage: CountingStorage }).localStorage = storage;
});

afterEach(() => {
  vi.useRealTimers();
  (globalThis as unknown as { localStorage?: CountingStorage }).localStorage = undefined;
});

describe('conversation persistence while streaming', () => {
  it('coalesces streamed tokens into one background write', async () => {
    const { useAppStore, flushConversations } = await import('./store');
    const state = useAppStore.getState();
    const id = state.createConversation('test-model');
    state.addMessage(id, { id: 'u1', role: 'user', content: 'oi', timestamp: 1 });
    state.addMessage(id, { id: 'a1', role: 'assistant', content: '', timestamp: 2 });
    const before = storage.writes;

    let text = '';
    for (const token of ['Olá', ', ', 'tudo', ' bem', '?']) {
      text += token;
      useAppStore.getState().updateLastAssistant(id, text);
    }
    expect(storage.writes).toBe(before);
    expect(useAppStore.getState().messages.slice(-1)[0]?.content).toBe('Olá, tudo bem?');

    vi.advanceTimersByTime(1000);
    expect(storage.writes).toBe(before + 1);

    useAppStore.getState().updateLastAssistant(id, 'Olá, tudo bem? Sim.');
    flushConversations();
    const saved = JSON.parse(storage.getItem(CONVERSATIONS_KEY) ?? '{}');
    expect(saved.conversations[id].messages.slice(-1)[0].content).toBe('Olá, tudo bem? Sim.');
  });

  it('keeps earlier messages identical so their views are not redrawn', async () => {
    const { useAppStore } = await import('./store');
    const state = useAppStore.getState();
    const id = state.createConversation('test-model');
    state.addMessage(id, { id: 'u1', role: 'user', content: 'oi', timestamp: 1 });
    state.addMessage(id, { id: 'a1', role: 'assistant', content: '', timestamp: 2 });
    const [userBefore, assistantBefore] = useAppStore.getState().messages;

    useAppStore.getState().updateLastAssistant(id, 'Olá');
    const [userAfter, assistantAfter] = useAppStore.getState().messages;
    expect(userAfter).toBe(userBefore);
    expect(assistantAfter).not.toBe(assistantBefore);
  });

  it('titles a new conversation from the first message', async () => {
    const { useAppStore } = await import('./store');
    const state = useAppStore.getState();
    const id = state.createConversation('test-model');
    state.addMessage(id, { id: 'u1', role: 'user', content: 'Que horas são?', timestamp: 1 });
    expect(useAppStore.getState().conversations[0].title).toBe('Que horas são?');
  });
});

describe('model selection', () => {
  it('follows the server model when the user saved no choice', async () => {
    const { useAppStore } = await import('./store');
    const models = [
      { id: 'qwen3.5:9b', object: 'model', created: 0, owned_by: 'ollama' },
      { id: 'qwen3.5:4b', object: 'model', created: 0, owned_by: 'ollama' },
    ];
    useAppStore.getState().setModels(models as never);
    expect(useAppStore.getState().selectedModel).toBe('qwen3.5:9b');
    useAppStore.getState().setServerInfo({ model: 'qwen3.5:4b', agent: 'orchestrator', engine: 'ollama' });
    expect(useAppStore.getState().selectedModel).toBe('qwen3.5:4b');
    useAppStore.getState().setModels(models as never);
    expect(useAppStore.getState().selectedModel).toBe('qwen3.5:4b');
  });
});
