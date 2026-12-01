# JARVIS Neural Desktop — Plano de implementação

Este documento registra a auditoria do repositório (Fase 1) e o plano para
transformar o OpenJarvis no **JARVIS Neural Desktop**: interface holográfica 3D,
ativação por voz ("JARVIS"), serviço em segundo plano e modo descanso,
**sem remover nenhuma funcionalidade existente**.

---

## 1. Arquitetura atual (verificada no código)

| Camada | Tecnologia | Onde fica |
|---|---|---|
| App desktop | **Tauri 2** (Rust), bandeja do sistema, atalho global ⌘⇧Espaço, janela rápida nativa (overlay WKWebView), plugins `autostart`, `notification`, `shell`, `updater`, `single-instance`, `dialog` | `frontend/src-tauri/` (`src/lib.rs`, ~4.500 linhas) |
| Interface | **React 19 + TypeScript + Vite 8 + Tailwind 4**, estado global em **zustand**, rotas com `react-router` 8, ícones `lucide-react`, gráficos `recharts` | `frontend/src/` |
| Backend | **Python 3.13 + FastAPI** (`jarvis serve`, porta 8000), API compatível com OpenAI | `src/openjarvis/server/` |
| Motor de IA | Ollama local (`qwen3.5:9b` configurado), envolvido num `MultiEngine` quando há outros motores | `src/openjarvis/engine/` |
| Agente | `orchestrator` com ferramentas (`shell_exec`, `file_*`, `web_search`, `knowledge_search`, `memory_*`, `git_*`…) | `src/openjarvis/agents/`, `src/openjarvis/tools/` |
| Extensão nativa | Rust via PyO3 (`openjarvis_rust`) | `rust/` |

### Comunicação entre camadas

* O app Tauri **gerencia o backend**: procura o projeto (`~/OpenJarvis`, hoje um
  atalho para `~/Projetos/Jarvis`), roda `uv sync` e `uv run jarvis serve`, ou se
  conecta a um servidor que já esteja na porta 8000.
* A interface fala com o backend por HTTP. A conversa usa **SSE** em
  `POST /v1/chat/completions`, com eventos nomeados reais vindos do
  `EventBus` do servidor: `agent_turn_start`, `inference_start`,
  `inference_end`, `tool_call_start`, `tool_call_end`
  (`server/stream_bridge.py`).
* O `EventBus` (`core/events.py`) é **um só para o servidor inteiro**: toda
  execução de agente publica nele, inclusive agentes gerenciados e canais.

### Chat, pesquisa, memória e ferramentas

* Chat: `components/Chat/InputArea.tsx` + `lib/sse.ts` (streaming).
* Pesquisa profunda: `POST /api/research` (`server/research_router.py`).
* Memória: `/v1/memory/*`, backend SQLite; base de conhecimento dos conectores
  (`knowledge_search`).
* Ferramentas: `ToolRegistry`; lista em `GET /v1/tools`; as ferramentas do
  agente servido ficam em `agent._executor._tools`.
* Conectores de dados: `GET /v1/connectors` (Apple Agenda, Notas, Contatos,
  iMessage conectados no Mac do usuário).

### Áudio existente

* **Voz → texto:** `faster-whisper` local (`speech/faster_whisper.py`), já com
  suporte a *hotwords* e filtro VAD. Rota `POST /v1/speech/transcribe`.
* **Texto → voz:** Kokoro local, voz brasileira `pm_alex`
  (`speech/kokoro_tts.py`). Rota `POST /v1/speech/synthesize`.
* Gravação com detecção de silêncio: `speech/voice_io.py`
  (`record_until_silence`, `sounddevice`).
* Na interface: `MicButton`, `useSpeech`, `lib/tts.ts` (leitura das respostas).

### Compilação no macOS

