// Configurações › Sobre o Kepler: versão, commit, ambiente e links do projeto.
import QtQuick
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var details: backend.details
    readonly property var info: details.version ?? ({})
    readonly property string label: info.label ?? Qt.application.version
    readonly property string repository: info.repository ?? "https://github.com/MarleyS439/kepler"

    title: "Sobre o Kepler"

    Component.onCompleted: backend.loadDetails()

    FormCard.FormHeader {
        title: "Versão"
    }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            text: `Kepler ${page.label}`
            description: page.info.commit ? `Commit ${page.info.commit}` : "Assistente local de voz e texto"
            icon.name: "help-about"
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            text: "Python"
            description: page.info.python ? `${page.info.python} no processo do assistente` : "Ambiente ainda não informado"
            icon.name: "applications-development"
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            text: "Sistema"
            description: page.info.system || "Ambiente ainda não informado"
            icon.name: "computer"
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            text: "Janela"
            description: `Qt ${qtVersion}`
            icon.name: "window"
        }
    }

    FormCard.FormHeader {
        title: "Programa"
    }
    FormCard.FormCard {
        FormCard.FormButtonDelegate {
            text: "Código e versões"
            description: "github.com/MarleyS439/kepler"
            icon.name: "internet-services"
            onClicked: backend.openLink(page.repository)
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: page.info.license || "GPL-3.0 ou posterior"
            description: "Pode usar, estudar, compartilhar e melhorar, mantendo aberto o que derivar"
            icon.name: "document-open"
            onClicked: backend.openLink(`${page.repository}/blob/master/LICENSE`)
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Copiar as informações da versão"
            description: "Para colar em um relato de problema"
            icon.name: "edit-copy"
            onClicked: backend.copyVersion()
        }
    }
}
