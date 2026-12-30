// Configurações › Modelo local: motor local (Ollama ou llamafile), escolha do modelo, desempenho e raciocínio.
import QtQuick
import QtQuick.Dialogs
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var details: backend.details
    readonly property string localBackend: details.local_backend ?? "ollama"
    readonly property bool isLlamafile: localBackend === "llamafile"
    readonly property var llamaStatus: details.llamafile_status ?? ({})
    readonly property var llamaFiles: details.llamafile_files ?? []

    title: "Modelo local"

    FileDialog {
        id: llamafilePicker
        title: "Escolher arquivo llamafile"
        nameFilters: [
            "Modelos llamafile (*.llamafile *.gguf)",
            "Todos os arquivos (*)"
        ]
        onAccepted: backend.setLlamafilePath(selectedFile.toString())
    }

    FormCard.FormHeader {
        title: "Motor local"
    }
    FormCard.FormCard {
        FormCard.FormComboBoxDelegate {
            readonly property var backends: [
                { name: "ollama", text: "Ollama (serviço do sistema)" },
                { name: "llamafile", text: "llamafile (arquivo .llamafile / servidor local)" }
            ]
            text: "Executar modelo local com"
            description: page.isLlamafile
                ? "Executa um arquivo .llamafile autocontido (ou .gguf com o binário llamafile) ou conecta a um servidor llamafile já aberto"
                : "Usa os modelos instalados no serviço Ollama do computador"
            model: backends
            textRole: "text"
            valueRole: "name"
            currentIndex: Math.max(0, backends.findIndex(item => item.name === page.localBackend))
            onActivated: index => backend.setLocalBackend(backends[index].name)
        }
    }

    FormCard.FormHeader {
        title: page.isLlamafile ? "llamafile" : "Modelo"
    }
    FormCard.FormCard {
        visible: !page.isLlamafile

        FormCard.FormComboBoxDelegate {
            readonly property var items: (page.details.models ?? []).map(item => ({ name: item.name, text: `${item.name} (${item.size})` }))
            text: "Modelo do Ollama"
            description: items.length > 0 ? "Modelos menores usam menos memória e CPU" : "O Ollama não está respondendo"
            enabled: items.length > 0
            model: items
            textRole: "text"
            valueRole: "name"
            currentIndex: items.findIndex(item => item.name === backend.state.model)
            onActivated: index => backend.command(`/model ${items[index].name}`)
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormSwitchDelegate {
            text: "Raciocinar antes de responder"
            description: page.details.thinking_supported
                ? "Acerta mais em problemas difíceis, mas cada resposta pode levar de dezenas de segundos a minutos"
                : "O modelo atual não oferece o modo de raciocínio; alguns modelos maiores têm esse recurso"
            checked: page.details.thinking ?? false
            onToggled: backend.command(`/thinking ${checked ? "on" : "off"}`)
        }
    }

    FormCard.FormCard {
        visible: page.isLlamafile

        FormCard.FormComboBoxDelegate {
            readonly property var items: [{ path: "", text: "Usar servidor externo na URL abaixo" }].concat(
                page.llamaFiles.map(item => ({ path: item.path, text: `${item.name} (${item.size})` }))
            )
            text: "Arquivo encontrado"
            description: page.llamaFiles.length > 0
                ? "Arquivos .llamafile detectados em ~/.voice_assistant/modelos, ~/.llamafile, ~/Modelos e ~/Downloads"
                : "Nenhum .llamafile encontrado automaticamente; escolha um arquivo abaixo ou use um servidor já aberto"
            model: items
            textRole: "text"
            valueRole: "path"
            currentIndex: Math.max(0, items.findIndex(item => item.path === (page.details.llamafile_path ?? "")))
            onActivated: index => backend.setLlamafilePath(items[index].path)
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: "Escolher arquivo .llamafile…"
            description: page.details.llamafile_path ? page.details.llamafile_path : "Nenhum arquivo selecionado"
            icon.name: "document-open"
            onClicked: llamafilePicker.open()
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextFieldDelegate {
            id: llamaUrlField
            label: "URL do servidor"
            text: page.details.llamafile_url ?? "http://127.0.0.1:8080"
            placeholderText: "http://127.0.0.1:8080"
            onEditingFinished: {
                const cleaned = text.trim();
                if (cleaned && cleaned !== (page.details.llamafile_url ?? ""))
                    backend.setLlamafileUrl(cleaned);
            }
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormTextDelegate {
            text: page.llamaStatus.running
                ? (page.llamaStatus.managed ? "Servidor ativo (gerenciado pelo Kepler)" : "Servidor externo detectado")
                : "Servidor parado"
            description: page.llamaStatus.error
                ? page.llamaStatus.error
                : `${page.llamaStatus.model ?? "llamafile"} · ${page.llamaStatus.url ?? "http://127.0.0.1:8080"}`
            icon.name: page.llamaStatus.running ? "emblem-checked" : "media-playback-stop"
        }
        FormCard.FormDelegateSeparator {}
        FormCard.FormButtonDelegate {
            text: page.llamaStatus.managed ? "Parar servidor llamafile" : "Iniciar servidor agora"
            description: page.llamaStatus.managed
                ? "Libera a memória RAM encerrando o processo gerenciado"
                : "Inicia o arquivo selecionado em segundo plano (ou testa a conexão na URL)"
            icon.name: page.llamaStatus.managed ? "media-playback-stop" : "media-playback-start"
            onClicked: backend.llamafileAction(page.llamaStatus.managed ? "stop" : "start")
        }
    }

    FormCard.FormHeader {
        title: "Desempenho"
    }
    FormCard.FormCard {
        FormCard.FormComboBoxDelegate {
            readonly property var items: (page.details.cpu_profiles ?? []).map(item => ({
                name: item.name, text: `${{ economico: "Econômico", equilibrado: "Equilibrado", maximo: "Máximo" }[item.name] ?? item.name}: ${item.text}` }))
            text: "Uso do processador"
            model: items
            textRole: "text"
            valueRole: "name"
            currentIndex: items.findIndex(item => item.name === page.details.cpu)
            onActivated: index => backend.command(`/performance ${items[index].name}`)
        }
    }
}