* Interface: `npm run build` (gera também `src/openjarvis/server/static`).
* App: `VITE_OPENJARVIS_NO_UPDATER=1 npx tauri build --bundles app` em
  `frontend/`, com Rust estável (≥ 1.90). Assinatura *ad-hoc* (sem Apple ID).

---

## 2. Decisões técnicas

### 2.1 Renderização 3D: Three.js puro (sem React Three Fiber)

* **Three.js 0.187** num componente React com ciclo de vida próprio. Dá controle
  direto de FPS, pausa e descarte de memória, sem acrescentar o *reconciler* do R3F.
* Partículas em **shader próprio** (`THREE.Points` + `ShaderMaterial`), com o
  deslocamento calculado na GPU. Linhas neurais em `LineSegments`, também com
  shader. Brilho por **mistura aditiva**, mais barata que bloom em pós-processamento.
* Os estados mudam *uniforms* com interpolação suave. Nada de vídeo ou GIF.

### 2.2 Estados reais: hub de presença no backend

Novo `JarvisPresence` (`server/jarvis_routes.py`), que **assina o EventBus** e
traduz os eventos reais em estados:

| Evento real | Estado |
|---|---|
| `agent_turn_start`, `inference_start` | THINKING |
| `tool_call_start` de ferramenta de busca (`web_search`, `knowledge_search`, `memory_search`…) | SEARCHING |
| `tool_call_start` de outra ferramenta | THINKING + conector aceso |
| `agent_turn_end` | STANDBY (se nada mais estiver ativo) |
| `tool_call_end` com `success = false` | ERROR (breve) |
| serviço de voz informa | LISTENING / SPEAKING |

A interface recebe tudo por **SSE** em `GET /v1/jarvis/events`. O serviço de voz
publica seus estados em `POST /v1/jarvis/state`. Assim, a esfera reage igual
se o pedido veio da voz, do chat ou de um agente agendado.

### 2.3 Conectores orbitais: dados reais, mapeamento modular

`GET /v1/jarvis/status` devolve os 8 conectores, calculados a partir do que
**existe de fato**: ferramentas do agente servido, motor e modelo, backend de
memória, backends de voz, conectores de dados conectados, gerenciador de agentes
e serviço de voz ativo. O mapeamento ferramenta → conector fica numa tabela
única (`JARVIS_CONNECTORS`), para acrescentar ferramentas no futuro sem mexer na
interface.

### 2.4 Wake word "JARVIS": VAD + faster-whisper local

| Opção | Avaliação |
|---|---|
| **Porcupine** | Exige *AccessKey* da Picovoice (conta e licença externa). Descartado: depende de serviço externo. |
| **openWakeWord** | Local, mas o modelo pronto é "hey jarvis", não "Jarvis". Treinar outro exige um *pipeline* à parte e novas dependências (onnxruntime, modelos). |
| **Speech framework (Apple)** | Local no Apple Silicon, mas exige um binário nativo em Swift, tarefas limitadas a cerca de 1 minuto (reinício constante) e permissão de Reconhecimento de Fala. |
| **VAD por energia + faster-whisper (escolhido)** | Usa o que **já está instalado e testado** no projeto. Totalmente local. Só transcreve trechos curtos quando há voz, então gasta pouca CPU em silêncio. Entende "Jarvis" sozinho ou "Jarvis, que horas são?" na mesma frase. |

Prevenção de falsos acionamentos: o ruído de fundo é medido continuamente e só
contam trechos de voz curtos (de 0,3 s a 2,5 s); a frase precisa ter poucas
palavras; a palavra é comparada com variantes ("jarvis", "jarvas", "djarvis"…);
há um intervalo mínimo entre ativações; e a sensibilidade é ajustável. **Nenhum
áudio sai do Mac.**

### 2.5 Voz e personalidade

* Frase de ativação: **"À disposição."** — gerada pelo Kokoro (`pm_alex`,
  masculina, pt-BR) e guardada em cache. Antes dela toca um som curto do sistema
  (`/System/Library/Sounds/Tink.aiff`).
