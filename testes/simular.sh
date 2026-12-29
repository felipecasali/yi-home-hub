#!/usr/bin/env bash
# Sobe o hub numa pasta temporaria, com duas cameras simuladas, e verifica.
set -euo pipefail
[ "$(id -u)" != 0 ] || { echo "Rode sem sudo, como o hub roda de verdade."; exit 1; }
RAIZ=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
export COMPOSE_PROJECT_NAME=yi-hub-teste
cp -r "$RAIZ"/hub.py "$RAIZ"/alertas.py "$RAIZ"/docker-compose.yml "$RAIZ"/pagina "$T"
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
if curl -s --noproxy "$IP" -m 3 "http://$IP:1985/" >/dev/null; then echo "FALHA: 1985 aberta na rede"; exit 1; fi

# Uma camera que cai precisa ser denunciada.
jobs -p | xargs -r kill 2>/dev/null; docker stop -t 1 yi-cam-teste >/dev/null; sleep 5
if python3 hub.py verificar; then echo "FALHA: nao percebeu a camera fora do ar"; exit 1; fi
echo "TUDO CERTO"
