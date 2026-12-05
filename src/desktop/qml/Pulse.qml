// Indicador de espera: ondas circulares que nascem do centro e se dissolvem, em tons vizinhos da cor de destaque,
// com um ponto no meio que respira. Fica parado quando as animações do sistema estão desligadas.
import QtQuick
import org.kde.kirigami as Kirigami

Item {
    id: pulse

    property bool running: true
    property color color: Kirigami.Theme.highlightColor
    // Quantas ondas ao mesmo tempo e quanto dura cada uma
    property int rings: 3
    property int period: 1800
    // De 0 a 1, em laço: cada onda está numa fase diferente dele
    property real progress: 0
    readonly property bool animated: running && visible && Kirigami.Units.longDuration > 0
        && (Window.window?.visible ?? false)

    // Cor vizinha da de destaque, para combinar com qualquer tema (o mesmo cálculo da onda de voz)
    function neighbor(turn: real): color {
        const dark = Kirigami.Theme.backgroundColor.hslLightness < 0.5;
        return Qt.hsla((Math.max(0, color.hslHue) + turn + 1) % 1, Math.max(0.7, color.hslSaturation), dark ? 0.66 : 0.5, 1);
    }

    implicitWidth: Kirigami.Units.iconSizes.smallMedium
    implicitHeight: implicitWidth

    NumberAnimation on progress {
        from: 0
        to: 1
        duration: pulse.period
        loops: Animation.Infinite
        running: pulse.animated
    }

    Repeater {
        model: pulse.rings

        Rectangle {
            required property int index
            // Fase desta onda, já com a desaceleração: sai rápido do centro e chega devagar à borda
            readonly property real phase: pulse.animated ? (pulse.progress + index / pulse.rings) % 1 : 0.6
            readonly property real eased: 1 - Math.pow(1 - phase, 3)

            anchors.centerIn: parent
            width: Math.min(pulse.width, pulse.height)
            height: width
            radius: width / 2
            antialiasing: true
            // Um véu leve dentro da onda e a borda fina, que afina mais ao se afastar
            color: Qt.alpha(border.color, 0.10 * (1 - phase))
            border.width: Math.max(1, width / 22) * (1.3 - 0.5 * eased)
            border.color: pulse.neighbor((index - 1) * 0.05)
            scale: 0.3 + 0.7 * eased
            // Nasce transparente (sem brigar com o ponto do meio), aparece e some ao chegar à borda
            opacity: pulse.animated ? Math.min(1, phase * 6) * Math.pow(1 - phase, 1.4) : (index === 0 ? 0.6 : 0)
        }
    }

    Rectangle {
        // O ponto do meio: cresce e encolhe junto com o nascimento das ondas
        readonly property real breath: pulse.animated ? (1 + Math.cos(pulse.progress * pulse.rings * 2 * Math.PI)) / 2 : 1

        anchors.centerIn: parent
        width: Math.min(pulse.width, pulse.height) * 0.24
        height: width
        radius: width / 2
        antialiasing: true
        color: pulse.neighbor(0)
        scale: 0.7 + 0.3 * breath
        opacity: 0.75 + 0.25 * breath
    }
}
