# Hub de câmeras Yi

Mostra as câmeras ao vivo e grava 24 horas, só na rede local. Usa [go2rtc](https://github.com/AlexxIT/go2rtc) para a imagem ao vivo e [MediaMTX](https://github.com/bluenviron/mediamtx) para gravar.

As câmeras precisam do [yi-hack](https://github.com/roleoroleo/yi-hack-Allwinner-v2), com **RTSP Stream em Both**, usuário e senha.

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
| Ampliar uma câmera, com som | Toque ou clique nela; de novo para voltar à grade |
| Ver só algumas câmeras | Abra `http://<ip-do-notebook>:1984/?src=entrada&src=fundos` |
| Ver as gravações | Pasta `gravacoes/<camera>/`, um arquivo a cada 10 minutos |
| Mudar ou incluir câmera | Edite o `cameras.toml` e rode `./instalar.sh` |
| Saber se está tudo funcionando | `./hub.py verificar` |

As gravações são apagadas após `dias_gravacao` dias, ou antes se o disco ficar com menos de `espaco_livre_gb`.

## Cuidados

- Não abra a porta 1984 no roteador. A página do hub não usa criptografia.
- O `cameras.toml` e a pasta `gerado/` têm senhas. O Git já os ignora.

## Ainda não faz

Detecção de pessoas, aviso no celular e cópia das gravações fora da casa. O Frigate, que faria a detecção, não roda em processador sem AVX2, como o Core 2 Duo.

## Testes

- `python3 -m unittest discover testes`: regras de configuração e limpeza.
- `testes/simular.sh`: sobe o hub com duas câmeras simuladas. Precisa de Docker e ffmpeg.
