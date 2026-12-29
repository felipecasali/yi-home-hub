"""Testa a EC71 em etapas, sem mostrar senhas nem chaves."""
import getpass
import os
import signal
import socket
import sys
import time

sys.path[:0] = ["/ponte", "/ponte/.vendor/python-kasa"]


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

    import chave

    print("\n2. Pedindo a chave do video (nuvem da TP-Link e camera)...")
    try:
        chave.obter()
    except chave.ErroChave as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            parar("2. nuvem da TP-Link", "O servidor nao provou ser da TP-Link, entao sua senha NAO "
                  f"foi enviada.\n{e}")
        parar("2. chave do video",
              f"{e}\n({'sessao aberta na' if e.sessao else 'sem sessao na'} camera)")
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
        parar("3. abrir o video", chave.limpo(e))
    partes = dados.count(b"video/x-h264")
    if not partes:
        parar("3. abrir o video", f"Chegaram {len(dados)} bytes, mas nenhum video.")
    print(f"3. Video recebido: OK ({partes} quadros, {len(dados) // 1024} KB)")
    print("\nRESULTADO: a EC71 funciona. Para liga-la ao hub: ./hub.py kasa")


main()
