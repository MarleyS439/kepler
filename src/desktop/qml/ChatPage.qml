// Conversa e barra de digitação.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page

    readonly property var modes: [
        { name: "texto", text: "Texto", detail: "digitar e ler", icon: "input-keyboard" },
        { name: "hibrido", text: "Híbrido", detail: "digitar e ouvir", icon: "audio-volume-high" },
        { name: "voz", text: "Voz", detail: "falar e ouvir", icon: "audio-input-microphone" }
    ]
    readonly property var mode: modes.find(item => item.name === backend.state.mode) ?? modes[0]

    title: backend.state.name
    padding: 0
    Kirigami.Theme.colorSet: Kirigami.Theme.View
    Kirigami.Theme.inherit: false

    actions: [
        Kirigami.Action {
            text: page.mode.text
            icon.name: page.mode.icon
            tooltip: "Como você fala com o assistente"

            Kirigami.Action {
                text: "Texto: digitar e ler"
                icon.name: "input-keyboard"
                checkable: true
                checked: backend.state.mode === "texto"
                onTriggered: backend.command("/texto")
            }
            Kirigami.Action {
                text: "Híbrido: digitar e ouvir"
                icon.name: "audio-volume-high"
                checkable: true
                checked: backend.state.mode === "hibrido"
                onTriggered: backend.command("/hibrido")
            }
            Kirigami.Action {
                text: "Voz: falar e ouvir"
                icon.name: "audio-input-microphone"
                checkable: true
                checked: backend.state.mode === "voz"
                onTriggered: backend.command("/voz")
            }
        },
        Kirigami.Action {
            text: backend.state.offline ? "Sem internet" : "Online"
            icon.name: backend.state.offline ? "network-offline" : "network-connect"
            tooltip: backend.state.offline ? "As funções que usam a internet estão bloqueadas. Clique para liberar" : "Clique para bloquear as funções que usam a internet"
            onTriggered: backend.command(backend.state.offline ? "/online" : "/offline")
        },
        Kirigami.Action {
            text: "Nova conversa"
            icon.name: "document-new"
            shortcut: "Ctrl+N"
            enabled: backend.conversation.count > 0
            onTriggered: backend.newConversation()
        },
        Kirigami.Action {
            text: "Excluir"
            icon.name: "edit-delete"
            tooltip: "Excluir esta conversa"
            enabled: backend.conversation.count > 0
            onTriggered: removal.open()
        },
        Kirigami.Action {
            text: "Salvar a conversa"
            icon.name: "document-save"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: backend.command("/salvar")
        },
        Kirigami.Action {
            text: "Resumir para liberar contexto"
            icon.name: "view-list-text"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: backend.send("/compact")
        },
        Kirigami.Action {
            text: "Estado do computador"
            icon.name: "utilities-system-monitor"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: backend.send("/status")
        },
        Kirigami.Action {
            text: "Comandos"
            icon.name: "help-contents"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: backend.send("/ajuda")
        }
    ]

    ListView {
        id: list

        // Acompanha o fim da conversa, a menos que a pessoa tenha rolado para reler algo
        property bool following: true

        function toEnd(): void {
            if (following)
                positionViewAtEnd();
        }

        model: backend.conversation
        spacing: Kirigami.Units.smallSpacing
        header: Item { implicitHeight: Kirigami.Units.largeSpacing }
        footer: Item { implicitHeight: Kirigami.Units.largeSpacing * 2 }
        cacheBuffer: height
        reuseItems: false
        delegate: Message {
            width: ListView.view.width
        }

        onMovementEnded: following = atYEnd
        onContentHeightChanged: Qt.callLater(toEnd)
        onHeightChanged: Qt.callLater(toEnd)
        Component.onCompleted: Qt.callLater(toEnd)

        Connections {
            target: list.QQC2.ScrollBar.vertical
            function onPressedChanged(): void {
                if (!target.pressed)
                    list.following = list.atYEnd;
            }
        }

        WheelHandler {
            // Só observa a roda: quem rola é a própria lista
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            blocking: false
            onWheel: event => {
                if (event.angleDelta.y > 0 || event.pixelDelta.y > 0)
                    list.following = false;
                else
                    Qt.callLater(() => list.following = list.atYEnd);
            }
        }

        ColumnLayout {
            anchors.centerIn: parent
            width: Math.min(parent.width - Kirigami.Units.gridUnit * 4, Kirigami.Units.gridUnit * 30)
            visible: backend.conversation.count === 0
            spacing: Kirigami.Units.largeSpacing

            Image {
                Layout.alignment: Qt.AlignHCenter
                source: Qt.resolvedUrl("../../../assets/icons/kepler.svg")
                sourceSize: Qt.size(Kirigami.Units.gridUnit * 6, Kirigami.Units.gridUnit * 6)
            }
            Kirigami.Heading {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                text: "Como posso ajudar?"
            }
            GridLayout {
                Layout.fillWidth: true
                Layout.topMargin: Kirigami.Units.largeSpacing
                // Colunas iguais mantêm o conjunto centralizado; em janela estreita, uma só
                columns: parent.width > Kirigami.Units.gridUnit * 24 ? 2 : 1
                uniformCellWidths: true
                columnSpacing: Kirigami.Units.smallSpacing
                rowSpacing: Kirigami.Units.smallSpacing

                Repeater {
                    model: ["como está o computador?", "o que tenho na agenda hoje?", "coloque um timer de 25 minutos para ", "pesquise sobre ", "o que tem na minha tela?", "resuma o arquivo "]

                    QQC2.Button {
                        required property string modelData

                        Layout.fillWidth: true
                        text: modelData.trim() + (modelData.endsWith(" ") ? "…" : "")
                        onClicked: modelData.endsWith(" ") ? composer.suggest(modelData) : backend.send(modelData)
                    }
                }
            }
        }
    }

    Kirigami.PromptDialog {
        id: removal

        parent: page.QQC2.Overlay.overlay
        title: "Excluir a conversa?"
        subtitle: "As mensagens serão apagadas e o documento aberto será fechado. Não dá para desfazer.\n\nArquivos que você salvou e respostas que você avaliou continuam no computador."
        dialogType: Kirigami.PromptDialog.Warning
        preferredWidth: Kirigami.Units.gridUnit * 24
        showCloseButton: false
        standardButtons: Kirigami.Dialog.NoButton
        onOpened: keep.forceActiveFocus()

        footer: RowLayout {
            spacing: Kirigami.Units.smallSpacing

            Item { Layout.fillWidth: true }
            QQC2.Button {
                Layout.bottomMargin: Kirigami.Units.largeSpacing
                text: "Excluir"
                icon.name: "edit-delete"
                onClicked: {
                    removal.close();
                    backend.deleteConversation();
                }
            }
            QQC2.Button {
                id: keep
                Layout.bottomMargin: Kirigami.Units.largeSpacing
                Layout.rightMargin: Kirigami.Units.largeSpacing
                text: "Cancelar"
                icon.name: "dialog-cancel"
                onClicked: removal.close()
                Keys.onReturnPressed: clicked()
            }
        }
    }

    DropArea {
        parent: page
        anchors.fill: parent
        keys: ["text/uri-list"]
        onDropped: drop => composer.insert(backend.pathsToText(drop.urls))
    }

    QQC2.RoundButton {
        parent: page
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: Kirigami.Units.gridUnit * 1.5; bottomMargin: (page.footer?.height ?? 0) + Kirigami.Units.largeSpacing }
        visible: !list.following && !list.atYEnd && list.count > 0
        icon.name: "go-down"
        text: "Ir para o fim"
        display: QQC2.AbstractButton.IconOnly
        onClicked: {
            list.following = true;
            list.toEnd();
        }
    }

    footer: Composer {
        id: composer
        onSent: list.following = true
    }
}
