// Moldura que mostra, por um instante, em que monitor o Kepler vai olhar antes de capturar a tela.
// Fica por cima de tudo, não recebe cliques nem teclas e some antes da captura, para não sair na imagem.
import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.layershell as LayerShell

QtObject {
    property Instantiator frames: Instantiator {
        model: Qt.application.screens

        delegate: Window {
            id: frame

            required property var modelData

            screen: modelData
            visible: backend.looking.includes(modelData.name)
            color: "transparent"
            flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus
            title: "Kepler olhando"

            LayerShell.Window.scope: "kepler-look"
            LayerShell.Window.layer: LayerShell.Window.LayerOverlay
            LayerShell.Window.anchors: LayerShell.Window.AnchorTop | LayerShell.Window.AnchorBottom | LayerShell.Window.AnchorLeft | LayerShell.Window.AnchorRight
            LayerShell.Window.exclusionZone: -1
            LayerShell.Window.keyboardInteractivity: LayerShell.Window.KeyboardInteractivityNone
            LayerShell.Window.activateOnShow: false
            LayerShell.Window.wantsToBeOnActiveScreen: false

            Rectangle {
                id: border

                anchors.fill: parent
                color: "transparent"
                border.width: Kirigami.Units.smallSpacing * 1.5
                border.color: Kirigami.Theme.highlightColor
                radius: Kirigami.Units.cornerRadius

                SequentialAnimation on opacity {
                    running: frame.visible
                    loops: Animation.Infinite
                    NumberAnimation { from: 1; to: 0.45; duration: 350 }
                    NumberAnimation { from: 0.45; to: 1; duration: 350 }
                }
            }
            Rectangle {
                anchors { top: parent.top; horizontalCenter: parent.horizontalCenter; topMargin: Kirigami.Units.gridUnit * 2 }
                width: label.implicitWidth + Kirigami.Units.gridUnit * 2
                height: label.implicitHeight + Kirigami.Units.largeSpacing * 2
                radius: height / 2
                color: Kirigami.Theme.highlightColor

                RowLayout {
                    id: label

                    anchors.centerIn: parent
                    spacing: Kirigami.Units.smallSpacing

                    Kirigami.Icon {
                        source: "view-visible"
                        color: Kirigami.Theme.highlightedTextColor
                        implicitWidth: Kirigami.Units.iconSizes.small
                        implicitHeight: implicitWidth
                    }
                    Text {
                        text: `${backend.state.name} vai olhar esta tela`
                        color: Kirigami.Theme.highlightedTextColor
                        font.weight: Font.DemiBold
                    }
                }
            }
        }
    }
}
