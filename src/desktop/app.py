#!/usr/bin/env python3
"""
Kepler para KDE Plasma: janela, ícone na bandeja e balão de voz.

Roda com o Python e o Qt do sistema. O assistente fica em outro processo (main.py --bridge, com o ambiente dele), e os
dois trocam mensagens em JSON: ver src/ui/bridge.py. A interface só existe na memória enquanto está em uso.
"""

import argparse
import ctypes
import gc
import json
import os
import shutil
import signal
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

try:
    from PySide6.QtCore import (
        Property, QAbstractListModel, QByteArray, QCoreApplication, QModelIndex, QObject, QProcess, QSettings, Qt, QTimer, QUrl,
        Signal, Slot, qVersion,
    )
    from PySide6.QtGui import QActionGroup, QColor, QDesktopServices, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
except ImportError as error:
    sys.exit(f"Falta o PySide6 no Python do sistema ({error}). Execute o install.sh de novo para instalar a versão de janela.")

try:
    from PySide6.QtWebEngineQuick import QtWebEngineQuick
    WEB_PREVIEW = True
except ImportError:
    QtWebEngineQuick = None  # type: ignore[assignment]
    WEB_PREVIEW = False

import krunner
import sandbox
from markdown import excerpt, highlight_code, safe_document, safe_markdown, split_tail
from richtext import markdown_html

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from core import version  # noqa: E402

QML = Path(__file__).resolve().parent / "qml"
ICONS = ROOT / "assets" / "icons"
APP_ID = "kepler"
MAX_ROWS = 1500
# A resposta chega em dezenas de fragmentos por segundo; redesenhar a cada um só gastaria CPU
FLUSH_MS = 70
# Tempo escondida até a interface sair da memória
RELEASE_MS = 90_000
BALLOON_MS = 9_000
# Quanto tempo um recado fica no rodapé
STATUS_MS = 7_000
# Sem resposta do assistente a uma mensagem enviada, a fila volta a andar
DISPATCH_MS = 4_000
EXIT_MS = 7_000

_RUNNABLE_SUFFIXES = {".desktop", ".sh", ".bash", ".zsh", ".fish", ".py", ".pl", ".rb", ".appimage", ".run", ".bin", ".exe",
                      ".jar", ".command", ".flatpakref"}


def _runnable(path: Path) -> bool:
    """Arquivo que o sistema poderia executar se fosse "aberto": tem permissão de execução ou é script ou atalho."""
    return path.suffix.lower() in _RUNNABLE_SUFFIXES or (path.is_file() and os.access(path, os.X_OK))

class Conversation(QAbstractListModel):
    """
    Linhas da conversa: mensagens, trechos de resposta, ferramentas, avisos e o dia em que cada conversa aconteceu.

    Ferramentas usadas em sequência viram uma linha só ("items" traz cada uma), e uma resposta interrompida por
    ferramentas continua sob o mesmo cabeçalho.
    """

    KIND, TEXT, DETAIL, STYLE, REF, RATING, ICON, TIME, DATE, ITEMS = range(Qt.ItemDataRole.UserRole + 1, Qt.ItemDataRole.UserRole + 11)
    _KEYS = {KIND: "kind", TEXT: "text", DETAIL: "detail", STYLE: "style", REF: "ref", RATING: "rating", ICON: "icon", TIME: "time",
             DATE: "date", ITEMS: "items"}
    countChanged = Signal()
    repliesChanged = Signal()
    flushed = Signal()

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._rows: List[Dict[str, Any]] = []
        self._raw = ""
        # Primeira linha da resposta em andamento; -1 quando não há
        self._start = -1
        # Da resposta em andamento, o que já não muda: quantos trechos e até onde no texto
        self._frozen = self._offset = 0
        self._dirty = False
        self._day = ""
        self._replies = 0
        self._timer = QTimer(self, singleShot=True, interval=FLUSH_MS)
        self._timer.timeout.connect(self.flush)
        self._reasoning_timer = QTimer(self, singleShot=True, interval=FLUSH_MS * 2)
        self._reasoning_timer.timeout.connect(self._flush_reasoning)

    def roleNames(self) -> Dict[int, QByteArray]:
        names = {role: key for role, key in self._KEYS.items()}
        names[self.TEXT] = "body"
        names[self.STYLE] = "tone"
        return {role: QByteArray(name.encode()) for role, name in names.items()}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        return self._rows[index.row()].get(self._KEYS.get(role, "text"), "")

    @Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._rows)

    @Property(int, notify=repliesChanged)
    def replies(self) -> int:
        """Respostas concluídas desde que a conversa começou; a janela conta as que chegaram fora da vista."""
        return self._replies

    @property
    def reply(self) -> str:
        """Texto da resposta em andamento ou da última."""
        return self._raw

    def add(self, kind: str, text: str, detail: str = "", style: str = "", ref: str = "", icon: str = "",
            when: Optional[datetime] = None, items: Optional[List[Dict[str, str]]] = None) -> None:
        """Acrescenta uma linha no fim; uma pergunta ou resposta de outro dia ganha antes a linha com a data."""
        when = when or datetime.now()
        day = when.strftime("%Y-%m-%d")
        if kind in ("user", "header") and day != self._day:
            self._day = day
            self.add("day", day, when=when)
        if len(self._rows) >= MAX_ROWS and self._start < 0:
            cut = MAX_ROWS // 5
            self.beginRemoveRows(QModelIndex(), 0, cut - 1)
            del self._rows[:cut]
            self.endRemoveRows()
        self.beginInsertRows(QModelIndex(), len(self._rows), len(self._rows))
        self._rows.append({"kind": kind, "text": text, "detail": detail, "style": style, "ref": ref, "rating": "", "icon": icon,
                           "time": when.strftime("%H:%M"), "date": day, "items": items or []})
        self.endInsertRows()
        self.countChanged.emit()
        if kind == "footer":
            self._replies += 1
            self.repliesChanged.emit()

    def add_block(self, text: str) -> None:
        """Saída de um comando; as consecutivas formam um bloco só."""
        # A margem que os comandos usam no terminal não faz sentido aqui
        text = "\n".join(line[2:] if line.startswith("  ") else line for line in text.split("\n"))
        if self._rows and self._rows[-1]["kind"] == "block":
            self._set(len(self._rows) - 1, self._rows[-1]["text"] + "\n" + text)
        else:
            self.add("block", text)

    def add_tool(self, title: str, detail: str, ok: bool, icon: str = "", image: str = "") -> None:
        """Ferramenta usada; as seguidas formam um grupo, que a janela mostra recolhido. 'image': captura a mostrar."""
        item = {"title": title, "detail": detail, "tone": "ok" if ok else "error", "icon": icon, "image": image}
        last = self._rows[-1] if self._rows else None
        if not last or last["kind"] != "tool":
            self.add("tool", title, detail, item["tone"], icon=icon, items=[item])
            return
        items = [*last["items"], item]
        failed = sum(1 for one in items if one["tone"] != "ok")
        self._rows[-1] = {**last, "items": items, "style": "error" if failed else "ok",
                          "text": f"{len(items)} ferramentas" + (f", {failed} com erro" if failed else "")}
        self.dataChanged.emit(self.index(len(self._rows) - 1), self.index(len(self._rows) - 1))

    def add_reasoning(self, delta: str) -> None:
        """Raciocínio do modelo: junta os trechos numa linha só, que a janela mostra recolhível."""
        last = self._rows[-1] if self._rows else None
        if last and last["kind"] == "reasoning" and last["style"] == "live":
            last["text"] += delta
            # Muitos trechos por segundo: a tela atualiza no ritmo da resposta
            if not self._reasoning_timer.isActive():
                self._reasoning_timer.start()
        else:
            self.add("reasoning", delta, "", "live")

    def _flush_reasoning(self) -> None:
        row = len(self._rows) - 1
        if row >= 0 and self._rows[row]["kind"] == "reasoning":
            self.dataChanged.emit(self.index(row), self.index(row))

    def add_card(self, kind: str, card: Dict[str, Any]) -> None:
        """Um cartão no meio da resposta (o resumo do dia); o texto que vier depois continua abaixo dele."""
        replying = self._start >= 0
        self.end_reply()
        meta = {key: value for key, value in card.items() if key not in ("items", "text")}
        self.add(kind, str(card.get("title", "")), json.dumps(meta, ensure_ascii=False), items=list(card.get("items", [])))
        if replying:
            self._raw, self._start, self._frozen, self._offset = "", len(self._rows), 0, 0

    def end_reasoning(self, seconds: float = 0.0) -> None:
        """O modelo parou de raciocinar: a linha recolhe e mostra quanto tempo levou."""
        row = len(self._rows) - 1
        if row >= 0 and self._rows[row]["kind"] == "reasoning" and self._rows[row]["style"] == "live":
            self._rows[row] = {**self._rows[row], "style": "done", "detail": f"{seconds:.0f}" if seconds else ""}
            self.dataChanged.emit(self.index(row), self.index(row))

    def set_rating(self, ref: str, verdict: str) -> None:
        """Mostra como uma resposta foi avaliada."""
        for row, item in enumerate(self._rows):
            if ref and item["ref"] == ref:
                item["rating"] = verdict
                self.dataChanged.emit(self.index(row), self.index(row))

    def begin_reply(self, note: str, when: Optional[datetime] = None) -> None:
        """Começa uma resposta. Depois de uma ferramenta, a mesma resposta continua sem outro cabeçalho."""
        self.end_reply()
        previous = next((row["kind"] for row in reversed(self._rows) if row["kind"] in ("user", "header", "footer", "day")), "")
        if previous != "header" or note:
            self.add("header", note, when=when)
        self._raw, self._start, self._frozen, self._offset = "", len(self._rows), 0, 0

    def feed(self, delta: str) -> None:
        """Recebe um fragmento da resposta."""
        self._raw += delta
        self._dirty = True
        if not self._timer.isActive():
            self._timer.start()

    def flush(self) -> None:
        """
        Leva para a tela o que chegou. Só o trecho final da resposta é separado de novo: os anteriores já estão
        prontos, e refazer a resposta inteira a cada fragmento pesaria cada vez mais numa resposta longa.
        """
        if not self._dirty or self._start < 0:
            return
        self._dirty = False
        segments, boundary, before = split_tail(self._raw[self._offset:])
        base = self._start + self._frozen
        for index, segment in enumerate(segments):
            text = safe_markdown(segment.text, math=True) if segment.kind == "text" else segment.text
            if base + index >= len(self._rows):
                self.add(segment.kind, text, segment.language)
            else:
                self._set(base + index, text, segment.kind, segment.language)
        # Uma cerca que deixou de ser cerca junta dois trechos: a linha que sobrou sai
        extra = len(self._rows) - (base + len(segments))
        if extra > 0:
            self.beginRemoveRows(QModelIndex(), len(self._rows) - extra, len(self._rows) - 1)
            del self._rows[-extra:]
            self.endRemoveRows()
            self.countChanged.emit()
        self._frozen += before
        self._offset += boundary
        self.flushed.emit()

    def end_reply(self) -> None:
        """Conclui a resposta, se houver uma."""
        self.flush()
        self._start = -1

    def clear(self) -> None:
        """Apaga tudo."""
        self.beginResetModel()
        self._rows.clear()
        self._raw, self._start, self._dirty, self._day = "", -1, False, ""
        self._replies = 0
        self.endResetModel()
        self.countChanged.emit()
        self.repliesChanged.emit()

    @Slot(str, result="QVariantList")
    def find(self, query: str) -> List[int]:
        """Linhas que contêm o texto procurado, sem diferenciar maiúsculas nem acentos."""
        wanted = _folded(query.strip())
        if not wanted:
            return []
        found = []
        for row, item in enumerate(self._rows):
            if item["kind"] in ("day", "header", "footer"):
                continue
            extra = " ".join(f"{one['title']} {one['detail']}" for one in item["items"])
            if wanted in _folded(f"{item['text']} {item['detail'] if item['kind'] != 'code' else ''} {extra}"):
                found.append(row)
        return found

    def _set(self, row: int, text: str, kind: str = "", detail: str = "") -> None:
        item = self._rows[row]
        changed = {**item, "text": text, "kind": kind or item["kind"], "detail": detail or item["detail"]}
        if changed != item:
            self._rows[row] = changed
            self.dataChanged.emit(self.index(row), self.index(row))


