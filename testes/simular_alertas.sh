#!/usr/bin/env bash
# Sobe o hub com os alertas ligados a um Telegram falso e confere cada aviso.
set -euo pipefail
[ "$(id -u)" != 0 ] || { echo "Rode sem sudo, como o hub roda de verdade."; exit 1; }
RAIZ=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
export COMPOSE_PROJECT_NAME=yi-hub-teste
cp -r "$RAIZ"/{hub.py,alertas.py,nomes.py,docker-compose.yml,pagina} "$T"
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
mkdir tg; touch tg/saida.txt
python3 "$RAIZ/testes/telegram_falso.py" "$T/tg" &

espera() {  # espera <segundos> <texto na saida>
  for _ in $(seq $(($1 * 2))); do grep -q -- "$2" tg/saida.txt && { echo "ok: $2"; return; }; sleep 0.5; done
  echo "FALHA: nao chegou '$2'"; cat tg/saida.txt; docker compose logs --tail 20 alertas mosquitto; exit 1
}
camera() {  # o que a camera publica, com a senha das cameras
  docker compose exec -T mosquitto mosquitto_pub -u camera -P "$SENHA" -i "cam-$1" "${@:4}" -t "$1/$2" -m "$3"
}

cat > cameras.toml <<'C'
[hub]
senha = "teste-á#1"
[[camera]]
nome = "sala"
demo = true
gravar = "nao"
[[camera]]
nome = "varanda"
demo = true
movimento = "camera"
[[camera]]
nome = "porta"
ip = "127.0.0.1:9"
[[camera]]
nome = "quintal"
modelo = "tapo"
ip = "127.0.0.1:1554"
usuario = "camera"
senha = "p@ss#1"
C
# Camera com RTSP proprio: cena parada por 25 s, depois passa um vulto por 10 s.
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
sleep 1
for s in 1:1280x720 2:640x360; do
  ffmpeg -loglevel error -re -f lavfi -i "color=gray:s=${s#*:}:r=15,noise=alls=12:allf=t[f];color=white:s=100x160:r=15[v];[f][v]overlay=x='if(lt(mod(t,35),25),-200,(mod(t,35)-25)*60)':y=100" \
    -f lavfi -i sine=r=8000 -c:a pcm_alaw -ac 1 \
    -c:v libx264 -preset ultrafast -g 30 -pix_fmt yuv420p -rtsp_transport tcp \
    -f rtsp "rtsp://camera:p%40ss%231@127.0.0.1:1554/stream${s%%:*}" 2>/dev/null &
done
INICIO=$SECONDS
# Emparelhamento, como o usuario faz: token e depois o codigo no grupo.
( sleep 0.5; echo 123:abc ) | TELEGRAM_API=http://127.0.0.1:8099 python3 -u hub.py telegram > emp.txt &
PAR=$!
for _ in $(seq 40); do C=$(grep -o '/hub[0-9]*' emp.txt || true); [ -n "$C" ] && break; sleep 0.25; done
echo "$C" >> tg/entrada.txt
wait $PAR
espera 5 "Este grupo vai receber"

echo http://127.0.0.1:8099/vigia | VIGIA_PADRAO='http://127.*' python3 hub.py vigia >/dev/null
python3 hub.py configurar
[ "$(stat -c %a segredos.json gerado/alertas.json gerado/senhas | sort -u)" = 600 ]
SENHA=$(python3 -c 'import json;print(json.load(open("segredos.json"))["mqtt_camera"])')
python3 - <<'P'
import json
c = json.load(open("gerado/alertas.json"))
c.update(api="http://127.0.0.1:8099", conferir_segundos=1, tolerancia_segundos=4, vigia_segundos=1)
json.dump(c, open("gerado/alertas.json", "w"))
P
docker compose up -d >/dev/null 2>&1
espera 30 "Hub ligado"
espera 30 "porta está sem imagem"
[ $((SECONDS - INICIO)) -ge 25 ] || ! grep -q quintal tg/saida.txt || { echo "FALHA: alarme falso"; exit 1; }
espera 45 "FOTO.*Movimento: quintal"
[ $((SECONDS - INICIO)) -ge 25 ] || { echo "FALHA: avisou antes de haver movimento"; exit 1; }
sinais() { wc -l < tg/sinais.txt; }
[ "$(sinais)" -gt 2 ] && echo "ok: sinal de vida"

