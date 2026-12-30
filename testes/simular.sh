#!/usr/bin/env bash
# Sobe o hub numa pasta temporaria, com duas cameras simuladas, e verifica.
set -euo pipefail
[ "$(id -u)" != 0 ] || { echo "Rode sem sudo, como o hub roda de verdade."; exit 1; }
RAIZ=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
export COMPOSE_PROJECT_NAME=yi-hub-teste
cp -r "$RAIZ"/hub.py "$RAIZ"/alertas.py "$RAIZ"/nomes.py "$RAIZ"/docker-compose.yml "$RAIZ"/pagina "$T"
chmod 755 "$T"
fim() {
  cd "$T"
  [ -f .env ] && docker compose down -t 2 >/dev/null 2>&1 || true
  docker rm -f yi-cam-teste >/dev/null 2>&1 || true
  jobs -p | xargs -r kill 2>/dev/null || true
  rm -rf "$T"
}
trap fim EXIT
cd "$T"

# "Camera": servidor RTSP com senha, usada pelas duas cameras.
cat > cam.yml <<'C'
rtspAddress: :1554
rtspTransports: [tcp]
rtmp: false
hls: false
webrtc: false
srt: false
moq: false
authInternalUsers:
  - user: camera
    pass: "p@ss#1"
    permissions: [{action: read}, {action: publish}]
paths: {all_others: {}}
C
docker run -d --name yi-cam-teste --network host -v "$T/cam.yml:/mediamtx.yml:ro" \
  bluenviron/mediamtx:1.23.0 >/dev/null
sleep 2
for s in 0:1280x720 1:640x360; do
  ffmpeg -loglevel error -re -f lavfi -i "testsrc=s=${s#*:}:r=15" -c:v libx264 -preset ultrafast \
    -g 30 -pix_fmt yuv420p -rtsp_transport tcp \
    -f rtsp "rtsp://camera:p%40ss%231@127.0.0.1:1554/ch0_${s%%:*}.h264" 2>/dev/null &
done
sleep 3

cat > cameras.toml <<'C'
[hub]
senha = "teste-á#1"
espaco_livre_gb = 0
[[camera]]
nome = "entrada"
ip = "127.0.0.1:1554"
usuario = "camera"
senha = "p@ss#1"
[[camera]]
nome = "fundos"
ip = "127.0.0.1:1554"
usuario = "camera"
senha = "p@ss#1"
gravar = "baixa"
C
python3 hub.py configurar
docker compose up -d >/dev/null 2>&1
sleep 12
python3 hub.py verificar

