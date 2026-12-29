# Hub de câmeras Yi

Mostra as câmeras ao vivo e grava 24 horas, só na rede local. Usa [go2rtc](https://github.com/AlexxIT/go2rtc) para a imagem ao vivo e [MediaMTX](https://github.com/bluenviron/mediamtx) para gravar.

Aceita dois tipos de câmera:

- **Yi**, com o [yi-hack](https://github.com/roleoroleo/yi-hack-Allwinner-v2) num microSD, **RTSP Stream em Both**, usuário e senha. A câmera avisa o movimento.
- **Com RTSP próprio**, como a Tapo C100, sem cartão. O hub detecta o movimento comparando as imagens. Veja os exemplos em `cameras.exemplo.toml`.

## Kasa EC71 (experimental)

A EC71 com firmware 2.4.x não abre direto no hub. A pasta `ec71` usa uma [ponte não oficial](https://github.com/mdp18/kasa-noc-rtsp-bridge), que pode parar numa atualização da câmera. Não use como única proteção.

1. `./ec71/testar.sh <ip>` diz se a câmera entrega o vídeo.
2. `./hub.py kasa` guarda a conta da TP-Link em `segredos.json` e inclui a câmera. Depois, `./instalar.sh`.
3. Reserve o IP da câmera no roteador, para ele não mudar.

Ela tem uma só qualidade de vídeo, 1080p, e por isso pesa mais que as outras no computador.

## Instalar

Precisa de Linux Mint 22 ou Ubuntu 24.04, 64 bits.

1. Na pasta do projeto, rode `bash instalar.sh`. Ele cria o `cameras.toml` com uma câmera de demonstração e uma senha sorteada.
2. Espere um minuto e rode `./hub.py verificar`.
3. Reinicie. A imagem abre em tela cheia quando você entrar no sistema (Alt+F4 fecha).
4. Para usar câmeras reais, inclua-as no `cameras.toml`, apague a `demo` e rode `./instalar.sh` de novo.

O instalador também impede o notebook de suspender, mesmo com a tampa fechada.

## Usar

| Para | Faça |
| --- | --- |
| Ver no celular, na mesma rede | Abra `http://<ip-do-notebook>:1984` com o usuário e a senha do hub |
| Entrar sem repetir a senha | O login vale 30 dias em cada aparelho. Para desconectar todos, troque a senha no `cameras.toml` e rode `./instalar.sh` |
| Ampliar uma câmera, com som | Toque ou clique nela; de novo para voltar à grade |
| Ver só algumas câmeras | Abra `http://<ip-do-notebook>:1984/?src=entrada&src=fundos` |
| Ver as gravações | Botão **Gravações** na tela, ou `/historico.html` no mesmo endereço: escolha a câmera e o dia e toque na linha do tempo. Amarelo é movimento (só com os alertas do Telegram ligados) |
| Copiar gravações | **Baixar 5 min** na mesma página, ou a pasta `gravacoes/<camera>/`, com um arquivo a cada 10 minutos |
| Mudar ou incluir câmera | Edite o `cameras.toml` e rode `./instalar.sh` |
| Saber se está tudo funcionando | `./hub.py verificar` |

As gravações são apagadas após `dias_gravacao` dias, ou antes se o disco ficar com menos de `espaco_livre_gb`.

## Alertas no Telegram

O hub manda uma foto quando uma câmera detecta movimento e avisa quando uma câmera fica sem imagem por mais de dois minutos.

1. Rode `./hub.py telegram` e siga as instruções: criar o bot, criar o grupo, mandar o código.
2. Rode `./instalar.sh`. O grupo recebe "Hub ligado".
3. Só para as Yi: rode `./hub.py mqtt` e preencha o que ele mostrar na página MQTT de cada câmera. O **Client ID** e o **Topics Prefix** são o nome da câmera, diferente em cada uma.

No grupo: `/fotos`, `/status`, `/ligar`, `/auto`, `/desligar`. Quem estiver no grupo recebe as fotos e pode desligar os avisos.

O horário e o intervalo entre avisos ficam em `[alertas]`, no `cameras.toml`. Quem já tinha o arquivo pode incluir:

```toml
[alertas]
horario = "22:00-06:00"
intervalo_segundos = 120
```

### Aviso quando o hub some

Sem luz ou internet, o hub não consegue avisar. Para isso ele manda um sinal por minuto ao [Healthchecks.io](https://healthchecks.io), que avisa o mesmo grupo quando os sinais param.

1. Crie uma conta e um check com **Period** de 1 minuto e **Grace Time** de 5 minutos.
2. Em **Integrations**, inclua o Telegram: coloque o bot deles no grupo, mande `/start@HealthchecksBot` e abra o link que ele responder.
3. Rode `./hub.py vigia`, cole o endereço do check (`https://hc-ping.com/...`) e rode `./instalar.sh`.

O serviço só recebe o sinal e o endereço de internet da casa, nunca imagens. O `/status` mostra se o vigia está funcionando.

## Cuidados

- Não abra a porta 1984 no roteador. A página do hub não usa criptografia.
- O `cameras.toml`, o `segredos.json` e a pasta `gerado/` têm senhas. O Git já os ignora.

## Ainda não faz

Detecção de pessoas pelo hub e cópia das gravações fora da casa. O Frigate, que faria a detecção, não roda em processador sem AVX2, como o Core 2 Duo.

## Testes

- `python3 -m unittest discover testes`: regras de configuração e limpeza.
- `testes/simular.sh`: sobe o hub com duas câmeras simuladas. Precisa de Docker e ffmpeg.
- `testes/simular_alertas.sh`: testa os alertas com um Telegram falso.
- `testes/simular_kasa.sh`: testa a ponte da EC71 com uma câmera falsa. Precisa de `./ec71/montar.sh` antes.
