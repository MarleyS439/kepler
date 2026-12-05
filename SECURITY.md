# Política de Segurança

## Como reportar uma vulnerabilidade

Se você encontrar um problema de segurança no **Kepler** (por exemplo, contorno das travas de arquivos/comandos, falhas no proxy local de URLs, exposição de credenciais ou execução indevida):

- **Não** abra uma issue pública com detalhes de exploração.
- Envie o relato de forma privada usando o recurso **Private Vulnerability Reporting** (Security Advisories) no repositório `MarleyS439/kepler` no GitHub.

## Garantias de projeto

- **Áudio e IA locais:** microfone, transcrição (Faster-Whisper), voz (Piper, em processo separado) e modelo de linguagem (Ollama) rodam localmente. Nenhuma gravação de voz sai do computador.
- **Autorização explícita:** ações destrutivas ou sensíveis exigem confirmação digitada ou clicada — nunca por voz — e recusam por padrão.
- **Proteção contra vazamento e SSRF:** arquivos de chaves e `.env` são bloqueados; URLs de rede interna são barradas pelo proxy local antes da conexão; comandos destrutivos são bloqueados.
- **Credenciais e dados locais:** configurações, notas, logs de auditoria (`~/.voice_assistant/audit.log`), chave opcional do Gemini e credenciais de aplicativo do Nextcloud permanecem apenas no diretório local do usuário.
- **Modo offline:** `/offline` (ou `--offline-mode`) desliga todas as habilidades que usam a internet.
