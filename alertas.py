#!/usr/bin/env python3
"""Alertas do hub: ouve o movimento das cameras (MQTT) e avisa no Telegram.

Roda no container "alertas", com a configuracao que o hub.py gera.
"""
import base64
import functools
import json
import os
import queue
import select
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

TIPOS = {"motion_start": "Movimento", "human": "Pessoa", "vehicle": "Veículo", "animal": "Animal"}
MODOS = {"/ligar": "ligado", "/auto": "auto", "/desligar": "desligado"}
AJUDA = ("/fotos: foto de todas as câmeras agora\n"
         "/status: situação das câmeras e dos avisos\n"
         "/ligar: avisar o tempo todo\n"
         "/auto: avisar só no horário configurado\n"
         "/desligar: parar os avisos de movimento")


def log(texto):
    print(datetime.now().strftime("%d/%m %H:%M:%S"), texto, flush=True)


# ---------------------------------------------------------------- Telegram

class ErroTelegram(Exception):
    def __init__(self, codigo, descricao, parametros=None):
        super().__init__(f"{codigo}: {descricao}")
        self.codigo, self.parametros = codigo, parametros or {}


class Telegram:
    def __init__(self, token, api="https://api.telegram.org"):
        self.base = f"{api}/bot{token}/"

    def chamar(self, metodo, campos=None, foto=None, espera=30, video=None):
        """Chama a API. Erro de rede vira OSError; recusa vira ErroTelegram."""
        limite, corpo = uuid.uuid4().hex, b""
        tipo = f"multipart/form-data; boundary={limite}"
        if not foto and not video:
            # O Telegram recusa (400) um multipart vazio, como seria o do getMe.
            tipo = "application/x-www-form-urlencoded"
            corpo = urllib.parse.urlencode(campos or {}).encode()
        else:
            for nome, valor in (campos or {}).items():
                corpo += (f'--{limite}\r\nContent-Disposition: form-data; name="{nome}"'
                          f"\r\n\r\n{valor}\r\n").encode()
            campo, arquivo, mime = (("video", "clipe.mp4", "video/mp4") if video
                                    else ("photo", "foto.jpg", "image/jpeg"))
            corpo += (f'--{limite}\r\nContent-Disposition: form-data; name="{campo}"; '
                      f'filename="{arquivo}"\r\nContent-Type: {mime}\r\n\r\n').encode()
            corpo += (video or foto) + f"\r\n--{limite}--\r\n".encode()
        req = urllib.request.Request(self.base + metodo, data=corpo, headers={"Content-Type": tipo})
        try:
            with urllib.request.urlopen(req, timeout=espera) as r:
                return json.load(r)["result"]
        except urllib.error.HTTPError as e:
            try:
                d = json.load(e)
            except ValueError:
                d = {}
            raise ErroTelegram(e.code, d.get("description", "erro"), d.get("parameters")) from None
        except ValueError as e:
            raise OSError("resposta invalida") from e


def sinal(url):
    """Avisa o vigia externo que o hub esta vivo. Devolve se ele recebeu."""
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            return r.status == 200
    except OSError:
        return False


# ---------------------------------------------------------------- MQTT

def _texto(s):
    b = s.encode()
    return struct.pack(">H", len(b)) + b


def _pacote(tipo, corpo):
    n, tam = len(corpo), b""
    while True:
        n, resto = divmod(n, 128)
        tam += bytes([resto | (128 if n else 0)])
        if not n:
            return bytes([tipo]) + tam + corpo


def _ler(s, n):
    dados = b""
    while len(dados) < n:
        parte = s.recv(n - len(dados))
        if not parte:
            raise ConnectionError("conexao fechada")
        dados += parte
    return dados


def _ler_pacote(s):
    tipo, tam, peso = _ler(s, 1)[0], 0, 1
    while True:
        b = _ler(s, 1)[0]
        tam += (b & 127) * peso
        peso *= 128
        if b < 128:
            return tipo, _ler(s, tam)


