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
                font: Kirigami.Theme.smallFont
                color: Kirigami.Theme.disabledTextColor
            }
        }
    }

    Component {
        id: textRow

        Selectable {
            text: message.body
            textFormat: TextEdit.MarkdownText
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

        RowLayout {
            spacing: Kirigami.Units.smallSpacing

            Kirigami.Icon {
                Layout.alignment: Qt.AlignTop
                source: message.tone === "ok" ? "checkmark" : "dialog-error"
                implicitWidth: Kirigami.Units.iconSizes.small
                implicitHeight: Kirigami.Units.iconSizes.small
            }
            QQC2.Label {
                Layout.alignment: Qt.AlignTop
                text: message.body
                textFormat: Text.PlainText
                font: Kirigami.Theme.smallFont
            }
            QQC2.Label {
                Layout.fillWidth: true
                text: message.detail
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                maximumLineCount: 4
                elide: Text.ElideRight
                font: Kirigami.Theme.smallFont
                color: Kirigami.Theme.disabledTextColor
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
