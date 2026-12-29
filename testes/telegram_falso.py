"""Imita a API do Telegram: guarda os envios e entrega comandos escritos em ENTRADA."""
import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

PASTA = Path(sys.argv[1])
ENTRADA, SAIDA, CAIU = PASTA / "entrada.txt", PASTA / "saida.txt", PASTA / "caiu"


class Api(BaseHTTPRequestHandler):
    def do_GET(self):  # Faz o papel do vigia externo.
        caiu = CAIU.exists()
        if not caiu:
            with (PASTA / "sinais.txt").open("a") as f:
                f.write(self.path + "\n")
        self.send_response(502 if caiu else 200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        corpo = self.rfile.read(int(self.headers["Content-Length"]))
        metodo = self.path.rsplit("/", 1)[1]
        if self.headers["Content-Type"].startswith("application/x-www-form"):
            campos = dict(parse_qsl(corpo.decode(), keep_blank_values=True))
        elif b"form-data" not in corpo:  # Como o verdadeiro: multipart vazio e recusado.
            self.send_error(400)
            return
        else:
            campos = {n.decode(): v.decode() for n, v in re.findall(
                rb'name="(\w+)"\r\n\r\n(.*?)\r\n--', corpo, re.S)}
        codigo, r = 200, {}
        if CAIU.exists():
            codigo, r = 502, {}
        elif metodo == "getMe":
            r = {"username": "HubTesteBot"}
        elif metodo == "getUpdates":
            fim = time.time() + min(int(campos["timeout"]), 2)
            while True:
                linhas = ENTRADA.read_text().splitlines() if ENTRADA.exists() else []
                r = [{"update_id": i + 1, "message": {
                    "chat": {"id": -42, "title": "Casa"}, "text": t}}
                    for i, t in enumerate(linhas) if i + 1 >= int(campos["offset"])]
                if r or time.time() > fim:
                    break
                time.sleep(0.2)
        else:
            foto = re.search(rb"image/jpeg\r\n\r\n(\xff\xd8.*\xff\xd9)", corpo, re.S)
            if foto:
                (PASTA / "foto.jpg").write_bytes(foto[1])
            video = re.search(rb"video/mp4\r\n\r\n(.*)\r\n--", corpo, re.S)
            if video:
                (PASTA / "clipe.mp4").write_bytes(video[1])
            texto = campos.get("text") or campos.get("caption")
            with SAIDA.open("a") as f:
                f.write(f"{campos['chat_id']} {'FOTO' if foto else 'VIDEO' if video else 'TEXTO'} {texto!r}\n")
        dados = json.dumps({"ok": codigo == 200, "result": r}).encode()
        self.send_response(codigo)
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("127.0.0.1", 8099), Api).serve_forever()
