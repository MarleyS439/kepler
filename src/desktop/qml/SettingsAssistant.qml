// Configurações › Assistente: o nome e a pasta dos dados.
import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var profile: backend.details.profile ?? ({})

    title: "Você e o assistente"
    Component.onCompleted: backend.loadDetails()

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
        title: "System prompt"
    }
    FormCard.FormCard {
        FormCard.FormTextAreaDelegate {
            id: customPrompt

            label: "Instruções personalizadas"
            description: "Acrescentadas ao prompt padrão em todas as conversas. Ajustam estilo, profundidade e formato; as regras de ferramentas e segurança continuam valendo."
            placeholderText: "Ex.: Responda com mais detalhes, explique o porquê e dê exemplos práticos."
            text: page.details.instructions ?? ""
            maximumLength: page.details.instructions_max ?? 4000
        }
        FormCard.FormButtonDelegate {
            text: "Salvar instruções"
            icon.name: "document-save"
            enabled: customPrompt.text.trim().length > 0 && customPrompt.text.trim() !== (page.details.instructions ?? "").trim()
            onClicked: backend.command(`/prompt ${customPrompt.text.trim()}`)
        }
        FormCard.FormButtonDelegate {
            visible: (page.details.instructions ?? "").length > 0
            text: "Limpar instruções"
            description: "Volta ao prompt padrão do Kepler"
            icon.name: "edit-clear"
            onClicked: backend.command("/prompt limpar")
        }
    }

    FormCard.FormHeader {
        title: "Você"
    }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            text: page.profile.name_custom || page.profile.email_custom ? "Escritos aqui no Kepler" : `Lidos de ${page.profile.source ?? "seu sistema"}`
            description: "Ele chama você pelo nome. O e-mail só vai para o modelo local, nunca para um serviço na nuvem"
            icon.name: "user-identity"
        }
        FormCard.FormTextFieldDelegate {
            id: userName

            label: "Seu nome"
            text: page.profile.name ?? ""
            onAccepted: backend.command(`/eu nome ${text.trim()}`)
        }
        FormCard.FormTextFieldDelegate {
            id: userEmail

            label: "Seu e-mail"
            text: page.profile.email ?? ""
            inputMethodHints: Qt.ImhEmailCharactersOnly
            onAccepted: backend.command(`/eu email ${text.trim()}`)
        }
        FormCard.FormButtonDelegate {
            visible: userName.text.trim() !== (page.profile.name ?? "") || userEmail.text.trim() !== (page.profile.email ?? "")
            text: "Salvar"
            icon.name: "document-save"
            onClicked: {
                if (userName.text.trim() !== (page.profile.name ?? ""))
                    backend.command(`/eu nome ${userName.text.trim()}`);
                if (userEmail.text.trim() !== (page.profile.email ?? ""))
                    backend.command(`/eu email ${userEmail.text.trim()}`);
            }
        }
        FormCard.FormButtonDelegate {
            visible: !!(page.profile.name_custom || page.profile.email_custom)
            text: "Usar os do sistema"
            description: "Os de Configurações do Sistema → Usuários"
            icon.name: "edit-undo"
            onClicked: backend.command("/eu sistema")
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
