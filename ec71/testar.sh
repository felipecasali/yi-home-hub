#!/usr/bin/env bash
# Testa se uma Kasa EC71 (firmware 2.4.x) entrega o video. Uso: ./ec71/testar.sh <ip-da-camera>
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[ $# -ge 1 ] || { echo "Uso: ./ec71/testar.sh <ip-da-camera>"; exit 2; }

baixar() {  # baixar <pasta> <repositorio> <commit>: sempre a versao que foi revisada
  [ "$(git -C ".fontes/$1" rev-parse HEAD 2>/dev/null)" = "$3" ] && return
  rm -rf ".fontes/$1"; git init -q ".fontes/$1"
  git -C ".fontes/$1" fetch -q --depth 1 "https://github.com/$2" "$3"
  git -C ".fontes/$1" checkout -q FETCH_HEAD
}
echo "== Baixando a ponte nao oficial"
baixar ponte mdp18/kasa-noc-rtsp-bridge d4212f626fdb4f36d0df6889ce6d2a769781238e
baixar python-kasa ZeliardM/python-kasa 43b779d45a6f76b733547f78fa06003ef4732495
mkdir -p segredos; chmod 700 segredos

echo "== Montando o teste (na primeira vez demora alguns minutos)"
docker=docker; docker info >/dev/null 2>&1 || docker="sudo docker"
$docker build -q -t yi-hub-ec71 . >/dev/null
$docker run --rm -it --network host --user "$(id -u):$(id -g)" --cap-drop ALL \
  -v "$PWD/segredos:/ponte/secrets" yi-hub-ec71 "$@"
