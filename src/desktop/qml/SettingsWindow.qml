// Configurações › Janela e bandeja.
import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    title: "Janela e bandeja"

    Component.onCompleted: backend.loadDetails()

    FormCard.FormCard {
        Layout.topMargin: Kirigami.Units.largeSpacing

        FormCard.FormSwitchDelegate {
            text: "Continuar na bandeja ao fechar a janela"
            description: "Para encerrar de vez, use Sair no ícone da bandeja"
            checked: backend.keepInTray
            onToggled: backend.keepInTray = checked
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: "Iniciar com o computador"
            description: "Só na bandeja. O modelo de IA só vai para a memória quando você usar"
            checked: backend.autostart
            onToggled: backend.autostart = checked
        }
    }

    FormCard.FormHeader {
        title: "Conversa"
    }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: "Prévia do site ao passar o mouse sobre um link"
            description: "Mostra título e descrição do site. Cada prévia faz uma busca na web, com a mesma verificação de destino das demais"
            checked: backend.details.link_preview ?? false
            onToggled: backend.command(`/preview ${checked ? "on" : "off"}`)
        }
    }
}