def _folded(text: str) -> str:
    """Texto sem acentos e em minúsculas, para a busca."""
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if unicodedata.category(c) != "Mn")


class Engine(QObject):
    """Processo do assistente."""

    event = Signal(dict)
    stopped = Signal()

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._buffer = b""
        self._process = QProcess(self)
        self._process.setProcessChannelMode(QProcess.ProcessChannelMode.ForwardedErrorChannel)
        self._process.readyReadStandardOutput.connect(self._read)
        self._process.finished.connect(self.stopped)
        self._process.errorOccurred.connect(self._failed)

    @property
    def running(self) -> bool:
        return self._process.state() != QProcess.ProcessState.NotRunning

    def start(self) -> None:
        self._buffer = b""
        self._process.start(str(ROOT / ".venv/bin/python"), [str(ROOT / "main.py"), "--bridge"])

    def send(self, kind: str, **data: Any) -> None:
        if not self.running:
            self.start()
        self._process.write(json.dumps({"type": kind, **data}, ensure_ascii=False).encode() + b"\n")

    def close(self) -> None:
        """Pede para o assistente encerrar; ele tem alguns segundos para tirar o modelo da RAM."""
        self._process.closeWriteChannel()

    def kill(self) -> None:
        self._process.kill()

    def _failed(self, problem: QProcess.ProcessError) -> None:
        if problem == QProcess.ProcessError.FailedToStart:
            self.stopped.emit()

    def _read(self) -> None:
        *lines, self._buffer = (self._buffer + bytes(self._process.readAllStandardOutput())).split(b"\n")
        for line in lines:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            self.event.emit(message)


