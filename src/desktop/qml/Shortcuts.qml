// Área de atalhos (F1): as teclas da janela e as ações rápidas mais usadas, a um clique.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.Dialog {
    id: dialog

    // Uma ação rápida foi escolhida: "nova" (nova conversa) ou o texto a enviar
    signal actionRequested(string command)

    readonly property var keys: [
        { group: "Escrever", items: [
            { keys: ["Enter"], text: "Enviar a mensagem" },
            { keys: ["Shift", "Enter"], text: "Nova linha" },
            { keys: ["↑", "↓"], text: "Mensagens enviadas antes (com a caixa vazia)" },
            { keys: ["Tab"], text: "Completar um comando ou um caminho" },
            { keys: ["/"], text: "Lista de comandos" },
            { keys: ["@"], text: "Escolher um arquivo (também ~/ e ./)" }
        ] },
        { group: "Voz e resposta", items: [
            { keys: ["Ctrl", "M"], text: "Falar, ou parar de ouvir" },
            { keys: ["Esc"], text: "Parar a resposta ou a fala" }
        ] },
        { group: "Conversa", items: [
            { keys: ["Ctrl", "N"], text: "Nova conversa" },
            { keys: ["Ctrl", "F"], text: "Buscar na conversa" },
            { keys: ["Enter"], text: "Próximo resultado da busca (Shift+Enter: anterior)" },
            { keys: ["Ctrl", "End"], text: "Ir para o fim da conversa" }
        ] },
        { group: "Janela", items: [
            { keys: ["Ctrl", ","], text: "Configurações" },
            { keys: ["F1"], text: "Esta lista de atalhos" }
        ] }
    ]
    readonly property var actions: [
        { text: "Nova conversa", icon: "document-new", command: "nova" },
        { text: "Resumir para liberar contexto", icon: "view-list-text", command: "/compact" },
        { text: "Estado do computador", icon: "utilities-system-monitor", command: "/status" },
        { text: "Como está meu dia?", icon: "view-calendar-day", command: "como está meu dia?" },
        { text: "Salvar a conversa", icon: "document-save", command: "/salvar" },
        { text: "Todos os comandos", icon: "help-contents", command: "/ajuda" }
    ]

    title: "Atalhos"
    preferredWidth: Kirigami.Units.gridUnit * 30
    standardButtons: Kirigami.Dialog.Close
    padding: Kirigami.Units.largeSpacing

    ColumnLayout {
        spacing: Kirigami.Units.largeSpacing

        Kirigami.Heading {
            level: 4
            text: "Ações rápidas"
        }
        GridLayout {
            Layout.fillWidth: true
            columns: 2
            uniformCellWidths: true
            columnSpacing: Kirigami.Units.smallSpacing
            rowSpacing: Kirigami.Units.smallSpacing

            Repeater {
                model: dialog.actions

                QQC2.Button {
                    required property var modelData

                    Layout.fillWidth: true
                    text: modelData.text
                    icon.name: modelData.icon
                    onClicked: {
                        dialog.close();
                        dialog.actionRequested(modelData.command);
                    }
                }
            }
        }

        Repeater {
            model: dialog.keys

            ColumnLayout {
                id: section

                required property var modelData

                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                Kirigami.Heading {
                    Layout.topMargin: Kirigami.Units.smallSpacing
                    level: 4
                    text: section.modelData.group
                }
                Repeater {
                    model: section.modelData.items

                    RowLayout {
                        id: shortcut

                        required property var modelData

                        Layout.fillWidth: true
                        spacing: Kirigami.Units.largeSpacing

                        QQC2.Label {
                            Layout.fillWidth: true
                            text: shortcut.modelData.text
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                        }
                        Row {
                            spacing: Kirigami.Units.smallSpacing / 2

                            Repeater {
                                model: shortcut.modelData.keys

                                // Uma tecla, no estilo das telas de atalhos do Plasma
                                Rectangle {
                                    required property string modelData

                                    implicitWidth: Math.max(keyLabel.implicitWidth + Kirigami.Units.largeSpacing, implicitHeight)
                                    implicitHeight: keyLabel.implicitHeight + Kirigami.Units.smallSpacing
                                    radius: Kirigami.Units.cornerRadius / 2
                                    color: Kirigami.Theme.alternateBackgroundColor
                                    border.width: 1
                                    border.color: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.25)

                                    QQC2.Label {
                                        id: keyLabel

                                        anchors.centerIn: parent
                                        text: parent.modelData
                                        textFormat: Text.PlainText
                                        font: Kirigami.Theme.smallFont
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
