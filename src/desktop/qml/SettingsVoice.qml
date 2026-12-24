// Configurações › Voz e fala: como conversar, a palavra de ativação e o balão.
import QtQuick
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var details: backend.details

    title: "Voz e fala"

    FormCard.FormHeader {
        title: "Como conversar"
    }
    FormCard.FormCard {
        FormCard.FormComboBoxDelegate {
            readonly property var modes: [
                { name: "texto", text: "Texto: digitar e ler" }, { name: "hibrido", text: "Híbrido: digitar e ouvir" }, { name: "voz", text: "Voz: falar e ouvir" }
            ]
            text: "Modo"
            model: modes
            textRole: "text"
            valueRole: "name"
            currentIndex: modes.findIndex(mode => mode.name === backend.state.mode)
            onActivated: index => backend.command(`/${modes[index].name}`)
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormComboBoxDelegate {
            readonly property var items: (page.details.whisper_models ?? []).map(item => ({
                name: item.name, text: `${{ base: "Básica", small: "Precisa" }[item.name] ?? item.name}: ${item.text}` }))
            text: "Transcrição da fala"
            model: items
            textRole: "text"
            valueRole: "name"
            currentIndex: items.findIndex(item => item.name === page.details.whisper)
            onActivated: index => backend.command(`/transcription ${items[index].name}`)
        }
    }

    FormCard.FormHeader {
        title: "Com a janela fechada"
    }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: `Esperar eu chamar “${backend.state.wake_word ?? "Kepler"}”`
            description: "Funciona pela bandeja. O áudio não sai do computador"
            checked: backend.state.wake
            onToggled: backend.command(`/wake ${checked ? "on" : "off"}`)
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: "Mostrar o balão de voz"
            description: "No canto da tela, o que foi ouvido e a resposta"
            checked: backend.showBalloon
            onToggled: backend.showBalloon = checked
        }
    }
}
