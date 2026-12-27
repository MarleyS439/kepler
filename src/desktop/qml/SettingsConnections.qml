// Configurações › Internet e integrações: modo offline, KTasks e servidores MCP.
import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var details: backend.details
    property int prevConnected: 0

    onDetailsChanged: {
        if (qrDialog.opened && (page.details.remote_connected ?? 0) > page.prevConnected) {
            qrDialog.close()
        }
    }

    title: "Internet e integrações"

    FormCard.FormCard {
        Layout.topMargin: Kirigami.Units.largeSpacing

        FormCard.FormSwitchDelegate {
            text: "Trabalhar sem internet"
            description: "Bloqueia pesquisa, mapas, clima, Nextcloud e Gemini"
            checked: backend.state.offline
            onToggled: backend.command(checked ? "/offline" : "/online")
        }
    }

    FormCard.FormHeader {
        title: "Integrações"
    }
    FormCard.FormCard {
        FormCard.FormSwitchDelegate {
            text: "KTasks: tarefas, rotina e agenda"
            description: page.details.ktasks_found === false
                ? "O KTasks não foi encontrado neste computador"
                : "Responde “como está meu dia?” e cria tarefas no KTasks. O diário fica de fora"
            enabled: page.details.ktasks_found !== false || checked
            checked: page.details.ktasks ?? false
            onToggled: backend.command(`/ktasks ${checked ? "on" : "off"}`)
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: "Modo de integração (Kepler App Android)"
            description: (page.details.remote ?? false)
                ? `Ativo em ws://${page.details.remote_host ?? "127.0.0.1"}:${page.details.remote_port ?? 8765}/ws · ${page.details.remote_connected ?? 0} conectado(s), ${page.details.remote_devices ?? 0} pareado(s)`
                : "Conecta o aplicativo Android do Kepler via QR Code ou PIN"
            checked: page.details.remote ?? false
            onToggled: backend.command(`/remote ${checked ? "on" : "off"}`)
        }
        FormCard.FormDelegateSeparator {
            visible: page.details.remote ?? false
        }
        FormCard.FormSwitchDelegate {
            visible: page.details.remote ?? false
            text: "Usar Tailscale"
            description: (page.details.remote_use_tailscale ?? true)
                ? ((page.details.remote_tailscale_ip ?? "") !== ""
                    ? `Ligado · usando IP Tailscale ${page.details.remote_tailscale_ip}`
                    : "Ligado, mas Tailscale não foi detectado neste PC (caindo para rede local)")
                : "Desligado · modo apenas local (Wi-Fi/LAN sem Tailscale)"
            checked: page.details.remote_use_tailscale ?? true
            onToggled: backend.command(`/remote tailscale ${checked ? "on" : "off"}`)
        }
        FormCard.FormButtonDelegate {
            visible: page.details.remote ?? false
            text: (page.details.remote_devices ?? 0) > 0
                ? "Parear celular (QR Code e PIN)"
                : "Parear celular (gerar QR Code e PIN)"
            icon.name: "view-barcode-qr"
            description: (page.details.remote_devices ?? 0) > 0
                ? "Celular já pareado reconecta sozinho pelo token salvo; abra o QR só para parear outro ou reparear"
                : "Abre o QR Code e o PIN de 6 dígitos em uma janela compacta"
            onClicked: {
                page.prevConnected = page.details.remote_connected ?? 0
                backend.command("/remote pair")
                qrDialog.open()
            }
        }
    }

    Kirigami.Dialog {
        id: qrDialog
        title: "Parear celular Android"
        standardButtons: Kirigami.Dialog.Close
        preferredWidth: 300
        padding: Kirigami.Units.largeSpacing

        ColumnLayout {
            spacing: Kirigami.Units.smallSpacing

            Rectangle {
                Layout.alignment: Qt.AlignHCenter
                width: 196
                height: 196
                radius: 10
                color: "#ffffff"

                Image {
                    anchors.fill: parent
                    anchors.margins: 8
                    source: (page.details.remote_qr_path ?? "") !== ""
                        ? `file://${page.details.remote_qr_path}?t=${page.details.remote_qr_stamp ?? 0}`
                        : ""
                    fillMode: Image.PreserveAspectFit
                    cache: false
                    smooth: false
                }
            }

            Text {
                Layout.alignment: Qt.AlignHCenter
                text: `PIN: ${page.details.remote_qr_pin ?? ""}`
                color: Kirigami.Theme.textColor
                font.bold: true
                font.pixelSize: 17
            }

            Text {
                Layout.alignment: Qt.AlignHCenter
                text: page.details.remote_qr_url ?? ""
                color: Kirigami.Theme.disabledTextColor
                font.pixelSize: 11
                wrapMode: Text.WrapAnywhere
                horizontalAlignment: Text.AlignHCenter
                Layout.fillWidth: true
            }

            Text {
                Layout.alignment: Qt.AlignHCenter
                text: "Kepler Android › Conectar ao PC › Escanear QR"
                color: Kirigami.Theme.disabledTextColor
                font.pixelSize: 10
                horizontalAlignment: Text.AlignHCenter
                Layout.fillWidth: true
            }
        }

        customFooterActions: [
            Kirigami.Action {
                text: "Novo QR"
                icon.name: "view-refresh"
                onTriggered: backend.command("/remote pair")
            }
        ]
    }

    FormCard.FormHeader {
        title: "Servidores MCP"
    }
    FormCard.FormCard {
        FormCard.FormTextDelegate {
            visible: (page.details.mcp ?? []).length === 0
            text: page.details.mcp_error ? "O mcp.json tem um erro" : "Nenhum servidor configurado"
            description: page.details.mcp_error || "Ferramentas de outros programas (arquivos, GitHub, bancos de dados…) viram habilidades. Mesmo formato do Claude Desktop"
        }
        Repeater {
            model: page.details.mcp ?? []

            delegate: FormCard.FormTextDelegate {
                required property var modelData

                text: modelData.name
                description: modelData.ok ? `${modelData.tools} ferramentas` : (modelData.error || "Conectando…")
                icon.name: modelData.ok ? "network-connect" : "network-disconnect"
            }
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Editar mcp.json"
            icon.name: "document-edit"
            onClicked: backend.command("/mcp edit")
        }
        FormCard.FormButtonDelegate {
            text: "Reconectar"
            icon.name: "view-refresh"
            onClicked: backend.command("/mcp reload")
        }
    }
}