espera 40 "VIDEO.*Movimento: quintal"
MEDIDAS=$(ffprobe -v error -show_entries stream=codec_name,width:format=duration -of csv=p=0 tg/clipe.mp4 | tr '\n' ' ')
echo "clipe do quintal: $MEDIDAS"
[[ "$MEDIDAS" =~ ^h264,1280.*aac.*\ (29|30|31)\. ]] || { echo "FALHA: clipe errado"; exit 1; }
[ -z "$(ffmpeg -v error -y -i tg/clipe.mp4 -f rawvideo /dev/null 2>&1)" ] || { echo "FALHA: clipe com defeito"; exit 1; }
camera porta status online -r
camera sala motion_detection motion_start
espera 25 "FOTO.*Movimento: sala"
echo /status >> tg/entrada.txt; espera 25 "porta: SEM IMAGEM, avisa movimento.*quintal: com imagem, avisa movimento, último movimento.*Vigia externo: funcionando"
echo /desligar >> tg/entrada.txt; espera 10 "DESLIGADOS"
camera sala motion_detection human; sleep 2
if grep -q Pessoa tg/saida.txt; then echo "FALHA: avisou desligado"; exit 1; fi

# Sem internet, o aviso espera e chega depois.
echo /ligar >> tg/entrada.txt; espera 10 "o tempo todo.'$"
touch tg/caiu; camera sala motion_detection human; camera varanda motion_detection human; sleep 26
docker compose restart -t 1 alertas >/dev/null 2>&1; sleep 4  # o clipe na fila precisa sobreviver
camera sala motion_detection human; sleep 2
if grep -q Pessoa tg/saida.txt; then exit 1; fi
rm tg/caiu; espera 20 "FOTO.*Pessoa: sala"; espera 30 "VIDEO.*Pessoa: varanda"
[ -z "$(ls estado/clipes/*.json 2>/dev/null)" ] && [ "$(grep -c "VIDEO.*varanda" tg/saida.txt)" = 1 ]

# O broker reinicia e os alertas se religam; senha errada e recusada.
docker compose stop -t 1 mosquitto >/dev/null 2>&1; sleep 1; A=$(sinais); sleep 3
[ "$(sinais)" = "$A" ] && echo "ok: sem MQTT, para de dar sinal"
docker compose start mosquitto >/dev/null 2>&1; sleep 7
[ "$(sinais)" -gt "$A" ] && echo "ok: o sinal volta sozinho"
camera sala motion_detection animal; espera 20 "FOTO.*Animal: sala"
if SENHA=errada camera sala motion_detection vehicle 2>/dev/null; then echo "FALHA: aceitou senha errada"; exit 1; fi
if docker compose exec -T mosquitto mosquitto_sub -u camera -P "$SENHA" -t '#' -W 2 2>/dev/null | grep .; then
  echo "FALHA: a senha das cameras consegue ler"; exit 1; fi
curl -s "http://127.0.0.1:1984/historico/eventos/$(date +%F).txt" > eventos.txt
for e in "quintal motion_start" "sala motion_start" "sala human" "sala animal"; do
  grep -q "^[0-9]* $e$" eventos.txt || { echo "FALHA: sem '$e' na linha do tempo"; cat eventos.txt; exit 1; }
done
echo "ok: movimentos na linha do tempo"
F=$(ls "estado/eventos/$(date +%F)"/*_sala.jpg | head -1)
curl -s "http://127.0.0.1:1984/historico/eventos/$(date +%F)/$(basename "$F")" -o mini.jpg
[ "$(ffprobe -v error -show_entries stream=width -of csv=p=0 mini.jpg)" = 320 ] || { echo "FALHA: sem foto do movimento"; exit 1; }
echo "ok: foto de cada movimento"
cp tg/foto.jpg "${FOTO:-/dev/null}"
echo "ALERTAS: TUDO CERTO"
