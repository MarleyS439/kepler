// Uma habilidade: permissão geral, o que ela pode fazer e o que é próprio dela (conta, local, modo).
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    required property string name

    readonly property var skill: (backend.details.skills ?? []).find(item => item.name === name) ?? { title: "", asks: "", online: false, level: "livre", actions: [] }
    readonly property var levels: (backend.details.levels ?? []).map(level => ({ name: level.name, text: level.name.charAt(0).toUpperCase() + level.name.slice(1), detail: level.text }))

    title: skill.title

    FormCard.FormHeader {
        title: "Como ela atua"
    }
    FormCard.FormCard {
        Repeater {
            model: page.levels

            FormCard.FormRadioDelegate {
                required property var modelData

                text: modelData.text
                description: modelData.detail.charAt(0).toUpperCase() + modelData.detail.slice(1)
                checked: page.skill.level === modelData.name
                onClicked: backend.command(`/skills ${page.name} ${modelData.name}`)
            }
        }
    }
    FormCard.FormSectionText {
        text: [page.skill.online ? "Usa a internet, e para quando você trabalha sem ela." : "Funciona sem internet.", page.skill.asks ? `Sempre pede autorização para: ${page.skill.asks.charAt(0).toLowerCase()}${page.skill.asks.slice(1)}.` : ""].filter(Boolean).join(" ")
    }

    FormCard.FormHeader {
        visible: page.skill.actions.length > 0
        title: "O que ela pode fazer"
    }
    FormCard.FormCard {
        visible: page.skill.actions.length > 0
        enabled: page.skill.level !== "desligada"

        Repeater {
            model: page.skill.actions

            FormCard.AbstractFormDelegate {
                id: row

                required property var modelData

                text: modelData.text
                background: null
                focusPolicy: Qt.NoFocus
                contentItem: RowLayout {
                    QQC2.Label {
                        Layout.fillWidth: true
                        text: row.modelData.text
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                    }
                    QQC2.ComboBox {
                        model: page.levels
                        textRole: "text"
                        currentIndex: page.levels.findIndex(level => level.name === row.modelData.level)
                        Accessible.name: row.modelData.text
                        onActivated: index => backend.command(`/skills ${page.name} ${row.modelData.name} ${page.levels[index].name}`)
                    }
                }
            }
        }
    }

    // ---- Nextcloud

    FormCard.FormHeader {
        visible: page.name === "nextcloud"
        title: "Conta"
    }
    FormCard.FormCard {
        visible: page.name === "nextcloud"

        FormCard.FormTextDelegate {
            visible: (backend.details.nextcloud ?? "").length > 0
            text: "Conectado"
            description: backend.details.nextcloud ?? ""
        }
        FormCard.FormButtonDelegate {
            visible: (backend.details.nextcloud ?? "").length > 0
            text: "Ver as listas e os calendários"
            icon.name: "view-list-details"
            onClicked: {
                applicationWindow().openPage("chat");
                backend.send("/nextcloud");
            }
        }
        FormCard.FormButtonDelegate {
            visible: (backend.details.nextcloud ?? "").length > 0
            text: "Desconectar"
            icon.name: "network-disconnect"
            onClicked: backend.command("/nextcloud sair")
        }
        FormCard.FormTextFieldDelegate {
            id: server
            visible: !backend.details.nextcloud
            label: "Endereço do servidor"
            placeholderText: "https://nuvem.exemplo.com"
            text: backend.details.nextcloud_hint ?? ""
        }
        FormCard.FormButtonDelegate {
            visible: !backend.details.nextcloud
            text: "Conectar"
            description: "Você autoriza no navegador; sua senha não passa pelo assistente"
            icon.name: "network-connect"
            enabled: server.text.trim().length > 0 && !backend.state.offline
            onClicked: {
                applicationWindow().openPage("chat");
                backend.send(`/nextcloud ${server.text.trim()}`);
            }
        }
    }

    // ---- Mapas

    FormCard.FormHeader {
        visible: page.name === "maps"
        title: "Onde você está"
    }
    FormCard.FormCard {
        visible: page.name === "maps"

        FormCard.FormTextFieldDelegate {
            id: place
            label: "Seu endereço"
            placeholderText: "Rua, número, cidade"
            text: backend.details.place ?? ""
            onAccepted: backend.command(`/local ${text.trim()}`)
        }
        FormCard.FormButtonDelegate {
            text: "Salvar o endereço"
            icon.name: "document-save"
            enabled: place.text.trim().length > 0 && place.text !== backend.details.place
            onClicked: backend.command(`/local ${place.text.trim()}`)
        }
        FormCard.FormButtonDelegate {
            text: "Detectar pelas redes Wi-Fi"
            icon.name: "mark-location"
            onClicked: backend.command("/local auto")
        }
        FormCard.FormButtonDelegate {
            text: "Esquecer o local e a permissão"
            icon.name: "edit-clear"
            onClicked: backend.command("/local apagar")
        }
    }

    // ---- Gemini

    FormCard.FormHeader {
        visible: page.name === "gemini"
        title: "Quando o assistente não souber responder"
    }
    FormCard.FormCard {
        visible: page.name === "gemini"

        Repeater {
            model: page.name === "gemini" ? backend.details.gemini_modes ?? [] : []

            FormCard.FormRadioDelegate {
                required property var modelData

                text: ({ off: "Só avisar", perguntar: "Perguntar antes de enviar", auto: "Enviar ao Gemini" })[modelData.name] ?? modelData.name
                description: modelData.text
                checked: backend.details.gemini === modelData.name
                onClicked: backend.command(`/gemini ${modelData.name}`)
            }
        }
    }
}
