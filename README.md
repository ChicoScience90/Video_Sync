# Baixador de vídeos

Baixe vídeos, músicas e GIFs da internet, com tudo em português. Também tira o áudio
de vídeos e cria legendas para eles a partir da fala. Dá para usar de dois jeitos:

- **Programa com janela** (`Baixador.exe`): cole o link e clique em Baixar, ou
  arraste um vídeo do computador para virar MP3 ou ganhar legenda. Não precisa
  instalar nada.
- **Scripts para o terminal**, para quem tem Python:
  - **`baixar_video.py`**: baixa vídeos do YouTube, X (Twitter), Instagram, TikTok,
    Facebook, Reddit, Vimeo e mais de 1000 outros sites. Também baixa só o áudio em
    MP3, só um trecho do vídeo ou uma playlist inteira.
  - **`extrair_audio.py`**: tira o áudio de vídeos que já estão no seu computador
    (MP3, M4A, FLAC e outros formatos).
  - **`baixar_gif.py`**: baixa GIFs e stickers do [GIPHY](https://giphy.com).
  - **`legendar.py`**: transcreve a fala de vídeos e salva a legenda em `.srt`.

Os downloads de vídeo usam o [yt-dlp](https://github.com/yt-dlp/yt-dlp), as
conversões usam o [ffmpeg](https://ffmpeg.org) e as legendas usam o
[faster-whisper](https://github.com/SYSTRAN/faster-whisper), que roda no seu
computador, sem internet.

**[⬇ Baixar a versão mais nova do programa](https://github.com/ChicoScience90/Video_Sync/releases/latest)**
(Windows 10 e 11)

## Programa com janela

### Como instalar

1. Baixe o **`Baixador.zip`** na página de
   [Releases](https://github.com/ChicoScience90/Video_Sync/releases/latest) deste
   repositório (fica em **Assets**, no fim da versão).
2. Clique com o botão direito no zip e escolha **Extrair tudo...**. Não abra o
   programa direto de dentro do zip.
3. Entre na pasta `Baixador` e dê dois cliques em **`Baixador.exe`**.
4. Se aparecer **"O Windows protegeu o computador"**, clique em **Mais informações** e
   depois em **Executar assim mesmo**. Isso acontece com todo programa novo que não
   tem assinatura digital paga, e só precisa fazer uma vez.

Funciona no Windows 10 e 11 (64 bits). Não precisa instalar Python: o ffmpeg e o
resto vão junto no zip.

### Como usar

1. Copie o link do vídeo, da música ou do GIF.
2. Clique em **Colar** (ou aperte Ctrl+V) e depois em **Baixar**.

As opções aparecem conforme o link:

- **Vídeo** ou **Só áudio (MP3)**. No vídeo, dá para escolher a **qualidade**.
  "Melhor" baixa a melhor versão que abre em qualquer lugar (no YouTube, até 1080p);
  para 4K, escolha 2160p.
- **Só um trecho**: marque e diga de onde até onde, por exemplo de `1:20` até `1:45`.
  Deixe o "até" vazio para ir até o fim.
- **Playlist inteira**: aparece quando o link é de um vídeo dentro de uma playlist.
- **Links do GIPHY**: as opções viram **GIF** ou **MP4** (o MP4 é bem menor, bom
  para o WhatsApp).

Dá para colar vários links de uma vez: eles entram na fila e baixam um por vez.
Cada download mostra o andamento, e no fim aparecem os botões para abrir o arquivo
ou mostrar na pasta.

Se a pasta já tiver outro vídeo com o mesmo título, o novo ganha um número, como
`Video by fulano (2).mp4`. É comum no Instagram, onde os vídeos de uma conta têm todos
o mesmo título.

#### Vídeo do computador para áudio

Na aba **Converter em áudio**, o vídeo que já está no seu computador vira áudio:

1. **Arraste o vídeo para a janela** (de qualquer aba, menos a de legendas). Também
   dá para clicar em **Escolher vídeos...** e escolher no Windows.
2. Pronto: ele entra na mesma fila dos downloads, com andamento e botão de cancelar.

- Em **Converter para**, escolha o formato: **MP3** (toca em tudo), **M4A**,
  **FLAC** e **WAV** (sem perda), **OGG** ou **OPUS**.
- Dá para arrastar vários vídeos de uma vez, ou uma pasta inteira.
- O áudio vai para a pasta dos downloads, com o mesmo nome do vídeo. Se já existir
  um arquivo com esse nome, o novo ganha um número, como `video (2).mp3`: nada é
  apagado, e o vídeo original não muda.
- Também serve para músicas: um `.wav` arrastado vira `.mp3`, por exemplo.

#### Legendar vídeo

Na aba **Legendar vídeo**, a fala do vídeo vira legenda:

1. Com essa aba aberta, **arraste o vídeo para a janela**, ou clique em **Escolher
   vídeos...**.
2. A legenda é salva num arquivo `.srt` **ao lado do vídeo**, com o mesmo nome
   (`viagem.mp4` ganha `viagem.srt`). O VLC, o MPC e o Filmes e TV do Windows
   mostram a legenda sozinhos quando ela tem o mesmo nome do vídeo.

- **Precisão**: **Rápida** serve para a maioria dos vídeos. **Mais precisa** erra
  menos, mas demora mais ou menos o dobro.
- **Idioma da fala**: o programa detecta sozinho. Escolha o idioma só se ele errar.
- **Legenda em**: para a legenda sair **traduzida**. Um vídeo falado em inglês pode
  ganhar legenda em português, por exemplo. Veja
  [Legendas traduzidas](#legendas-traduzidas).
- **Embutir no vídeo**: cria também uma cópia do vídeo com a legenda dentro, como
  `viagem (legendado).mp4`, sem perder qualidade. Funciona com MP4, MOV e MKV.
- Se já existir uma legenda com esse nome, a nova ganha um número, como
  `viagem (2).srt`: nada é apagado, e o vídeo original não muda.
- **Cancelar** pode levar alguns segundos (até uns 30 s na Mais precisa): o programa
  termina o trecho de 30 s que está transcrevendo e para. Nenhum `.srt` pela metade
  fica para trás.

Na primeira vez, o programa baixa o **modelo de transcrição**: 464 MB na Rápida,
1,4 GB na Mais precisa. Isso acontece uma vez só. Depois, a transcrição é feita no
seu computador, sem internet e sem conta. Num computador comum, a Rápida leva menos
que a duração do vídeo, e a Mais precisa, mais ou menos a duração. Enquanto
transcreve, ele usa cerca de 1 GB de memória.

#### Legendas traduzidas

Em **Legenda em**, escolha o idioma em que a legenda deve sair, se for diferente
da fala:

| Legenda em     | Como é feita                                   | Baixa na 1ª vez |
| -------------- | ---------------------------------------------- | --------------- |
| Idioma da fala | sem tradução (o padrão)                        | nada            |
| Inglês         | o próprio Whisper traduz enquanto transcreve   | nada            |
| Português      | o Whisper transcreve e um tradutor traduz      | 63 MB           |
| Espanhol       | o Whisper transcreve e um tradutor traduz      | 83 MB           |

Funciona com fala em qualquer idioma que o Whisper entende: um vídeo em francês
também ganha legenda em português. Deixe o **Idioma da fala** em "Detectar
sozinho": se ele estiver fixo em português e o vídeo for em inglês, o Whisper
escreve em português o que ouviu, sem passar pelo tradutor, e a legenda sai ruim. O
programa avisa quando percebe isso. A tradução é feita no computador, sem internet
depois do download, e leva poucos segundos. Ela é boa para entender o vídeo, mas
às vezes sai uma frase "dura", como acontece com qualquer tradutor automático
("like and subscribe" pode virar "gostar e assinar").

No botão de ajustes, no alto da janela, ficam as **configurações**: a pasta dos
downloads e o **login do navegador**, para vídeos que pedem conta.

**Algum site parou de funcionar?** Clique em **Atualizar**, no rodapé, e abra o
programa de novo. O programa também avisa sozinho quando tem versão nova do yt-dlp
disponível.

### Para quem mexe no código

A janela também roda direto pelo Python (depois da [instalação](#instalação) dos
scripts):

```
python baixador.py
```

Para gerar o zip que vai para os amigos:

```
python -m pip install pyinstaller
python empacotar.py
```

O resultado fica em `dist\Baixador.zip` (aproximadamente 160 MB). O zip **não vai
para o repositório** (a pasta `dist/` está no `.gitignore`): ele é publicado à parte,
nos Releases.

Para lançar uma versão nova:

1. Mude o `VERSAO` no `baixador.py` (por exemplo, de `1.3.1` para `1.4.0`).
2. Rode os testes com `python -m unittest` (não precisa instalar nada; eles não
   usam a internet). Depois gere o zip de novo com `python empacotar.py` e teste o
   `Baixador.exe` extraído, seguindo a [lista de testes à mão](#lista-de-testes-à-mão).
3. Envie o código: no GitHub Desktop, escreva um resumo, clique em **Commit to
   main** e depois em **Push origin**.
4. Na [página do repositório](https://github.com/ChicoScience90/Video_Sync), clique
   em **Releases** → **Draft a new release**, crie uma tag com a versão (por exemplo
   `v1.4.0`), anexe o `Baixador.zip` e publique.

Quem já usa o programa apaga a pasta velha e extrai a nova: os downloads e as
configurações ficam em outras pastas, então nada se perde.

Como o programa é feito:

| Arquivo             | O que faz                                                  |
| ------------------- | ---------------------------------------------------------- |
| `baixador.py`       | abre a janela e liga a tela ao motor                       |
| `interface/`        | a tela, em HTML, CSS e JavaScript                          |
| `motor.py`          | a fila de downloads, conversões e legendas (usa os scripts |
|                     | abaixo)                                                    |
| `atualizacao.py`    | mantém o yt-dlp em dia, inclusive no programa empacotado   |
| `empacotar.py`      | gera o `Baixador.zip` com o PyInstaller                    |
| `hook_pythonnet.py` | ajuda o `.exe` a achar o `Python.Runtime.dll` da janela,   |
|                     | de qualquer pasta em que ele for aberto                    |
| `tests/`            | os testes automáticos (`python -m unittest`)               |

#### Lista de testes à mão

Antes de publicar uma versão, abra o `Baixador.exe` extraído do zip e confira:

- [ ] um link do YouTube baixa em vídeo e em MP3;
- [ ] dois vídeos do Instagram da mesma conta ficam os dois na pasta, o segundo com
  `(2)` no nome;
- [ ] um link de uma série da Netflix mostra a mensagem do DRM e não baixa nada;
- [ ] um vídeo arrastado na aba **Converter em áudio** vira MP3;
- [ ] um vídeo com fala em português, na aba **Legendar vídeo**, ganha o `.srt`;
- [ ] com **Legenda em** Português, um vídeo falado em inglês ganha o `.srt` em
  português;
- [ ] um vídeo só com música termina com a mensagem de que não achou fala;
- [ ] cancelar durante a transcrição para em até uns 30 s e não deixa `.srt` pela
  metade;
- [ ] com **Embutir no vídeo**, um MP4 ganha a cópia legendada (a legenda aparece
  no VLC em Legenda → Faixa de legenda);
- [ ] o segundo vídeo legendado em seguida começa sem esperar carregar o modelo;
- [ ] as opções da aba de legendas continuam iguais depois de fechar e abrir.

Para testar o primeiro download do modelo de novo, apague a pasta
`%LOCALAPPDATA%\Baixador\modelos`.

## Scripts para o terminal

### Instalação

1. Instale o **Python 3.10 ou mais novo** pelo site
   [python.org/downloads](https://www.python.org/downloads/). No Windows, marque a
   opção **"Add python.exe to PATH"** na primeira tela do instalador.
2. Baixe este projeto: botão verde **Code** → **Download ZIP**, e extraia a pasta.
   Se você usa git, também pode clonar o repositório:

   ```
   git clone https://github.com/ChicoScience90/Video_Sync.git
   ```
3. Abra um terminal **dentro da pasta do projeto**. No Windows 11, clique com o botão
   direito dentro da pasta e escolha **"Abrir no Terminal"**.
4. Instale as dependências:

   ```
   python -m pip install -r requirements.txt
   ```

No macOS e no Linux, use `python3` no lugar de `python` em todos os comandos.

O `baixar_gif.py` não precisa do passo 4: ele usa só o Python. O passo 4 também
instala o faster-whisper, usado só pelo `legendar.py`.

> **Coloque sempre o link entre aspas.** Muitos links têm `&`, que quebra o comando
> no PowerShell e no CMD.

Para ver todas as opções de qualquer script, use `-h`, por exemplo
`python baixar_video.py -h`.

### Baixar vídeos: `baixar_video.py`

```
python baixar_video.py "https://www.youtube.com/watch?v=..."
```

O vídeo é salvo em MP4 (vídeo H.264 e áudio AAC), que abre em qualquer player,
celular ou editor. A miniatura vira a capa do arquivo, e o título, o autor e a data
vão junto.

| Para...                         | Use                                          |
| ------------------------------- | -------------------------------------------- |
| baixar um vídeo                 | `python baixar_video.py "URL"`               |
| baixar vários de uma vez        | `python baixar_video.py "URL1" "URL2"`       |
| baixar só o áudio, em MP3       | `python baixar_video.py "URL" --mp3`         |
| baixar só um trecho             | `python baixar_video.py "URL" -t 1:20-1:45`  |
| baixar de 1:20 até o fim        | `python baixar_video.py "URL" -t 1:20-`      |
| baixar a playlist inteira       | `python baixar_video.py "URL" --playlist`    |
| limitar a resolução             | `python baixar_video.py "URL" -q 720`        |
| salvar em outra pasta           | `python baixar_video.py "URL" -o "D:\Vídeos"` |
| colar o link depois de abrir    | `python baixar_video.py`                     |

As opções podem ser combinadas: `--mp3 -t 0:30-1:10` baixa só esse trecho, em MP3.

**Qualidade.** Sem `-q`, vem a melhor qualidade em H.264 (no YouTube, até 1080p).
Para 4K, use `-q 2160`.

**Trechos (`-t`).** Aceita segundos (`90-120`), minutos:segundos (`1:20-1:45`) e
horas:minutos:segundos (`1:02:03-1:05:00`). O corte é exato. No vídeo ele demora um
pouco mais, porque o trecho é recodificado. O arquivo ganha o trecho no nome, por
exemplo `Meu vídeo (trecho 1m20s-1m45s).mp4`, então não substitui o vídeo completo.

**Playlists.** Use `--playlist` com o link de um vídeo que está dentro de uma
playlist (os que têm `&list=` no final). Sem essa opção, só aquele vídeo é baixado.
Os vídeos vão para uma subpasta com o nome da playlist, numerados (`001 - ...`,
`002 - ...`). Se um vídeo da lista der erro, os outros continuam. Links só de
playlist (`youtube.com/playlist?list=...`) baixam a lista inteira mesmo sem
`--playlist`.

**Vídeos que pedem login** (privados, com restrição de idade etc.). Use o login do
seu navegador com `--cookies-navegador firefox`, com o navegador fechado. O Firefox é
o que funciona melhor; a opção também aceita `chrome`, `edge`, `brave`, `opera`,
`vivaldi`, `chromium`, `safari` e `whale`. Outra opção é usar um arquivo exportado do
navegador com `--cookies cookies.txt`.

**Download interrompido.** Se você parar um download com Ctrl+C, rode o mesmo comando
de novo para continuar de onde parou. Rodar de novo um download que já terminou não
baixa o arquivo outra vez.

**Nome do arquivo.** É o título do vídeo. Se a pasta já tiver outro vídeo com o mesmo
título, o novo ganha um número: `Meu vídeo (2).mp4`. Enquanto baixa, o arquivo tem um
código no nome, como `Meu vídeo [1a2b3c4d].mp4.part`, que some no fim.

### Extrair o áudio de vídeos: `extrair_audio.py`

```
python extrair_audio.py "meu video.mp4"
```

| Para...                         | Use                                                   |
| ------------------------------- | ----------------------------------------------------- |
| converter um vídeo              | `python extrair_audio.py "video.mp4"`                 |
| converter vários                | `python extrair_audio.py "video1.mp4" "video2.webm"`  |
| converter uma pasta inteira     | `python extrair_audio.py videos_baixados`             |
| escolher o formato              | `python extrair_audio.py "video.mp4" -f m4a`          |
| aumentar a qualidade            | `python extrair_audio.py "video.mp4" -b 320k`         |
| refazer um áudio que já existe  | `python extrair_audio.py "video.mp4" --sobrescrever`  |

Rodando só `python extrair_audio.py`, ele pergunta qual arquivo converter. Dá para
**arrastar o vídeo para a janela do terminal** ou só apertar Enter para converter
todos os vídeos da pasta `videos_baixados`.

Os formatos são `mp3` (padrão), `m4a`, `ogg`, `opus`, `flac` e `wav`. A qualidade
padrão é `192k`. Se o áudio do vídeo já estiver no formato pedido (por exemplo, AAC
para `m4a`), ele é copiado sem reconverter: fica instantâneo e sem perda. Título,
autor e capa do vídeo vão junto (a capa só em MP3, M4A e FLAC).

Para baixar direto em MP3, sem guardar o vídeo, use
`python baixar_video.py "URL" --mp3`. Prefere sem terminal? O programa com janela faz
o mesmo na aba [Converter em áudio](#vídeo-do-computador-para-áudio).

### Baixar GIFs do GIPHY: `baixar_gif.py`

```
python baixar_gif.py "https://giphy.com/gifs/..."
```

Para pegar o link, abra o GIF no site e copie o endereço da barra do navegador, ou
clique com o botão direito no GIF e escolha "Copiar endereço da imagem". Também
funcionam links de sticker, de GIF incorporado em outro site (`giphy.com/embed/...`)
e links curtos (`gph.is/...`).

| Para...                         | Use                                     |
| ------------------------------- | --------------------------------------- |
| baixar um GIF                   | `python baixar_gif.py "URL"`            |
| baixar vários                   | `python baixar_gif.py "URL1" "URL2"`    |
| salvar em MP4 (bem menor)       | `python baixar_gif.py "URL" -f mp4`     |

O GIF vem na qualidade original, com o título no nome do arquivo. O MP4 é bom para
mandar no WhatsApp, mas o sticker perde o fundo transparente.

### Legendar vídeos: `legendar.py`

```
python legendar.py "meu video.mp4"
```

A legenda é salva ao lado do vídeo, com o mesmo nome: `meu video.mp4` ganha
`meu video.srt`.

| Para...                           | Use                                             |
| --------------------------------- | ----------------------------------------------- |
| legendar um vídeo                 | `python legendar.py "video.mp4"`                |
| legendar vários                   | `python legendar.py "video1.mp4" "video2.mkv"`  |
| legendar uma pasta inteira        | `python legendar.py videos_baixados`            |
| usar o modelo mais preciso        | `python legendar.py "video.mp4" -m medium`      |
| dizer o idioma da fala            | `python legendar.py "video.mp4" -l pt`          |
| legenda traduzida para português  | `python legendar.py "video.mp4" -t pt`          |
| também embutir a legenda no vídeo | `python legendar.py "video.mp4" --embutir`      |
| refazer uma legenda que já existe | `python legendar.py "video.mp4" --sobrescrever` |

Rodando só `python legendar.py`, ele pergunta qual arquivo legendar, como o
`extrair_audio.py`.

**Modelos (`-m`).** O `small` (padrão) baixa 464 MB e é rápido. O `medium` baixa
1,4 GB, erra menos e demora mais ou menos o dobro: num teste, um vídeo de 47 s
levou 22 s no `small` e 49 s no `medium`. O modelo é baixado na primeira vez e
fica em `%LOCALAPPDATA%\Baixador\modelos`, a mesma pasta que o programa com janela
usa: quem já baixou por um não baixa de novo pelo outro.

**Idioma (`-l`).** Aceita `auto` (padrão, detecta sozinho), `pt`, `en` e `es`.

**Tradução (`-t`).** A legenda sai no idioma pedido: `pt`, `en` ou `es`, do mesmo
jeito da [aba de legendas](#legendas-traduzidas). Com `pt` e `es`, o tradutor é
baixado na primeira vez para a mesma pasta dos modelos.

**Embutir (`--embutir`).** Cria `video (legendado).mp4` com a legenda como faixa
que dá para ligar e desligar no player, sem recodificar o vídeo. Funciona com MP4,
MOV e MKV; nos outros formatos, sai só o `.srt`.

**Cada linha da legenda tem no máximo 42 letras**, o padrão de TV e streaming, e as
frases longas são divididas em linhas de tamanho parecido.

**Para parar, aperte Ctrl+C.** O que estava pela metade (a legenda, a cópia
legendada ou o download do modelo) é apagado. Vídeos longos são transcritos em
blocos de 5 minutos, cortados nas pausas da fala, então o Ctrl+C responde rápido
mesmo num vídeo de horas: em poucos segundos no `small`, em até uns 30 s no
`medium`.

## Onde ficam os arquivos

O programa com janela salva tudo em `Downloads\Baixador` (dá para trocar nas
configurações). As configurações e o registro do que aconteceu ficam em
`%LOCALAPPDATA%\Baixador`.

Os scripts criam cada um a sua pasta ao lado dos arquivos do projeto:

| Script             | Pasta               |
| ------------------ | ------------------- |
| `baixar_video.py`  | `videos_baixados/`  |
| `extrair_audio.py` | `audios_extraidos/` |
| `baixar_gif.py`    | `gifs_baixados/`    |

Para salvar em outro lugar, use `-o "caminho da pasta"` em qualquer um deles.

As **legendas** são a exceção: tanto o programa com janela quanto o `legendar.py`
salvam o `.srt` ao lado do vídeo, porque os players só acham a legenda sozinhos
assim. O **modelo de transcrição** e os **tradutores** ficam em
`%LOCALAPPDATA%\Baixador\modelos`; para liberar o espaço, é só apagar essa pasta
(eles são baixados de novo se precisar).

## Problemas comuns

**Parou de funcionar, ou apareceu um aviso dizendo que o YouTube mudou algo.** Sites
como o YouTube mudam com frequência, e o yt-dlp é atualizado para acompanhar. No
programa com janela, clique em **Atualizar**, no rodapé. Nos scripts, rode:

```
python baixar_video.py --atualizar
```

**"Sign in to confirm you're not a bot" ou outro pedido de login.** Acontece quando a
sua rede fez muitos acessos seguidos. Espere um pouco e tente de novo, ou use o login
do navegador: no programa com janela, nas configurações; nos scripts, com
`--cookies-navegador firefox`. Deixe o navegador fechado enquanto baixa.

**"Esse site protege o conteúdo contra cópia (DRM)".** É o caso da Netflix, HBO Max,
Disney+, Prime Video, Apple TV+, Paramount+, Crunchyroll, Spotify, Deezer e outros
serviços de streaming: o vídeo ou a música chega criptografado, e só o aplicativo
oficial abre. Não dá para baixar deles, nem com o login de quem assina. Para ver ou
ouvir sem internet, use o download do próprio aplicativo.

**"O Windows protegeu o computador" ao abrir o `Baixador.exe`.** Clique em **Mais
informações** → **Executar assim mesmo**. É um alerta comum com programas novos que
não têm assinatura digital paga; o código-fonte está disponível aqui para conferência.

**O `Baixador.exe` diz que não conseguiu abrir a janela.** Ele usa o Microsoft Edge
WebView2, que já vem no Windows 11. No Windows 10, instale o "WebView2 Runtime" pelo
site da Microsoft (procure por "WebView2 Runtime" e baixe o "Evergreen Bootstrapper").

**Deu erro e não sei por quê.** Nas configurações do programa com janela, clique em
**Abrir o registro**. Ele mostra o que aconteceu e ajuda quem for investigar o
problema.

**"python não é reconhecido como comando".** O Python não foi adicionado ao PATH na
instalação. Reinstale marcando "Add python.exe to PATH", ou use `py` no lugar de
`python`.

**O comando dá erro estranho ou baixa o vídeo errado.** Confira se o link está entre
aspas.

**O Chrome ou o Edge não funcionam com `--cookies-navegador`.** Esses navegadores
protegem os cookies de um jeito que costuma falhar. Prefira o Firefox.

**A legenda diz "não achei fala nesse vídeo".** O programa pula os trechos sem voz,
e em vídeos só com música não sobra nada. Se o vídeo tem fala, mas com muito barulho
ou música alta por cima, tente a precisão **Mais precisa** (`-m medium` no
terminal).

**A legenda saiu no idioma errado ou com muitos erros.** Escolha o idioma da fala em
vez de "Detectar sozinho" (`-l pt` no terminal) e, se ainda errar muito, use a
precisão **Mais precisa**.

**A legenda demora muito ou o computador fica lento.** A transcrição usa o
processador inteiro e cerca de 1 GB de memória. Na precisão **Rápida**, leva menos
que a duração do vídeo; a **Mais precisa** leva mais ou menos o dobro disso. Feche
outros programas pesados enquanto ela roda.

**A legenda traduzida ficou estranha.** Primeiro confira se a transcrição está
certa: escolha "Idioma da fala" em **Legenda em** e veja o `.srt`. Se ela já tiver
erros, use a precisão **Mais precisa**, que melhora as duas etapas. Se só a tradução
estiver estranha, é o limite do tradutor automático.

## Créditos

As legendas usam o [faster-whisper](https://github.com/SYSTRAN/faster-whisper) e os
tradutores do [Argos Translate](https://github.com/argosopentech/argos-translate).
O tradutor de inglês para português é o OPUS-MT, de Jörg Tiedemann e Santhosh
Thottingal (Universidade de Helsinque), sob a licença CC-BY 4.0.

## Uso responsável

Baixe apenas conteúdo que você tem direito de baixar: vídeos seus, conteúdo liberado
pelo autor ou para uso pessoal permitido pela lei do seu país. Respeite os direitos
autorais e os termos de uso de cada site.
