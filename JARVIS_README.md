# JARVIS Neural Desktop

Seu assistente pessoal local no Mac: uma esfera holográfica 3D que reage ao que
a IA está fazendo, ativação pela palavra **"Jarvis"**, respostas faladas em
português do Brasil, funcionamento em segundo plano e modo descanso.

Tudo roda **no seu Mac**: o modelo (Ollama), o reconhecimento de voz (Whisper) e
a voz sintetizada (Kokoro). Nenhum áudio é enviado para fora.

Todas as funções do OpenJarvis continuam disponíveis: conversa, painel, fontes
de dados, agentes, registros e ajustes.

---

## 1. Uso diário

### Abrir

* **App:** abra **OpenJarvis** em Aplicativos (ou deixe iniciar com o macOS,
  veja a seção 4). A tela inicial é o **Núcleo JARVIS**.
* **Terminal + navegador:** dê dois cliques em **"Iniciar Jarvis"** na Mesa.
  Isso inicia o Ollama, o servidor, a interface e o serviço de voz. Depois abra
  `http://localhost:5173`.

### Falar com o JARVIS

1. Diga **"Jarvis"**.
2. Você ouve um toque curto, e ele responde **"À disposição."**
3. Diga o que precisa, por exemplo: *"quais compromissos tenho amanhã?"*
4. Quando você para de falar, ele processa e responde em voz alta.

Também dá para falar tudo de uma vez: *"Jarvis, que horas são em Tóquio?"*. Nesse
caso ele responde direto, sem o "À disposição.".

Ele lembra o contexto dos últimos minutos, então dá para continuar com
*"Jarvis, e em Londres?"*.

### Ações no Mac

Peça por voz ou digitando:

* **Abrir:** *"abra o navegador"*, *"abra a calculadora"*, *"abra youtube.com"*,
  *"abra o site do g1"*, *"abra a pasta Downloads"*, *"abra o relatório de vendas"*
  (procura o documento pelo nome e abre o mais recente).
* **Fechar:** *"feche o Safari"*, *"feche a calculadora"*.
* **Procurar:** *"procure arquivos com contrato no nome"*.
* **Outras:** pedidos mais livres (volume, AppleScript, comandos) passam pelo
  modelo, que usa o Terminal.

Pedidos curtos de abrir ou fechar são executados **na hora**, sem passar pelo
modelo. Pedidos compostos (*"abra o relatório e me resuma"*) vão para o modelo.
O JARVIS só diz que fez algo depois de a ação ter funcionado. Se falhar, ele
avisa.

### Apps da Apple

* *"Crie um evento amanhã às 10h: reunião de vendas"*, *"quais são meus eventos de hoje?"*
* *"Lembre-me amanhã às 9h de ligar para o banco"*, *"quais lembretes tenho?"*
* *"Crie uma nota: ideias para o fim de semana"*
* Instantâneos, sem passar pelo modelo: *"pausa a música"*, *"toca música"*,
  *"próxima"*, *"aumenta o volume"*, *"volume em 30"*, *"silencia"*.

Na primeira vez que o JARVIS controla cada app, o macOS pergunta se ele pode;
clique em **OK**. Se algo falhar, o JARVIS diz o erro real; ele nunca diz que
fez algo que não aconteceu.

### Voz

A voz é a `faber` (Piper, local) com o estilo JARVIS: mais grave, levemente
metálica e robótica. Ajuste em `~/.openjarvis/jarvis_voice_style.json`:
`{"pitch": 0.86, "metallic": 0.3, "robot": 0.1, "bass": 0.35, "echo": 0.1}`
(`pitch` menor = mais grave; `{"enabled": false}` volta à voz pura).

### Digitar

Use a barra de comando embaixo da esfera. A resposta usa o mesmo modelo e as
mesmas ferramentas da página Conversa.

### O que a esfera mostra

| Estado | Aparência | Quando |
|---|---|---|
| **EM ESPERA** | movimento suave, brilho baixo | nada acontecendo |
| **OUVINDO** | pulsos e ondas circulares | depois de "Jarvis" |
| **PROCESSANDO** | partículas rápidas, conexões neurais acesas | o modelo está pensando |
| **PESQUISANDO** | partículas varrendo a esfera, anéis rápidos | uma ferramenta de busca está rodando |
| **FALANDO** | pulso sincronizado com o volume da voz | o JARVIS está respondendo |
| **ATENÇÃO** | cor âmbar e motivo do erro | ferramenta falhou ou servidor fora do ar |

