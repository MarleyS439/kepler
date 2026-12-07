// Gráfico maximizado: o mesmo cartão (ChartCard ou SceneCard) numa janela própria, para girar, aproximar e ler os
// valores com espaço. Criada pelo botão "Maximizar" do cartão e destruída ao fechar (Esc ou o botão Fechar).
import QtQuick
import QtQuick.Window
import org.kde.kirigami as Kirigami

Window {
    id: win

    // O arquivo do cartão e o que ele mostra
    property url cardSource
    property var chart: ({})
    property string chartTitle

    title: chartTitle || "Gráfico"
    // Screen ainda vale 0 antes de a janela aparecer: o tamanho vem da tela do aplicativo (usado ao sair do maximizado)
    readonly property var screenInfo: Qt.application.screens.length ? Qt.application.screens[0] : null
    width: Math.round((screenInfo?.desktopAvailableWidth || 1280) * 0.8)
    height: Math.round((screenInfo?.desktopAvailableHeight || 800) * 0.8)
    minimumWidth: Kirigami.Units.gridUnit * 24
    minimumHeight: Kirigami.Units.gridUnit * 18
    color: Kirigami.Theme.backgroundColor
    visibility: Window.Maximized

    onClosing: Qt.callLater(win.destroy)

    Shortcut {
        sequences: [StandardKey.Cancel]
        onActivated: win.close()
    }

    Loader {
        id: loader

        anchors { fill: parent; margins: Kirigami.Units.largeSpacing }
        focus: true
        Component.onCompleted: setSource(win.cardSource, {chart: win.chart, title: win.chartTitle, expanded: true})
    }

    Connections {
        target: loader.item
        ignoreUnknownSignals: true

        function onCloseRequested() {
            win.close();
        }
    }
}
