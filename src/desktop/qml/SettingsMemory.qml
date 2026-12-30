// Configurações › Memória: o que o assistente aprendeu (memory/recall.py), as preferências e como esquecer.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var details: backend.details
    readonly property var memory: details.memory ?? ({})
    readonly property bool learning: details.conversations_enabled !== false

    title: "Memória"
    Component.onCompleted: backend.loadDetails()

    FormCard.FormCard {
        Layout.topMargin: Kirigami.Units.largeSpacing

        FormCard.FormSwitchDelegate {
            text: "Guardar as conversas e aprender com elas"
            description: "O que você conta sobre si, as conversas e os arquivos lidos ficam só no computador e voltam quando ajudam a responder"
            checked: page.learning
            onToggled: backend.command(`/conversations ${checked ? "on" : "off"}`)
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            text: "O que ele lembra"
            description: `${page.memory.turns ?? 0} conversas, ${page.memory.documents ?? 0} trechos de arquivos lidos e `
                + `${page.memory.study ?? 0} de pastas estudadas`
            icon.name: "view-history"
        }
    }

    FormCard.FormHeader {
        title: "Anotações sobre você"
    }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            visible: (page.memory.facts ?? []).length === 0
            text: "Nada anotado ainda"
            description: "Conte, por exemplo, “eu uso o Neovim” ou “meu servidor de casa é o 192.168.0.50”"
        }
        Repeater {
            model: page.memory.facts ?? []

            delegate: FormCard.FormTextDelegate {
                required property string modelData
                required property int index

                text: modelData
                trailing: QQC2.ToolButton {
                    icon.name: "edit-delete"
                    display: QQC2.AbstractButton.IconOnly
                    text: "Esquecer"
                    QQC2.ToolTip.text: text
                    QQC2.ToolTip.visible: hovered
                    onClicked: backend.command(`/memory delete ${index + 1}`)
                }
            }
        }
    }

    FormCard.FormHeader {
        title: "Preferências"
    }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            visible: (page.details.preferences ?? []).length === 0
            text: "Nenhuma preferência"
            description: "Valem em todas as conversas, como o estilo das respostas"
        }
        Repeater {
            model: page.details.preferences ?? []

            delegate: FormCard.FormTextDelegate {
                required property string modelData
                required property int index

                text: modelData
                trailing: QQC2.ToolButton {
                    icon.name: "edit-delete"
                    display: QQC2.AbstractButton.IconOnly
                    text: "Apagar"
                    QQC2.ToolTip.text: text
                    QQC2.ToolTip.visible: hovered
                    onClicked: backend.command(`/preferences delete ${index + 1}`)
                }
            }
        }
        FormCard.FormTextFieldDelegate {
            id: preference

            label: "Nova preferência"
            placeholderText: "Prefiro respostas em tópicos"
            onAccepted: if (text.trim().length > 2) { backend.command(`/preferences ${text.trim()}`); text = ""; }
        }
    }

    FormCard.FormHeader {
        title: "Esquecer"
    }
    FormCard.FormCard {
        FormCard.FormButtonDelegate {
            text: "Esquecer a última conversa"
            icon.name: "edit-undo"
            onClicked: backend.command("/memory that")
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Esquecer tudo o que aprendeu"
            description: "Anotações, conversas e arquivos lidos. As pastas estudadas e as preferências continuam"
            icon.name: "edit-clear-history"
            onClicked: forgetAll.open()
        }
        FormCard.FormButtonDelegate {
            visible: (page.memory.study ?? 0) > 0
            text: "Esquecer as pastas estudadas"
            description: (page.memory.folders ?? []).join(", ")
            icon.name: "edit-clear-history"
            onClicked: forgetStudy.open()
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Apagar todos os dados…"
            description: "Limpa conversas, memória, anotações, preferências, avaliações, logs e temporários. Os modelos baixados são mantidos"
            icon.name: "edit-delete"
            onClicked: deleteAllData.open()
        }
    }

    Kirigami.PromptDialog {
        id: forgetAll

        title: "Esquecer tudo?"
        subtitle: "As anotações, as conversas lembradas e os trechos de arquivos lidos serão apagados. Não dá para desfazer."
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: backend.command("/memory clear")
    }
    Kirigami.PromptDialog {
        id: forgetStudy

        title: "Esquecer as pastas estudadas?"
        subtitle: "Para usar de novo, peça para estudar a pasta outra vez."
        standardButtons: Kirigami.Dialog.Ok | Kirigami.Dialog.Cancel
        onAccepted: backend.command("/memory study clear")
    }
    Kirigami.PromptDialog {
        id: deleteAllData

        title: "Apagar todos os dados?"
        dialogType: Kirigami.PromptDialog.Warning
        subtitle: "Todas as conversas guardadas, memória, anotações, preferências, instruções personalizadas, avaliações, logs, capturas de tela e arquivos temporários serão removidos permanentemente.\n\nOs modelos baixados (Ollama, llamafile, vozes e Kepler Eyes) e suas conexões continuam intactos."
        standardButtons: Kirigami.Dialog.Cancel
        customFooterActions: [
            Kirigami.Action {
                text: "Apagar todos os dados"
                icon.name: "edit-delete"
                onTriggered: {
                    deleteAllData.close();
                    backend.deleteAllData();
                }
            }
        ]
    }
}