Os estados vêm de **eventos reais do servidor**: início e fim de cada turno do
agente, de cada chamada de ferramenta e de cada fala. Isso vale para pedidos de
voz, do chat e de agentes agendados.

### Conectores orbitais

Os oito conectores ao redor do núcleo mostram o que o seu JARVIS **realmente
tem**, de acordo com as ferramentas do agente servido e os recursos ativos:

| Conector | Acende quando roda |
|---|---|
| WEB SEARCH | `web_search`, `http_request`, `browser_*` |
| MEMORY | `memory_*`, `knowledge_search`, `kg_*`… |
| FILES | `file_read`, `file_write`, `apply_patch`, `pdf_extract`, `git_*` |
| AI ENGINE | sempre que há modelo carregado; `think`, `calculator`… |
| VOICE | serviço de voz ativo, voz para texto e texto para voz |
| AUTOMATION | agentes, ações agendadas, canais |
| SYSTEM | `shell_exec`, `code_interpreter`… |
| CONNECTORS | fontes de dados conectadas (iMessage, Notas…) e ferramentas MCP |

Um conector sem recurso aparece apagado como **INDISPONÍVEL**. Passe o mouse
sobre ele para ver os detalhes.

---

## 2. Controles

No topo do Núcleo:

* 🎤 **Microfone:** pausa ou retoma a escuta de "Jarvis". Pausada, o microfone
  fica realmente fechado.
* 🔊 **Falar respostas:** liga ou desliga a resposta em voz alta.
* 🌙 **DESCANSO:** entra no modo descanso agora.

Em **Ajustes → JARVIS**:

* **Ouvir "Jarvis"**, **sensibilidade da ativação** e **falar as respostas**.
* **Iniciar com o macOS:** abre o JARVIS escondido na barra de menus a cada login.
* **Continuar rodando ao fechar a janela:** a janela some, mas o JARVIS continua
  ouvindo. Clique no ícone do Dock ou use **Mostrar / Ocultar** na barra de
  menus para voltar, e **Sair do Jarvis** para encerrar de vez.
* **Iniciar o serviço de voz com o app.**
* **Modo leve** (ligado por padrão): esfera mais simples, que deixa o
  processador gráfico livre para o modelo. Veja a seção 4.1.
* **Modo descanso** e o tempo até entrar nele (2 a 60 minutos).

### Ajustar a sensibilidade

* Ativa sozinho, com TV ou conversas por perto: **diminua** a sensibilidade.
* Não reconhece quando você fala de longe: **aumente** a sensibilidade.

---

## 3. Modo descanso

Depois do tempo ocioso configurado, e só quando o JARVIS está em espera, o app
entra em tela cheia: fundo preto, esfera, anéis, conectores discretos, o nome
J.A.R.V.I.S. e o indicador ONLINE.

* Qualquer tecla, clique ou movimento do mouse volta para a tela normal.
* Dizer **"Jarvis"** também volta, e já começa a ouvir.
* O modo descanso **não impede** o bloqueio da tela nem o repouso do Mac: ele não
  segura energia do sistema.

---

## 4. Funcionamento em segundo plano

O app OpenJarvis supervisiona o serviço de voz:

* inicia o serviço assim que o servidor responde;
* reinicia em caso de falha, esperando 2 s, 4 s, 8 s… até 60 s;
* encerra o serviço com segurança ao sair.

Para o JARVIS estar disponível ao ligar o Mac, ative **Ajustes → JARVIS →
Iniciar com o macOS** e **Continuar rodando ao fechar a janela**.

### 4.1 Desempenho (versão leve)

Em notebooks, o modelo e a esfera dividem o mesmo processador gráfico. Para as
respostas não travarem:

* **Modo leve** (Ajustes → JARVIS): 2.200 partículas em vez de 6.000, resolução
  normal em vez de Retina, 30 quadros por segundo, 20 enquanto o modelo pensa e
  8 com a janela em segundo plano. Desligue para a esfera completa.
