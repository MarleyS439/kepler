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
            text: "Olhos"
            icon.name: "camera-web"
            checkable: true
            checked: backend.eyes.on ?? false
            tooltip: backend.eyes.on ? "A câmera está reconhecendo objetos. Clique para desligar" : "Ligar a câmera para reconhecer objetos"
            onTriggered: backend.setEyes(checked)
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
            onEditRequested: text => composer.suggest(text)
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
            id: welcome

            // Com o KTasks ligado, as sugestões falam do dia; o texto que termina em espaço é completado pela pessoa
            readonly property bool planner: backend.today.routine_total !== undefined
            readonly property var suggestions: [
                planner ? { text: "como está meu dia?", icon: "view-calendar-day" } : { text: "o que tenho na agenda hoje?", icon: "view-calendar-day" },
                planner ? { text: "crie a tarefa ", icon: "view-task-add" } : { text: "como está o computador?", icon: "utilities-system-monitor" },
                { text: "coloque um timer de 25 minutos para ", icon: "chronometer" },
                { text: "pesquise sobre ", icon: "internet-web-browser" },
                { text: "o que tem na minha tela?", icon: "video-display" },
                { text: "resuma o arquivo ", icon: "x-office-document" }
            ]

            anchors.centerIn: parent
            width: Math.min(parent.width - Kirigami.Units.gridUnit * 4, Kirigami.Units.gridUnit * 30)
            visible: backend.conversation.count === 0
            spacing: Kirigami.Units.largeSpacing
            onVisibleChanged: if (visible) backend.loadToday()
            Component.onCompleted: backend.loadToday()

            Connections {
                target: backend
                // Ligar ou desligar a integração em Configurações atualiza o resumo
                function onDetailsChanged(): void {
                    if (welcome.visible)
                        backend.loadToday();
                }
            }

            Image {
                Layout.alignment: Qt.AlignHCenter
                source: Qt.resolvedUrl("../../../assets/icons/kepler.svg")
                sourceSize: Qt.size(Kirigami.Units.gridUnit * 5, Kirigami.Units.gridUnit * 5)
            }
            Kirigami.Heading {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                text: {
                    const hour = new Date().getHours();
                    return `${hour < 5 ? "Boa noite" : hour < 12 ? "Bom dia" : hour < 18 ? "Boa tarde" : "Boa noite"}! Como posso ajudar?`;
                }
                wrapMode: Text.Wrap
            }

            // Hoje no KTasks: rotina, próximo bloco e tarefas. Clicar pede o resumo completo
            QQC2.ItemDelegate {
                id: todayCard

                Layout.fillWidth: true
                Layout.topMargin: Kirigami.Units.smallSpacing
                visible: welcome.planner
                onClicked: backend.send("como está meu dia?")
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: "Ver o dia completo"

                background: Rectangle {
                    radius: Kirigami.Units.cornerRadius
                    color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.highlightColor, todayCard.hovered ? 0.16 : 0.09)
                    border.width: 1
                    border.color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.highlightColor, 0.3)
                }
                contentItem: RowLayout {
                    spacing: Kirigami.Units.largeSpacing

                    Kirigami.Icon {
                        Layout.alignment: Qt.AlignTop
                        source: "view-task"
                        implicitWidth: Kirigami.Units.iconSizes.medium
                        implicitHeight: implicitWidth
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing / 2

                        QQC2.Label {
                            text: "Hoje no KTasks"
                            font.weight: Font.DemiBold
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            readonly property var day: backend.today
                            text: {
                                const parts = [];
                                if (day.routine_total > 0)
                                    parts.push(`rotina: ${day.routine_done} de ${day.routine_total} feitos`);
                                if (day.next)
                                    parts.push(`${day.now ? "agora" : "próximo"}: ${day.next}`);
                                return parts.length ? parts.join(" · ") : "nenhum bloco de rotina hoje";
                            }
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            color: Kirigami.Theme.disabledTextColor
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            readonly property var day: backend.today
                            text: {
                                const parts = [`${day.tasks_today || "nenhuma"} ${day.tasks_today === 1 ? "tarefa" : "tarefas"} para hoje`];
                                if (day.overdue > 0)
                                    parts.push(`${day.overdue} ${day.overdue === 1 ? "atrasada" : "atrasadas"}`);
                                return parts.join(" · ");
                            }
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            color: day.overdue > 0 ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.disabledTextColor
                        }
                    }
                    Kirigami.Icon {
                        source: "go-next"
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: implicitWidth
                        opacity: todayCard.hovered ? 1 : 0.5
                    }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                Layout.topMargin: Kirigami.Units.smallSpacing
                // Colunas iguais mantêm o conjunto centralizado; em janela estreita, uma só
                columns: parent.width > Kirigami.Units.gridUnit * 24 ? 2 : 1
                uniformCellWidths: true
                columnSpacing: Kirigami.Units.smallSpacing
                rowSpacing: Kirigami.Units.smallSpacing

                Repeater {
                    model: welcome.suggestions

                    QQC2.Button {
                        required property var modelData

                        Layout.fillWidth: true
                        icon.name: modelData.icon
                        text: modelData.text.trim() + (modelData.text.endsWith(" ") ? "…" : "")
                        onClicked: modelData.text.endsWith(" ") ? composer.suggest(modelData.text) : backend.send(modelData.text)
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
