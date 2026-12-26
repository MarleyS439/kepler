// Janela separada para visualizar HTML/CSS/JS renderizado e alternar com o código-fonte.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Window
import org.kde.kirigami as Kirigami

Window {
    id: win

    property string htmlContent: ""
    property string rawCode: ""
    property string language: "html"
    property bool showCode: false

    title: `Kepler · Visualização (${win.language || "html"})`
    readonly property var screenInfo: Qt.application.screens.length ? Qt.application.screens[0] : null
    width: Math.min(960, Math.round((screenInfo?.desktopAvailableWidth || 1280) * 0.72))
    height: Math.min(720, Math.round((screenInfo?.desktopAvailableHeight || 800) * 0.75))
    minimumWidth: Kirigami.Units.gridUnit * 24
    minimumHeight: Kirigami.Units.gridUnit * 18
    color: Kirigami.Theme.backgroundColor

    onClosing: Qt.callLater(win.destroy)

    Shortcut {
        sequences: [StandardKey.Cancel]
        onActivated: win.close()
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: toolbar.implicitHeight + Kirigami.Units.smallSpacing * 2
            color: Kirigami.Theme.alternateBackgroundColor

            RowLayout {
                id: toolbar

                anchors { fill: parent; leftMargin: Kirigami.Units.largeSpacing; rightMargin: Kirigami.Units.smallSpacing }
                spacing: Kirigami.Units.smallSpacing

                QQC2.Label {
                    Layout.fillWidth: true
                    text: win.showCode ? `Código (${win.language || "html"})` : "Visualização renderizada"
                    textFormat: Text.PlainText
                    font: Kirigami.Theme.smallFont
                    color: Kirigami.Theme.disabledTextColor
                }
                QQC2.ToolButton {
                    icon.name: win.showCode ? "view-preview" : "code-context"
                    text: win.showCode ? "Visualizar" : "Código"
                    display: QQC2.AbstractButton.TextBesideIcon
                    checkable: true
                    checked: win.showCode
                    onToggled: win.showCode = checked
                }
                QQC2.ToolButton {
                    visible: !win.showCode
                    icon.name: "view-refresh"
                    text: "Recarregar"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: if (previewLoader.item) previewLoader.item.reloadPreview()
                }
                QQC2.ToolButton {
                    icon.name: "internet-web-browser"
                    text: "Abrir em aba do navegador"
                    display: QQC2.AbstractButton.IconOnly
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.text: text
                    onClicked: backend.openHtmlInBrowser(win.htmlContent)
                }
                CopyButton {
                    payload: win.htmlContent
                    label: "Copiar HTML"
                }
            }
        }

        Loader {
            id: previewLoader

            Layout.fillWidth: true
            Layout.fillHeight: true
            active: !win.showCode
            visible: !win.showCode
            source: Qt.resolvedUrl("HtmlPreview.qml")
            onLoaded: {
                item.htmlContent = Qt.binding(() => win.htmlContent);
                item.expanded = true;
            }
        }

        Flickable {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.margins: Kirigami.Units.largeSpacing
            visible: win.showCode
            contentWidth: width
            contentHeight: codeEdit.height
            clip: true
            QQC2.ScrollBar.vertical: QQC2.ScrollBar {}

            TextEdit {
                id: codeEdit

                width: parent.width
                readOnly: true
                selectByMouse: true
                text: (typeof backend !== "undefined" && backend)
                    ? backend.highlight(win.htmlContent, "html", Kirigami.Theme.backgroundColor.hslLightness < 0.5, true)
                    : win.htmlContent
                textFormat: TextEdit.RichText
                wrapMode: TextEdit.Wrap
                font: Kirigami.Theme.fixedWidthFont
            }
        }
    }
}
