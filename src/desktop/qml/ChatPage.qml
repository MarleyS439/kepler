// Conversa e barra de digitação.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page

    property bool searching: false

    function openSearch(): void {
        searching = true;
        search.forceActiveFocus();
        search.selectAll();
    }

    // Põe um texto na caixa de digitar, para a pessoa completar (vem da página de exemplos)
    function suggest(text: string): void {
        composer.suggest(text);
    }

    function closeSearch(): void {
        searching = false;
        search.text = "";
        composer.focusInput();
    }

    title: backend.state.name
    padding: 0
    Kirigami.Theme.colorSet: Kirigami.Theme.View
    Kirigami.Theme.inherit: false

    actions: [
        Kirigami.Action {
            text: "Nova conversa"
            icon.name: "document-new"
            shortcut: "Ctrl+N"
            enabled: backend.conversation.count > 0
            onTriggered: backend.newConversation()
        },
        Kirigami.Action {
            text: "Buscar na conversa"
            icon.name: "edit-find"
            shortcut: "Ctrl+F"
            displayHint: Kirigami.DisplayHint.IconOnly
            enabled: backend.conversation.count > 0
            onTriggered: page.openSearch()
        },
        Kirigami.Action {
            text: backend.state.offline ? "Sem internet" : "Online"
            icon.name: backend.state.offline ? "network-offline" : "network-connect"
            displayHint: Kirigami.DisplayHint.IconOnly
            tooltip: backend.state.offline ? "Sem internet: as funções que usam a internet estão bloqueadas. Clique para liberar"
                                           : "Online. Clique para bloquear as funções que usam a internet"
            onTriggered: backend.command(backend.state.offline ? "/online" : "/offline")
        },
        Kirigami.Action {
            text: "Olhos"
            icon.name: "camera-web"
            checkable: true
            checked: backend.eyes.on ?? false
            displayHint: Kirigami.DisplayHint.IconOnly
            tooltip: backend.eyes.on ? "Olhos ligados: a câmera está reconhecendo objetos. Clique para desligar" : "Olhos desligados. Clique para a câmera reconhecer objetos"
            onTriggered: backend.setEyes(checked)
        },
        Kirigami.Action {
            text: "O que posso pedir"
            icon.name: "help-hint"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: applicationWindow().pageStack.push(Qt.resolvedUrl("ExamplesPage.qml"))
        },
        Kirigami.Action {
            text: "Atalhos"
            icon.name: "configure-shortcuts"
            shortcut: "F1"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: shortcuts.open()
        },
        Kirigami.Action {
            text: "Salvar a conversa"
            icon.name: "document-save"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            onTriggered: backend.command("/save")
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
            onTriggered: backend.send("/help")
        },
        Kirigami.Action {
            separator: true
            displayHint: Kirigami.DisplayHint.AlwaysHide
        },
        Kirigami.Action {
            text: "Excluir esta conversa…"
            icon.name: "edit-delete"
            displayHint: Kirigami.DisplayHint.AlwaysHide
            enabled: backend.conversation.count > 0
            onTriggered: removal.open()
        }
    ]

    Shortcut {
        sequence: "Ctrl+End"
        onActivated: {
            list.following = true;
            list.toEnd();
        }
    }

    // Topo da conversa: a faixa de memória no aperto forte e a busca (Ctrl+F: Enter vai ao próximo resultado,
    // Shift+Enter ao anterior, Esc fecha)
    header: ColumnLayout {
        spacing: 0

        // Memória quase no limite: uma faixa parada no alto, no lugar de avisos subindo na tela. Some quando a memória
        // volta ao normal; dispensada, só volta num próximo aperto
        Kirigami.InlineMessage {
            id: memoryBanner
            objectName: "memoryBanner"

            property bool dismissed: false

            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.smallSpacing
            type: Kirigami.MessageType.Warning
            position: Kirigami.InlineMessage.Position.Header
            visible: machine.level === "high" && !dismissed
            text: machine.warning
            actions: Kirigami.Action {
                text: "Dispensar"
                icon.name: "dialog-close"
                onTriggered: memoryBanner.dismissed = true
            }

            Connections {
                target: machine
                function onChanged(): void {
                    if (machine.level !== "high")
                        memoryBanner.dismissed = false;
                }
            }
        }
        QQC2.ToolBar {
            Layout.fillWidth: true
            visible: page.searching
            position: QQC2.ToolBar.Header

            contentItem: RowLayout {
                spacing: Kirigami.Units.smallSpacing

                Kirigami.SearchField {
                    id: search

                    Layout.fillWidth: true
                    Layout.maximumWidth: Kirigami.Units.gridUnit * 24
                    placeholderText: "Buscar na conversa"
                    autoAccept: false
                    onTextChanged: list.search(text)
                    Keys.onReturnPressed: event => list.step(event.modifiers & Qt.ShiftModifier ? -1 : 1)
                    Keys.onEnterPressed: event => list.step(event.modifiers & Qt.ShiftModifier ? -1 : 1)
                    Keys.onEscapePressed: page.closeSearch()
                }
                QQC2.Label {
                    text: !search.text ? "" : list.matches.length === 0 ? "Nada encontrado" : `${list.matchIndex + 1} de ${list.matches.length}`
                    textFormat: Text.PlainText
                    color: search.text && list.matches.length === 0 ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.disabledTextColor
                }
                QQC2.ToolButton {
                    icon.name: "go-up"
                    text: "Anterior (Shift+Enter)"
                    display: QQC2.AbstractButton.IconOnly
                    enabled: list.matches.length > 1
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: list.step(-1)
                }
                QQC2.ToolButton {
                    icon.name: "go-down"
                    text: "Próximo (Enter)"
                    display: QQC2.AbstractButton.IconOnly
                    enabled: list.matches.length > 1
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: list.step(1)
                }
                Item {
                    Layout.fillWidth: true
                }
                QQC2.ToolButton {
                    icon.name: "dialog-close"
                    text: "Fechar a busca (Esc)"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: page.closeSearch()
                }
            }
        }
    }

    ListView {
        id: list

        anchors.rightMargin: sidePreviewPanel.visible ? sidePreviewPanel.width : 0

        // Acompanha o fim da conversa, a menos que a pessoa tenha rolado para reler algo
        property bool following: true
        // Respostas que já estavam à vista; as que chegam depois, com a lista rolada para cima, contam como novas
        property int seenReplies: 0
        readonly property int newReplies: Math.max(0, backend.conversation.replies - seenReplies)
        // Linhas encontradas pela busca e qual está em foco
        property var matches: []
        property int matchIndex: 0

        function toEnd(): void {
            if (following)
                positionViewAtEnd();
        }

        function search(text: string): void {
            matches = backend.conversation.find(text);
            matchIndex = Math.max(0, matches.length - 1);
            reveal();
        }

        function step(direction: int): void {
            if (matches.length === 0)
                return;
            matchIndex = (matchIndex + direction + matches.length) % matches.length;
            reveal();
        }

        function reveal(): void {
            if (matches.length === 0)
                return;
            following = false;
            positionViewAtIndex(matches[matchIndex], ListView.Center);
        }

        onFollowingChanged: if (following) seenReplies = backend.conversation.replies

        Connections {
            target: backend.conversation
            function onRepliesChanged(): void {
                if (list.following || backend.conversation.replies < list.seenReplies)
                    list.seenReplies = backend.conversation.replies;
            }
            function onCountChanged(): void {
                if (page.searching && search.text)
                    list.matches = backend.conversation.find(search.text);
            }
        }

        model: backend.conversation
        spacing: Kirigami.Units.smallSpacing
        header: Item { implicitHeight: Kirigami.Units.largeSpacing }
        // O que o assistente está fazendo, na própria conversa, até o texto da resposta começar a chegar
        footer: Item {
            width: ListView.view.width
            implicitHeight: (waiting.visible ? waiting.implicitHeight + Kirigami.Units.largeSpacing : 0) + Kirigami.Units.largeSpacing * 2

            RowLayout {
                id: waiting

                readonly property int columnWidth: Math.min(parent.width - Kirigami.Units.gridUnit * 2, Kirigami.Units.gridUnit * 46)

                x: Math.round((parent.width - columnWidth) / 2)
                y: Kirigami.Units.largeSpacing
                width: columnWidth
                visible: backend.busy && backend.activity.kind === "working"
                spacing: Kirigami.Units.smallSpacing
                Accessible.role: Accessible.StaticText
                Accessible.name: status.text

                // Com a resposta já começada (depois de uma ferramenta), não repete o nome
                Kirigami.Icon {
                    visible: !backend.answered
                    source: "kepler"
                    fallback: Qt.resolvedUrl("../../../assets/icons/themes/breeze/apps/48/kepler.png")
                    implicitWidth: Kirigami.Units.iconSizes.smallMedium
                    implicitHeight: implicitWidth
                }
                QQC2.Label {
                    visible: !backend.answered
                    text: backend.state.name
                    textFormat: Text.PlainText
                    font.bold: true
                }
                Pulse {
                    Layout.leftMargin: Kirigami.Units.smallSpacing
                    implicitWidth: Kirigami.Units.iconSizes.smallMedium
                }
                QQC2.Label {
                    id: status

                    Layout.fillWidth: true
                    text: backend.activity.label + "…" + (elapsed.seconds > 0 ? ` ${elapsed.seconds}s` : "")
                          + (backend.activity.reason ? ` · ${backend.activity.reason}` : "")
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: Kirigami.Theme.disabledTextColor
                }
                Timer {
                    id: elapsed

                    property int seconds: 0

                    interval: 1000
                    repeat: true
                    running: waiting.visible
                    onRunningChanged: if (!running) seconds = 0
                    onTriggered: seconds += 1
                }
            }
        }
        cacheBuffer: height
        reuseItems: false
        delegate: Message {
            width: ListView.view.width
            found: page.searching && list.matches.includes(index)
            current: found && list.matches[list.matchIndex] === index
            onEditRequested: text => composer.suggest(text)
        }

        onMovementEnded: following = atYEnd
        onContentHeightChanged: Qt.callLater(toEnd)
        onHeightChanged: Qt.callLater(toEnd)
        Component.onCompleted: {
            // A conversa já carregada ao abrir a página conta como vista
            seenReplies = backend.conversation.replies;
            Qt.callLater(toEnd);
        }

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

            readonly property bool planner: backend.today.routine_total !== undefined
            readonly property var examples: backend.today.examples ?? []
            // Ideias sorteadas entre os exemplos que funcionam agora; "Outras ideias" sorteia de novo
            property var ideas: []

            function shuffle(): void {
                // Curtas, para caber no botão sem cortar
                const pool = examples.filter(item => item.ready && item.complete && item.text.length <= 40);
                for (let i = pool.length - 1; i > 0; i--) {
                    const j = Math.floor(Math.random() * (i + 1));
                    [pool[i], pool[j]] = [pool[j], pool[i]];
                }
                // Um de cada assunto antes de repetir, para variar
                const seen = new Set(), first = [], rest = [];
                for (const item of pool)
                    (seen.has(item.group) ? rest : (seen.add(item.group), first)).push(item);
                ideas = first.concat(rest).slice(0, 6);
            }

            anchors.centerIn: parent
            width: Math.min(parent.width - Kirigami.Units.gridUnit * 4, Kirigami.Units.gridUnit * 32)
            visible: backend.conversation.count === 0
            spacing: Kirigami.Units.largeSpacing
            onVisibleChanged: if (visible) backend.loadToday()
            onExamplesChanged: shuffle()
            Component.onCompleted: backend.loadToday()

            Connections {
                target: backend
                // Ligar ou desligar a integração em Configurações atualiza o resumo
                function onDetailsChanged(): void {
                    if (welcome.visible)
                        backend.loadToday();
                }
            }

            Kirigami.Icon {
                Layout.alignment: Qt.AlignHCenter
                source: "kepler"
                fallback: Qt.resolvedUrl("../../../assets/icons/themes/breeze/apps/48/kepler.png")
                implicitWidth: Kirigami.Units.gridUnit * 4
                implicitHeight: implicitWidth
            }
            Kirigami.Heading {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                text: {
                    const hour = new Date().getHours();
                    const hello = hour < 5 ? "Boa noite" : hour < 12 ? "Bom dia" : hour < 18 ? "Boa tarde" : "Boa noite";
                    const name = backend.today.user ?? "";
                    return name ? `${hello}, ${name}!` : `${hello}!`;
                }
                wrapMode: Text.Wrap
            }
            QQC2.Label {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                text: "Pergunte, peça ou fale. Eu uso as habilidades do computador por você."
                wrapMode: Text.Wrap
                color: Kirigami.Theme.disabledTextColor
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
                                const parts = [day.tasks_today > 1 ? `${day.tasks_today} tarefas para hoje` : day.tasks_today === 1 ? "1 tarefa para hoje" : "nenhuma tarefa para hoje"];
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

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: Kirigami.Units.smallSpacing

                Kirigami.Heading {
                    Layout.fillWidth: true
                    level: 5
                    text: "Que tal…"
                    color: Kirigami.Theme.disabledTextColor
                }
                QQC2.ToolButton {
                    icon.name: "view-refresh"
                    text: "Outras ideias"
                    font: Kirigami.Theme.smallFont
                    onClicked: welcome.shuffle()
                }
            }
            GridLayout {
                Layout.fillWidth: true
                // Colunas iguais mantêm o conjunto centralizado; em janela estreita, uma só
                columns: parent.width > Kirigami.Units.gridUnit * 24 ? 2 : 1
                uniformCellWidths: true
                columnSpacing: Kirigami.Units.smallSpacing
                rowSpacing: Kirigami.Units.smallSpacing

                Repeater {
                    model: welcome.ideas

                    QQC2.Button {
                        required property var modelData

                        Layout.fillWidth: true
                        icon.name: modelData.icon
                        text: modelData.text.charAt(0).toUpperCase() + modelData.text.slice(1)
                        QQC2.ToolTip.visible: hovered
                        QQC2.ToolTip.text: `Enviar “${modelData.text}”`
                        onClicked: backend.send(modelData.text)
                    }
                }
            }
            QQC2.Button {
                Layout.alignment: Qt.AlignHCenter
                flat: true
                icon.name: "help-hint"
                text: "Ver tudo o que posso fazer"
                onClicked: applicationWindow().pageStack.push(Qt.resolvedUrl("ExamplesPage.qml"))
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

    QQC2.Button {
        parent: page
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: Kirigami.Units.gridUnit * 1.5; bottomMargin: (page.footer?.height ?? 0) + Kirigami.Units.largeSpacing }
        visible: !list.following && !list.atYEnd && list.count > 0
        icon.name: "go-down"
        // Respostas que chegaram enquanto a pessoa relia lá em cima
        text: list.newReplies === 0 ? "Ir para o fim (Ctrl+End)"
            : list.newReplies === 1 ? "1 resposta nova" : `${list.newReplies} respostas novas`
        display: list.newReplies > 0 ? QQC2.AbstractButton.TextBesideIcon : QQC2.AbstractButton.IconOnly
        highlighted: list.newReplies > 0
        QQC2.ToolTip.visible: hovered && list.newReplies === 0
        QQC2.ToolTip.text: text
        onClicked: {
            list.following = true;
            list.toEnd();
        }
    }

    Shortcuts {
        id: shortcuts

        parent: page.QQC2.Overlay.overlay
        onActionRequested: command => command === "nova" ? backend.newConversation() : backend.send(command)
    }

    Rectangle {
        id: sidePreviewPanel

        parent: page
        readonly property bool isOpen: (typeof backend !== "undefined" && backend && backend.sidePreview && backend.sidePreview.open) || false
        property bool showCode: false
        property var separateWindow: null
        property int panelWidth: Math.max(320, Math.min(Math.round(page.width * 0.46), 580))

        visible: isOpen
        width: Math.max(260, Math.min(panelWidth, Math.round(page.width * 0.78)))
        anchors { top: parent.top; bottom: parent.bottom; right: parent.right }
        color: Kirigami.Theme.backgroundColor
        z: 5

        Rectangle {
            id: resizeHandle

            anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
            width: 5
            color: resizeArea.containsMouse || resizeArea.pressed
                ? Kirigami.Theme.highlightColor
                : Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.16)

            MouseArea {
                id: resizeArea

                anchors { fill: parent; leftMargin: -3; rightMargin: -3 }
                hoverEnabled: true
                cursorShape: Qt.SizeHorCursor
                property real startX: 0
                property int startWidth: 0
                onPressed: mouse => {
                    startX = mapToItem(page, mouse.x, 0).x;
                    startWidth = sidePreviewPanel.width;
                }
                onPositionChanged: mouse => {
                    if (!pressed)
                        return;
                    const currentX = mapToItem(page, mouse.x, 0).x;
                    sidePreviewPanel.panelWidth = Math.max(260, Math.min(startWidth + Math.round(startX - currentX), Math.round(page.width * 0.78)));
                }
            }
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.leftMargin: resizeHandle.width
            spacing: 0

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: sideBar.implicitHeight + Kirigami.Units.smallSpacing * 2
                color: Kirigami.Theme.alternateBackgroundColor

                RowLayout {
                    id: sideBar

                    anchors { fill: parent; leftMargin: Kirigami.Units.largeSpacing; rightMargin: Kirigami.Units.smallSpacing }
                    spacing: 2

                    QQC2.Label {
                        Layout.fillWidth: true
                        text: sidePreviewPanel.showCode
                            ? `Código (${backend.sidePreview.lang ?? "html"})`
                            : `Visualização (${backend.sidePreview.lang ?? "html"})`
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font: Kirigami.Theme.smallFont
                        color: Kirigami.Theme.disabledTextColor
                    }
                    QQC2.ToolButton {
                        icon.name: sidePreviewPanel.showCode ? "view-preview" : "code-context"
                        text: sidePreviewPanel.showCode ? "Visualizar" : "Código"
                        display: QQC2.AbstractButton.TextBesideIcon
                        checkable: true
                        checked: sidePreviewPanel.showCode
                        onToggled: sidePreviewPanel.showCode = checked
                    }
                    QQC2.ToolButton {
                        visible: !sidePreviewPanel.showCode
                        icon.name: "view-refresh"
                        text: "Recarregar"
                        display: QQC2.AbstractButton.IconOnly
                        QQC2.ToolTip.visible: hovered
                        QQC2.ToolTip.text: text
                        onClicked: if (sidePreviewLoader.item) sidePreviewLoader.item.reloadPreview()
                    }
                    QQC2.ToolButton {
                        icon.name: "internet-web-browser"
                        text: "Abrir em aba do navegador"
                        display: QQC2.AbstractButton.IconOnly
                        QQC2.ToolTip.visible: hovered
                        QQC2.ToolTip.text: text
                        onClicked: {
                            const html = backend.sidePreview.html ?? "";
                            backend.closeSidePreview();
                            backend.openHtmlInBrowser(html);
                        }
                    }
                    QQC2.ToolButton {
                        icon.name: "window-new"
                        text: "Abrir em janela separada"
                        display: QQC2.AbstractButton.IconOnly
                        QQC2.ToolTip.visible: hovered
                        QQC2.ToolTip.text: text
                        onClicked: {
                            const html = backend.sidePreview.html ?? "";
                            const code = backend.sidePreview.code ?? "";
                            const lang = backend.sidePreview.lang ?? "html";
                            const showCodeMode = sidePreviewPanel.showCode;
                            backend.closeSidePreview();
                            if (sidePreviewPanel.separateWindow) {
                                sidePreviewPanel.separateWindow.htmlContent = html;
                                sidePreviewPanel.separateWindow.rawCode = code;
                                sidePreviewPanel.separateWindow.language = lang;
                                sidePreviewPanel.separateWindow.showCode = showCodeMode;
                                sidePreviewPanel.separateWindow.raise();
                                sidePreviewPanel.separateWindow.requestActivate();
                                return;
                            }
                            const comp = Qt.createComponent(Qt.resolvedUrl("HtmlWindow.qml"));
                            if (comp.status !== Component.Ready)
                                return;
                            sidePreviewPanel.separateWindow = comp.createObject(null, {
                                htmlContent: html,
                                rawCode: code,
                                language: lang,
                                showCode: showCodeMode,
                            });
                            if (!sidePreviewPanel.separateWindow)
                                return;
                            sidePreviewPanel.separateWindow.closing.connect(() => sidePreviewPanel.separateWindow = null);
                            sidePreviewPanel.separateWindow.show();
                        }
                    }
                    CopyButton {
                        payload: backend.sidePreview.html ?? ""
                        label: "Copiar HTML"
                    }
                    QQC2.ToolButton {
                        icon.name: "dialog-close"
                        text: "Fechar painel"
                        display: QQC2.AbstractButton.IconOnly
                        QQC2.ToolTip.visible: hovered
                        QQC2.ToolTip.text: text
                        onClicked: backend.closeSidePreview()
                    }
                }
            }

            Loader {
                id: sidePreviewLoader

                Layout.fillWidth: true
                Layout.fillHeight: true
                active: sidePreviewPanel.visible && !sidePreviewPanel.showCode && backend.webPreviewAvailable
                visible: !sidePreviewPanel.showCode
                source: Qt.resolvedUrl("HtmlPreview.qml")
                onLoaded: {
                    item.htmlContent = Qt.binding(() => backend.sidePreview.html ?? "");
                    item.expanded = true;
                }
            }

            Flickable {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: Kirigami.Units.largeSpacing
                visible: sidePreviewPanel.showCode
                contentWidth: width
                contentHeight: sideCodeEdit.height
                clip: true
                QQC2.ScrollBar.vertical: QQC2.ScrollBar {}

                TextEdit {
                    id: sideCodeEdit

                    width: parent.width
                    readOnly: true
                    selectByMouse: true
                    text: (typeof backend !== "undefined" && backend && backend.sidePreview && backend.sidePreview.html)
                        ? backend.highlight(backend.sidePreview.html, "html", Kirigami.Theme.backgroundColor.hslLightness < 0.5, true)
                        : ""
                    textFormat: TextEdit.RichText
                    wrapMode: TextEdit.Wrap
                    font: Kirigami.Theme.fixedWidthFont
                }
            }
        }
    }

    footer: Composer {
        id: composer

        anchors.rightMargin: sidePreviewPanel.visible ? sidePreviewPanel.width : 0
        onSent: list.following = true
        onShortcutsRequested: shortcuts.open()
    }
}
