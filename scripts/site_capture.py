"""Abre a janela real do Kepler sem tela, envia alguns pedidos e salva as capturas do site.

É chamado por scripts/site-screenshots.sh, com o Python do sistema e uma pasta pessoal
temporária. Uso: site_capture.py PASTA_DO_PROJETO PASTA_DE_SAIDA SUFIXO
"""
import os
import sys

ROOT, OUT, SUFFIX = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, os.path.join(ROOT, "src/desktop"))
sys.argv = ["app.py", "quanto é 15% de 80"]

from PySide6.QtCore import QPointF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QCursor, QGuiApplication, QMouseEvent  # noqa: E402
from PySide6.QtQuick import QQuickWindow  # noqa: E402

import app  # noqa: E402

state = {}


class CaptureDesktop(app.Desktop):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        state["desktop"] = self


def window():
    wins = [w for w in QGuiApplication.topLevelWindows() if isinstance(w, QQuickWindow) and w.isVisible()]
    return max(wins, key=lambda w: w.width() * w.height()) if wins else None


def grab(name):
    w = window()
    if w is None:
        print("no window for", name, flush=True)
        return
    path = os.path.join(OUT, f"{name}{SUFFIX}.png")
    w.grabWindow().save(path)
    print("saved", path, flush=True)


def park_cursor():
    QCursor.setPos(5000, 5000)
    w = window()
    if w is not None:
        # Leva o ponteiro para um canto vazio, para nenhuma dica ficar aberta
        pos = QPointF(w.width() * 0.6, w.height() * 0.85)
        QGuiApplication.sendEvent(w, QMouseEvent(QMouseEvent.Type.MouseMove, pos, pos, pos, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))


def resize():
    park_cursor()
    w = window()
    if w is not None:
        w.resize(1152, 720)


STEPS = [
    (500, resize),
    (5000, lambda: state["desktop"].handle({"action": "show", "text": "timer de 15 minutos para o café"})),
    (9000, lambda: state["desktop"].handle({"action": "show", "text": "explique em duas frases, em português, o que é o kernel do Linux"})),
    (int(os.environ.get("KP_WAIT", "90000")) - 1500, park_cursor),
    (int(os.environ.get("KP_WAIT", "90000")), lambda: grab("chat")),
    (int(os.environ.get("KP_WAIT", "90000")) + 1000, lambda: state["desktop"].handle({"action": "skills"})),
    (int(os.environ.get("KP_WAIT", "90000")) + 2500, park_cursor),
    (int(os.environ.get("KP_WAIT", "90000")) + 4000, lambda: grab("skills")),
    (int(os.environ.get("KP_WAIT", "90000")) + 5000, lambda: state["desktop"].handle({"action": "settings"})),
    (int(os.environ.get("KP_WAIT", "90000")) + 6500, park_cursor),
    (int(os.environ.get("KP_WAIT", "90000")) + 8000, lambda: grab("settings")),
    (int(os.environ.get("KP_WAIT", "90000")) + 17000, lambda: state["desktop"].handle({"action": "quit"})),
    (int(os.environ.get("KP_WAIT", "90000")) + 28000, lambda: os._exit(0)),
]


class CaptureApp(app.QApplication):
    def exec(self):
        for delay, fn in STEPS:
            QTimer.singleShot(delay, fn)
        return super().exec()


app.Desktop = CaptureDesktop
app.QApplication = CaptureApp
app.main()