class Backend(QObject):
    """O que a interface em QML enxerga."""

    stateChanged = Signal()
    detailsChanged = Signal()
    brainKeysChanged = Signal()
    todayChanged = Signal()
    eyesChanged = Signal()
    eyesFrameChanged = Signal()
    activityChanged = Signal()
    levelsChanged = Signal()
    busyChanged = Signal()
    askChanged = Signal()
    balloonChanged = Signal()
    lookingChanged = Signal()
    optionsChanged = Signal()
    draftChanged = Signal()
    queueChanged = Signal()
    answerRefChanged = Signal()
    answeredChanged = Signal()
    sidePreviewChanged = Signal()
    completions = Signal(int, list)
    # Preview de um link: url do link, título, descrição e favicon (data URI) do site
    linkPreview = Signal(str, str, str, str)
    # Recado curto (resultado de um comando, link que não abriu): fica alguns segundos no rodapé da conversa, sem
    # notificação subindo na tela
    statusChanged = Signal()
    openPage = Signal(str)
    finished = Signal(str)
    asked = Signal(str)
    exited = Signal()
    openWindow = Signal()
    forgotten = Signal()
    problem = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._options = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "kepler", "desktop", self)
        self._conversation = Conversation(self)
        self._state: Dict[str, Any] = {
            "name": "Kepler", "mode": "texto", "model": "", "offline": False, "wake": False, "context": 0, "document": "",
            "version": "",
        }
        self._details: Dict[str, Any] = {}
        # Chaves de API em conferência ou recém-conferidas: {serviço: {"pending", "ok", "text"}}
        self._brain_keys: Dict[str, Dict[str, Any]] = {}
        self._today: Dict[str, Any] = {}
        self._eyes: Dict[str, Any] = {"on": False}
        self._eyes_frame: Dict[str, Any] = {}
        self._activity: Dict[str, Any] = {"kind": "", "label": "", "reason": "", "speaking": False}
        self._levels: List[int] = []
        self._busy = False
        self._ask: Dict[str, Any] = {}
        self._heard = ""
        # Cartão à espera do texto da resposta: o texto igual ao do cartão não é repetido na conversa
        self._card: Optional[Dict[str, Any]] = None
        self._balloon = False
        self._side_preview: Dict[str, Any] = {"open": False, "html": "", "code": "", "lang": "html"}
        # Respostas e avisos do pedido atual, em Markdown, para o balão
        self._parts: List[str] = []
        self._by_voice = False
        # O pedido veio do KRunner: o balão aparece no alto da tela, perto de onde a pessoa digitou
        self._typed = False
        self._requested_listen = False
        self._started = 0.0
        self._draft = ""
        self._answered = False
        # Última resposta que pode ser avaliada, e a avaliação dela
        self._ref = self._rating = ""
        self._exiting = False
        # Mensagens digitadas durante uma resposta, à espera da vez: {"id", "text"}
        self._queue: List[Dict[str, Any]] = []
        self._queue_id = 0
        # Uma mensagem foi enviada e o assistente ainda não avisou que começou
        self._dispatching = False
        # Uma mensagem da fila está sendo editada: nada sai até terminar
        self._queue_paused = False
        self._dispatch_timer = QTimer(self, singleShot=True, interval=DISPATCH_MS)
        self._dispatch_timer.timeout.connect(self._dispatch_expired)
        # Definido pela aplicação: a janela está à vista e em uso
        self.window_active = False
        self._status = ""
        self._status_timer = QTimer(self, singleShot=True, interval=STATUS_MS)
        self._status_timer.timeout.connect(lambda: self._say(""))
        self._balloon_timer = QTimer(self, singleShot=True, interval=BALLOON_MS)
        self._balloon_timer.timeout.connect(self.hideBalloon)
        self._conversation.flushed.connect(self._refresh_balloon)
        self.engine = Engine(self)
        self.engine.event.connect(self._on_event)
        self.engine.stopped.connect(self._on_stopped)

    # ---- propriedades

    @Property(QObject, constant=True)
    def conversation(self) -> QObject:
        return self._conversation

    @Property(bool, constant=True)
    def coloredRatingIcons(self) -> bool:
        """Tema Air/Oxygen usa ícones coloridos de avaliação; os demais usam SVG monocromático."""
        theme = QIcon.themeName().lower()
        return QIcon.hasThemeIcon("thumb-up") and ("oxygen" in theme or "air" in theme)

    @Property("QVariantMap", notify=stateChanged)
    def state(self) -> Dict[str, Any]:
        return self._state

    @Property("QVariantMap", notify=detailsChanged)
    def details(self) -> Dict[str, Any]:
        return self._details

    @Property("QVariantMap", notify=eyesChanged)
    def eyes(self) -> Dict[str, Any]:
        """Kepler Eyes: ligados, o que veem, uso de CPU e memória e erros."""
        return self._eyes

    @Property("QVariantMap", notify=eyesFrameChanged)
    def eyesFrame(self) -> Dict[str, Any]:
        """Último quadro da prévia: arquivo (na pasta temporária da sessão), número e caixas."""
        return self._eyes_frame

    @Property(bool, notify=answeredChanged)
    def answered(self) -> bool:
        """O pedido atual já tem texto de resposta na conversa (o cabeçalho da resposta já apareceu)."""
        return self._answered

    def _set_answered(self, value: bool) -> None:
        if value != self._answered:
            self._answered = value
            self.answeredChanged.emit()

    @Slot(str, str, str, str, str, str, result=str)
    def richText(self, text: str, link: str, line: str, shade: str, mono: str, ink: str) -> str:
        """Markdown da resposta em HTML com as cores do tema: código com fundo, tabelas, citações e fórmulas desenhadas."""
        return markdown_html(text, link, line, shade, mono, ink)

    @Property(str, notify=statusChanged)
    def status(self) -> str:
        return self._status

    def _say(self, text: str) -> None:
        self._status = text
        self.statusChanged.emit()
        if text:
            self._status_timer.start()

    @Property(bool, notify=optionsChanged)
    def codeWrap(self) -> bool:
        """Blocos de código quebram as linhas longas em vez de rolar para o lado."""
        return self._options.value("code_wrap", False, type=bool)

    @codeWrap.setter
    def codeWrap(self, value: bool) -> None:
        self._options.setValue("code_wrap", value)
        self.optionsChanged.emit()

    @Property(bool, notify=optionsChanged)
    def codeNumbers(self) -> bool:
        """Blocos de código mostram o número de cada linha."""
        return self._options.value("code_numbers", False, type=bool)

    @codeNumbers.setter
    def codeNumbers(self, value: bool) -> None:
        self._options.setValue("code_numbers", value)
        self.optionsChanged.emit()

    @Property("QVariantMap", notify=brainKeysChanged)
    def brainKeys(self) -> Dict[str, Any]:
        """Por serviço: a chave está sendo conferida ("pending") e o resultado da última tentativa ("ok", "text")."""
        return self._brain_keys

    @Slot(str, str)
    def saveBrainKey(self, provider: str, key: str) -> None:
        """Chave de API do Gemini, do Claude ou do GPT; vai direto ao assistente, fora da conversa."""
        self._brain_keys = {**self._brain_keys, provider: {"pending": True, "ok": False, "text": ""}}
        self.brainKeysChanged.emit()
        self.engine.send("brain_key", provider=provider, key=key)

    @Property(bool, constant=True)
    def webPreviewAvailable(self) -> bool:
        """Indica se o QtWebEngine está disponível para renderizar HTML/CSS/JS na janela."""
        return WEB_PREVIEW

    @Property("QVariantMap", notify=sidePreviewChanged)
    def sidePreview(self) -> Dict[str, Any]:
        """Estado do painel lateral direito de renderização HTML/CSS/JS."""
        return self._side_preview

    @Slot(int)
    def openSidePreview(self, row_index: int) -> None:
        """Abre o painel lateral direito renderizando o bloco HTML/CSS/JS indicado."""
        html = self.previewHtml(row_index)
        if not html:
            return
        row = self._conversation._rows[row_index]
        self._side_preview = {
            "open": True,
            "html": html,
            "code": row.get("text") or "",
            "lang": (row.get("detail") or "html").strip().lower() or "html",
        }
        self.sidePreviewChanged.emit()

    @Slot()
    def closeSidePreview(self) -> None:
        """Fecha o painel lateral direito de renderização."""
        if self._side_preview.get("open"):
            self._side_preview = {"open": False, "html": "", "code": "", "lang": "html"}
            self.sidePreviewChanged.emit()

    @Slot(str)
    def openHtmlInBrowser(self, html: str) -> None:
        """Grava um arquivo temporário e abre a visualização em uma aba do navegador."""
        if not html:
            return
        import tempfile

        tmp = Path(tempfile.gettempdir()) / "kepler-preview.html"
        tmp.write_text(html, encoding="utf-8")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(tmp)))

    @Slot(str, result=bool)
    def canRunSandbox(self, language: str) -> bool:
        """Indica se a linguagem pode ser testada no sandbox isolado."""
        return sandbox.is_supported(language)

    @Slot(str, str, result="QVariantMap")
    def runCodeSandbox(self, code: str, language: str) -> Dict[str, Any]:
        """Executa o bloco de código em diretório temporário isolado e retorna saída e status."""
        return sandbox.run_code(code, language)

    @Slot(int, result=str)
    def previewHtml(self, row_index: int) -> str:
        """Monta um HTML autocontido para pré-visualizar o bloco, combinando CSS e JS da mesma resposta."""
        rows = self._conversation._rows
        if row_index < 0 or row_index >= len(rows):
            return ""
        target = rows[row_index]
        if target.get("kind") != "code":
            return ""
        lang = (target.get("detail") or "").strip().lower()
        body = target.get("text") or ""

        start = row_index
        while start > 0 and rows[start - 1].get("kind") not in ("user", "header", "day"):
            start -= 1
        end = row_index + 1
        while end < len(rows) and rows[end].get("kind") not in ("user", "header", "day", "footer"):
            end += 1

        css_parts = []
        js_parts = []
        for idx in range(start, end):
            row = rows[idx]
            if row.get("kind") != "code":
                continue
            rlang = (row.get("detail") or "").strip().lower()
            rtext = row.get("text") or ""
            if rlang == "css" and rtext not in body:
                css_parts.append(rtext)
            elif rlang in ("js", "javascript") and rtext not in body:
                js_parts.append(rtext)

        css_block = f"<style>\n{chr(10).join(css_parts)}\n</style>" if css_parts else ""
        js_block = f"<script>\n{chr(10).join(js_parts)}\n</script>" if js_parts else ""

        if lang == "svg":
            return (
                "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
                "<style>body{margin:0;display:flex;align-items:center;justify-content:center;min-height:100vh;background:transparent;}</style>"
                f"</head><body>{body}</body></html>"
            )
        lower = body.lower()
        if "<html" in lower or "<!doctype" in lower:
            result = body
            if css_block:
                result = result.replace("</head>", f"{css_block}\n</head>", 1) if "</head>" in lower else f"{css_block}\n{result}"
            if js_block:
                result = result.replace("</body>", f"{js_block}\n</body>", 1) if "</body>" in lower else f"{result}\n{js_block}"
            return result
        return (
            "<!DOCTYPE html>\n<html>\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"{css_block}\n</head>\n<body>\n{body}\n{js_block}\n</body>\n</html>"
        )

    @Slot(str, str, bool, bool, result=str)
    def highlight(self, code: str, language: str, dark: bool, wrap: bool) -> str:
        """Bloco de código com as cores da linguagem, em HTML; o texto puro continua em 'body' para copiar."""
        return highlight_code(code, language, dark, wrap)

    @Slot(str)
    def forgetBrainKey(self, provider: str) -> None:
        """Apaga a chave do KWallet."""
        self._brain_keys = {name: value for name, value in self._brain_keys.items() if name != provider}
        self.brainKeysChanged.emit()
        self.command(f"/key {provider} exit")

    @Slot(str, str)
    def setBrainModel(self, provider: str, model: str) -> None:
        """Modelo de um serviço na nuvem, sem mudar quem responde."""
        self.engine.send("brain_model", provider=provider, model=model)

    @Slot(str)
    def setEngine(self, engine: str) -> None:
        """Alterna o motor do assistente ('kepler' ou 'antigravity')."""
        self.engine.send("set_engine", engine=engine)

    @Slot(str)
    def setLocalBackend(self, backend: str) -> None:
        """Alterna o motor local ('ollama' ou 'llamafile')."""
        self.engine.send("set_local_backend", backend=backend)

    @Slot(str)
    def setLlamafilePath(self, path: str) -> None:
        """Seleciona o arquivo .llamafile ou .gguf para execução local."""
        local = QUrl(path).toLocalFile() if path.startswith("file://") else path
        self.engine.send("set_llamafile_path", path=local)

    @Slot(str)
    def setLlamafileUrl(self, url: str) -> None:
        """Configura a URL do servidor llamafile local."""
        self.engine.send("set_llamafile_url", url=url)

    @Slot(str)
    def llamafileAction(self, action: str) -> None:
        """Inicia ou para o servidor llamafile gerenciado."""
        self.engine.send("llamafile_action", action=action)

    @Slot(bool)
    def setLinkPreview(self, enabled: bool) -> None:
        """Liga ou desliga a prévia de links ao passar o mouse (recurso exclusivo da GUI)."""
        self.engine.send("set_link_preview", enabled=bool(enabled))

    @Slot(str)
    def setAssistantName(self, name: str) -> None:
        """Altera o nome do assistente diretamente pela tela de configurações."""
        self.engine.send("set_assistant_name", name=name.strip())

    @Slot()
    def deleteAllData(self) -> None:
        """Apaga todos os dados anotados/registrados pelo assistente e pelo app, preservando os modelos."""
        self.clearQueue()
        self.cancel()
        self.engine.send("delete_all_data")

    @Slot(str, str)
    def saveImageAccount(self, account: str, token: str) -> None:
        """Conta e token da Cloudflare para gerar imagens; vão direto ao assistente, fora da conversa."""
        self.engine.send("image_account", account=account, token=token)

    @Slot(str)
    def openImage(self, link: str) -> None:
        """Abre uma imagem gerada pelo Kepler. Só arquivos da pasta Kepler das imagens."""
        path = Path(QUrl(link).toLocalFile()).resolve()
        if path.parent.name == "Kepler" and path.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") and path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    @Slot(bool)
    def setEyes(self, enabled: bool) -> None:
        self.command("/eyes on" if enabled else "/eyes off")

    @Slot(bool)
    def setEyesPreview(self, enabled: bool) -> None:
        self.engine.send("eyes_preview", on=enabled)
        if not enabled:
            self._eyes_frame = {}
            self.eyesFrameChanged.emit()

    @Slot()
    def pingEyes(self) -> None:
        """O painel dos olhos está aberto: eles não desligam sozinhos."""
        self.engine.send("eyes_ping")

    @Property("QVariantMap", notify=todayChanged)
    def today(self) -> Dict[str, Any]:
        """Resumo de hoje no KTasks; vazio quando a integração está desligada."""
        return self._today

    @Property("QVariantMap", notify=activityChanged)
    def activity(self) -> Dict[str, Any]:
        return self._activity

    @Property("QVariantList", notify=levelsChanged)
    def levels(self) -> List[int]:
        return self._levels

    @Property(bool, notify=busyChanged)
    def busy(self) -> bool:
        return self._busy

    @Property("QVariantMap", notify=askChanged)
    def ask(self) -> Dict[str, Any]:
        return self._ask

    @Property("QVariantList", notify=lookingChanged)
    def looking(self) -> List[str]:
        """Monitores (nomes como eDP-1) em que a moldura de "vou olhar esta tela" aparece agora."""
        return getattr(self, "_looking", [])

    def _set_looking(self, outputs: List[str]) -> None:
        self._looking = outputs
        self.lookingChanged.emit()

    @Property(bool, notify=balloonChanged)
    def balloon(self) -> bool:
        return self._balloon

    @Property(str, notify=balloonChanged)
    def heard(self) -> str:
        return self._heard

    @Property(str, notify=balloonChanged)
    def answer(self) -> str:
        return safe_document("\n\n".join(part for part in self._parts if part)) if self._balloon else ""

    @Property(str, notify=answerRefChanged)
    def answerRef(self) -> str:
        return self._ref

    @Property(str, notify=balloonChanged)
    def answerRating(self) -> str:
        return self._rating

    @Property(bool, notify=balloonChanged)
    def typed(self) -> bool:
        return self._typed

    @Property(list, notify=queueChanged)
    def queue(self) -> List[Dict[str, Any]]:
        return list(self._queue)

    @Property(str, notify=draftChanged)
    def draft(self) -> str:
        return self._draft

    @draft.setter
    def draft(self, text: str) -> None:
        # Guardado aqui porque a interface sai da memória quando fica escondida
        self._draft = text

    @Property(bool, notify=optionsChanged)
    def keepInTray(self) -> bool:
        return self._options.value("tray", True, type=bool)

    @keepInTray.setter
    def keepInTray(self, value: bool) -> None:
        self._options.setValue("tray", value)
        self.optionsChanged.emit()

    @Property(bool, notify=optionsChanged)
    def showBalloon(self) -> bool:
        return self._options.value("balloon", True, type=bool)

    @showBalloon.setter
    def showBalloon(self, value: bool) -> None:
        self._options.setValue("balloon", value)
        self.optionsChanged.emit()

    @Property(bool, notify=optionsChanged)
    def autostart(self) -> bool:
        return _autostart_file().exists()

    @autostart.setter
    def autostart(self, value: bool) -> None:
        path = _autostart_file()
        try:
            if value:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    "[Desktop Entry]\nType=Application\nName=Kepler\nComment=Assistente na bandeja do sistema\n"
                    f'Exec="{ROOT / "run.sh"}" --desktop --tray\nIcon=kepler\nX-KDE-autostart-phase=2\n', encoding="utf-8")
            else:
                path.unlink(missing_ok=True)
        except OSError as error:
            self._say(f"Não foi possível mudar o início automático: {error}")
        self.optionsChanged.emit()

    # ---- ações

    @Slot(str)
    def send(self, text: str) -> None:
        """Envia uma mensagem ou um comando para a conversa; com uma resposta em andamento, ela entra na fila."""
        text = text.strip()
        if not text:
            return
        if self._busy or self._dispatching or self._queue:
            self._queue_id += 1
            self._queue.append({"id": self._queue_id, "text": text})
            self.queueChanged.emit()
            return
        self._dispatch(text)

    @Slot(int)
    def unqueue(self, item: int) -> None:
        """Tira uma mensagem da fila."""
        self._queue = [entry for entry in self._queue if entry["id"] != item]
        self.queueChanged.emit()

    @Slot(int, str)
    def editQueued(self, item: int, text: str) -> None:
        """Troca o texto de uma mensagem da fila, sem mudar a posição; vazio, ela sai da fila."""
        if not text.strip():
            self.unqueue(item)
            return
        for entry in self._queue:
            if entry["id"] == item:
                entry["text"] = text.strip()
        self.queueChanged.emit()

    @Slot(bool)
    def pauseQueue(self, paused: bool) -> None:
        """Segura a fila enquanto uma mensagem dela é editada, para não sair com o texto antigo."""
        self._queue_paused = paused
        if not paused:
            self._next_in_queue()

    @Slot()
    def clearQueue(self) -> None:
        if self._queue:
            self._queue.clear()
            self.queueChanged.emit()

    def _dispatch(self, text: str) -> None:
        self._by_voice = self._typed = False
        self._dispatching = True
        self._dispatch_timer.start()
        self.engine.send("message", text=text)

    def _dispatch_expired(self) -> None:
        """A mensagem não gerou um pedido (vazia depois de limpa, por exemplo): segue a fila."""
        self._dispatching = False
        if not self._busy:
            self._next_in_queue()

    def _next_in_queue(self) -> None:
        if self._queue and not self._busy and not self._dispatching and not self._queue_paused:
            self._dispatch(self._queue.pop(0)["text"])
            self.queueChanged.emit()

    @Slot(str)
    def askInBalloon(self, text: str) -> None:
        """Envia uma mensagem e mostra a resposta no balão do alto da tela, sem abrir a janela."""
        if not text.strip():
            return
        self._by_voice, self._typed = False, True
        self._heard, self._parts = text.strip(), []
        self._set_answered(False)
        self._balloon_timer.stop()
        self._balloon = True
        self.balloonChanged.emit()
        self.engine.send("message", text=text.strip())

    @Slot()
    def copyAnswer(self) -> None:
        self.copy(self._conversation.reply if self._answered else self._heard)

    @Slot(bool)
    def holdBalloon(self, hold: bool) -> None:
        """Com o mouse ou o teclado no balão, ele não some."""
        if hold:
            self._balloon_timer.stop()
        elif self._balloon and not self._busy:
            self._start_balloon_timer()

    @Slot(str)
    def command(self, text: str) -> None:
        """Executa um comando das telas de configuração: o resultado aparece como aviso, fora da conversa."""
        self.engine.send("message", text=text, quiet=True)

    @Slot()
    def newConversation(self) -> None:
        self.clearQueue()
        self.cancel()
        self.command("/clear")

    @Slot()
    def deleteConversation(self) -> None:
        """Exclui a conversa; quem chama já pediu a confirmação."""
        self.clearQueue()
        self.cancel()
        self.command("/delete yes")

    @Slot()
    def listen(self) -> None:
        """Ouve uma mensagem pelo microfone."""
        self._requested_listen = self._by_voice = True
        self._typed = False
        self._heard, self._parts = "", []
        self._set_answered(False)
        self.engine.send("listen")

    @Slot()
    def stop(self) -> None:
        """Interrompe o que estiver em andamento: conclui a escuta, cala a voz ou cancela a resposta."""
        if self._activity["kind"] in ("listening", "speaking"):
            self.engine.send("skip")
        else:
            self.cancel()

    @Slot()
    def cancel(self) -> None:
        if self._busy:
            self.engine.send("cancel")

    @Slot()
    def wakeModel(self) -> None:
        self.engine.send("wake")

    @Slot(int, str, bool)
    def complete(self, request: int, text: str, requested: bool) -> None:
        self.engine.send("complete", id=request, text=text, tab=requested)

    @Slot()
    def loadDetails(self) -> None:
        self.engine.send("details")

    @Slot(str)
    def requestLinkPreview(self, link: str) -> None:
        """Pede o preview de um link (título e descrição do site). Só o worker decide se o recurso está ligado."""
        if link.startswith(("http://", "https://")):
            self.engine.send("preview", url=link)

    @Slot()
    def loadToday(self) -> None:
        """Pede o resumo de hoje (rotina e tarefas do KTasks) para a tela inicial."""
        self.engine.send("today")

    @Slot(bool)
    def answerAsk(self, allow: bool) -> None:
        if self._ask:
            self.engine.send("answer", id=self._ask["id"], allow=allow)
            self._ask = {}
            self.askChanged.emit()

    @Slot(str)
    def copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)

    @Slot()
    def copyVersion(self) -> None:
        """Copia a versão e o ambiente desta instalação, para colar em um relato de problema."""
        info = self._details.get("version") or {}
        lines = [f"Kepler {info.get('full') or QCoreApplication.applicationVersion()}"]
        if info.get("python"):
            lines.append(f"Python {info['python']}")
        if info.get("system"):
            lines.append(info["system"])
        lines.append(f"Qt {qVersion()}")
        if info.get("repository"):
            lines.append(info["repository"])
        self.copy("\n".join(lines))
        self._say("Informações da versão copiadas.")

    @Slot(str)
    def openLink(self, link: str) -> None:
        """
        Abre um link da conversa: um site, uma pasta ou um arquivo, com o programa padrão.

        O texto pode vir de uma página ou de um arquivo, então nada é executado a partir de um link: um programa,
        script ou atalho .desktop abre a pasta onde ele está, com ele selecionado.
        """
        url = QUrl(link)
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
            return
        if url.scheme() != "file":
            self._say("Esse link não é um site nem um arquivo.")
            return
        path = Path(url.toLocalFile())
        if not path.exists():
            self._say(f"Não encontrei {path.name or path}.")
        elif path.is_dir() or not _runnable(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            # O gerenciador de arquivos mostra o item sem executar
            if not QProcess.startDetached("dbus-send", ["--session", "--dest=org.freedesktop.FileManager1", "--type=method_call",
                                                        "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
                                                        f"array:string:{QUrl.fromLocalFile(str(path)).toString()}", "string:"]):
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
            self._say("É um programa: abri a pasta dele, sem executar.")

    @Slot(str, str)
    @Slot(str, str, "QVariantList", str)
    def rate(self, ref: str, verdict: str, reasons: Any = (), comment: str = "") -> None:
        """Avalia uma resposta como 'boa' ou 'ruim'; vazio desfaz."""
        self.engine.send("rate", ref=ref, verdict=verdict, reasons=list(reasons), comment=comment)

    @Slot(str)
    def explainProblem(self, ref: str) -> None:
        """Abre a janela, se preciso, e pergunta o que deu errado na resposta."""
        if not self.window_active:
            self.openWindow.emit()
        if not self._details:
            self.loadDetails()
        self.problem.emit(ref)

    @Slot()
    def openDataFolder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path.home() / ".voice_assistant")))

    @Slot("QVariantList", result=str)
    def pathsToText(self, urls: List[QUrl]) -> str:
        """Arquivos soltos na janela, no formato que o assistente entende."""
        paths = [QUrl(url).toLocalFile() for url in urls]
        home = str(Path.home())
        return " ".join("~" + path[len(home):] if path.startswith(home + "/") else path for path in paths if path)

    @Slot()
    def hideBalloon(self) -> None:
        self._balloon_timer.stop()
        if self._balloon:
            self._balloon = False
            self.balloonChanged.emit()

    def told_about_tray(self) -> bool:
        """Indica se a pessoa já foi avisada de que fechar a janela não encerra; só vale avisar uma vez."""
        told = self._options.value("told", False, type=bool)
        self._options.setValue("told", True)
        return told

    def shutdown(self) -> None:
        """Encerra o assistente; 'exited' avisa quando ele terminar."""
        self._exiting = True
        self.hideBalloon()
        if not self.engine.running:
            self.exited.emit()
            return
        self.engine.close()
        QTimer.singleShot(EXIT_MS, self.engine.kill)

    # ---- eventos do assistente

    def _card_text(self, delta: str) -> str:
        """
        Com um cartão à espera, o texto da resposta que repete o cartão some (o cartão entra no lugar dele). Um texto
        diferente (o modelo comentando o resumo) aparece abaixo do cartão. Devolve o que ainda deve ir para a conversa.
        """
        if not self._card:
            return delta
        text, seen = self._card["data"].get("text", ""), self._card["seen"] + delta
        if text.startswith(seen) and seen != text:
            self._card["seen"] = seen
            return ""
        self._show_card(feed_seen=False)
        return seen[len(text):] if seen.startswith(text) else seen

    def _show_card(self, feed_seen: bool = True) -> None:
        """Põe na conversa o cartão que esperava o texto da resposta."""
        card, self._card = self._card, None
        if not card:
            return
        self._conversation.add_card(card["kind"], card["data"])
        if feed_seen and card["seen"]:
            self._conversation.feed(card["seen"])

    def _on_event(self, message: Dict[str, Any]) -> None:
        kind = message.pop("type", "")
        quiet = message.pop("quiet", False)
        if self._card and kind not in ("text", "status", "reply", "agenda", "chart", "tool", "busy"):
            self._show_card()
        if kind == "status":
            self._on_status(message)
        elif kind == "text":
            self._set_answered(True)
            self._parts = self._parts or [""]
            self._parts[-1] += message["delta"]
            delta = self._card_text(message["delta"])
            if delta:
                self._conversation.feed(delta)
        elif kind in ("agenda", "chart"):
            self._show_card()
            self._card = {"kind": kind, "data": message, "seen": ""}
        elif kind == "reasoning":
            self._conversation.end_reply()
            self._conversation.add_reasoning(message["delta"])
        elif kind == "reasoning_end":
            self._conversation.end_reasoning(float(message.get("seconds", 0)))
        elif kind == "looking":
            self._set_looking(list(message.get("outputs", [])))
            QTimer.singleShot(int(float(message.get("seconds", 0.8)) * 1000), lambda: self._set_looking([]))
        elif kind == "state":
            self._state = message
            self.stateChanged.emit()
        elif kind == "busy":
            self._on_busy(message["value"], quiet)
        elif kind == "user":
            self._heard, self._parts = message["text"], []
            self._set_answered(False)
            self._ref = self._rating = ""
            self.answerRefChanged.emit()
            self._conversation.end_reply()
            self._conversation.add("user", message["text"], when=_moment(message.get("at")))
            self._update_balloon()
        elif kind == "reply":
            self._parts.append("")
            self._conversation.begin_reply(message["note"], when=_moment(message.get("at")))
        elif kind == "notice":
            if quiet:
                self._say(message["text"])
            else:
                self._conversation.end_reply()
                # Um aviso pode trazer uma ação: o botão manda o comando ("ref") com o nome dado ("detail")
                self._conversation.add("notice", message["text"], message.get("action_label", ""), message["style"],
                                       ref=message.get("action", ""))
                self._parts.append(message["text"])
                self._refresh_balloon()
        elif kind == "tool":
            self._conversation.end_reply()
            # Nome que o usuário conhece ("KTasks") e o que a ação faz ("Resumir o dia"), quando o assistente os envia
            about = " · ".join(filter(None, (message.get("action", ""), message["detail"])))
            detail = about + (f"\n{message['error']}" if message["error"] else "")
            self._conversation.add_tool(message.get("title") or message["name"], detail, message["ok"], message.get("icon", ""),
                                        message.get("image", ""))
        elif kind == "block":
            self._conversation.end_reply()
            self._conversation.add_block(message["text"])
            self._parts.append(f"```\n{message['text']}\n```")
            self._refresh_balloon()
        elif kind == "footer":
            self._conversation.end_reply()
            self._ref, self._rating = message.get("ref", ""), ""
            self.answerRefChanged.emit()
            # A resposta parou antes do fim: o rodapé mostra o botão de continuar
            more = "more" if message.get("more") else ""
            self._conversation.add("footer", message["text"], self._conversation.reply, style=more, ref=self._ref)
            if WEB_PREVIEW:
                rows = self._conversation._rows
                for idx in range(len(rows) - 2, -1, -1):
                    row = rows[idx]
                    if row.get("kind") in ("user", "header", "day"):
                        break
                    if row.get("kind") == "code" and (row.get("detail") or "").strip().lower() in ("html", "htm", "xhtml", "svg"):
                        self.openSidePreview(idx)
                        break
            self._refresh_balloon()
        elif kind == "rated":
            self._on_rated(message)
        elif kind == "ask":
            self._ask = message
            self.askChanged.emit()
            self.asked.emit(message["label"])
        elif kind == "ask_end":
            self._ask = {}
            self.askChanged.emit()
        elif kind == "details":
            self._details = message
            self.detailsChanged.emit()
        elif kind == "preview":
            self.linkPreview.emit(str(message.get("url") or ""), str(message.get("title") or ""),
                                  str(message.get("description") or ""), str(message.get("favicon") or ""))
        elif kind == "brain_key":
            self._brain_keys = {**self._brain_keys, message["provider"]: {"pending": False, "ok": message["ok"], "text": message["text"]}}
            self.brainKeysChanged.emit()  # A página do cérebro mostra o resultado ao lado da chave
        elif kind == "eyes":
            self._eyes = message
            self.eyesChanged.emit()
            if not message.get("on") and self._eyes_frame:
                self._eyes_frame = {}
                self.eyesFrameChanged.emit()
        elif kind == "eyes_frame":
            self._eyes_frame = message
            self.eyesFrameChanged.emit()
        elif kind == "today":
            self._today = message
            self.todayChanged.emit()
        elif kind == "completions":
            self.completions.emit(message["id"], message["items"])
        elif kind == "clear":
            self._conversation.clear()
            self._heard, self._parts = "", []
            self._set_answered(False)
            self._ref = self._rating = ""
            self.answerRefChanged.emit()
            self._refresh_balloon()
        elif kind == "forget":
            self.forgotten.emit()
        elif kind == "exit":
            self._exiting = True

    def _on_rated(self, message: Dict[str, Any]) -> None:
        if not message.get("saved", True):
            self._say("Não consegui salvar: só dá para avaliar respostas da conversa atual.")
            return
        self._conversation.set_rating(message["ref"], message["verdict"])
        if message["ref"] == self._ref:
            self._rating = message["verdict"]
            self._refresh_balloon()
        # Sem aviso de "avaliação salva": o botão marcado já mostra

    def _on_status(self, message: Dict[str, Any]) -> None:
        activity = {
            "kind": message["activity"], "label": message.get("label", ""), "reason": message.get("reason", ""),
            "speaking": message.get("speaking", False),
        }
        if activity["kind"] == "wake" and not self._busy:
            self._by_voice = True
        if activity != self._activity:
            self._activity = activity
            self.activityChanged.emit()
            self._update_balloon()
        if "levels" in message and (self.window_active or self._balloon):
            self._levels = message["levels"]
            self.levelsChanged.emit()

    def _on_busy(self, value: bool, quiet: bool) -> None:
        self._busy = value
        self.busyChanged.emit()
        if value:
            self._started = time.monotonic()
            self._dispatching = False
            self._dispatch_timer.stop()
            return
        self._conversation.end_reply()
        self._requested_listen = False
        # A próxima da fila só sai quando o assistente termina de verdade, voz incluída
        QTimer.singleShot(0, self._next_in_queue)
        if quiet:
            # Comando das telas de configuração: elas mostram o estado novo
            self.loadDetails()
            return
        if self._balloon:
            self.balloonChanged.emit()
            self._start_balloon_timer()
        elif self._answered and not self.window_active and time.monotonic() - self._started > 3:
            self.finished.emit(excerpt(self._conversation.reply))

    def _update_balloon(self) -> None:
        """Mostra o balão quando a conversa por voz acontece com a janela escondida."""
        kind = self._activity["kind"]
        listening = kind == "listening" and (self._state["wake"] or self._requested_listen or self._activity["speaking"])
        wanted = listening or (self._by_voice and kind in ("working", "speaking"))
        if wanted and self.showBalloon and not self.window_active:
            if listening and not self._balloon:
                self._heard, self._parts = "", []
                self._set_answered(False)
            if listening:
                self._typed = False
            self._balloon = True
            self._balloon_timer.stop()
        elif self._balloon and not self._busy and not self._typed and not self._balloon_timer.isActive():
            self._start_balloon_timer()
        self.balloonChanged.emit()

    def _refresh_balloon(self) -> None:
        if self._balloon:
            self.balloonChanged.emit()

    def _start_balloon_timer(self) -> None:
        """O balão fica mais tempo quando há mais para ler."""
        self._balloon_timer.start(BALLOON_MS + 45 * min(1500, sum(map(len, self._parts))))

    def _on_stopped(self) -> None:
        if self._exiting:
            self.exited.emit()
            return
        self._busy, self._ask, self._dispatching = False, {}, False
        self.clearQueue()
        self._activity = {"kind": "", "label": "", "reason": "", "speaking": False}
        # Uma chave em conferência não vai receber resposta
        self._brain_keys = {name: value for name, value in self._brain_keys.items() if not value.get("pending")}
        for changed in (self.busyChanged, self.askChanged, self.activityChanged, self.brainKeysChanged):
            changed.emit()
        self._conversation.end_reply()
        # Com uma pergunta sem resposta, o aviso oferece mandá-la de novo
        retry = self._heard if self._heard and not self._answered else ""
        self._conversation.add("notice", "O assistente parou de funcionar. Ele volta quando você enviar outra mensagem.",
                               "Tentar de novo" if retry else "", "error", ref=retry)


