"""Mantem uma porta local por camera EC71, de onde o go2rtc le o video.

Uso: ponte.py kasa.json (um processo por camera, religado se cair)
"""
import json
import os
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path[:0] = ["/ponte", "/ponte/.vendor/python-kasa"]
SILENCIO = 10       # segundos sem dados para desistir da conexao; o go2rtc desiste em 5
ESPERA_CHAVE = 60   # intervalo minimo entre pedidos de chave; dobra a cada falha
ESPERA_MAXIMA = 300


class CameraMuda(Exception):
    """A camera aceitou a conexao e nao mandou nada; nao e problema de chave."""


def log(texto):
    print(time.strftime("%d/%m %H:%M:%S"), f"[{os.environ['KASA_CAMERA_HOST']}]", texto, flush=True)


def uma_camera(porta):
    import chave
    import kasa_proxy

    trava, ultimo, espera = threading.Lock(), [0.0], [ESPERA_CHAVE]
    atual = [None]  # so uma conexao por vez: sobras de tentativas antigas ocupariam a camera

    def renovar():
        if time.time() - ultimo[0] < espera[0]:
            raise RuntimeError("esperando para pedir outra chave")
        ultimo[0] = time.time()
        # A chave atual continua sendo tentada a cada conexao, sem esperar.
        espera[0] = min(espera[0] * 2, ESPERA_MAXIMA)
        chave.obter()
        espera[0] = ESPERA_CHAVE
        log("Chave do video renovada")
    kasa_proxy.refresh_psk = renovar

    def abrir(caminho):
        """Conecta na camera; devolve (camera, estado, cabecalhos, vigia)."""
        with trava:
            if atual[0]:
                desistir(atual[0])
            camera = atual[0] = kasa_proxy.CameraConnection()
        vigia = Vigia(camera)
        try:
            camera.request(caminho, kasa_proxy.camera_authorization())
            return camera, *camera.read_headers(), vigia
        except Exception:
            vigia.parar()
            camera.close()
            if getattr(camera, "desistiu", False):
                raise CameraMuda("a camera nao respondeu") from None
            raise

    def desistir(camera):
        camera.desistiu = True
        camera.process.kill()

    class Vigia(threading.Thread):
        """Derruba a conexao que ficou muda; sem isso ela prenderia o video para sempre."""

        def __init__(self, camera):
            super().__init__(daemon=True)
            self.camera, self.ultimo, self.fim = camera, time.time(), threading.Event()
            self.start()

        def run(self):
            while not self.fim.wait(2):
                if time.time() - self.ultimo > SILENCIO:
                    log("A camera parou de mandar video")
                    desistir(self.camera)
                    return

        def parar(self):
            self.fim.set()

    class Porta(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 30

        def do_GET(self):
            self.close_connection = True
            camera = vigia = None
            try:
                try:
                    camera, estado, cab, vigia = abrir(self.path)
                except RuntimeError:  # Recusou antes de responder: a chave pode ter vencido.
                    with trava:
                        kasa_proxy.refresh_psk()
                    camera, estado, cab, vigia = abrir(self.path)
                log(f"Video aberto (HTTP {estado})")
                self.send_response(estado)
                for nome in ("Content-Type", "Transfer-Encoding"):
                    if nome.lower() in cab:
                        self.send_header(nome, cab[nome.lower()])
                self.send_header("Connection", "close")
                self.end_headers()
                while estado == 200 and (parte := camera.process.stdout.read(65536)):
                    vigia.ultimo = time.time()
                    self.wfile.write(parte)
            except (BrokenPipeError, ConnectionResetError, TimeoutError, ssl.SSLError):
                pass
            except Exception as e:
                log(f"Falhou: {chave.limpo(e)}")
                try:
                    self.send_error(502)
                except OSError:
                    pass
            finally:
                if vigia:
                    vigia.parar()
                if camera:
                    camera.close()

        def log_message(self, *a):
            pass

    kasa_proxy.ensure_proxy_certificate()
    servidor = ThreadingHTTPServer(("127.0.0.1", porta), Porta)
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(kasa_proxy.CERT_PATH, kasa_proxy.KEY_PATH)
    servidor.socket = contexto.wrap_socket(servidor.socket, server_side=True,
                                           do_handshake_on_connect=False)
    log(f"Pronta na porta {porta}")
    servidor.serve_forever()


def todas(arquivo):
    cfg = json.loads(Path(arquivo).read_text(encoding="utf-8"))
    processos = {}
    while True:
        for c in cfg["cameras"]:
            p = processos.get(c["nome"])
            if p is None or p.poll() is not None:
                ambiente = {**os.environ, "KASA_USERNAME": cfg["email"], "KASA_PASSWORD": cfg["senha"],
                            "KASA_CAMERA_HOST": c["ip"], "KASA_PSK_FILE": f"chave-{c['nome']}.json"}
                processos[c["nome"]] = subprocess.Popen(
                    [sys.executable, "-I", __file__, "--porta", str(c["porta"])], env=ambiente)
                time.sleep(1)
        time.sleep(5)


if __name__ == "__main__":
    if sys.argv[1] == "--porta":
        uma_camera(int(sys.argv[2]))
    else:
        todas(sys.argv[1])
