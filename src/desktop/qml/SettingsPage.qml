// Configurações: só as categorias, com o estado de cada uma num resumo. Os ajustes ficam nas páginas de cada categoria.
import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var details: backend.details
    readonly property var current: backend.state
    readonly property var memory: details.memory ?? ({})
    readonly property var brain: (details.brains ?? []).find(item => item.name === details.brain)
    readonly property var version: details.version ?? ({})

    function open(name: string) {
        applicationWindow().pageStack.push(Qt.resolvedUrl(`Settings${name}.qml`));
    }

    // Partes vazias somem do resumo: "Texto · espera “Kepler”"
    function summary(parts: var): string {
        return parts.filter(part => !!part).join(" · ");
    }

    title: "Configurações"
    Component.onCompleted: backend.loadDetails()

    FormCard.FormHeader {
        title: "Conversa"
    }
    FormCard.FormCard {
        FormCard.FormButtonDelegate {
            text: "Voz e fala"
            icon.name: "audio-input-microphone"
            description: page.summary([
                { texto: "Digitar e ler", hibrido: "Digitar e ouvir", voz: "Falar e ouvir" }[page.current.mode],
                page.current.wake ? `espera você chamar “${page.current.wake_word ?? "Kepler"}”` : ""
            ])
            onClicked: page.open("Voice")
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Memória"
            icon.name: "view-history"
            description: page.details.conversations_enabled === false
                ? "Aprendizado desligado"
                : page.summary([
                    (page.memory.facts ?? []).length === 1 ? "1 anotação sobre você" : `${(page.memory.facts ?? []).length} anotações sobre você`,
                    (page.details.preferences ?? []).length === 1 ? "1 preferência"
                        : (page.details.preferences ?? []).length > 1 ? `${page.details.preferences.length} preferências` : "",
                    `${page.memory.turns ?? 0} conversas lembradas`
                ])
            onClicked: page.open("Memory")
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Você e o assistente"
            icon.name: "user-identity"
            description: page.summary([page.details.profile?.name ? `Você: ${page.details.profile.name}` : "Seu nome e e-mail",
                                       `assistente: ${page.current.name ?? "Kepler"}`,
                                       (page.details.instructions ?? "").length ? "instruções personalizadas" : ""])
            onClicked: page.open("Assistant")
        }
    }

    FormCard.FormHeader {
        title: "Inteligência"
    }
    FormCard.FormCard {
        FormCard.FormButtonDelegate {
            text: "Quem responde"
            icon.name: "im-user-online"
            description: page.summary([
                page.brain
                    ? `${page.brain.label}: ${page.brain.model}`
                    : "Modelo local, no computador e privado",
                page.details.engine === "antigravity" ? "Antigravity SDK" : "Motor Kepler",
                page.brain?.paused ? "falhou, o local está respondendo" : ""
            ])
            onClicked: page.open("Brain")
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Modelo local"
            icon.name: "computer"
            description: page.summary([
                page.current.local_model || page.current.model,
                { economico: "econômico", equilibrado: "equilibrado", maximo: "máximo" }[page.details.cpu],
                page.details.local_backend !== "llamafile" && page.details.thinking ? "raciocina antes" : ""
            ])
            onClicked: page.open("Model")
        }
    }

    FormCard.FormHeader {
        title: "Conexões"
    }
    FormCard.FormCard {
        FormCard.FormButtonDelegate {
            text: "Internet e integrações"
            icon.name: page.current.offline ? "network-disconnect" : "network-connect"
            description: page.summary([
                page.current.offline ? "Sem internet" : "",
                page.details.ktasks ? "KTasks" : "",
                page.details.remote ? "Kepler App" : "",
                (page.details.mcp ?? []).length ? `${page.details.mcp.length} servidores MCP` : "",
                page.current.offline || page.details.ktasks || page.details.remote || (page.details.mcp ?? []).length ? "" : "Internet ligada, nenhuma integração"
            ])
            onClicked: page.open("Connections")
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Gerar imagens"
            icon.name: "viewimage"
            description: page.details.images ? "Cloudflare (FLUX.1), com a sua conta" : "Pollinations, sem conta"
            onClicked: page.open("Images")
        }
    }

    FormCard.FormHeader {
        title: "Sistema"
    }
    FormCard.FormCard {
        FormCard.FormButtonDelegate {
            text: "Janela e bandeja"
            icon.name: "window"
            description: page.summary([
                backend.keepInTray ? "Fica na bandeja ao fechar" : "Fecha de vez",
                backend.autostart ? "inicia com o computador" : ""
            ])
            onClicked: page.open("Window")
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Funcionamento e avaliações"
            icon.name: "office-chart-bar"
            description: "Histórico de avaliações e desempenho das habilidades"
            onClicked: applicationWindow().pageStack.push(Qt.resolvedUrl("FeedbackPage.qml"))
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Sobre o Kepler"
            icon.name: "help-about"
            description: page.summary([
                page.version.label ?? Qt.application.version,
                page.version.commit ? `commit ${page.version.commit}` : ""
            ])
            onClicked: page.open("About")
        }
    }
}
