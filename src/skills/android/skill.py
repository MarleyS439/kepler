"""
Habilidade Android: envia links, texto para a área de transferência e notificações do PC para o celular conectado.
"""

from typing import Any

from skills.base import Skill
from ui.remote import remote_gateway


class AndroidSkill(Skill):
    """Ponte Desktop -> Android via gateway WebSocket pareado."""

    @property
    def name(self) -> str:
        return "android"

    def available(self) -> bool:
        return remote_gateway.connected_count() > 0

    @property
    def unavailable_reason(self) -> str:
        return "Nenhum aplicativo Android do Kepler está conectado no momento (use /remote para parear)."

    @property
    def description(self) -> str:
        return "Controla o celular Android conectado: abre links (open_url), copia texto (clipboard), envia notificação (notify) e checa conexão (status)."

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["open_url", "clipboard", "notify", "status"],
                    "description": "Ação a executar no celular conectado.",
                },
                "value": {"type": "string", "description": "URL, texto para copiar ou mensagem da notificação."},
                "title": {"type": "string", "description": "Título da notificação (quando action='notify')."},
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        action = str(kwargs.get("action") or "status").strip().lower()
        count = remote_gateway.connected_count()
        if action == "status":
            return f"{count} aparelho(s) Android conectado(s) ao Kepler." if count else self.unavailable_reason
        if not count:
            return self.unavailable_reason
        value = str(kwargs.get("value") or kwargs.get("url") or kwargs.get("text") or "").strip()
        title = str(kwargs.get("title") or "").strip()
        if not value:
            return "Informe o conteúdo/endereço em 'value' para enviar ao celular."
        res = remote_gateway.send_device_action(action, value, title=title)
        if not res:
            return "O celular não respondeu a tempo."
        return str(res.get("detail") or ("Executado no celular." if res.get("ok") else "Falha no celular."))