IP=$(hostname -I | awk '{print $1}')
SEM=$(curl -s --noproxy "$IP" -o /dev/null -w '%{http_code}' "http://$IP:1984/api/streams")
COM=$(curl -s --noproxy "$IP" -o /dev/null -w '%{http_code}' -u 'hub:teste-á#1' "http://$IP:1984/api/streams")
echo "Pela rede: sem senha $SEM, com senha $COM"
[ "$SEM" = 401 ] && [ "$COM" = 200 ]
# O video (WebSocket) aceita o cookie sozinho, e so com ele: o Safari nao repete a senha ali.
ws() { curl -s --noproxy "$IP" -o /dev/null -w '%{http_code}' -m 3 --http1.1 -H 'Connection: Upgrade' \
  -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGVzdGVkb2h1YjEyMzQ1Ng==' \
  "$@" "http://$IP:1984/api/ws?src=entrada" || true; }
COOKIE=$(curl -s --noproxy "$IP" -o /dev/null -D - -u 'hub:teste-á#1' "http://$IP:1984/" | grep -oi 'yi_hub=[0-9a-f]*')
curl -s --noproxy "$IP" -D - "http://$IP:1984/" | { ! grep -i set-cookie; }
[ "$(ws -b "$COOKIE")" = 101 ] && [ "$(ws)" = 401 ] && [ "$(ws -b "${COOKIE}x")" = 401 ]
echo "Login unico: OK"

# Tela de entrada do hub no lugar da janela do navegador.
R=$(curl -s --noproxy "$IP" -i "http://$IP:1984/")
grep -q 'id="senha"' <<<"$R" && ! grep -qiE 'www-authenticate|set-cookie' <<<"$R" || { echo "FALHA: tela de entrada"; exit 1; }
R=$(curl -s --noproxy "$IP" -o /dev/null -D - -u 'hub:errada' "http://$IP:1984/entrar")
grep -q ' 403' <<<"$R" && ! grep -qi 'set-cookie' <<<"$R" || { echo "FALHA: senha errada"; exit 1; }
curl -s --noproxy "$IP" -o /dev/null -D - -u 'hub:teste-á#1' "http://$IP:1984/entrar" | grep -qi "$COOKIE"
echo "Tela de entrada: OK"

# Icone e nome do app saem sem senha, mas nunca com o cookie de login.
for u in manifest.json apple-touch-icon.png icone-192.png icone-512.png; do
  R=$(curl -s --noproxy "$IP" -o /dev/null -D - "http://$IP:1984/$u")
  grep -q ' 200' <<<"$R" || { echo "FALHA: $u pede senha"; exit 1; }
  if grep -qi 'yi_hub' <<<"$R"; then echo "FALHA: $u entrega o login"; exit 1; fi
done
for u in "" index.html historico.html estilo.css comum.js manifest.json/ icone-192.png/../api/streams api/streams; do
  [ "$(curl -s --path-as-is --noproxy "$IP" -o /dev/null -w '%{http_code}' "http://$IP:1984/$u")" = 401 ] || { echo "FALHA: /$u sem senha"; exit 1; }
done
echo "App: OK"

# Historico: lista e trecho de video so com senha, e o MediaMTX nao aparece na rede.
H="http://$IP:1984/historico"
ARQ=$(curl -s --noproxy "$IP" -b "$COOKIE" "$H/arquivos/entrada/" | grep -o '20[0-9_-]*[Z+-][0-9]*\.mp4' | head -1)
DE=$(date -u -d "${ARQ:0:10} $(echo "${ARQ:11:8}" | tr - :) $(echo "$ARQ" | sed -E 's/.*_([^_]*)\.mp4/\1/') + 2 sec" +%FT%TZ)
curl -s --noproxy "$IP" -b "$COOKIE" -o trecho.mp4 "$H/video?path=entrada&start=$DE&duration=5&format=mp4"
[ "$(ffprobe -v error -select_streams v -show_entries stream=codec_name -of csv=p=0 trecho.mp4)" = h264 ]
for u in arquivos/ eventos/x.txt "video?path=entrada&start=$DE&duration=5"; do
  [ "$(curl -s --noproxy "$IP" -o /dev/null -w '%{http_code}' "$H/$u")" = 401 ]
done
if curl -s --noproxy "$IP" -m 3 "http://$IP:9996/" >/dev/null; then echo "FALHA: 9996 aberta na rede"; exit 1; fi
echo "Historico: OK"
if curl -s --noproxy "$IP" -m 3 "http://$IP:1985/" >/dev/null; then echo "FALHA: 1985 aberta na rede"; exit 1; fi

# Nome trocado a mao no cameras.toml, com os mesmos passos do instalar.sh: o historico vai junto.
if python3 hub.py renomeadas; then echo "FALHA: renomeada sem motivo"; exit 1; fi
ANTES=$(cd gravacoes/entrada; ls | head -1); SOMA=$(find gravacoes -name '*.mp4' | wc -l)
sed -i 's/nome = "entrada"/nome = "quintal"/' cameras.toml
python3 hub.py configurar </dev/null
python3 hub.py renomeadas
docker compose stop 2>/dev/null; python3 hub.py levar
docker compose up -d --force-recreate 2>&1 | grep -i error || true
sleep 12
[ ! -e gravacoes/entrada ] && [ -s "gravacoes/quintal/$ANTES" ] && [ "$(find gravacoes -name '*.mp4' | wc -l)" -ge "$SOMA" ]
curl -s --noproxy "$IP" -b "$COOKIE" -o renomeada.mp4 "$H/video?path=quintal&start=$DE&duration=5&format=mp4"
[ "$(ffprobe -v error -select_streams v -show_entries stream=codec_name -of csv=p=0 renomeada.mp4)" = h264 ] || { echo "FALHA: video antigo com o nome novo"; exit 1; }
python3 hub.py verificar
echo "Nome novo: OK"

# Uma camera que cai precisa ser denunciada.
jobs -p | xargs -r kill 2>/dev/null; docker stop -t 1 yi-cam-teste >/dev/null; sleep 5
if python3 hub.py verificar; then echo "FALHA: nao percebeu a camera fora do ar"; exit 1; fi
echo "TUDO CERTO"