* O comando é gravado até haver silêncio, transcrito localmente e enviado ao
  **mesmo backend e modelo já configurados** (`/v1/chat/completions`). O contexto
  das últimas interações é mantido por 10 minutos.
* A resposta é falada pelo Kokoro. O serviço envia à interface o **envelope de
  volume** do áudio, para a esfera pulsar sincronizada com a fala.
* O *system prompt* em pt-BR é acrescido da persona JARVIS: respostas objetivas,
  aviso quando estiver pesquisando e confirmação ao concluir uma tarefa.

### 2.6 Serviço em segundo plano

* **`jarvis voice`**: novo serviço Python independente da janela (wake word,
  captura, resposta). Usa trava de instância única, recupera-se de erros de áudio
  e de backend e encerra com segurança em SIGTERM/SIGINT.
* **Supervisão pelo app Tauri**: o app inicia o serviço quando o backend fica
  pronto, reinicia em caso de falha (com espera crescente) e o encerra ao sair.
  Como processo filho do app, o pedido de microfone do macOS aparece em nome do
  **OpenJarvis**, com a descrição em português já registrada no `Info.plist`.
* Fechar a janela **esconde** o app na bandeja em vez de encerrá-lo
  (configurável). "Sair do Jarvis" na bandeja encerra tudo.
* **Iniciar com o macOS**: o plugin `autostart` já existente cria um
  *LaunchAgent* com `--hidden`, controlado por um botão na interface.
* Alternativa avançada: `jarvis voice install` cria um *LaunchAgent* só para o
  serviço de voz (documentado; depende de o macOS liberar o microfone para o Python).

### 2.7 Modo descanso: janela em tela cheia (não `.saver`)

* Um protetor de tela nativo (`.saver`) exige um *bundle* Objective-C/Swift
  separado, roda em processo do sistema sem acesso ao backend e não poderia ouvir
  a palavra de ativação. **Escolhido: rota `/descanso` em tela cheia** dentro do
  próprio app.
* O tempo ocioso real vem do macOS (`CGEventSourceSecondsSinceLastEventType`, via
  comando Tauri). Depois de N minutos (configurável; dá para desligar), o app
  entra em tela cheia com a esfera, os anéis, os conectores discretos, o nome
  J.A.R.V.I.S. e o indicador ONLINE. Qualquer tecla, clique ou "Jarvis" faz voltar.
* **Não segura energia**: nenhuma *power assertion* é criada, então o bloqueio e o
  repouso do Mac continuam funcionando normalmente.

---

## 3. Arquivos

### Novos

| Arquivo | Função |
|---|---|
| `src/openjarvis/server/jarvis_routes.py` | Hub de presença, `/v1/jarvis/status`, `/events`, `/state`, `/voice/config` |
| `src/openjarvis/voice/__init__.py`, `wakeword.py`, `service.py` | Serviço de voz: VAD, detecção de "Jarvis", fluxo de conversa |
| `src/openjarvis/cli/voice_cmd.py` | `jarvis voice` (`run`, `status`, `install`, `uninstall`) |
| `frontend/src/components/Neural/NeuralSphere.tsx` | Esfera 3D (Three.js, shaders) |
| `frontend/src/components/Neural/OrbitalConnectors.tsx` | Conectores orbitais |
| `frontend/src/components/Neural/neural-scene.ts` | Cena, shaders, controle de FPS |
| `frontend/src/lib/jarvis-presence.ts` | Store de estado (SSE + estados locais) |
| `frontend/src/pages/NeuralCorePage.tsx` | Tela principal JARVIS |
| `frontend/src/pages/RestModePage.tsx` | Modo descanso |
| Testes: `tests/server/test_jarvis_routes.py`, `tests/voice/test_wakeword.py`, `frontend/src/lib/jarvis-presence.test.ts` | |

