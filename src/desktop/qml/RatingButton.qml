// Botão de dizer se uma resposta funcionou.
import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

QQC2.ToolButton {
    id: button

    property bool good: true
    readonly property string label: good ? "Funcionou" : "Algo deu errado"

    icon.name: good ? "thumb-up" : "thumb-down"
    icon.source: Qt.resolvedUrl(`../../../assets/icons/thumb-${good ? "up" : "down"}.svg`)
    icon.width: Kirigami.Units.iconSizes.smallMedium
    icon.height: Kirigami.Units.iconSizes.smallMedium
    icon.color: (typeof backend !== "undefined" && backend && backend.coloredRatingIcons)
        ? "transparent"
        : !checked
            ? Kirigami.Theme.textColor
            : good ? Kirigami.Theme.positiveTextColor
                   : Kirigami.Theme.negativeTextColor
    display: QQC2.AbstractButton.IconOnly
    Accessible.name: label
    QQC2.ToolTip.visible: hovered
    QQC2.ToolTip.text: checked ? "Desfazer a avaliação" : label
}
