import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { Mic, MicOff, Moon, Send, Square, Volume2, VolumeX } from 'lucide-react';
import { NeuralSphere } from '../components/Neural/NeuralSphere';
import { OrbitalConnectors } from '../components/Neural/OrbitalConnectors';
import {
  STATE_LABELS,
  envelopeLevel,
  startPresence,
  usePresenceStore,
  useVisualState,
} from '../lib/jarvis-presence';
import { sendCoreCommand, speakReply } from '../lib/jarvis-command';
import { getTtsOutputLevel, useTtsStore } from '../lib/tts';
import { useAppStore } from '../lib/store';

/** Current voice loudness for the sphere: local playback first, then the voice service. */
export function coreLevel(): number {
  const local = getTtsOutputLevel();
  if (local > 0) return local;
  const { remote, clockOffset } = usePresenceStore.getState();
  return envelopeLevel(remote.speech, Date.now() / 1000, clockOffset);
}

function useClock(): string {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 15_000);
    return () => clearInterval(id);
  }, []);
  return now.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
}

/** Keep the presence store in sync with the app's own voice output. */
export function useTtsPresenceSync(): void {
  const ttsState = useTtsStore((s) => s.state);
  useEffect(() => {
    usePresenceStore.getState().setLocal({ speaking: ttsState === 'speaking' });
  }, [ttsState]);
}

