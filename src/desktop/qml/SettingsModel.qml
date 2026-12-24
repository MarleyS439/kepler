// Configurações › Modelo local: qual modelo do Ollama, quanto do processador ele usa e se raciocina antes.
import QtQuick
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var details: backend.details

    title: "Modelo local"

    FormCard.FormHeader {
        title: "Modelo"
    }
    FormCard.FormCard {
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
