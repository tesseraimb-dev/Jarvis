import { useEffect, useState } from 'react';
import { isTauri } from '../../lib/api';
import { startPresence, usePresenceStore } from '../../lib/jarvis-presence';
import { usePerformanceStore } from '../../lib/jarvis-performance';
import { loadRestSettings, saveRestSettings, type RestSettings } from '../../lib/rest-mode';

interface DesktopPrefs {
  keep_running_on_close: boolean;
  voice_service: boolean;
}

async function invoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke: tauriInvoke } = await import('@tauri-apps/api/core');
  return tauriInvoke<T>(cmd, args);
}

function Switch({ on, onChange, disabled, label }: { on: boolean; onChange: (v: boolean) => void; disabled?: boolean; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!on)}
      className="relative inline-flex h-5 w-9 items-center rounded-full transition-colors disabled:opacity-40"
      style={{ background: on ? 'var(--color-accent)' : 'var(--color-bg-tertiary)', border: '1px solid var(--color-border)' }}
    >
      <span
        className="inline-block h-3.5 w-3.5 rounded-full transition-transform"
        style={{ background: 'white', transform: on ? 'translateX(18px)' : 'translateX(2px)' }}
      />
    </button>
  );
}

function Row({ label, description, children }: { label: string; description?: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4 py-3" style={{ borderBottom: '1px solid var(--color-border-subtle)' }}>
      <div className="min-w-0">
        <div className="text-sm" style={{ color: 'var(--color-text)' }}>{label}</div>
        {description && <div className="text-xs mt-0.5 break-words" style={{ color: 'var(--color-text-tertiary)' }}>{description}</div>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

/** Settings for the JARVIS voice service, background mode and rest mode. */
export function JarvisSettings() {
  const desktop = isTauri();
  const voiceConfig = usePresenceStore((s) => s.voiceConfig);
  const voiceOnline = usePresenceStore((s) => s.remote.voice.online);
  const [prefs, setPrefs] = useState<DesktopPrefs | null>(null);
  const [autostart, setAutostart] = useState<boolean | null>(null);
  const [rest, setRest] = useState<RestSettings>(() => loadRestSettings());
  const [error, setError] = useState('');
  const lightMode = usePerformanceStore((s) => s.lightMode);
  const setLightMode = usePerformanceStore((s) => s.setLightMode);

  useEffect(() => startPresence(), []);

  useEffect(() => {
    if (!desktop) return;
    invoke<DesktopPrefs>('get_desktop_prefs').then(setPrefs).catch(() => setPrefs(null));
    import('@tauri-apps/plugin-autostart')
      .then((m) => m.isEnabled())
      .then(setAutostart)
      .catch(() => setAutostart(null));
  }, [desktop]);

  const updatePrefs = async (patch: Partial<DesktopPrefs>) => {
    if (!prefs) return;
    try {
      setPrefs(await invoke<DesktopPrefs>('set_desktop_prefs', { prefs: { ...prefs, ...patch } }));
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const toggleAutostart = async (on: boolean) => {
    try {
      const m = await import('@tauri-apps/plugin-autostart');
      if (on) await m.enable();
      else await m.disable();
      setAutostart(await m.isEnabled());
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const updateRest = (patch: Partial<RestSettings>) => {
    const next = { ...rest, ...patch };
    setRest(next);
    saveRestSettings(next);
  };

  const updateVoice = (patch: Parameters<ReturnType<typeof usePresenceStore.getState>['updateVoiceConfig']>[0]) =>
    void usePresenceStore.getState().updateVoiceConfig(patch);

  return (
    <div className="rounded-xl p-5" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
      <h3 className="text-sm font-semibold mb-1" style={{ color: 'var(--color-text)' }}>JARVIS</h3>
      <p className="text-xs mb-3" style={{ color: 'var(--color-text-tertiary)' }}>
        Ativação por voz, funcionamento em segundo plano e modo descanso.
      </p>

      <Row
        label="Serviço de voz"
        description={voiceOnline ? 'Ativo — ouvindo a palavra "Jarvis" neste Mac.' : 'Desligado. No app, ele inicia sozinho; no navegador, rode "jarvis voice" no Terminal.'}
      >
        <span className="text-xs" style={{ color: voiceOnline ? 'var(--color-success, #27e39a)' : 'var(--color-text-tertiary)' }}>
          {voiceOnline ? 'ATIVO' : 'DESLIGADO'}
        </span>
      </Row>
      <Row label='Ouvir "Jarvis"' description="Escuta passiva e local. Desligue para liberar o microfone.">
        <Switch label='Ouvir "Jarvis"' on={voiceConfig?.listening_enabled ?? false} disabled={!voiceConfig} onChange={(v) => updateVoice({ listening_enabled: v })} />
      </Row>
      <Row label="Sensibilidade da ativação" description="Mais alta: ouve de mais longe, mas pode ativar por engano em lugares barulhentos.">
        <input
          type="range"
          min={0}
          max={1}
          step={0.05}
          disabled={!voiceConfig}
          value={voiceConfig?.sensitivity ?? 0.5}
          onChange={(e) => updateVoice({ sensitivity: Number(e.target.value) })}
          aria-label="Sensibilidade da ativação"
          className="w-36"
        />
      </Row>
      <Row label="Falar as respostas" description="O JARVIS responde em voz alta (voz brasileira do servidor).">
        <Switch label="Falar as respostas" on={voiceConfig?.speak_replies ?? true} disabled={!voiceConfig} onChange={(v) => updateVoice({ speak_replies: v })} />
      </Row>

      {desktop && (
        <>
          <Row label="Iniciar com o macOS" description="Abre o JARVIS escondido na barra de menus a cada login.">
            <Switch label="Iniciar com o macOS" on={autostart ?? false} disabled={autostart === null} onChange={(v) => void toggleAutostart(v)} />
          </Row>
          <Row label="Continuar rodando ao fechar a janela" description='O JARVIS fica na barra de menus e continua ouvindo. Use "Sair do Jarvis" no menu para encerrar.'>
            <Switch label="Continuar rodando ao fechar a janela" on={prefs?.keep_running_on_close ?? true} disabled={!prefs} onChange={(v) => void updatePrefs({ keep_running_on_close: v })} />
          </Row>
          <Row label="Iniciar o serviço de voz com o app" description="Desligue se preferir rodar o serviço pelo Terminal.">
            <Switch label="Iniciar o serviço de voz com o app" on={prefs?.voice_service ?? true} disabled={!prefs} onChange={(v) => void updatePrefs({ voice_service: v })} />
          </Row>
        </>
      )}

      <Row label="Modo leve" description="Esfera com menos partículas e menos quadros por segundo, para deixar o processador gráfico livre para o modelo. Recomendado em notebooks.">
        <Switch label="Modo leve" on={lightMode} onChange={setLightMode} />
      </Row>

      <Row label="Modo descanso" description="Tela cheia com o núcleo quando o Mac fica ocioso. Não impede o bloqueio nem o repouso da tela.">
        <Switch label="Modo descanso" on={rest.enabled} onChange={(v) => updateRest({ enabled: v })} />
      </Row>
      <Row label="Entrar no descanso após" description="Minutos sem usar o teclado, o mouse ou o trackpad.">
        <select
          value={rest.minutes}
          disabled={!rest.enabled}
          onChange={(e) => updateRest({ minutes: Number(e.target.value) })}
          className="text-sm rounded-lg px-2 py-1"
          style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
          aria-label="Minutos até o modo descanso"
        >
          {[2, 5, 10, 15, 30, 60].map((m) => (
            <option key={m} value={m}>{m} min</option>
          ))}
        </select>
      </Row>
      {error && <p className="text-xs mt-2" style={{ color: 'var(--color-error)' }}>{error}</p>}
    </div>
  );
}
