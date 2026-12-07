// Janela principal: barra lateral com as páginas e o diálogo de autorização.
import QtCore
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: root

    property string current: ""

    function openPage(name: string): void {
        if (name === current) {
            while (pageStack.depth > 1)
                pageStack.pop();
            return;
        }
        current = name;
        pageStack.clear();
        pageStack.push(Qt.resolvedUrl({ chat: "ChatPage.qml", conversations: "ConversationsPage.qml", skills: "SkillsPage.qml", eyes: "EyesPage.qml", feedback: "FeedbackPage.qml", settings: "SettingsPage.qml" }[name]));
    }

    title: backend.state.name
    visible: false
    width: Kirigami.Units.gridUnit * 52
    height: Kirigami.Units.gridUnit * 38
    minimumWidth: Kirigami.Units.gridUnit * 22
    minimumHeight: Kirigami.Units.gridUnit * 20
    pageStack.columnView.columnResizeMode: Kirigami.ColumnView.SingleColumn
    pageStack.globalToolBar.style: Kirigami.ApplicationHeaderStyle.ToolBar
    pageStack.globalToolBar.showNavigationButtons: pageStack.depth > 1 ? Kirigami.ApplicationHeaderStyle.ShowBackButton : 0

    Component.onCompleted: openPage("chat")

    // Último nível de recurso já anunciado, para avisar só nas mudanças
    property string lastResourceLevel: "ok"

    // Aviso ativo quando a memória da máquina muda de folga para aperto (e some
    // quando normaliza). O indicador permanente fica na barra lateral, abaixo.
    Connections {
        target: resources
        function onChanged(): void {
            if (resources.level === root.lastResourceLevel)
                return;
            root.lastResourceLevel = resources.level;
            if (resources.warning)
                root.showPassiveNotification(resources.warning, resources.level === "high" ? "long" : "short");
        }
    }

    // A barra lateral lembra se ficou aberta ou recolhida, e a largura que a pessoa escolheu
    Settings {
        id: sidebarSettings

        category: "sidebar"
        property bool collapsed: true
        property real width: Kirigami.Units.gridUnit * 13
    }

    globalDrawer: Kirigami.GlobalDrawer {
        id: sidebar

        // Recolhida, só os ícones; mais estreita que isto, aberta não cabe o texto
        readonly property real narrowWidth: collapsedSize + leftPadding + rightPadding
        readonly property real minimumOpen: Kirigami.Units.gridUnit * 9
        readonly property real maximumOpen: Math.max(minimumOpen, root.width * 0.45)
        property real dragWidth: 0

        modal: false
        collapsible: true
        collapsed: sidebarSettings.collapsed
        onCollapsedChanged: sidebarSettings.collapsed = collapsed
        showHeaderWhenCollapsed: false
        // O botão do Kirigami vem em inglês ("Close Sidebar"); o do rodapé, abaixo, faz o mesmo em português
        collapseButtonVisible: false
        footer: ColumnLayout {
            spacing: Kirigami.Units.smallSpacing

            // Consumo da máquina: informa sempre (memória/CPU/swap no tooltip) e
            // muda de cor quando a memória aperta. Leitura leve de /proc.
            QQC2.AbstractButton {
                id: resourceChip

                Layout.fillWidth: true
                Layout.leftMargin: Kirigami.Units.smallSpacing
                Layout.rightMargin: Kirigami.Units.smallSpacing
                visible: resources.ramTotalGiB > 0
                hoverEnabled: true
                padding: Kirigami.Units.smallSpacing

                readonly property color tone: resources.level === "high" ? Kirigami.Theme.negativeTextColor
                                            : resources.level === "warn" ? Kirigami.Theme.neutralTextColor
                                            : Kirigami.Theme.disabledTextColor

                contentItem: RowLayout {
                    spacing: Kirigami.Units.smallSpacing
                    Rectangle {
                        Layout.alignment: Qt.AlignVCenter
                        implicitWidth: Math.round(Kirigami.Units.gridUnit * 0.6)
                        implicitHeight: implicitWidth
                        radius: width / 2
                        color: resourceChip.tone
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        visible: !sidebar.collapsed
                        text: "Memória " + resources.ramPercent + "%"
                        color: resources.level === "ok" ? Kirigami.Theme.textColor : resourceChip.tone
                        elide: Text.ElideRight
                        font: Kirigami.Theme.smallFont
                    }
                }

                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: resources.summary + (resources.warning ? "\n" + resources.warning : "")
                QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
            }

            QQC2.ToolButton {
                Layout.fillWidth: true
                icon.name: sidebar.collapsed ? "sidebar-expand-left" : "sidebar-collapse-left"
                text: sidebar.collapsed ? "" : "Recolher a barra"
                display: sidebar.collapsed ? QQC2.AbstractButton.IconOnly : QQC2.AbstractButton.TextBesideIcon
                Accessible.name: sidebar.collapsed ? "Abrir a barra" : "Recolher a barra"
                onClicked: sidebar.collapsed = !sidebar.collapsed
                QQC2.ToolTip.visible: sidebar.collapsed && hovered
                QQC2.ToolTip.text: "Abrir a barra"
                QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
            }
        }

        // A largura é controlada aqui, com uma animação só: a barra e a página andam juntas.
        // (A do Kirigami anima o conteúdo da barra e pula a página, e um corre atrás do outro.)
        width: grip.pressed ? dragWidth
             : collapsed ? narrowWidth
             : Math.min(Math.max(sidebarSettings.width, minimumOpen), maximumOpen)
        Behavior on width {
            enabled: !grip.pressed
            NumberAnimation { duration: Kirigami.Units.longDuration; easing.type: Easing.OutCubic }
        }

        // Borda arrastável: leva a barra a qualquer largura; soltando estreita demais, ela recolhe. Duplo clique alterna
        MouseArea {
            id: grip

            parent: sidebar.background?.parent ?? sidebar
            anchors { top: parent.top; bottom: parent.bottom; right: parent.right; rightMargin: -width / 2 }
            width: Kirigami.Units.smallSpacing * 2
            z: 999
            hoverEnabled: true
            preventStealing: true
            cursorShape: Qt.SplitHCursor
            property real startX: 0
            property real startWidth: 0

            onPressed: mouse => {
                startX = mapToItem(null, mouse.x, 0).x;
                startWidth = sidebar.width;
                sidebar.dragWidth = startWidth;
            }
            onPositionChanged: mouse => {
                if (!pressed)
                    return;
                const wanted = startWidth + mapToItem(null, mouse.x, 0).x - startX;
                sidebar.dragWidth = Math.min(Math.max(wanted, sidebar.narrowWidth), sidebar.maximumOpen);
                // O texto aparece assim que cabe e some quando não cabe mais
                sidebar.collapsed = sidebar.dragWidth < (sidebar.narrowWidth + sidebar.minimumOpen) / 2;
            }
            onReleased: {
                if (!sidebar.collapsed)
                    sidebarSettings.width = Math.max(sidebar.dragWidth, sidebar.minimumOpen);
            }
            onDoubleClicked: sidebar.collapsed = !sidebar.collapsed
            QQC2.ToolTip.visible: containsMouse && !pressed
            QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
            QQC2.ToolTip.text: "Arraste para mudar a largura; duplo clique abre ou recolhe"

            Rectangle {
                anchors { top: parent.top; bottom: parent.bottom; horizontalCenter: parent.horizontalCenter }
                width: 2
                color: Kirigami.Theme.highlightColor
                opacity: parent.containsMouse || parent.pressed ? 0.8 : 0
                Behavior on opacity { NumberAnimation { duration: Kirigami.Units.shortDuration } }
            }
        }

        actions: [
            Kirigami.Action {
                text: "Conversa"
                icon.name: "dialog-messages"
                checked: root.current === "chat"
                onTriggered: root.openPage("chat")
            },
            Kirigami.Action {
                text: "Conversas guardadas"
                icon.name: "view-history"
                checked: root.current === "conversations"
                onTriggered: root.openPage("conversations")
            },
            Kirigami.Action {
                text: backend.eyes.on ? "Kepler Eyes (ligado)" : "Kepler Eyes"
                icon.name: "camera-web"
                checked: root.current === "eyes"
                onTriggered: root.openPage("eyes")
            },
            Kirigami.Action {
                text: "O que posso pedir"
                icon.name: "help-hint"
                onTriggered: {
                    root.openPage("chat");
                    root.pageStack.push(Qt.resolvedUrl("ExamplesPage.qml"));
                }
            },
            Kirigami.Action {
                text: "Habilidades"
                icon.name: "preferences-plugin"
                checked: root.current === "skills"
                onTriggered: root.openPage("skills")
            },
            Kirigami.Action {
                text: "Funcionamento"
                icon.name: "office-chart-bar"
                checked: root.current === "feedback"
                onTriggered: root.openPage("feedback")
            },
            Kirigami.Action {
                separator: true
            },
            Kirigami.Action {
                text: "Configurações"
                icon.name: "configure"
                shortcut: "Ctrl+,"
                checked: root.current === "settings"
                onTriggered: root.openPage("settings")
            }
        ]
    }

    Connections {
        target: backend
        function onToast(text: string): void {
            root.showPassiveNotification(text);
        }
        function onOpenPage(name: string): void {
            root.openPage(name);
        }
        function onProblem(ref: string): void {
            problem.ask(ref);
        }
        function onAskChanged(): void {
            if (backend.ask.id !== undefined)
                permission.open();
            else
                permission.close();
        }
    }

    ProblemDialog {
        id: problem
    }

    Kirigami.PromptDialog {
        id: permission

        title: "Autorização necessária"
        dialogType: Kirigami.PromptDialog.Warning
        preferredWidth: Kirigami.Units.gridUnit * 28
        // Só um clique em um dos botões responde
        closePolicy: QQC2.Popup.NoAutoClose
        showCloseButton: false
        standardButtons: Kirigami.Dialog.NoButton
        onOpened: deny.forceActiveFocus()

        ColumnLayout {
            spacing: Kirigami.Units.largeSpacing

            QQC2.Label {
                Layout.fillWidth: true
                text: backend.ask.label ?? ""
                textFormat: Text.PlainText
                font.bold: true
                wrapMode: Text.Wrap
            }
            QQC2.ScrollView {
                Layout.fillWidth: true
                Layout.maximumHeight: Kirigami.Units.gridUnit * 14
                visible: (backend.ask.detail ?? "").length > 0

                QQC2.TextArea {
                    readOnly: true
                    text: backend.ask.detail ?? ""
                    textFormat: TextEdit.PlainText
                    font: Kirigami.Theme.fixedWidthFont
                    wrapMode: TextEdit.WrapAnywhere
                }
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: Kirigami.Units.smallSpacing

                QQC2.Button {
                    text: "Autorizar"
                    icon.name: "dialog-ok-apply"
                    onClicked: backend.answerAsk(true)
                }
                QQC2.Button {
                    id: deny
                    text: "Não autorizar"
                    icon.name: "dialog-cancel"
                    onClicked: backend.answerAsk(false)
                    Keys.onReturnPressed: clicked()
                    Keys.onEscapePressed: clicked()
                }
            }
        }
    }
}
