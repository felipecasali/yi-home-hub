#!/usr/bin/env python3
"""Hub de cameras Yi: gera a configuracao, verifica e limpa gravacoes.

Uso: ./hub.py iniciar | configurar | verificar | limpar | url
     ./hub.py medir      anota a saude do computador em estado/medidas (o cron roda a cada minuto)
     ./hub.py telegram   liga os alertas a um grupo do Telegram
     ./hub.py vigia      liga o aviso de fora da casa, para quando o hub sumir
     ./hub.py tapo       testa e inclui uma camera Tapo com fio
     ./hub.py kasa       inclui uma camera Kasa EC71
     ./hub.py renomear <nome atual> <nome novo>   muda o nome da camera e leva o historico junto
     ./hub.py mqtt       mostra o que preencher na pagina MQTT de cada camera
"""
import base64
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path
from urllib.parse import quote

import alertas
import nomes

RAIZ = Path(__file__).resolve().parent
PORTA = 1984          # a que o navegador abre (nginx, com senha)
PORTA_VIDEO_EC71 = 8556  # RTSP do go2rtc que so cuida das EC71
PORTA_KASA = 19444    # a primeira EC71; as outras usam as seguintes
PORTA_HISTORICO = 9996  # interna, do MediaMTX
PORTA_GO2RTC = 1985   # interna, so neste computador
CAMINHOS = {
    "yi": {"alta": "ch0_0.h264", "baixa": "ch0_1.h264"},  # com yi-hack
    "tapo": {"alta": "stream1", "baixa": "stream2"},
    "intelbras": {"alta": "cam/realmonitor?channel=1&subtype=0",
                  "baixa": "cam/realmonitor?channel=1&subtype=1"},
    "kasa": {"alta": "unica", "baixa": "unica"},  # EC71, pela ponte da pasta ec71
    "outra": {},
}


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
    if not re.fullmatch(r"[\w.@-]+", str(hub["usuario"])):
        raise Erro("O usuario em [hub] so pode ter letras, numeros, ponto, @, _ e -.")
    if not isinstance(hub["dias_gravacao"], int) or hub["dias_gravacao"] < 1:
        raise Erro("dias_gravacao precisa ser um numero inteiro, 1 ou mais.")

    a = hub["alertas"] = {"horario": "sempre", "intervalo_segundos": 120, "clipe_segundos": 20,
                          **dados.get("alertas", {})}
    hora = r"([01]\d|2[0-3]):[0-5]\d"
    if a["horario"] != "sempre" and not re.fullmatch(f"{hora}-{hora}", str(a["horario"])):
        raise Erro('horario em [alertas] deve ser "sempre" ou como "22:00-06:00".')
    if not isinstance(a["intervalo_segundos"], int) or a["intervalo_segundos"] < 0:
        raise Erro("intervalo_segundos em [alertas] precisa ser um numero inteiro.")
    if not isinstance(a["clipe_segundos"], int) or not 0 <= a["clipe_segundos"] <= 120:
        raise Erro("clipe_segundos em [alertas] deve ser de 0 (sem clipes) a 120.")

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
        c.setdefault("modelo", "yi")
        if c["modelo"] not in CAMINHOS:
            raise Erro(f"modelo de {nome} deve ser {', '.join(CAMINHOS)}.")
        for q in ("alta", "baixa"):
            c.setdefault(f"caminho_{q}", CAMINHOS[c["modelo"]].get(q))
            if not c[f"caminho_{q}"] and not c.get("demo"):
                raise Erro(f"Falta o caminho_{q} da camera {nome}: o fim do endereco RTSP dela.")
        # A Yi com yi-hack avisa o movimento; nas outras, o hub compara as imagens.
        c.setdefault("movimento", "nao" if c.get("demo") else
                     "camera" if c["modelo"] == "yi" else "hub")
        if c["movimento"] not in ("camera", "hub", "nao"):
            raise Erro(f"movimento de {nome} deve ser camera, hub ou nao.")
        c.setdefault("conexao_unica", False)
        if not isinstance(c["conexao_unica"], bool):
            raise Erro(f"conexao_unica de {nome} deve ser true ou false.")
        c.setdefault("area_movimento", 1.0)
        if not isinstance(c["area_movimento"], (int, float)) or not 0 < c["area_movimento"] < 50:
            raise Erro(f"area_movimento de {nome} deve ser um numero entre 0 e 50.")
    return hub, cameras


