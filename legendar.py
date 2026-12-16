r"""
legendar.py — transcreve a fala de vídeos e salva a legenda num arquivo .srt.

Como usar:
    python legendar.py "video.mp4"                   um vídeo
    python legendar.py "video1.mp4" "video2.mkv"     vários de uma vez
    python legendar.py videos_baixados               todos os vídeos de uma pasta
    python legendar.py                               pergunta qual arquivo

Quando ele pergunta, dá para arrastar o vídeo para o terminal, ou só apertar Enter
para legendar todos os vídeos de videos_baixados.

Opções:
    -m medium          modelo: small (rápido, padrão) ou medium (mais preciso, lento)
    -l pt              idioma da fala: auto (padrão), pt, en, es
    -t pt              legenda traduzida: pt, en ou es (ex.: vídeo em inglês -> pt)
    --embutir         também cria uma cópia do vídeo com a legenda dentro (MP4/MKV)
    --sobrescrever     refaz a legenda mesmo que o .srt já exista

Onde ficam os arquivos:
    A legenda fica ao lado do vídeo, com o mesmo nome: "video.mp4" gera "video.srt".
    Os players (VLC, o Filmes e TV do Windows, o MPC) acham sozinhos uma legenda com
    o mesmo nome do vídeo. Com --embutir, sai também "video (legendado).mp4".

A transcrição é feita no seu computador, com o Whisper (faster-whisper), sem
internet e sem conta. Na primeira vez, o programa baixa o modelo de transcrição
(464 MB no small, 1,4 GB no medium) e guarda em %LOCALAPPDATA%\Baixador\modelos.
Com -t pt ou -t es, baixa também um tradutor (63 MB ou 83 MB), uma vez só.
Enquanto transcreve, ele usa cerca de 1 GB de memória.

Com janela: aba "Legendar vídeo" do Baixador (python baixador.py).

Instalação (uma vez só):
    python -m pip install -U faster-whisper imageio-ffmpeg
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import textwrap
import threading
import types
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import extrair_audio
from extrair_audio import (
    LinhaDeProgresso,
    configurar_console,
    encontrar_ffmpeg,
    listar_videos,
    pedir_entradas,
    sem_janela,
)


# ──────────────────────────────────────────────────────────────────────────────────────
# Configurações
# ──────────────────────────────────────────────────────────────────────────────────────

# Não há pasta de saída: a legenda é um arquivo-companheiro do vídeo, não um download,
# e os players só a acham sozinhos quando ela está ao lado dele, com o mesmo nome.

# Pasta compartilhada com o Baixador (o programa com janela), para baixar uma vez só.
PASTA_DE_MODELOS = (
    Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Baixador" / "modelos"
)


class Modelo(NamedTuple):
    rotulo: str       # como aparece na tela
    repositorio: str  # no Hugging Face
    tamanho_mb: int   # para avisar antes de baixar


# Os tamanhos estão em MB "do Windows" (1 MB = 1024 KB), a mesma conta da barra de
# download e do Explorador de Arquivos; assim o aviso e a barra mostram o mesmo número.
MODELOS = {
    "small":  Modelo("Rápida",       "Systran/faster-whisper-small",   464),
    "medium": Modelo("Mais precisa", "Systran/faster-whisper-medium", 1460),
}

# os arquivos que formam um modelo (o resto do repositório é README e afins)
ARQUIVOS_DO_MODELO = ("config.json", "tokenizer.json", "vocabulary.txt", "model.bin")

# código da tela -> código do Whisper (None = detectar sozinho)
LINGUAS = {"auto": None, "pt": "pt", "en": "en", "es": "es"}

# idioma da legenda, quando ela deve sair traduzida ("" = no idioma da fala)
TRADUCOES = {"": None, "pt": "pt", "en": "en", "es": "es"}


class Tradutor(NamedTuple):
    pasta: str       # dentro de PASTA_DE_MODELOS
    url: str         # pacote do Argos Translate (um zip)
    tamanho_mb: int  # do zip, em MB "do Windows", como o MODELOS


# Para o inglês, quem traduz é o próprio Whisper, sem baixar nada. Para os outros
# idiomas, o Whisper leva a fala para o inglês (se ela já não for) e um tradutor do
# Argos Translate passa do inglês para o idioma pedido: dois tradutores cobrem
# qualquer idioma que o Whisper entende. Eles rodam no mesmo CTranslate2 do
# faster-whisper, no computador, sem internet depois de baixados.
ARGOS = "https://argos-net.com/v1/translate-{}.argosmodel"
TRADUTORES = {
    # o en_pb (português do Brasil) é o OPUS-MT, da Universidade de Helsinque
    "pt": Tradutor("tradutor-en-pt", ARGOS.format("en_pb-1_9"), 63),
    # o en_es foi treinado com legendas de filmes (OpenSubtitles)
    "es": Tradutor("tradutor-en-es", ARGOS.format("en_es-1_0"), 83),
}
ARQUIVOS_DO_TRADUTOR = ("model/model.bin", "sentencepiece.model")
TRECHOS_POR_LOTE = 16  # frases traduzidas de uma vez (e o cancelar entre os lotes)

# certeza mínima da detecção para avisar que o idioma escolhido parece errado
CERTEZA_PARA_AVISAR = 0.8

# para o relatório ("idioma detectado: português") e a etiqueta da faixa embutida
NOMES_DAS_LINGUAS = {
    "pt": "português", "en": "inglês", "es": "espanhol", "fr": "francês",
    "it": "italiano", "de": "alemão", "ja": "japonês", "ko": "coreano",
}
CODIGOS_ISO = {  # ISO 639-2, que é o que o MP4 e o MKV guardam
    "pt": "por", "en": "eng", "es": "spa", "fr": "fra",
    "it": "ita", "de": "deu", "ja": "jpn", "ko": "kor",
}

# formatos que aceitam faixa de legenda sem recodificar: extensão -> codec da faixa
EMBUTIVEIS = {".mp4": "mov_text", ".m4v": "mov_text", ".mov": "mov_text", ".mkv": "srt"}

API_DO_HF  = "https://huggingface.co/api/models/{repo}/tree/main"
ARQUIVO_HF = "https://huggingface.co/{repo}/resolve/main/{arquivo}"
MANIFESTO  = "manifesto.json"  # escrito por último: existe manifesto = modelo completo

AMOSTRAS_POR_SEGUNDO = 16_000  # o Whisper quer áudio mono a 16 kHz

# Vídeos longos são transcritos em blocos de ~5 min. Antes da primeira frase, o
# Whisper prepara o áudio todo (acha a fala, detecta o idioma), e isso não dá para
# interromper: num vídeo de 2 h, eram 2 min sem conseguir cancelar. Em blocos, o
# cancelar é atendido entre um bloco e outro. O corte cai na maior pausa entre falas
# dos últimos 30 s do bloco, para não partir uma frase no meio.
SEGUNDOS_POR_BLOCO = 5 * 60
SEGUNDOS_PARA_ACHAR_PAUSA = 30

# letras por linha da legenda: o padrão das legendas de TV e streaming, que cabe na
# tela até no celular em pé
LETRAS_POR_LINHA = 42


# ──────────────────────────────────────────────────────────────────────────────────────
# Funções de apoio
# ──────────────────────────────────────────────────────────────────────────────────────

CONFIRA_A_CONEXAO = "Confira sua conexão com a internet e tente de novo."


class ErroLegenda(Exception):
    """Erro com a mensagem já pronta para mostrar, e o que fazer (a dica)."""

    def __init__(self, mensagem: str, dica: str = "") -> None:
        super().__init__(mensagem)
        self.dica = dica


class Segmento(NamedTuple):
    """Um trecho de fala: vira um bloco numerado do .srt."""

    inicio: float  # em segundos
    fim: float
    texto: str


def tamanho(num_bytes: float | None) -> str:
    """1536 -> '1.5 KB'"""
    valor = float(num_bytes or 0)
    for unidade in ("B", "KB", "MB"):
        if valor < 1024:
            return f"{valor:.1f} {unidade}"
        valor /= 1024
    return f"{valor:.2f} GB"


def nome_livre(destino: Path) -> Path:
    """'video.srt' -> 'video (2).srt' se já existir (nada é apagado)."""
    numero = 2
    livre = destino
    while livre.exists():
        livre = destino.with_name(f"{destino.stem} ({numero}){destino.suffix}")
        numero += 1
    return livre


def nome_da_lingua(codigo: str | None) -> str:
    return NOMES_DAS_LINGUAS.get(codigo or "", codigo or "desconhecido")


# ──────────────────────────────────────────────────────────────────────────────────────
# Modelo de transcrição
# ──────────────────────────────────────────────────────────────────────────────────────

def caminho_do_modelo(nome: str) -> Path:
    return PASTA_DE_MODELOS / f"faster-whisper-{nome}"


def ler_manifesto(pasta: Path) -> dict[str, int] | None:
    """Os tamanhos dos arquivos, guardados no fim do download (None = incompleto)."""
    try:
        manifesto = json.loads((pasta / MANIFESTO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifesto, dict):
        return None
    return manifesto


def modelo_pronto(nome: str) -> bool:
    """Todos os arquivos estão lá, com o tamanho anotado no manifesto?"""
    return pasta_completa(caminho_do_modelo(nome), ARQUIVOS_DO_MODELO, exatos=True)


def pasta_completa(pasta: Path, obrigatorios: tuple, exatos: bool = False) -> bool:
    """Os arquivos do manifesto estão lá, com o tamanho anotado?

    obrigatorios precisam estar no manifesto; com exatos, só eles podem estar.
    """
    manifesto = ler_manifesto(pasta)
    if not manifesto or not set(obrigatorios) <= set(manifesto):
        return False
    if exatos and set(manifesto) != set(obrigatorios):
        return False
    for arquivo, esperado in manifesto.items():
        caminho = pasta / arquivo
        if not caminho.is_file() or caminho.stat().st_size != esperado:
            return False
    return True


def estado_do_modelo(nome: str) -> dict:
    """Para a janela consultar sem baixar nada."""
    return {"pronto": modelo_pronto(nome), "tamanho_mb": MODELOS[nome].tamanho_mb}


def abrir_url(url: str, tempo: int = 30):
    pedido = urllib.request.Request(url, headers={"User-Agent": "Baixador"})
    return urllib.request.urlopen(pedido, timeout=tempo)


def listar_arquivos_do_repo(repositorio: str) -> dict[str, int]:
    """Pergunta ao Hugging Face o tamanho de cada arquivo do modelo."""
    try:
        with abrir_url(API_DO_HF.format(repo=repositorio)) as resposta:
            itens = json.load(resposta)
    except (OSError, ValueError) as erro:
        raise ErroLegenda(
            "não consegui baixar o modelo de legendas.", CONFIRA_A_CONEXAO
        ) from erro
    return arquivos_validos(itens)


def arquivos_validos(itens: Any) -> dict[str, int]:
    """Filtra a resposta da API: só os arquivos do modelo, com tamanho em bytes.

    Um nome de arquivo que sairia da pasta do modelo (como '../algo') é recusado,
    mesmo que o servidor mande: a mesma defesa da atualização do yt-dlp.
    """
    tamanhos = {}
    for item in itens if isinstance(itens, list) else []:
        if not isinstance(item, dict):
            continue
        nome, bytes_ = item.get("path"), item.get("size")
        if nome in ARQUIVOS_DO_MODELO and isinstance(bytes_, int) and bytes_ > 0:
            tamanhos[nome] = bytes_
    if set(tamanhos) != set(ARQUIVOS_DO_MODELO):
        raise ErroLegenda(
            "o modelo de legendas no servidor está diferente do esperado.",
            "Tente de novo mais tarde.",
        )
    return tamanhos


def dentro_da_pasta(pasta: Path, nome: str) -> Path:
    destino = (pasta / nome).resolve()
    if not destino.is_relative_to(pasta.resolve()):
        raise ErroLegenda("o modelo baixado é estranho; nada foi salvo.")
    return destino


def baixar_modelo(
    nome: str, ao_progredir: Callable[[int, int], None] | None = None
) -> Path:
    """Baixa o modelo para PASTA_DE_MODELOS e devolve a pasta dele.

    Cada arquivo é baixado num .part e só renomeado no fim. ao_progredir(lidos, total)
    é chamado no caminho, com os bytes de todos os arquivos somados; se ele
    interromper (é assim que a janela cancela), o .part é apagado e o erro sobe.
    """
    modelo = MODELOS[nome]
    pasta = caminho_do_modelo(nome)
    tamanhos = listar_arquivos_do_repo(modelo.repositorio)
    total = sum(tamanhos.values())

    livre = shutil.disk_usage(PASTA_DE_MODELOS.anchor or Path.home()).free
    if livre < total:
        raise ErroLegenda(
            f"falta espaço no disco para o modelo de legendas: ele ocupa "
            f"{tamanho(total)} e há só {tamanho(livre)} livres.",
            "Libere espaço no disco e tente de novo.",
        )

    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / MANIFESTO).unlink(missing_ok=True)  # incompleto até o fim
    lidos = 0

    for arquivo, esperado in tamanhos.items():
        destino = dentro_da_pasta(pasta, arquivo)
        if destino.is_file() and destino.stat().st_size == esperado:
            lidos += esperado  # sobrou de um download interrompido
            continue

        temporario = destino.with_name(destino.name + ".part")
        url = ARQUIVO_HF.format(repo=modelo.repositorio, arquivo=arquivo)
        try:
            with abrir_url(url, tempo=60) as resposta, temporario.open("wb") as saida:
                while bloco := resposta.read(1024 * 1024):
                    saida.write(bloco)
                    lidos += len(bloco)
                    if ao_progredir:
                        ao_progredir(lidos, total)
        except OSError as erro:
            temporario.unlink(missing_ok=True)
            raise ErroLegenda(
                "o download do modelo de legendas parou no meio.", CONFIRA_A_CONEXAO
            ) from erro
        except BaseException:
            temporario.unlink(missing_ok=True)
            raise

        if temporario.stat().st_size != esperado:
            temporario.unlink(missing_ok=True)
            raise ErroLegenda(
                "o download do modelo de legendas veio incompleto.", CONFIRA_A_CONEXAO
            )
        temporario.replace(destino)

    (pasta / MANIFESTO).write_text(json.dumps(tamanhos, indent=2), encoding="utf-8")
    return pasta


def importar_whisper():
    """O WhisperModel do faster-whisper, mesmo sem o PyAV instalado.

    O programa empacotado não leva o PyAV (são 78 MB de DLLs): o faster-whisper só o
    usa para ler arquivos de áudio, e aqui quem lê é o ffmpeg (veja ler_audio). Mas
    ele faz "import av" ao abrir, então um módulo vazio fica no lugar.
    """
    try:
        import av  # noqa: F401
    except ImportError:
        sys.modules["av"] = types.ModuleType("av")
    from faster_whisper import WhisperModel

    return WhisperModel


# Um modelo carregado ocupa cerca de 1 GB de memória: guarda só um por vez, para a
# segunda legenda em sequência não esperar carregar de novo.
_modelo_aberto: dict[str, Any] = {}
_trava_do_modelo = threading.Lock()


def abrir_modelo(nome: str, ao_progredir: Callable[[int, int], None] | None = None):
    """Devolve o modelo pronto para transcrever, baixando na primeira vez."""
    with _trava_do_modelo:
        if nome in _modelo_aberto:
            return _modelo_aberto[nome]

        if not modelo_pronto(nome):
            baixar_modelo(nome, ao_progredir)

        try:
            WhisperModel = importar_whisper()
        except ImportError as erro:
            raise ErroLegenda(
                "falta o faster-whisper.",
                "Instale com: python -m pip install -U faster-whisper",
            ) from erro

        _modelo_aberto.clear()  # solta o outro antes de carregar (memória)
        try:
            # int8 é o modo mais rápido na CPU, e quase não perde precisão
            modelo = WhisperModel(
                str(caminho_do_modelo(nome)), device="cpu", compute_type="int8"
            )
        except MemoryError as erro:
            raise ErroLegenda(
                "falta memória para o modelo de legendas (ele usa cerca de 1 GB).",
                "Feche outros programas ou use o modelo rápido.",
            ) from erro
        except Exception as erro:
            raise ErroLegenda(
                "o modelo de legendas está com defeito.",
                f"Apague a pasta {caminho_do_modelo(nome)} e tente de novo.",
            ) from erro

        _modelo_aberto[nome] = modelo
        return modelo


# ──────────────────────────────────────────────────────────────────────────────────────
# Tradutor
# ──────────────────────────────────────────────────────────────────────────────────────

def precisa_de_tradutor(traducao: str, idioma: str = "auto") -> bool:
    """A legenda pedida precisa de um tradutor baixado? (Para o inglês, não.)"""
    return traducao in TRADUTORES and LINGUAS.get(idioma) != traducao


def caminho_do_tradutor(lingua: str) -> Path:
    return PASTA_DE_MODELOS / TRADUTORES[lingua].pasta


def tradutor_pronto(lingua: str) -> bool:
    return pasta_completa(caminho_do_tradutor(lingua), ARQUIVOS_DO_TRADUTOR)


def estado_do_tradutor(lingua: str) -> dict:
    """Para a janela consultar sem baixar nada."""
    return {"pronto": tradutor_pronto(lingua),
            "tamanho_mb": TRADUTORES[lingua].tamanho_mb}


def baixar_tradutor(
    lingua: str, ao_progredir: Callable[[int, int], None] | None = None
) -> Path:
    """Baixa o pacote do Argos e guarda só o que o tradutor usa. Devolve a pasta.

    O pacote é um zip com uma pasta dentro: dela saem a pasta "model" (o tradutor
    para o CTranslate2) e o "sentencepiece.model" (que corta o texto em pedaços).
    O resto (um separador de frases que não é preciso aqui) fica de fora.
    """
    import zipfile

    tradutor = TRADUTORES[lingua]
    pasta = caminho_do_tradutor(lingua)
    estimado = tradutor.tamanho_mb * 1024 * 1024

    # o zip e o que sai dele ficam no disco ao mesmo tempo, por um instante
    livre = shutil.disk_usage(PASTA_DE_MODELOS.anchor or Path.home()).free
    if livre < estimado * 3:
        raise ErroLegenda(
            f"falta espaço no disco para o tradutor: ele precisa de "
            f"{tamanho(estimado * 3)} e há só {tamanho(livre)} livres.",
            "Libere espaço no disco e tente de novo.",
        )

    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / MANIFESTO).unlink(missing_ok=True)  # incompleto até o fim
    pacote = pasta / "pacote.zip.part"
    try:
        try:
            with abrir_url(tradutor.url, tempo=60) as resposta, \
                    pacote.open("wb") as saida:
                total = int(resposta.headers.get("Content-Length") or 0) or estimado
                lidos = 0
                while bloco := resposta.read(1024 * 1024):
                    saida.write(bloco)
                    lidos += len(bloco)
                    if ao_progredir:
                        ao_progredir(min(lidos, total), total)
        except OSError as erro:
            raise ErroLegenda(
                "o download do tradutor parou no meio.", CONFIRA_A_CONEXAO
            ) from erro

        try:
            with zipfile.ZipFile(pacote) as zip_:
                manifesto = extrair_tradutor(zip_, pasta)
        except (zipfile.BadZipFile, OSError) as erro:
            raise ErroLegenda(
                "o tradutor baixado veio com defeito.", CONFIRA_A_CONEXAO
            ) from erro
    finally:
        pacote.unlink(missing_ok=True)

    (pasta / MANIFESTO).write_text(json.dumps(manifesto, indent=2), encoding="utf-8")
    return pasta


def extrair_tradutor(zip_, pasta: Path) -> dict[str, int]:
    """Tira do zip a pasta "model" e o "sentencepiece.model". Devolve o manifesto."""
    from pathlib import PurePosixPath

    manifesto = {}
    for item in zip_.infolist():
        partes = PurePosixPath(item.filename).parts[1:]  # sem a pasta de fora
        if item.is_dir() or not partes:
            continue
        if partes[0] != "model" and partes != ("sentencepiece.model",):
            continue
        nome = "/".join(partes)
        destino = dentro_da_pasta(pasta, nome)
        if item.file_size > 1024 ** 3:  # nenhum arquivo do tradutor chega perto
            raise ErroLegenda("o tradutor baixado é estranho; nada foi salvo.")
        destino.parent.mkdir(parents=True, exist_ok=True)
        temporario = destino.with_name(destino.name + ".part")
        with zip_.open(item) as entrada, temporario.open("wb") as saida:
            shutil.copyfileobj(entrada, saida, 1024 * 1024)
        temporario.replace(destino)
        manifesto[nome] = destino.stat().st_size

    if not set(ARQUIVOS_DO_TRADUTOR) <= set(manifesto):
        raise ErroLegenda(
            "o tradutor no servidor está diferente do esperado.",
            "Tente de novo mais tarde.",
        )
    return manifesto


# os tradutores são pequenos (uns 100 MB na memória): ficam abertos depois de usados
_tradutores_abertos: dict[str, Any] = {}


def abrir_tradutor(lingua: str, ao_progredir: Callable[[int, int], None] | None = None):
    """Devolve o tradutor do inglês para a língua, baixando na primeira vez."""
    with _trava_do_modelo:
        if lingua in _tradutores_abertos:
            return _tradutores_abertos[lingua]
        if not tradutor_pronto(lingua):
            baixar_tradutor(lingua, ao_progredir)
        try:
            import ctranslate2
            import sentencepiece
        except ImportError as erro:
            raise ErroLegenda(
                "falta uma peça para traduzir legendas.",
                "Instale com: python -m pip install -U sentencepiece faster-whisper",
            ) from erro

        pasta = caminho_do_tradutor(lingua)
        try:
            tradutor = (
                ctranslate2.Translator(
                    str(pasta / "model"), device="cpu", compute_type="int8"
                ),
                sentencepiece.SentencePieceProcessor(
                    model_file=str(pasta / "sentencepiece.model")
                ),
            )
        except Exception as erro:
            raise ErroLegenda(
                "o tradutor está com defeito.",
                f"Apague a pasta {pasta} e tente de novo.",
            ) from erro
        _tradutores_abertos[lingua] = tradutor
        return tradutor


def traduzir_segmentos(
    tradutor,
    segmentos: list[Segmento],
    ao_progredir: Callable[[float], None] | None = None,
) -> list[Segmento]:
    """Traduz cada trecho (do inglês), mantendo os tempos.

    ao_progredir(fração) é chamado a cada lote; se ele interromper (é assim que a
    janela cancela), a tradução para ali.
    """
    traduzir, pedacos = tradutor
    traduzidos = []
    for comeco in range(0, len(segmentos), TRECHOS_POR_LOTE):
        if ao_progredir:
            ao_progredir(comeco / len(segmentos))
        lote = segmentos[comeco:comeco + TRECHOS_POR_LOTE]
        resultados = traduzir.translate_batch(
            [pedacos.encode(s.texto, out_type=str) for s in lote], beam_size=4
        )
        for segmento, resultado in zip(lote, resultados):
            # "▁" é como o tradutor marca o espaço entre as palavras
            texto = "".join(resultado.hypotheses[0]).replace("▁", " ").strip()
            traduzidos.append(segmento._replace(texto=texto or segmento.texto))

    return continuar_frases(segmentos, traduzidos)


def continuar_frases(
    originais: list[Segmento], traduzidos: list[Segmento]
) -> list[Segmento]:
    """Tira a maiúscula que o tradutor põe no começo de um trecho que continua a
    frase do anterior ("...o açúcar e" / "Os ovos..." vira "os ovos...")."""
    resultado = traduzidos[:1]
    for anterior, original, traduzido in zip(originais, originais[1:], traduzidos[1:]):
        texto = traduzido.texto
        continua = (not anterior.texto.rstrip().endswith((".", "!", "?", "…", ":"))
                    and original.texto[:1].islower())
        if continua and texto[:1].isupper() and texto[1:2].islower():
            texto = texto[0].lower() + texto[1:]
        resultado.append(traduzido._replace(texto=texto))
    return resultado


# ──────────────────────────────────────────────────────────────────────────────────────
# Transcrição
# ──────────────────────────────────────────────────────────────────────────────────────

def ler_audio(ffmpeg: str, video: Path):
    """O áudio do vídeo como números (mono, 16 kHz), pronto para o Whisper.

    Quem lê é o ffmpeg do projeto, e não o PyAV que o faster-whisper usaria: assim o
    programa empacotado não depende de mais uma biblioteca de vídeo, e versões novas
    do PyAV (que já quebraram o faster-whisper) não importam. Uma hora de áudio ocupa
    uns 230 MB de memória.
    """
    import numpy

    analise = extrair_audio.analisar(ffmpeg, video)
    if not analise.abriu:
        raise ErroLegenda("não consegui abrir esse arquivo (não parece ser um vídeo).")
    if not analise.codec:
        raise ErroLegenda("esse vídeo não tem áudio, então não há fala para legendar.")

    resultado = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error",
            "-i", str(video), "-map", "0:a:0",
            "-f", "s16le", "-ac", "1", "-ar", str(AMOSTRAS_POR_SEGUNDO), "-",
        ],
        capture_output=True, **sem_janela(),
    )
    if resultado.returncode != 0 or not resultado.stdout:
        motivo = resultado.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ErroLegenda(
            "não consegui ler o áudio desse vídeo (ele pode estar corrompido)"
            + (f": {motivo[-1]}" if motivo else ".")
        )
    return numpy.frombuffer(resultado.stdout, numpy.int16).astype(numpy.float32) / 32768


def transcrever(
    modelo,
    audio,
    idioma: str = "auto",
    ao_progredir: Callable[[float, float], None] | None = None,
    para_ingles: bool = False,
) -> tuple[list[Segmento], str, float]:
    """Transcreve e devolve (segmentos, idioma da fala, certeza de 0 a 1).

    idioma é o da fala: "auto" ou um código do Whisper ("pt", "fr"...). Com
    para_ingles, o próprio Whisper já escreve a legenda traduzida para o inglês.
    ao_progredir(fração, segundos transcritos) é chamado no começo de cada bloco e a
    cada trecho; se ele interromper (é assim que a janela cancela), a transcrição
    para ali.
    """
    duracao = len(audio) / AMOSTRAS_POR_SEGUNDO
    pedida = LINGUAS.get(idioma, idioma)
    tarefa = "translate" if para_ingles else "transcribe"
    detectada, certeza = None, 0.0
    cortes = pontos_de_corte(audio)
    segmentos = []

    for inicio, fim in zip(cortes, cortes[1:]):
        comeco = inicio / AMOSTRAS_POR_SEGUNDO
        if ao_progredir:
            ao_progredir(comeco / duracao if duracao else 0.0, comeco)

        # vad_filter pula os trechos sem fala (o modelo dele vem dentro do pacote,
        # então funciona sem internet) e evita o Whisper "inventar" texto em música
        trechos, info = modelo.transcribe(
            audio[inicio:fim], language=pedida or detectada, task=tarefa,
            vad_filter=True, word_timestamps=False,
        )
        antes = len(segmentos)
        for trecho in trechos:  # o Whisper transcreve aos poucos, conforme pedimos
            if texto := trecho.text.strip():
                segmentos.append(
                    Segmento(comeco + trecho.start, comeco + trecho.end, texto)
                )
            if ao_progredir:
                feito = comeco + trecho.end
                ao_progredir(min(feito / duracao, 1.0) if duracao else 0.0, feito)

        # o idioma do primeiro bloco com fala vale para os seguintes (numa abertura só
        # com música, a "detecção" seria um chute, então ela espera a fala)
        if detectada is None and len(segmentos) > antes:
            detectada, certeza = info.language, info.language_probability

    if not segmentos:
        raise sem_fala()
    return segmentos, detectada, certeza


def sem_fala() -> ErroLegenda:
    return ErroLegenda(
        "não achei fala nesse vídeo; ele pode ser só música.",
        "Se ele tem fala, tente o modelo mais preciso.",
    )


def detectar_idioma(
    modelo, audio, ao_progredir: Callable[[float, float], None] | None = None
) -> tuple[str, float]:
    """O idioma da fala e a certeza, olhando os primeiros 30 s com fala.

    Vai bloco a bloco (o mesmo corte da transcrição), e para no primeiro que tem
    fala: num vídeo de horas, não precisa procurar fala nele inteiro.
    """
    import numpy
    from faster_whisper.vad import get_speech_timestamps

    trinta_segundos = 30 * AMOSTRAS_POR_SEGUNDO
    cortes = pontos_de_corte(audio)
    for inicio, fim in zip(cortes, cortes[1:]):
        if ao_progredir:
            # a barra fica no começo; a chamada serve para atender o cancelar
            ao_progredir(0.0, inicio / AMOSTRAS_POR_SEGUNDO)
        bloco = audio[inicio:fim]
        falas = get_speech_timestamps(bloco)
        if falas:
            so_fala = numpy.concatenate([bloco[f["start"]:f["end"]] for f in falas])
            lingua, certeza, _ = modelo.detect_language(audio=so_fala[:trinta_segundos])
            return lingua, certeza
    raise sem_fala()


def conferir_idioma(
    modelo,
    audio,
    idioma: str,
    ao_progredir: Callable[[float, float], None] | None = None,
) -> str:
    """Se a fala parece estar em outro idioma que o escolhido, a frase do aviso.

    Com o idioma errado, o Whisper "escreve no idioma escolhido" o que ouviu, e a
    legenda sai estranha (e uma tradução pedida nem acontece, porque o programa
    acha que a fala já está no idioma da legenda). Isso acontece quando a escolha
    ficou de outro vídeo. "" quando está tudo certo ou o idioma é detectado sozinho.
    """
    escolhida = LINGUAS.get(idioma, idioma)
    if escolhida is None:
        return ""
    try:
        lingua, certeza = detectar_idioma(modelo, audio, ao_progredir)
    except ErroLegenda:
        return ""  # sem fala: a transcrição é que vai avisar
    if lingua == escolhida or certeza < CERTEZA_PARA_AVISAR:
        return ""
    return (f"A fala parece ser em {nome_da_lingua(lingua)} ({certeza:.0%}), mas o "
            f"idioma escolhido foi {nome_da_lingua(escolhida)}; a legenda pode ter "
            f"saído estranha.")


def legendar_audio(
    modelo,
    audio,
    idioma: str = "auto",
    traducao: str = "",
    tradutor=None,
    ao_transcrever: Callable[[float, float], None] | None = None,
    ao_traduzir: Callable[[float], None] | None = None,
) -> tuple[list[Segmento], str, float, str]:
    """Transcreve e, se pedido, traduz.

    Devolve (segmentos, idioma da fala, certeza, idioma da legenda). O tradutor
    (de abrir_tradutor) só é preciso quando precisa_de_tradutor(traducao) diz que sim.

    Os caminhos, conforme o idioma da legenda:
      - igual ao da fala (ou sem tradução): só transcreve;
      - inglês: o Whisper transcreve já traduzindo;
      - outro: o Whisper leva para o inglês (se a fala já não for) e o tradutor
        passa do inglês para o idioma pedido.
    """
    alvo = TRADUCOES[traducao]
    falada, certeza = LINGUAS.get(idioma, idioma), None
    # para escolher o caminho, o idioma da fala precisa ser conhecido antes
    if alvo and falada is None:
        falada, certeza = detectar_idioma(modelo, audio, ao_transcrever)

    if not alvo or alvo == falada:
        segmentos, lingua, certeza_whisper = transcrever(
            modelo, audio, falada or "auto", ao_transcrever
        )
        return segmentos, lingua, certeza or certeza_whisper, lingua

    segmentos, _, certeza_whisper = transcrever(
        modelo, audio, falada, ao_transcrever, para_ingles=falada != "en"
    )
    if alvo != "en":
        segmentos = traduzir_segmentos(tradutor, segmentos, ao_traduzir)
    return segmentos, falada, certeza or certeza_whisper, alvo


def pontos_de_corte(audio) -> list[int]:
    """Onde dividir o áudio (em amostras), do começo ao fim: [0, ..., len(audio)]."""
    import numpy

    bloco = SEGUNDOS_POR_BLOCO * AMOSTRAS_POR_SEGUNDO
    folga = SEGUNDOS_PARA_ACHAR_PAUSA * AMOSTRAS_POR_SEGUNDO
    janela = AMOSTRAS_POR_SEGUNDO // 10  # mede o volume a cada 0,1 s
    cortes = [0]
    while len(audio) - cortes[-1] > bloco:
        busca_comeca = cortes[-1] + bloco - folga
        trecho = numpy.asarray(audio[busca_comeca:busca_comeca + folga])
        if (pausa := maior_pausa(trecho)) is None:
            # sem pausa clara (fala corrida, música): o momento de menor volume
            volume = (trecho.reshape(-1, janela) ** 2).mean(axis=1)
            pausa = int(volume.argmin()) * janela + janela // 2
        cortes.append(busca_comeca + pausa)
    cortes.append(len(audio))
    return cortes


def maior_pausa(trecho) -> int | None:
    """O meio da maior pausa entre falas do trecho (em amostras), ou None.

    Quem acha a fala é o mesmo detector que o Whisper usa (o silero, que vem no
    pacote). Pausas com menos de 0,2 s são só o espaço entre palavras.
    """
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except ImportError:
        return None
    falas = get_speech_timestamps(
        trecho, VadOptions(min_silence_duration_ms=100, speech_pad_ms=0)
    )
    if not falas:
        return None
    limites = [0] + [x for fala in falas for x in (fala["start"], fala["end"])]
    limites.append(len(trecho))
    # pares (fim de uma fala, começo da seguinte)
    pausas = list(zip(limites[::2], limites[1::2]))
    inicio, fim = max(pausas, key=lambda p: p[1] - p[0])
    if fim - inicio < AMOSTRAS_POR_SEGUNDO // 5:
        return None
    return (inicio + fim) // 2


# ──────────────────────────────────────────────────────────────────────────────────────
# Escrita da legenda
# ──────────────────────────────────────────────────────────────────────────────────────

def formatar_carimbo(segundos: float) -> str:
    """83.5 -> '00:01:23,500' (o .srt usa vírgula antes dos milissegundos)."""
    milissegundos = max(0, round(segundos * 1000))
    horas, resto = divmod(milissegundos, 3_600_000)
    minutos, resto = divmod(resto, 60_000)
    segundos_, milis = divmod(resto, 1000)
    return f"{horas:02d}:{minutos:02d}:{segundos_:02d},{milis:03d}"


def quebrar_linhas(texto: str) -> str:
    """Quebra frases longas em linhas de até LETRAS_POR_LINHA, sem cortar palavras.

    Divide em partes de tamanho parecido ("aaaa bbbb" e "cccc dddd", e não uma linha
    cheia e outra com uma palavra só), que é como as legendas profissionais fazem.
    """
    if len(texto) <= LETRAS_POR_LINHA:
        return texto
    quantas = -(-len(texto) // LETRAS_POR_LINHA)  # divisão arredondando para cima
    # começa da largura que divide igual e alarga até caber nesse número de linhas
    for largura in range(-(-len(texto) // quantas), LETRAS_POR_LINHA + 1):
        linhas = textwrap.wrap(texto, largura, break_long_words=False)
        if len(linhas) <= quantas:
            break
    return "\n".join(linhas)


def montar_srt(segmentos: list[Segmento]) -> str:
    blocos = [
        f"{numero}\n"
        f"{formatar_carimbo(s.inicio)} --> {formatar_carimbo(s.fim)}\n"
        f"{quebrar_linhas(s.texto)}\n"
        for numero, s in enumerate(segmentos, 1)
    ]
    return "\n".join(blocos)


def escrever_srt(segmentos: list[Segmento], destino: Path) -> None:
    """Grava num .part e só renomeia no fim (não sobra legenda pela metade)."""
    temporario = destino.with_name(destino.name + ".part")
    # utf-8-sig: com a marca no início, players antigos não estragam os acentos
    temporario.write_text(montar_srt(segmentos), encoding="utf-8-sig")
    temporario.replace(destino)


def destino_embutido(video: Path) -> Path:
    """'video.mkv' -> 'video (legendado).mkv' (o original não muda)."""
    if video.suffix.lower() not in EMBUTIVEIS:
        raise ErroLegenda(
            f"não dá para embutir legenda em {video.suffix or 'esse formato'}; "
            "só em MP4, MOV e MKV.",
            "A legenda foi salva como .srt, ao lado do vídeo.",
        )
    return video.with_name(f"{video.stem} (legendado){video.suffix}")


def embutir_no_video(
    ffmpeg: str, video: Path, srt: Path, destino: Path, lingua: str | None
) -> None:
    """Copia o vídeo com a legenda como faixa selecionável, sem recodificar."""
    codec = EMBUTIVEIS[video.suffix.lower()]
    temporario = destino.with_name(f"{destino.stem}.part{destino.suffix}")
    comando = [
        ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
        "-i", str(video), "-i", str(srt),
        "-map", "0", "-map", "1", "-c", "copy", "-c:s", codec,
        "-metadata:s:s:0", f"language={CODIGOS_ISO.get(lingua or '', 'und')}",
        str(temporario),
    ]
    try:
        resultado = subprocess.run(
            comando, capture_output=True, text=True,
            encoding="utf-8", errors="replace", **sem_janela(),
        )
    except BaseException:
        temporario.unlink(missing_ok=True)
        raise

    if resultado.returncode != 0:
        temporario.unlink(missing_ok=True)
        motivo = resultado.stderr.strip().splitlines()
        raise ErroLegenda(
            "não consegui embutir a legenda no vídeo"
            + (f": {motivo[-1]}" if motivo else "."),
            "A legenda foi salva como .srt, ao lado do vídeo.",
        )
    temporario.replace(destino)


# ──────────────────────────────────────────────────────────────────────────────────────
# Terminal
# ──────────────────────────────────────────────────────────────────────────────────────

def explicar(erro: ErroLegenda) -> str:
    """A mensagem com a dica junto, para o terminal."""
    return f"{erro} {erro.dica}".strip()


def preparar(abrir: Callable, pronto: bool, nome: str, tamanho_mb: int):
    """Abre o modelo ou o tradutor no terminal, mostrando o download na primeira
    vez. None se deu erro."""
    if not pronto:
        print(f"Na primeira vez, o {nome} precisa ser baixado "
              f"({tamanho(tamanho_mb * 1024 * 1024)}). Isso acontece uma vez só.")
    linha = LinhaDeProgresso()

    def mostrar(lidos: int, total: int) -> None:
        linha.mostrar(f"  Baixando o {nome}: {tamanho(lidos)} de {tamanho(total)}")

    try:
        aberto = abrir(mostrar)
    except ErroLegenda as erro:
        linha.fechar()
        print(f"Erro: {explicar(erro)}", file=sys.stderr)
        return None
    linha.fechar()
    return aberto


def legendar_um(
    ffmpeg: str, modelo, video: Path, destino: Path, idioma: str, embutir: bool,
    traducao: str = "", tradutor=None,
) -> bool:
    """Legenda um vídeo no terminal. False se deu erro."""
    linha = LinhaDeProgresso()
    try:
        linha.mostrar("  Lendo o áudio...")
        audio = ler_audio(ffmpeg, video)

        def mostrar(fracao: float, feito: float) -> None:
            minutos, segundos = divmod(int(feito), 60)
            relogio = f"{minutos:02d}:{segundos:02d}"
            linha.mostrar(f"  Transcrevendo: {fracao:6.1%}  ({relogio})")

        def mostrar_traducao(fracao: float) -> None:
            linha.mostrar(f"  Traduzindo: {fracao:6.1%}")

        linha.mostrar("  Transcrevendo:   0.0%")
        aviso = conferir_idioma(modelo, audio, idioma)
        segmentos, lingua, certeza, legenda = legendar_audio(
            modelo, audio, idioma, traducao, tradutor, mostrar, mostrar_traducao
        )
        linha.mostrar("  Pronto: 100.0%")
        linha.fechar()

        if idioma == "auto":
            print(f"  Idioma detectado: {nome_da_lingua(lingua)} ({certeza:.0%})")
        if legenda != lingua:
            print(f"  Legenda traduzida para o {nome_da_lingua(legenda)}")
        if aviso:
            print(f"  Atenção: {aviso} Para detectar sozinho, use -l auto.")
        escrever_srt(segmentos, destino)
        print(f"  Salvo em: {destino}")

        if embutir:
            alvo = nome_livre(destino_embutido(video))
            print("  Embutindo a legenda no vídeo...")
            embutir_no_video(ffmpeg, video, destino, alvo, legenda)
            print(f"  Salvo em: {alvo}")

    except ErroLegenda as erro:
        linha.fechar()
        texto = explicar(erro)
        print(f"  {texto[:1].upper()}{texto[1:]}", file=sys.stderr)
        return False
    except KeyboardInterrupt:
        linha.fechar()
        raise
    return True


# ──────────────────────────────────────────────────────────────────────────────────────
# Linha de comando
# ──────────────────────────────────────────────────────────────────────────────────────

def ler_argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Transcreve a fala de vídeos e salva a legenda num arquivo .srt.",
        epilog='Exemplo: python legendar.py "videos_baixados\\meu video.mp4"',
    )
    parser.add_argument(
        "entradas", nargs="*", metavar="VIDEO_OU_PASTA",
        help="arquivo(s) de vídeo ou pasta(s) com vídeos",
    )
    parser.add_argument(
        "-m", "--modelo", choices=list(MODELOS), default="small",
        help="small: rápido (baixa 464 MB); medium: mais preciso e lento "
             "(baixa 1,4 GB). Padrão: small",
    )
    parser.add_argument(
        "-l", "--idioma", choices=list(LINGUAS), default="auto",
        help="idioma da fala (padrão: auto, detecta sozinho)",
    )
    parser.add_argument(
        "-t", "--traduzir", choices=[c for c in TRADUCOES if c], default="",
        help="a legenda sai traduzida para esse idioma (pt e es baixam um tradutor "
             "na primeira vez; en não baixa nada)",
    )
    parser.add_argument(
        "--embutir", action="store_true",
        help="também cria uma cópia do vídeo com a legenda dentro (MP4, MOV, MKV)",
    )
    parser.add_argument(
        "--sobrescrever", action="store_true",
        help="refaz a legenda mesmo que o .srt já exista",
    )
    return parser.parse_args()


def main() -> int:
    configurar_console()
    args = ler_argumentos()

    ffmpeg = encontrar_ffmpeg()
    if not ffmpeg:
        # o ffmpeg lê o áudio dos vídeos, então é preciso mesmo sem --embutir
        print("Não encontrei o ffmpeg. Instale com:\n"
              "  python -m pip install -U imageio-ffmpeg", file=sys.stderr)
        return 1

    entradas = args.entradas or pedir_entradas()
    if not entradas:
        print("Nenhum vídeo informado. "
              'Exemplo: python legendar.py "meu video.mp4"')
        return 1

    videos, falhas = listar_videos(entradas)
    if not videos:
        return 1

    legendados = pulados = 0
    modelo = tradutor = None
    traduz = precisa_de_tradutor(args.traduzir, args.idioma)

    try:
        for numero, video in enumerate(videos, 1):
            print(f"\n[{numero}/{len(videos)}] {video.name}")
            destino = video.with_suffix(".srt")

            if destino.exists() and not args.sobrescrever:
                print(f"  Já existe: {destino}  (use --sobrescrever para refazer)")
                pulados += 1
                continue

            # só carrega o modelo quando aparece o primeiro vídeo a legendar
            if modelo is None:
                modelo = preparar(
                    lambda mostrar: abrir_modelo(args.modelo, mostrar),
                    modelo_pronto(args.modelo), "modelo de transcrição",
                    MODELOS[args.modelo].tamanho_mb,
                )
                if modelo is None:
                    return 1
            if traduz and tradutor is None:
                tradutor = preparar(
                    lambda mostrar: abrir_tradutor(args.traduzir, mostrar),
                    tradutor_pronto(args.traduzir), "tradutor",
                    TRADUTORES[args.traduzir].tamanho_mb,
                )
                if tradutor is None:
                    return 1

            if legendar_um(ffmpeg, modelo, video, destino, args.idioma, args.embutir,
                           args.traduzir, tradutor):
                legendados += 1
            else:
                falhas += 1

    except KeyboardInterrupt:
        print("\nLegendagem cancelada.")
        return 130

    if len(videos) > 1 or falhas:
        print(f"\nConcluído: {legendados} legendado(s), {pulados} pulado(s), "
              f"{falhas} com problema.")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
