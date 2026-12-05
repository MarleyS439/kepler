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
        title: "Gerar imagens"
    }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            text: page.details.images ? `Cloudflare (FLUX.1), conta ${page.details.images}` : "Pollinations, sem conta"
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
