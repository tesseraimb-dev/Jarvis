export interface SetupStep {
  label: string;
  url?: string;
  urlLabel?: string;
}

export interface ConnectorMeta {
  connector_id: string;
  display_name: string;
  auth_type: 'oauth' | 'local' | 'bridge' | 'filesystem' | 'token';
  category: 'communication' | 'documents' | 'pim' | 'other';
  icon: string;
  color: string;
  description: string;
  unitLabel?: string;  // "emails", "messages", "meeting notes", "pages", "notes", etc.
  steps?: SetupStep[];
  troubleshooting?: string[];
  inputFields?: Array<{
    name: string;
    placeholder: string;
    type?: 'text' | 'password' | 'number' | 'select';
    required?: boolean;
    defaultValue?: string;
    options?: Array<{ value: string; label: string }>;
  }>;
}

export interface OAuthSetupInfo {
  provider: string;
  setup_url: string;
  setup_hint: string;
  has_credentials: boolean;
}

export interface ConnectorInfo {
  connector_id: string;
  display_name: string;
  auth_type: "oauth" | "local" | "bridge" | "filesystem" | "token";
  connected: boolean;
  auth_url?: string;
  mcp_tools?: string[];
  chunks?: number;
  oauth_setup?: OAuthSetupInfo | null;
}

export interface SyncStatus {
  state: "idle" | "syncing" | "stopping" | "paused" | "error";
  items_synced: number;
  items_total: number;
  /** Items processed in the current (or most recent) run only. `null`
   *  when no sync has been triggered through this server session yet. */
  new_items_synced?: number | null;
  /** ISO 8601 timestamp of the oldest indexed item, used to label how far
   *  back the corpus reaches ("past 3 months", "past 5 years"). `null`
   *  before anything is indexed. */
  oldest_item_date?: string | null;
  last_sync: string | null;
  error: string | null;
}

export interface ConnectRequest {
  path?: string;
  token?: string;
  code?: string;
  email?: string;
  password?: string;
  /** Non-secret connector configuration such as a weather location or RSS feeds. */
  config?: Record<string, unknown>;
  host?: string;
  port?: number;
  security?: 'tls' | 'starttls';
}

/** Response from POST /v1/connectors/{id}/connect.
 *  For OAuth connectors, pasting a Client ID / Secret pair only registers the
 *  app credentials; the backend returns `status: "oauth_required"` plus an
 *  `oauth_start` path the UI must open to run the browser consent flow that
 *  actually mints an access token (see issue #512). */
export interface ConnectResponse {
  connector_id: string;
  connected: boolean;
  status: "connected" | "pending" | "oauth_required" | "disconnected";
  oauth_start?: string;
  sync_status?: string | null;
}

export type WizardStep = "pick" | "connect" | "ingest" | "ready";

// Backward-compatible alias
export type SourceCard = ConnectorMeta;

export type ConnectorCategory = ConnectorMeta['category'];

