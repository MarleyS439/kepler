// Botão de dizer se uma resposta funcionou.
import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

QQC2.ToolButton {
    id: button

    property bool good: true
    property bool rated: false
    readonly property string label: good ? "Funcionou" : "Algo deu errado"
    readonly property color accent: good ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.negativeTextColor

    icon.name: good ? "thumb-up" : "thumb-down"
    icon.source: Qt.resolvedUrl(`../../../assets/icons/thumb-${good ? "up" : "down"}.svg`)
    icon.width: Kirigami.Units.iconSizes.smallMedium
    icon.height: Kirigami.Units.iconSizes.smallMedium
    icon.color: (typeof backend !== "undefined" && backend && backend.coloredRatingIcons)
        ? "transparent"
        : !checked
            ? Kirigami.Theme.textColor
            : accent
    display: QQC2.AbstractButton.IconOnly
    opacity: rated && !checked ? 0.38 : 1.0
    Accessible.name: label
    QQC2.ToolTip.visible: hovered
    QQC2.ToolTip.text: checked ? "Avaliado (clique para desfazer)" : label

    background: Rectangle {
        radius: Kirigami.Units.cornerRadius
        color: button.checked
            ? Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, button.accent, 0.22)
            : button.hovered
                ? Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, Kirigami.Theme.textColor, 0.1)
                : "transparent"
        border.width: button.checked ? 1 : 0
        border.color: Kirigami.ColorUtils.tintWithAlpha(Kirigami.Theme.backgroundColor, button.accent, 0.65)
    }
}
