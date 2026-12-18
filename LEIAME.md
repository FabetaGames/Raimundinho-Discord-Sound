# Raimundinho Discord Sound

Bot de áudio e música para Discord, com painel de controle. Ele transmite na call até 2 fontes de som do seu PC (microfone, cabos virtuais ou o som de um programa, como o navegador) e toca músicas do YouTube e do Spotify.

## Começando (Windows)

1. Dê dois cliques em **`Instalar Raimundinho Discord Sound.exe`** e siga o assistente. Não precisa ser administrador.
   - O Windows pode mostrar "O Windows protegeu o computador", porque o instalador não tem assinatura digital paga. Clique em **Mais informações → Executar assim mesmo**.
   - Durante a instalação, uma janela preta baixa o Python (se você não tiver) e os componentes do bot. Isso leva alguns minutos na primeira vez.
   - No fim, o programa fica no **Menu Iniciar** e na **Área de Trabalho**, e aparece em **Configurações → Aplicativos instalados**, de onde também dá para desinstalar.
2. Abra o **Raimundinho Discord Sound**.
3. No painel:
   - **Configurações**: cole o **token** do bot e clique em **Salvar**. O botão *Abrir o Discord Developer Portal* leva você até lá. No portal, crie uma aplicação, vá na aba *Bot*, clique em *Reset Token* e ative *Message Content Intent*.
   - **Início → Convidar o bot para um servidor**: abre o link de convite já com as permissões certas.
   - **Dispositivos**: escolha o **Dispositivo 1** e o **Dispositivo 2**. A barra *Sinal* mexe quando chega som.
   - **Início → Ligar bot**.
4. No Discord, entre numa call e digite `!entrar`.

**Fixar na barra de tarefas:** com o painel aberto, clique com o botão direito no ícone verde dele na barra de tarefas e escolha **Fixar na barra de tarefas**.

**Atualizar para uma versão nova:** rode o instalador novo por cima. Ele fecha o programa, troca os arquivos e mantém suas configurações (token, dispositivos, comandos e login do YouTube).

**Já usava a versão em pasta (antes do instalador)?** Para não configurar tudo de novo, copie os arquivos `.env` e `config.json` da pasta antiga para a pasta do programa: `%LOCALAPPDATA%\Programs\Raimundinho Discord Sound`. Cole esse endereço na barra do Explorador de Arquivos para abrir a pasta. Depois feche e abra o programa. Se você tinha marcado "Iniciar com o Windows" na versão antiga, o programa novo passa essa opção para ele mesmo, e aí você pode apagar a pasta antiga.

## Bandeja e inicialização

O painel fica na **bandeja**, perto do relógio. A cor do ícone mostra o estado do bot: **verde** é online, **amarelo** é conectando e **cinza** é desligado. Clique no ícone para abrir o painel. Com o botão direito, você pode ligar ou desligar o bot e sair.

Na aba **Início → Bandeja e inicialização**:

- **Iniciar com o Windows:** abre o painel quando você entra no Windows. Não precisa ser administrador.
- **Iniciar minimizado na bandeja:** o painel abre direto escondido na bandeja.
- **Ligar o bot ao abrir o painel:** junto com as duas opções acima, o bot fica online sozinho quando o PC liga.
- **Fechar ou minimizar esconde na bandeja:** o X só esconde a janela. Para fechar de verdade, use **Sair** no menu do ícone.
- **Religar o bot sozinho se ele cair:** tenta de novo depois de 15 segundos, por exemplo se a internet ainda não estava pronta.

Se você abrir o painel de novo enquanto ele já está rodando, a janela que já estava aberta aparece. Não fica um segundo bot ligado.

## O que o painel faz

| Aba | Para que serve |
|---|---|
| **Início** | Liga e desliga o bot, mostra o que está instalado, instala ou atualiza componentes, gera o link de convite e mostra o registro do bot. Também tem as opções de bandeja e inicialização. |
| **Dispositivos** | Escolha das 2 fontes de som: microfone, cabos (CABLE A, CABLE B…) ou um **programa**, como o navegador. Também tem o volume de cada fonte e das músicas, e um medidor de sinal ao vivo. Vale na hora, mesmo com o bot ligado. |
| **Configurações** | Token, prefixo, canais onde o bot aceita comandos e Spotify (opcional). |
| **Comandos** | Renomeie qualquer comando e crie apelidos. Exemplo: `musica, m` faz `!musica` e `!m` tocarem música. |

O yt-dlp, que busca as músicas, é atualizado sozinho a cada 3 dias quando você liga o bot, porque o YouTube muda com frequência.

## Usar o som de um programa (navegador, Spotify, jogo…)

Não precisa de cabo virtual. Na aba **Dispositivos**, além dos microfones e cabos, aparecem os programas que estão tocando som, como **[Programa] Google Chrome (chrome.exe)**. Escolha o programa e o bot transmite **só o som dele**: notificações e outros programas ficam de fora.

