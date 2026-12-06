"""
Conexões resilientes a redes com IPv6 anunciado mas sem rota (Happy Eyeballs).

Muitas redes entregam um endereço e uma rota IPv6 por Router Advertisement sem
de fato rotear o IPv6. Como o padrão do sistema (RFC 6724) prefere IPv6, o
`getaddrinfo` devolve o IPv6 primeiro, e o connect padrão do Python tenta os
endereços em sequência — ficando preso no IPv6 morto até o tempo limite antes
de cair no IPv4 (segundos por requisição).

Aqui aplicamos o mesmo que o curl faz (Happy Eyeballs, RFC 8305): tentar todas
as famílias ao mesmo tempo e ficar com a primeira que conectar. O patch entra
no urllib3 (usado pelo `requests`, que é a rede dos skills). O `ddgs` usa um
cliente próprio (primp) já resiliente, e o proxy de leitura de páginas
(skills/safe_proxy) já conecta IPv4 primeiro em IP único — ambos não são
afetados. Qualquer falha ao aplicar o patch mantém o comportamento padrão.
"""

import queue
import socket
import threading


def install() -> None:
    try:
        import urllib3.util.connection as u3c
    except Exception:
        return
    if getattr(u3c, "_kepler_happy_eyeballs", False):
        return

    original = u3c.create_connection

    def create_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT,
                          source_address=None, socket_options=None):
        host, port = address
        host = host.strip("[]")
        try:
            infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
        except socket.gaierror:
            return original(address, timeout, source_address, socket_options)
        # Uma só família (ou IP já resolvido): nada a correr, caminho padrão.
        if len({info[0] for info in infos}) < 2:
            return original(address, timeout, source_address, socket_options)

        results: "queue.Queue" = queue.Queue()
        stop = threading.Event()

        def attempt(family, sockaddr):
            sock = None
            try:
                sock = socket.socket(family, socket.SOCK_STREAM)
                if socket_options:
                    for opt in socket_options:
                        sock.setsockopt(*opt)
                if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                    sock.settimeout(timeout)
                if source_address:
                    sock.bind(source_address)
                sock.connect(sockaddr)
                if stop.is_set():
                    sock.close()
                    return
                results.put(("ok", sock))
            except Exception as exc:
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass
                results.put(("err", exc))

        for info in infos:
            threading.Thread(target=attempt, args=(info[0], info[4]), daemon=True).start()

        last_error = None
        for _unused in range(len(infos)):
            kind, value = results.get()
            if kind == "ok":
                stop.set()
                return value
            last_error = value
        stop.set()
        raise last_error if last_error is not None else OSError("conexão falhou")

    try:
        u3c.create_connection = create_connection
        u3c._kepler_happy_eyeballs = True
    except Exception:
        pass
