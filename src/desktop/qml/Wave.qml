// Onda de voz, do microfone ou da fala do assistente: fitas que acompanham o volume, desenhadas pela placa de vídeo.
import QtQuick
import org.kde.kirigami as Kirigami

Item {
    id: wave

    // Volume de 0 a 7, do mais antigo ao atual
    property var levels: []
    // Sem voz, as fitas ficam discretas
    property bool strong: true
    readonly property color color: Kirigami.Theme.highlightColor
    readonly property bool flowing: GraphicsInfo.api !== GraphicsInfo.Software && ribbons.status !== ShaderEffect.Error

    // Cor vizinha da de destaque, para as fitas combinarem com qualquer tema
    function neighbor(turn: real): color {
        const base = wave.color;
        const dark = Kirigami.Theme.backgroundColor.hslLightness < 0.5;
        return Qt.hsla((Math.max(0, base.hslHue) + turn + 1) % 1, Math.max(0.75, base.hslSaturation), dark ? 0.66 : 0.52, 1);
    }

    implicitWidth: Kirigami.Units.gridUnit * 9
    implicitHeight: Kirigami.Units.gridUnit * 1.8

    Timer {
        // Trinta quadros por segundo bastam e poupam o processador, ocupado com a fala e o modelo
        interval: 33
        repeat: true
        running: wave.visible && wave.flowing && (wave.Window.window?.visible ?? false)
        onTriggered: {
            // O expoente destaca a fala normal, que fica no meio da escala
            const now = Math.pow(Math.max(0, ...wave.levels.slice(-3)) / 7, 0.7);
            const v = ribbons.volume;
            // Sobe rápido e desce devagar, como um medidor de som
            const follow = (old, target, up, down) => old + (target - old) * (target > old ? up : down);
            const quick = follow(v.x, now, 0.5, 0.14);
            ribbons.volume = Qt.vector4d(quick, follow(v.y, quick, 0.3, 0.1), follow(v.z, quick, 0.16, 0.06), 0);
            ribbons.phase += 0.06 + 0.13 * quick;
        }
    }

    ShaderEffect {
        id: ribbons

        property real phase: 0
        property real pixelWidth: width
        property real pixelHeight: height
        property vector4d volume: Qt.vector4d(0, 0, 0, 0)
        property color colorA: wave.neighbor(0)
        property color colorB: wave.neighbor(0.13)
        property color colorC: wave.neighbor(-0.15)

        anchors.fill: parent
        visible: wave.flowing
        opacity: wave.strong ? 1 : 0.55
        fragmentShader: Qt.resolvedUrl("wave.frag.qsb")

        Behavior on opacity { NumberAnimation { duration: Kirigami.Units.longDuration } }
    }

    // Reserva para computadores sem aceleração de vídeo
    Row {
        id: row

        readonly property int count: Math.max(0, Math.min(wave.levels.length || 24, Math.floor((wave.width + spacing) / 6)))

        anchors.centerIn: parent
        visible: !wave.flowing
        spacing: 3

        Repeater {
            model: wave.flowing ? 0 : row.count

            Rectangle {
                required property int index
                readonly property int level: wave.levels[wave.levels.length - row.count + index] ?? 0

                anchors.verticalCenter: parent.verticalCenter
                width: 3
                radius: 1.5
                height: 3 + (wave.height - 3) * level / 7
                color: wave.color
                opacity: wave.strong ? 0.45 + 0.55 * index / row.count : 0.4
            }
        }
    }
}