def ouvir_mqtt(host, porta, usuario, senha, topicos, ao_conectar, ao_receber):
    """Assina os topicos e entrega (topico, mensagem, retida) ate a conexao cair."""
    with socket.create_connection((host, porta), timeout=20) as s:
        s.sendall(_pacote(0x10, _texto("MQTT") + bytes([4, 0xC2]) + struct.pack(">H", 60)
                          + _texto("yi-hub-alertas") + _texto(usuario) + _texto(senha)))
        tipo, corpo = _ler_pacote(s)
        if tipo != 0x20 or corpo[1] != 0:
            raise ConnectionError("login recusado")
        s.sendall(_pacote(0x82, b"\0\1" + b"".join(_texto(t) + b"\0" for t in topicos)))
        ao_conectar()
        sem_resposta = 0
        while True:
            try:
                s.settimeout(20)
                if not s.recv(1, socket.MSG_PEEK):
                    raise ConnectionError("conexao fechada")
            except TimeoutError:
                sem_resposta += 1
                if sem_resposta > 3:
                    raise ConnectionError("sem resposta") from None
                s.sendall(b"\xc0\0")
                continue
            sem_resposta = 0
            tipo, corpo = _ler_pacote(s)
            if tipo >> 4 == 3:
                n = struct.unpack(">H", corpo[:2])[0]
                inicio = 2 + n + (2 if tipo & 6 else 0)
                ao_receber(corpo[2:2 + n].decode(errors="replace"),
                           corpo[inicio:].decode(errors="replace"), bool(tipo & 1))


# ---------------------------------------------------------------- Movimento na imagem

LARGURA, ALTURA = 96, 54
ANTES = 10            # segundos do clipe antes do movimento
MAXIMO_CLIPES = 500   # na fila, enquanto nao ha internet
HISTORICO = "http://127.0.0.1:9996"  # MediaMTX


class Detector:
    """Compara cada quadro pequeno, em cinza, com o fundo aprendido da cena."""

    def __init__(self, area_minima):
        self.minimo = LARGURA * ALTURA * area_minima / 100
        self.fundo, self.seguidos = None, 0
        self.trocas = 0  # quadros em que a cena toda mudou, esquecidos aos poucos

    def quadro(self, q):
        if self.fundo is None:
            self.fundo = [float(p) for p in q]
            return False
        mudou = sum(1 for p, f in zip(q, self.fundo) if p - f > 25 or f - p > 25)
        if mudou > len(q) * 0.7:
            # A cena toda mudou: luz acesa ou visao noturna. Aprende a nova e segue. Se ela
            # muda varias vezes em poucos segundos, e alguem bem perto da camera.
            self.fundo, self.seguidos = [float(p) for p in q], 0
            self.trocas += 1
            return self.trocas > 3
        self.trocas = max(0, self.trocas - 0.1)
        self.fundo = [f + (p - f) * 0.05 for p, f in zip(q, self.fundo)]
        self.seguidos = self.seguidos + 1 if mudou >= self.minimo else 0
        return self.seguidos >= 2  # dois quadros seguidos, para ignorar falhas de imagem


# ---------------------------------------------------------------- Regras

def no_horario(horario, agora):
    """horario: "sempre" ou "HH:MM-HH:MM", que pode passar da meia-noite."""
    if horario == "sempre":
        return True
    inicio, fim = horario.split("-")
    hora = agora.strftime("%H:%M")
    return inicio <= hora < fim if inicio < fim else hora >= inicio or hora < fim


