#!/usr/bin/env bash
# Sobe o hub com uma EC71 falsa: ao vivo, gravacao, movimento e volta apos queda.
# Antes, monte a imagem com ./ec71/montar.sh. A conversa com a nuvem nao e simulada.
set -euo pipefail
[ "$(id -u)" != 0 ] || { echo "Rode sem sudo, como o hub roda de verdade."; exit 1; }
RAIZ=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
export COMPOSE_PROJECT_NAME=yi-hub-teste
cp -r "$RAIZ"/{hub.py,alertas.py,nomes.py,docker-compose.yml,pagina} "$T"
chmod 755 "$T"
fim() {
  cd "$T"
  docker compose down -t 2 >/dev/null 2>&1 || true
  jobs -p | xargs -r kill 2>/dev/null || true
  pkill -KILL -u "$(id -u)" -f 's_server -accept 19443' || true
  rm -rf "$T"
}
trap fim EXIT
cd "$T"
mkdir -p tg ec71/segredos; touch tg/saida.txt
python3 "$RAIZ/testes/telegram_falso.py" "$T/tg" &
python3 "$RAIZ/testes/ec71_falsa.py" idx chave123 &
printf '[hub]\nsenha = "x1"\nespaco_livre_gb = 0\n[[camera]]\nnome = "demo"\ndemo = true\n' > cameras.toml
echo '{"token":"1:a","chat":-42,"mqtt_camera":"aa","mqtt_hub":"bb","kasa":{"email":"a@b.c","senha":"p\"@:ç"}}' > segredos.json
printf 'n\n127.0.0.1\nsala\n' | python3 hub.py kasa >/dev/null
python3 -c 'import json,time;print(json.dumps({"psk_id":"idx","psk_key":"chave123","expired":9999,"obtained_at":int(time.time())}))' > ec71/segredos/chave-sala.json
python3 hub.py configurar
sed -i 's#"token"#"api": "http://127.0.0.1:8099", "token"#' gerado/alertas.json
docker compose up -d 2>&1 | grep -i error || true
sleep 14
python3 hub.py verificar || { docker compose logs --tail 20 ec71 go2rtc mediamtx; exit 1; }
for _ in $(seq 40); do grep -q "Movimento: sala" tg/saida.txt && break; sleep 1; done
grep "FOTO.*Movimento: sala" tg/saida.txt
# A camera fica muda sem cair, como no Wi-Fi ruim: o servidor de video do hub nao pode cair junto.
reinicios() { docker inspect -f '{{.RestartCount}}' yi-hub-teste-go2rtc-1; }
pkill -STOP -u "$(id -u)" -f 's_server -accept 19443'; sleep 45
if [ "$(pgrep -u "$(id -u)" -fc 's_client -connect 127.0.0.1:19443')" -gt 1 ]; then echo "FALHA: conexoes acumuladas na camera"; FALHOU=1; fi
echo "Camera muda: go2rtc reiniciou $(reinicios) vez(es)"
[ "$(reinicios)" = 0 ] || FALHOU=1
[ -z "${FALHOU:-}" ] || { docker compose logs --tail 15 go2rtc video-ec71 ec71; exit 1; }
# A camera reinicia: tudo tem que voltar sozinho.
pkill -KILL -u "$(id -u)" -f 's_server -accept 19443'; sleep 18
python3 hub.py verificar || { docker compose logs --tail 30 ec71 video-ec71 go2rtc; exit 1; }
docker compose logs ec71 | tail -5
if docker compose logs ec71 2>&1 | grep -E 'a@b.c|chave123'; then echo "FALHA: segredo no registro"; exit 1; fi
cp "$(ls gravacoes/sala/*.mp4 | head -1)" "${GRAVACAO:-/dev/null}"; cp tg/foto.jpg "${FOTO:-/dev/null}"
echo "KASA: TUDO CERTO"
