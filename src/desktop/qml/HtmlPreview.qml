// Visualização isolada de HTML/CSS/JS dentro da conversa ou em janela própria.
import QtQuick
import QtWebEngine
import org.kde.kirigami as Kirigami

Item {
    id: root

    property string htmlContent: ""
    property bool expanded: false

    function reloadPreview() {
        web.loadHtml(root.htmlContent, "about:blank");
    }

    onHtmlContentChanged: reloadPreview()

    WebEngineView {
        id: web

        anchors.fill: parent
        backgroundColor: Kirigami.Theme.backgroundColor
        settings.localContentCanAccessRemoteUrls: false
        settings.localContentCanAccessFileUrls: false
        settings.javascriptCanOpenWindows: false
        settings.pluginsEnabled: false

        Component.onCompleted: root.reloadPreview()

        onNavigationRequested: function(request) {
            if (request.navigationType === WebEngineNavigationRequest.LinkClickedNavigation) {
                request.reject();
            }
        }
    }
}
