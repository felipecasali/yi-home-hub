#!/usr/bin/env bash
# Abre as cameras em tela cheia. Sair: Alt+F4.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
for _ in $(seq 60); do
  curl -s -o /dev/null http://localhost:1984/ && break
  sleep 2
done
xset s off -dpms 2>/dev/null || true
exec firefox --kiosk "$(./hub.py url)"
