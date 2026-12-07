// Gráfico interativo da habilidade "plot": linhas (funções de x) ou barras (valores).
// Desenhado com QtQuick Shapes, que faz parte do Qt Quick (LGPL); o QtCharts é só GPL e não combina com a licença.
// Passar o mouse mostra os valores; a roda aproxima, arrastar move e o duplo clique volta ao gráfico inteiro.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import QtQuick.Shapes
import org.kde.kirigami as Kirigami

Rectangle {
    id: card

    // {kind: "line", series: [{name, role, points: [[x, y] | null]}], shade: {from, to, value} | null}
    // ou {kind: "bar", bars: [{label, value}]}
    property var chart: ({})
    property string title

    readonly property bool bars: chart.kind === "bar"
    readonly property var series: chart.series ?? []
    readonly property var colors: [Kirigami.Theme.highlightColor, Kirigami.Theme.neutralTextColor,
                                    Kirigami.Theme.positiveTextColor, Kirigami.Theme.negativeTextColor]

    // Intervalo de x de todos os pontos e o que está à vista (muda com o zoom)
    readonly property var dataRange: {
        let low = Infinity, high = -Infinity;
        for (const line of series)
            for (const point of line.points)
                if (point) {
                    low = Math.min(low, point[0]);
                    high = Math.max(high, point[0]);
                }
        return low < high ? [low, high] : [0, 1];
    }
    property real viewMin: dataRange[0]
    property real viewMax: dataRange[1]
    onDataRangeChanged: resetView()

    // Intervalo de y do que está à vista, com folga; com área pintada, inclui o zero. Picos isolados (perto de uma
    // assíntota) não achatam o resto: a escala vai até um pouco além de 95% dos pontos
    readonly property var yRange: {
        const values = [];
        for (const line of series)
            for (const point of line.points)
                if (point && point[0] >= viewMin && point[0] <= viewMax)
                    values.push(point[1]);
        values.sort((a, b) => a - b);
        let low = values.length ? values[0] : Infinity, high = values.length ? values[values.length - 1] : -Infinity;
        if (values.length >= 20) {
            const q05 = values[Math.floor(values.length * 0.05)], q95 = values[Math.ceil(values.length * 0.95) - 1];
            const spread = (q95 - q05) || 1;
            low = Math.max(low, q05 - spread * 0.5);
            high = Math.min(high, q95 + spread * 0.5);
        }
        if (bars) {
            low = 0;
            high = 0;
            for (const bar of chart.bars ?? []) {
                low = Math.min(low, bar.value);
                high = Math.max(high, bar.value);
            }
        }
        if (!isFinite(low))
            return [-1, 1];
        if (chart.shade) {
            low = Math.min(low, 0);
            high = Math.max(high, 0);
        }
        const pad = (high - low) * 0.08 || Math.abs(high) * 0.1 || 1;
        return [low - pad, high + pad];
    }

    function resetView() {
        viewMin = dataRange[0];
        viewMax = dataRange[1];
    }

    // Marcas "redondas" do eixo: 1, 2 ou 5 vezes uma potência de 10
    function ticks(low: real, high: real, count: int): var {
        const raw = (high - low) / Math.max(1, count);
        if (!(raw > 0))
            return [];
        const power = Math.pow(10, Math.floor(Math.log10(raw)));
        const step = [1, 2, 5, 10].map(f => f * power).find(s => s >= raw) ?? raw;
        const found = [];
        for (let value = Math.ceil(low / step) * step; value <= high + step * 1e-9 && found.length < 30; value += step)
            found.push(Math.abs(value) < step * 1e-9 ? 0 : value);
        return found;
    }

    function format(value: real): string {
        const size = Math.abs(value);
        const digits = size >= 1000 || size === 0 ? 0 : size >= 10 ? 1 : size >= 1 ? 2 : 3;
        return Number(value).toLocaleString(Qt.locale(), "f", digits).replace(/([.,]\d*?)0+$/, "$1").replace(/[.,]$/, "");
    }

    // Na janela maximizada (ChartWindow.qml) o gráfico ocupa toda a altura
    property bool expanded: false
    signal closeRequested()
    property var maximizedWindow: null

    function openMaximized() {
        const component = Qt.createComponent(Qt.resolvedUrl("ChartWindow.qml"));
        if (component.status !== Component.Ready) {
            console.warn(component.errorString());
            return;
        }
        // Guardada aqui: sem referência, o coletor de lixo do JavaScript apagaria a janela
        card.maximizedWindow = component.createObject(null, {cardSource: Qt.resolvedUrl("ChartCard.qml"), chart: card.chart, chartTitle: card.title});
        if (!card.maximizedWindow) {
            console.warn(component.errorString());
            return;
        }
        card.maximizedWindow.closing.connect(() => card.maximizedWindow = null);
        card.maximizedWindow.show();
    }

    implicitHeight: content.implicitHeight + Kirigami.Units.largeSpacing * 2
    radius: Kirigami.Units.cornerRadius * 2
    color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.highlightColor, 0.06)
    border.width: 1
    border.color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.highlightColor, 0.3)

    ColumnLayout {
        id: content

        anchors { fill: parent; margins: Kirigami.Units.largeSpacing }
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            Kirigami.Icon {
                implicitWidth: Kirigami.Units.iconSizes.smallMedium
                implicitHeight: implicitWidth
                source: card.bars ? "office-chart-bar" : "office-chart-line"
                color: Kirigami.Theme.highlightColor
            }
            Kirigami.Heading {
                Layout.fillWidth: true
                level: 4
                text: card.title
                elide: Text.ElideRight
            }
            QQC2.ToolButton {
                visible: !card.bars && (card.viewMin > card.dataRange[0] || card.viewMax < card.dataRange[1])
                icon.name: "zoom-original"
                text: "Ver tudo"
                display: QQC2.AbstractButton.IconOnly
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: text
                onClicked: card.resetView()
            }
            QQC2.ToolButton {
                visible: !card.expanded
                icon.name: "view-fullscreen"
                text: "Maximizar"
                display: QQC2.AbstractButton.IconOnly
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: "Maximizar para interagir"
                onClicked: card.openMaximized()
            }
            QQC2.ToolButton {
                visible: card.expanded
                icon.name: "window-close"
                text: "Fechar"
                display: QQC2.AbstractButton.TextBesideIcon
                QQC2.ToolTip.visible: hovered
                QQC2.ToolTip.text: "Fechar (Esc)"
                onClicked: card.closeRequested()
            }
        }

        // Legenda: só com mais de uma linha
        Flow {
            Layout.fillWidth: true
            visible: card.series.length > 1 || !!card.chart.shade
            spacing: Kirigami.Units.largeSpacing

            Repeater {
                model: card.series

                RowLayout {
                    required property var modelData
                    required property int index

                    spacing: Kirigami.Units.smallSpacing

                    Rectangle {
                        implicitWidth: Kirigami.Units.gridUnit
                        implicitHeight: 2
                        color: modelData.role === "derivative" ? Kirigami.Theme.neutralTextColor : card.colors[index % card.colors.length]
                    }
                    QQC2.Label {
                        text: modelData.name
                        font: Kirigami.Theme.smallFont
                    }
                }
            }
            RowLayout {
                visible: !!card.chart.shade
                spacing: Kirigami.Units.smallSpacing

                Rectangle {
                    implicitWidth: Kirigami.Units.gridUnit
                    implicitHeight: Kirigami.Units.gridUnit * 0.6
                    color: Qt.alpha(Kirigami.Theme.highlightColor, 0.25)
                }
                QQC2.Label {
                    text: card.chart.shade ? `integral ≈ ${card.format(card.chart.shade.value)}` : ""
                    font: Kirigami.Theme.smallFont
                }
            }
        }

        Item {
            id: plot

            readonly property real leftGap: yLabels.width + Kirigami.Units.smallSpacing
            readonly property real bottomGap: Kirigami.Units.gridUnit * 1.3
            readonly property real areaWidth: Math.max(1, width - leftGap)
            readonly property real areaHeight: Math.max(1, height - bottomGap)

            function px(x: real): real {
                return (x - card.viewMin) / (card.viewMax - card.viewMin || 1) * areaWidth;
            }
            function py(y: real): real {
                return (card.yRange[1] - y) / (card.yRange[1] - card.yRange[0] || 1) * areaHeight;
            }

            Layout.fillWidth: true
            Layout.preferredHeight: card.expanded ? -1 : Kirigami.Units.gridUnit * 13
            Layout.fillHeight: card.expanded

            // Rótulos do eixo y; a largura acompanha o maior
            Item {
                id: yLabels

                width: Math.max(Kirigami.Units.gridUnit * 1.5, widest.width)
                height: plot.areaHeight

                TextMetrics {
                    id: widest

                    font: Kirigami.Theme.smallFont
                    text: card.ticks(card.yRange[0], card.yRange[1], 5).map(card.format).reduce((a, b) => b.length > a.length ? b : a, "")
                }
                Repeater {
                    model: card.ticks(card.yRange[0], card.yRange[1], 5)

                    QQC2.Label {
                        required property real modelData

                        anchors.right: parent.right
                        y: plot.py(modelData) - height / 2
                        text: card.format(modelData)
                        font: Kirigami.Theme.smallFont
                        color: Kirigami.Theme.disabledTextColor
                    }
                }
            }

            Item {
                id: area

                x: plot.leftGap
                width: plot.areaWidth
                height: plot.areaHeight
                clip: true

                // Grade
                Repeater {
                    model: card.ticks(card.yRange[0], card.yRange[1], 5)

                    Rectangle {
                        required property real modelData

                        width: area.width
                        height: 1
                        y: Math.round(plot.py(modelData))
                        color: modelData === 0 ? Kirigami.Theme.disabledTextColor : Qt.alpha(Kirigami.Theme.textColor, 0.08)
                    }
                }
                Repeater {
                    model: card.bars ? [] : card.ticks(card.viewMin, card.viewMax, Math.max(2, Math.floor(area.width / (Kirigami.Units.gridUnit * 4))))

                    Rectangle {
                        required property real modelData

                        width: 1
                        height: area.height
                        x: Math.round(plot.px(modelData))
                        color: modelData === 0 ? Kirigami.Theme.disabledTextColor : Qt.alpha(Kirigami.Theme.textColor, 0.08)
                    }
                }

                // Área da integral
                Shape {
                    anchors.fill: parent
                    visible: !!card.chart.shade && card.series.length > 0
                    preferredRendererType: Shape.CurveRenderer

                    ShapePath {
                        strokeWidth: -1
                        fillColor: Qt.alpha(Kirigami.Theme.highlightColor, 0.22)

                        PathPolyline {
                            path: {
                                const shade = card.chart.shade;
                                if (!shade || !card.series.length)
                                    return [];
                                const zero = plot.py(0), points = [];
                                for (const point of card.series[0].points)
                                    if (point && point[0] >= shade.from && point[0] <= shade.to)
                                        points.push(Qt.point(plot.px(point[0]), plot.py(point[1])));
                                if (!points.length)
                                    return [];
                                return [Qt.point(points[0].x, zero), ...points, Qt.point(points[points.length - 1].x, zero)];
                            }
                        }
                    }
                }

                // Linhas; um ponto sem valor (fora do domínio) parte a linha
                Repeater {
                    model: card.bars ? [] : card.series

                    Shape {
                        id: curve

                        required property var modelData
                        required property int index
                        readonly property bool dashed: modelData.role === "derivative"

                        anchors.fill: parent
                        preferredRendererType: Shape.CurveRenderer

                        ShapePath {
                            strokeColor: curve.dashed ? Kirigami.Theme.neutralTextColor : card.colors[curve.index % card.colors.length]
                            strokeWidth: 2
                            strokeStyle: curve.dashed ? ShapePath.DashLine : ShapePath.SolidLine
                            dashPattern: [4, 3]
                            fillColor: "transparent"
                            joinStyle: ShapePath.RoundJoin
                            capStyle: ShapePath.RoundCap

                            PathMultiline {
                                paths: {
                                    const pieces = [];
                                    let piece = [];
                                    const top = -area.height, bottom = area.height * 2;
                                    for (const point of curve.modelData.points) {
                                        if (point) {
                                            // Assíntotas (tan, 1/x): limita para o traço não atravessar a área inteira
                                            const y = plot.py(point[1]);
                                            piece.push(Qt.point(plot.px(point[0]), Math.max(top, Math.min(bottom, y))));
                                        } else if (piece.length) {
                                            pieces.push(piece);
                                            piece = [];
                                        }
                                    }
                                    if (piece.length)
                                        pieces.push(piece);
                                    return pieces;
                                }
                            }
                        }
                    }
                }

                // Barras
                Repeater {
                    id: barRepeater

                    model: card.bars ? card.chart.bars : []

                    Rectangle {
                        required property var modelData
                        required property int index
                        readonly property real slot: area.width / Math.max(1, barRepeater.count)

                        x: index * slot + slot * 0.15
                        width: slot * 0.7
                        y: Math.min(plot.py(0), plot.py(modelData.value))
                        height: Math.max(1, Math.abs(plot.py(modelData.value) - plot.py(0)))
                        radius: Kirigami.Units.cornerRadius
                        color: hover.hoveredBar === index ? Qt.lighter(Kirigami.Theme.highlightColor, 1.2) : card.colors[0]
                    }
                }

                // Linha e valores sob o mouse
                Rectangle {
                    visible: hover.containsMouse && !card.bars
                    x: Math.round(hover.mouseX)
                    width: 1
                    height: area.height
                    color: Kirigami.Theme.disabledTextColor
                }
                Repeater {
                    model: hover.containsMouse && !card.bars ? card.series : []

                    Rectangle {
                        required property var modelData
                        required property int index
                        readonly property var point: hover.pointAt(modelData.points)

                        visible: !!point
                        width: Kirigami.Units.smallSpacing * 2
                        height: width
                        radius: width / 2
                        x: point ? plot.px(point[0]) - width / 2 : 0
                        y: point ? plot.py(point[1]) - height / 2 : 0
                        color: modelData.role === "derivative" ? Kirigami.Theme.neutralTextColor : card.colors[index % card.colors.length]
                    }
                }

                MouseArea {
                    id: hover

                    property real pressX: -1
                    property real pressMin
                    property real pressMax
                    readonly property int hoveredBar: card.bars && containsMouse ? Math.floor(mouseX / (area.width / Math.max(1, barRepeater.count))) : -1
                    readonly property real valueX: card.viewMin + mouseX / area.width * (card.viewMax - card.viewMin)

                    // O ponto da série mais perto do mouse; os pontos vêm igualmente espaçados
                    function pointAt(points: var): var {
                        if (!points.length)
                            return null;
                        const index = Math.round((valueX - card.dataRange[0]) / (card.dataRange[1] - card.dataRange[0] || 1) * (points.length - 1));
                        return points[Math.max(0, Math.min(points.length - 1, index))];
                    }

                    anchors.fill: parent
                    hoverEnabled: true
                    acceptedButtons: Qt.LeftButton
                    cursorShape: card.bars ? Qt.ArrowCursor : pressed ? Qt.ClosedHandCursor : Qt.CrossCursor

                    onPressed: mouse => {
                        pressX = mouse.x;
                        pressMin = card.viewMin;
                        pressMax = card.viewMax;
                    }
                    onReleased: pressX = -1
                    onPositionChanged: mouse => {
                        if (pressX < 0 || card.bars)
                            return;
                        // Arrastar move a vista, sem passar dos pontos calculados
                        const span = pressMax - pressMin;
                        let shift = -(mouse.x - pressX) / area.width * span;
                        shift = Math.max(card.dataRange[0] - pressMin, Math.min(card.dataRange[1] - pressMax, shift));
                        card.viewMin = pressMin + shift;
                        card.viewMax = pressMax + shift;
                    }
                    onDoubleClicked: card.resetView()
                    onWheel: wheel => {
                        if (card.bars) {
                            wheel.accepted = false;
                            return;
                        }
                        // Aproxima em volta do mouse; afastar para no gráfico inteiro
                        const factor = wheel.angleDelta.y > 0 ? 0.8 : 1.25;
                        const full = card.dataRange[1] - card.dataRange[0];
                        const span = Math.min(full, Math.max(full / 200, (card.viewMax - card.viewMin) * factor));
                        let low = valueX - (valueX - card.viewMin) / (card.viewMax - card.viewMin) * span;
                        low = Math.max(card.dataRange[0], Math.min(card.dataRange[1] - span, low));
                        card.viewMin = low;
                        card.viewMax = low + span;
                    }
                }

                // Caixa com os valores
                Rectangle {
                    id: tip

                    readonly property var lines: {
                        if (!hover.containsMouse)
                            return [];
                        if (card.bars) {
                            const bar = (card.chart.bars ?? [])[hover.hoveredBar];
                            return bar ? [`${bar.label}: ${card.format(bar.value)}`] : [];
                        }
                        const found = [`x = ${card.format(hover.valueX)}`];
                        for (const line of card.series) {
                            const point = hover.pointAt(line.points);
                            found.push(`${line.role === "derivative" ? "f′" : card.series.length > 1 ? line.name : "f"}: ${point ? card.format(point[1]) : "—"}`);
                        }
                        return found;
                    }

                    visible: lines.length > 0
                    x: hover.mouseX + width + Kirigami.Units.largeSpacing > area.width ? hover.mouseX - width - Kirigami.Units.smallSpacing : hover.mouseX + Kirigami.Units.smallSpacing
                    y: Kirigami.Units.smallSpacing
                    width: tipText.implicitWidth + Kirigami.Units.smallSpacing * 2
                    height: tipText.implicitHeight + Kirigami.Units.smallSpacing * 2
                    radius: Kirigami.Units.cornerRadius
                    color: Qt.alpha(Kirigami.Theme.backgroundColor, 0.92)
                    border.width: 1
                    border.color: Qt.alpha(Kirigami.Theme.textColor, 0.2)

                    QQC2.Label {
                        id: tipText

                        anchors.centerIn: parent
                        text: tip.lines.join("\n")
                        font: Kirigami.Theme.smallFont
                    }
                }
            }

            // Rótulos do eixo x
            Item {
                x: plot.leftGap
                y: plot.areaHeight + Kirigami.Units.smallSpacing / 2
                width: plot.areaWidth
                height: plot.bottomGap

                Repeater {
                    model: card.bars ? card.chart.bars : card.ticks(card.viewMin, card.viewMax, Math.max(2, Math.floor(plot.areaWidth / (Kirigami.Units.gridUnit * 4))))

                    QQC2.Label {
                        required property var modelData
                        required property int index
                        readonly property real slot: plot.areaWidth / Math.max(1, (card.chart.bars ?? []).length)

                        x: card.bars ? index * slot + (slot - width) / 2 : Math.max(0, Math.min(parent.width - width, plot.px(modelData) - width / 2))
                        width: card.bars ? Math.min(implicitWidth, slot) : implicitWidth
                        text: card.bars ? modelData.label : card.format(modelData)
                        elide: Text.ElideRight
                        font: Kirigami.Theme.smallFont
                        color: Kirigami.Theme.disabledTextColor
                    }
                }
            }
        }

        QQC2.Label {
            Layout.fillWidth: true
            visible: !card.bars
            text: "Passe o mouse para ver os valores · role para aproximar · arraste para mover · duplo clique volta"
            font: Kirigami.Theme.smallFont
            color: Kirigami.Theme.disabledTextColor
            elide: Text.ElideRight
        }
    }
}
