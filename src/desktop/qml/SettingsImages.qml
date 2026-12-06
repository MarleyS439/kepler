// Configurações › Gerar imagens: Pollinations sem conta, ou a Cloudflare com a conta gratuita da pessoa.
import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var details: backend.details
    property bool adding: false

    title: "Gerar imagens"

    FormCard.FormCard {
        Layout.topMargin: Kirigami.Units.largeSpacing

        FormCard.FormTextDelegate {
            text: page.details.images ? `Cloudflare (FLUX.1), conta ${page.details.images}` : "Pollinations, sem conta"
            icon.name: page.details.images ? "security-high" : "viewimage"
            description: page.details.images
                ? (page.details.images_quota || "Melhor qualidade, de graça até a cota do dia") + " O Pollinations fica de reserva."
                : "Funciona sem cadastro, mas uma imagem a cada 45 s, até 768×768 e com a marca dele"
        }
        FormCard.FormButtonDelegate {
            visible: !!page.details.images
            text: "Remover a conta da Cloudflare"
            icon.name: "edit-delete"
            onClicked: backend.command("/imagens sair")
        }
    }

    FormCard.FormHeader {
        visible: !page.details.images
        title: "Imagens melhores, de graça"
    }
    FormCard.FormCard {
        visible: !page.details.images

        FormCard.FormButtonDelegate {
            visible: !page.adding
            text: "Conectar uma conta da Cloudflare"
            description: "A conta gratuita dá imagens bem melhores, sem marca. O passo a passo está no README"
            icon.name: "list-add"
            onClicked: page.adding = true
        }
        FormCard.FormTextFieldDelegate {
            id: imageAccount

            visible: page.adding
            label: "ID da conta da Cloudflare"
            placeholderText: "32 letras e números"
        }
        FormCard.FormTextFieldDelegate {
            id: imageToken

            visible: page.adding
            label: "Token do Workers AI"
            echoMode: TextInput.Password
        }
        FormCard.FormButtonDelegate {
            visible: page.adding
            text: "Conferir e salvar"
            icon.name: "document-save"
            enabled: imageAccount.text.length > 0 && imageToken.text.length > 0
            onClicked: {
                backend.saveImageAccount(imageAccount.text, imageToken.text);
                imageToken.text = "";
                page.adding = false;
            }
        }
    }
}
