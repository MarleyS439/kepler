// Pergunta o que deu errado em uma resposta.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Dialog {
    id: dialog

    property string ref: ""
    property var chosen: []

    function ask(which: string): void {
        ref = which;
        chosen = [];
        comment.clear();
        open();
        comment.forceActiveFocus();
    }

    function save(): void {
        backend.rate(ref, "ruim", chosen, comment.text);
        close();
    }

    title: "O que deu errado?"
    preferredWidth: Kirigami.Units.gridUnit * 28
    padding: Kirigami.Units.largeSpacing * 2
    standardButtons: Kirigami.Dialog.NoButton
    customFooterActions: [
        Kirigami.Action {
            text: "Salvar"
            icon.name: "document-save"
            onTriggered: dialog.save()
        },
        Kirigami.Action {
            text: "Cancelar"
            icon.name: "dialog-cancel"
            onTriggered: dialog.close()
        }
    ]

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        Flow {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            Repeater {
                model: backend.details.reasons ?? []

                QQC2.Button {
                    required property var modelData

                    text: modelData.text
                    checkable: true
                    checked: dialog.chosen.includes(modelData.name)
                    onToggled: dialog.chosen = checked ? [...dialog.chosen, modelData.name] : dialog.chosen.filter(name => name !== modelData.name)
                }
            }
        }
        QQC2.TextField {
            id: comment

            Layout.fillWidth: true
            placeholderText: "O que você esperava? (opcional)"
            maximumLength: 1000
            onAccepted: dialog.save()
        }
        QQC2.Label {
            Layout.fillWidth: true
            text: "Seu pedido, a resposta e o que cada habilidade devolveu são guardados junto, só neste computador."
            wrapMode: Text.Wrap
            font: Kirigami.Theme.smallFont
            color: Kirigami.Theme.disabledTextColor
        }
    }
}
