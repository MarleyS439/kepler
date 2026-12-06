// O que posso pedir: todos os exemplos, por assunto, com busca. Clicar envia; os que terminam em "…" vão para a caixa
// de digitar, para completar. Os que não funcionam agora (sem internet, KTasks desligado...) aparecem apagados.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page

    readonly property var examples: backend.today.examples ?? []
    readonly property var words: search.text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().split(/\s+/).filter(word => word.length > 0)
    readonly property var shown: examples.filter(item => {
        const text = (item.text + " " + item.group).normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
        return words.every(word => text.includes(word));
    })

    function use(item: var): void {
        const chat = applicationWindow().pageStack.get(0);
        applicationWindow().pageStack.pop();
        if (item.complete)
            backend.send(item.text);
        else
            chat.suggest(item.text);
    }

    title: "O que posso pedir"
    Component.onCompleted: if (examples.length === 0) backend.loadToday()

    header: QQC2.Pane {
        ColumnLayout {
            anchors.fill: parent
            spacing: Kirigami.Units.smallSpacing

            Kirigami.SearchField {
                id: search

                Layout.fillWidth: true
                placeholderText: "Procurar: clima, arquivo, música…"
                Component.onCompleted: forceActiveFocus()
            }
            QQC2.Label {
                Layout.fillWidth: true
                text: "Não precisa escrever igual: peça do seu jeito. No terminal, /exemplos mostra esta lista."
                wrapMode: Text.Wrap
                font: Kirigami.Theme.smallFont
                color: Kirigami.Theme.disabledTextColor
            }
        }
    }

    ListView {
        id: list

        model: page.shown
        section.property: "group"
        section.delegate: Kirigami.ListSectionHeader {
            required property string section

            width: ListView.view.width
            text: section
        }

        Kirigami.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 4
            visible: list.count === 0
            icon.name: "edit-find"
            text: "Nenhum exemplo com essas palavras"
            explanation: "Mesmo assim, pode pedir: eu tento com as habilidades que tenho."
        }

        delegate: QQC2.ItemDelegate {
            id: row

            required property var modelData

            width: ListView.view.width
            enabled: modelData.ready
            icon.name: modelData.icon
            text: modelData.text.charAt(0).toUpperCase() + modelData.text.slice(1) + (modelData.complete ? "" : "…")
            QQC2.ToolTip.visible: hovered
            QQC2.ToolTip.text: !modelData.ready ? "Não funciona agora: precisa de internet, da integração ou da câmera"
                : modelData.complete ? "Enviar" : "Escrever o resto"
            onClicked: page.use(modelData)
        }
    }
}