- Para o programa aparecer na lista, deixe algo tocando nele (um vídeo no navegador, por exemplo) e clique em **Atualizar lista**.
- O som de todas as abas do navegador vai junto.
- Se você fechar e abrir o programa de novo, o bot volta a capturar sozinho.
- Esse recurso precisa do **Windows 10 versão 2004 (maio de 2020) ou mais novo**, ou do Windows 11.
- Pelo chat também funciona: `!dispositivo 2 programa chrome`.

## Mandar o som pelo VB-Cable (alternativa)

1. Instale o VB-Cable. O botão *Baixar VB-Cable* fica na aba Dispositivos. O *Cable A+B* dá dois cabos.
2. Clique em *Abrir Mixer de volume* e coloque a **saída** do programa (Spotify, jogo, navegador…) em **CABLE-A Input**.
3. No painel, escolha **CABLE-A Output** no Dispositivo 1.
4. Para você também ouvir: clique em *Abrir Som do Windows*, vá em *Gravação*, abra o *CABLE-A Output*, entre em *Escutar* e marque **Escutar este dispositivo**.

Se você ligar um dispositivo novo no PC, clique em **Atualizar lista**.

## Comandos no Discord (nomes padrão)

| Comando | O que faz |
|---|---|
| `!entrar` / `!sair` | Entra na sua call e transmite os dispositivos / sai |
| `!tocar <música ou link>` | YouTube, playlists, Spotify (faixa, álbum ou playlist), SoundCloud… |
| `!pular` `!pausar` `!continuar` `!parar` | Controles da música |
| `!fila` `!tocando` | Mostra a fila e a música atual |
| `!volume <1\|2\|musica> <0-200>` `!mutar <1\|2\|musica>` | Volume e mudo |
| `!dispositivos` `!dispositivo <1\|2> <nome>` | Também dá para escolher os dispositivos pelo chat. Para um programa: `!dispositivo 2 programa chrome` |
| `!canal` | Faz o bot aceitar comandos só no canal atual (`!canal limpar` desfaz) |
| `!prefixo` `!comando` `!comandos` | Personalização pelo chat (admin) |
| `!ajuda` | Lista os comandos com os nomes atuais |

O Spotify não deixa bots tocarem o áudio dele. Por isso o bot pega o nome e o artista no Spotify e toca a mesma música do YouTube.

## Problemas comuns

- **"Sign in to confirm you're not a bot" ou "o YouTube pediu login":** o YouTube às vezes bloqueia programas como o yt-dlp. Vá em **Configurações → Login do YouTube** e, em **Entrar com**, escolha uma destas opções:
  - **Um perfil que você já usa** (ex.: "Brave: Pessoa 1 (seu email)"). **Feche o navegador** e clique em **Usar este perfil**. O painel copia o login do YouTube desse perfil e testa. Depois pode abrir o navegador de novo normalmente.
  - **Perfil novo, só do bot.** Clique em **Entrar no YouTube…**, entre na conta na janela que abrir e **feche a janela**.

  Quando você liga o bot, o painel renova o login se ele tiver mais de 6 horas. No caso de um perfil que você já usa, ele só renova se o navegador estiver fechado; se estiver aberto, usa o login que já estava salvo. O YouTube troca os cookies com frequência, então, se o bloqueio voltar, clique em **Usar este perfil** de novo. Também dá para usar um arquivo cookies.txt ou os cookies do Firefox. Não compartilhe a pasta `perfil_youtube` nem os arquivos de cookies, porque eles dão acesso à conta.
- **O painel fala que faltam componentes:** clique em *Instalar / atualizar componentes* com a internet ligada.
- **O bot fica com o círculo verde, mas ninguém ouve:** clique em *Instalar / atualizar componentes*. Isso reinstala o `davey` na versão compatível.
- **"token inválido":** gere um novo token no portal e cole em Configurações.
- **"Message Content Intent":** ative essa opção no portal, na aba *Bot*.
- **O som do cabo sai picotado:** marque *Mostrar todas as APIs* e escolha o mesmo cabo na versão **MME**.
- **O programa não aparece na lista:** deixe algo tocando nele e clique em *Atualizar lista*. No Windows 10 anterior à versão 2004, use o VB-Cable.
- **O ícone não aparece na bandeja:** ele pode estar escondido na setinha ^ perto do relógio. Arraste o ícone para fora se quiser deixá-lo sempre visível.
- **O bot não responde:** confira o prefixo e se você está no canal configurado.

## Arquivos

- `ABRIR_PAINEL.bat`: prepara o Python e os componentes (o instalador usa este arquivo). Também abre o painel.
- `icone.ico`: o ícone do programa.
- `Desinstalar.exe`: remove o programa.
- `painel.pyw`: o painel.
- `bot.py`: o bot.
- `comum.py`: código usado pelos dois.
- `config.json`: dispositivos, volumes, prefixo, canais e comandos.
- `.env`: token e credenciais. Não compartilhe este arquivo.
- `perfil_youtube/` e `cookies_youtube.txt`: o login do YouTube feito pelo painel. Não compartilhe.

Use o bot no seu próprio servidor e respeite os termos do YouTube e do Spotify.
