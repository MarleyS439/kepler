// Barra de digitação: estado do assistente, sugestões, anexos, microfone e envio.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

QQC2.Pane {
    id: composer

    signal sent()

    readonly property string activity: backend.activity.kind
    readonly property bool active: activity === "listening" || activity === "speaking" || backend.busy
    readonly property real maximumInputHeight: Math.max(Kirigami.Units.gridUnit * 6, (Window.window?.height ?? 0) * 0.4)
    property int request: 0
    property var sentMessages: []
    property int recalled: -1
    // Mensagem da fila em edição; -1 quando nenhuma
    property int editing: -1
    onEditingChanged: backend.pauseQueue(editing >= 0)

    function suggest(text: string): void {
        input.text = text;
        input.cursorPosition = text.length;
        input.forceActiveFocus();
    }

    function insert(text: string): void {
        if (!text)
            return;
        const before = input.text.slice(0, input.cursorPosition);
        input.insert(input.cursorPosition, (before && !before.endsWith(" ") ? " " : "") + text + " ");
        input.forceActiveFocus();
    }

    function submit(): void {
        const text = input.text.trim();
        if (!text)
            return;
        sentMessages = [text, ...sentMessages.filter(old => old !== text)].slice(0, 50);
        recalled = -1;
        popup.close();
        input.clear();
        backend.send(text);
        sent();
    }

    function recall(step: int): void {
        const next = Math.max(-1, Math.min(sentMessages.length - 1, recalled + step));
        if (next === recalled)
            return;
        recalled = next;
        const text = next < 0 ? "" : sentMessages[next];
        input.text = text;
        input.cursorPosition = text.length;
    }

    function ask(requested: bool): void {
        request += 1;
        backend.complete(request, input.text.slice(0, input.cursorPosition), requested);
    }

    function accept(index: int): void {
        const option = options.model[index];
        if (!option)
            return;
        const rest = input.text.slice(input.cursorPosition);
        popup.close();
        input.text = option.text + rest;
        input.cursorPosition = option.text.length;
        // Uma pasta ou um comando com opções: já mostra o passo seguinte
        if (option.text.endsWith("/") || (option.text.startsWith("/") && option.text.endsWith(" ")))
            ask(false);
    }

    Connections {
        target: backend
        function onForgotten(): void {
            composer.sentMessages = [];
            composer.recalled = -1;
        }
        function onQueueChanged(): void {
            if (composer.editing >= 0 && !backend.queue.some(item => item.id === composer.editing))
                composer.editing = -1;
        }
    }

    padding: Kirigami.Units.largeSpacing
    Kirigami.Theme.colorSet: Kirigami.Theme.Window
    Kirigami.Theme.inherit: false

    Connections {
        target: backend
        function onCompletions(request: int, items: list<var>): void {
            if (request !== composer.request || !input.activeFocus)
                return;
            options.model = items;
            options.currentIndex = 0;
            if (items.length > 0)
                popup.open();
            else
                popup.close();
        }
        function onActivityChanged(): void {
            if (backend.activity.kind !== "working")
                elapsed.seconds = 0;
        }
    }

    Shortcut {
        sequence: "Ctrl+M"
        onActivated: composer.active ? backend.stop() : backend.listen()
    }
    Shortcut {
        sequence: "Escape"
        enabled: composer.active && !popup.visible && composer.editing < 0
        onActivated: backend.stop()
    }

    FileDialog {
        id: files
        title: "Escolher arquivos"
        fileMode: FileDialog.OpenFiles
        onAccepted: composer.insert(backend.pathsToText(selectedFiles))
    }

    contentItem: ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            Layout.minimumHeight: Kirigami.Units.gridUnit * 1.6
            visible: composer.active || composer.activity === "wake"
            spacing: Kirigami.Units.largeSpacing

            QQC2.BusyIndicator {
                visible: composer.activity === "working"
                running: visible && Window.window?.visible
                implicitWidth: Kirigami.Units.iconSizes.smallMedium
                implicitHeight: implicitWidth
            }
            Wave {
                visible: composer.activity === "listening" || composer.activity === "speaking"
                levels: backend.levels
                strong: composer.activity === "speaking" || backend.activity.speaking
            }
            QQC2.Label {
                Layout.fillWidth: true
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: Kirigami.Theme.disabledTextColor
                text: {
                    switch (composer.activity) {
                    case "listening": return backend.activity.speaking ? "Ouvindo" : "Pode falar, ou digite";
                    case "speaking": return "Esc interrompe a fala";
                    case "wake": return `Diga "${backend.activity.label}", ou digite`;
                    case "working":
                        return backend.activity.label + "…" + (elapsed.seconds > 0 ? ` ${elapsed.seconds}s` : "") + (backend.activity.reason ? ` · ${backend.activity.reason}` : "");
                    }
                    return "";
                }
            }
            Timer {
                id: elapsed
                property int seconds: 0
                interval: 1000
                repeat: true
                running: composer.activity === "working"
                onTriggered: seconds += 1
            }
        }

        // Mensagens enviadas durante uma resposta, à espera da vez
        ColumnLayout {
            Layout.fillWidth: true
            visible: backend.queue.length > 0
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                Kirigami.Icon {
                    source: "view-list-symbolic"
                    implicitWidth: Kirigami.Units.iconSizes.small
                    implicitHeight: implicitWidth
                    color: Kirigami.Theme.disabledTextColor
                }
                QQC2.Label {
                    Layout.fillWidth: true
                    text: (backend.queue.length === 1 ? "1 mensagem na fila" : `${backend.queue.length} mensagens na fila`) + " · enviadas quando a resposta terminar"
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font: Kirigami.Theme.smallFont
                    color: Kirigami.Theme.disabledTextColor
                }
                QQC2.ToolButton {
                    visible: backend.queue.length > 1
                    text: "Limpar a fila"
                    font: Kirigami.Theme.smallFont
                    onClicked: {
                        composer.editing = -1;
                        backend.clearQueue();
                    }
                }
            }

            Repeater {
                model: backend.queue

                delegate: RowLayout {
                    id: queued

                    required property var modelData
                    required property int index
                    readonly property bool editing: composer.editing === modelData.id

                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing

                    function save(): void {
                        backend.editQueued(modelData.id, editor.text);
                        composer.editing = -1;
                        input.forceActiveFocus();
                    }

                    function discard(): void {
                        composer.editing = -1;
                        input.forceActiveFocus();
                    }

                    QQC2.Label {
                        Layout.alignment: queued.editing ? Qt.AlignVCenter : Qt.AlignTop
                        Layout.preferredWidth: Kirigami.Units.gridUnit
                        horizontalAlignment: Text.AlignRight
                        text: `${queued.index + 1}.`
                        font: Kirigami.Theme.smallFont
                        color: Kirigami.Theme.disabledTextColor
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        visible: !queued.editing
                        text: queued.modelData.text
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight

                        TapHandler {
                            onDoubleTapped: composer.editing = queued.modelData.id
                        }
                    }
                    QQC2.TextField {
                        id: editor

                        Layout.fillWidth: true
                        visible: queued.editing
                        onVisibleChanged: {
                            if (visible) {
                                text = queued.modelData.text;
                                selectAll();
                                forceActiveFocus();
                            }
                        }
                        Keys.onReturnPressed: queued.save()
                        Keys.onEnterPressed: queued.save()
                        Keys.onEscapePressed: queued.discard()
                    }
                    QQC2.ToolButton {
                        Layout.alignment: Qt.AlignTop
                        icon.name: queued.editing ? "dialog-ok-apply" : "document-edit"
                        text: queued.editing ? "Salvar (Enter)" : "Editar"
                        display: QQC2.AbstractButton.IconOnly
                        QQC2.ToolTip.visible: hovered
                        QQC2.ToolTip.text: text
                        onClicked: queued.editing ? queued.save() : composer.editing = queued.modelData.id
                    }
                    QQC2.ToolButton {
                        Layout.alignment: Qt.AlignTop
                        icon.name: queued.editing ? "edit-undo" : "edit-delete-remove"
                        text: queued.editing ? "Desfazer a edição (Esc)" : "Tirar da fila"
                        display: QQC2.AbstractButton.IconOnly
                        QQC2.ToolTip.visible: hovered
                        QQC2.ToolTip.text: text
                        onClicked: {
                            if (queued.editing) {
                                queued.discard();
                            } else {
                                backend.unqueue(queued.modelData.id);
                                input.forceActiveFocus();
                            }
                        }
                    }
                }
            }
        }

        RowLayout {
            spacing: Kirigami.Units.smallSpacing

            QQC2.ToolButton {
                Layout.alignment: Qt.AlignBottom
                icon.name: "mail-attachment"
                text: "Incluir arquivos"
                display: QQC2.AbstractButton.IconOnly
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: text
                onClicked: files.open()
            }
            QQC2.ScrollView {
                Layout.fillWidth: true
                // Cresce com o texto até ocupar boa parte da janela; daí em diante, rola
                Layout.preferredHeight: Math.min(input.contentHeight + input.topPadding + input.bottomPadding, composer.maximumInputHeight)
                Layout.minimumHeight: Math.min(input.implicitHeight, Kirigami.Units.gridUnit * 2)
                QQC2.ScrollBar.horizontal.policy: QQC2.ScrollBar.AlwaysOff

                QQC2.TextArea {
                    id: input

                    placeholderText: backend.busy ? "Escreva a próxima: ela entra na fila" : "Escreva uma mensagem, ou / para os comandos"
                    wrapMode: TextEdit.Wrap
                    textFormat: TextEdit.PlainText
                    focus: true
                    Component.onCompleted: {
                        text = backend.draft;
                        cursorPosition = text.length;
                        forceActiveFocus();
                    }
                    onTextChanged: {
                        if (!backend.draft && text)
                            backend.wakeModel();
                        backend.draft = text;
                        const before = text.slice(0, cursorPosition);
                        if (activeFocus && /^\/|(^|\s)(@|~\/|\.{0,2}\/)\S*$/.test(before))
                            Qt.callLater(composer.ask, false);
                        else
                            popup.close();
                    }
                    Keys.onPressed: event => {
                        const plain = !(event.modifiers & (Qt.ShiftModifier | Qt.AltModifier | Qt.ControlModifier));
                        const enter = event.key === Qt.Key_Return || event.key === Qt.Key_Enter;
                        event.accepted = true;
                        if (popup.visible && event.key === Qt.Key_Down)
                            options.currentIndex = (options.currentIndex + 1) % options.count;
                        else if (popup.visible && event.key === Qt.Key_Up)
                            options.currentIndex = (options.currentIndex + options.count - 1) % options.count;
                        else if (popup.visible && event.key === Qt.Key_Escape)
                            popup.close();
                        else if (event.key === Qt.Key_Tab && plain)
                            popup.visible ? composer.accept(options.currentIndex) : composer.ask(true);
                        else if (enter && plain && popup.visible && options.model[options.currentIndex]?.text.trim() !== text.trim())
                            composer.accept(options.currentIndex);
                        else if (enter && plain)
                            composer.submit();
                        else if (event.key === Qt.Key_Up && plain && (composer.recalled >= 0 || !text))
                            composer.recall(1);
                        else if (event.key === Qt.Key_Down && plain && composer.recalled >= 0)
                            composer.recall(-1);
                        else
                            event.accepted = false;
                    }

                    QQC2.Popup {
                        id: popup

                        y: -height - Kirigami.Units.smallSpacing
                        width: Math.min(composer.width - Kirigami.Units.gridUnit * 2, Kirigami.Units.gridUnit * 34)
                        height: Math.min(options.contentHeight, Kirigami.Units.gridUnit * 14) + topPadding + bottomPadding
                        padding: Kirigami.Units.smallSpacing
                        focus: false
                        closePolicy: QQC2.Popup.CloseOnPressOutside

                        contentItem: QQC2.ScrollView {
                            QQC2.ScrollBar.horizontal.policy: QQC2.ScrollBar.AlwaysOff

                            ListView {
                                id: options

                                clip: true
                                model: []
                                highlightMoveDuration: 0
                                delegate: QQC2.ItemDelegate {
                                    id: option

                                    required property var modelData
                                    required property int index

                                    width: ListView.view.width
                                    highlighted: ListView.isCurrentItem
                                    focusPolicy: Qt.NoFocus
                                    onClicked: composer.accept(index)
                                    contentItem: RowLayout {
                                        spacing: Kirigami.Units.largeSpacing

                                        QQC2.Label {
                                            text: option.modelData.label
                                            textFormat: Text.PlainText
                                            color: option.highlighted ? Kirigami.Theme.highlightedTextColor : Kirigami.Theme.textColor
                                        }
                                        QQC2.Label {
                                            Layout.fillWidth: true
                                            text: option.modelData.detail
                                            textFormat: Text.PlainText
                                            elide: Text.ElideRight
                                            horizontalAlignment: Text.AlignRight
                                            font: Kirigami.Theme.smallFont
                                            color: option.highlighted ? Kirigami.Theme.highlightedTextColor : Kirigami.Theme.disabledTextColor
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            QQC2.ToolButton {
                Layout.alignment: Qt.AlignBottom
                visible: !composer.active
                icon.name: "audio-input-microphone"
                text: "Falar (Ctrl+M)"
                display: QQC2.AbstractButton.IconOnly
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: text
                onClicked: backend.listen()
            }
            QQC2.Button {
                Layout.alignment: Qt.AlignBottom
                visible: composer.active
                icon.name: composer.activity === "listening" ? "dialog-ok-apply" : "media-playback-stop"
                text: composer.activity === "listening" ? "Concluir" : "Parar"
                onClicked: backend.stop()
            }
            QQC2.Button {
                Layout.alignment: Qt.AlignBottom
                icon.name: "document-send"
                text: backend.busy || backend.queue.length > 0 ? "Pôr na fila" : "Enviar"
                highlighted: true
                enabled: input.text.trim().length > 0
                onClicked: composer.submit()
            }
        }

        RowLayout {
            spacing: Kirigami.Units.largeSpacing

            QQC2.Label {
                Layout.fillWidth: true
                text: backend.state.brain || backend.state.model
                textFormat: Text.PlainText
                elide: Text.ElideRight
                font: Kirigami.Theme.smallFont
                color: Kirigami.Theme.disabledTextColor
            }
            QQC2.ToolButton {
                visible: backend.state.document.length > 0
                icon.name: "window-close"
                text: backend.state.document
                font: Kirigami.Theme.smallFont
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: "Documento aberto. Clique para fechar"
                onClicked: backend.command("/doc limpar")
            }
            QQC2.Label {
                text: `contexto ${backend.state.context}%`
                textFormat: Text.PlainText
                font: Kirigami.Theme.smallFont
                color: backend.state.context >= 80 ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.disabledTextColor
            }
        }
    }
}
