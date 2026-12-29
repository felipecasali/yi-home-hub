"""Obtem da EC71 a chave temporaria do video, usando a conta TP-Link."""
import asyncio
import contextlib
import fcntl
import io
import logging
import os
import socket
import time
from pathlib import Path

import nuvem
from kasa.transports import tpaptransport

SEGREDOS = Path(__file__).parent / "secrets"
ERROS = {-20601: "senha incorreta", -20600: "conta nao encontrada", -20004: "tentativas demais",
         -20675: "a conta usa verificacao em duas etapas",
         -20677: "a conta usa verificacao em duas etapas"}


class ErroChave(Exception):
    def __init__(self, texto, sessao=False):
        super().__init__(texto)
        self.sessao = sessao  # chegou a abrir sessao na camera


def _post(url, **k):
    # A ponte original nao confere o servidor da nuvem, e e para la que a senha vai.
    r = nuvem.post(url, **k)
    if k.get("json", {}).get("method") == "login":
        codigo = r.json().get("error_code", 0)
        if codigo:
            raise RuntimeError(f"a TP-Link recusou o login: {ERROS.get(codigo, 'codigo')} ({codigo})")
    return r


tpaptransport.requests = type("Pedidos", (), {"post": staticmethod(_post)})


def limpo(e):
    texto = f"{type(e).__name__}: {e}"
    for nome in ("KASA_USERNAME", "KASA_PASSWORD"):
        if os.environ.get(nome):
            texto = texto.replace(os.environ[nome], "***")
    return texto[:400]


def _pedir():
    import probe_noc  # so aqui: ele le o endereco da camera do ambiente
    logging.disable(logging.CRITICAL)  # os registros da ponte podem conter dados da sessao
    saida = io.StringIO()
    try:
        with contextlib.redirect_stdout(saida):
            asyncio.run(probe_noc.main())
    except Exception as e:
        raise ErroChave(limpo(e), "session established" in saida.getvalue()) from None


def _no_ar():
    try:
        socket.create_connection((os.environ["KASA_CAMERA_HOST"], 10443), timeout=5).close()
        return True
    except OSError:
        return False


def obter():
    """Grava a chave em secrets/. Uma camera por vez, porque dividem a credencial da conta."""
    with open(SEGREDOS / "trava", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        try:
            _pedir()
        except ErroChave:
            # A credencial pode ter vencido. Pede outra a nuvem, no maximo uma vez por dia, e
            # so se a camera estiver no ar: desligada, ela falharia do mesmo jeito.
            noc, marca = SEGREDOS / "noc-materials.json", SEGREDOS / "noc-renovada"
            recente = marca.exists() and time.time() - marca.stat().st_mtime < 86400
            if not noc.exists() or recente or not _no_ar():
                raise
            marca.touch()
            anterior = noc.replace(SEGREDOS / "noc-anterior.json")
            try:
                _pedir()
            except ErroChave:
                # Rede ruim, talvez. Sem credencial, cada tentativa faria um login na nuvem, e a
                # TP-Link bloqueia por excesso. Volta a anterior e so tenta outra daqui a uma hora.
                if not noc.exists():
                    anterior.replace(noc)
                    os.utime(marca, (time.time() - 82800,) * 2)
                raise
