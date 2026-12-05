// Janela principal: barra lateral com as páginas e o diálogo de autorização.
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

    globalDrawer: Kirigami.GlobalDrawer {
        modal: false
        collapsible: true
        collapsed: true
        showHeaderWhenCollapsed: false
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