export const SOURCE_CATALOG: ConnectorMeta[] = [
  // ── Upload / Paste ─────────────────────────────────────────────────
  {
    connector_id: 'upload',
    display_name: 'Upload / Paste',
    auth_type: 'filesystem',
    category: 'other',
    icon: 'FileUp',
    color: 'text-blue-400',
    description: 'Cole texto ou envie documentos',
    unitLabel: 'documents',
    steps: [
      { label: 'Cole texto ou envie arquivos (.txt, .md, .pdf, .docx, .csv) para adicioná-los à sua base de conhecimento.' },
    ],
    inputFields: [],
  },
  // ── Communication ──────────────────────────────────────────────────
  {
    // Unified Gmail card. Defaults to the IMAP (app-password) flow because
    // it needs no Google Cloud setup; the OAuth path is offered as an
    // "Advanced" disclosure rendered in DataSourcesPage.
    connector_id: 'gmail_imap',
    display_name: 'Gmail',
    auth_type: 'oauth',
    category: 'communication',
    icon: 'Mail',
    color: 'text-red-400',
    description: 'Mensagens e conversas de e-mail',
    unitLabel: 'emails',
    steps: [
      {
        label: 'Verifique se a verificação em duas etapas está ativada e gere uma senha de app de 16 caracteres (E-mail / Outro / "OpenJarvis"). Cole abaixo — pode ter espaços. Use a senha de app, não a senha normal do Gmail.',
        url: 'https://myaccount.google.com/apppasswords',
        urlLabel: 'Como gerar uma senha de app →',
      },
    ],
    troubleshooting: [
      "Não aparece \"Senhas de app\"? Ative primeiro a verificação em duas etapas.",
      "Usa Google Workspace? O administrador pode precisar liberar senhas de app para a sua organização.",
    ],
    inputFields: [
      { name: 'email', placeholder: 'voce@gmail.com', type: 'text' },
      { name: 'password', placeholder: 'Senha de app (xxxx xxxx xxxx xxxx)', type: 'password' },
    ],
  },
  {
    connector_id: 'imap',
    display_name: 'Email (IMAP)',
    auth_type: 'oauth',
    category: 'communication',
    icon: 'Mail',
    color: 'text-amber-400',
    description: 'Qualquer caixa de e-mail IMAP',
    unitLabel: 'emails',
    steps: [
      {
        label: 'Gere uma senha de app no seu provedor de e-mail (o IMAP precisa estar ativado) e digite seu e-mail e a senha de app. Provedores conhecidos são detectados automaticamente; para os outros, use as configurações opcionais de servidor.',
      },
    ],
    troubleshooting: [
      'A maioria dos provedores exige uma senha de app, e não sua senha normal.',
      'Use TLS para TLS implícito (normalmente porta 993) ou STARTTLS (normalmente porta 143).',
      'Por segurança, endereços de servidor privados, locais ou não públicos são recusados.',
    ],
    inputFields: [
      { name: 'email', placeholder: 'voce@exemplo.com', type: 'text' },
      { name: 'password', placeholder: 'Senha de app', type: 'password' },
      {
        name: 'host',
        placeholder: 'Servidor IMAP (opcional; detectado automaticamente)',
        type: 'text',
        required: false,
      },
      {
        name: 'port',
        placeholder: 'Porta (opcional; 993 ou 143)',
        type: 'number',
        required: false,
      },
      {
        name: 'security',
        placeholder: 'Segurança da conexão',
        type: 'select',
        defaultValue: 'tls',
        options: [
          { value: 'tls', label: 'TLS (normalmente porta 993)' },
          { value: 'starttls', label: 'STARTTLS (normalmente porta 143)' },
        ],
      },
    ],
  },
  {
    connector_id: 'slack',
    display_name: 'Slack',
    auth_type: 'oauth',
    category: 'communication',
    icon: 'Hash',
    color: 'text-purple-400',
    description: 'Lê as mensagens de todos os canais, canais privados, mensagens diretas e grupos a que você tem acesso',
    unitLabel: 'messages',
    steps: [
      {
        label: 'Acesse api.slack.com/apps e clique em "Create New App" → escolha "From scratch". Dê o nome "OpenJarvis" e escolha seu workspace',
        url: 'https://api.slack.com/apps',
        urlLabel: 'Abrir apps do Slack',
      },
      {
        label: 'Na barra lateral esquerda, clique em "OAuth & Permissions". Role até "User Token Scopes" (NÃO "Bot Token Scopes"). Clique em "Add an OAuth Scope" e adicione CADA um destes escopos, um por vez:',
      },
      {
        label: 'channels:history • channels:read • groups:history • groups:read • im:history • im:read • mpim:history • mpim:read • users:read',
      },
      {
        label: 'Na barra lateral esquerda, clique em "Install App" → "Install to Workspace" → "Allow". Depois de instalar, copie o "User OAuth Token" que aparece (começa com xoxp-, NÃO xoxb-)',
      },
      {
        label: 'Cole o token de usuário abaixo. A sincronização indexa todos os canais, canais privados, mensagens diretas e grupos a que você tem acesso — não precisa convidar nada para os canais',
      },
      {
        label: '(Opcional) Defina o ícone do app: na barra lateral esquerda, clique em "Basic Information" → role até "Display Information" → envie o logo do OpenJarvis',
        url: 'https://github.com/open-jarvis/OpenJarvis/blob/main/assets/openjarvis-slack-icon.jpg',
        urlLabel: 'Baixar ícone',
      },
    ],
    inputFields: [
      { name: 'token', placeholder: 'xoxp-...', type: 'password' },
    ],
  },
  {
    connector_id: 'notion',
    display_name: 'Notion',
    auth_type: 'oauth',
    category: 'documents',
    icon: 'FileText',
    color: 'text-gray-300',
    description: 'Páginas e bancos de dados',
    unitLabel: 'pages',
    steps: [
      {
        label: 'Acesse notion.so/profile/integrations → clique em "+ New integration". Dê o nome "OpenJarvis", escolha seu workspace e clique em Submit',
        url: 'https://www.notion.so/profile/integrations',
        urlLabel: 'Abrir integrações do Notion',
      },
      {
        label: 'Copie o "Internal Integration Secret" (começa com ntn_) e cole abaixo',
      },
      {
        label: 'Para compartilhar TODAS as páginas de uma vez: abra uma página de nível superior → clique em "..." (canto superior direito) → "Connections" → "Add connections" → busque "OpenJarvis" → clique nele. Isso compartilha a página e todas as subpáginas. Repita em cada página de nível superior para compartilhar o workspace inteiro',
      },
      {
        label: 'Dica: se você tem uma única página principal com tudo dentro, basta compartilhar essa página que todas as subpáginas vão junto',
      },
    ],
    inputFields: [
      { name: 'token', placeholder: 'ntn_...', type: 'password' },
    ],
  },
  {
    connector_id: 'granola',
    display_name: 'Granola',
    auth_type: 'oauth',
    category: 'documents',
    icon: 'Mic',
    color: 'text-amber-400',
    description: 'Notas de reunião com IA',
    unitLabel: 'meeting notes',
    steps: [
      { label: 'Abra o app Granola. Clique na engrenagem (Settings) no canto inferior esquerdo e depois em "API"' },
      { label: 'Clique em "Generate API Key" (ou copie sua chave atual). Cole a chave abaixo' },
    ],
    inputFields: [
      { name: 'token', placeholder: 'grn_...', type: 'password' },
    ],
  },
  {
    connector_id: 'imessage',
    display_name: 'iMessage',
    auth_type: 'local',
    category: 'communication',
    icon: 'MessageSquare',
    color: 'text-green-400',
    description: 'Histórico do app Mensagens do macOS',
    unitLabel: 'messages',
    steps: [
      {
        label: 'Abra o menu Apple () → Ajustes do Sistema → Privacidade e Segurança (na barra lateral) → role para baixo e clique em "Acesso Total ao Disco"',
      },
      {
        label: 'Clique no botão "+" embaixo da lista. Vá em Aplicativos → Utilitários → selecione "Terminal.app" (ou iTerm2/Warp, se usar). Se usar o app para desktop, adicione também o "OpenJarvis.app" em Aplicativos',
      },
      {
        label: 'Ligue a chave ao lado de cada app adicionado. Feche e abra o Terminal de novo (ou reinicie o Jarvis). As mensagens serão detectadas automaticamente — sem precisar de senha',
      },
    ],
  },
  // ── Documents ──────────────────────────────────────────────────────
  {
    connector_id: 'obsidian',
    display_name: 'Obsidian',
    auth_type: 'filesystem',
    category: 'documents',
    icon: 'FolderOpen',
    color: 'text-purple-300',
    description: 'Cofre de Markdown',
    unitLabel: 'notes',
    steps: [
      {
        label: 'Descubra o caminho do cofre: abra o Obsidian → clique no nome do cofre no canto inferior esquerdo → "Manage Vaults" → veja o caminho embaixo do nome. No macOS costuma ser ~/Documents/MeuCofre ou ~/Library/Mobile Documents/iCloud~md~obsidian/Documents/MeuCofre',
      },
      {
        label: 'Outra forma: abra o Finder → vá até a pasta do cofre (ela tem uma pasta oculta .obsidian). Clique com o botão direito na pasta → "Copiar como Nome de Caminho" para pegar o caminho completo',
      },
      {
        label: 'Cole o caminho completo abaixo. O Jarvis vai indexar todos os arquivos .md do cofre',
      },
    ],
    inputFields: [
      { name: 'path', placeholder: '/Users/you/Documents/MyVault', type: 'text' },
    ],
  },
  {
    connector_id: 'gdrive',
    display_name: 'Google Drive',
    auth_type: 'oauth',
    category: 'documents',
    icon: 'FolderOpen',
    color: 'text-blue-400',
    description: 'Documentos, planilhas e arquivos',
    unitLabel: 'files',
    steps: [
      {
        label: 'Acesse o Google Cloud Console → crie um projeto (ou escolha um existente). Pode ter qualquer nome (ex.: "OpenJarvis")',
        url: 'https://console.cloud.google.com/projectcreate',
        urlLabel: 'Criar projeto',
      },
      {
        label: 'Ative a API do Google Drive: clique no link abaixo, confira se seu projeto está selecionado no topo e clique em "Ativar"',
        url: 'https://console.cloud.google.com/apis/library/drive.googleapis.com',
        urlLabel: 'Ativar API do Drive',
      },
      {
        label: 'Crie credenciais OAuth: vá em Credenciais (link abaixo) → clique em "+ Criar credenciais" → escolha "ID do cliente OAuth" → Tipo de aplicativo: "Aplicativo da Web". Em "URIs de redirecionamento autorizados", adicione o endereço de retorno deste servidor (ex.: http://localhost:8000/v1/connectors/gdrive/oauth/callback — use o endereço e a porta do seu servidor do Jarvis) → clique em "Criar".',
        url: 'https://console.cloud.google.com/apis/credentials',
        urlLabel: 'Abrir credenciais',
      },
      {
        label: 'Uma janela vai mostrar o ID do cliente e a chave secreta. Copie os dois, cole abaixo e clique em Conectar — uma janela de login do Google abre para concluir a autorização. (Se fechar a janela sem copiar, clique no ícone de download ao lado do seu cliente OAuth para vê-los de novo.)',
      },
    ],
    inputFields: [
      { name: 'email', placeholder: 'ID do cliente (ex.: 123456-abc.apps.googleusercontent.com)', type: 'text' },
      { name: 'password', placeholder: 'Chave secreta do cliente', type: 'password' },
    ],
  },
  // ── PIM (Calendar, Contacts) ───────────────────────────────────────
  {
    connector_id: 'gcalendar',
    display_name: 'Google Calendar',
    auth_type: 'oauth',
    category: 'pim',
    icon: 'Calendar',
    color: 'text-blue-400',
    description: 'Eventos e reuniões',
    unitLabel: 'events',
    steps: [
      {
        label: 'Acesse o Google Cloud Console → use o mesmo projeto do Google Drive (ou crie outro)',
        url: 'https://console.cloud.google.com/projectcreate',
        urlLabel: 'Abrir console',
      },
      {
        label: 'Ative a API do Google Agenda: clique no link abaixo, selecione seu projeto e clique em "Ativar"',
        url: 'https://console.cloud.google.com/apis/library/calendar-json.googleapis.com',
        urlLabel: 'Ativar API do Agenda',
      },
      {
        label: 'Vá em Credenciais → "+ Criar credenciais" → "ID do cliente OAuth" → Tipo de aplicativo: "App para computador" → "Criar". Copie o ID do cliente e a chave secreta',
        url: 'https://console.cloud.google.com/apis/credentials',
        urlLabel: 'Abrir credenciais',
      },
      {
        label: 'Cole o ID do cliente e a chave secreta abaixo (dá para reusar o mesmo cliente OAuth do Google Drive se as duas APIs estiverem no mesmo projeto)',
      },
    ],
    inputFields: [
      { name: 'email', placeholder: 'ID do cliente', type: 'text' },
      { name: 'password', placeholder: 'Chave secreta do cliente', type: 'password' },
    ],
  },
  {
    connector_id: 'gcontacts',
    display_name: 'Google Contacts',
    auth_type: 'oauth',
    category: 'pim',
    icon: 'Users',
    color: 'text-blue-400',
    description: 'Pessoas e contatos',
    unitLabel: 'contacts',
    steps: [
      {
        label: 'Acesse o Google Cloud Console → use o mesmo projeto do Google Drive (ou crie outro)',
        url: 'https://console.cloud.google.com/projectcreate',
        urlLabel: 'Abrir console',
      },
      {
        label: 'Ative a People API: clique no link abaixo, selecione seu projeto e clique em "Ativar"',
        url: 'https://console.cloud.google.com/apis/library/people.googleapis.com',
        urlLabel: 'Ativar People API',
      },
      {
        label: 'Vá em Credenciais → "+ Criar credenciais" → "ID do cliente OAuth" → Tipo de aplicativo: "App para computador" → "Criar". Copie o ID do cliente e a chave secreta',
        url: 'https://console.cloud.google.com/apis/credentials',
        urlLabel: 'Abrir credenciais',
      },
      {
        label: 'Cole o ID do cliente e a chave secreta abaixo',
      },
    ],
    inputFields: [
      { name: 'email', placeholder: 'ID do cliente', type: 'text' },
      { name: 'password', placeholder: 'Chave secreta do cliente', type: 'password' },
    ],
  },
  {
    connector_id: 'apple_notes',
    display_name: 'Apple Notes',
    auth_type: 'local',
    category: 'documents',
    icon: 'FileText',
    color: 'text-yellow-400',
    description: 'App Notas do macOS',
    unitLabel: 'notes',
    steps: [
      {
        label: 'Abra o menu Apple () → Ajustes do Sistema → Privacidade e Segurança (na barra lateral) → role para baixo e clique em "Acesso Total ao Disco"',
      },
      {
        label: 'Clique no botão "+" embaixo da lista. Vá em Aplicativos → Utilitários → selecione "Terminal.app" (ou iTerm2/Warp, se usar). Se usar o app para desktop, adicione também o "OpenJarvis.app" em Aplicativos',
      },
      {
        label: 'Ligue a chave ao lado de cada app adicionado. Feche e abra o Terminal de novo (ou reinicie o Jarvis). As notas serão detectadas automaticamente — sem precisar de senha',
      },
    ],
  },
  {
    connector_id: 'apple_contacts',
    display_name: 'Apple Contacts',
    auth_type: 'local',
    category: 'pim',
    icon: 'Users',
    color: 'text-orange-400',
    description: 'App Contatos do macOS',
    unitLabel: 'contacts',
    steps: [
      {
        label: 'Abra o menu Apple () → Ajustes do Sistema → Privacidade e Segurança (na barra lateral) → role para baixo e clique em "Acesso Total ao Disco"',
      },
      {
        label: 'Clique no botão "+" embaixo da lista. Vá em Aplicativos → Utilitários → selecione "Terminal.app" (ou iTerm2/Warp, se usar). Se usar o app para desktop, adicione também o "OpenJarvis.app" em Aplicativos',
      },
      {
        label: 'Ligue a chave ao lado de cada app adicionado. Feche e abra o Terminal de novo (ou reinicie o Jarvis). Os contatos serão detectados automaticamente — sem precisar de senha',
      },
    ],
  },
  {
    connector_id: 'outlook',
    display_name: 'Outlook',
    auth_type: 'oauth',
    category: 'communication',
    icon: 'Mail',
    color: 'text-blue-400',
    description: 'E-mail e calendário da Microsoft',
    unitLabel: 'emails',
    steps: [
      {
        label: 'Acesse o Portal do Azure → Registros de aplicativo → clique em "+ Novo registro". Dê o nome "OpenJarvis", escolha "Contas somente neste diretório organizacional" e clique em Registrar',
        url: 'https://portal.azure.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade',
        urlLabel: 'Abrir registros de app do Azure',
      },
      {
        label: 'Na barra lateral esquerda, clique em "Permissões de API" → "Adicionar uma permissão" → "Microsoft Graph" → "Permissões delegadas" → busque e marque "Mail.Read" → clique em "Adicionar permissões"',
      },
      {
        label: 'Na barra lateral esquerda, clique em "Certificados e segredos" → "Novo segredo do cliente" → defina uma descrição e a validade → clique em "Adicionar" → copie o "Valor" na hora (ele não aparece de novo)',
      },
      {
        label: 'Vá em "Visão geral" na barra lateral e copie o "ID do aplicativo (cliente)". Cole o ID e o segredo do cliente abaixo',
      },
    ],
    inputFields: [
      { name: 'email', placeholder: 'ID do aplicativo (cliente)', type: 'text' },
      { name: 'password', placeholder: 'Valor do segredo do cliente', type: 'password' },
    ],
  },
  {
    connector_id: 'dropbox',
    display_name: 'Dropbox',
    auth_type: 'oauth',
    category: 'documents',
    icon: 'FolderOpen',
    color: 'text-blue-300',
    description: 'Armazenamento de arquivos na nuvem',
    unitLabel: 'files',
    steps: [
      {
        label: 'Acesse o Dropbox App Console e clique em "Create app". Escolha "Scoped access" → "Full Dropbox" → dê um nome (ex.: "OpenJarvis") → clique em "Create app"',
        url: 'https://www.dropbox.com/developers/apps/create',
        urlLabel: 'Abrir console de apps do Dropbox',
      },
      {
        label: 'Clique na aba "Permissions" no topo. Marque "files.metadata.read" e "files.content.read" → clique em "Submit" embaixo para salvar',
      },
      {
        label: 'Volte para a aba "Settings". Em "OAuth 2", procure "Generated access token" e clique em "Generate". Copie o token e cole abaixo',
      },
    ],
    inputFields: [
      { name: 'token', placeholder: 'Token de acesso (sl.u...)', type: 'password' },
    ],
  },
  {
    connector_id: 'whatsapp',
    display_name: 'WhatsApp',
    auth_type: 'oauth',
    category: 'communication',
    icon: 'MessageSquare',
    color: 'text-green-400',
    description: 'Mensagens do WhatsApp (Meta Cloud API)',
    unitLabel: 'messages',
    steps: [
      {
        label: 'Acesse o Meta for Developers → clique em "Criar app" → escolha o tipo "Empresa" → preencha os dados do app e clique em "Criar app"',
        url: 'https://developers.facebook.com/apps/',
        urlLabel: 'Abrir portal de desenvolvedores da Meta',
      },
      {
        label: 'No painel do app, procure "WhatsApp" e clique em "Configurar". Siga as instruções para adicionar um número de teste do WhatsApp. Vá em "Configuração da API" e copie o token de acesso temporário',
      },
      {
        label: 'Copie o "ID do número de telefone" (na página Configuração da API) e o token de acesso. Cole abaixo separados por dois-pontos — ex.: 123456789:EAABx...',
      },
    ],
    inputFields: [
      { name: 'token', placeholder: 'ID do número:Token de acesso', type: 'password' },
    ],
  },
];
