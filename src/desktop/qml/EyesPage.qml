// Kepler Eyes: a webcam reconhece objetos ao vivo, em tons de cinza.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var eyes: backend.eyes
    readonly property var frame: backend.eyesFrame
    readonly property var stats: eyes.stats ?? {}
    property bool preview: false

    function ask(text: string): void {
        backend.send(text);
        applicationWindow().openPage("chat");
    }

    title: "Kepler Eyes"

    // A prévia só existe enquanto esta página está aberta
    onPreviewChanged: backend.setEyesPreview(preview && eyes.on)
    Component.onDestruction: if (preview) backend.setEyesPreview(false)

    Connections {
        target: backend
        function onEyesChanged(): void {
            if (!backend.eyes.on)
                page.preview = false;
        }
    }

    // Com a página aberta, os olhos não desligam sozinhos por falta de uso
    Timer {
        interval: 60000
        repeat: true
        running: page.eyes.on && page.visible
        onTriggered: backend.pingEyes()
    }

    FormCard.FormCard {
        Layout.topMargin: Kirigami.Units.largeSpacing

        FormCard.FormSwitchDelegate {
            text: "Olhos ligados"
            description: {
                if (page.eyes.error)
                    return page.eyes.error;
                if (page.eyes.paused)
                    return `Pausados: ${page.eyes.paused}. A câmera foi solta e volta sozinha`;
                if (!page.eyes.on)
                    return "A câmera fica desligada. Também dá para dizer “ligue os olhos” ou usar /eyes on";
                if (!page.eyes.ready)
                    return "Abrindo a câmera…";
                if (page.stats.cpu_percent === undefined)
                    return "Câmera ligada";
                return `${String(page.stats.cpu_percent).replace(".", ",")}% de um núcleo · ${page.stats.memory_mb} MB · `
                    + `${String(page.stats.analyses_per_second).replace(".", ",")} análises por segundo`;
            }
            checked: page.eyes.on ?? false
            onToggled: backend.setEyes(checked)
        }
    }

    FormCard.FormHeader {
        title: "Agora estou vendo"
        visible: page.eyes.on ?? false
    }
    FormCard.FormCard {
        visible: page.eyes.on ?? false

        FormCard.AbstractFormDelegate {
            background: null
            contentItem: Flow {
                spacing: Kirigami.Units.smallSpacing

                QQC2.Label {
                    visible: (page.eyes.objects ?? []).length === 0
                    text: page.eyes.ready ? "Nenhum objeto reconhecido. Conheço 80 tipos, como pessoas, celulares, copos, livros e teclados." : "…"
                    wrapMode: Text.Wrap
                    width: parent.width
                    color: Kirigami.Theme.disabledTextColor
                }
                Repeater {
                    model: page.eyes.objects ?? []

                    Kirigami.Chip {
                        required property var modelData

                        text: modelData.count > 1 ? `${modelData.name} × ${modelData.count}` : modelData.name
                        closable: false
                        checkable: false
                    }
                }
            }
        }
        FormCard.FormSwitchDelegate {
            text: "Mostrar a imagem"
            description: "Em tons de cinza, com o que foi reconhecido. A imagem fica só na memória e some ao fechar"
            checked: page.preview
            onToggled: page.preview = checked
        }
        FormCard.AbstractFormDelegate {
            visible: page.preview
            background: null
            contentItem: Item {
                implicitHeight: shot.paintedHeight > 0 ? shot.paintedHeight : Kirigami.Units.gridUnit * 10

                Image {
                    id: shot

                    anchors { left: parent.left; right: parent.right; top: parent.top }
                    fillMode: Image.PreserveAspectFit
                    cache: false
                    asynchronous: false
                    // O número muda a cada quadro e força a leitura do arquivo novo
                    source: page.frame.path ? `file://${page.frame.path}?${page.frame.seq}` : ""
                }
                Pulse {
                    anchors.centerIn: parent
                    implicitWidth: Kirigami.Units.iconSizes.huge
                    visible: page.preview && !page.frame.path
                }
                Item {
                    // Área real da imagem dentro do espaço, para as caixas caírem no lugar certo
                    x: (shot.width - shot.paintedWidth) / 2
                    width: shot.paintedWidth
                    height: shot.paintedHeight

                    Repeater {
                        model: page.frame.boxes ?? []

                        Rectangle {
                            required property var modelData

                            x: modelData.box[0] * parent.width
                            y: modelData.box[1] * parent.height
                            width: modelData.box[2] * parent.width
                            height: modelData.box[3] * parent.height
                            color: "transparent"
                            border.width: 2
                            border.color: Kirigami.Theme.highlightColor
                            radius: 2

                            QQC2.Label {
                                x: 2
                                y: 2
                                padding: 2
                                text: `${parent.modelData.name} ${Math.round(parent.modelData.score * 100)}%`
                                font: Kirigami.Theme.smallFont
                                color: Kirigami.Theme.highlightedTextColor
                                background: Rectangle {
                                    color: Kirigami.Theme.highlightColor
                                    radius: 2
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    FormCard.FormHeader {
        title: "Sob demanda"
        visible: page.eyes.on ?? false
    }
    FormCard.FormCard {
        visible: page.eyes.on ?? false

        FormCard.FormButtonDelegate {
            icon.name: "view-preview"
            text: "Descrever a cena"
            description: "Usa o modelo visual (moondream): a primeira leva uns 40 segundos, as seguintes uns 12. Ele sai da memória 2 minutos depois"
            enabled: page.eyes.ready ?? false
            onClicked: page.ask("descreva o que você vê")
        }
        FormCard.FormButtonDelegate {
            icon.name: "format-text-code"
            text: "Ler um texto"
            description: "Mostre um papel bem iluminado à câmera"
            enabled: page.eyes.ready ?? false
            onClicked: page.ask("leia o que estou mostrando")
        }
    }

    FormCard.FormSectionText {
        text: "Tudo roda neste computador: nenhuma imagem é gravada em disco nem enviada para a internet. Os olhos reconhecem "
            + "que há uma pessoa, mas não quem ela é, e desligam sozinhos depois de 10 minutos sem uso. Com a tela bloqueada ou "
            + "quando o Howdy vai reconhecer seu rosto, eles soltam a câmera na hora e voltam depois."
    }
}
