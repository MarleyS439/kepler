"""
Conexão com o Nextcloud: autorização pelo navegador e acesso às tarefas e aos calendários por CalDAV.

O assistente nunca vê a senha do usuário. O Nextcloud gera uma senha de aplicativo, que fica em um arquivo
legível só pelo dono e pode ser revogada em Configurações → Segurança.
"""

import configparser
import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import quote, urlparse
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import requests

from config import config
from config.paths import BASE_DIR
from skills.guardrails import resolve_public_host

ACCOUNT_FILE = BASE_DIR / "nextcloud.json"
TIMEOUT = (6, 25)
AUTHORIZATION_SECONDS = 300
MAX_RESPONSE = 8 * 1024 * 1024

_DAV, _CAL = "{DAV:}", "{urn:ietf:params:xml:ns:caldav}"
_XMLNS = 'xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"'


class NextcloudError(Exception):
    """Falha com mensagem pronta para o usuário."""


@dataclass
class Account:
    """Conta conectada e as listas escolhidas."""

    server: str
    user: str
    password: str
    home: str = ""
    tasks: str = ""
    agenda: str = ""


@dataclass
class Collection:
    """Lista de tarefas ou calendário."""

    path: str
    name: str
    tasks: bool
    events: bool
    writable: bool


@dataclass
class Item:
    """Tarefa ou evento lido do servidor."""

    title: str
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    all_day: bool = False
    path: str = ""
    etag: str = ""
    raw: str = ""
    uid: str = ""
    repeats: bool = False


# ---- conta

