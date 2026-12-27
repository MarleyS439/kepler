// Uma linha da conversa.
import QtCore
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Item {
    id: message

    required property int index
    required property string kind
    required property string body
    required property string detail
    required property string tone
    required property string ref
    required property string rating
    required property string icon
    required property string time
    required property string date
    required property var items
    // A linha contém o que a busca procura, e é o resultado em foco
    property bool found: false
    property bool current: false

    // Pede para pôr o texto de volta na caixa de digitação, para editar e reenviar
    signal editRequested(string text)

    readonly property int columnWidth: Math.min(width - Kirigami.Units.gridUnit * 2, Kirigami.Units.gridUnit * 46)
    // Bordas das tabelas e fundo do código no meio do texto, das citações e do cabeçalho das tabelas
    readonly property color lineColor: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.25)
    readonly property color shadeColor: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.08)

    implicitHeight: loader.implicitHeight
    height: loader.height

    // "Hoje", "Ontem" ou a data, para a linha que separa os dias
    function dayLabel(day: string): string {
        const date = new Date(`${day}T12:00:00`);
        const today = new Date();
        today.setHours(12, 0, 0, 0);
        const days = Math.round((today - date) / 86400000);
        if (days === 0)
            return "Hoje";
        if (days === 1)
            return "Ontem";
        return date.toLocaleDateString(Qt.locale("pt_BR"), date.getFullYear() === today.getFullYear() ? "d 'de' MMMM" : "d 'de' MMMM 'de' yyyy");
    }

    Rectangle {
        // Resultado da busca na conversa
        x: loader.x - Kirigami.Units.smallSpacing
        width: loader.width + Kirigami.Units.smallSpacing * 2
        height: loader.height
        visible: message.found
        radius: Kirigami.Units.cornerRadius
        color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.highlightColor, message.current ? 0.28 : 0.1)
        border.width: message.current ? 1 : 0
        border.color: Kirigami.Theme.highlightColor
    }

    Loader {
        id: loader

        x: Math.round((message.width - message.columnWidth) / 2)
        width: message.columnWidth
        sourceComponent: ({ user: userRow, header: headerRow, text: textRow, code: codeRow, tool: toolRow, block: blockRow, footer: footerRow, day: dayRow,
                            reasoning: reasoningRow, agenda: agendaRow,
                            chart: message.detail.indexOf('"kind": "scene"') >= 0 ? sceneRow : chartRow })[message.kind] ?? noticeRow
    }

    // Uma ferramenta usada: o ícone e o nome da habilidade, o que ela fez e, num selo, se deu certo
    component ToolPill: Rectangle {
        id: pill

        property string title
        property string detail
        property string tone
        property string iconName

        implicitWidth: pillLayout.implicitWidth + Kirigami.Units.largeSpacing * 2
        implicitHeight: pillLayout.implicitHeight + Kirigami.Units.smallSpacing * 2
        radius: Kirigami.Units.cornerRadius
        color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, tone === "ok" ? Kirigami.Theme.textColor : Kirigami.Theme.negativeTextColor, 0.06)

        RowLayout {
            id: pillLayout

            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: Kirigami.Units.largeSpacing; rightMargin: Kirigami.Units.largeSpacing }
            spacing: Kirigami.Units.smallSpacing

            Item {
                Layout.alignment: Qt.AlignVCenter
                implicitWidth: Kirigami.Units.iconSizes.smallMedium
                implicitHeight: implicitWidth

                Kirigami.Icon {
                    anchors.fill: parent
                    source: pill.iconName || "system-run"
                    fallback: "system-run"
                }
                Kirigami.Icon {
                    anchors { right: parent.right; bottom: parent.bottom; rightMargin: -2; bottomMargin: -2 }
                    width: Kirigami.Units.iconSizes.small / 1.4
                    height: width
                    source: pill.tone === "ok" ? "emblem-success" : "emblem-error"
                    fallback: pill.tone === "ok" ? "checkmark" : "dialog-error"
                }
            }
            QQC2.Label {
                Layout.alignment: Qt.AlignTop
                text: pill.title
                textFormat: Text.PlainText
                font: Kirigami.Theme.smallFont
            }
            QQC2.Label {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                visible: text.length > 0
                text: pill.detail
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                maximumLineCount: 4
                elide: Text.ElideRight
                font: Kirigami.Theme.smallFont
                color: pill.tone === "ok" ? Kirigami.Theme.disabledTextColor : Kirigami.Theme.negativeTextColor
            }
        }
    }

    function toneColor(tone: string): color {
        return ({ error: Kirigami.Theme.negativeTextColor, warn: Kirigami.Theme.neutralTextColor, ok: Kirigami.Theme.positiveTextColor, accent: Kirigami.Theme.highlightColor })[tone] ?? Kirigami.Theme.disabledTextColor;
    }

    component Selectable: TextEdit {
        id: selectable

        readOnly: true
        selectByMouse: true
        wrapMode: TextEdit.Wrap
        color: Kirigami.Theme.textColor
        selectionColor: Kirigami.Theme.highlightColor
        selectedTextColor: Kirigami.Theme.highlightedTextColor
        font: Kirigami.Theme.defaultFont
        onLinkActivated: link => backend.openLink(link)

        // Prévia do site sob o mouse: pedida só para links da web. Quem decide se o recurso está ligado é o worker,
        // que só responde (sinal linkPreview) quando a opção está ativa; aqui nada é buscado diretamente.
        property var preview: null

        onHoveredLinkChanged: {
            preview = null;
            if (hoveredLink.startsWith("http://") || hoveredLink.startsWith("https://"))
                backend.requestLinkPreview(hoveredLink);
        }
        Connections {
            target: backend
            function onLinkPreview(url, title, description, favicon) {
                if (url === selectable.hoveredLink && (title.length > 0 || description.length > 0))
                    selectable.preview = { url: url, title: title, description: description, favicon: favicon };
            }
        }

        HoverHandler {
            cursorShape: selectable.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor
        }

        QQC2.ToolTip {
            id: linkTip

            readonly property var card: selectable.preview
            visible: selectable.hoveredLink.length > 0
            delay: card ? 0 : 500

            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing

                RowLayout {
                    visible: linkTip.card && linkTip.card.title.length > 0
                    spacing: Kirigami.Units.smallSpacing

                    Image {
                        visible: linkTip.card && linkTip.card.favicon.length > 0
                        source: linkTip.card ? linkTip.card.favicon : ""
                        sourceSize.width: Kirigami.Units.iconSizes.small
                        sourceSize.height: Kirigami.Units.iconSizes.small
                        Layout.preferredWidth: Kirigami.Units.iconSizes.small
                        Layout.preferredHeight: Kirigami.Units.iconSizes.small
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                    }
                    QQC2.Label {
                        text: linkTip.card ? linkTip.card.title : ""
                        font.bold: true
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                        Layout.maximumWidth: Kirigami.Units.gridUnit * 18
                    }
                }
                QQC2.Label {
                    visible: linkTip.card && linkTip.card.description.length > 0
                    text: linkTip.card ? linkTip.card.description : ""
                    font: Kirigami.Theme.smallFont
                    wrapMode: Text.Wrap
                    maximumLineCount: 3
                    elide: Text.ElideRight
                    Layout.maximumWidth: Kirigami.Units.gridUnit * 18
                }
                QQC2.Label {
                    // O endereço, sempre; para um arquivo, o caminho sem file:// nem %20
                    text: selectable.hoveredLink.startsWith("file://") ? decodeURIComponent(selectable.hoveredLink.slice(7)) : selectable.hoveredLink
                    font: linkTip.card ? Kirigami.Theme.smallFont : Kirigami.Theme.defaultFont
                    color: linkTip.card ? Kirigami.Theme.disabledTextColor : Kirigami.Theme.textColor
                    wrapMode: Text.WrapAnywhere
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    Layout.maximumWidth: Kirigami.Units.gridUnit * 18
                }
            }
        }
    }

    Component {
        id: userRow

        Item {
            implicitHeight: bubble.height + Kirigami.Units.largeSpacing * 2

            HoverHandler {
                id: userHover
            }
            RowLayout {
                anchors { right: bubble.left; rightMargin: Kirigami.Units.smallSpacing; verticalCenter: bubble.verticalCenter }
                spacing: 0
                opacity: userHover.hovered ? 1 : 0
                visible: opacity > 0

                Behavior on opacity {
                    NumberAnimation { duration: Kirigami.Units.shortDuration }
                }
                QQC2.Label {
                    Layout.rightMargin: Kirigami.Units.smallSpacing
                    text: message.time
                    font: Kirigami.Theme.smallFont
                    color: Kirigami.Theme.disabledTextColor
                }
                CopyButton {
                    payload: message.body
                    display: QQC2.AbstractButton.IconOnly
                }
                QQC2.ToolButton {
                    icon.name: "document-edit"
                    text: "Editar e reenviar"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: message.editRequested(message.body)
                }
            }

            Rectangle {
                id: bubble

                anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                width: Math.min(question.implicitWidth + Kirigami.Units.gridUnit * 1.4, parent.width * 0.85)
                height: question.contentHeight + Kirigami.Units.largeSpacing * 2
                radius: Kirigami.Units.cornerRadius
                color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.highlightColor, 0.22)

                Selectable {
                    id: question

                    anchors { fill: parent; leftMargin: Kirigami.Units.gridUnit * 0.7; rightMargin: anchors.leftMargin; topMargin: Kirigami.Units.largeSpacing }
                    text: message.body
                    textFormat: TextEdit.PlainText
                }
            }
        }
    }

    Component {
        id: headerRow

        RowLayout {
            spacing: Kirigami.Units.smallSpacing

            Kirigami.Icon {
                source: "kepler"
                fallback: Qt.resolvedUrl("../../../assets/icons/themes/breeze/apps/48/kepler.png")
                implicitWidth: Kirigami.Units.iconSizes.smallMedium
                implicitHeight: implicitWidth
            }
            QQC2.Label {
                text: backend.state.name
                textFormat: Text.PlainText
                font.bold: true
            }
            QQC2.Label {
                Layout.fillWidth: true
                text: message.body
                textFormat: Text.PlainText
                elide: Text.ElideRight
                font: Kirigami.Theme.smallFont
                color: Kirigami.Theme.disabledTextColor
            }
            QQC2.Label {
                text: message.time
                font: Kirigami.Theme.smallFont
                color: Kirigami.Theme.disabledTextColor
            }
        }
    }

    Component {
        id: textRow

        ColumnLayout {
            // Imagem gerada pelo Kepler (pasta Kepler das imagens): aparece como miniatura no lugar do Markdown
            readonly property var picture: message.body.match(/!\[[^\]]*\]\((file:\/\/[^)\s]*\/Kepler\/[^)\s\/]+\.(?:jpg|jpeg|png|webp))\)/i)

            spacing: Kirigami.Units.smallSpacing

            Selectable {
                // O Markdown vira HTML com as cores do tema: código com fundo, tabelas com bordas e citações destacadas
                readonly property string source: parent.picture ? message.body.replace(parent.picture[0], "").trim() : message.body

                Layout.fillWidth: true
                visible: source.length > 0
                text: source ? backend.richText(source, String(Kirigami.Theme.linkColor), String(message.lineColor), String(message.shadeColor),
                                                Kirigami.Theme.fixedWidthFont.family, String(Kirigami.Theme.textColor)) : ""
                textFormat: TextEdit.RichText
            }
            Image {
                id: picture

                visible: !!parent.picture
                Layout.preferredWidth: Math.min(parent.width, Kirigami.Units.gridUnit * 22)
                Layout.preferredHeight: visible && implicitWidth > 0 ? Layout.preferredWidth * implicitHeight / implicitWidth : 0
                source: parent.picture ? parent.picture[1] : ""
                sourceSize.width: Kirigami.Units.gridUnit * 44
                fillMode: Image.PreserveAspectFit
                asynchronous: true

                TapHandler {
                    onTapped: backend.openImage(picture.source)
                }
                QQC2.ToolTip.visible: hovered.hovered
                QQC2.ToolTip.text: "Abrir a imagem"

                HoverHandler {
                    id: hovered

                    cursorShape: Qt.PointingHandCursor
                }
            }
        }
    }

    Component {
        id: codeRow

        Rectangle {
            id: box

            readonly property int lines: message.body.split("\n").length
            readonly property string lang: (message.detail || "").trim().toLowerCase()
            readonly property bool previewable: (typeof backend !== "undefined" && backend && backend.webPreviewAvailable)
                && ["html", "htm", "xhtml", "svg"].indexOf(lang) >= 0
            readonly property bool runnable: (typeof backend !== "undefined" && backend) ? backend.canRunSandbox(lang) : false
            // Blocos longos aparecem recolhidos, com um botão para ver tudo
            readonly property int shownLines: 20
            readonly property bool long: lines > 25
            property bool expanded: false
            property bool preview: false
            property var sandboxResult: null
            property var separateWindow: null
            readonly property bool numbered: backend.codeNumbers && !backend.codeWrap

            function openSeparateWindow() {
                const showCodeMode = !box.preview && false;
                box.preview = false;
                backend.closeSidePreview();
                if (box.separateWindow) {
                    box.separateWindow.raise();
                    box.separateWindow.requestActivate();
                    return;
                }
                const component = Qt.createComponent(Qt.resolvedUrl("HtmlWindow.qml"));
                if (component.status !== Component.Ready)
                    return;
                const html = backend.previewHtml(message.index) || message.body;
                box.separateWindow = component.createObject(null, {
                    htmlContent: html,
                    rawCode: message.body,
                    language: box.lang || "html",
                    showCode: showCodeMode,
                });
                if (!box.separateWindow)
                    return;
                box.separateWindow.closing.connect(() => box.separateWindow = null);
                box.separateWindow.show();
            }

            implicitHeight: bar.height
                + (box.preview && box.previewable
                    ? previewLoader.height + Kirigami.Units.smallSpacing
                    : view.height + (more.visible ? more.height : Kirigami.Units.largeSpacing))
                + (sandboxOut.visible ? sandboxOut.height + Kirigami.Units.smallSpacing : 0)
            radius: Kirigami.Units.cornerRadius
            color: Kirigami.Theme.alternateBackgroundColor
            border.width: 1
            border.color: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.15)

            FontMetrics {
                id: metrics
                font: Kirigami.Theme.fixedWidthFont
            }

            RowLayout {
                id: bar

                anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: Kirigami.Units.largeSpacing }
                spacing: 0

                QQC2.Label {
                    Layout.fillWidth: true
                    text: (message.detail || "código") + (box.lines > 1 ? ` · ${box.lines} linhas` : "")
                    textFormat: Text.PlainText
                    font: Kirigami.Theme.smallFont
                    color: Kirigami.Theme.disabledTextColor
                }
                QQC2.ToolButton {
                    visible: box.runnable
                    icon.name: "media-playback-start"
                    text: "Executar"
                    display: QQC2.AbstractButton.TextBesideIcon
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: "Testar código no sandbox isolado"
                    onClicked: box.sandboxResult = backend.runCodeSandbox(message.body, box.lang)
                }
                QQC2.ToolButton {
                    visible: box.previewable
                    icon.name: box.preview ? "code-context" : "view-preview"
                    text: box.preview ? "Código" : "Visualizar"
                    display: QQC2.AbstractButton.TextBesideIcon
                    checkable: true
                    checked: box.preview
                    onToggled: box.preview = checked
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: box.preview ? "Mostrar código-fonte" : "Renderizar aqui"
                }
                QQC2.ToolButton {
                    visible: box.previewable
                    icon.name: "sidebar-expand-right"
                    text: "Painel lateral"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: {
                        box.preview = false;
                        backend.openSidePreview(message.index);
                    }
                }
                QQC2.ToolButton {
                    visible: box.previewable
                    icon.name: "internet-web-browser"
                    text: "Abrir em aba do navegador"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: {
                        const html = backend.previewHtml(message.index) || message.body;
                        box.preview = false;
                        backend.closeSidePreview();
                        backend.openHtmlInBrowser(html);
                    }
                }
                QQC2.ToolButton {
                    visible: box.previewable
                    icon.name: "window-new"
                    text: "Abrir em janela separada"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: box.openSeparateWindow()
                }
                QQC2.ToolButton {
                    visible: !box.preview
                    icon.name: "format-list-ordered"
                    text: "Numerar as linhas"
                    display: QQC2.AbstractButton.IconOnly
                    checkable: true
                    checked: backend.codeNumbers
                    enabled: !backend.codeWrap
                    onToggled: backend.codeNumbers = checked
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: enabled ? text : "Com as linhas quebradas, a numeração fica desligada"
                }
                QQC2.ToolButton {
                    visible: !box.preview
                    icon.name: "text-wrap"
                    text: "Quebrar as linhas longas"
                    display: QQC2.AbstractButton.IconOnly
                    checkable: true
                    checked: backend.codeWrap
                    onToggled: backend.codeWrap = checked
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                }
                CopyButton {
                    payload: message.body
                }
            }
            Loader {
                id: previewLoader

                anchors { left: parent.left; right: parent.right; top: bar.bottom; leftMargin: Kirigami.Units.smallSpacing; rightMargin: Kirigami.Units.smallSpacing }
                height: 360
                active: box.preview && box.previewable
                visible: box.preview && box.previewable
                source: Qt.resolvedUrl("HtmlPreview.qml")
                onLoaded: item.htmlContent = Qt.binding(() => backend.previewHtml(message.index) || message.body)
            }
            Flickable {
                id: view

                visible: !box.preview || !box.previewable

                anchors { left: parent.left; right: parent.right; top: bar.bottom; leftMargin: Kirigami.Units.largeSpacing; rightMargin: Kirigami.Units.largeSpacing }
                readonly property bool hasHScroll: contentWidth > width
                readonly property int baseHeight: box.long && !box.expanded ? Math.min(code.height, metrics.lineSpacing * box.shownLines) : code.height
                height: baseHeight + (hasHScroll ? Math.max(hBar.implicitHeight, Kirigami.Units.smallSpacing * 2) + Kirigami.Units.smallSpacing : 0)
                contentWidth: backend.codeWrap ? width : numbers.width + code.width
                contentHeight: code.height
                clip: true
                interactive: hasHScroll
                flickableDirection: Flickable.HorizontalFlick
                QQC2.ScrollBar.horizontal: QQC2.ScrollBar { id: hBar }

                Behavior on height {
                    NumberAnimation { duration: Kirigami.Units.longDuration; easing.type: Easing.OutCubic }
                }

                TextEdit {
                    id: numbers

                    // Mesma fonte e mesmo espaçamento do código, para os números caírem na linha certa
                    width: box.numbered ? implicitWidth + Kirigami.Units.largeSpacing : 0
                    visible: box.numbered
                    readOnly: true
                    activeFocusOnPress: false
                    selectByMouse: false
                    text: box.numbered ? Array.from({ length: box.lines }, (_, index) => index + 1).join("\n") : ""
                    textFormat: TextEdit.PlainText
                    font: Kirigami.Theme.fixedWidthFont
                    color: Kirigami.Theme.disabledTextColor
                }
                Selectable {
                    id: code

                    x: numbers.width
                    width: backend.codeWrap ? view.width : implicitWidth
                    // Cores da linguagem, no tom do tema (claro ou escuro); o Copiar leva o texto puro
                    text: backend.highlight(message.body, message.detail, Kirigami.Theme.backgroundColor.hslLightness < 0.5, backend.codeWrap)
                    textFormat: TextEdit.RichText
                    wrapMode: backend.codeWrap ? TextEdit.Wrap : TextEdit.NoWrap
                    font: Kirigami.Theme.fixedWidthFont
                }
            }
            Rectangle {
                // Esmaece o fim do bloco recolhido
                anchors { left: view.left; right: view.right; bottom: view.bottom }
                height: metrics.lineSpacing * 2
                visible: box.long && !box.expanded
                gradient: Gradient {
                    GradientStop { position: 0; color: "transparent" }
                    GradientStop { position: 1; color: box.color }
                }
            }
            QQC2.ToolButton {
                id: more

                anchors { left: parent.left; bottom: parent.bottom; leftMargin: Kirigami.Units.smallSpacing }
                visible: box.long && (!box.preview || !box.previewable)
                icon.name: box.expanded ? "go-up" : "go-down"
                text: box.expanded ? "Recolher" : `Mostrar tudo (${box.lines} linhas)`
                font: Kirigami.Theme.smallFont
                onClicked: box.expanded = !box.expanded
            }
            Rectangle {
                id: sandboxOut

                visible: box.sandboxResult !== null
                anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Kirigami.Units.smallSpacing }
                implicitHeight: sandboxCol.implicitHeight + Kirigami.Units.smallSpacing * 2
                height: implicitHeight
                radius: Kirigami.Units.cornerRadius
                color: Kirigami.ColorUtils.tintWithAlpha(
                    Kirigami.Theme.backgroundColor,
                    box.sandboxResult && box.sandboxResult.ok ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.negativeTextColor,
                    0.12
                )
                border.width: 1
                border.color: Kirigami.ColorUtils.tintWithAlpha(
                    Kirigami.Theme.backgroundColor,
                    box.sandboxResult && box.sandboxResult.ok ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.negativeTextColor,
                    0.4
                )

                ColumnLayout {
                    id: sandboxCol

                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: Kirigami.Units.smallSpacing }
                    spacing: 2

                    RowLayout {
                        Layout.fillWidth: true

                        QQC2.Label {
                            Layout.fillWidth: true
                            text: box.sandboxResult
                                ? `${box.sandboxResult.ok ? "✓" : "✗"} Sandbox · ${box.sandboxResult.duration_ms} ms (código ${box.sandboxResult.exit_code})`
                                : ""
                            textFormat: Text.PlainText
                            font: Kirigami.Theme.smallFont
                            color: box.sandboxResult && box.sandboxResult.ok ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.negativeTextColor
                        }
                        QQC2.ToolButton {
                            icon.name: "dialog-close"
                            text: "Fechar saída"
                            display: QQC2.AbstractButton.IconOnly
                            onClicked: box.sandboxResult = null
                        }
                    }
                    TextEdit {
                        Layout.fillWidth: true
                        readOnly: true
                        selectByMouse: true
                        text: box.sandboxResult ? box.sandboxResult.output : ""
                        textFormat: TextEdit.PlainText
                        wrapMode: TextEdit.Wrap
                        font: Kirigami.Theme.fixedWidthFont
                        color: Kirigami.Theme.textColor
                    }
                }
            }
        }
    }

    Component {
        id: blockRow

        Flickable {
            implicitHeight: block.height
            contentWidth: block.implicitWidth
            clip: true
            interactive: contentWidth > width
            flickableDirection: Flickable.HorizontalFlick

            Selectable {
                id: block

                text: message.body
                textFormat: TextEdit.PlainText
                wrapMode: TextEdit.NoWrap
                font: Kirigami.Theme.fixedWidthFont
            }
        }
    }

    Component {
        id: toolRow

        // Uma ferramenta, ou várias seguidas num grupo que abre ao clicar
        ColumnLayout {
            id: tools

            readonly property var list: message.items ?? []
            property bool expanded: false

            spacing: Kirigami.Units.smallSpacing / 2

            ToolPill {
                Layout.maximumWidth: tools.width
                visible: tools.list.length <= 1
                title: message.body
                detail: message.detail
                tone: message.tone
                iconName: message.icon
            }
            QQC2.ItemDelegate {
                id: group

                Layout.maximumWidth: tools.width
                visible: tools.list.length > 1
                padding: Kirigami.Units.smallSpacing
                leftPadding: Kirigami.Units.largeSpacing
                rightPadding: Kirigami.Units.largeSpacing
                onClicked: tools.expanded = !tools.expanded
                Accessible.name: `${message.body}. ${tools.expanded ? "Recolher" : "Ver cada uma"}`
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: tools.expanded ? "Recolher" : "Ver o que cada ferramenta fez"

                background: Rectangle {
                    radius: Kirigami.Units.cornerRadius
                    color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor,
                        message.tone === "ok" ? Kirigami.Theme.textColor : Kirigami.Theme.negativeTextColor, group.hovered ? 0.12 : 0.06)
                }
                contentItem: RowLayout {
                    spacing: Kirigami.Units.smallSpacing

                    Repeater {
                        model: tools.list.slice(0, 5)

                        Kirigami.Icon {
                            required property var modelData

                            implicitWidth: Kirigami.Units.iconSizes.smallMedium
                            implicitHeight: implicitWidth
                            source: modelData.icon || "system-run"
                            fallback: "system-run"
                        }
                    }
                    QQC2.Label {
                        Layout.fillWidth: true
                        text: message.body
                        textFormat: Text.PlainText
                        font: Kirigami.Theme.smallFont
                        color: message.tone === "ok" ? Kirigami.Theme.textColor : Kirigami.Theme.negativeTextColor
                        elide: Text.ElideRight
                    }
                    Kirigami.Icon {
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: implicitWidth
                        source: tools.expanded ? "go-up" : "go-down"
                    }
                }
            }
            // A captura de tela que a habilidade fez: mostra onde ela olhou; clicar abre a imagem
            Repeater {
                model: tools.list.filter(item => (item.image ?? "").length > 0)

                QQC2.AbstractButton {
                    required property var modelData

                    Layout.maximumWidth: Math.min(tools.width, Kirigami.Units.gridUnit * 18)
                    implicitWidth: shot.paintedWidth + 2
                    implicitHeight: shot.paintedHeight + 2
                    Accessible.name: "Abrir a captura de tela"
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: "O que eu capturei. Clique para abrir"
                    onClicked: backend.openLink("file://" + modelData.image)
                    HoverHandler { cursorShape: Qt.PointingHandCursor }

                    contentItem: Image {
                        id: shot

                        source: "file://" + modelData.image
                        sourceSize.width: Kirigami.Units.gridUnit * 18
                        width: Math.min(tools.width, Kirigami.Units.gridUnit * 18)
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                    }
                    background: Rectangle {
                        color: "transparent"
                        border.width: 1
                        border.color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.2)
                        radius: Kirigami.Units.cornerRadius
                    }
                }
            }
            Repeater {
                model: tools.expanded && tools.list.length > 1 ? tools.list : []

                ToolPill {
                    required property var modelData

                    Layout.maximumWidth: tools.width
                    Layout.leftMargin: Kirigami.Units.largeSpacing
                    title: modelData.title
                    detail: modelData.detail
                    tone: modelData.tone
                    iconName: modelData.icon
                }
            }
        }
    }

    // Se o raciocínio fica aberto depois de terminar: a última escolha da pessoa vale para os próximos
    Settings {
        id: reasoningSettings

        category: "reasoning"
        property bool open: false
    }

    Component {
        id: reasoningRow

        // O raciocínio do modelo: aberto enquanto ele pensa, recolhido ao terminar (ou como a pessoa deixou).
        // A altura é limitada e o texto rola, para um raciocínio longo não empurrar a conversa
        ColumnLayout {
            id: thought

            readonly property bool live: message.tone === "live"
            // -1: automático; 0: a pessoa fechou; 1: a pessoa abriu
            property int choice: -1
            readonly property bool expanded: choice < 0 ? live || reasoningSettings.open : choice === 1

            spacing: Kirigami.Units.smallSpacing / 2

            QQC2.ItemDelegate {
                id: toggle

                Layout.maximumWidth: thought.width
                padding: Kirigami.Units.smallSpacing
                leftPadding: Kirigami.Units.largeSpacing
                rightPadding: Kirigami.Units.largeSpacing
                Accessible.name: `${label.text}. ${thought.expanded ? "Recolher" : "Mostrar"}`
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: thought.expanded ? "Recolher o raciocínio" : "Mostrar o raciocínio"
                onClicked: {
                    thought.choice = thought.expanded ? 0 : 1;
                    reasoningSettings.open = thought.choice === 1;
                }

                background: Rectangle {
                    radius: Kirigami.Units.cornerRadius
                    color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, toggle.hovered ? 0.12 : 0.06)
                }
                contentItem: RowLayout {
                    spacing: Kirigami.Units.smallSpacing

                    Kirigami.Icon {
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: implicitWidth
                        source: "view-process-all"
                        fallback: "dialog-information"

                        SequentialAnimation on opacity {
                            running: thought.live
                            loops: Animation.Infinite
                            onRunningChanged: if (!running) parent.opacity = 1
                            NumberAnimation { from: 1; to: 0.3; duration: 600 }
                            NumberAnimation { from: 0.3; to: 1; duration: 600 }
                        }
                    }
                    QQC2.Label {
                        id: label

                        Layout.fillWidth: true
                        text: thought.live ? "Raciocinando…" : message.detail ? `Raciocinou por ${message.detail} s` : "Raciocínio"
                        textFormat: Text.PlainText
                        font: Kirigami.Theme.smallFont
                        color: Kirigami.Theme.disabledTextColor
                    }
                    Kirigami.Icon {
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: implicitWidth
                        source: thought.expanded ? "go-up" : "go-down"
                    }
                }
            }
            QQC2.ScrollView {
                id: scroller

                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(reasoningText.implicitHeight, Kirigami.Units.gridUnit * 12)
                visible: thought.expanded
                QQC2.ScrollBar.horizontal.policy: QQC2.ScrollBar.AlwaysOff

                QQC2.TextArea {
                    id: reasoningText

                    readOnly: true
                    selectByMouse: true
                    text: message.body
                    textFormat: TextEdit.PlainText
                    wrapMode: TextEdit.Wrap
                    font: Kirigami.Theme.smallFont
                    color: Kirigami.Theme.disabledTextColor
                    leftPadding: Kirigami.Units.largeSpacing
                    background: Rectangle {
                        color: "transparent"
                        Rectangle {
                            anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
                            width: 2
                            color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.25)
                        }
                    }
                    // Enquanto pensa, acompanha o fim do texto
                    onTextChanged: if (thought.live) Qt.callLater(() => scroller.QQC2.ScrollBar.vertical.position = 1 - scroller.QQC2.ScrollBar.vertical.size)
                }
            }
        }
    }

    Component {
        id: chartRow

        ChartCard {
            title: message.body
            chart: {
                try {
                    return JSON.parse(message.detail).chart ?? {};
                } catch (e) {
                    return {};
                }
            }
        }
    }

    Component {
        id: sceneRow

        SceneCard {
            title: message.body
            chart: {
                try {
                    return JSON.parse(message.detail).chart ?? {};
                } catch (e) {
                    return {};
                }
            }
        }
    }

    Component {
        id: agendaRow

        // O resumo do dia do KTasks como cartão: progresso da rotina, o que vem agora e uma linha do tempo colorida
        Rectangle {
            id: card

            readonly property var meta: {
                try {
                    return JSON.parse(message.detail);
                } catch (e) {
                    return {};
                }
            }
            readonly property var sections: {
                const found = [];
                for (const item of message.items)
                    if (!found.includes(item.section))
                        found.push(item.section);
                return found;
            }

            function tint(state: string): color {
                return ({ done: Kirigami.Theme.positiveTextColor, now: Kirigami.Theme.highlightColor, passed: Kirigami.Theme.neutralTextColor,
                          late: Kirigami.Theme.negativeTextColor, high: Kirigami.Theme.neutralTextColor, event: Kirigami.Theme.linkColor,
                          skipped: Kirigami.Theme.disabledTextColor })[state] ?? Kirigami.Theme.textColor;
            }
            function mark(state: string): string {
                return ({ done: "checkmark", now: "media-playback-start", passed: "clock", late: "emblem-important", high: "flag",
                          event: "view-calendar-day", skipped: "media-skip-forward", task: "view-task" })[state] ?? "";
            }

            implicitHeight: content.implicitHeight + Kirigami.Units.largeSpacing * 2
            radius: Kirigami.Units.cornerRadius * 2

            TextMetrics {
                id: timeWidth

                font: Kirigami.Theme.smallFont
                text: "00:00–00:00"
            }
            color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.highlightColor, 0.06)
            border.width: 1
            border.color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.highlightColor, 0.3)

            ColumnLayout {
                id: content

                anchors { fill: parent; margins: Kirigami.Units.largeSpacing }
                spacing: Kirigami.Units.smallSpacing

                // Título e tamanho do dia
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing

                    Kirigami.Icon {
                        implicitWidth: Kirigami.Units.iconSizes.smallMedium
                        implicitHeight: implicitWidth
                        source: "view-calendar-day"
                        color: Kirigami.Theme.highlightColor
                    }
                    Kirigami.Heading {
                        Layout.fillWidth: true
                        level: 4
                        text: message.body
                        elide: Text.ElideRight
                    }
                    QQC2.Label {
                        text: card.meta.summary ?? ""
                        font: Kirigami.Theme.smallFont
                        color: Kirigami.Theme.disabledTextColor
                        elide: Text.ElideLeft
                        Layout.maximumWidth: card.width * 0.5
                    }
                }

                // Agora / próximo, em destaque
                Rectangle {
                    Layout.fillWidth: true
                    visible: (card.meta.focus ?? "") !== ""
                    implicitHeight: focusRow.implicitHeight + Kirigami.Units.smallSpacing * 2
                    radius: Kirigami.Units.cornerRadius
                    color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.highlightColor, 0.18)

                    RowLayout {
                        id: focusRow

                        anchors { fill: parent; leftMargin: Kirigami.Units.largeSpacing; rightMargin: Kirigami.Units.largeSpacing }
                        spacing: Kirigami.Units.smallSpacing

                        Kirigami.Icon {
                            implicitWidth: Kirigami.Units.iconSizes.small
                            implicitHeight: implicitWidth
                            source: "chronometer"
                            color: Kirigami.Theme.highlightColor
                        }
                        QQC2.Label {
                            Layout.fillWidth: true
                            text: card.meta.focus ?? ""
                            textFormat: Text.PlainText
                            font.weight: Font.DemiBold
                            wrapMode: Text.Wrap
                        }
                    }
                }

                // Progresso da rotina
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: Kirigami.Units.smallSpacing
                    visible: (card.meta.total ?? 0) > 0
                    spacing: Kirigami.Units.largeSpacing

                    QQC2.Label {
                        text: `Rotina: ${card.meta.done ?? 0} de ${card.meta.total ?? 0}`
                        font: Kirigami.Theme.smallFont
                    }
                    QQC2.ProgressBar {
                        Layout.fillWidth: true
                        from: 0
                        to: Math.max(1, card.meta.total ?? 1)
                        value: card.meta.done ?? 0
                    }
                }

                Repeater {
                    model: card.sections

                    ColumnLayout {
                        id: section

                        required property string modelData

                        Layout.fillWidth: true
                        Layout.topMargin: Kirigami.Units.smallSpacing
                        spacing: 0

                        QQC2.Label {
                            text: section.modelData
                            font: Kirigami.Theme.smallFont
                            color: Kirigami.Theme.disabledTextColor
                            Layout.bottomMargin: Kirigami.Units.smallSpacing / 2
                        }
                        Repeater {
                            model: message.items.filter(item => item.section === section.modelData)

                            // Uma linha da linha do tempo: marca colorida, horário, título e situação
                            RowLayout {
                                id: entry

                                required property var modelData
                                readonly property color color: card.tint(modelData.state)

                                Layout.fillWidth: true
                                spacing: Kirigami.Units.smallSpacing

                                Rectangle {
                                    implicitWidth: 3
                                    Layout.fillHeight: true
                                    Layout.minimumHeight: Kirigami.Units.gridUnit * 1.2
                                    radius: 1
                                    color: entry.color
                                    opacity: entry.modelData.state === "upcoming" || entry.modelData.state === "task" ? 0.35 : 1
                                }
                                Kirigami.Icon {
                                    implicitWidth: Kirigami.Units.iconSizes.small
                                    implicitHeight: implicitWidth
                                    source: card.mark(entry.modelData.state)
                                    color: entry.color
                                }
                                QQC2.Label {
                                    // Coluna de horários alinhada
                                    Layout.minimumWidth: timeWidth.width + Kirigami.Units.smallSpacing
                                    text: entry.modelData.time
                                    font: Kirigami.Theme.smallFont
                                    color: Kirigami.Theme.disabledTextColor
                                }
                                QQC2.Label {
                                    Layout.fillWidth: true
                                    text: entry.modelData.title
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                    font.strikeout: entry.modelData.state === "done" || entry.modelData.state === "skipped"
                                    font.weight: entry.modelData.state === "now" ? Font.DemiBold : Font.Normal
                                    color: entry.modelData.state === "done" || entry.modelData.state === "skipped" ? Kirigami.Theme.disabledTextColor : Kirigami.Theme.textColor
                                }
                                QQC2.Label {
                                    text: entry.modelData.detail
                                    visible: text !== ""
                                    font: Kirigami.Theme.smallFont
                                    color: entry.color
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Component {
        id: noticeRow

        RowLayout {
            spacing: Kirigami.Units.smallSpacing

            Rectangle {
                Layout.alignment: Qt.AlignTop
                Layout.topMargin: Kirigami.Units.smallSpacing
                implicitWidth: Kirigami.Units.smallSpacing
                implicitHeight: implicitWidth * 2.5
                radius: implicitWidth / 2
                color: message.toneColor(message.tone)
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                Selectable {
                    Layout.fillWidth: true
                    text: message.body
                    textFormat: TextEdit.PlainText
                    color: message.tone === "error" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
                }
                // A ação que o aviso oferece: tentar de novo, voltar ao serviço na nuvem…
                QQC2.Button {
                    visible: message.detail.length > 0 && message.ref.length > 0
                    text: message.detail
                    icon.name: message.tone === "error" ? "view-refresh" : "go-next"
                    onClicked: backend.send(message.ref)
                }
            }
        }
    }

    Component {
        id: dayRow

        RowLayout {
            spacing: Kirigami.Units.largeSpacing

            Kirigami.Separator {
                Layout.fillWidth: true
            }
            QQC2.Label {
                Layout.topMargin: Kirigami.Units.largeSpacing
                Layout.bottomMargin: Kirigami.Units.largeSpacing
                text: message.dayLabel(message.body)
                textFormat: Text.PlainText
                font: Kirigami.Theme.smallFont
                color: Kirigami.Theme.disabledTextColor
            }
            Kirigami.Separator {
                Layout.fillWidth: true
            }
        }
    }

    Component {
        id: footerRow

        RowLayout {
            id: footer

            // Continuar, refazer e resumir valem só para a resposta mais recente
            readonly property bool latest: message.ref.length > 0 && message.ref === backend.answerRef
            spacing: Kirigami.Units.smallSpacing

            // Os botões ficam numa linha própria, que não encolhe: o texto das métricas é que cede,
            // senão os ícones de avaliação acabam desenhados por cima dele numa janela estreita.
            Row {
                Layout.alignment: Qt.AlignVCenter
                Layout.minimumWidth: implicitWidth
                spacing: footer.spacing

                CopyButton {
                    payload: message.detail
                    label: "Copiar a resposta"
                    display: QQC2.AbstractButton.IconOnly
                }
                RatingButton {
                    id: goodButton

                    // Sempre à vista, para avaliar sem procurar
                    visible: message.ref.length > 0
                    good: true
                    rated: message.rating.length > 0
                    checked: message.rating === "boa"
                    onClicked: backend.rate(message.ref, message.rating === "boa" ? "" : "boa")
                }
                RatingButton {
                    id: badButton

                    // Sempre à vista, para avaliar sem procurar
                    visible: message.ref.length > 0
                    good: false
                    rated: message.rating.length > 0
                    checked: message.rating === "ruim"
                    onClicked: message.rating === "ruim" ? backend.rate(message.ref, "") : backend.explainProblem(message.ref)
                }
                QQC2.ToolButton {
                    visible: footer.latest
                    icon.name: "view-refresh"
                    text: "Refazer a resposta"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: backend.send("/redo")
                }
                QQC2.ToolButton {
                    visible: footer.latest && message.detail.length > 600
                    icon.name: "format-justify-left"
                    text: "Resumir a resposta"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: backend.send("Resuma sua última resposta em até 3 frases.")
                }
                QQC2.ToolButton {
                    visible: footer.latest && message.tone === "more"
                    icon.name: "go-next"
                    text: "Continuar"
                    display: QQC2.AbstractButton.TextBesideIcon
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: "Pedir o resto da resposta"
                    onClicked: backend.send("continue")
                }
            }
            QQC2.Label {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.leftMargin: Kirigami.Units.smallSpacing
                text: message.body
                textFormat: Text.PlainText
                font: Kirigami.Theme.smallFont
                color: Kirigami.Theme.disabledTextColor
                elide: Text.ElideRight
            }
        }
    }
}
