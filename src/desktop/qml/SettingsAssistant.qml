// Configurações › Assistente: o nome e a pasta dos dados.
import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    title: "Assistente"

    FormCard.FormCard {
        Layout.topMargin: Kirigami.Units.largeSpacing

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
    }

    FormCard.FormHeader {
        title: "Seus dados"
    }
    FormCard.FormCard {
        FormCard.FormButtonDelegate {
            text: "Abrir a pasta dos seus dados"
            description: "Notas, conversas, memória, capturas de tela e o registro das ações sensíveis"
            icon.name: "folder-open"
            onClicked: backend.openDataFolder()
        }
    }
}
