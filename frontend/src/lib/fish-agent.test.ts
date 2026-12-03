import { describe, expect, it, vi } from 'vitest';

const apiFetch = vi.fn();
vi.mock('./api', () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
  authHeaders: (h: Record<string, string> = {}) => h,
  getBase: () => '',
  isTauri: () => false,
}));

describe('fish.audio agent', () => {
  it('opens a conversation only for new wake requests', async () => {
    apiFetch.mockImplementation(async (path: string) => {
      if (path === '/v1/jarvis/agent/session') {
        return new Response(JSON.stringify({ detail: 'O agente do fish.audio ainda não foi publicado.' }), { status: 409 });
      }
      return new Response('{}', { status: 200 });
    });
    const { usePresenceStore } = await import('./jarvis-presence');
    const { watchAgentRequests, useAgentStore } = await import('./fish-agent');
    const base = usePresenceStore.getState().remote;
    const stop = watchAgentRequests();
    const agent = { active: false, mode: null, status: null, error: null, requests: 3, first_message: '' };

    usePresenceStore.setState({ remote: { ...base, agent } });
    await Promise.resolve();
    expect(apiFetch).not.toHaveBeenCalledWith('/v1/jarvis/agent/session', expect.anything());

    usePresenceStore.setState({ remote: { ...base, agent: { ...agent, requests: 4 } } });
    await vi.waitFor(() => expect(useAgentStore.getState().error).toContain('publicado'));
    expect(useAgentStore.getState().status).toBe('idle');
    stop();
  });
});
