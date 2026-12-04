// Balão sobre as outras janelas. Por voz, fica no canto e não tira o foco de nada; pelo KRunner, aparece no alto,
// onde a pessoa estava digitando, e aceita uma nova pergunta em seguida. O desenho segue o das notificações do Plasma.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.layershell as LayerShell

Window {
    id: balloon

    readonly property int margin: Kirigami.Units.largeSpacing
    // Espaço transparente em volta, onde a sombra é desenhada
    readonly property int halo: Kirigami.Units.gridUnit
    readonly property bool typed: backend.typed
    readonly property bool active: backend.busy || backend.activity.kind === "listening"

    visible: backend.balloon
    width: Kirigami.Units.gridUnit * (typed ? 32 : 22) + halo * 2
    // Só o cabeçalho enquanto não há texto, como ao começar a ouvir
    height: header.height + (content.implicitHeight > 0 ? content.implicitHeight + margin * 2 : 2) + halo * 2
    color: "transparent"
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    title: "Kepler"
    onVisibleChanged: {
        if (visible && typed)
            followUp.forceActiveFocus();
        followUp.clear();
    }

    LayerShell.Window.scope: "kepler"
    LayerShell.Window.layer: LayerShell.Window.LayerTop
    LayerShell.Window.anchors: typed ? LayerShell.Window.AnchorTop : LayerShell.Window.AnchorBottom | LayerShell.Window.AnchorRight
    LayerShell.Window.keyboardInteractivity: typed ? LayerShell.Window.KeyboardInteractivityOnDemand : LayerShell.Window.KeyboardInteractivityNone
    LayerShell.Window.activateOnShow: typed
    LayerShell.Window.wantsToBeOnActiveScreen: true
    LayerShell.Window.margins.top: typed ? Kirigami.Units.gridUnit * 3 : 0
    LayerShell.Window.margins.bottom: 0
    LayerShell.Window.margins.right: 0

    Kirigami.ShadowedRectangle {
        id: frame

        anchors { fill: parent; margins: balloon.halo }
        radius: Kirigami.Units.cornerRadius
        color: Kirigami.Theme.backgroundColor
        border.width: 1
        border.color: Kirigami.ColorUtils.linearInterpolation(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, Kirigami.Theme.frameContrast)
        shadow.size: balloon.halo
        shadow.yOffset: 2
        shadow.color: Qt.rgba(0, 0, 0, 0.4)
    }

    HoverHandler {
        onHoveredChanged: backend.holdBalloon(hovered || followUp.text.length > 0)
    }

    Shortcut {
        sequence: "Escape"
        onActivated: {
            if (balloon.active)
                backend.stop();
            backend.hideBalloon();
        }
    }

    Kirigami.ShadowedRectangle {
        id: header

        anchors { left: frame.left; right: frame.right; top: frame.top; margins: 1 }
        height: bar.implicitHeight + Kirigami.Units.smallSpacing * 2
        corners.topLeftRadius: frame.radius - 1
        corners.topRightRadius: frame.radius - 1
        color: Kirigami.Theme.backgroundColor
        Kirigami.Theme.colorSet: Kirigami.Theme.Header
        Kirigami.Theme.inherit: false

        Kirigami.Separator {
            visible: content.implicitHeight > 0
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        }

        RowLayout {
            id: bar

            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: balloon.margin; rightMargin: Kirigami.Units.smallSpacing }
            spacing: Kirigami.Units.smallSpacing

            Image {
                Layout.rightMargin: Kirigami.Units.smallSpacing
                source: Qt.resolvedUrl("../../../assets/icons/kepler.svg")
                sourceSize: Qt.size(Kirigami.Units.iconSizes.smallMedium, Kirigami.Units.iconSizes.smallMedium)
            }
            Wave {
                height: Kirigami.Units.gridUnit
                visible: backend.activity.kind === "listening" || backend.activity.kind === "speaking"
                levels: backend.levels
                color: backend.activity.kind === "listening" && !backend.activity.speaking ? Kirigami.Theme.disabledTextColor : Kirigami.Theme.highlightColor
            }
            QQC2.Label {
                Layout.fillWidth: true
                text: {
                    switch (backend.activity.kind) {
                    case "listening": return backend.activity.speaking ? "Ouvindo" : "Pode falar";
                    case "working": return backend.activity.label + "…" + (backend.activity.reason ? ` ${backend.activity.reason}` : "");
                    case "speaking": return "";
                    }
                    return balloon.typed ? backend.heard : backend.state.name;
                }
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: Kirigami.Theme.disabledTextColor
            }
            QQC2.ToolButton {
                visible: !balloon.active && backend.answer.length > 0
                icon.name: "edit-copy"
                text: "Copiar a resposta"
                display: QQC2.AbstractButton.IconOnly
                onClicked: backend.copyAnswer()
            }
            QQC2.ToolButton {
                icon.name: "window"
                text: "Abrir a conversa"
                display: QQC2.AbstractButton.IconOnly
                onClicked: backend.openWindow()
            }
            QQC2.ToolButton {
                icon.name: balloon.active ? "media-playback-stop" : "window-close"
                text: balloon.active ? "Parar" : "Fechar"
                display: QQC2.AbstractButton.IconOnly
                onClicked: balloon.active ? backend.stop() : backend.hideBalloon()
            }
        }
    }

    ColumnLayout {
        id: content

        anchors { left: frame.left; right: frame.right; top: header.bottom; margins: balloon.margin }
        spacing: Kirigami.Units.largeSpacing

        QQC2.Label {
            Layout.fillWidth: true
            visible: !balloon.typed && text.length > 0
            text: backend.heard
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            maximumLineCount: 3
            elide: Text.ElideRight
            color: Kirigami.Theme.disabledTextColor
        }
        Flickable {
            id: scroll

            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(answer.implicitHeight, Kirigami.Units.gridUnit * (balloon.typed ? 22 : 12))
            visible: backend.answer.length > 0
            contentHeight: answer.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            QQC2.ScrollBar.vertical: QQC2.ScrollBar {}
            // Durante a resposta, acompanha o texto
            onContentHeightChanged: if (backend.busy && contentHeight > height) contentY = contentHeight - height

            TextEdit {
                id: answer

                width: scroll.width - Kirigami.Units.largeSpacing
                text: backend.answer
                textFormat: TextEdit.MarkdownText
                readOnly: true
                selectByMouse: true
                wrapMode: TextEdit.Wrap
                color: Kirigami.Theme.textColor
                selectionColor: Kirigami.Theme.highlightColor
                selectedTextColor: Kirigami.Theme.highlightedTextColor
                font: Kirigami.Theme.defaultFont
                onLinkActivated: link => backend.openLink(link)
            }
        }
        QQC2.TextField {
            id: followUp

            Layout.fillWidth: true
            visible: balloon.typed && !balloon.active
            placeholderText: "Perguntar mais alguma coisa"
            onVisibleChanged: if (visible) forceActiveFocus()
            onTextEdited: backend.holdBalloon(true)
            onAccepted: {
                const question = text;
                clear();
                backend.askInBalloon(question);
            }
        }
    }
}
