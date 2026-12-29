#!/usr/bin/env python3
"""Hub de cameras Yi: gera a configuracao, verifica e limpa gravacoes.

Uso: ./hub.py iniciar | configurar | verificar | limpar | url
"""
import base64
import json
import os
import re
import secrets
import shutil
import sys
import time
import tomllib
import urllib.request
from pathlib import Path
from urllib.parse import quote

RAIZ = Path(__file__).resolve().parent
PORTA = 1984
CAMINHO = {"alta": "ch0_0.h264", "baixa": "ch0_1.h264"}


# Imagem de teste gerada pelo proprio notebook, para validar o hub sem camera.
DEMO = "ffmpeg:virtual?video=testsrc&size=640x360#video=h264"


class Erro(Exception):
    pass


def iniciar():
    """Cria o cameras.toml com uma camera de demonstracao e uma senha sorteada."""
    arquivo = RAIZ / "cameras.toml"
    if arquivo.exists():
        return
    texto = (RAIZ / "cameras.exemplo.toml").read_text(encoding="utf-8")
    texto = texto.replace("troque-esta-senha", secrets.token_urlsafe(9))
    arquivo.touch(mode=0o600)
    arquivo.write_text(texto, encoding="utf-8")


def carregar(arquivo=None):
    arquivo = Path(arquivo or RAIZ / "cameras.toml")
    if not arquivo.exists():
        raise Erro(f"Nao achei {arquivo}. Copie cameras.exemplo.toml para cameras.toml.")
    try:
        dados = tomllib.loads(arquivo.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise Erro(f"Erro de escrita em {arquivo.name}: {e}") from e

    hub = {"usuario": "hub", "senha": "", "dias_gravacao": 7, "espaco_livre_gb": 20,
           "pasta_gravacoes": "gravacoes", **dados.get("hub", {})}
    if not hub["senha"] or hub["senha"] == "troque-esta-senha":
        raise Erro("Defina uma senha propria em [hub].")
    if not isinstance(hub["dias_gravacao"], int) or hub["dias_gravacao"] < 1:
        raise Erro("dias_gravacao precisa ser um numero inteiro, 1 ou mais.")

    cameras = dados.get("camera", [])
    if not cameras:
        raise Erro("Cadastre pelo menos uma [[camera]].")
    nomes = set()
    for c in cameras:
        nome = str(c.get("nome", ""))
        if not re.fullmatch(r"[a-z0-9_-]+", nome):
            raise Erro(f"Nome de camera invalido: {nome!r}. Use a-z, 0-9, _ e -.")
        if nome in nomes:
            raise Erro(f"Nome de camera repetido: {nome}")
        nomes.add(nome)
        if not c.get("ip") and not c.get("demo"):
            raise Erro(f"Falta o ip da camera {nome}.")
        c.setdefault("gravar", "alta")
        if c["gravar"] not in ("alta", "baixa", "nao"):
            raise Erro(f"gravar de {nome} deve ser alta, baixa ou nao.")
    return hub, cameras


def pasta_gravacoes(hub):
    return (RAIZ / hub["pasta_gravacoes"]).resolve()


def url_rtsp(c, qualidade):
    if c.get("demo"):
        return f"rtsp://127.0.0.1:8554/{c['nome']}"
    login = ""
    if c.get("usuario"):
        login = f"{quote(c['usuario'], safe='')}:{quote(c.get('senha', ''), safe='')}@"
    return f"rtsp://{login}{c['ip']}/{CAMINHO[qualidade]}"


def config_go2rtc(hub, cameras):
    # JSON tambem e YAML valido, e escapa qualquer caractere das senhas.
    return {
        "api": {"listen": f":{PORTA}", "username": hub["usuario"], "password": hub["senha"]},
        "rtsp": {"listen": "127.0.0.1:8554"},
        "streams": {c["nome"]: DEMO if c.get("demo") else url_rtsp(c, "baixa")
                    for c in cameras},
    }


def config_mediamtx(hub, cameras):
    return {
        **{p: False for p in ("rtsp", "rtmp", "hls", "webrtc", "srt", "moq")},
        "pathDefaults": {
            "record": True,
            "recordPath": "/gravacoes/%path/%Y-%m-%d_%H-%M-%S-%f_%z",
            "recordSegmentDuration": "10m",
            "recordDeleteAfter": f"{hub['dias_gravacao'] * 24}h",
            "rtspTransport": "tcp",
        },
        "paths": {c["nome"]: {"source": url_rtsp(c, c["gravar"])}
                  for c in cameras if c["gravar"] != "nao"},
    }


def configurar(hub, cameras):
    saida = RAIZ / "gerado"
    saida.mkdir(exist_ok=True)
    saida.chmod(0o700)
    pasta = pasta_gravacoes(hub)
    pasta.mkdir(parents=True, exist_ok=True)
    for nome, dados in (("go2rtc.yaml", config_go2rtc(hub, cameras)),
                        ("mediamtx.yml", config_mediamtx(hub, cameras))):
        # Escreve no mesmo arquivo: trocar o arquivo quebraria o volume do Docker.
        (saida / nome).write_text(json.dumps(dados, indent=2) + "\n", encoding="utf-8")
        # Legivel pelo usuario do container; a pasta 0700 protege no notebook.
        (saida / nome).chmod(0o644)
    (RAIZ / ".env").write_text(
        f"HUB_UID={os.getuid()}\nHUB_GID={os.getgid()}\nHUB_GRAVACOES={pasta}\n")
    print(f"Configuracao gerada para {len(cameras)} camera(s).")


def url_tela(cameras):
    return f"http://localhost:{PORTA}/stream.html?" + "&".join(
        f"src={c['nome']}" for c in cameras) + ("&width=600px" if len(cameras) > 1 else "")


def quadro_ao_vivo(hub, nome):
    """Pede um quadro de video ao go2rtc; so funciona se a camera responder."""
    req = urllib.request.Request(f"http://127.0.0.1:{PORTA}/api/frame.mp4?src={nome}")
    chave = base64.b64encode(f"{hub['usuario']}:{hub['senha']}".encode()).decode()
    req.add_header("Authorization", f"Basic {chave}")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return len(r.read()) > 0
    except OSError:
        return False


def segmentos(pasta):
    return sorted((p for p in pasta.glob("*/*.mp4") if p.is_file()),
                  key=lambda p: p.stat().st_mtime)


def gravando(pasta, nome, limite=60):
    arquivos = segmentos_da(pasta, nome)
    return bool(arquivos) and time.time() - arquivos[-1].stat().st_mtime < limite


def segmentos_da(pasta, nome):
    return [p for p in segmentos(pasta) if p.parent.name == nome]


def verificar(hub, cameras):
    pasta, falhas = pasta_gravacoes(hub), 0
    for c in cameras:
        vivo = quadro_ao_vivo(hub, c["nome"])
        partes = ["ao vivo OK" if vivo else "ao vivo FALHOU"]
        falhas += not vivo
        if c["gravar"] != "nao":
            ok = gravando(pasta, c["nome"])
            partes.append("gravando" if ok else "NAO esta gravando")
            falhas += not ok
        print(f"{c['nome']}: {', '.join(partes)}")
    livre = shutil.disk_usage(pasta).free / 1e9
    print(f"Disco: {livre:.0f} GB livres")
    if livre < hub["espaco_livre_gb"]:
        print("Disco abaixo do limite: as gravacoes mais antigas serao apagadas.")
    return 1 if falhas else 0


def limpar(hub, livre=None):
    """Apaga as gravacoes mais antigas ate sobrar espaco_livre_gb."""
    pasta = pasta_gravacoes(hub)
    livre = livre or (lambda: shutil.disk_usage(pasta).free)
    minimo, apagados = hub["espaco_livre_gb"] * 1e9, 0
    for p in segmentos(pasta):
        # Nunca apaga o que pode estar sendo gravado agora.
        if livre() >= minimo or time.time() - p.stat().st_mtime < 900:
            break
        p.unlink()
        apagados += 1
    print(f"{apagados} gravacao(oes) apagada(s).")


def main(args):
    if len(args) != 1 or args[0] not in ("iniciar", "configurar", "verificar", "limpar", "url"):
        print(__doc__)
        return 2
    if args[0] == "iniciar":
        iniciar()
        return 0
    try:
        hub, cameras = carregar()
    except Erro as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 1
    if args[0] == "configurar":
        configurar(hub, cameras)
    elif args[0] == "verificar":
        return verificar(hub, cameras)
    elif args[0] == "limpar":
        limpar(hub)
    else:
        print(url_tela(cameras))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
