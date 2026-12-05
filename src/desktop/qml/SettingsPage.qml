// Configurações do assistente, da voz, do modelo e da janela.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var details: backend.details

    function labels(items: var): var {
        const titles = { economico: "Econômico", equilibrado: "Equilibrado", maximo: "Máximo", base: "Básica", small: "Precisa" };
        return (items ?? []).map(item => ({ name: item.name, text: `${titles[item.name] ?? item.name}: ${item.text}` }));
    }

    title: "Configurações"
    Component.onCompleted: backend.loadDetails()

    FormCard.FormHeader {
        title: "Voz"
    }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: `Esperar eu chamar “${backend.state.wake_word ?? "Kepler"}”`
            description: "Funciona também com a janela fechada, pela bandeja. O áudio não sai do computador"
            checked: backend.state.wake
            onToggled: backend.command(`/wake ${checked ? "on" : "off"}`)
        }
        FormCard.FormSwitchDelegate {
            text: "Mostrar o balão de voz"
            description: "No canto da tela, o que foi ouvido e a resposta, quando a janela está fechada"
            checked: backend.showBalloon
            onToggled: backend.showBalloon = checked
        }
        FormCard.FormComboBoxDelegate {
            readonly property var modes: [
                { name: "texto", text: "Texto: digitar e ler" }, { name: "hibrido", text: "Híbrido: digitar e ouvir" }, { name: "voz", text: "Voz: falar e ouvir" }
            ]
            text: "Como conversar"
            model: modes
            textRole: "text"
            valueRole: "name"
            currentIndex: modes.findIndex(mode => mode.name === backend.state.mode)
            onActivated: index => backend.command(`/${modes[index].name}`)
        }
        FormCard.FormComboBoxDelegate {
            readonly property var items: page.labels(page.details.whisper_models)
            text: "Transcrição da fala"
            model: items
            textRole: "text"
            valueRole: "name"
            currentIndex: items.findIndex(item => item.name === page.details.whisper)
            onActivated: index => backend.command(`/transcricao ${items[index].name}`)
        }
    }

    FormCard.FormHeader {
        title: "Cérebro"
    }
    FormCard.FormCard {
        FormCard.FormComboBoxDelegate {
            id: brainChoice

            readonly property var items: [{ name: "local", text: "Modelo local (no computador, privado)" }].concat(
                (page.details.brains ?? []).filter(item => item.configured).map(item => ({
                    name: item.name, text: `${item.label}: ${item.model} (${item.free ? "cota gratuita" : "pago"})` })))
            text: "Quem responde"
            description: page.details.brain && page.details.brain !== "local"
                ? "As conversas vão para o serviço escolhido. O modelo local fica de reserva e volta no modo offline"
                : "Para usar o Gemini, o Claude ou o GPT, ponha a sua chave abaixo"
            model: items
            textRole: "text"
            valueRole: "name"
            currentIndex: Math.max(0, items.findIndex(item => item.name === (page.details.brain ?? "local")))
            onActivated: index => backend.command(`/cerebro ${items[index].name}`)
        }
        FormCard.FormTextDelegate {
            readonly property var failing: (page.details.brains ?? []).find(item => item.name === page.details.brain && item.paused)

            visible: !!failing
            text: failing ? `O ${failing.label} falhou: o modelo local está respondendo` : ""
            description: failing ? `${failing.paused}. Ele volta a ser tentado em alguns minutos` : ""
            icon.name: "dialog-warning"
        }
        FormCard.FormTextDelegate {
            visible: page.details.wallet === false
            text: "O KWallet não está disponível"
            description: "Sem ele, as chaves não podem ser guardadas. Ative a carteira em Configurações do sistema → KWallet"
            icon.name: "dialog-warning"
        }
        Repeater {
            model: page.details.brains ?? []

            delegate: ColumnLayout {
                id: brainEntry

                required property var modelData
                readonly property var attempt: backend.brainKeys[modelData.name] ?? ({})
                readonly property bool pending: attempt.pending === true

                Layout.fillWidth: true
                spacing: 0

                FormCard.FormDelegateSeparator {}

                // Com chave: de onde ela vem, o modelo e como remover
                FormCard.FormTextDelegate {
                    visible: modelData.configured
                    text: modelData.source === "env"
                        ? `Chave do ${modelData.label} lida da variável ${modelData.env}`
                        : `Chave do ${modelData.label} guardada no KWallet`
                    description: modelData.source === "env"
                        ? `Termina em ${modelData.hint}. Para trocar, mude a variável de ambiente`
                        : `Termina em ${modelData.hint} · pasta “Kepler” da carteira`
                    icon.name: "security-high"
                }
                FormCard.FormComboBoxDelegate {
                    readonly property var choices: modelData.models.length > 0 ? modelData.models : [modelData.model]

                    visible: modelData.configured
                    text: `Modelo do ${modelData.label}`
                    description: modelData.models_loading
                        ? "Lendo os modelos da sua conta…"
                        : modelData.models.length > 0
                            ? (modelData.free ? "Modelos maiores gastam a cota mais rápido" : "Modelos maiores custam mais por mensagem")
                            : "Não consegui ler os modelos da conta; fica o atual"
                    enabled: modelData.models.length > 1
                    model: choices
                    currentIndex: Math.max(0, choices.indexOf(modelData.model))
                    onActivated: index => {
                        if (choices[index] !== modelData.model)
                            backend.setBrainModel(modelData.name, choices[index]);
                    }
                }
                FormCard.FormButtonDelegate {
                    visible: modelData.configured && modelData.source !== "env"
                    text: `Remover a chave do ${modelData.label}`
                    description: "Apaga do KWallet; se ele estiver respondendo, volta o modelo local"
                    icon.name: "edit-delete"
                    onClicked: backend.forgetBrainKey(modelData.name)
                }

                // Sem chave: campo, conferência e o resultado
                FormCard.FormTextFieldDelegate {
                    id: brainKey

                    visible: !modelData.configured
                    enabled: !brainEntry.pending
                    label: `Chave do ${modelData.label} (${modelData.company})`
                    placeholderText: modelData.free ? "Tem cota gratuita" : "Pago: cada mensagem é cobrada na sua conta"
                    echoMode: TextInput.Password
                    onAccepted: if (text.length > 0) { backend.saveBrainKey(modelData.name, text); text = ""; }
                }
                FormCard.AbstractFormDelegate {
                    visible: !modelData.configured && brainEntry.pending
                    background: null
                    contentItem: RowLayout {
                        spacing: Kirigami.Units.largeSpacing

                        Pulse {
                            implicitWidth: Kirigami.Units.iconSizes.medium
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0

                            QQC2.Label {
                                Layout.fillWidth: true
                                text: "Conferindo a chave e gravando no KWallet…"
                                wrapMode: Text.Wrap
                            }
                            QQC2.Label {
                                Layout.fillWidth: true
                                text: "Se a carteira estiver fechada, o KDE pede a senha dela"
                                font: Kirigami.Theme.smallFont
                                color: Kirigami.Theme.disabledTextColor
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                }
                FormCard.FormButtonDelegate {
                    visible: !modelData.configured && !brainEntry.pending
                    text: "Conferir e guardar no KWallet"
                    description: `Crie a chave em ${modelData.keys_url}`
                    icon.name: "document-save"
                    enabled: brainKey.text.length > 0 && page.details.wallet !== false
                    onClicked: {
                        backend.saveBrainKey(modelData.name, brainKey.text);
                        brainKey.text = "";
                    }
                }
                Kirigami.InlineMessage {
                    Layout.fillWidth: true
                    Layout.margins: Kirigami.Units.smallSpacing
                    visible: !brainEntry.pending && !!brainEntry.attempt.text
                    type: brainEntry.attempt.ok ? Kirigami.MessageType.Positive : Kirigami.MessageType.Error
                    text: brainEntry.attempt.text ?? ""
                }
            }
        }
    }

    FormCard.FormHeader {
        title: "Modelo de IA"
    }
    FormCard.FormCard {
        FormCard.FormComboBoxDelegate {
            readonly property var items: (page.details.models ?? []).map(item => ({ name: item.name, text: `${item.name} (${item.size})` }))
            text: "Modelo"
            description: items.length > 0 ? "Modelos menores usam menos memória e CPU" : "O Ollama não está respondendo"
            enabled: items.length > 0
            model: items
            textRole: "text"
            valueRole: "name"
            currentIndex: items.findIndex(item => item.name === backend.state.model)
            onActivated: index => backend.command(`/modelo ${items[index].name}`)
        }
        FormCard.FormComboBoxDelegate {
            readonly property var items: page.labels(page.details.cpu_profiles)
            text: "Uso do processador"
            model: items
            textRole: "text"
            valueRole: "name"
            currentIndex: items.findIndex(item => item.name === page.details.cpu)
            onActivated: index => backend.command(`/desempenho ${items[index].name}`)
        }
        FormCard.FormSwitchDelegate {
            text: "Raciocinar antes de responder"
            description: page.details.thinking_supported
                ? "Acerta mais em problemas difíceis, mas cada resposta pode levar de dezenas de segundos a minutos"
                : "O modelo atual não tem esse modo; vale para modelos como o qwen3"
            checked: page.details.thinking ?? false
            onToggled: backend.command(`/pensar ${checked ? "on" : "off"}`)
        }
        FormCard.FormSwitchDelegate {
            text: "Trabalhar sem internet"
            description: "Bloqueia pesquisa, mapas, clima, Nextcloud e Gemini"
            checked: backend.state.offline
            onToggled: backend.command(checked ? "/offline" : "/online")
        }
    }

    FormCard.FormHeader {
        title: "Integrações"
    }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: "KTasks: tarefas, rotina e agenda"
            description: page.details.ktasks_found === false
                ? "O KTasks não foi encontrado neste computador"
                : "Responde “como está meu dia?” e cria tarefas no KTasks. O diário fica de fora"
            enabled: page.details.ktasks_found !== false || checked
            checked: page.details.ktasks ?? false
            onToggled: backend.command(`/ktasks ${checked ? "on" : "off"}`)
        }
    }

    FormCard.FormHeader {
        title: "Servidores MCP"
    }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            visible: (page.details.mcp ?? []).length === 0
            text: page.details.mcp_error ? "O mcp.json tem um erro" : "Nenhum servidor configurado"
            description: page.details.mcp_error || "Ferramentas de outros programas (arquivos, GitHub, bancos de dados…) viram habilidades. Mesmo formato do Claude Desktop"
        }
        Repeater {
            model: page.details.mcp ?? []

            delegate: FormCard.FormTextDelegate {
                required property var modelData

                text: modelData.name
                description: modelData.ok ? `${modelData.tools} ferramentas` : (modelData.error || "Conectando…")
                icon.name: modelData.ok ? "network-connect" : "network-disconnect"
            }
        }
        FormCard.FormButtonDelegate {
            text: "Editar mcp.json"
            icon.name: "document-edit"
            onClicked: backend.command("/mcp editar")
        }
        FormCard.FormButtonDelegate {
            text: "Reconectar"
            icon.name: "view-refresh"
            onClicked: backend.command("/mcp recarregar")
        }
    }

    FormCard.FormHeader {
        title: "Gerar imagens"
    }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            text: page.details.images ? `Cloudflare (FLUX.1), conta ${page.details.images}` : "Pollinations, sem conta"
            icon.name: page.details.images ? "security-high" : ""
            description: page.details.images
                ? (page.details.images_quota || "Melhor qualidade, de graça até a cota do dia") + " O Pollinations fica de reserva."
                : "Funciona sem cadastro, mas uma imagem a cada 45 s, até 768×768 e com a marca dele. A Cloudflare é gratuita e bem melhor: veja o README"
        }
        FormCard.FormTextFieldDelegate {
            id: imageAccount
            visible: !page.details.images
            label: "ID da conta da Cloudflare"
            placeholderText: "32 letras e números"
        }
        FormCard.FormTextFieldDelegate {
            id: imageToken
            visible: !page.details.images
            label: "Token do Workers AI"
            echoMode: TextInput.Password
        }
        FormCard.FormButtonDelegate {
            visible: !page.details.images
            text: "Conferir e salvar"
            icon.name: "document-save"
            enabled: imageAccount.text.length > 0 && imageToken.text.length > 0
            onClicked: {
                backend.saveImageAccount(imageAccount.text, imageToken.text);
                imageToken.text = "";
            }
        }
        FormCard.FormButtonDelegate {
            visible: !!page.details.images
            text: "Remover a conta da Cloudflare"
            icon.name: "edit-delete"
            onClicked: backend.command("/imagens sair")
        }
    }

    FormCard.FormHeader {
        title: "Janela e bandeja"
    }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: "Continuar na bandeja ao fechar a janela"
            description: "Para encerrar de vez, use Sair no ícone da bandeja"
            checked: backend.keepInTray
            onToggled: backend.keepInTray = checked
        }
        FormCard.FormSwitchDelegate {
            text: "Iniciar com o computador"
            description: "Só na bandeja. O modelo de IA só vai para a memória quando você usar"
            checked: backend.autostart
            onToggled: backend.autostart = checked
        }
    }

    FormCard.FormHeader {
        title: "Assistente"
    }
    FormCard.FormCard {
        FormCard.FormTextFieldDelegate {
            id: assistantName
            label: "Nome"
            description: "A palavra de ativação só muda se houver um detector treinado para o nome novo"
            text: backend.state.name
            maximumLength: 24
            onAccepted: backend.command(`/nome ${text.trim()}`)
        }
        FormCard.FormButtonDelegate {
            visible: assistantName.text.trim() !== backend.state.name
            text: "Salvar o nome"
            icon.name: "document-save"
            onClicked: backend.command(`/nome ${assistantName.text.trim()}`)
        }
        FormCard.FormButtonDelegate {
            text: "Abrir a pasta dos seus dados"
            description: "Notas, conversas salvas, capturas de tela e o registro das ações sensíveis"
            icon.name: "folder-open"
            onClicked: backend.openDataFolder()
        }
    }
}
