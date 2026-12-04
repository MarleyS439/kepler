// Onda de voz, do microfone ou da fala do assistente.
import QtQuick
import org.kde.kirigami as Kirigami

Row {
    id: wave

    property var levels: []
    property int bars: 24
    property color color: Kirigami.Theme.highlightColor

    height: Kirigami.Units.gridUnit * 1.4
    spacing: 3

    Repeater {
        model: wave.bars

        Rectangle {
            required property int index
            readonly property int level: wave.levels[wave.levels.length - wave.bars + index] ?? 0

            anchors.verticalCenter: parent.verticalCenter
            width: 3
            radius: 1.5
            height: 3 + (wave.height - 3) * level / 7
            color: wave.color
            opacity: 0.45 + 0.55 * index / wave.bars
        }
    }
}
