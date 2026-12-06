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

    // A barra lateral lembra se ficou aberta ou recolhida
    Settings {
        id: sidebarSettings

        category: "sidebar"
        property bool collapsed: true
    }

    globalDrawer: Kirigami.GlobalDrawer {
        id: sidebar

        modal: false
        collapsible: true
        collapsed: sidebarSettings.collapsed
        onCollapsedChanged: sidebarSettings.collapsed = collapsed
        showHeaderWhenCollapsed: false

        // Aberta: quem está usando, com a foto e o nome das Configurações do Sistema
        topContent: [
            RowLayout {
                Layout.fillWidth: true
                Layout.margins: Kirigami.Units.smallSpacing
                visible: !sidebar.collapsed
                spacing: Kirigami.Units.largeSpacing

                Kirigami.Avatar {
                    implicitWidth: Kirigami.Units.iconSizes.large
                    implicitHeight: implicitWidth
                    name: backend.today.user || backend.state.name
                    source: backend.today.avatar ? "file://" + backend.today.avatar : ""
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0

                    QQC2.Label {
                        Layout.fillWidth: true
                        text: backend.today.user ? `Olá, ${backend.today.user}` : "Olá!"
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        text: `${backend.state.name} · ${backend.state.offline ? "sem internet" : "online"}`
                        font: Kirigami.Theme.smallFont
                        color: Kirigami.Theme.disabledTextColor
                        elide: Text.ElideRight
                    }
                }
            }
        ]

        // Borda que se arrasta com o mouse: para a direita abre, para a esquerda recolhe; duplo clique alterna
        MouseArea {
            parent: sidebar.contentItem?.parent ?? sidebar
            anchors { top: parent.top; bottom: parent.bottom; right: parent.right }
            width: Kirigami.Units.smallSpacing * 1.5
            z: 100
            hoverEnabled: true
            cursorShape: Qt.SizeHorCursor
            property real startX: 0
            onPressed: mouse => startX = mouse.x
            onPositionChanged: mouse => {
                if (!pressed)
                    return;
                if (mouse.x - startX > Kirigami.Units.gridUnit && sidebar.collapsed)
                    sidebar.collapsed = false;
                else if (startX - mouse.x > Kirigami.Units.gridUnit && !sidebar.collapsed)
                    sidebar.collapsed = true;
            }
            onDoubleClicked: sidebar.collapsed = !sidebar.collapsed
            QQC2.ToolTip.visible: containsMouse && !pressed
            QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
            QQC2.ToolTip.text: sidebar.collapsed ? "Arraste para a direita para abrir" : "Arraste para a esquerda para recolher"

            Rectangle {
                anchors { top: parent.top; bottom: parent.bottom; right: parent.right }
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
