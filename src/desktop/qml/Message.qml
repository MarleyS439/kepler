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

    // Pede para pôr o texto de volta na caixa de digitação, para editar e reenviar
    signal editRequested(string text)

    readonly property int columnWidth: Math.min(width - Kirigami.Units.gridUnit * 2, Kirigami.Units.gridUnit * 46)

    implicitHeight: loader.implicitHeight
    height: loader.height

    Loader {
        id: loader

        x: Math.round((message.width - message.columnWidth) / 2)
        width: message.columnWidth
        sourceComponent: ({ user: userRow, header: headerRow, text: textRow, code: codeRow, tool: toolRow, block: blockRow, footer: footerRow })[message.kind] ?? noticeRow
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
        QQC2.ToolTip.text: hoveredLink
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
                Layout.fillWidth: true
                visible: text.length > 0
                text: parent.picture ? message.body.replace(parent.picture[0], "").trim() : message.body
                textFormat: TextEdit.MarkdownText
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
            implicitHeight: code.height + bar.height + Kirigami.Units.largeSpacing
            radius: Kirigami.Units.cornerRadius
            color: Kirigami.Theme.alternateBackgroundColor
            border.width: 1
            border.color: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.15)

            RowLayout {
                id: bar

                anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: Kirigami.Units.largeSpacing }

                QQC2.Label {
                    Layout.fillWidth: true
                    text: message.detail || "código"
                    textFormat: Text.PlainText
                    font: Kirigami.Theme.smallFont
                    color: Kirigami.Theme.disabledTextColor
                }
                QQC2.ToolButton {
                    icon.name: "edit-copy"
                    text: "Copiar"
                    onClicked: backend.copy(message.body)
                }
            }
            Flickable {
                anchors { left: parent.left; right: parent.right; top: bar.bottom; leftMargin: Kirigami.Units.largeSpacing; rightMargin: Kirigami.Units.largeSpacing }
                height: code.height
                contentWidth: code.implicitWidth
                clip: true
                interactive: contentWidth > width
                flickableDirection: Flickable.HorizontalFlick
                QQC2.ScrollBar.horizontal: QQC2.ScrollBar {}

                Selectable {
                    id: code

                    text: message.body
                    textFormat: TextEdit.PlainText
                    wrapMode: TextEdit.NoWrap
                    font: Kirigami.Theme.fixedWidthFont
                    bottomPadding: Kirigami.Units.largeSpacing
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

        // Ferramenta usada: o ícone e o nome da habilidade, o que ela fez e, num selo, se deu certo
        Item {
          implicitHeight: pill.height

          Rectangle {
            id: pill

            width: Math.min(toolLayout.implicitWidth + Kirigami.Units.largeSpacing * 2, parent.width)
            height: toolLayout.implicitHeight + Kirigami.Units.smallSpacing * 2
            radius: Kirigami.Units.cornerRadius
            color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, message.tone === "ok" ? Kirigami.Theme.textColor : Kirigami.Theme.negativeTextColor, 0.06)

            RowLayout {
                id: toolLayout

                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: Kirigami.Units.largeSpacing; rightMargin: Kirigami.Units.largeSpacing }
                spacing: Kirigami.Units.smallSpacing

                Item {
                    Layout.alignment: Qt.AlignVCenter
                    implicitWidth: Kirigami.Units.iconSizes.smallMedium
                    implicitHeight: implicitWidth

                    Kirigami.Icon {
                        anchors.fill: parent
                        source: message.icon || "system-run"
                        fallback: "system-run"
                    }
                    Kirigami.Icon {
                        anchors { right: parent.right; bottom: parent.bottom; rightMargin: -2; bottomMargin: -2 }
                        width: Kirigami.Units.iconSizes.small / 1.4
                        height: width
                        source: message.tone === "ok" ? "emblem-success" : "emblem-error"
                        fallback: message.tone === "ok" ? "checkmark" : "dialog-error"
                    }
                }
                QQC2.Label {
                    Layout.alignment: Qt.AlignTop
                    text: message.body
                    textFormat: Text.PlainText
                    font: Kirigami.Theme.smallFont
                }
                QQC2.Label {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignTop
                    text: message.detail
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    maximumLineCount: 4
                    elide: Text.ElideRight
                    font: Kirigami.Theme.smallFont
                    color: message.tone === "ok" ? Kirigami.Theme.disabledTextColor : Kirigami.Theme.negativeTextColor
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
            Selectable {
                Layout.fillWidth: true
                text: message.body
                textFormat: TextEdit.PlainText
                color: message.tone === "error" ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.textColor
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

            QQC2.ToolButton {
                icon.name: "edit-copy"
                text: "Copiar a resposta"
                display: QQC2.AbstractButton.IconOnly
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: text
                onClicked: backend.copy(message.detail)
            }
            RatingButton {
                visible: message.ref.length > 0
                good: true
                checked: message.rating === "boa"
                onClicked: backend.rate(message.ref, message.rating === "boa" ? "" : "boa")
            }
            RatingButton {
                visible: message.ref.length > 0
                good: false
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
