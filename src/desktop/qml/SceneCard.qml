// Cena 3D da habilidade "plot": formas (esfera, cubo, cilindro, cone, toro), superfícies z = f(x, y) e paramétricas,
// curvas no espaço e pontos. Desenhada no Canvas do Qt Quick (LGPL), com projeção ortográfica e as faces ordenadas
// do fundo para a frente; o Qt Quick 3D e o Qt Graphs são só GPL e não combinam com a licença.
// Arrastar gira, a roda aproxima, o duplo clique volta à vista inicial e passar o mouse mostra as coordenadas.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Rectangle {
    id: card

    // {kind: "scene", surfaces: [{group, byHeight, fine: [[[x, y, z] | null]], coarse}], curves: [{group, points, params}],
    //  points: [[x, y, z]], objects: [nome], top: bool}
    property var chart: ({})
    property string title

    readonly property var colors: ["#3daee9", "#f67400", "#27ae60", "#da4453", "#9b59b6", "#fdbc4b", "#1abc9c", "#7f8c8d"]
    readonly property var surfaces: chart.surfaces ?? []
    readonly property var curves: chart.curves ?? []
    readonly property var dots: chart.points ?? []

    // Caixa que envolve tudo; formas, curvas e pontos mantêm as proporções (a esfera fica redonda), só superfícies
    // z = f(x, y) esticam cada eixo para encher a caixa
    readonly property var bounds: {
        const low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity];
        const heights = [];
        const take = p => {
            for (let k = 0; k < 3; ++k) {
                low[k] = Math.min(low[k], p[k]);
                high[k] = Math.max(high[k], p[k]);
            }
        };
        for (const s of surfaces)
            for (const row of s.fine)
                for (const p of row)
                    if (p) {
                        take(p);
                        if (s.byHeight)
                            heights.push(p[2]);
                    }
        for (const c of curves)
            for (const p of c.points)
                if (p)
                    take(p);
        for (const p of dots)
            take(p);
        if (!isFinite(low[0]))
            return {low: [-1, -1, -1], high: [1, 1, 1], half: [1, 1, 1], zScale: null, equal: true};
        let zScale = null;
        if (heights.length) {
            heights.sort((a, b) => a - b);
            let zl = heights[0], zh = heights[heights.length - 1];
            if (heights.length >= 20) {
                const q05 = heights[Math.floor(heights.length * 0.05)], q95 = heights[Math.ceil(heights.length * 0.95) - 1];
                const spread = (q95 - q05) || 1;
                zl = Math.max(zl, q05 - spread * 0.5);
                zh = Math.min(zh, q95 + spread * 0.5);
            }
            zScale = zl < zh ? [zl, zh] : [zl - 1, zh + 1];
        }
        const equal = !(surfaces.length && surfaces.every(s => s.byHeight) && !curves.length && !dots.length);
        if (!equal && zScale) {
            low[2] = zScale[0];
            high[2] = zScale[1];
        }
        const spans = [0, 1, 2].map(k => Math.max(high[k] - low[k], 1e-9));
        const largest = Math.max(...spans);
        return {low: low, high: high, spans: spans, zScale: zScale, equal: equal,
                half: equal ? spans.map(s => Math.max(s / largest, 0.02)) : [1, 1, 0.7]};
    }

    property real azimuth: chart.top ? 0 : -50 * Math.PI / 180
    property real elevation: chart.top ? -Math.PI / 2 + 0.001 : 25 * Math.PI / 180
    property real zoom: 1
    property bool turning: false
    property var hover: null // {x, y, text}

    function resetView() {
        azimuth = chart.top ? 0 : -50 * Math.PI / 180;
        elevation = chart.top ? -Math.PI / 2 + 0.001 : 25 * Math.PI / 180;
        zoom = 1;
        scene.requestPaint();
    }

    function format(value: real): string {
        const size = Math.abs(value);
        const digits = size >= 1000 || size === 0 ? 0 : size >= 10 ? 1 : size >= 1 ? 2 : 3;
        return Number(value).toLocaleString(Qt.locale(), "f", digits).replace(/([.,]\d*?)0+$/, "$1").replace(/[.,]$/, "");
    }

    // Viridis aproximado, para superfícies coloridas pela altura
    function ramp(t: real): var {
        const stops = [[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]];
        t = Math.max(0, Math.min(1, t)) * (stops.length - 1);
        const i = Math.min(stops.length - 2, Math.floor(t)), f = t - i;
        return [0, 1, 2].map(k => stops[i][k] + (stops[i + 1][k] - stops[i][k]) * f);
    }

    function hexRgb(hex: string): var {
        return [parseInt(hex.substr(1, 2), 16), parseInt(hex.substr(3, 2), 16), parseInt(hex.substr(5, 2), 16)];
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
        card.maximizedWindow = component.createObject(null, {cardSource: Qt.resolvedUrl("SceneCard.qml"), chart: card.chart, chartTitle: card.title});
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

    onChartChanged: scene.requestPaint()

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
                source: "draw-cuboid"
                fallback: "office-chart-area"
                color: Kirigami.Theme.highlightColor
            }
            Kirigami.Heading {
                Layout.fillWidth: true
                level: 4
                text: card.title
                elide: Text.ElideRight
            }
            QQC2.ToolButton {
                icon.name: "view-restore"
                text: "Vista inicial"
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

        // Legenda: um quadrado por objeto, na cor dele
        Flow {
            Layout.fillWidth: true
            visible: (card.chart.objects ?? []).length > 1
            spacing: Kirigami.Units.largeSpacing

            Repeater {
                model: card.chart.objects ?? []

                RowLayout {
                    required property string modelData
                    required property int index
                    spacing: Kirigami.Units.smallSpacing

                    Rectangle {
                        implicitWidth: Kirigami.Units.gridUnit * 0.6
                        implicitHeight: implicitWidth
                        radius: 2
                        color: card.colors[parent.index % card.colors.length]
                    }
                    QQC2.Label {
                        text: parent.modelData
                        font: Kirigami.Theme.smallFont
                    }
                }
            }
        }

        Canvas {
            id: scene

            Layout.fillWidth: true
            Layout.preferredHeight: card.expanded ? -1 : Kirigami.Units.gridUnit * 17
            Layout.fillHeight: card.expanded
            renderStrategy: Canvas.Cooperative
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()

            // Itens desenhados na última pintura, do fundo para a frente, para achar o que está sob o mouse
            property var drawn: []

            function unit(p: var): var {
                const b = card.bounds;
                const out = [0, 0, 0];
                for (let k = 0; k < 3; ++k) {
                    let v = p[k];
                    if (k === 2 && !b.equal && b.zScale)
                        v = Math.min(b.zScale[1], Math.max(b.zScale[0], v));
                    out[k] = ((v - b.low[k]) / b.spans[k] * 2 - 1) * b.half[k];
                }
                return out;
            }

            function project(x: real, y: real, z: real): var {
                const ca = Math.cos(card.azimuth), sa = Math.sin(card.azimuth);
                const ce = Math.cos(card.elevation), se = Math.sin(card.elevation);
                const rx = x * ca - y * sa, ry = x * sa + y * ca;
                // Tamanho pela caixa: uma fila de formas usa a largura, um cubo a altura
                const h = card.bounds.half, flat = Math.hypot(h[0], h[1]);
                const size = (card.chart.top ? Math.min(width, height) * 0.42 / Math.max(h[0], h[1])
                                             : Math.min(width * 0.44 / flat, height * 0.44 / (h[2] * 0.9 + flat * 0.45))) * card.zoom;
                return [width / 2 + rx * size, height / 2 - (z * ce - ry * se) * size, ry * ce + z * se];
            }

            onPaint: {
                const ctx = getContext("2d");
                ctx.reset();
                const b = card.bounds, h = b.half;
                const text = Kirigami.Theme.disabledTextColor;
                ctx.font = Math.round(Kirigami.Theme.smallFont.pixelSize > 0 ? Kirigami.Theme.smallFont.pixelSize
                                                                              : Kirigami.Theme.smallFont.pointSize * 1.33) + "px sans-serif";

                // Caixa: arestas escondidas tracejadas, atrás de tudo
                const corners = [];
                for (const sx of [-1, 1])
                    for (const sy of [-1, 1])
                        for (const sz of [-1, 1])
                            corners.push([sx * h[0], sy * h[1], sz * h[2]]);
                const projected = corners.map(c => project(c[0], c[1], c[2]));
                let far = 0, near = 0;
                for (let k = 1; k < 8; ++k) {
                    if (projected[k][2] < projected[far][2]) far = k;
                    if (projected[k][2] > projected[near][2]) near = k;
                }
                const edges = [];
                for (let a = 0; a < 8; ++a)
                    for (let c = a + 1; c < 8; ++c) {
                        let diff = 0;
                        for (let k = 0; k < 3; ++k)
                            if (corners[a][k] !== corners[c][k]) ++diff;
                        if (diff === 1)
                            edges.push([a, c]);
                    }
                ctx.lineWidth = 1;
                ctx.strokeStyle = Qt.rgba(text.r, text.g, text.b, 0.35);
                ctx.setLineDash([3, 3]);
                ctx.beginPath();
                for (const e of edges)
                    if (e[0] === far || e[1] === far) {
                        ctx.moveTo(projected[e[0]][0], projected[e[0]][1]);
                        ctx.lineTo(projected[e[1]][0], projected[e[1]][1]);
                    }
                ctx.stroke();
                ctx.setLineDash([]);

                // Faces, trechos de curva e pontos, ordenados pela profundidade (algoritmo do pintor)
                const items = [];
                const light = [0.35, -0.45, 0.82];
                const zl = b.zScale ? b.zScale[0] : 0, zs = b.zScale ? (b.zScale[1] - b.zScale[0]) || 1 : 1;
                for (const s of card.surfaces) {
                    const grid = card.turning ? s.coarse : s.fine;
                    const base = card.hexRgb(card.colors[s.group % card.colors.length]);
                    for (let j = 0; j + 1 < grid.length; ++j)
                        for (let i = 0; i + 1 < grid[j].length; ++i) {
                            const quad = [grid[j][i], grid[j][i + 1], grid[j + 1][i + 1], grid[j + 1][i]];
                            if (quad.some(p => !p))
                                continue;
                            const u = quad.map(unit);
                            const sc = u.map(p => project(p[0], p[1], p[2]));
                            const a = [0, 1, 2].map(k => u[2][k] - u[0][k]), c = [0, 1, 2].map(k => u[3][k] - u[1][k]);
                            const n = [a[1] * c[2] - a[2] * c[1], a[2] * c[0] - a[0] * c[2], a[0] * c[1] - a[1] * c[0]];
                            const norm = Math.hypot(n[0], n[1], n[2]);
                            if (norm < 1e-12)
                                continue; // face degenerada (polo da esfera)
                            const shade = Math.abs(n[0] * light[0] + n[1] * light[1] + n[2] * light[2]) / norm * 0.6 + 0.4;
                            const mean = [0, 1, 2].map(k => (quad[0][k] + quad[1][k] + quad[2][k] + quad[3][k]) / 4);
                            const rgb = s.byHeight ? card.ramp((mean[2] - zl) / zs) : base;
                            items.push({depth: (sc[0][2] + sc[1][2] + sc[2][2] + sc[3][2]) / 4, kind: 0, screen: sc, value: mean,
                                        color: "rgb(" + Math.round(rgb[0] * shade) + "," + Math.round(rgb[1] * shade) + ","
                                               + Math.round(rgb[2] * shade) + ")"});
                        }
                }
                for (const c of card.curves) {
                    const color = card.colors[c.group % card.colors.length];
                    const sc = c.points.map(p => p ? (q => project(q[0], q[1], q[2]))(unit(p)) : null);
                    const step = card.turning ? 3 : 1;
                    for (let k = 0; k + step < sc.length; k += step)
                        if (sc[k] && sc[k + step])
                            items.push({depth: (sc[k][2] + sc[k + step][2]) / 2 + 1e-4, kind: 1, screen: [sc[k], sc[k + step]],
                                        color: color, value: c.points[k], param: c.params[k]});
                }
                const dotColor = card.colors[(card.chart.objects ?? []).length % card.colors.length];
                for (const p of card.dots) {
                    const q = unit(p), sc = project(q[0], q[1], q[2]);
                    items.push({depth: sc[2] + 2e-4, kind: 2, screen: sc, color: dotColor, value: p});
                }
                items.sort((a, c) => a.depth - c.depth);

                const edge = "rgba(0,0,0,0.15)";
                ctx.lineJoin = "round";
                ctx.lineCap = "round";
                for (const it of items) {
                    if (it.kind === 0) {
                        ctx.beginPath();
                        ctx.moveTo(it.screen[0][0], it.screen[0][1]);
                        for (let k = 1; k < 4; ++k)
                            ctx.lineTo(it.screen[k][0], it.screen[k][1]);
                        ctx.closePath();
                        ctx.fillStyle = it.color;
                        ctx.fill();
                        ctx.lineWidth = 0.6;
                        ctx.strokeStyle = card.turning ? it.color : edge;
                        ctx.stroke();
                    } else if (it.kind === 1) {
                        ctx.beginPath();
                        ctx.lineWidth = 2.5;
                        ctx.strokeStyle = it.color;
                        ctx.moveTo(it.screen[0][0], it.screen[0][1]);
                        ctx.lineTo(it.screen[1][0], it.screen[1][1]);
                        ctx.stroke();
                    } else {
                        ctx.beginPath();
                        ctx.arc(it.screen[0], it.screen[1], 4.5, 0, Math.PI * 2);
                        ctx.fillStyle = it.color;
                        ctx.fill();
                        ctx.lineWidth = 1;
                        ctx.strokeStyle = Kirigami.Theme.backgroundColor;
                        ctx.stroke();
                    }
                }
                drawn = items;

                // Arestas da frente e rótulos dos eixos
                ctx.strokeStyle = Qt.rgba(text.r, text.g, text.b, 0.8);
                ctx.lineWidth = 1;
                ctx.beginPath();
                for (const e of edges)
                    if (e[0] !== far && e[1] !== far && e[0] !== near && e[1] !== near) {
                        ctx.moveTo(projected[e[0]][0], projected[e[0]][1]);
                        ctx.lineTo(projected[e[1]][0], projected[e[1]][1]);
                    }
                ctx.stroke();
                ctx.fillStyle = text;
                const label = (p, s) => {
                    // Afastado do meio da caixa, para não cair em cima do desenho
                    const q = project(p[0], p[1], p[2]);
                    const dx = q[0] - width / 2, dy = q[1] - height / 2, n = Math.hypot(dx, dy) || 1;
                    const w = ctx.measureText(s).width;
                    ctx.fillText(s, q[0] + dx / n * 14 - w / 2, q[1] + dy / n * 14 + 4);
                };
                const yEdge = project(0, -h[1], -h[2])[2] > project(0, h[1], -h[2])[2] ? -h[1] : h[1];
                const xEdge = project(-h[0], 0, -h[2])[2] > project(h[0], 0, -h[2])[2] ? -h[0] : h[0];
                const zLow = b.low[2], zHigh = b.high[2];
                if (!card.chart.top) {
                    label([-0.8 * h[0], yEdge, -h[2]], card.format(b.low[0]));
                    label([0.8 * h[0], yEdge, -h[2]], card.format(b.high[0]));
                    label([0, yEdge * 1.25, -h[2]], "x");
                    label([xEdge, -0.8 * h[1], -h[2]], card.format(b.low[1]));
                    label([xEdge, 0.8 * h[1], -h[2]], card.format(b.high[1]));
                    label([xEdge * 1.25, 0, -h[2]], "y");
                    let corner = [-h[0], -h[1]];
                    for (const cx of [-h[0], h[0]])
                        for (const cy of [-h[1], h[1]])
                            if (project(cx, cy, 0)[0] < project(corner[0], corner[1], 0)[0])
                                corner = [cx, cy];
                    label([corner[0], corner[1], h[2]], card.format(zHigh));
                    label([corner[0], corner[1], -h[2]], card.format(zLow));
                    label([corner[0] * 1.15, corner[1] * 1.15, 0], "z");
                } else {
                    label([-0.8 * h[0], -h[1] * 1.04, 0], card.format(b.low[0]));
                    label([0.8 * h[0], -h[1] * 1.04, 0], card.format(b.high[0]));
                    label([0, -h[1] * 1.04, 0], "x");
                    label([-h[0] * 1.04, -0.8 * h[1], 0], card.format(b.low[1]));
                    label([-h[0] * 1.04, 0.8 * h[1], 0], card.format(b.high[1]));
                    label([-h[0] * 1.04, 0, 0], "y");
                }

                // Escala de cores quando alguma superfície é colorida pela altura
                if (b.zScale) {
                    const top = 14, bottom = height - 30, left = width - 16;
                    for (let k = 0; k < 40; ++k) {
                        const rgb = card.ramp(k / 39);
                        ctx.fillStyle = "rgb(" + Math.round(rgb[0]) + "," + Math.round(rgb[1]) + "," + Math.round(rgb[2]) + ")";
                        ctx.fillRect(left, bottom - (k + 1) * (bottom - top) / 40, 8, (bottom - top) / 40 + 1);
                    }
                    ctx.fillStyle = text;
                    const hi = card.format(b.zScale[1]), lo = card.format(b.zScale[0]);
                    ctx.fillText(hi, left - 4 - ctx.measureText(hi).width, top + 8);
                    ctx.fillText(lo, left - 4 - ctx.measureText(lo).width, bottom);
                }

                // A face sob o mouse ganha contorno
                if (card.hover && card.hover.face) {
                    const f = card.hover.face;
                    ctx.beginPath();
                    ctx.moveTo(f[0][0], f[0][1]);
                    for (let k = 1; k < 4; ++k)
                        ctx.lineTo(f[k][0], f[k][1]);
                    ctx.closePath();
                    ctx.lineWidth = 1.5;
                    ctx.strokeStyle = Kirigami.Theme.textColor;
                    ctx.stroke();
                }
            }

            function inside(point: var, poly: var): bool {
                let hit = false;
                for (let i = 0, j = poly.length - 1; i < poly.length; j = i++)
                    if ((poly[i][1] > point[1]) !== (poly[j][1] > point[1])
                            && point[0] < (poly[j][0] - poly[i][0]) * (point[1] - poly[i][1]) / (poly[j][1] - poly[i][1]) + poly[i][0])
                        hit = !hit;
                return hit;
            }

            function pick(x: real, y: real): var {
                for (let k = drawn.length - 1; k >= 0; --k) {
                    const it = drawn[k];
                    let hit = false;
                    if (it.kind === 0)
                        hit = inside([x, y], it.screen);
                    else if (it.kind === 1)
                        hit = Math.hypot(it.screen[0][0] - x, it.screen[0][1] - y) < 7;
                    else
                        hit = Math.hypot(it.screen[0] - x, it.screen[1] - y) < 7;
                    if (hit) {
                        const v = it.value;
                        const lines = (it.kind === 1 ? ["t = " + card.format(it.param)] : [])
                            .concat(["x = " + card.format(v[0]), "y = " + card.format(v[1]), "z = " + card.format(v[2])]);
                        return {x: x, y: y, text: lines.join("\n"), face: it.kind === 0 ? it.screen : null};
                    }
                }
                return null;
            }

            MouseArea {
                id: mouse

                property point press
                property real startAzimuth
                property real startElevation

                anchors.fill: parent
                hoverEnabled: true
                cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                onPressed: event => {
                    press = Qt.point(event.x, event.y);
                    startAzimuth = card.azimuth;
                    startElevation = card.elevation;
                    card.hover = null;
                }
                onPositionChanged: event => {
                    if (pressed) {
                        card.turning = true;
                        card.azimuth = startAzimuth + (event.x - press.x) * 0.01;
                        card.elevation = Math.max(-1.55, Math.min(1.55, startElevation + (event.y - press.y) * 0.01));
                    } else {
                        card.hover = scene.pick(event.x, event.y);
                    }
                    scene.requestPaint();
                }
                onReleased: {
                    card.turning = false;
                    scene.requestPaint();
                }
                onExited: {
                    card.hover = null;
                    scene.requestPaint();
                }
                onDoubleClicked: card.resetView()
                onWheel: wheel => {
                    card.zoom = Math.max(0.3, Math.min(5, card.zoom * (wheel.angleDelta.y > 0 ? 1.15 : 1 / 1.15)));
                    scene.requestPaint();
                }
            }

            Rectangle {
                visible: card.hover !== null
                x: Math.min((card.hover?.x ?? 0) + 14, scene.width - width - 4)
                y: Math.max(4, (card.hover?.y ?? 0) - height - 8)
                width: tip.implicitWidth + Kirigami.Units.smallSpacing * 2
                height: tip.implicitHeight + Kirigami.Units.smallSpacing * 2
                radius: Kirigami.Units.cornerRadius
                color: Kirigami.Theme.backgroundColor
                border.color: Kirigami.Theme.disabledTextColor

                QQC2.Label {
                    id: tip
                    anchors.centerIn: parent
                    text: card.hover?.text ?? ""
                    font: Kirigami.Theme.smallFont
                }
            }
        }

        QQC2.Label {
            Layout.fillWidth: true
            text: "Arraste para girar, use a roda para aproximar e aponte para ler as coordenadas."
            font: Kirigami.Theme.smallFont
            color: Kirigami.Theme.disabledTextColor
            wrapMode: Text.Wrap
        }
    }
}
