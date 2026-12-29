#!/usr/bin/env bash
# Testa se uma Kasa EC71 (firmware 2.4.x) entrega o video. Uso: ./ec71/testar.sh <ip-da-camera>
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[ $# -eq 1 ] || { echo "Uso: ./ec71/testar.sh <ip-da-camera>"; exit 2; }
echo "== Montando o teste (na primeira vez demora alguns minutos)"
./montar.sh
docker=docker; docker info >/dev/null 2>&1 || docker="sudo docker"
$docker run --rm -it --network host --user "$(id -u):$(id -g)" --cap-drop ALL \
  -v "$PWD/segredos:/ponte/secrets" yi-hub-ec71 /ponte/testar.py "$1"