def pasta_gravacoes(hub):
    return (RAIZ / hub["pasta_gravacoes"]).resolve()


def fonte_gravacao(c):
    if c.get("demo") or c["modelo"] == "kasa" or c["conexao_unica"]:
        return f"rtsp://127.0.0.1:8554/{c['nome']}"  # do go2rtc: uma conexao so na camera
    return url_rtsp(c, c["gravar"])


def url_rtsp(c, qualidade):
    login = ""
    if c.get("usuario"):
        login = f"{quote(c['usuario'], safe='')}:{quote(c.get('senha', ''), safe='')}@"
    return f"rtsp://{login}{c['ip']}/{c['caminho_' + qualidade].lstrip('/')}"


def cameras_kasa(cameras):
    return [{"nome": c["nome"], "ip": c["ip"], "porta": PORTA_KASA + i} for i, c in
            enumerate(c for c in cameras if c["modelo"] == "kasa" and not c.get("demo"))]


def fonte_ao_vivo(c, cameras):
    if c.get("demo"):
        return DEMO
    for k in cameras_kasa(cameras):
        if k["nome"] == c["nome"]:
            return f"rtsp://127.0.0.1:{PORTA_VIDEO_EC71}/{c['nome']}#backchannel=0"
    # So o go2rtc le este fluxo; quem assiste e o detector de movimento recebem dele.
    return url_rtsp(c, "alta" if c["conexao_unica"] and c["gravar"] == "alta" else "baixa")


def config_go2rtc(hub, cameras):
    # JSON tambem e YAML valido, e escapa qualquer caractere das senhas.
    return {
        "api": {"listen": f"127.0.0.1:{PORTA_GO2RTC}", "static_dir": "/pagina"},
        "rtsp": {"listen": "127.0.0.1:8554"},
        "streams": {c["nome"]: fonte_ao_vivo(c, cameras) for c in cameras},
    }


def config_go2rtc_ec71(kasas):
    """O go2rtc 1.11 cai se a EC71 fica muda quando ninguem mais assiste (kasa.Producer.Stop).

    Num go2rtc separado, essa queda nao derruba o video das outras cameras.
    """
    return {
        "api": {"listen": ""}, "webrtc": {"listen": ""},
        "rtsp": {"listen": f"127.0.0.1:{PORTA_VIDEO_EC71}"},
        "streams": {k["nome"]: f"kasa://127.0.0.1:{k['porta']}/https/stream/mixed" for k in kasas},
    }


