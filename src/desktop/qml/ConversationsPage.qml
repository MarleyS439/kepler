// Conversas guardadas: buscar, continuar e apagar.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page

    readonly property var items: backend.details.conversations ?? []
    readonly property bool saving: backend.details.conversations_enabled ?? true
    // Busca sem acento nem maiúscula, como a do assistente
    readonly property var words: search.text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().split(/\s+/).filter(word => word.length > 0)
    readonly property var shown: items.filter(item => words.every(word => (item.title.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase() + " " + item.search).includes(word)))

    title: "Conversas"
    Component.onCompleted: backend.loadDetails()

    actions: [
        Kirigami.Action {
            text: "Guardar as conversas"
            icon.name: "document-save"
            checkable: true
            checked: page.saving
            tooltip: "Desligado, as conversas novas não são guardadas; as que já estão continuam aqui"
            onTriggered: backend.command(checked ? "/conversations on" : "/conversations off")
        }
    ]

    header: QQC2.Pane {
        Kirigami.SearchField {
            id: search

            anchors.fill: parent
            placeholderText: "Procurar nas perguntas"
        }
    }

    ListView {
        id: list

        model: page.shown
        reuseItems: true

        Kirigami.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 4
            visible: list.count === 0
            icon.name: page.items.length > 0 ? "edit-find" : "dialog-messages"
            text: page.items.length > 0 ? "Nenhuma conversa com essas palavras" : "Nenhuma conversa guardada"
            explanation: page.items.length > 0 ? "" : page.saving ? "As conversas aparecem aqui depois da primeira resposta." : "Ligue \"Guardar as conversas\" para elas aparecerem aqui."
        }

        delegate: QQC2.ItemDelegate {
            id: row

            required property var modelData

            width: ListView.view.width
            onClicked: {
                backend.send("/conversations open " + modelData.id);
                applicationWindow().openPage("chat");
            }

            contentItem: RowLayout {
                spacing: Kirigami.Units.largeSpacing

                Kirigami.Icon {
                    source: row.modelData.current ? "go-next-symbolic" : "dialog-messages"
                    implicitWidth: Kirigami.Units.iconSizes.smallMedium
                    implicitHeight: implicitWidth
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0

                    QQC2.Label {
                        Layout.fillWidth: true
                        text: row.modelData.title
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font.bold: row.modelData.current
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        text: {
                            const when = new Date(row.modelData.updated);
                            const date = isNaN(when) ? row.modelData.updated : when.toLocaleString(Qt.locale(), "dd/MM/yyyy HH:mm");
                            const count = row.modelData.questions === 1 ? "1 pergunta" : `${row.modelData.questions} perguntas`;
                            return `${date} · ${count}` + (row.modelData.current ? " · em andamento" : "");
                        }
                        textFormat: Text.PlainText
                        font: Kirigami.Theme.smallFont
                        color: Kirigami.Theme.disabledTextColor
                    }
                }
                QQC2.ToolButton {
                    icon.name: "edit-delete"
                    text: "Apagar a conversa"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: {
                        removal.target = row.modelData;
                        removal.open();
                    }
                }
            }
        }
    }

    Kirigami.PromptDialog {
        id: removal

        property var target: ({})

        title: "Apagar a conversa?"
        subtitle: `“${target.title ?? ""}” e as ${target.questions ?? 0} perguntas dela serão apagadas, e o que ela deixou na memória também. Não dá para desfazer.`
        dialogType: Kirigami.PromptDialog.Warning
        preferredWidth: Kirigami.Units.gridUnit * 24
        standardButtons: Kirigami.Dialog.NoButton
        customFooterActions: [
            Kirigami.Action {
                text: "Apagar"
                icon.name: "edit-delete"
                onTriggered: {
                    backend.command("/conversations delete " + removal.target.id);
                    removal.close();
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