def _moment(value: Any) -> Optional[datetime]:
    """Data e hora de uma mensagem de conversa guardada; None (agora) para as novas ou se vier inválida."""
    try:
        return datetime.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _return_memory() -> None:
    """Devolve ao sistema o que a interface ocupava; sem isto a biblioteca C guarda as páginas para reutilizar."""
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (OSError, AttributeError):
        # Só existe na glibc
        pass


def _autostart_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "kepler.desktop"


def _tint_svg_icon(path: Path, color: QColor, alpha: float = 1.0) -> QIcon:
    """Renderiza um SVG monocromático na cor informada para garantir contraste em temas claros e escuros."""
    base_icon = QIcon(str(path))
    icon = QIcon()
    for size in (16, 22, 24, 32, 48, 64):
        src = base_icon.pixmap(size, size)
        if src.isNull():
            continue
        tinted = QPixmap(src.size())
        tinted.fill(Qt.GlobalColor.transparent)
        painter = QPainter(tinted)
        painter.setOpacity(alpha)
        painter.drawPixmap(0, 0, src)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(tinted.rect(), color)
        painter.end()
        icon.addPixmap(tinted)
    return icon if not icon.isNull() else base_icon


def _icon(name: str) -> QIcon:
    path = ICONS / f"{name}.svg"
    if name == "kepler":
        # Usa sempre o ícone novo das pastas themes/ (breeze para temas Breeze, oxygen para os demais)
        theme = (QIcon.themeName() or "").lower()
        if "breeze" in theme:
            candidates = (
                "themes/breeze/apps/16/kepler.png",
                "themes/breeze/apps/22/kepler.png",
                "themes/breeze/apps/32/kepler.png",
                "themes/breeze/apps/48/kepler.png",
            )
        else:
            candidates = (
                "themes/oxygen/16x16/apps/kepler.png",
                "themes/oxygen/22x22/apps/kepler.png",
                "themes/oxygen/32x32/apps/kepler.png",
                "themes/oxygen/48x48/apps/kepler.png",
                "themes/oxygen/64x64/apps/kepler.png",
                "themes/oxygen/128x128/apps/kepler.png",
                "themes/oxygen/256x256/apps/kepler.png",
            )
        icon = QIcon()
        for rel in candidates:
            p = ICONS / rel
            if p.exists():
                icon.addFile(str(p))
        if not icon.isNull():
            return icon
    if name.startswith("kepler-tray") and path.exists():
        # Colorimos pela paleta ativa garantindo alto contraste no painel escuro:
        # no estado ativo, clareia o Highlight se ele for escuro demais (ex.: #227a9f).
        palette = QGuiApplication.palette()
        if name == "kepler-tray-active":
            accent = palette.color(QPalette.ColorRole.Highlight)
            if palette.color(QPalette.ColorRole.Window).lightness() < 128 and accent.lightness() < 150:
                accent = accent.lighter(165)
            return _tint_svg_icon(path, accent, 1.0)
        fg = palette.color(QPalette.ColorRole.WindowText)
        if palette.color(QPalette.ColorRole.Window).lightness() < 128 and fg.lightness() < 180:
            fg = QColor("#f1eced")
        alpha = 0.78 if name == "kepler-tray-off" else 1.0
        return _tint_svg_icon(path, fg, alpha)
    # Pelo nome, o Plasma ajusta as cores ao painel; o arquivo serve para quando os ícones não foram instalados
    return QIcon.fromTheme(name) if QIcon.hasThemeIcon(name) else QIcon(str(path))


