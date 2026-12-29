"""Testa a EC71 em etapas, sem mostrar senhas nem chaves."""
import asyncio
import contextlib
import getpass
import io
import logging
import os
import signal
import socket
import sys
import time

sys.path[:0] = ["/ponte", "/ponte/.vendor/python-kasa"]
SEM_VERIFICAR = "--sem-verificar" in sys.argv
ERROS = {-20601: "senha incorreta", -20600: "conta nao encontrada", -20004: "tentativas demais",
         -20675: "a conta usa verificacao em duas etapas", -20677: "a conta usa verificacao em duas etapas"}


def parar(etapa, motivo):
    print(f"\nRESULTADO: parou em \"{etapa}\".\n{motivo}")
    sys.exit(1)


def main():
    ip = next((a for a in sys.argv[1:] if not a.startswith("-")), "")
    for porta in (10443, 19443):
        try:
            socket.create_connection((ip, porta), timeout=8).close()
        except OSError as e:
            parar("1. alcancar a camera", f"Porta {porta} de {ip}: {e}")
    print("1. A camera responde na rede: OK")

    email = input("\nE-mail da conta TP-Link/Kasa: ").strip()
    senha = getpass.getpass("Senha (nao aparece enquanto voce digita): ")
    os.environ.update(KASA_CAMERA_HOST=ip, KASA_USERNAME=email, KASA_PASSWORD=senha)

    def limpo(e):
        texto = f"{type(e).__name__}: {e}"
        for segredo in (email, senha):
            texto = texto.replace(segredo, "***") if segredo else texto
        return texto[:400]

    logging.disable(logging.CRITICAL)  # os registros da ponte podem conter dados da sessao
    import requests
    from kasa.transports import tpaptransport
    import probe_noc

    # A ponte original nao confere o certificado da nuvem, e e para la que a senha vai.
    post = requests.post

    def post_nuvem(url, **k):
        k["verify"] = not SEM_VERIFICAR
        return post(url, **k)
    tpaptransport.requests = type("Pedidos", (), {"post": staticmethod(post_nuvem)})

    login = tpaptransport.NOCClient._login

    def login_explicado(self, usuario, chave):
        try:
            return login(self, usuario, chave)
        except KeyError:
            raise RuntimeError("LOGIN") from None

    def post_login(url, **k):
        r = post_nuvem(url, **k)
        if k.get("json", {}).get("method") == "login":
            codigo = r.json().get("error_code", 0)
            if codigo:
                raise RuntimeError(f"a TP-Link recusou o login: {ERROS.get(codigo, 'codigo')} ({codigo})")
        return r
    tpaptransport.requests.post = staticmethod(post_login)
    tpaptransport.NOCClient._login = login_explicado

    print("\n2. Pedindo a chave do video (nuvem da TP-Link e camera)...")
    saida = io.StringIO()
    try:
        with contextlib.redirect_stdout(saida):
            asyncio.run(probe_noc.main())
    except Exception as e:
        texto = limpo(e)
        if "CERTIFICATE_VERIFY_FAILED" in str(e) or "SSLCertVerification" in str(e):
            parar("2. nuvem da TP-Link", "O certificado do servidor nao pode ser conferido, entao "
                  "sua senha NAO foi enviada.")
        sessao = "sessao aberta na camera" if "session established" in saida.getvalue() else \
                 "sem sessao na camera"
        parar("2. chave do video", f"{texto}\n({sessao})")
    print("2. Chave do video recebida e aceita: OK")

    signal.signal(signal.SIGALRM, lambda *_: parar("3. abrir o video", "A camera nao mandou nada em 40 s."))
    signal.alarm(40)
    import kasa_proxy
    try:
        camera = kasa_proxy.CameraConnection()
        camera.request("/https/stream/mixed", kasa_proxy.camera_authorization())
        estado, _ = camera.read_headers()
        if estado != 200:
            parar("3. abrir o video", f"A camera respondeu HTTP {estado}.")
        dados, fim = b"", time.time() + 10
        while time.time() < fim and len(dados) < 20_000_000:
            parte = camera.process.stdout.read(65536)
            if not parte:
                break
            dados += parte
        camera.close()
    except Exception as e:
        parar("3. abrir o video", limpo(e))
    partes = dados.count(b"video/x-h264")
    if not partes:
        parar("3. abrir o video", f"Chegaram {len(dados)} bytes, mas nenhum video.")
    print(f"3. Video recebido: OK ({partes} quadros, {len(dados) // 1024} KB)")
    print("\nRESULTADO: a EC71 funciona. Ja da para liga-la ao hub.")


main()