def config_nginx(sessao):
    """Pede a senha uma vez e deixa um cookie.

    O Safari nao repete a senha do navegador no WebSocket do video, e por isso
    pedia login de novo. O cookie vai em todos os pedidos.
    """
    return f"""pid /tmp/nginx.pid;
error_log /dev/stderr warn;
events {{}}
http {{
    access_log off;
    client_body_temp_path /tmp/corpo;
    proxy_temp_path /tmp/proxy;
    fastcgi_temp_path /tmp/f;
    uwsgi_temp_path /tmp/u;
    scgi_temp_path /tmp/s;
    map "$remote_addr|$cookie_yi_hub" $pedir_senha {{
        default "Hub de cameras";
        "~^127\\.0\\.0\\.1\\|" off;
        "~\\|{sessao}$" off;
    }}
    # Quem chega sem login nenhum recebe a tela de entrada; quem manda a senha (curl, alertas)
    # passa pela conferencia normal.
    map "$pedir_senha|$http_authorization" $sem_login {{ default 0; "Hub de cameras|" 1; }}
    limit_req_zone $binary_remote_addr zone=entrar:1m rate=20r/m;
    map $http_upgrade $conexao {{ default upgrade; "" close; }}
    server {{
        listen {PORTA};
        auth_basic $pedir_senha;
        auth_basic_user_file /etc/nginx/senha_hub;
        # So sai em resposta autorizada (2xx e 3xx), nunca junto do 401.
        add_header Set-Cookie "yi_hub={sessao}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax";
        # Sem login, mostra a tela de entrada do hub em vez da janela do navegador, que nem
        # todo app instalado abre.
        error_page 401 /entrar.html;
        location = /entrar.html {{
            internal;
            auth_basic off;
            add_header Cache-Control "no-store" always;
            proxy_pass http://127.0.0.1:{PORTA_GO2RTC};
        }}
        location = /entrar {{
            auth_basic "Hub de cameras";
            error_page 401 =403 /entrar.html;  # com 401 o navegador abriria a janela dele
            limit_req zone=entrar burst=5 nodelay;
            proxy_pass http://127.0.0.1:{PORTA_GO2RTC}/manifest.json;
        }}
        # Historico: arquivos gravados, movimentos do dia e trecho a partir de um horario.
        location /historico/arquivos/ {{ if ($sem_login) {{ return 401; }} alias /gravacoes/; autoindex on; autoindex_format json; }}
        location /historico/eventos/ {{ if ($sem_login) {{ return 401; }} alias /eventos/; }}
        location = /historico/video {{
            if ($sem_login) {{ return 401; }}
            proxy_pass http://127.0.0.1:{PORTA_HISTORICO}/get$is_args$args;
            proxy_buffering off;
        }}
        # O aparelho busca o icone e o nome do app sem mandar a senha. O add_header daqui
        # substitui o de cima: sem ele, o cookie de login sairia para qualquer um.
        location ~ ^/(manifest[.]json|apple-touch-icon[.]png|icone-[0-9]+[.]png)$ {{
            auth_basic off;
            add_header Cache-Control "max-age=86400";
            proxy_pass http://127.0.0.1:{PORTA_GO2RTC};
        }}
        location / {{
            if ($sem_login) {{ return 401; }}
            proxy_pass http://127.0.0.1:{PORTA_GO2RTC};
            proxy_http_version 1.1;
            proxy_set_header Host $http_host;
            proxy_set_header Authorization "";
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection $conexao;
            proxy_buffering off;
            proxy_read_timeout 1h;
        }}
    }}
}}
"""


def sessao_do_hub(hub):
    """Segredo do cookie: fica o mesmo entre instalacoes e muda se a senha mudar."""
    arquivo = RAIZ / "gerado" / "chave_sessao"
    if not arquivo.exists():
        escrever_privado(arquivo, secrets.token_hex(32))
    login = f"{hub['usuario']}:{hub['senha']}"
    return hmac.new(arquivo.read_bytes(), login.encode(), "sha256").hexdigest()


def senha_nginx(hub):
    # Resumo com sal: o nginx nao aceita ":" numa senha em texto puro.
    sal = secrets.token_bytes(12)
    resumo = hashlib.sha1(hub["senha"].encode() + sal).digest() + sal
    return f"{hub['usuario']}:{{SSHA}}{base64.b64encode(resumo).decode()}\n"


def config_mediamtx(hub, cameras):
    return {
        **{p: False for p in ("rtsp", "rtmp", "hls", "webrtc", "srt", "moq")},
        "playback": True, "playbackAddress": f"127.0.0.1:{PORTA_HISTORICO}",
        "pathDefaults": {
            "record": True,
            "recordPath": "/gravacoes/%path/%Y-%m-%d_%H-%M-%S-%f_%z",
            "recordSegmentDuration": "10m",
            "recordDeleteAfter": f"{hub['dias_gravacao'] * 24}h",
            "rtspTransport": "tcp",
        },
        "paths": {c["nome"]: {"source": fonte_gravacao(c)}
                  for c in cameras if c["gravar"] != "nao"},
    }


