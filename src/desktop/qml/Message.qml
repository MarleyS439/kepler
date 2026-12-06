// Uma linha da conversa.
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
        sourceComponent: ({ user: userRow, header: headerRow, text: textRow, code: codeRow, tool: toolRow, block: blockRow, footer: footerRow, day: dayRow })[message.kind] ?? noticeRow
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
        readOnly: true
        selectByMouse: true
        wrapMode: TextEdit.Wrap
        color: Kirigami.Theme.textColor
        selectionColor: Kirigami.Theme.highlightColor
        selectedTextColor: Kirigami.Theme.highlightedTextColor
        font: Kirigami.Theme.defaultFont
        onLinkActivated: link => backend.openLink(link)

        HoverHandler {
            cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor
        }
        QQC2.ToolTip.visible: hoveredLink.length > 0
        // Um arquivo aparece como o caminho, sem file:// nem %20
        QQC2.ToolTip.text: hoveredLink.startsWith("file://") ? decodeURIComponent(hoveredLink.slice(7)) : hoveredLink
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
                QQC2.ToolButton {
                    icon.name: "edit-copy"
                    text: "Copiar"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: backend.copy(message.body)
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

            Image {
                source: Qt.resolvedUrl("../../../assets/icons/kepler.svg")
                sourceSize: Qt.size(Kirigami.Units.iconSizes.smallMedium, Kirigami.Units.iconSizes.smallMedium)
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
                                                Kirigami.Theme.fixedWidthFont.family) : ""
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
            // Blocos longos aparecem recolhidos, com um botão para ver tudo
            readonly property int shownLines: 20
            readonly property bool long: lines > 25
            property bool expanded: false
            readonly property bool numbered: backend.codeNumbers && !backend.codeWrap

            implicitHeight: bar.height + view.height + (more.visible ? more.height : Kirigami.Units.largeSpacing)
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
                    icon.name: "text-wrap"
                    text: "Quebrar as linhas longas"
                    display: QQC2.AbstractButton.IconOnly
                    checkable: true
                    checked: backend.codeWrap
                    onToggled: backend.codeWrap = checked
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                }
                QQC2.ToolButton {
                    icon.name: "edit-copy"
                    text: "Copiar"
                    onClicked: backend.copy(message.body)
                }
            }
            Flickable {
                id: view

                anchors { left: parent.left; right: parent.right; top: bar.bottom; leftMargin: Kirigami.Units.largeSpacing; rightMargin: Kirigami.Units.largeSpacing }
                height: box.long && !box.expanded ? Math.min(code.height, metrics.lineSpacing * box.shownLines) : code.height
                contentWidth: backend.codeWrap ? width : numbers.width + code.width
                contentHeight: code.height
                clip: true
                interactive: contentWidth > width
                flickableDirection: Flickable.HorizontalFlick
                QQC2.ScrollBar.horizontal: QQC2.ScrollBar {}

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
                visible: box.long
                icon.name: box.expanded ? "go-up" : "go-down"
                text: box.expanded ? "Recolher" : `Mostrar tudo (${box.lines} linhas)`
                font: Kirigami.Theme.smallFont
                onClicked: box.expanded = !box.expanded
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
            // Avaliar aparece ao passar o mouse (ou com o foco do teclado); uma avaliação feita fica à vista
            readonly property bool rating: footerHover.hovered || goodButton.activeFocus || badButton.activeFocus || message.rating.length > 0

            spacing: Kirigami.Units.smallSpacing

            HoverHandler {
                id: footerHover
            }

            QQC2.ToolButton {
                icon.name: "edit-copy"
                text: "Copiar a resposta"
                display: QQC2.AbstractButton.IconOnly
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: text
                onClicked: backend.copy(message.detail)
            }
            RatingButton {
                id: goodButton

                visible: message.ref.length > 0
                opacity: footer.rating ? 1 : 0
                good: true

                Behavior on opacity {
                    NumberAnimation { duration: Kirigami.Units.shortDuration }
                }
                checked: message.rating === "boa"
                onClicked: backend.rate(message.ref, message.rating === "boa" ? "" : "boa")
            }
            RatingButton {
                id: badButton

                visible: message.ref.length > 0
                opacity: footer.rating ? 1 : 0
                good: false

                Behavior on opacity {
                    NumberAnimation { duration: Kirigami.Units.shortDuration }
                }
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
                onClicked: backend.send("/refazer")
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
            QQC2.Label {
                Layout.fillWidth: true
                text: message.body
                textFormat: Text.PlainText
                font: Kirigami.Theme.smallFont
                color: Kirigami.Theme.disabledTextColor
                elide: Text.ElideRight
            }
        }
    }
}