### Modificados

| Arquivo | Mudança |
|---|---|
| `src/openjarvis/server/app.py` | Registrar o roteador e o hub (só acrescenta) |
| `src/openjarvis/cli/__init__.py` | Registrar o comando `voice` |
| `frontend/src/App.tsx` | Rotas: `/` → Neural Core; o chat vai para `/conversa`; `/descanso` |
| `frontend/src/components/Sidebar/Sidebar.tsx` | Item "Núcleo"; "Conversa" aponta para `/conversa` |
| `frontend/src/components/Layout.tsx` | Esconder a barra lateral no modo descanso |
| `frontend/package.json` | `three@0.187.0`, `@types/three` |
| `frontend/src-tauri/src/lib.rs` | Supervisão do serviço de voz, ocioso do sistema, tela cheia, ocultar ao fechar |
| `frontend/src-tauri/capabilities/default.json` | Permissões das janelas |
| `Desktop/Iniciar Jarvis.command` (no Mac do usuário) | Iniciar também o serviço de voz |

Nada é apagado: a conversa atual, os painéis, os agentes, as fontes de dados, os
ajustes e a janela rápida continuam como estão.

---

## 4. Dependências

| Dependência | Situação |
|---|---|
| `three@0.187.0` (+ `@types/three`) | **Nova**, só na interface |
| `faster-whisper`, `sounddevice`, `numpy`, `kokoro` | Já instaladas (`desktop` + `voice`) |
| Modelo Whisper `base` | Baixado do Hugging Face no primeiro uso (≈150 MB) |
| Rust estável ≥ 1.90 | Já instalado no Mac |
| **Nenhuma chave de API, licença ou serviço externo** | — |

---

## 5. Riscos técnicos

| Risco | Mitigação |
|---|---|
| Permissão de microfone do macOS | O serviço roda como filho do app, que tem `NSMicrophoneUsageDescription`; o usuário precisa clicar em **Permitir** uma vez. |
| Falsos acionamentos | Duração e número de palavras limitados, ruído de fundo adaptativo, intervalo mínimo e sensibilidade ajustável. |
| CPU em escuta passiva | Só mede volume (RMS) em silêncio; transcrição apenas em trechos curtos de voz. |
| Eco: o Jarvis ouvir a própria voz | A escuta é pausada enquanto ele fala. |
| GPU/CPU da esfera | Até ~6.000 partículas, limite de FPS (60 / 30 no descanso), pausa com a janela oculta, `devicePixelRatio` ≤ 2, descarte de recursos. |
| Navegadores sem WebGL | Aviso e fallback em CSS; o resto da interface continua funcionando. |
| Assinatura *ad-hoc* | Cada nova compilação é um "app novo" para o macOS; pode ser preciso conceder as permissões de novo. |
| Modelo pequeno com ferramentas | Já trocado para `qwen3.5:9b`; o modelo não é substituído. |

---

## 6. Plano por fases

1. **Auditoria e plano** — este documento.
2. **Interface 3D** — `NeuralSphere`, cena, shaders, controle de FPS, página Neural Core.
3. **Conectores** — `/v1/jarvis/status` + `OrbitalConnectors`.
4. **Estados reais** — hub de presença, SSE, store na interface, envelope de fala.
5. **Wake word** — `openjarvis.voice.wakeword` + testes.
6. **Voz** — fluxo completo do serviço (som, "À disposição.", captura, STT, backend, TTS).
7. **Segundo plano** — supervisão no Tauri, ocultar ao fechar, iniciar com o macOS, `jarvis voice install`.
8. **Modo descanso** — rota em tela cheia, tempo ocioso real, saída por interação.
9. **Testes e entrega** — testes Python e interface, build, compilação do app no Mac, `JARVIS_README.md`.

Ao fim de cada fase: rodar os testes, corrigir as falhas e registrar o que
funciona e o que depende de permissão.
