// Funcionamento: como os pedidos têm terminado e o que foi avaliado como errado.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var info: backend.details.feedback ?? ({ enabled: true, days: 30, total: 0, flagged: 0, instant: 0, seconds: 0, good: 0, bad: 0, signals: [], skills: [], problems: [] })

    title: "Funcionamento"
    Component.onCompleted: backend.loadDetails()

    actions: [
        Kirigami.Action {
            text: "Exportar relatório"
            icon.name: "document-export"
            tooltip: "Salva em Markdown os números e os casos avaliados como ruins"
            enabled: page.info.total + page.info.good + page.info.bad > 0
            onTriggered: backend.command("/avaliacoes exportar")
        }
    ]

    FormCard.FormHeader {
        title: `Últimos ${page.info.days} dias`
    }
    FormCard.FormCard {
        GridLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing * 2
            columns: page.width > Kirigami.Units.gridUnit * 30 ? 4 : 2
            uniformCellWidths: true
            rowSpacing: Kirigami.Units.largeSpacing * 2

            Repeater {
                model: [
                    { value: page.info.total, text: "pedidos", color: Kirigami.Theme.textColor },
                    { value: page.info.flagged, text: "com sinal de problema", color: page.info.flagged ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.textColor },
                    { value: page.info.good, text: "avaliados como bons", color: page.info.good ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.textColor },
                    { value: page.info.bad, text: "avaliados como ruins", color: page.info.bad ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor }
                ]

                ColumnLayout {
                    required property var modelData

                    Layout.fillWidth: true
                    spacing: 0

                    Kirigami.Heading {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        text: modelData.value
                        color: modelData.color
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        text: modelData.text
                        font: Kirigami.Theme.smallFont
                        color: Kirigami.Theme.disabledTextColor
                    }
                }
            }
        }
        FormCard.FormTextDelegate {
            visible: page.info.total > 0
            text: `${page.info.instant} de ${page.info.total} respondidos sem usar o modelo de IA`
            description: page.info.seconds > 0 ? `Quando o modelo foi usado, a resposta levou ${page.info.seconds.toLocaleString(Qt.locale("pt_BR"), "f", 1)} s em média` : ""
        }
    }

    FormCard.FormHeader {
        visible: page.info.signals.length > 0
        title: "Sinais de problema"
    }
    FormCard.FormCard {
        visible: page.info.signals.length > 0

        Repeater {
            model: page.info.signals

            FormCard.FormTextDelegate {
                required property var modelData

                text: modelData.text.charAt(0).toUpperCase() + modelData.text.slice(1)
                trailing: QQC2.Label { text: modelData.count }
            }
        }
    }

    FormCard.FormHeader {
        visible: page.info.skills.length > 0
        title: "Habilidades usadas"
    }
    FormCard.FormCard {
        visible: page.info.skills.length > 0

        Repeater {
            model: page.info.skills

            FormCard.FormTextDelegate {
                required property var modelData

                icon.name: modelData.icon
                text: modelData.title
                trailing: QQC2.Label {
                    text: modelData.failures ? `falhou ${modelData.failures} de ${modelData.uses}` : modelData.uses === 1 ? "1 uso" : `${modelData.uses} usos`
                    color: modelData.failures ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.disabledTextColor
                }
            }
        }
    }

    FormCard.FormHeader {
        title: "O que deu errado"
    }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            visible: page.info.problems.length === 0
            text: "Nenhuma resposta avaliada como ruim"
            description: "Use os botões abaixo de cada resposta para dizer se ela funcionou"
        }
        Repeater {
            model: page.info.problems

            FormCard.FormTextDelegate {
                required property var modelData

                text: modelData.question
                textItem.textFormat: Text.PlainText
                textItem.wrapMode: Text.Wrap
                descriptionItem.textFormat: Text.PlainText
                description: [modelData.reasons.join(", "), modelData.comment, new Date(modelData.time).toLocaleString(Qt.locale("pt_BR"), "d/MM, HH:mm")].filter(Boolean).join(" · ")
                trailing: QQC2.ToolButton {
                    icon.name: "edit-delete-remove"
                    text: "Apagar esta avaliação"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: backend.rate(modelData.id, "")
                }
            }
        }
    }

    FormCard.FormHeader {
        title: "Registro"
    }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: "Registrar como cada pedido terminou"
            description: "Habilidades usadas, tempo e falhas, sem o texto da conversa. Fica só neste computador"
            checked: page.info.enabled
            onToggled: backend.command(`/avaliacoes ${checked ? "on" : "off"}`)
        }
        FormCard.FormButtonDelegate {
            text: "Apagar o registro e as avaliações"
            icon.name: "edit-delete"
            enabled: page.info.total + page.info.good + page.info.bad > 0
            onClicked: removal.open()
        }
    }

    Kirigami.PromptDialog {
        id: removal

        parent: page.QQC2.Overlay.overlay
        title: "Apagar tudo?"
        subtitle: "O registro de funcionamento e todas as avaliações serão apagados. Não dá para desfazer."
        dialogType: Kirigami.PromptDialog.Warning
        standardButtons: Kirigami.Dialog.NoButton
        customFooterActions: [
            Kirigami.Action {
                text: "Apagar"
                icon.name: "edit-delete"
                onTriggered: {
                    removal.close();
                    backend.command("/avaliacoes apagar sim");
                }
            },
            Kirigami.Action {
                text: "Cancelar"
                icon.name: "dialog-cancel"
                onTriggered: removal.close()
            }
        ]
    }
}
