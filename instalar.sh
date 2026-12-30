#!/usr/bin/env bash
# Instala o hub no Linux Mint 22 ou Ubuntu 24.04. Pode rodar de novo sem problema.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
AQUI=$PWD

if [ "$(id -u)" = 0 ]; then
  echo "Rode sem sudo: ./instalar.sh (ele pede a senha quando precisar)."; exit 1
fi
if [ "$(uname -m)" != x86_64 ]; then
  echo "O hub precisa de um Linux de 64 bits. Este e $(uname -m)."; exit 1
fi
if ! python3 -c 'import tomllib' 2>/dev/null; then
  echo "O hub precisa do Linux Mint 22 ou Ubuntu 24.04 (Python 3.11 ou mais novo)."; exit 1
fi
chmod +x instalar.sh hub.py tela.sh
./hub.py iniciar
chmod 600 cameras.toml
./hub.py configurar

echo "== Instalando Docker, cron e curl"
sudo apt-get update -qq
sudo apt-get install -y docker.io docker-compose-v2 cron curl iw
sudo systemctl enable --now docker cron
sudo usermod -aG docker "$USER"

echo "== Mantendo o notebook ligado com a tampa fechada (vale apos reiniciar)"
sudo mkdir -p /etc/systemd/logind.conf.d
printf '[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nHandleLidSwitchDocked=ignore\n' |
  sudo tee /etc/systemd/logind.conf.d/yi-hub.conf >/dev/null
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null

if [ -d /etc/NetworkManager ]; then
  echo "== Wi-Fi sem economia de energia, que atrasa e derruba o video"
  # "zz" para valer sobre o padrao do sistema. Retries 0 = nunca desiste de reconectar.
  sudo mkdir -p /etc/NetworkManager/conf.d
  printf '[main]\nautoconnect-retries-default=0\n[connection]\nwifi.powersave=2\n' |
    sudo tee /etc/NetworkManager/conf.d/zz-yi-hub.conf >/dev/null
  sudo nmcli general reload conf || true
  for w in /sys/class/net/*/wireless; do  # vale agora, sem derrubar a conexao
    [ -e "$w" ] || continue
    sudo iw dev "$(basename "$(dirname "$w")")" set power_save off || echo "  Vale depois de reiniciar."
  done
fi

echo "== Limpeza de disco a cada 10 minutos e medidas a cada minuto"
( crontab -l 2>/dev/null | grep -v '# yi-hub$' || true
  echo "*/10 * * * * \"$AQUI/hub.py\" limpar >/dev/null 2>&1 # yi-hub"
  echo "* * * * * nice \"$AQUI/hub.py\" medir >/dev/null 2>&1 # yi-hub" ) | crontab -

echo "== Tela cheia ao entrar no sistema"
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/yi-hub.desktop <<D
[Desktop Entry]
Type=Application
Name=Hub de cameras
Exec="$AQUI/tela.sh"
D

if grep -q '^COMPOSE_PROFILES=.*kasa' .env; then
  echo "== Montando a ponte da EC71"
  command -v git >/dev/null || sudo apt-get install -y git
  ./ec71/montar.sh
fi

if ./hub.py renomeadas; then
  echo "== Levando o historico para o nome novo (o hub para por alguns segundos)"
  sudo docker compose stop
  ./hub.py levar || echo "AVISO: nao consegui levar tudo. Nada foi apagado; rode ./instalar.sh de novo."
fi

echo "== Ligando o hub"
sudo docker compose up -d --force-recreate --remove-orphans
echo
echo "Pronto. Espere um minuto e rode: ./hub.py verificar"
echo "Tela: $(./hub.py url)"
echo "Usuario e senha para abrir pelo celular: veja [hub] no arquivo cameras.toml"
[ -f segredos.json ] || echo "Para receber alertas no Telegram: ./hub.py telegram"