class ResourceMonitor(QObject):
    """
    Vigia leve de memória, swap e CPU da máquina, lido de /proc (sem depender de
    bibliotecas extras no Python do sistema).

    Informa o consumo na barra lateral e levanta um aviso quando a memória
    aperta — esta máquina tem pouca RAM, e o excesso de uso traz lentidão e
    travamentos. Só mede enquanto a janela está à vista, para não gastar CPU à toa.
    O aviso é um estado, não um evento: a cor na barra lateral e, no aperto forte,
    uma faixa no alto da conversa, que some quando a memória volta ao normal.
    """

    changed = Signal()

    # Limiares pela memória DISPONÍVEL (o que mais importa aqui) e pelo swap em uso
    AVAIL_WARN = 15.0
    AVAIL_HIGH = 7.0
    SWAP_WARN = 25
    SWAP_HIGH = 55
    # Folga para voltar ao nível de baixo, e quantas leituras (de 2 s) seguidas confirmam uma mudança
    AVAIL_MARGIN = 3.0
    SWAP_MARGIN = 8
    STEADY_SAMPLES = 4

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._ram_percent = 0
        self._ram_used_gib = 0.0
        self._ram_total_gib = 0.0
        self._swap_percent = 0
        self._cpu_percent = 0
        self._level = "ok"  # ok | warn | high
        self._pending, self._streak, self._sampled = "ok", 0, False
        self._prev_cpu: Optional[tuple] = None
        self._timer = QTimer(self, interval=2000)
        self._timer.timeout.connect(self._sample)
        self._sample()

    @Slot()
    def start(self) -> None:
        if not self._timer.isActive():
            self._prev_cpu = None
            self._sample()
            self._timer.start()

    @Slot()
    def stop(self) -> None:
        self._timer.stop()

    def _read_meminfo(self) -> Optional[Dict[str, int]]:
        info: Dict[str, int] = {}
        try:
            with open("/proc/meminfo", "r", encoding="ascii", errors="ignore") as handle:
                for line in handle:
                    name, _, rest = line.partition(":")
                    fields = rest.split()
                    if fields:
                        try:
                            info[name.strip()] = int(fields[0])  # em kB
                        except ValueError:
                            pass
        except OSError:
            return None
        return info or None

    def _read_cpu(self) -> Optional[tuple]:
        try:
            with open("/proc/stat", "r", encoding="ascii", errors="ignore") as handle:
                line = handle.readline()
        except OSError:
            return None
        if not line.startswith("cpu "):
            return None
        try:
            fields = [int(value) for value in line.split()[1:]]
        except ValueError:
            return None
        if len(fields) < 4:
            return None
        idle = fields[3] + (fields[4] if len(fields) > 4 else 0)  # idle + iowait
        return idle, sum(fields)

    def _sample(self) -> None:
        avail_pct = 100.0
        mem = self._read_meminfo()
        if mem:
            total = mem.get("MemTotal", 0)
            available = mem.get("MemAvailable", mem.get("MemFree", 0))
            if total > 0:
                used = max(total - available, 0)
                self._ram_total_gib = total / 1024 / 1024
                self._ram_used_gib = used / 1024 / 1024
                self._ram_percent = int(round(used * 100 / total))
                avail_pct = available * 100 / total
            swap_total = mem.get("SwapTotal", 0)
            swap_free = mem.get("SwapFree", 0)
            self._swap_percent = int(round((swap_total - swap_free) * 100 / swap_total)) if swap_total > 0 else 0

        cpu = self._read_cpu()
        if cpu and self._prev_cpu:
            idle_delta = cpu[0] - self._prev_cpu[0]
            total_delta = cpu[1] - self._prev_cpu[1]
            if total_delta > 0:
                self._cpu_percent = max(0, min(100, int(round((total_delta - idle_delta) * 100 / total_delta))))
        if cpu:
            self._prev_cpu = cpu

        candidate = self._candidate(avail_pct, self._swap_percent)
        # O nível só muda depois de algumas leituras seguidas iguais: perto de um limite, a memória sobe e desce a
        # cada leitura, e cada vaivém virava um aviso novo na tela
        self._streak = self._streak + 1 if candidate == self._pending else 1
        self._pending = candidate
        if candidate != self._level and (self._streak >= self.STEADY_SAMPLES or not self._sampled):
            self._level = candidate
        self._sampled = True

        self.changed.emit()

    def _candidate(self, avail_pct: float, swap_pct: int) -> str:
        """O nível pela leitura atual, com folga para descer: sair do aperto pede margem acima do limite que levou a ele."""
        rank = {"ok": 0, "warn": 1, "high": 2}[self._level]
        margin_avail, margin_swap = self.AVAIL_MARGIN, self.SWAP_MARGIN
        if avail_pct < self.AVAIL_HIGH or swap_pct >= self.SWAP_HIGH:
            return "high"
        if rank >= 2 and (avail_pct < self.AVAIL_HIGH + margin_avail or swap_pct >= self.SWAP_HIGH - margin_swap):
            return "high"
        if avail_pct < self.AVAIL_WARN or swap_pct >= self.SWAP_WARN:
            return "warn"
        if rank >= 1 and (avail_pct < self.AVAIL_WARN + margin_avail or swap_pct >= self.SWAP_WARN - margin_swap):
            return "warn"
        return "ok"

    @Property(int, notify=changed)
    def ramPercent(self) -> int:
        return self._ram_percent

    @Property(float, notify=changed)
    def ramUsedGiB(self) -> float:
        return round(self._ram_used_gib, 1)

    @Property(float, notify=changed)
    def ramTotalGiB(self) -> float:
        return round(self._ram_total_gib, 1)

    @Property(int, notify=changed)
    def swapPercent(self) -> int:
        return self._swap_percent

    @Property(int, notify=changed)
    def cpuPercent(self) -> int:
        return self._cpu_percent

    @Property(str, notify=changed)
    def level(self) -> str:
        return self._level

    @Property(str, notify=changed)
    def summary(self) -> str:
        parts = [f"Memória {self._ram_percent}% ({self._ram_used_gib:.1f}/{self._ram_total_gib:.1f} GiB)"]
        parts.append(f"CPU {self._cpu_percent}%")
        if self._swap_percent:
            parts.append(f"swap {self._swap_percent}%")
        return " · ".join(parts)

    @Property(str, notify=changed)
    def warning(self) -> str:
        if self._level == "high":
            return "A memória da máquina está quase no limite. Fechar outros aplicativos evita travamentos e lentidão."
        if self._level == "warn":
            return "A memória da máquina está ficando cheia."
        return ""


