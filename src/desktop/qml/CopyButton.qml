// Botão de copiar que confirma no próprio lugar: o ícone vira um "ok" por um instante, sem aviso na tela.
import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

QQC2.ToolButton {
    id: button

    property string payload
    property string label: "Copiar"
    property bool done: false

    icon.name: done ? "checkmark" : "edit-copy"
    icon.color: done ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.textColor
    text: done ? "Copiado" : label
    QQC2.ToolTip.visible: hovered
    QQC2.ToolTip.text: text
    onClicked: {
        backend.copy(payload);
        done = true;
        reset.restart();
    }

    Timer {
        id: reset

        interval: 1500
        onTriggered: button.done = false
    }
}
