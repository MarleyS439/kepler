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

    // Tamanho mínimo declarado aqui para o botão não encolher até o ícone
    // ficar sobre o texto de métricas no rodapé da resposta.
    implicitWidth: glyph.width + Kirigami.Units.smallSpacing * 2
    implicitHeight: glyph.height + Kirigami.Units.smallSpacing

    contentItem: Item {
        implicitWidth: glyph.width
        implicitHeight: glyph.height

        Kirigami.Icon {
            id: glyph

            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.smallMedium
            height: width

            // Tenta primeiro um ícone do tema do sistema (portável); se não existir
            // cai para o SVG local. 'isMask' fica desligado porque os SVGs usam
            // stroke e ficam invisíveis como máscara — a cor é aplicada diretamente.
            source: button.good ? "thumb-up" : "thumb-down"
            fallback: Qt.resolvedUrl(
                `../../../assets/icons/thumb-${button.good ? "up" : "down"}.svg`
            )

            color: !button.checked
                ? Kirigami.Theme.textColor
                : button.good ? Kirigami.Theme.positiveTextColor
                              : Kirigami.Theme.negativeTextColor
        }
    }
}
