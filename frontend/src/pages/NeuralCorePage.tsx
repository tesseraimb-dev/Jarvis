import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { Mic, MicOff, Moon, Phone, PhoneOff, Send, Square, Volume2, VolumeX } from 'lucide-react';
import { NeuralSphere } from '../components/Neural/NeuralSphere';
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
import { agentOutputLevel, endAgent, sendToAgent, startAgent, useAgentStore } from '../lib/fish-agent';

/** Current voice loudness for the sphere: local playback first, then the voice service. */
export function coreLevel(): number {
  const agent = agentOutputLevel();
  if (agent > 0) return agent;
  const local = getTtsOutputLevel();
  if (local > 0) return local;
  const { remote, clockOffset } = usePresenceStore.getState();
  return envelopeLevel(remote.speech, Date.now() / 1000, clockOffset);
}

/**
 * Controls are hidden for a clean screen and fade in while the user moves
 * the mouse or types; they stay while the command field has focus.
 */
function useControlsVisible(): { visible: boolean; hold: (on: boolean) => void } {
  const [visible, setVisible] = useState(false);
  const held = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const show = useCallback(() => {
    setVisible(true);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      if (!held.current) setVisible(false);
    }, 4000);
  }, []);
  useEffect(() => {
    const events = ['pointermove', 'pointerdown', 'keydown', 'wheel'] as const;
    for (const ev of events) window.addEventListener(ev, show, { passive: true });
    return () => {
      for (const ev of events) window.removeEventListener(ev, show);
      if (timer.current) clearTimeout(timer.current);
    };
  }, [show]);
  const hold = useCallback(
    (on: boolean) => {
      held.current = on;
      if (on) setVisible(true);
      else show();
    },
    [show],
  );
  return { visible, hold };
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
  const connection = usePresenceStore((s) => s.connection);
  const voiceConfig = usePresenceStore((s) => s.voiceConfig);
  const serverModel = usePresenceStore((s) => s.model);
  const selectedModel = useAppStore((s) => s.selectedModel);
  const model = selectedModel || serverModel;
  const clock = useClock();
  const controls = useControlsVisible();
  const agentStatus = useAgentStore((s) => s.status);
  const agentError = useAgentStore((s) => s.error);
  const agentOn = agentStatus === 'connecting' || agentStatus === 'live';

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
    // An open conversation with the voice agent takes typed text too.
    if (sendToAgent(text)) {
      setInput('');
      return;
    }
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
  const accent = state === 'error' ? '#ffb020' : '#ffb733';

  return (
    <div
      className="relative flex flex-col h-full w-full overflow-hidden"
      style={{ background: 'radial-gradient(ellipse at 50% 45%, #0b0a08 0%, #050505 55%, #000000 100%)', color: '#ffe7b8' }}
    >
      {/* Clean screen: only the core. Controls fade in on mouse or keyboard use. */}
      <header
        className="absolute top-0 inset-x-0 z-10 flex items-center transition-opacity duration-500"
        style={{ opacity: controls.visible ? 1 : 0, pointerEvents: controls.visible ? 'auto' : 'none' }}
      >
      <div className="w-full flex items-center justify-between gap-4 pl-16 pr-5 pt-4 text-[10px] tracking-[0.2em]" style={{ color: '#c9a25a' }}>
        <div className="flex items-center gap-4 min-w-0">
          <span className="flex items-center gap-1.5">
            <span
              className={`w-1.5 h-1.5 rounded-full ${controls.visible ? 'jarvis-blink' : ''}`}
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
          <button
            type="button"
            onClick={() => void (agentOn ? endAgent() : startAgent())}
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-full cursor-pointer"
            style={{ border: '1px solid #ffb73355', color: agentOn ? '#fff3d6' : '#ffd27a', background: agentOn ? '#ffb73322' : 'transparent' }}
            title={agentOn ? 'Encerrar a conversa com o agente' : 'Conversar com o agente do fish.audio'}
          >
            {agentOn ? <PhoneOff size={13} /> : <Phone size={13} />}
            {agentStatus === 'connecting' ? 'CONECTANDO' : agentOn ? 'ENCERRAR' : 'CONVERSAR'}
          </button>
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
            style={{ border: '1px solid #ffb73333', color: '#ffd27a' }}
            title="Modo descanso"
          >
            <Moon size={13} /> DESCANSO
          </button>
          <span className="pl-2 tabular-nums" style={{ color: '#ffd27a' }}>{clock}</span>
        </div>
      </div>
      </header>

      {/* Stage */}
      <section className="absolute inset-0" aria-label="Núcleo do JARVIS">
        <NeuralSphere state={state} levelSource={coreLevel} fill={0.78} />
        <h1 className="sr-only">J.A.R.V.I.S. — {STATE_LABELS[state]}</h1>
        <p className="sr-only" aria-live="polite">{agentError || subtitle}</p>
        {agentError && (
          <p className="absolute bottom-24 inset-x-0 text-center text-xs" style={{ color: '#ff9a6a' }} role="alert">
            {agentError}
          </p>
        )}
      </section>

      {/* Last exchange + command bar */}
      <footer
        className="absolute bottom-0 inset-x-0 z-10 px-5 pb-5 pt-2 flex flex-col items-center gap-3 transition-opacity duration-500"
        style={{ opacity: controls.visible ? 1 : 0, pointerEvents: controls.visible ? 'auto' : 'none' }}
      >
        {(shownUser || shownReply) && (
          <div
            className="w-full max-w-3xl rounded-xl px-4 py-3 text-sm max-h-[22vh] overflow-y-auto"
            style={{ background: 'rgba(20,14,4,0.72)', border: '1px solid #ffb73322', backdropFilter: 'blur(8px)' }}
          >
            {shownUser && (
              <p className="text-xs mb-1.5" style={{ color: '#c9a25a' }}>
                <span className="tracking-[0.2em] mr-2">VOCÊ</span>
                {shownUser}
              </p>
            )}
            {shownReply && (
              <p className="whitespace-pre-wrap leading-relaxed" style={{ color: '#fff3d6' }}>
                <span className="text-xs tracking-[0.2em] mr-2" style={{ color: '#ffb733' }}>JARVIS</span>
                {shownReply}
              </p>
            )}
          </div>
        )}
        <form
          className="w-full max-w-3xl flex items-center gap-2 rounded-full px-4 py-2"
          style={{ background: 'rgba(20,14,4,0.8)', border: '1px solid #ffb73333', boxShadow: '0 0 24px #ffb73314' }}
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onFocus={() => controls.hold(true)}
            onBlur={() => controls.hold(false)}
            placeholder='Diga "Jarvis" ou digite um comando...'
            aria-label="Comando para o JARVIS"
            className="flex-1 bg-transparent outline-none text-sm placeholder:opacity-60"
            style={{ color: '#fff3d6' }}
          />
          {busy || state === 'speaking' ? (
            <button type="button" onClick={stop} className="p-2 rounded-full cursor-pointer" style={{ color: '#ffb020' }} title="Parar">
              <Square size={16} />
            </button>
          ) : (
            <button type="submit" disabled={!input.trim()} className="p-2 rounded-full cursor-pointer disabled:opacity-30" style={{ color: '#ffb733' }} title="Enviar">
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
      style={{ border: `1px solid ${on ? '#ffb73388' : '#ffb73322'}`, color: on ? '#ffb733' : '#5b7b8b', background: on ? '#ffb73314' : 'transparent' }}
    >
      {on ? iconOn : iconOff}
    </button>
  );
}