def ler_segredos():
    """Dados do Telegram e senhas do MQTT; vazio se os alertas nao foram ligados."""
    try:
        return json.loads((RAIZ / "segredos.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def escrever_privado(arquivo, texto):
    # Escreve no mesmo arquivo: trocar o arquivo quebraria o volume do Docker.
    arquivo.touch(mode=0o600)
    arquivo.chmod(0o600)
    arquivo.write_text(texto, encoding="utf-8")


def senha_mosquitto(senha):
    sal = secrets.token_bytes(12)
    resumo = hashlib.pbkdf2_hmac("sha512", senha.encode(), sal, 101)
    return f"$7$101${base64.b64encode(sal).decode()}${base64.b64encode(resumo).decode()}"


def configurar_alertas(hub, cameras, seg, saida):
    escrever_privado(saida / "mosquitto.conf",
                     "listener 1883\nallow_anonymous false\npersistence false\n"
                     "password_file /mosquitto/config/senhas\nacl_file /mosquitto/config/acl\n"
                     "log_dest stdout\nlog_type error\nlog_type warning\n")
    escrever_privado(saida / "senhas", f"camera:{senha_mosquitto(seg['mqtt_camera'])}\n"
                                       f"hub:{senha_mosquitto(seg['mqtt_hub'])}\n")
    # A senha das cameras so publica; nao serve para ler nem para comandar as outras.
    escrever_privado(saida / "acl", "user camera\ntopic write #\n\nuser hub\ntopic read #\n")
    escrever_privado(saida / "alertas.json", json.dumps({
        "token": seg["token"], "chat": seg["chat"], "mqtt_senha": seg["mqtt_hub"],
        "dias_gravacao": hub["dias_gravacao"],
        "usuario": hub["usuario"], "senha": hub["senha"], **hub["alertas"],
        "vigia": seg.get("vigia", ""), "conferir_segundos": 30, "tolerancia_segundos": 120,
        "cameras": [{"nome": c["nome"], "gravar": c["gravar"], "movimento": c["movimento"],
                     "modelo": c["modelo"],
                     "area_movimento": c["area_movimento"]}
                    for c in cameras]}, indent=2) + "\n")


def telegram():
    """Liga o hub a um grupo do Telegram e guarda os dados em segredos.json."""
    print("1. No Telegram, abra o @BotFather, mande /newbot e siga as perguntas.\n"
          "2. Ele responde com um token, como 123456:ABC... Nao mostre o token a ninguem.\n")
    token = input("Cole o token aqui: ").strip()
    if not re.fullmatch(r"\d+:[\w-]+", token):
        raise Erro("Isso nao parece um token do BotFather.")
    tg = alertas.Telegram(token, os.environ.get("TELEGRAM_API", "https://api.telegram.org"))
    codigo = f"/hub{secrets.randbelow(9000) + 1000}"
    try:
        bot = tg.chamar("getMe")["username"]
        print(f"\n3. Crie um grupo no Telegram e inclua o @{bot}.\n"
              f"4. Nesse grupo, mande a mensagem:  {codigo}\n\nEsperando a mensagem (10 min)...")
        chat, proximo, fim = None, 0, time.time() + 600
        while not chat and time.time() < fim:
            for u in tg.chamar("getUpdates", {"timeout": 20, "offset": proximo}, espera=40):
                proximo = u["update_id"] + 1
                m = u.get("message") or {}
                if (m.get("text") or "").split("@")[0].strip() == codigo:
                    chat = m["chat"]
        if not chat:
            raise Erro("A mensagem nao chegou. Rode ./hub.py telegram de novo.")
        tg.chamar("getUpdates", {"timeout": 0, "offset": proximo})
        tg.chamar("sendMessage", {"chat_id": chat["id"], "text": "Este grupo vai receber os "
                                  "alertas das câmeras. Falta rodar ./instalar.sh no hub."})
    except alertas.ErroTelegram as e:
        if e.codigo == 409:
            raise Erro("Os alertas ja estao usando este bot. Rode antes: "
                       "sudo docker compose stop alertas") from None
        raise Erro(f"O Telegram recusou: {e}. Confira o token.") from None
    except OSError as e:
        raise Erro(f"Sem acesso ao Telegram: {e}") from None
    seg = {"mqtt_camera": secrets.token_hex(8), "mqtt_hub": secrets.token_hex(16),
           **ler_segredos(), "token": token, "chat": chat["id"]}
    escrever_privado(RAIZ / "segredos.json", json.dumps(seg, indent=2) + "\n")
    print(f"\nPronto: os alertas vao para \"{chat.get('title') or 'a conversa com o bot'}\".\n"
          "Agora rode ./instalar.sh para ligar.")


def vigia():
    """Guarda o endereco do Healthchecks.io, que avisa quando o hub para de dar sinal."""
    seg = ler_segredos()
    if not seg.get("token"):
        raise Erro("Ligue os alertas antes: ./hub.py telegram")
    print("Cole o endereco do seu check no Healthchecks.io, como https://hc-ping.com/...\n"
          "Para desligar o vigia, so aperte Enter.\n")
    url = input("Endereco: ").strip()
    if url:
        padrao = os.environ.get("VIGIA_PADRAO", r"https://hc-ping\.com/[0-9a-fA-F-]{36}")
        if not re.fullmatch(padrao, url):
            raise Erro("O endereco deve ser https://hc-ping.com/ seguido do codigo do check.")
        if not alertas.sinal(url):
            raise Erro("O Healthchecks.io nao aceitou o sinal. Confira o endereco e a internet.")
    seg["vigia"] = url
    escrever_privado(RAIZ / "segredos.json", json.dumps(seg, indent=2) + "\n")
    print(("\nSinal recebido." if url else "\nVigia desligado.") + " Agora rode ./instalar.sh.")


def kasa():
    """Guarda a conta da TP-Link e inclui a EC71 no cameras.toml."""
    _, cameras = carregar()
    seg = ler_segredos()
    if not seg.get("kasa") or input("Trocar a conta da TP-Link ja guardada? (s/N) ").lower() == "s":
        email = input("E-mail da conta TP-Link/Kasa: ").strip()
        senha = getpass.getpass("Senha (nao aparece enquanto voce digita): ")
        if not email or not senha:
            raise Erro("Preciso do e-mail e da senha.")
        seg["kasa"] = {"email": email, "senha": senha}
        escrever_privado(RAIZ / "segredos.json", json.dumps(seg, indent=2) + "\n")
    ip = pedir_ip()
    if any(c.get("ip") == ip for c in cameras):
        print("Essa camera ja esta no cameras.toml.")
    else:
        incluir_camera({"nome": pedir_nome(cameras), "modelo": "kasa", "ip": ip})
    carregar()
    print("\nPronto. Agora rode ./instalar.sh")


def pedir_ip():
    ip = input("IP da camera: ").strip()
    if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", ip):
        raise Erro("O IP deve ser como 192.168.68.73.")
    return ip


def pedir_nome(cameras):
    nome = input("Nome para ela, como sala ou garagem: ").strip()
    if not re.fullmatch(r"[a-z0-9_-]+", nome) or nome in [c["nome"] for c in cameras]:
        raise Erro("Use um nome novo, so com letras minusculas, numeros, _ e -.")
    return nome


def incluir_camera(dados):
    """Acrescenta a camera ao fim do cameras.toml. Um texto JSON tambem vale em TOML."""
    linhas = [f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in dados.items()]
    with (RAIZ / "cameras.toml").open("a", encoding="utf-8") as f:
        f.write("\n[[camera]]\n" + "\n".join(linhas) + "\n")


def testar_rtsp(ip, usuario, senha, caminho, porta=554):
    """Entra na camera como o hub entra. Devolve o codec do video ou explica o que falhou."""
    base = f"rtsp://{ip}:{porta}/{caminho}"

    def md5(texto):
        return hashlib.md5(texto.encode()).hexdigest()

    def pedir(s, n, auth=""):
        s.sendall(f"DESCRIBE {base} RTSP/1.0\r\nCSeq: {n}\r\nAccept: application/sdp\r\n{auth}\r\n".encode())
        dados = b""
        while b"\r\n\r\n" not in dados:
            parte = s.recv(4096)
            if not parte:
                raise OSError("a camera desligou a conexao")
            dados += parte
        cabeca, _, corpo = dados.partition(b"\r\n\r\n")
        cabeca = cabeca.decode(errors="replace")
        tamanho = re.search(r"(?i)content-length:\s*(\d+)", cabeca)
        while tamanho and len(corpo) < int(tamanho[1]):
            parte = s.recv(4096)
            if not parte:
                break
            corpo += parte
        return int(cabeca.split()[1]), cabeca, corpo.decode(errors="replace")

    try:
        with socket.create_connection((ip, porta), timeout=8) as s:
            codigo, cabeca, corpo = pedir(s, 1)
            if codigo == 401:
                desafio = re.search(r'(?i)digest [^\r]*', cabeca)
                if desafio:
                    d = dict(re.findall(r'(\w+)="([^"]*)"', desafio[0]))
                    quem = md5(":".join((usuario, d["realm"], senha)))
                    r = md5(":".join((quem, d["nonce"], md5(f"DESCRIBE:{base}"))))
                    auth = (f'Digest username="{usuario}", realm="{d["realm"]}", nonce="{d["nonce"]}", '
                            f'uri="{base}", response="{r}"')
                else:
                    auth = "Basic " + base64.b64encode(f"{usuario}:{senha}".encode()).decode()
                codigo, _, corpo = pedir(s, 2, f"Authorization: {auth}\r\n")
    except (OSError, ValueError, IndexError, KeyError) as e:
        raise Erro(f"Nao consegui falar com {ip} na porta {porta} ({e}).\n"
                   "Confira o IP, se a camera esta ligada e se a Conta da camera foi criada no app Tapo.\n"
                   "Se ela usa cartao e Tapo Care, desligue um dos dois.") from e
    if codigo == 401:
        raise Erro("A camera recusou o usuario ou a senha. Use os da Conta da camera, "
                   "nao os do login do app Tapo.")
    if codigo != 200:
        raise Erro(f"A camera respondeu com o erro {codigo} ao pedir {caminho}.")
    video = corpo.partition("m=video")[2]
    codec = re.search(r"a=rtpmap:\d+ ([\w-]+)/", video)
    if not codec:
        raise Erro(f"A camera respondeu, mas sem video em {caminho}.")
    return codec[1].upper()


def tapo():
    """Testa uma Tapo com fio e a inclui no cameras.toml."""
    _, cameras = carregar()
    print("Antes, no app Tapo: Configuracoes da camera > Configuracoes avancadas > Conta da camera.\n"
          "Crie ali um usuario e uma senha, so para o hub.\n"
          "Nao use cartao e Tapo Care juntos: a camera deixa de mandar video ao hub.\n")
    ip = pedir_ip()
    if any(c.get("ip") == ip for c in cameras):
        raise Erro("Ja existe uma camera com esse IP no cameras.toml.")
    usuario = input("Usuario da Conta da camera: ").strip()
    senha = getpass.getpass("Senha da Conta da camera (nao aparece enquanto voce digita): ")
    if not usuario or not senha:
        raise Erro("Preciso do usuario e da senha.")
    for qualidade, caminho in CAMINHOS["tapo"].items():
        codec = testar_rtsp(ip, usuario, senha, caminho)
        print(f"Video em {qualidade}: OK ({codec})")
        if codec != "H264":
            print("  Este formato pode nao abrir no navegador. Se houver a opcao no app Tapo, escolha H.264.")
    incluir_camera({"nome": pedir_nome(cameras), "modelo": "tapo", "ip": ip,
                    "usuario": usuario, "senha": senha})
    carregar()
    print("\nPronto. Repita ./hub.py tapo para outra camera ou rode ./instalar.sh para ligar.")


def ip_do_hub():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # So escolhe a rota; nao envia nada.
            return s.getsockname()[0]
        except OSError:
            return "o IP deste computador"


def mostrar_mqtt(cameras):
    seg = ler_segredos()
    if not seg.get("token"):
        raise Erro("Ligue os alertas antes: ./hub.py telegram")
    reais = [c["nome"] for c in cameras if c["movimento"] == "camera"]
    print("So vale para as cameras Yi com yi-hack.\n\nNa pagina do yi-hack de cada camera, abra MQTT e preencha:\n"
          f"  Enabled: ligado\n  Server IP: {ip_do_hub()}\n  Server Port: 1883\n  TLS: 0\n"
          f"  Username: camera\n  Password: {seg['mqtt_camera']}\n"
          "  Client ID e Topics Prefix: o nome da camera (diferente em cada uma)\n"
          "Deixe o resto como esta, salve e reinicie a camera.\n")
    print("Nomes: " + (", ".join(reais) or "nenhuma camera Yi no cameras.toml ainda"))


def perguntar_nome(antigo, novo):
    print(f"\nA camera {antigo} agora se chama {novo}: o endereco e o mesmo.")
    if not sys.stdin.isatty():
        return True
    return not input("Levar as gravacoes e os movimentos dela para o nome novo? (S/n) ").strip().lower().startswith("n")


def renomear(antigo, novo):
    """Muda o nome no cameras.toml. O historico vai junto no proximo instalar.sh, com o hub parado."""
    if not re.fullmatch(r"[a-z0-9_-]+", novo) or novo == antigo:
        raise Erro("O nome novo so pode ter letras minusculas, numeros, _ e -.")
    _, cameras = carregar()
    atuais = {c["nome"]: c for c in cameras}
    if antigo in atuais:
        if novo in atuais:
            raise Erro(f"Ja existe uma camera chamada {novo}.")
        arquivo = RAIZ / "cameras.toml"
        texto = nomes.renomear_no_toml(arquivo.read_text(encoding="utf-8"), antigo, novo)
        if texto is None:
            raise Erro(f"Nao achei a linha do nome de {antigo}. Mude no cameras.toml e rode ./instalar.sh")
        escrever_privado(arquivo, texto)
    elif novo not in atuais:  # Se so o novo existe, o nome ja foi trocado a mao.
        raise Erro(f"Nao ha camera chamada {antigo} nem {novo} no cameras.toml.")
    elif not re.fullmatch(r"[a-z0-9_-]+", antigo):
        raise Erro(f"Nome de camera invalido: {antigo}")
    nomes.pedir(RAIZ, antigo, novo)
    print(f"{antigo} passa a ser {novo}. Rode ./instalar.sh para valer e levar o historico.")
    if atuais.get(antigo, atuais.get(novo))["movimento"] == "camera":
        print("Nela, troque tambem o Client ID e o Topics Prefix: veja ./hub.py mqtt")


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
    escrever_privado(saida / "nginx.conf", config_nginx(sessao_do_hub(hub)))
    escrever_privado(saida / "senha_hub", senha_nginx(hub))
    (RAIZ / "estado" / "eventos").mkdir(parents=True, exist_ok=True)
    seg = ler_segredos()
    kasas, conta = cameras_kasa(cameras), seg.get("kasa")
    if kasas and not conta:
        raise Erro("Falta a conta da TP-Link para a camera Kasa. Rode ./hub.py kasa")
    if kasas:
        escrever_privado(saida / "kasa.json", json.dumps({**conta, "cameras": kasas}) + "\n")
        escrever_privado(saida / "go2rtc-ec71.yaml", json.dumps(config_go2rtc_ec71(kasas), indent=2) + "\n")
    if seg.get("token"):
        configurar_alertas(hub, cameras, seg, saida)
    perfis = ["alertas"] * bool(seg.get("token")) + ["kasa"] * bool(kasas)
    (RAIZ / ".env").write_text(
        f"HUB_UID={os.getuid()}\nHUB_GID={os.getgid()}\nHUB_GRAVACOES={pasta}\n"
        f"COMPOSE_PROFILES={','.join(perfis)}\n")
    nomes.conferir(RAIZ, cameras, perguntar_nome)
    print(f"Configuracao gerada para {len(cameras)} camera(s).")


def url_tela(cameras):
    return f"http://localhost:{PORTA}/?" + "&".join(f"src={c['nome']}" for c in cameras)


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


def medir(hub, cameras):
    """Uma linha por minuto: se o computador travar, as ultimas mostram o que acontecia."""
    def ler(arquivo):
        try:
            return Path(arquivo).read_text()
        except OSError:  # Alguns sensores existem e nao respondem.
            return ""

    def rodar(*cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=10,
                                  env={**os.environ, "LC_ALL": "C"}).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""

    mem = {k: int(v) // 1024 for k, v in re.findall(r"(\w+):\s+(\d+) kB", ler("/proc/meminfo"))}
    graus = [int(t) // 1000 for p in ("thermal/thermal_zone*/temp", "hwmon/hwmon*/temp*_input")
             for f in Path("/sys/class").glob(p) if (t := ler(f).strip()).isdigit()]
    def eco(ip):
        ok = re.search(r"time=([\d.]+)", rodar("ping", "-c1", "-W3", ip))
        return f"{ok[1]}ms" if ok else "SEM RESPOSTA"

    rota = re.search(r"default via (\S+) dev (\S+)", rodar("ip", "route"))
    rede = f"{rota[2]}, roteador {eco(rota[1])}" if rota else "sem rota"
    # Pode haver mais de uma placa de Wi-Fi: interessa a que esta em uso.
    if rota and (sinal := re.search(rf"(?m)^\s*{re.escape(rota[2])}:\s+\S+\s+\S+\s+(-\d+)",
                                    ler("/proc/net/wireless"))):
        rede += f", sinal {sinal[1]} dBm"
    for c in cameras:
        if not c.get("demo"):
            rede += f", {c['nome']} {eco(c['ip'].partition(':')[0])}"
    # Duas leituras, porque a primeira do top mostra a media desde o inicio.
    ativos = [x.split() for x in rodar("top", "-b", "-n2", "-d2", "-w200").rpartition("PID USER")[2].splitlines()[1:4]]
    agora = time.localtime()
    linha = (f"{time.strftime('%H:%M:%S', agora)} carga {os.getloadavg()[0]:.1f}/{os.cpu_count()}"
             f" | livre {mem.get('MemAvailable', 0)} de {mem.get('MemTotal', 0)} MB"
             f", swap {mem.get('SwapTotal', 0) - mem.get('SwapFree', 0)} MB"
             f" | {max(graus, default='?')} C | rede {rede}"
             f" | disco {shutil.disk_usage(pasta_gravacoes(hub)).free / 1e9:.1f} GB"
             f" | {', '.join(f'{x[11]} {x[8]}%' for x in ativos if len(x) > 11)}\n")
    pasta = RAIZ / "estado" / "medidas"
    pasta.mkdir(parents=True, exist_ok=True)
    for velho in sorted(pasta.glob("*.txt"))[:-14]:
        velho.unlink()
    with (pasta / time.strftime("%Y-%m-%d.txt", agora)).open("a") as f:
        f.write(linha)
        f.flush()
        os.fsync(f.fileno())  # precisa estar no disco se tudo parar agora


def main(args):
    if len(args) == 3 and args[0] == "renomear":
        try:
            renomear(*args[1:])
            return 0
        except Erro as e:
            print(f"ERRO: {e}", file=sys.stderr)
            return 1
    if len(args) != 1 or args[0] not in ("iniciar", "configurar", "verificar", "limpar", "url", "medir",
                                         "telegram", "mqtt", "vigia", "kasa", "tapo", "renomeadas", "levar"):
        print(__doc__)
        return 2
    if args[0] == "iniciar":
        iniciar()
        return 0
    try:
        if args[0] == "telegram":
            telegram()
            return 0
        if args[0] == "kasa":
            kasa()
            return 0
        if args[0] == "tapo":
            tapo()
            return 0
        if args[0] == "vigia":
            vigia()
            return 0
        hub, cameras = carregar()
        if args[0] == "mqtt":
            mostrar_mqtt(cameras)
            return 0
        if args[0] == "renomeadas":  # para o instalar.sh: ha historico a levar?
            return 0 if nomes.ler(RAIZ)["pendentes"] else 1
        if args[0] == "levar":  # so com o hub parado
            nomes.levar_pendentes(RAIZ, pasta_gravacoes(hub))
            return 0
        if args[0] == "configurar":
            configurar(hub, cameras)
            return 0
    except Erro as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado.")
        return 1
    if args[0] == "verificar":
        return verificar(hub, cameras)
    elif args[0] == "limpar":
        limpar(hub)
    elif args[0] == "medir":
        medir(hub, cameras)
    else:
        print(url_tela(cameras))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
