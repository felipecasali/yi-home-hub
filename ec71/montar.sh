#!/usr/bin/env bash
# Baixa a ponte nao oficial da EC71, sempre nas versoes revisadas, e monta a imagem.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
baixar() {  # baixar <pasta> <repositorio> <commit>
  [ "$(git --git-dir=".fontes/$1/.git" rev-parse HEAD 2>/dev/null)" = "$3" ] && return
  rm -rf ".fontes/$1"; git init -q ".fontes/$1"
  git -C ".fontes/$1" fetch -q --depth 1 "https://github.com/$2" "$3"
  git -C ".fontes/$1" checkout -q FETCH_HEAD
}
baixar ponte mdp18/kasa-noc-rtsp-bridge d4212f626fdb4f36d0df6889ce6d2a769781238e
baixar python-kasa ZeliardM/python-kasa 43b779d45a6f76b733547f78fa06003ef4732495
mkdir -p segredos; chmod 700 segredos
docker=docker; docker info >/dev/null 2>&1 || docker="sudo docker"
DOCKER_BUILDKIT=0 $docker build -q -t yi-hub-ec71 . >/dev/null 2>montar.log || { cat montar.log; exit 1; }
