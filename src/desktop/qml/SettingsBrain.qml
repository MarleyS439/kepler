// Configurações › Quem responde: o modelo local ou um serviço na nuvem com a chave da pessoa, guardada no KWallet.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var details: backend.details
    readonly property var brains: details.brains ?? []

    title: "Quem responde"

    FormCard.FormCard {
        Layout.topMargin: Kirigami.Units.largeSpacing

        FormCard.FormComboBoxDelegate {
            readonly property var items: [{ name: "local", text: "Modelo local (no computador, privado)" }].concat(
                page.brains.filter(item => item.configured).map(item => ({
                    name: item.name, text: `${item.label}: ${item.model} (${item.free ? "cota gratuita" : "pago"})` })))
            text: "Quem responde"
            description: page.details.brain && page.details.brain !== "local"
                ? "As conversas vão para o serviço escolhido. O modelo local fica de reserva e volta no modo offline"
                : "Para usar o Gemini, o Claude, o GPT ou o Groq, adicione a sua chave abaixo"
            model: items
            textRole: "text"
            valueRole: "name"
            currentIndex: Math.max(0, items.findIndex(item => item.name === (page.details.brain ?? "local")))
            onActivated: index => backend.command(`/brain ${items[index].name}`)
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormComboBoxDelegate {
            readonly property var engines: [
                { name: "kepler", text: "Kepler padrão (Python · leve e direto)" },
                { name: "antigravity", text: "Antigravity SDK (otimizado · worker persistente)" }
            ]
            text: "Motor do assistente"
            description: "Alterne entre o motor padrão em Python e o Antigravity SDK. No modo Kepler Code (terminal), o Antigravity SDK é sempre usado com proteção contra sudo e comandos destrutivos."
            enabled: page.details.antigravity_available !== false
            model: engines
            textRole: "text"
            valueRole: "name"
            currentIndex: Math.max(0, engines.findIndex(item => item.name === (page.details.engine ?? "kepler")))
            onActivated: index => backend.setEngine(engines[index].name)
        }
        FormCard.FormTextDelegate {
            readonly property var failing: page.brains.find(item => item.name === page.details.brain && item.paused)

            visible: !!failing
            text: failing ? `O ${failing.label} falhou: o modelo local está respondendo` : ""
            description: failing ? `${failing.paused}. Ele volta a ser tentado em alguns minutos` : ""
            icon.name: "dialog-warning"
        }
        FormCard.FormTextDelegate {
            visible: page.details.wallet === false
            text: "O KWallet não está disponível"
            description: "Sem ele, as chaves não podem ser guardadas. Ative a carteira em Configurações do sistema → KWallet"
            icon.name: "dialog-warning"
        }
    }

    // Um cartão por serviço. Sem chave, só uma linha: o campo aparece quando a pessoa pede para adicionar
    Repeater {
        model: page.brains

        ColumnLayout {
            id: brainEntry

            required property var modelData
            readonly property var attempt: backend.brainKeys[modelData.name] ?? ({})
            readonly property bool pending: attempt.pending === true
            property bool adding: false

            Layout.fillWidth: true
            spacing: 0

            FormCard.FormHeader {
                title: `${modelData.label} (${modelData.company})`
            }
            FormCard.FormCard {
                // Com chave: de onde ela vem, o modelo e como remover
                FormCard.FormTextDelegate {
                    visible: modelData.configured
                    text: modelData.source === "env" ? `Chave lida da variável ${modelData.env}` : "Chave guardada no KWallet"
                    description: modelData.source === "env"
                        ? `Termina em ${modelData.hint}. Para trocar, mude a variável de ambiente`
                        : `Termina em ${modelData.hint} · pasta “Kepler” da carteira`
                    icon.name: "security-high"
                }
                FormCard.FormComboBoxDelegate {
                    readonly property var choices: modelData.models.length > 0 ? modelData.models : [modelData.model]

                    visible: modelData.configured
                    text: "Modelo"
                    description: modelData.models_loading
                        ? "Lendo os modelos da sua conta…"
                        : modelData.models.length > 0
                            ? (modelData.free ? "Modelos maiores gastam a cota mais rápido" : "Modelos maiores custam mais por mensagem")
                            : "Não consegui ler os modelos da conta; fica o atual"
                    enabled: modelData.models.length > 1
                    model: choices
                    currentIndex: Math.max(0, choices.indexOf(modelData.model))
                    onActivated: index => {
                        if (choices[index] !== modelData.model)
                            backend.setBrainModel(modelData.name, choices[index]);
                    }
                }
                FormCard.FormButtonDelegate {
                    visible: modelData.configured && modelData.source !== "env"
                    text: "Remover a chave"
                    description: "Apaga do KWallet; se ele estiver respondendo, volta o modelo local"
                    icon.name: "edit-delete"
                    onClicked: backend.forgetBrainKey(modelData.name)
                }

                // Sem chave
                FormCard.FormButtonDelegate {
                    visible: !modelData.configured && !brainEntry.adding && !brainEntry.pending
                    text: "Adicionar uma chave"
                    description: modelData.free ? "Tem cota gratuita" : "Pago: cada mensagem é cobrada na sua conta"
                    icon.name: "list-add"
                    onClicked: {
                        brainEntry.adding = true;
                        brainKey.forceActiveFocus();
                    }
                }
                FormCard.FormTextFieldDelegate {
                    id: brainKey

                    visible: !modelData.configured && brainEntry.adding && !brainEntry.pending
                    label: "Chave"
                    placeholderText: modelData.free ? "Tem cota gratuita" : "Pago: cada mensagem é cobrada na sua conta"
                    echoMode: TextInput.Password
                    onAccepted: if (text.length > 0) { backend.saveBrainKey(modelData.name, text); text = ""; brainEntry.adding = false; }
                }
                FormCard.FormButtonDelegate {
                    visible: !modelData.configured && brainEntry.adding && !brainEntry.pending
                    text: "Conferir e guardar no KWallet"
                    description: `Crie a chave em ${modelData.keys_url}`
                    icon.name: "document-save"
                    enabled: brainKey.text.length > 0 && page.details.wallet !== false
                    onClicked: {
                        backend.saveBrainKey(modelData.name, brainKey.text);
                        brainKey.text = "";
                        brainEntry.adding = false;
                    }
                }
                FormCard.AbstractFormDelegate {
                    visible: !modelData.configured && brainEntry.pending
                    background: null
                    contentItem: RowLayout {
                        spacing: Kirigami.Units.largeSpacing

                        Pulse {
                            implicitWidth: Kirigami.Units.iconSizes.medium
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0

                            QQC2.Label {
                                Layout.fillWidth: true
                                text: "Conferindo a chave e gravando no KWallet…"
                                wrapMode: Text.Wrap
                            }
                            QQC2.Label {
                                Layout.fillWidth: true
                                text: "Se a carteira estiver fechada, o KDE pede a senha dela"
                                font: Kirigami.Theme.smallFont
                                color: Kirigami.Theme.disabledTextColor
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                }
                Kirigami.InlineMessage {
                    Layout.fillWidth: true
                    Layout.margins: Kirigami.Units.smallSpacing
                    visible: !brainEntry.pending && !!brainEntry.attempt.text
                    type: brainEntry.attempt.ok ? Kirigami.MessageType.Positive : Kirigami.MessageType.Error
                    text: brainEntry.attempt.text ?? ""
                }
            }
        }
    }
}
