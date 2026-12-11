// Barra de digitação: estado do assistente, sugestões, anexos, microfone e envio.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import QtQuick.Layouts
import QtQuick.Shapes
import org.kde.kirigami as Kirigami

QQC2.Pane {
    id: composer

    signal sent()
    // Pede a área de atalhos (a página mostra)
    signal shortcutsRequested()

    readonly property var modes: [
        { name: "texto", text: "Texto", detail: "digitar e ler", icon: "input-keyboard" },
        { name: "hibrido", text: "Híbrido", detail: "digitar e ouvir", icon: "audio-volume-high" },
        { name: "voz", text: "Voz", detail: "falar e ouvir", icon: "audio-input-microphone" }
    ]
    readonly property var mode: modes.find(item => item.name === backend.state.mode) ?? modes[0]
    readonly property var stats: backend.state.context_stats ?? ({})

    readonly property string activity: backend.activity.kind
    readonly property bool active: activity === "listening" || activity === "speaking" || backend.busy
    // Na mesma largura da coluna das mensagens: numa janela grande, a caixa não atravessa a tela
    readonly property real columnWidth: Kirigami.Units.gridUnit * 46
    horizontalPadding: Math.max(Kirigami.Units.largeSpacing, (width - columnWidth) / 2)

    readonly property real maximumInputHeight: Math.max(Kirigami.Units.gridUnit * 6, (Window.window?.height ?? 0) * 0.4)
    property int request: 0
    // Último texto visto: o campo do estilo do Plasma avisa "texto mudou" sem mudança (o corretor ortográfico
    // reprocessa o campo), e cada aviso pedia as sugestões de novo, levando a seleção da lista de volta ao primeiro item
    property string seenText: ""
    property var sentMessages: []
    property int recalled: -1
    // Mensagem da fila em edição; -1 quando nenhuma
    property int editing: -1
    onEditingChanged: backend.pauseQueue(editing >= 0)

    function focusInput(): void {
        input.forceActiveFocus();
    }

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

    // Escolhe um modelo do Ollama; se um serviço na nuvem respondia, volta ao local
    function useLocal(name: string): void {
        if (backend.state.brain_name !== "local")
            backend.command("/cerebro local");
        if (name !== backend.state.model)
            backend.command(`/modelo ${name}`);
    }

    function tokens(value: int): string {
        return Number(value || 0).toLocaleString(Qt.locale("pt_BR"), "f", 0);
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
            // O que o assistente está fazendo aparece na própria conversa; aqui fica só a voz
            visible: composer.activity === "listening" || composer.activity === "speaking" || composer.activity === "wake"
            spacing: Kirigami.Units.largeSpacing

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
                    }
                    return "";
                }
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
                        if (text === composer.seenText)
                            return;
                        composer.seenText = text;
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
                id: modeButton

                Layout.alignment: Qt.AlignBottom
                icon.name: composer.mode.icon
                text: `Modo de conversa: ${composer.mode.text} (${composer.mode.detail})`
                display: QQC2.AbstractButton.IconOnly
                down: modeMenu.visible
                QQC2.ToolTip.visible: hovered && !modeMenu.visible
                QQC2.ToolTip.text: text
                onClicked: modeMenu.popup(modeButton, 0, -modeMenu.implicitHeight)

                QQC2.Menu {
                    id: modeMenu

                    QQC2.MenuItem {
                        text: "Texto: digitar e ler"
                        icon.name: "input-keyboard"
                        checkable: true
                        checked: backend.state.mode === "texto"
                        onTriggered: backend.command("/texto")
                    }
                    QQC2.MenuItem {
                        text: "Híbrido: digitar e ouvir"
                        icon.name: "audio-volume-high"
                        checkable: true
                        checked: backend.state.mode === "hibrido"
                        onTriggered: backend.command("/hibrido")
                    }
                    QQC2.MenuItem {
                        text: "Voz: falar e ouvir"
                        icon.name: "audio-input-microphone"
                        checkable: true
                        checked: backend.state.mode === "voz"
                        onTriggered: backend.command("/voz")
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
            spacing: Kirigami.Units.smallSpacing

            // Quem responde: clicar abre a escolha entre os modelos locais e os serviços na nuvem
            QQC2.ToolButton {
                id: brainButton

                // O estilo do Plasma desenharia o texto do botão por cima do conteúdo próprio: o nome fica em 'label'
                readonly property string label: backend.state.brain || backend.state.model

                Layout.maximumWidth: composer.width * 0.55
                down: brainMenu.visible
                Accessible.name: `Modelo: ${label}. Clique para trocar`
                QQC2.ToolTip.visible: hovered && !brainMenu.visible
                QQC2.ToolTip.text: "Trocar o modelo que responde"
                onClicked: {
                    if (!backend.details.models)
                        backend.loadDetails();
                    brainMenu.popup(brainButton, 0, -brainMenu.implicitHeight);
                }

                contentItem: RowLayout {
                    spacing: Kirigami.Units.smallSpacing

                    Kirigami.Icon {
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: implicitWidth
                        source: backend.state.brain_name && backend.state.brain_name !== "local" ? "cloudstatus" : "computer"
                        fallback: "computer"
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        text: brainButton.label
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font: Kirigami.Theme.smallFont
                        color: Kirigami.Theme.disabledTextColor
                    }
                    Kirigami.Icon {
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: implicitWidth
                        source: "arrow-down"
                        opacity: 0.6
                    }
                }

                QQC2.Menu {
                    id: brainMenu

                    readonly property var localModels: backend.details.models ?? []
                    readonly property var cloud: (backend.details.brains ?? []).filter(item => item.configured)

                    QQC2.MenuItem {
                        text: brainMenu.localModels.length > 0 ? "Neste computador" : "Neste computador: o Ollama não está respondendo"
                        enabled: false
                    }
                    QQC2.MenuSeparator {}
                    QQC2.MenuItem {
                        text: brainMenu.cloud.length > 0 ? "Na nuvem, com a sua chave" : "Nenhum serviço na nuvem configurado"
                        enabled: false
                    }
                    QQC2.MenuSeparator {}
                    QQC2.MenuItem {
                        text: "Configurar os serviços na nuvem…"
                        icon.name: "configure"
                        onTriggered: backend.openPage("settings")
                    }
                }
                Instantiator {
                    id: localItems

                    model: brainMenu.localModels
                    delegate: QQC2.MenuItem {
                        required property var modelData

                        text: `${modelData.name} (${modelData.size})`
                        checkable: true
                        checked: backend.state.brain_name === "local" && backend.state.model === modelData.name
                        onTriggered: composer.useLocal(modelData.name)
                    }
                    onObjectAdded: (index, object) => brainMenu.insertItem(1 + index, object)
                    onObjectRemoved: (index, object) => brainMenu.removeItem(object)
                }
                Instantiator {
                    model: brainMenu.cloud
                    delegate: QQC2.Menu {
                        id: service

                        required property var modelData

                        title: `${modelData.label} (${modelData.free ? "cota gratuita" : "pago"})`

                        Instantiator {
                            model: service.modelData.models.length > 0 ? service.modelData.models : [service.modelData.model]
                            delegate: QQC2.MenuItem {
                                required property var modelData

                                text: modelData
                                checkable: true
                                checked: backend.state.brain_name === service.modelData.name && service.modelData.model === modelData
                                onTriggered: backend.command(`/cerebro ${service.modelData.name} ${modelData}`)
                            }
                            onObjectAdded: (index, object) => service.insertItem(index, object)
                            onObjectRemoved: (index, object) => service.removeItem(object)
                        }
                    }
                    onObjectAdded: (index, object) => brainMenu.insertMenu(1 + localItems.count + 2 + index, object)
                    onObjectRemoved: (index, object) => brainMenu.removeMenu(object)
                }
            }
            // Recado curto de um comando ou de um link (some sozinho): no rodapé, sem notificação subindo na tela
            QQC2.Label {
                Layout.fillWidth: true
                Layout.leftMargin: Kirigami.Units.smallSpacing
                text: backend.status
                textFormat: Text.PlainText
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignRight
                color: Kirigami.Theme.disabledTextColor
                font: Kirigami.Theme.smallFont
                opacity: text.length > 0 ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Kirigami.Units.longDuration } }
                QQC2.ToolTip.visible: truncated && hoverHandler.hovered
                QQC2.ToolTip.text: text

                HoverHandler {
                    id: hoverHandler
                }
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
            // Uso de memória da máquina, ao lado do contexto: anel + porcentagem, cor muda quando a memória aperta
            // (leitura leve de /proc). Clicar abre os detalhes (memória, CPU e swap), igual ao botão de contexto.
            QQC2.ToolButton {
                id: memoryButton

                visible: machine.ramTotalGiB > 0
                leftPadding: Kirigami.Units.largeSpacing
                rightPadding: Kirigami.Units.largeSpacing

                readonly property int percent: machine.ramPercent ?? 0
                readonly property color tone: machine.level === "high" ? Kirigami.Theme.negativeTextColor
                    : machine.level === "warn" ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.highlightColor

                down: memoryPopup.visible
                Accessible.name: `Memória: ${percent}% em uso. Clique para ver os detalhes`
                QQC2.ToolTip.visible: hovered && !memoryPopup.visible
                QQC2.ToolTip.text: "Uso de memória da máquina"
                onClicked: memoryPopup.visible ? memoryPopup.close() : memoryPopup.open()

                contentItem: RowLayout {
                    spacing: Kirigami.Units.smallSpacing

                    Item {
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: implicitWidth

                        Shape {
                            anchors.fill: parent
                            preferredRendererType: Shape.CurveRenderer

                            ShapePath {
                                strokeColor: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.2)
                                strokeWidth: 2.5
                                fillColor: "transparent"

                                PathAngleArc {
                                    centerX: Kirigami.Units.iconSizes.small / 2
                                    centerY: centerX
                                    radiusX: centerX - 1.5
                                    radiusY: radiusX
                                    startAngle: 0
                                    sweepAngle: 360
                                }
                            }
                            ShapePath {
                                strokeColor: memoryButton.tone
                                strokeWidth: 2.5
                                fillColor: "transparent"
                                capStyle: ShapePath.RoundCap

                                PathAngleArc {
                                    centerX: Kirigami.Units.iconSizes.small / 2
                                    centerY: centerX
                                    radiusX: centerX - 1.5
                                    radiusY: radiusX
                                    startAngle: -90
                                    sweepAngle: 360 * Math.min(1, memoryButton.percent / 100)

                                    Behavior on sweepAngle {
                                        NumberAnimation { duration: Kirigami.Units.longDuration; easing.type: Easing.OutCubic }
                                    }
                                }
                            }
                        }
                    }
                    QQC2.Label {
                        text: `${memoryButton.percent}%`
                        textFormat: Text.PlainText
                        font: Kirigami.Theme.smallFont
                        color: machine.level === "ok" ? Kirigami.Theme.disabledTextColor : memoryButton.tone
                    }
                }

                QQC2.Popup {
                    id: memoryPopup

                    x: memoryButton.width - width
                    y: -height - Kirigami.Units.smallSpacing
                    width: Kirigami.Units.gridUnit * 19
                    padding: Kirigami.Units.largeSpacing

                    contentItem: ColumnLayout {
                        spacing: Kirigami.Units.smallSpacing

                        Kirigami.Heading {
                            level: 4
                            text: "Uso da máquina"
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            text: `Memória: ${machine.ramUsedGiB.toLocaleString(Qt.locale("pt_BR"), "f", 1)} de ${machine.ramTotalGiB.toLocaleString(Qt.locale("pt_BR"), "f", 1)} GiB (${memoryButton.percent}%)`
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                        }
                        QQC2.ProgressBar {
                            Layout.fillWidth: true
                            from: 0
                            to: 100
                            value: memoryButton.percent
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: Kirigami.Units.smallSpacing
                            columns: 2
                            columnSpacing: Kirigami.Units.largeSpacing
                            rowSpacing: Kirigami.Units.smallSpacing / 2

                            QQC2.Label { Layout.fillWidth: true; text: "Memória em uso"; color: Kirigami.Theme.disabledTextColor }
                            QQC2.Label { text: `${memoryButton.percent}%` }
                            QQC2.Label { Layout.fillWidth: true; text: "Processador"; color: Kirigami.Theme.disabledTextColor }
                            QQC2.Label { text: `${machine.cpuPercent}%` }
                            QQC2.Label { Layout.fillWidth: true; visible: machine.swapPercent > 0; text: "Swap em uso"; color: Kirigami.Theme.disabledTextColor }
                            QQC2.Label { visible: machine.swapPercent > 0; text: `${machine.swapPercent}%` }
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            Layout.topMargin: Kirigami.Units.smallSpacing
                            visible: machine.warning.length > 0
                            text: machine.warning
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            font: Kirigami.Theme.smallFont
                            color: machine.level === "high" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.neutralTextColor
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            Layout.topMargin: machine.warning.length > 0 ? 0 : Kirigami.Units.smallSpacing
                            text: "Medido em tempo real, só enquanto a janela está aberta."
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            font: Kirigami.Theme.smallFont
                            color: Kirigami.Theme.disabledTextColor
                        }
                    }
                }
            }
            // Quanto do contexto do modelo a conversa ocupa; clicar mostra de onde vêm os tokens
            QQC2.ToolButton {
                id: contextButton

                leftPadding: Kirigami.Units.largeSpacing
                rightPadding: Kirigami.Units.largeSpacing

                readonly property int percent: backend.state.context ?? 0
                readonly property color tone: percent >= 95 ? Kirigami.Theme.negativeTextColor
                    : percent >= 80 ? Kirigami.Theme.neutralTextColor : Kirigami.Theme.highlightColor

                down: contextPopup.visible
                Accessible.name: `Contexto: ${percent}% usado. Clique para ver os detalhes`
                QQC2.ToolTip.visible: hovered && !contextPopup.visible
                QQC2.ToolTip.text: "Quanto da memória da conversa já foi usado"
                onClicked: contextPopup.visible ? contextPopup.close() : contextPopup.open()

                contentItem: RowLayout {
                    spacing: Kirigami.Units.smallSpacing

                    Item {
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: implicitWidth

                        Shape {
                            anchors.fill: parent
                            preferredRendererType: Shape.CurveRenderer

                            ShapePath {
                                strokeColor: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.2)
                                strokeWidth: 2.5
                                fillColor: "transparent"

                                PathAngleArc {
                                    centerX: Kirigami.Units.iconSizes.small / 2
                                    centerY: centerX
                                    radiusX: centerX - 1.5
                                    radiusY: radiusX
                                    startAngle: 0
                                    sweepAngle: 360
                                }
                            }
                            ShapePath {
                                strokeColor: contextButton.tone
                                strokeWidth: 2.5
                                fillColor: "transparent"
                                capStyle: ShapePath.RoundCap

                                PathAngleArc {
                                    centerX: Kirigami.Units.iconSizes.small / 2
                                    centerY: centerX
                                    radiusX: centerX - 1.5
                                    radiusY: radiusX
                                    startAngle: -90
                                    sweepAngle: 360 * Math.min(1, contextButton.percent / 100)

                                    Behavior on sweepAngle {
                                        NumberAnimation { duration: Kirigami.Units.longDuration; easing.type: Easing.OutCubic }
                                    }
                                }
                            }
                        }
                    }
                    QQC2.Label {
                        text: `${contextButton.percent}%`
                        textFormat: Text.PlainText
                        font: Kirigami.Theme.smallFont
                        color: contextButton.percent >= 80 ? contextButton.tone : Kirigami.Theme.disabledTextColor
                    }
                }

                QQC2.Popup {
                    id: contextPopup

                    readonly property int used: (composer.stats.system ?? 0) + (composer.stats.conversation ?? 0)
                    readonly property int limit: composer.stats.limit ?? 0

                    x: contextButton.width - width
                    y: -height - Kirigami.Units.smallSpacing
                    width: Kirigami.Units.gridUnit * 19
                    padding: Kirigami.Units.largeSpacing

                    contentItem: ColumnLayout {
                        spacing: Kirigami.Units.smallSpacing

                        Kirigami.Heading {
                            level: 4
                            text: "Contexto da conversa"
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            text: `≈ ${composer.tokens(contextPopup.used)} de ${composer.tokens(contextPopup.limit)} tokens (${contextButton.percent}%)`
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                        }
                        QQC2.ProgressBar {
                            Layout.fillWidth: true
                            from: 0
                            to: Math.max(1, contextPopup.limit)
                            value: contextPopup.used
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: Kirigami.Units.smallSpacing
                            columns: 2
                            columnSpacing: Kirigami.Units.largeSpacing
                            rowSpacing: Kirigami.Units.smallSpacing / 2

                            QQC2.Label { Layout.fillWidth: true; text: "Instruções e habilidades"; color: Kirigami.Theme.disabledTextColor }
                            QQC2.Label { text: composer.tokens(composer.stats.system) }
                            QQC2.Label {
                                Layout.fillWidth: true
                                text: `Conversa (${composer.stats.questions ?? 0} ${(composer.stats.questions ?? 0) === 1 ? "pergunta" : "perguntas"})`
                                color: Kirigami.Theme.disabledTextColor
                            }
                            QQC2.Label { text: composer.tokens(composer.stats.conversation) }
                            QQC2.Label { Layout.fillWidth: true; text: "Livre"; color: Kirigami.Theme.disabledTextColor }
                            QQC2.Label { text: composer.tokens(Math.max(0, contextPopup.limit - contextPopup.used)) }
                            QQC2.Label {
                                Layout.fillWidth: true
                                visible: backend.state.document.length > 0
                                text: "Documento aberto"
                                color: Kirigami.Theme.disabledTextColor
                            }
                            QQC2.Label {
                                Layout.maximumWidth: Kirigami.Units.gridUnit * 9
                                visible: backend.state.document.length > 0
                                text: backend.state.document
                                elide: Text.ElideMiddle
                            }
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            Layout.topMargin: Kirigami.Units.smallSpacing
                            text: `Quando a conversa passa de ${composer.tokens(composer.stats.budget)} tokens, as mensagens mais antigas viram um resumo sozinhas. Os números são estimados.`
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            font: Kirigami.Theme.smallFont
                            color: Kirigami.Theme.disabledTextColor
                        }
                        RowLayout {
                            Layout.topMargin: Kirigami.Units.smallSpacing
                            spacing: Kirigami.Units.smallSpacing

                            QQC2.Button {
                                text: "Resumir agora"
                                icon.name: "view-list-text"
                                enabled: (composer.stats.questions ?? 0) > 0 && !backend.busy
                                onClicked: {
                                    contextPopup.close();
                                    backend.send("/compact");
                                }
                            }
                            QQC2.Button {
                                text: "Nova conversa"
                                icon.name: "document-new"
                                enabled: backend.conversation.count > 0
                                onClicked: {
                                    contextPopup.close();
                                    backend.newConversation();
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
