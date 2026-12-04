// Habilidades: o que o assistente pode fazer e o quanto ele pode agir sozinho em cada uma.
import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigamiaddons.formcard as FormCard

FormCard.FormCardPage {
    id: page

    readonly property var skills: backend.details.skills ?? []
    readonly property var groups: [...new Set(skills.map(skill => skill.group))]

    title: "Habilidades"
    Component.onCompleted: backend.loadDetails()

    Kirigami.InlineMessage {
        Layout.fillWidth: true
        Layout.margins: Kirigami.Units.largeSpacing
        visible: backend.state.offline
        type: Kirigami.MessageType.Information
        text: "Trabalhando sem internet: as habilidades marcadas com “usa a internet” estão paradas."
        actions: Kirigami.Action {
            text: "Voltar a usar a internet"
            onTriggered: backend.command("/online")
        }
    }

    Repeater {
        model: page.groups

        ColumnLayout {
            id: section

            required property string modelData

            Layout.fillWidth: true
            spacing: 0

            FormCard.FormHeader {
                title: section.modelData
            }
            FormCard.FormCard {
                Repeater {
                    model: page.skills.filter(skill => skill.group === section.modelData)

                    FormCard.AbstractFormDelegate {
                        id: row

                        required property var modelData

                        Layout.fillWidth: true
                        text: modelData.title
                        onClicked: applicationWindow().pageStack.push(Qt.resolvedUrl("SkillPage.qml"), { name: modelData.name })

                        contentItem: RowLayout {
                            spacing: Kirigami.Units.largeSpacing
                            opacity: row.modelData.level === "desligada" ? 0.55 : 1

                            Kirigami.Icon {
                                source: row.modelData.icon
                                fallback: "preferences-plugin"
                                implicitWidth: Kirigami.Units.iconSizes.medium
                                implicitHeight: Kirigami.Units.iconSizes.medium
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0

                                QQC2.Label {
                                    Layout.fillWidth: true
                                    text: row.modelData.title
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                }
                                QQC2.Label {
                                    Layout.fillWidth: true
                                    text: [row.modelData.online ? "Usa a internet" : "", row.modelData.actions.map(action => action.text).join(" · ")].filter(Boolean).join(" · ") || "No seu computador"
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                    font: Kirigami.Theme.smallFont
                                    color: Kirigami.Theme.disabledTextColor
                                }
                            }
                            QQC2.Label {
                                text: row.modelData.summary.charAt(0).toUpperCase() + row.modelData.summary.slice(1)
                                textFormat: Text.PlainText
                                color: row.modelData.summary === "livre" ? Kirigami.Theme.disabledTextColor : Kirigami.Theme.neutralTextColor
                            }
                            FormCard.FormArrow {
                                direction: Qt.RightArrow
                            }
                        }
                    }
                }
            }
        }
    }
}
