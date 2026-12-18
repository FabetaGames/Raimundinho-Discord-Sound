<p align="center"><img src="icone.ico" width="96" alt="ícone"></p>

# Raimundinho Discord Sound

Bot de áudio e música para Discord, com painel de controle para Windows.

- **Transmite o som do seu PC na call**, com até 2 fontes misturadas: microfone, cabos virtuais (VB-Cable A/B) ou **o som de um programa só**, como o navegador, sem precisar de cabo.
- **Bot de música:** `!tocar Sweet Child O' Mine` ou `!tocar <link>` (YouTube, playlists, Spotify faixa/álbum/playlist, SoundCloud…), com fila, pular, pausar e volume.
- **Painel:**
  - liga e desliga o bot e escolhe os dispositivos, com medidor de sinal;
  - deixa renomear qualquer comando e trocar o prefixo;
  - faz o login do YouTube, contra o bloqueio "não sou um robô";
  - fica na bandeja, pode iniciar com o Windows (minimizado) e tem ícone próprio na barra de tarefas.

## Instalar

1. Baixe **`Instalar Raimundinho Discord Sound.exe`** na página de [Releases](../../releases/latest), em *Assets*.
2. Abra o arquivo e siga o assistente. Não precisa ser administrador. Ele baixa o Python e os componentes sozinho.
   - Se o Windows mostrar "O Windows protegeu o computador", clique em **Mais informações → Executar assim mesmo**. O aviso aparece porque o instalador não tem assinatura digital paga.
3. Abra o **Raimundinho Discord Sound**, cole o token do bot em **Configurações** e clique em **Ligar bot**.

O guia completo (criar o bot no Discord, cabos virtuais, comandos e problemas comuns) está no [LEIAME.md](LEIAME.md).

## Requisitos

- Windows 10 ou 11. Para capturar o som de um programa, Windows 10 versão 2004 ou mais novo.
- Internet na instalação.

## Para desenvolvedores

| Arquivo | O que é |
|---|---|
| `bot.py` | O bot (discord.py, yt-dlp, mixer de áudio) |
| `painel.pyw` | O painel (tkinter, ícone na bandeja com pystray) |
| `comum.py` | Configuração, dispositivos, captura de programas e login do YouTube |
| `ABRIR_PAINEL.bat` | Prepara o Python e o ambiente `.venv` e abre o painel |
| `instalador/instalador.nsi` | Script do instalador (NSIS 3) |

**Rodar sem instalar:** clone o repositório e dê dois cliques em `ABRIR_PAINEL.bat`.

**Gerar o instalador:** instale o [NSIS 3](https://nsis.sourceforge.io/) e rode:

```
cd instalador
makensis instalador.nsi
```

O arquivo `Instalar Raimundinho Discord Sound.exe` é criado na pasta `instalador`.

**Nunca suba** `.env`, `config.json`, `cookies*.txt` nem a pasta `perfil_youtube/`. Eles têm o token do bot e o login do YouTube. O `.gitignore` já bloqueia esses arquivos.

**Lançar uma versão nova:** aumente `VERSAO` em `instalador/instalador.nsi` (ex.: `1.0.1`) e envie para a branch `main`. O GitHub Actions gera o instalador no Windows e publica a Release `v1.0.1` sozinho.
