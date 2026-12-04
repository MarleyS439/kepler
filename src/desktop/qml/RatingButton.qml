// Botão de dizer se uma resposta funcionou.
import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

QQC2.ToolButton {
    id: button

    property bool good: true

    text: good ? "Funcionou" : "Algo deu errado"
    display: QQC2.AbstractButton.IconOnly
    QQC2.ToolTip.visible: hovered
    QQC2.ToolTip.text: checked ? "Desfazer a avaliação" : text

    contentItem: Item {
        implicitWidth: Kirigami.Units.iconSizes.smallMedium
        implicitHeight: Kirigami.Units.iconSizes.smallMedium

        Kirigami.Icon {
            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.smallMedium
            height: width
            source: Qt.resolvedUrl(`../../../assets/icons/thumb-${button.good ? "up" : "down"}.svg`)
            isMask: true
            color: !button.checked ? Kirigami.Theme.textColor : button.good ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.negativeTextColor
        }
    }
}
