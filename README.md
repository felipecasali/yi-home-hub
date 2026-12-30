# Hub de câmeras Yi

Mostra as câmeras ao vivo e grava 24 horas, só na rede local. Usa [go2rtc](https://github.com/AlexxIT/go2rtc) para a imagem ao vivo e [MediaMTX](https://github.com/bluenviron/mediamtx) para gravar.

Aceita dois tipos de câmera:

- **Yi**, com o [yi-hack](https://github.com/roleoroleo/yi-hack-Allwinner-v2) num microSD, **RTSP Stream em Both**, usuário e senha. A câmera avisa o movimento.
- **Com RTSP próprio**, como as Tapo com fio, sem cartão. O hub detecta o movimento comparando as imagens. Veja outros exemplos em `cameras.exemplo.toml`.

## Tapo com fio

Serve para as que ficam na tomada, como C100, C113, C200 e C500. As de bateria, como C425 e D210, não entregam vídeo ao hub.

1. No app Tapo, conecte a câmera ao Wi-Fi e crie uma conta só para o hub em **Configurações > Configurações avançadas > Conta da câmera**. Usuário e senha de 6 a 32 caracteres, só com letras e números.
2. Reserve o IP da câmera no roteador, para ele não mudar.
3. Rode `./hub.py tapo`. Ele testa a câmera antes de incluí-la. Repita para cada uma e, no fim, rode `./instalar.sh`.

O hub abre no máximo duas conexões por câmera: uma em `stream1`, para gravar, e uma em `stream2`, para a tela, o movimento e as fotos. Mais telas abertas não criam conexões novas, e os clipes saem do disco. A TP-Link [aceita duas de cada](https://community.tp-link.com/en/home/forum/topic/652710). Se uma câmera engasgar, ponha `conexao_unica = true` nela: tudo passa a usar uma conexão só, em alta, o que pesa mais no computador.

A TP-Link desliga a entrega de vídeo ao hub se a câmera usar o cartão e a nuvem Tapo Care ao mesmo tempo. O hub não consegue ver essa configuração, mas avisa no Telegram quando a câmera fica sem imagem. Nas que giram, o próprio giro pode contar como movimento.

## Kasa EC71 (experimental)

A EC71 com firmware 2.4.x não abre direto no hub. A pasta `ec71` usa uma [ponte não oficial](https://github.com/mdp18/kasa-noc-rtsp-bridge), que pode parar numa atualização da câmera. Ela roda num servidor de vídeo separado (`video-ec71`), para que uma falha dela não derrube as outras câmeras. Não use como única proteção.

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
| Abrir como app | No iPhone e iPad: Safari, **Compartilhar > Adicionar à Tela de Início**. No Mac: Safari, **Arquivo > Adicionar ao Dock**. O app pede a senha uma vez, numa tela do próprio hub. Ele guarda o endereço: se o IP do notebook mudar, adicione de novo |
| Vídeo lento para abrir | Abra a tela no aparelho com `?tempos=1` no fim do endereço: mostra o tempo de cada etapa |
| Entender o aviso na câmera | "A câmera não está mandando vídeo ao hub": veja a câmera e o Wi-Fi dela. "Este aparelho não tocou o vídeo": o hub tem imagem, e o problema está no celular ou no Wi-Fi dele. Nos dois casos a tela tenta de novo sozinha |
| Ver só algumas câmeras | Abra `http://<ip-do-notebook>:1984/?src=entrada&src=fundos` |
| Ver as gravações | Botão **Gravações** na tela, ou `/historico.html` no mesmo endereço: escolha a câmera e o dia, arraste a linha do tempo ou toque num movimento da lista. Laranja é movimento, com uma foto de cada um (só com os alertas do Telegram ligados) |
| Copiar gravações | **Baixar 5 min** na mesma página, ou a pasta `gravacoes/<camera>/`, com um arquivo a cada 10 minutos |
| Mudar ou incluir câmera | Edite o `cameras.toml` e rode `./instalar.sh` |
| Mudar o nome de uma câmera | `./hub.py renomear sala quarto` e `./instalar.sh`: as gravações, os movimentos e as fotos vão junto. Se você mudar o nome direto no `cameras.toml`, o instalador percebe pelo endereço da câmera e pergunta antes de levar |
| Saber se está tudo funcionando | `./hub.py verificar` |
| Descobrir por que o computador travou | `tail -n 30 estado/medidas/$(date +%F).txt`: carga, memória, temperatura, rede, disco e programas que mais usam o processador, a cada minuto, por 14 dias |

As gravações são apagadas após `dias_gravacao` dias, ou antes se o disco ficar com menos de `espaco_livre_gb`.

## Alertas no Telegram

O hub manda uma foto quando uma câmera detecta movimento, depois um clipe de 30 segundos (10 antes e 20 depois), e avisa quando uma câmera fica sem imagem por mais de dois minutos.

1. Rode `./hub.py telegram` e siga as instruções: criar o bot, criar o grupo, mandar o código.
2. Rode `./instalar.sh`. O grupo recebe "Hub ligado".
3. Só para as Yi: rode `./hub.py mqtt` e preencha o que ele mostrar na página MQTT de cada câmera. O **Client ID** e o **Topics Prefix** são o nome da câmera, diferente em cada uma.

A sensibilidade é o `area_movimento` de cada câmera, no `cameras.toml`: a parte da imagem, em %, que precisa mudar por cerca de um segundo. O padrão é 1.0; 0.5 é mais sensível e 2.0, menos. Som não aciona alertas. O `/status` mostra o último movimento percebido, mesmo sem aviso.

No grupo: `/fotos`, `/status`, `/ligar`, `/auto`, `/desligar`. Quem estiver no grupo recebe as fotos e pode desligar os avisos.

O horário e o intervalo entre avisos ficam em `[alertas]`, no `cameras.toml`. Quem já tinha o arquivo pode incluir:

```toml
[alertas]
horario = "22:00-06:00"
intervalo_segundos = 120
clipe_segundos = 20    # depois do movimento; 0 desliga os clipes, 120 é o máximo
```

Sem internet, os clipes esperam na fila (até 500) e seguem quando ela volta, se a gravação ainda existir. Eles ficam no grupo, sem criptografia de ponta a ponta, até alguém apagar. Para apagar sozinhos, ative a exclusão automática nas configurações do grupo. Câmera com `gravar = "nao"` não tem clipe.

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

Detecção de pessoas pelo hub e cópia da gravação contínua fora da casa. O Frigate, que faria a detecção, não roda em processador sem AVX2, como o Core 2 Duo.

## Testes

- `python3 -m unittest discover testes`: regras de configuração e limpeza.
- `testes/simular.sh`: sobe o hub com duas câmeras simuladas. Precisa de Docker e ffmpeg.
- `testes/simular_alertas.sh`: testa os alertas com um Telegram falso.
- `testes/simular_kasa.sh`: testa a ponte da EC71 com uma câmera falsa. Precisa de `./ec71/montar.sh` antes.