* **Modelo sempre pronto:** o servidor carrega o modelo ao iniciar e pede ao
  Ollama para mantê-lo na memória por 30 minutos depois de cada uso (o padrão do
  Ollama era 5). Para mudar, defina `JARVIS_KEEP_ALIVE` antes de iniciar o
  servidor: `-1` mantém sempre, `10m` dez minutos, `0` descarrega na hora.
  `JARVIS_WARM_UP=0` desliga o carregamento inicial.
* **Prompt estável:** a mensagem de sistema (regras e ferramentas, cerca de
  3.000 tokens) fica sempre igual. O horário e as lembranças da memória vão
  junto de cada pergunta, e o servidor reenvia as perguntas anteriores do mesmo
  jeito que as enviou da primeira vez. Assim o Ollama reaproveita tudo o que já
  processou numa conversa.
* **Conversas:** o histórico fica na memória e é salvo em segundo plano, no
  máximo a cada 0,8 s, e não mais a cada palavra recebida. Só a mensagem que
  está chegando é redesenhada.

Medições num MacBook Air M4 de 16 GB com `qwen3.5:9b`:

| Situação | Antes | Depois |
|---|---|---|
| Primeira pergunta de uma conversa nova | 18–28 s | ~20 s |
| Perguntas seguintes na mesma conversa | ~18 s | **~1,5 s** |
| Página do Jarvis com a janela em segundo plano | esfera a 60 fps | ~0% de processador |

A primeira pergunta continua mais lenta porque o modelo precisa ler as regras e
as ferramentas inteiras uma vez. Com `qwen3.5:4b`, ela cai para ~12 s, e as
seguintes para ~1 s.

Desde 02/12/2026 o modelo configurado é o `qwen3.5:4b` (em
`~/.openjarvis/config.toml`, `default_model`). O app segue o modelo do servidor,
a menos que você escolha outro em Ajustes.

### 4.2 Saudação ao ligar o Mac

A cada login, o JARVIS espera o servidor responder, abre o app e diz, por
exemplo: *"Bom dia, Gabriel. Agora são 8 horas e 15 minutos. Em Londrina faz
24 graus."* A temperatura vem do Open-Meteo (gratuito, sem chave; só as
coordenadas da cidade são enviadas). Sem internet, ele avisa que não conseguiu.

* Testar agora: `.venv/bin/jarvis greet --no-open`
* Nome e cidade: `~/.openjarvis/jarvis_greeting.json`
* Desligar: `.venv/bin/jarvis greet uninstall`

### 4.3 Comandos pelo iPhone (base)

O Mac aceita pedidos de fora por `POST /v1/jarvis/remote/command`, com o
cabeçalho `Authorization: Bearer <token>` e o corpo `{"texto": "..."}`. A
resposta vem em `{"resposta": "..."}`. O pedido passa pelo mesmo caminho da
voz: ações instantâneas, depois o modelo com todas as ferramentas.

* Criar o token: `.venv/bin/jarvis remote token` (fica em `~/.openjarvis/remote_token`).
* Desligar: `.venv/bin/jarvis remote off`.
* O servidor continua ouvindo só o próprio Mac. Para o iPhone alcançá-lo, falta
  escolher a rede: Tailscale (recomendado, funciona fora de casa) ou a rede de
  casa. Depois, um Atalho da Siri "Jarvis" (ditar texto → obter conteúdo da URL →
  falar texto) ou uma ponte de ligação usam esta rota.

### 4.4 Permissões sem repetir a cada versão

O app é assinado sem certificado da Apple, e cada nova compilação parece um app
novo para o macOS, que pede o microfone outra vez. Para assinar sempre com o
mesmo certificado local (feito uma vez, por você, no Terminal):

```bash
cd ~/Projetos/Jarvis
bash scripts/jarvis-sign-app.sh
rm -rf /Applications/OpenJarvis.app
ditto frontend/src-tauri/target/release/bundle/macos/OpenJarvis.app /Applications/OpenJarvis.app
```

Permita o microfone uma última vez; as próximas versões mantêm a permissão.

### Pelo Terminal (avançado)

```bash
cd ~/Projetos/Jarvis
uv run jarvis voice            # roda o serviço de voz até Ctrl+C
uv run jarvis voice status     # mostra se está ativo, o microfone e a sensibilidade
uv run jarvis voice install    # inicia o serviço de voz a cada login (LaunchAgent)
uv run jarvis voice uninstall  # remove o início automático
```

Só um serviço de voz roda por vez; um segundo encerra sozinho. O registro fica
em `~/.openjarvis/jarvis-voice.log`.