export function NeuralCorePage() {
  const navigate = useNavigate();
  const state = useVisualState();
  const remote = usePresenceStore((s) => s.remote);
  const connectors = usePresenceStore((s) => s.connectors);
  const connection = usePresenceStore((s) => s.connection);
  const voiceConfig = usePresenceStore((s) => s.voiceConfig);
  const serverModel = usePresenceStore((s) => s.model);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const model = selectedModel || serverModel;
  const clock = useClock();

  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [activity, setActivity] = useState('');
  const [exchange, setExchange] = useState<{ user: string; reply: string; at: number } | null>(null);
  const [remoteAt, setRemoteAt] = useState(0);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(() => startPresence(), []);
  useTtsPresenceSync();

  // The core is an immersive view: tuck the sidebar away while it is open.
  useEffect(() => {
    const app = useAppStore.getState();
    const wasOpen = app.sidebarOpen;
    if (wasOpen) app.setSidebarOpen(false);
    return () => {
      if (wasOpen) useAppStore.getState().setSidebarOpen(true);
    };
  }, []);

  // Track when the voice service last produced a transcript/response.
  useEffect(() => {
    if (remote.transcript || remote.response) setRemoteAt(Date.now());
  }, [remote.transcript, remote.response]);

  const submit = useCallback(async () => {
    const text = input.trim();
    if (!text || busy) return;
    if (!model) {
      setActivity('Nenhum modelo disponível. Verifique o servidor.');
      return;
    }
    setInput('');
    setBusy(true);
    setExchange({ user: text, reply: '', at: Date.now() });
    const controller = new AbortController();
    controllerRef.current = controller;
    try {
      const reply = await sendCoreCommand(
        text,
        model,
        {
          onText: (full) => setExchange({ user: text, reply: full, at: Date.now() }),
          onActivity: setActivity,
        },
        controller.signal,
      );
      setExchange({ user: text, reply, at: Date.now() });
      if (usePresenceStore.getState().voiceConfig?.speak_replies !== false) speakReply(reply);
    } catch (err) {
      setActivity(err instanceof Error ? `Erro: ${err.message}` : 'Erro na conversa');
    } finally {
      controllerRef.current = null;
      setBusy(false);
    }
  }, [busy, input, model]);

  const stop = () => {
    controllerRef.current?.abort();
    useTtsStore.getState().stop();
  };

  const listening = voiceConfig?.listening_enabled ?? false;
  const voiceOnline = remote.voice.online;
  const showRemote = Boolean(remote.transcript || remote.response) && remoteAt > (exchange?.at ?? 0);
  const shownUser = showRemote ? remote.transcript : exchange?.user ?? '';
  const shownReply = showRemote ? remote.response : exchange?.reply ?? '';
  const subtitle =
    state === 'error'
      ? remote.error || usePresenceStore.getState().local.error || (connection === 'offline' ? 'Servidor indisponível' : '')
      : state === 'searching'
        ? 'Pesquisando informações...'
        : state === 'listening'
          ? 'Pode falar.'
          : state === 'speaking'
            ? ''
            : busy
            ? activity
            : voiceOnline && listening
              ? 'Diga "Jarvis" para começar'
              : '';
  const accent = state === 'error' ? '#ffb020' : '#5ff6ff';

  return (
    <div
      className="relative flex flex-col h-full w-full overflow-hidden"
      style={{ background: 'radial-gradient(ellipse at 50% 42%, #04121f 0%, #01060c 55%, #000000 100%)', color: '#cfefff' }}
    >
      {/* System indicators */}
      <header className="relative z-10 flex items-center justify-between gap-4 pl-16 pr-5 pt-4 text-[10px] tracking-[0.2em]" style={{ color: '#6fbfd6' }}>
        <div className="flex items-center gap-4 min-w-0">
          <span className="flex items-center gap-1.5">
            <span
              className="w-1.5 h-1.5 rounded-full jarvis-blink"
              style={{ background: connection === 'online' ? '#27e39a' : connection === 'offline' ? '#ff5a5a' : '#ffb020' }}
            />
            {connection === 'online' ? 'ONLINE' : connection === 'offline' ? 'OFFLINE' : 'CONECTANDO'}
          </span>
          <span className="truncate hidden sm:inline">MODELO · {model || '—'}</span>
          <span className="hidden md:inline">VOZ · {voiceOnline ? (listening ? 'ESCUTA ATIVA' : 'EM PAUSA') : 'SERVIÇO DESLIGADO'}</span>
        </div>
        <div className="flex items-center gap-2">
          <IconToggle
            on={listening}
            disabled={!voiceConfig}
            onClick={() => void usePresenceStore.getState().updateVoiceConfig({ listening_enabled: !listening })}
            title={listening ? 'Pausar a escuta da palavra "Jarvis"' : 'Ativar a escuta da palavra "Jarvis"'}
            iconOn={<Mic size={14} />}
            iconOff={<MicOff size={14} />}
          />
          <IconToggle
            on={voiceConfig?.speak_replies ?? true}
            disabled={!voiceConfig}
            onClick={() => void usePresenceStore.getState().updateVoiceConfig({ speak_replies: !(voiceConfig?.speak_replies ?? true) })}
            title="Falar as respostas"
            iconOn={<Volume2 size={14} />}
            iconOff={<VolumeX size={14} />}
          />
          <button
            type="button"
            onClick={() => navigate('/descanso')}
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-full cursor-pointer"
            style={{ border: '1px solid #5ff6ff33', color: '#8fe9ff' }}
            title="Modo descanso"
          >
            <Moon size={13} /> DESCANSO
          </button>
          <span className="pl-2 tabular-nums" style={{ color: '#8fe9ff' }}>{clock}</span>
        </div>
      </header>

      {/* Stage */}
      <section className="relative flex-1 min-h-0" aria-label="Núcleo neural do JARVIS">
        <NeuralSphere state={state} levelSource={coreLevel} fill={0.55} />
        <OrbitalConnectors
          connectors={connectors}
          active={remote.active_connectors}
          recent={remote.recent_connectors}
          error={state === 'error'}
        />
      </section>

      <div className="relative z-10 flex flex-col items-center pointer-events-none -mt-2">
          <h1
            className="text-[clamp(22px,3.2vw,38px)] font-light tracking-[0.55em] pl-[0.55em]"
            style={{ color: '#e6fbff', textShadow: `0 0 18px ${accent}aa, 0 0 42px ${accent}55` }}
          >
            J.A.R.V.I.S.
          </h1>
          <div className="mt-1 text-[11px] tracking-[0.42em] pl-[0.42em]" style={{ color: accent }} aria-live="polite">
            {STATE_LABELS[state]}
          </div>
          <div className="mt-1 h-4 text-[11px] tracking-wide" style={{ color: '#7fc8dc' }}>{subtitle}</div>
      </div>

      {/* Last exchange + command bar */}
      <footer className="relative z-10 px-5 pb-5 pt-2 flex flex-col items-center gap-3">
        {(shownUser || shownReply) && (
          <div
            className="w-full max-w-3xl rounded-xl px-4 py-3 text-sm max-h-[22vh] overflow-y-auto"
            style={{ background: 'rgba(3,16,28,0.72)', border: '1px solid #5ff6ff22', backdropFilter: 'blur(8px)' }}
          >
            {shownUser && (
              <p className="text-xs mb-1.5" style={{ color: '#6fbfd6' }}>
                <span className="tracking-[0.2em] mr-2">VOCÊ</span>
                {shownUser}
              </p>
            )}
            {shownReply && (
              <p className="whitespace-pre-wrap leading-relaxed" style={{ color: '#dff7ff' }}>
                <span className="text-xs tracking-[0.2em] mr-2" style={{ color: '#5ff6ff' }}>JARVIS</span>
                {shownReply}
              </p>
            )}
          </div>
        )}
        <form
          className="w-full max-w-3xl flex items-center gap-2 rounded-full px-4 py-2"
          style={{ background: 'rgba(3,16,28,0.8)', border: '1px solid #5ff6ff33', boxShadow: '0 0 24px #5ff6ff14' }}
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder='Diga "Jarvis" ou digite um comando...'
            aria-label="Comando para o JARVIS"
            className="flex-1 bg-transparent outline-none text-sm placeholder:opacity-60"
            style={{ color: '#e6fbff' }}
          />
          {busy || state === 'speaking' ? (
            <button type="button" onClick={stop} className="p-2 rounded-full cursor-pointer" style={{ color: '#ffb020' }} title="Parar">
              <Square size={16} />
            </button>
          ) : (
            <button type="submit" disabled={!input.trim()} className="p-2 rounded-full cursor-pointer disabled:opacity-30" style={{ color: '#5ff6ff' }} title="Enviar">
              <Send size={16} />
            </button>
          )}
        </form>
      </footer>
    </div>
  );
}

function IconToggle({
  on,
  disabled,
  onClick,
  title,
  iconOn,
  iconOff,
}: {
  on: boolean;
  disabled?: boolean;
  onClick: () => void;
  title: string;
  iconOn: React.ReactNode;
  iconOff: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={on}
      title={title}
      className="flex items-center justify-center w-7 h-7 rounded-full cursor-pointer disabled:opacity-30 disabled:cursor-not-allowed"
      style={{ border: `1px solid ${on ? '#5ff6ff88' : '#5ff6ff22'}`, color: on ? '#5ff6ff' : '#5b7b8b', background: on ? '#5ff6ff14' : 'transparent' }}
    >
      {on ? iconOn : iconOff}
    </button>
  );
}