class Alertas:
    def __init__(self, cfg, pasta_gravacoes="/gravacoes", pasta_estado="/estado"):
        self.cfg = cfg
        self.cameras = {c["nome"]: c for c in cfg["cameras"]}
        self.tg = Telegram(cfg["token"], cfg.get("api", "https://api.telegram.org"))
        self.gravacoes = Path(pasta_gravacoes)
        self.arquivo = Path(pasta_estado) / "alertas.json"
        self.estado = {"modo": "auto", "chat": cfg["chat"], "chat_original": cfg["chat"]}
        try:
            salvo = json.loads(self.arquivo.read_text())
            if salvo.get("chat_original") == cfg["chat"]:
                self.estado.update(salvo)
        except (OSError, ValueError):
            pass
        self.eventos = Path(pasta_estado) / "eventos"
        self.clipes = Path(pasta_estado) / "clipes"  # a fila fica em disco: sobrevive a reinicios
        self.fim_clipe = {}   # camera -> ate quando vai o ultimo clipe pedido
        self.anotado = {}     # (camera, tipo) -> momento da ultima anotacao
        self.visto = {}       # camera -> ultimo movimento percebido, avisado ou nao
        self.ultimo = {}      # (camera, tipo) -> momento do ultimo aviso
        self.conectadas = {}  # camera -> True/False, conforme ela diz ao MQTT
        self.problemas = {}   # (camera, problema) -> [desde, ja avisado]
        self.ouvindo = False  # ligado ao MQTT, ou seja, apto a receber movimento
        self.conferido = time.time()
        self.sinal_ok = None  # momento do ultimo sinal recebido pelo vigia externo
        self.fotos = queue.Queue(maxsize=50)
        self.saida = queue.Queue(maxsize=200)
        self.miniaturas = queue.Queue(maxsize=20)
        self.ultima_miniatura = {}  # camera -> momento da ultima foto para a lista

    # --- estado

    def salvar(self):
        tmp = self.arquivo.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self.estado))
            tmp.replace(self.arquivo)
        except OSError as e:
            log(f"Nao consegui salvar o estado: {e}")

    def ativo(self, agora=None):
        modo = self.estado["modo"]
        return modo == "ligado" or (
            modo == "auto" and no_horario(self.cfg["horario"], agora or datetime.now()))

    def descrever_modo(self):
        if self.estado["modo"] == "desligado":
            return "Avisos de movimento DESLIGADOS. Use /auto ou /ligar para voltar."
        if self.estado["modo"] == "ligado" or self.cfg["horario"] == "sempre":
            return "Avisos de movimento ligados o tempo todo."
        inicio, fim = self.cfg["horario"].split("-")
        return f"Avisos de movimento das {inicio} às {fim}."

    # --- entrada: MQTT

    def esquecer_mqtt(self):
        for nome in list(self.conectadas):
            if self.cameras[nome]["movimento"] != "hub":
                self.conectadas.pop(nome, None)

    def ao_conectar(self):
        self.esquecer_mqtt()
        self.ouvindo = True
        log("Ouvindo as cameras")

    def ao_receber(self, topico, mensagem, retida):
        nome, _, assunto = topico.partition("/")
        if nome not in self.cameras:
            return
        if self.cameras[nome]["movimento"] == "hub":
            return
        if assunto == "status":
            self.conectadas[nome] = mensagem == "online"
        elif assunto == "motion_detection" and mensagem in TIPOS and not retida:
            self.evento(nome, mensagem)

    def evento(self, nome, tipo, agora=None):
        agora = agora or time.time()
        self.visto[nome] = agora
        self.anotar(nome, tipo, agora)
        if not self.ativo(datetime.fromtimestamp(agora)):
            return
        if agora - self.ultimo.get((nome, tipo), 0) < self.cfg["intervalo_segundos"]:
            return
        self.ultimo[nome, tipo] = agora
        hora = datetime.fromtimestamp(agora).strftime("%d/%m %H:%M:%S")
        log(f"{TIPOS[tipo]} em {nome}")
        self._por(self.fotos, (nome, f"🚨 {TIPOS[tipo]}: {nome}\n{hora}"))
        self.pedir_clipe(nome, tipo, agora)

    def pedir_clipe(self, nome, tipo, agora):
        depois = self.cfg.get("clipe_segundos", 20)
        if not depois or self.cameras[nome]["gravar"] == "nao" or agora < self.fim_clipe.get(nome, 0):
            return
        self.fim_clipe[nome] = agora + depois
        hora = datetime.fromtimestamp(agora).strftime("%d/%m %H:%M:%S")
        pedido = {"nome": nome, "inicio": agora - ANTES, "fim": agora + depois,
                  "texto": f"🎬 {TIPOS[tipo]}: {nome}\n{hora}"}
        try:
            self.clipes.mkdir(exist_ok=True)
            arquivo = self.clipes / f"{int(agora * 1000)}_{nome}.json"
            arquivo.with_suffix(".tmp").write_text(json.dumps(pedido))
            arquivo.with_suffix(".tmp").replace(arquivo)
            for velho in sorted(self.clipes.glob("*.json"))[:-MAXIMO_CLIPES]:
                velho.unlink(missing_ok=True)
                log("Fila de clipes cheia: descartei o mais antigo")
        except OSError as e:
            log(f"Nao consegui guardar o pedido de clipe: {e}")

    def anotar(self, nome, tipo, agora):
        """Guarda o movimento para a linha do tempo, mesmo com os avisos desligados."""
        if agora - self.anotado.get((nome, tipo), 0) < 20:
            return
        self.anotado[nome, tipo] = agora
        dia = datetime.fromtimestamp(agora).strftime("%Y-%m-%d")
        try:
            self.eventos.mkdir(exist_ok=True)
            if not (self.eventos / f"{dia}.txt").exists():
                validade = agora - (self.cfg.get("dias_gravacao", 7) + 1) * 86400
                for velho in self.eventos.glob("*.txt"):
                    if velho.stat().st_mtime < validade:
                        velho.unlink()
                        shutil.rmtree(velho.with_suffix(""), ignore_errors=True)
            with (self.eventos / f"{dia}.txt").open("a") as f:
                f.write(f"{int(agora)} {nome} {tipo}\n")
        except OSError as e:
            log(f"Nao consegui anotar o movimento: {e}")
            return
        # A pagina junta os movimentos seguidos e mostra a foto do primeiro: uma por minuto basta.
        if agora - self.ultima_miniatura.get(nome, 0) >= 60:
            self.ultima_miniatura[nome] = agora
            self._por(self.miniaturas, (nome, self.eventos / dia / f"{int(agora)}_{nome}.jpg"))

    @staticmethod
    def _por(fila, item):
        while True:
            try:
                return fila.put_nowait(item)
            except queue.Full:  # Descarta o mais antigo; o novo importa mais.
                try:
                    fila.get_nowait()
                    log("Fila cheia: descartei um aviso antigo")
                except queue.Empty:
                    pass

    def avisar(self, texto, foto=None):
        self._por(self.saida, (texto, foto))

    # --- hub: foto e saude das cameras

    def _go2rtc(self, caminho, nome, extra=""):
        req = urllib.request.Request(f"http://127.0.0.1:1984/api/{caminho}?src={nome}{extra}")
        chave = base64.b64encode(f"{self.cfg['usuario']}:{self.cfg['senha']}".encode()).decode()
        req.add_header("Authorization", f"Basic {chave}")
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.read() or None
        except OSError:
            return None

    def foto(self, nome):
        return self._go2rtc("frame.jpeg", nome)

    def tem_imagem(self, nome):
        if self.cameras[nome]["gravar"] == "nao":
            return self._go2rtc("frame.mp4", nome) is not None
        try:
            # Os nomes comecam pela data, entao o maior e o mais novo.
            pasta = self.gravacoes / nome
            novo = max(n for n in os.listdir(pasta) if n.endswith(".mp4"))
            return time.time() - (pasta / novo).stat().st_mtime < 60
        except (OSError, ValueError):
            return False

    def conferir(self):
        """Avisa quando um problema dura mais que a tolerancia, e quando acaba."""
        agora = time.time()
        for nome, c in self.cameras.items():
            imagem = self.tem_imagem(nome)
            self._problema(nome, "imagem", not imagem, agora,
                           f"⚠️ {nome} está sem imagem. Ela pode ter sido desligada ou perdido o Wi-Fi."
                           + (" Se ela usa cartão e Tapo Care juntos, desligue um dos dois: isso corta"
                              " o vídeo para o hub." if c.get("modelo") == "tapo" else ""),
                           f"✅ {nome} voltou a ter imagem.")
            # Sem imagem, o primeiro aviso ja basta.
            if c["movimento"] != "nao" and imagem:
                dica = ("Confira a página MQTT do yi-hack nela." if c["movimento"] == "camera"
                        else "O hub não está conseguindo ler o vídeo dela.")
                self._problema(nome, "movimento", not self.conectadas.get(nome), agora,
                               f"⚠️ {nome} tem imagem, mas está sem avisos de movimento. " + dica,
                               f"✅ {nome} voltou a ter avisos de movimento.")

    def _problema(self, nome, tipo, ruim, agora, texto_ruim, texto_bom):
        chave = (nome, tipo)
        if not ruim:
            if self.problemas.pop(chave, [0, False])[1]:
                self.avisar(texto_bom)
            return
        p = self.problemas.setdefault(chave, [agora, False])
        if not p[1] and agora - p[0] >= self.cfg["tolerancia_segundos"]:
            p[1] = True
            log(f"Problema em {nome}: {tipo}")
            self.avisar(texto_ruim)

    # --- comandos recebidos no grupo

    def comando(self, texto):
        cmd = texto.split()[0].split("@")[0].lower() if texto.split() else ""
        if cmd in MODOS:
            self.estado["modo"] = MODOS[cmd]
            self.salvar()
            self.avisar(self.descrever_modo())
        elif cmd == "/status":
            linhas = [self.descrever_modo()]
            for nome, c in self.cameras.items():
                partes = ["com imagem" if self.tem_imagem(nome) else "SEM IMAGEM"]
                if c["movimento"] != "nao":
                    partes.append("avisa movimento" if self.conectadas.get(nome)
                                  else "NÃO avisa movimento")
                if nome in self.visto:
                    partes.append("último movimento " + datetime.fromtimestamp(
                        self.visto[nome]).strftime("%d/%m %H:%M:%S"))
                linhas.append(f"{nome}: {', '.join(partes)}")
            linhas.append(self.descrever_vigia())
            self.avisar("\n".join(linhas))
        elif cmd == "/fotos":
            hora = datetime.now().strftime("%d/%m %H:%M:%S")
            for nome in self.cameras:
                self._por(self.fotos, (nome, f"📷 {nome}\n{hora}"))
        elif cmd in ("/ajuda", "/start", "/help"):
            self.avisar(AJUDA)

    # --- tarefas, cada uma na sua thread

    def tarefa_mqtt(self):
        try:
            ouvir_mqtt("127.0.0.1", 1883, "hub", self.cfg["mqtt_senha"],
                       ["+/motion_detection", "+/status"], self.ao_conectar, self.ao_receber)
        finally:
            self.ouvindo = False
            self.esquecer_mqtt()

    def vigiar_imagem(self, nome):
        """Procura movimento na imagem de baixa resolucao, a 2 quadros por segundo."""
        detector, tamanho = Detector(self.cameras[nome]["area_movimento"]), LARGURA * ALTURA
        p = subprocess.Popen(
            ["ffmpeg", "-loglevel", "error", "-skip_loop_filter", "all", "-rtsp_transport", "tcp", "-timeout", "15000000",
             # O relogio do video salta quando a camera reconecta, e o filtro fps pararia de
             # entregar quadros. Vale a hora de chegada.
             "-use_wallclock_as_timestamps", "1",
             "-i", f"rtsp://127.0.0.1:8554/{nome}?video", "-an", "-threads", "1",
             "-vf", f"fps=2,scale={LARGURA}:{ALTURA}:flags=area,format=gray",
             "-f", "rawvideo", "-"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            while True:
                q = b""
                while len(q) < tamanho:
                    if not select.select([p.stdout], [], [], 30)[0]:
                        log(f"O video de {nome} parou; ligo o detector de novo")
                        return
                    if not (parte := os.read(p.stdout.fileno(), tamanho - len(q))):
                        return
                    q += parte
                self.conectadas[nome] = True
                if detector.quadro(q):
                    self.evento(nome, "motion_start")
        finally:
            self.conectadas[nome] = False
            p.kill()
            p.wait()
            time.sleep(5)

    def tarefa_fotos(self):
        nome, texto = self.fotos.get()
        foto = self.foto(nome)
        self.avisar(texto if foto else texto + "\n(não consegui a foto)", foto)

    def tarefa_miniaturas(self):
        nome, arquivo = self.miniaturas.get()
        foto = self._go2rtc("frame.jpeg", nome, "&width=320")
        if foto:
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            tmp = arquivo.with_suffix(".tmp")
            tmp.write_bytes(foto)
            tmp.replace(arquivo)

    def tarefa_saida(self):
        texto, foto = self.saida.get()
        while True:
            campos = {"chat_id": self.estado["chat"], "caption" if foto else "text": texto}
            try:
                self.tg.chamar("sendPhoto" if foto else "sendMessage", campos, foto)
                return
            except ErroTelegram as e:
                if e.codigo == 429 or e.codigo >= 500:
                    time.sleep(min(e.parametros.get("retry_after", 5), 60))
                elif "migrate_to_chat_id" in e.parametros:  # O grupo virou supergrupo.
                    self.estado["chat"] = e.parametros["migrate_to_chat_id"]
                    self.salvar()
                elif foto:
                    log(f"Telegram recusou a foto ({e}); envio so o texto")
                    foto = None
                else:
                    log(f"Telegram recusou o aviso ({e})")
                    return
            except OSError as e:
                log(f"Sem acesso ao Telegram ({type(e).__name__}); tento de novo")
                time.sleep(5)

    def cortar(self, p):
        """Corta o clipe da gravacao. Devolve (video, campos), ou None se nada foi gravado."""
        def iso(t):
            return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")

        busca = urllib.parse.urlencode({"path": p["nome"], "start": iso(p["inicio"]), "end": iso(p["fim"])})
        try:
            with urllib.request.urlopen(f"{HISTORICO}/list?{busca}", timeout=15) as r:
                partes = json.load(r)
        except urllib.error.HTTPError:  # Nada gravado neste horario.
            return None
        trechos = []
        for x in partes:
            de = datetime.fromisoformat(x["start"]).timestamp()
            de, ate = max(de, p["inicio"]), min(de + x["duration"], p["fim"])
            trechos.append((ate - de, de))
        if not trechos or max(trechos)[0] < 1:
            return None
        duracao, de = max(trechos)  # Se a imagem caiu no meio, fica o maior pedaco.
        busca = urllib.parse.urlencode({"path": p["nome"], "start": iso(de), "duration": f"{duracao:.3f}"})
        saida = self.clipes / "clipe.mp4"
        # O video vai como foi gravado; so o som muda, para um formato que o Telegram toca.
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-rw_timeout", "30000000",
                            "-i", f"{HISTORICO}/get?{busca}", "-map", "0:v:0", "-map", "0:a:0?",
                            "-c:v", "copy", "-c:a", "aac", "-b:a", "48k", "-ac", "1",
                            "-movflags", "+faststart", str(saida)],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        if r.returncode:
            log(f"Falha ao cortar o clipe: {r.stderr.decode(errors='replace')[-200:].strip()}")
            return None
        medidas = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                                  "stream=width,height", "-of", "csv=p=0", str(saida)],
                                 capture_output=True, text=True, timeout=30).stdout.strip().split(",")
        campos = {"duration": round(duracao), "supports_streaming": "true"}
        if len(medidas) == 2:
            campos.update(width=medidas[0], height=medidas[1])
        return saida.read_bytes(), campos

    def tarefa_clipes(self):
        """Envia os clipes, do mais antigo ao mais novo. So tira da fila o que foi entregue."""
        time.sleep(1)
        for arquivo in sorted(self.clipes.glob("*.json")):
            try:
                p = json.loads(arquivo.read_text())
            except ValueError:
                arquivo.unlink()
                continue
            if time.time() < p["fim"] + 3:  # Espera a gravacao chegar ao disco.
                continue
            clipe = self.cortar(p)
            if not clipe:
                if time.time() - p["fim"] > 120:
                    log(f"Sem gravacao para o clipe de {p['nome']}")
                    arquivo.unlink()
                continue
            if self.enviar_clipe(p["texto"], *clipe):
                arquivo.unlink()

    def enviar_clipe(self, texto, video, campos):
        """Devolve se o clipe pode sair da fila."""
        try:
            # Sem som de aviso: a foto do mesmo movimento ja tocou.
            self.tg.chamar("sendVideo", {"chat_id": self.estado["chat"], "caption": texto,
                                         "disable_notification": "true", **campos},
                           video=video, espera=300)
            return True
        except ErroTelegram as e:
            if e.codigo == 429 or e.codigo >= 500:
                time.sleep(min(e.parametros.get("retry_after", 5), 60))
            elif "migrate_to_chat_id" in e.parametros:
                self.estado["chat"] = e.parametros["migrate_to_chat_id"]
                self.salvar()
            else:
                log(f"Telegram recusou o clipe ({e})")
                self.avisar(texto + "\n(o Telegram recusou o clipe; veja em Gravações)")
                return True
        except OSError as e:
            log(f"Clipe na fila, sem acesso ao Telegram ({type(e).__name__})")
            time.sleep(10)
        return False

    def tarefa_comandos(self):
        for u in self.tg.chamar("getUpdates", {"timeout": 50, "offset": self.proximo}, espera=70):
            self.proximo = u["update_id"] + 1
            m = u.get("message") or {}
            if m.get("chat", {}).get("id") == self.estado["chat"] and m.get("text"):
                self.comando(m["text"])

    def tarefa_saude(self):
        time.sleep(self.cfg["conferir_segundos"])
        self.conferir()
        self.conferido = time.time()

    def saudavel(self):
        """So da sinal de vida se o hub ainda consegue perceber algo errado."""
        return self.ouvindo and time.time() - self.conferido < 600

    def tarefa_vigia(self):
        if self.saudavel():
            if sinal(self.cfg["vigia"]):
                if not self.sinal_ok:
                    log("O vigia externo recebeu o sinal")
                self.sinal_ok = time.time()
            else:
                log("O vigia externo nao recebeu o sinal")
        else:
            log("Sem sinal ao vigia: o hub nao esta ouvindo as cameras")
        time.sleep(self.cfg.get("vigia_segundos", 60))

    def descrever_vigia(self):
        if not self.cfg.get("vigia"):
            return "Vigia externo: não configurado"
        if self.sinal_ok and time.time() - self.sinal_ok < 180:
            return "Vigia externo: funcionando"
        return "Vigia externo: SEM SINAL"

    def rodar(self):
        self.proximo = 0

        def repetir(tarefa):
            while True:
                try:
                    tarefa()
                except Exception as e:  # Uma falha nao pode calar os alertas.
                    log(f"{getattr(tarefa, '__name__', 'imagem')}: {type(e).__name__}: {e}")
                    time.sleep(5)

        self.avisar("🟢 Hub ligado. " + self.descrever_modo() + "\n\n" + AJUDA)
        tarefas = [self.tarefa_mqtt, self.tarefa_fotos, self.tarefa_saida, self.tarefa_comandos,
                   self.tarefa_saude, self.tarefa_clipes, self.tarefa_miniaturas]
        if self.cfg.get("vigia"):
            tarefas.append(self.tarefa_vigia)
        for nome, c in self.cameras.items():
            if c["movimento"] == "hub":
                tarefas.append(functools.partial(self.vigiar_imagem, nome))
        threads = [threading.Thread(target=repetir, args=(t,), daemon=True) for t in tarefas]
        for t in threads:
            t.start()
        for t in threads:
            t.join()


if __name__ == "__main__":
    Alertas(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))).rodar()