---

## 5. Permissões do macOS

| Permissão | Para quê | Onde |
|---|---|---|
| **Microfone** | ouvir "Jarvis" e o comando | aparece um pedido na primeira vez; clique em **Permitir**. Para conferir: Ajustes do Sistema → Privacidade e Segurança → Microfone (OpenJarvis e/ou Terminal) |
| **Acesso Total ao Disco** | ler Mensagens, Notas, Agenda e Contatos | Ajustes do Sistema → Privacidade e Segurança → Acesso Total ao Disco (Terminal e OpenJarvis) |
| **Automação** | controlar apps como Música e Finder | aparece um pedido na primeira vez em cada app |

O app é compilado no seu Mac, sem assinatura da Apple. Por isso, **depois de cada
nova compilação**, o macOS pode tratá-lo como um app novo e pedir essas
permissões outra vez. Se a voz ou o acesso às Notas pararem depois de uma
atualização, remova o OpenJarvis da lista e adicione de novo.

Se o macOS disser que não pode verificar o desenvolvedor: clique com o botão
direito no app → **Abrir** → **Abrir**.

---

## 6. Solução de problemas

| Sintoma | O que fazer |
|---|---|
| "VOZ · SERVIÇO DESLIGADO" no topo | Veja `~/.openjarvis/jarvis-voice.log`. Rode `uv run jarvis voice` no Terminal para ver o erro na hora. |
| Não reage a "Jarvis" | Confira se o microfone 🎤 está ligado e a permissão de microfone. Fale mais perto ou aumente a sensibilidade. |
| Ativa sozinho | Diminua a sensibilidade. |
| Ouve, mas não responde | O servidor pode estar fora do ar (indicador OFFLINE). Feche e abra o "Iniciar Jarvis" ou o app. |
| Responde em texto, mas sem voz | Ligue 🔊. Confirme em Ajustes → Voz que o mecanismo de voz está disponível. |
| Esfera não aparece | O navegador ou a máquina não tem WebGL. Aparece um núcleo simplificado, e o resto funciona. |
| Primeira ativação demora | Na primeira vez, o modelo Whisper (~150 MB) é baixado. |

---

## 7. Como funciona (resumo técnico)

```
 Microfone ──► jarvis voice (VAD + Whisper local) ──"Jarvis"──► POST /v1/jarvis/state
      │                     │
      │                     └── comando ──► /v1/chat/completions (modelo configurado)
      │                                            │  EventBus: turnos, ferramentas
      ▼                                            ▼
 Kokoro TTS ◄── resposta ◄──────────────── JarvisPresence (hub)
                                                   │ SSE /v1/jarvis/events
                                                   ▼
                                Núcleo JARVIS (Three.js) + conectores orbitais
```

* Hub de presença: `src/openjarvis/server/jarvis_routes.py`
* Serviço de voz: `src/openjarvis/voice/` e `src/openjarvis/cli/voice_cmd.py`
* Interface: `frontend/src/components/Neural/`, `frontend/src/pages/NeuralCorePage.tsx`,
  `frontend/src/pages/RestModePage.tsx`, `frontend/src/lib/jarvis-presence.ts`
* App desktop: `frontend/src-tauri/src/jarvis_desktop.rs`
* Plano e decisões: `JARVIS_IMPLEMENTATION_PLAN.md`

Para acrescentar uma ferramenta a um conector, inclua o nome dela em
`JARVIS_CONNECTORS`, em `jarvis_routes.py`. A interface não precisa mudar.

### Compilar o app

```bash
cd ~/Projetos/Jarvis/frontend
npm install && npm run build
RUSTUP_TOOLCHAIN=stable VITE_OPENJARVIS_NO_UPDATER=1 npx tauri build --bundles app
# resultado: frontend/src-tauri/target/release/bundle/macos/OpenJarvis.app
```

`VITE_OPENJARVIS_NO_UPDATER=1` mantém as atualizações automáticas desligadas,
para o app não ser trocado pela versão oficial em inglês.

### Testes

```bash
uv run --no-sync --with pytest --with pytest-asyncio python -m pytest tests/voice tests/server/test_jarvis_routes.py
cd frontend && npx vitest run
cd frontend/src-tauri && RUSTUP_TOOLCHAIN=stable cargo test jarvis_desktop
```
