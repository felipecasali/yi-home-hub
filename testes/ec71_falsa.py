"""Imita o video de uma EC71 2.4.x: TLS com chave (PSK) na porta 19443 e multipart com H.264 e audio.

Uso: ec71_falsa.py <psk_id> <psk_key>. Cena parada, com um vulto entre 25 e 35 s de cada conexao.
"""
import subprocess
import sys
import time

CENA = ("color=gray:s=1920x1080:r=15,noise=alls=12:allf=t[f];color=white:s=300x480:r=15[v];"
        "[f][v]overlay=x='if(lt(mod(t,35),25),-600,(mod(t,35)-25)*180)':y=300")

while True:
    tls = subprocess.Popen(
        ["openssl", "s_server", "-accept", "19443", "-nocert", "-naccept", "1", "-tls1_2",
         "-psk_identity", sys.argv[1], "-psk", sys.argv[2].encode().hex(),
         "-cipher", "ECDHE-PSK-AES128-CBC-SHA256:@SECLEVEL=0", "-quiet"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    pedido = b""
    while b"\r\n\r\n" not in pedido and (b := tls.stdout.read(1)):
        pedido += b
    if not pedido:
        tls.wait()
        time.sleep(0.3)
        continue
    video = subprocess.Popen(
        ["ffmpeg", "-loglevel", "error", "-re", "-f", "lavfi", "-i", CENA, "-c:v", "libx264",
         "-preset", "ultrafast", "-tune", "zerolatency", "-x264-params", "slices=1", "-g", "30",
         "-pix_fmt", "yuv420p", "-bsf:v", "h264_metadata=aud=insert", "-f", "h264", "-"],
        stdout=subprocess.PIPE)
    try:
        tls.stdin.write(b"HTTP/1.0 200 OK\r\n"
                        b"Content-Type: multipart/x-mixed-replace;boundary=data-boundary--\r\n\r\n")
        dados, aud = b"", b"\0\0\0\1\x09"
        while parte := video.stdout.read1(65536):
            dados += parte
            while (fim := dados.find(aud, 5)) > 0:
                quadro, dados = dados[:fim], dados[fim:]
                for tipo, corpo in (("video/x-h264", quadro), ("audio/g711u", b"\xff" * 533)):
                    tls.stdin.write(f"--data-boundary--\r\nContent-Type: {tipo}\r\nContent-Length: "
                                    f"{len(corpo)}\r\nX-Timestamp: {time.time():.3f}\r\n\r\n".encode()
                                    + corpo + b"\r\n")
                tls.stdin.flush()
    except OSError:
        pass
    video.kill()
    tls.kill()
    tls.wait()