class Desktop(QObject):
    """Janela, bandeja e a ligação entre elas e o assistente."""

    def __init__(self, app: QApplication, backend: Backend) -> None:
        super().__init__()
        self._app = app
        self.backend = backend
        self.resources = ResourceMonitor(self)
        self._qml: Optional[QQmlApplicationEngine] = None
        self._windows: Dict[str, Any] = {}
        self._release = QTimer(self, singleShot=True, interval=RELEASE_MS)
        self._release.timeout.connect(self._release_interface)
        self._notifications: Set[QProcess] = set()
        self._tray = self._build_tray()
        backend.stateChanged.connect(self._update_tray)
        backend.activityChanged.connect(self._update_tray)
        backend.eyesChanged.connect(self._update_tray)
        backend.balloonChanged.connect(self._on_balloon)
        backend.lookingChanged.connect(lambda: backend.looking and self._load("Look"))
        backend.asked.connect(self._on_ask)
        backend.openWindow.connect(self.show)
        backend.finished.connect(self._notify)
        backend.exited.connect(app.quit)
        self._update_tray()

    # ---- janela

    def _load(self, name: str) -> Any:
        """Cria uma das janelas (Main ou Balloon), se ela ainda não existir."""
        self._release.stop()
        if self._qml is None:
            self._qml = QQmlApplicationEngine()
            self._qml.rootContext().setContextProperty("backend", self.backend)
            self._qml.rootContext().setContextProperty("machine", self.resources)
            self._qml.rootContext().setContextProperty("qtVersion", qVersion())
        if name not in self._windows:
            before = len(self._qml.rootObjects())
            self._qml.load(QUrl.fromLocalFile(str(QML / f"{name}.qml")))
            created = self._qml.rootObjects()[before:]
            self._windows[name] = created[0] if created else None
        return self._windows[name]

    @property
    def _window(self) -> Any:
        return self._windows.get("Main")

    def show(self, page: str = "") -> None:
        """Mostra a janela, opcionalmente em uma das páginas."""
        if self._window is None:
            if self._load("Main") is None:
                message = "A janela não abriu. Confira se o Kirigami e o Kirigami Addons estão instalados."
                self._notify(message)
                print(message, file=sys.stderr)
                return
            self._window.activeChanged.connect(self._track)
            self._window.visibleChanged.connect(self._track)
        self._window.show()
        self._window.raise_()
        self._window.requestActivate()
        self.resources.start()
        self.backend.hideBalloon()
        self.backend.wakeModel()
        if page:
            self.backend.openPage.emit(page)

    def toggle(self) -> None:
        if self._window is not None and self._window.isVisible() and self._window.isActive():
            self._window.hide()
        else:
            self.show()

    def _track(self) -> None:
        if self._window is None:
            return
        self.backend.window_active = self._window.isVisible() and self._window.isActive()
        if self._window.isVisible():
            self._release.stop()
            self.resources.start()
            return
        self.resources.stop()
        if not self.backend.keepInTray or self._tray is None:
            self.quit()
        else:
            self._release.start()
            if not self.backend.told_about_tray():
                self._notify("Continuo aqui na bandeja. Para encerrar, use Sair no meu ícone.")

    def _on_balloon(self) -> None:
        if self.backend.balloon:
            if "Balloon" not in self._windows and self._load("Balloon") is None:
                # Sem o LayerShellQt não há balão; a resposta aparece na janela
                self.show()
        elif self._qml is not None and not (self._window and self._window.isVisible()) and not self._release.isActive():
            self._release.start()

    def _release_interface(self) -> None:
        """Escondida há algum tempo: devolve a memória. A conversa continua no modelo e reaparece ao abrir."""
        if self._qml is None or self.backend.balloon or self.backend.ask or (self._window and self._window.isVisible()):
            return
        qml, self._qml, self._windows = self._qml, None, {}
        self.backend.window_active = False
        qml.destroyed.connect(lambda: QTimer.singleShot(500, _return_memory))
        qml.deleteLater()

    # ---- bandeja

    def _build_tray(self) -> Optional[QSystemTrayIcon]:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QSystemTrayIcon(_icon("kepler-tray"), self)
        menu = QMenu()
        self._open_action = menu.addAction(QIcon.fromTheme("window"), "Abrir o Kepler", self.show)
        self._talk_action = menu.addAction(QIcon.fromTheme("audio-input-microphone"), "Falar agora", self._talk)
        menu.addSeparator()
        self._wake_action = menu.addAction("Esperar eu chamar")
        self._wake_action.setCheckable(True)
        self._wake_action.triggered.connect(lambda on: self.backend.command(f"/wake {'on' if on else 'off'}"))
        self._offline_action = menu.addAction("Trabalhar sem internet")
        self._offline_action.setCheckable(True)
        self._offline_action.triggered.connect(lambda on: self.backend.command("/offline" if on else "/online"))
        modes = menu.addMenu(QIcon.fromTheme("dialog-messages"), "Modo")
        group = QActionGroup(menu)
        self._mode_actions = {}
        for mode, label in (("texto", "Texto: digitar e ler"), ("hibrido", "Híbrido: digitar e ouvir"), ("voz", "Voz: falar e ouvir")):
            action = modes.addAction(label)
            action.setCheckable(True)
            action.triggered.connect(lambda _, name=mode: self.backend.command(f"/{name}"))
            group.addAction(action)
            self._mode_actions[mode] = action
        menu.addSeparator()
        menu.addAction(QIcon.fromTheme("preferences-plugin"), "Habilidades", lambda: self.show("skills"))
        menu.addAction(QIcon.fromTheme("configure"), "Configurações", lambda: self.show("settings"))
        menu.addSeparator()
        menu.addAction(QIcon.fromTheme("application-exit"), "Sair", self.quit)
        self._menu = menu
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray)
        tray.messageClicked.connect(self.show)
        tray.show()
        return tray

    def _on_tray(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle()
        elif reason == QSystemTrayIcon.ActivationReason.MiddleClick:
            self._talk()

    def _talk(self) -> None:
        if self.backend.busy or self.backend.activity["kind"] in ("listening", "speaking"):
            self.backend.stop()
        else:
            self.backend.listen()

    def _update_tray(self) -> None:
        if self._tray is None:
            return
        state, kind = self.backend.state, self.backend.activity["kind"]
        active = kind in ("listening", "speaking", "working")
        icon = "kepler-tray-active" if active else "kepler-tray" if state["wake"] else "kepler-tray-off"
        if icon != self._tray.property("shown"):
            self._tray.setProperty("shown", icon)
            self._tray.setIcon(_icon(icon))
        text = {"listening": "Ouvindo", "speaking": "Falando", "working": "Pensando"}.get(
            kind, f"Esperando você dizer \"{state.get('wake_word', 'Kepler')}\"" if state["wake"] else "Pronto")
        eyes = self.backend.eyes
        eyes = (" · olhos pausados" if eyes.get("paused") else " · olhos ligados") if eyes.get("on") else ""
        self._tray.setToolTip(f"{state['name']}: {text}{eyes}")
        self._talk_action.setText("Parar" if active else "Falar agora")
        self._wake_action.setText(f"Esperar eu chamar \"{state.get('wake_word', 'Kepler')}\"")
        self._wake_action.setChecked(state["wake"])
        self._offline_action.setChecked(state["offline"])
        self._mode_actions[state["mode"]].setChecked(True)

    def _notify(self, text: str) -> None:
        """
        Notificação com o nome, o ícone e o atalho do Kepler, e um botão para abrir a janela. Sem o "desktop-entry",
        o Plasma não reconhece quem notificou e mostra um ícone de documento vazio.
        """
        if not text:
            return
        name = self.backend.state.get("name") or "Kepler"
        program = shutil.which("notify-send")
        if program is None:
            if self._tray is not None:
                self._tray.showMessage(name, text, _icon("kepler"))
            return
        icon = APP_ID if QIcon.hasThemeIcon(APP_ID) else str(ICONS / "themes/breeze/apps/48/kepler.png")
        process = QProcess(self)
        # Com um botão, o notify-send espera a escolha e a escreve na saída
        process.finished.connect(lambda *_: self._notification_closed(process))
        process.start(program, ["--app-name", name, "--icon", icon, "--hint", f"string:desktop-entry:{APP_ID}",
                                "--action", "open=Abrir", "--", name, text])
        self._notifications.add(process)

    def _notification_closed(self, process: QProcess) -> None:
        self._notifications.discard(process)
        if bytes(process.readAllStandardOutput()).decode(errors="replace").strip() == "open":
            self.show()
        process.deleteLater()

    def _on_ask(self, label: str) -> None:
        """Uma autorização precisa ser vista: traz a janela para a frente."""
        if not self.backend.window_active:
            self._notify(f"Preciso da sua autorização: {label}")
            self.show()

    def quit(self) -> None:
        if self._window is not None:
            self._window.blockSignals(True)
            self._window.hide()
        if self._tray is not None:
            self._tray.hide()
        self.backend.shutdown()

    # ---- pedidos de outra execução

    def handle(self, request: Dict[str, Any]) -> None:
        """Atende às opções da linha de comando, desta ou de uma segunda execução."""
        token = request.get("token")
        if token:
            # Sem isto o Wayland não deixa a janela vir para a frente
            os.environ["XDG_ACTIVATION_TOKEN"] = str(token)
        action = request.get("action")
        if action == "listen":
            self.backend.listen()
        elif action == "ask":
            self.backend.askInBalloon(str(request.get("text") or ""))
            return
        elif action == "toggle":
            self.toggle()
        elif action == "new":
            self.backend.newConversation()
            self.show()
        elif action == "quit":
            self.quit()
        elif action in ("skills", "settings"):
            self.show(action)
        elif action != "tray" or self._tray is None:
            self.show()
        if request.get("text"):
            self.backend.send(str(request["text"]))


def parse_args() -> Dict[str, Any]:
    """Interpreta a linha de comando como um pedido à janela."""
    parser = argparse.ArgumentParser(prog="kepler --desktop", description="Kepler em uma janela do KDE Plasma")
    parser.add_argument("pergunta", nargs="*", help="abre a janela e já envia esta mensagem")
    parser.add_argument("-V", "--versao", "--version", action="version", version=f"Kepler {version.full()} · Qt {qVersion()}")
    options = parser.add_mutually_exclusive_group()
    for name, text in (
        ("tray", "inicia só na bandeja"), ("ask", "responde à pergunta em um balão, sem abrir a janela"), ("listen", "ouve uma mensagem pelo microfone"), ("toggle", "mostra ou esconde a janela"),
        ("new", "começa uma conversa nova"), ("skills", "abre as habilidades"), ("settings", "abre as configurações"), ("quit", "encerra"),
    ):
        options.add_argument(f"--{name}", dest="action", action="store_const", const=name, help=text)
    args = parser.parse_args()
    return {"action": args.action or "show", "text": " ".join(args.pergunta), "token": os.environ.pop("XDG_ACTIVATION_TOKEN", "")}


def send_to_running(address: str, request: Dict[str, Any]) -> bool:
    """Entrega o pedido à janela que já estiver aberta."""
    socket = QLocalSocket()
    socket.connectToServer(address)
    if not socket.waitForConnected(500):
        return False
    socket.write(json.dumps(request, ensure_ascii=False).encode() + b"\n")
    socket.waitForBytesWritten(1000)
    socket.disconnectFromServer()
    return True


def serve(address: str, desktop: Desktop) -> QLocalServer:
    """Recebe os pedidos das próximas execuções. O endereço fica na pasta privada da sessão do usuário."""
    server = QLocalServer(desktop)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def accept() -> None:
        socket = server.nextPendingConnection()

        def read() -> None:
            # Limita o tamanho da linha para um processo local não esgotar a memória com um pedido gigante
            if socket.bytesAvailable() > 64 * 1024:
                socket.abort()
                return
            if not socket.canReadLine():
                return
            try:
                request = json.loads(bytes(socket.readLine()))
            except ValueError:
                return
            if isinstance(request, dict):
                desktop.handle(request)

        socket.readyRead.connect(read)
        socket.disconnected.connect(socket.deleteLater)
        read()

    server.newConnection.connect(accept)
    if not server.listen(address):
        QLocalServer.removeServer(address)
        server.listen(address)
    return server


def main() -> None:
    """Abre a janela, ou repassa o pedido à que já está aberta."""
    request = parse_args()
    address = str(Path(os.environ.get("XDG_RUNTIME_DIR") or Path.home()) / "kepler-desktop.sock")
    if send_to_running(address, request):
        return
    if request["action"] == "quit":
        return
    if "QT_QUICK_CONTROLS_STYLE" not in os.environ:
        QQuickStyle.setStyle("org.kde.desktop")
    if QtWebEngineQuick is not None:
        QtWebEngineQuick.initialize()
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName("Kepler")
    app.setApplicationVersion(version.short())
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(_icon("kepler"))
    app.setQuitOnLastWindowClosed(False)
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, signal.SIG_DFL)

    backend = Backend()
    desktop = Desktop(app, backend)
    server = serve(address, desktop)
    runner = krunner.serve(desktop.handle)
    backend.engine.start()
    desktop.handle(request)
    code = app.exec()
    server.close()
    del runner
    # Encerra sem desmontar os objetos do Qt em ordem arbitrária, o que pode falhar na saída do Python
    sys.stdout.flush()
    os._exit(code)


if __name__ == "__main__":
    main()