def load_account() -> Optional[Account]:
    """Conta salva, ou None se o usuário ainda não conectou."""
    try:
        return Account(**json.loads(ACCOUNT_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def save_account(account: Account) -> None:
    """Grava a conta em um arquivo que só o dono lê, desde a criação."""
    ACCOUNT_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ACCOUNT_FILE.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        json.dump(asdict(account), file, ensure_ascii=False, indent=2)
    tmp.replace(ACCOUNT_FILE)


def desktop_server() -> str:
    """Endereço usado pelo cliente oficial instalado neste computador. Só o endereço é lido."""
    parser = configparser.RawConfigParser(strict=False)
    try:
        parser.read(Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "Nextcloud/nextcloud.cfg", encoding="utf-8")
        return next((v.strip() for k, v in parser.items("Accounts") if re.fullmatch(r"\d+\\url", k)), "")
    except (configparser.Error, OSError, UnicodeDecodeError):
        return ""


def clean_server(address: str) -> str:
    """
    Valida o endereço digitado.

    Raises:
        NextcloudError: Endereço inválido, ou sem criptografia fora da rede local.
    """
    address = address.strip().rstrip("/")
    address = re.sub(r"/(?:index\.php|apps|login|remote\.php)(?:/.*)?$", "", address)
    if "://" not in address:
        address = f"https://{address}"
    parsed = urlparse(address)
    if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username or parsed.query or re.search(r"\s", address):
        raise NextcloudError("Esse endereço não parece válido. Use algo como https://nuvem.exemplo.com")
    if parsed.scheme == "http":
        try:
            resolve_public_host(parsed.hostname)
        except ValueError:
            return address
        raise NextcloudError("Esse endereço não usa https, e sua senha iria aberta pela internet. Use https://")
    return address


def _same_host(url: str, server: str) -> bool:
    a, b = urlparse(url), urlparse(server)
    return (a.scheme, a.hostname, a.port) == (b.scheme, b.hostname, b.port)


def start_login(server: str) -> Tuple[str, str, str]:
    """
    Pede uma autorização ao servidor (Login Flow v2).

    Returns:
        Página que o usuário abre para autorizar, endereço a consultar e o código da consulta.
    """
    try:
        # O nome enviado aqui é o que aparece na lista de dispositivos da conta
        response = requests.post(f"{server}/index.php/login/v2", headers={"User-Agent": config.DEFAULT_NAME}, timeout=TIMEOUT, allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        page, endpoint, token = data["login"], data["poll"]["endpoint"], data["poll"]["token"]
    except (requests.exceptions.RequestException, ValueError, KeyError, TypeError):
        raise NextcloudError(f"Não encontrei um Nextcloud em {server}. Confira o endereço.") from None
    if not (_same_host(page, server) and _same_host(endpoint, server)):
        raise NextcloudError("O servidor indicou uma página de outro endereço, e por segurança não abri. Use o endereço principal dele.")
    return page, endpoint, token


def wait_login(server: str, endpoint: str, token: str) -> Account:
    """Espera o usuário autorizar no navegador e devolve a conta, já conferida."""
    deadline = time.monotonic() + AUTHORIZATION_SECONDS
    while time.monotonic() < deadline:
        try:
            response = requests.post(endpoint, data={"token": token}, timeout=TIMEOUT, allow_redirects=False)
            if response.status_code == 200:
                data = response.json()
                account = Account(server, data["loginName"], data["appPassword"])
                client = Client(account)
                account.home = client.find_home()
                return account
        except requests.exceptions.RequestException:
            # Uma falha passageira da rede não pode perder a autorização
            pass
        except (ValueError, KeyError, TypeError):
            raise NextcloudError("O Nextcloud respondeu de um jeito inesperado à autorização.") from None
        time.sleep(2)
    raise NextcloudError("A autorização não chegou em 5 minutos. Use /nextcloud para tentar de novo.")


def disconnect(account: Account) -> bool:
    """Apaga a conta local e revoga a senha no servidor. Devolve False se a revogação não foi confirmada."""
    ACCOUNT_FILE.unlink(missing_ok=True)
    try:
        response = requests.delete(
            f"{account.server}/ocs/v2.php/core/apppassword", auth=(account.user, account.password),
            headers={"OCS-APIRequest": "true"}, timeout=TIMEOUT, allow_redirects=False,
        )
        return response.ok
    except requests.exceptions.RequestException:
        return False


# ---- iCalendar

def _escape(text: str) -> str:
    text = "".join(c for c in text if c.isprintable() or c == "\n")
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _unescape(text: str) -> str:
    return re.sub(r"\\([\;,nN])", lambda m: " " if m[1] in "nN" else m[1], text)


def _fold_line(line: str) -> str:
    """Quebra a linha em blocos de até 75 bytes, sem partir um caractere, como o formato exige."""
    blocks, current, size = [], "", 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 74:
            blocks.append(current)
            current, size = "", 0
        current += char
        size += width
    return "\r\n ".join([*blocks, current])


def _document(lines: List[str]) -> str:
    return "\r\n".join(_fold_line(line) for line in lines) + "\r\n"


def _utc(moment: datetime) -> str:
    # Uma data sem fuso é interpretada no fuso do computador, com a regra que vale naquele dia
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _component(kind: str, uid: str, title: str, extra: List[str]) -> str:
    now = _utc(datetime.now())
    return _document([
        "BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//{config.DEFAULT_NAME}//PT", f"BEGIN:{kind}", f"UID:{uid}", f"DTSTAMP:{now}", f"CREATED:{now}",
        f"SUMMARY:{_escape(title)}", *extra, f"END:{kind}", "END:VCALENDAR",
    ])


def _unfold(text: str) -> List[str]:
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def _parse_moment(params: str, value: str) -> Tuple[Optional[datetime], bool]:
    """Converte uma data do iCalendar para o horário local. O segundo valor indica dia inteiro."""
    try:
        if re.fullmatch(r"\d{8}", value):
            return datetime.strptime(value, "%Y%m%d"), True
        moment = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
    except ValueError:
        return None, False
    zone = re.search(r'TZID="?([^";:]+)', params)
    if value.endswith("Z"):
        moment = moment.replace(tzinfo=timezone.utc)
    elif zone:
        try:
            moment = moment.replace(tzinfo=ZoneInfo(zone[1]))
        except (KeyError, ValueError, OSError):
            return moment, False
    else:
        return moment, False
    return moment.astimezone().replace(tzinfo=None), False


def parse_items(text: str, kind: str) -> Iterator[Item]:
    """Lê os eventos (VEVENT) ou as tarefas (VTODO) de um arquivo iCalendar."""
    item: Optional[Item] = None
    depth = 0
    for line in _unfold(text):
        head, _, value = line.partition(":")
        # O ':' dentro de um parâmetro entre aspas não separa o valor
        while head.count('"') % 2 and value:
            more, _, value = value.partition(":")
            head += ":" + more
        name, _, params = head.partition(";")
        name = name.upper()
        if name == "BEGIN":
            if value.upper() == kind:
                item, depth = Item("", raw=text), 0
            elif item:
                depth += 1
        elif name == "END":
            if item and value.upper() == kind:
                yield item
                item = None
            elif item:
                depth -= 1
        elif item and depth == 0:
            if name == "SUMMARY":
                item.title = _unescape(value).strip()
            elif name == "UID":
                item.uid = value
            elif name in ("DTSTART", "DUE"):
                if name == "DUE" or kind == "VEVENT":
                    item.start, item.all_day = _parse_moment(params, value)
            elif name == "DTEND":
                item.end = _parse_moment(params, value)[0]
            elif name in ("RRULE", "RDATE"):
                item.repeats = True


# ---- servidor

class Client:
    """Operações na conta. Só fala com o servidor configurado e não segue redirecionamentos."""

    def __init__(self, account: Account) -> None:
        self.account = account
        self._session = requests.Session()
        self._session.auth = (account.user, account.password)
        self._session.headers["User-Agent"] = config.DEFAULT_NAME

    def _request(self, method: str, path: str, body: str = "", ok: Tuple[int, ...] = (200, 201, 204, 207), **headers: str) -> requests.Response:
        # Os caminhos vêm do servidor: só a parte do caminho é usada, para a senha não ir a outro endereço
        server = urlparse(self.account.server)
        url = f"{server.scheme}://{server.netloc}{urlparse(path).path}"
        try:
            with self._session.request(
                method, url, data=body.encode("utf-8") or None, timeout=TIMEOUT, allow_redirects=False, stream=True,
                headers={"Content-Type": "application/xml; charset=utf-8", **{k.replace("_", "-"): v for k, v in headers.items()}},
            ) as response:
                content = b""
                for block in response.iter_content(65536):
                    content += block
                    if len(content) > MAX_RESPONSE:
                        raise NextcloudError("O Nextcloud devolveu dados demais. Peça um período menor.")
                response._content = content
        except requests.exceptions.SSLError:
            raise NextcloudError("O certificado de segurança do Nextcloud não é válido.") from None
        except requests.exceptions.RequestException:
            raise NextcloudError("O Nextcloud não respondeu. Confira a internet e tente de novo.") from None
        if response.status_code == 401:
            raise NextcloudError("O Nextcloud recusou o acesso. Conecte de novo com /nextcloud.")
        if response.status_code not in ok:
            reasons = {403: "sem permissão nessa lista", 404: "a lista não existe mais", 412: "o item mudou no servidor enquanto isso", 507: "sem espaço na conta"}
            raise NextcloudError(f"O Nextcloud recusou o pedido: {reasons.get(response.status_code, f'código {response.status_code}')}.")
        return response

    def _xml(self, method: str, path: str, body: str, depth: str) -> List[ElementTree.Element]:
        response = self._request(method, path, f'<?xml version="1.0" encoding="utf-8"?>{body}', ok=(207,), Depth=depth)
        try:
            return ElementTree.fromstring(response.content).findall(f"{_DAV}response")
        except ElementTree.ParseError:
            raise NextcloudError("O Nextcloud devolveu uma resposta ilegível.") from None

    def find_home(self) -> str:
        """Descobre a pasta de calendários. O nome de login pode ser um e-mail, diferente do usuário interno."""
        base = urlparse(self.account.server).path
        found = self._xml("PROPFIND", f"{base}/remote.php/dav/", f"<d:propfind {_XMLNS}><d:prop><d:current-user-principal/></d:prop></d:propfind>", "0")
        principal = next((e.text for r in found for e in r.iterfind(f".//{_DAV}current-user-principal/{_DAV}href") if e.text), None)
        if principal:
            found = self._xml("PROPFIND", principal, f"<d:propfind {_XMLNS}><d:prop><c:calendar-home-set/></d:prop></d:propfind>", "0")
            home = next((e.text for r in found for e in r.iterfind(f".//{_CAL}calendar-home-set/{_DAV}href") if e.text), None)
            if home:
                return home
        return f"{base}/remote.php/dav/calendars/{quote(self.account.user)}/"

    def collections(self) -> List[Collection]:
        """Listas de tarefas e calendários da conta."""
        body = (
            f"<d:propfind {_XMLNS}><d:prop><d:displayname/><d:resourcetype/><c:supported-calendar-component-set/>"
            "<d:current-user-privilege-set/></d:prop></d:propfind>"
        )
        result = []
        for response in self._xml("PROPFIND", self.account.home, body, "1"):
            if response.find(f".//{_DAV}resourcetype/{_CAL}calendar") is None:
                continue
            path = response.findtext(f"{_DAV}href") or ""
            kinds = {e.get("name", "").upper() for e in response.iter(f"{_CAL}comp")}
            privileges = {e.tag.removeprefix(_DAV) for p in response.iter(f"{_DAV}privilege") for e in p}
            result.append(Collection(
                path, (response.findtext(f".//{_DAV}displayname") or path.rstrip("/").rsplit("/", 1)[-1]).strip(),
                not kinds or "VTODO" in kinds, not kinds or "VEVENT" in kinds, not privileges or bool(privileges & {"all", "write", "bind", "write-content"}),
            ))
        return result

    def add_task(self, collection: Collection, title: str, due: Optional[datetime], all_day: bool, remind: bool) -> None:
        """Cria uma tarefa, com prazo e aviso opcionais."""
        extra = ["STATUS:NEEDS-ACTION"]
        if due:
            extra.append(f"DUE;VALUE=DATE:{due:%Y%m%d}" if all_day else f"DUE:{_utc(due)}")
            if remind and not all_day:
                extra += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_escape(title)}", "TRIGGER;RELATED=END:PT0S", "END:VALARM"]
        self._create(collection, "VTODO", title, extra)

    def add_event(self, collection: Collection, title: str, start: datetime, end: Optional[datetime], all_day: bool) -> None:
        """Cria um evento. Sem fim, dura uma hora."""
        if all_day:
            extra = [f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{start + timedelta(days=1):%Y%m%d}"]
        else:
            extra = [f"DTSTART:{_utc(start)}", f"DTEND:{_utc(end or start + timedelta(hours=1))}"]
        self._create(collection, "VEVENT", title, extra)

    def _create(self, collection: Collection, kind: str, title: str, extra: List[str]) -> None:
        uid = str(uuid.uuid4())
        path = f"{collection.path.rstrip('/')}/{uid}.ics"
        self._request("PUT", path, _component(kind, uid, title, extra), **{"Content_Type": "text/calendar; charset=utf-8", "If_None_Match": "*"})

    def _query(self, collection: Collection, kind: str, data: str, condition: str) -> Iterator[Item]:
        body = (
            f"<c:calendar-query {_XMLNS}><d:prop><d:getetag/><c:calendar-data>{data}</c:calendar-data></d:prop>"
            f'<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="{kind}">{condition}</c:comp-filter></c:comp-filter></c:filter>'
            "</c:calendar-query>"
        )
        for response in self._xml("REPORT", collection.path, body, "1"):
            text = response.findtext(f".//{_CAL}calendar-data") or ""
            for item in parse_items(text, kind):
                item.path, item.etag = response.findtext(f"{_DAV}href") or "", response.findtext(f".//{_DAV}getetag") or ""
                yield item

    def events(self, collection: Collection, first: date, last: date) -> List[Item]:
        """Eventos entre 'first' e o dia anterior a 'last'. O servidor calcula as repetições."""
        start, end = datetime.combine(first, datetime.min.time()), datetime.combine(last, datetime.min.time())
        window = f'start="{_utc(start)}" end="{_utc(end)}"'
        found = self._query(collection, "VEVENT", f"<c:expand {window}/>", f"<c:time-range {window}/>")
        kept = []
        for item in found:
            if item.start is None:
                continue
            finish = item.end or item.start + (timedelta(days=1) if item.all_day else timedelta(0))
            # Eventos de dia inteiro não têm fuso, e os do dia vizinho podem vir junto
            if item.start < end and (finish > start or item.start >= start):
                kept.append(item)
        return kept

    def open_tasks(self, collection: Collection) -> List[Item]:
        """Tarefas ainda não concluídas."""
        condition = '<c:prop-filter name="COMPLETED"><c:is-not-defined/></c:prop-filter>'
        return [t for t in self._query(collection, "VTODO", "", condition) if t.title and not re.search(r"(?mi)^STATUS:(?:COMPLETED|CANCELLED)\s*$", t.raw)]

    def complete(self, task: Item) -> None:
        """Marca a tarefa como concluída, preservando tudo o mais que ela tem."""
        now = _utc(datetime.now())
        lines: List[str] = []
        inside, depth = False, 0
        for line in _unfold(task.raw):
            upper = line.upper()
            if upper == "BEGIN:VTODO":
                inside, depth = True, 0
            elif upper.startswith("BEGIN:") and inside:
                depth += 1
            elif upper == "END:VTODO":
                lines += ["STATUS:COMPLETED", "PERCENT-COMPLETE:100", f"COMPLETED:{now}", f"LAST-MODIFIED:{now}", f"DTSTAMP:{now}"]
                inside = False
            elif upper.startswith("END:") and inside:
                depth -= 1
            elif inside and depth == 0 and re.match(r"(?:STATUS|PERCENT-COMPLETE|COMPLETED|LAST-MODIFIED|DTSTAMP)[:;]", upper):
                continue
            lines.append(line)
        headers: Dict[str, Any] = {"Content_Type": "text/calendar; charset=utf-8"}
        if task.etag:
            headers["If_Match"] = task.etag
        self._request("PUT", task.path, _document(lines), **headers)
