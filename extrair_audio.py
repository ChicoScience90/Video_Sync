r"""
extrair_audio.py — extrai o áudio de vídeos e salva como MP3 (ou outro formato).

Como usar:
    python extrair_audio.py "video.mp4"                   um vídeo
    python extrair_audio.py "video1.mp4" "video2.webm"    vários de uma vez
    python extrair_audio.py videos_baixados               todos os vídeos de uma pasta
    python extrair_audio.py                               pergunta qual arquivo

Quando ele pergunta, dá para arrastar o vídeo para o terminal, ou só apertar Enter
para converter todos os vídeos de videos_baixados.

Opções:
    -f m4a             formato: mp3 (padrão), m4a, ogg, opus, flac, wav
    -b 320k            qualidade do áudio (padrão: 192k)
    -o "D:\Músicas"    salva em outra pasta
    --sobrescrever     refaz o áudio mesmo que ele já exista

Onde ficam os arquivos:
    Na pasta "audios_extraidos", ao lado deste arquivo, com o mesmo nome do vídeo.
    Se o áudio do vídeo já estiver no formato pedido (por exemplo, AAC -> m4a), ele é
    copiado sem reconverter: fica instantâneo e sem perda de qualidade. Título, autor
    e capa do vídeo vão junto (a capa só no mp3, m4a e flac; os vídeos baixados pelo
    baixar_video.py já vêm com capa).

Para baixar direto em MP3, sem guardar o vídeo: python baixar_video.py "URL" --mp3
Com janela: aba "Converter em áudio" do Baixador (python baixador.py).

Instalação (uma vez só):
    python -m pip install -U imageio-ffmpeg
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple


# ──────────────────────────────────────────────────────────────────────────────────────
# Configurações
# ──────────────────────────────────────────────────────────────────────────────────────

PASTA_DO_SCRIPT = Path(__file__).resolve().parent
PASTA_PADRAO    = PASTA_DO_SCRIPT / "audios_extraidos"
PASTA_VIDEOS    = PASTA_DO_SCRIPT / "videos_baixados"  # onde o baixar_video.py salva

EXTENSOES_VIDEO = {
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".wmv",
    ".m4v", ".mpg", ".mpeg", ".ts", ".3gp", ".ogv",
}

# formato: (encoder do ffmpeg, codec que dá para copiar sem reconverter, usa bitrate?)
FORMATOS = {
    "mp3":  ("libmp3lame", "mp3",       True),
    "m4a":  ("aac",        "aac",       True),
    "ogg":  ("libvorbis",  "vorbis",    True),
    "opus": ("libopus",    "opus",      True),
    "flac": ("flac",       "flac",      False),
    "wav":  ("pcm_s16le",  "pcm_s16le", False),
}

# os outros formatos não guardam imagem de capa
FORMATOS_COM_CAPA = {"mp3", "m4a", "flac"}


# ──────────────────────────────────────────────────────────────────────────────────────
# Funções de apoio
# ──────────────────────────────────────────────────────────────────────────────────────

class ErroConversao(Exception):
    """Erro com a mensagem já pronta para mostrar."""


def configurar_console() -> None:
    """Evita que acentos e emojis em nomes de arquivo derrubem o script."""
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(errors="replace", line_buffering=True)
        except (AttributeError, ValueError):
            pass


def encontrar_ffmpeg() -> str | None:
    """Usa o ffmpeg do sistema ou, se não houver, o do pacote imageio-ffmpeg."""
    if caminho := shutil.which("ffmpeg"):
        return caminho
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def sem_janela() -> dict:
    """Não deixa o ffmpeg abrir uma janela preta (no Baixador, que não tem terminal).

    No terminal não muda nada: o ffmpeg continua usando o mesmo terminal.
    """
    if os.name != "nt":
        return {}
    inicio = subprocess.STARTUPINFO()
    inicio.dwFlags |= subprocess.STARTF_USESHOWWINDOW  # janela nova, se houver, oculta
    return {"startupinfo": inicio}


class LinhaDeProgresso:
    """Uma linha do terminal reescrita no mesmo lugar (ex.: 'Convertendo:  42.0%')."""

    def __init__(self) -> None:
        self.largura = 0

    def mostrar(self, texto: str) -> None:
        print("\r" + texto.ljust(self.largura), end="", flush=True)
        self.largura = len(texto)

    def fechar(self) -> None:
        if self.largura:
            print(flush=True)
            self.largura = 0


# ──────────────────────────────────────────────────────────────────────────────────────
# Análise e conversão
# ──────────────────────────────────────────────────────────────────────────────────────

class Analise(NamedTuple):
    """O que o ffmpeg descobriu sobre o arquivo."""

    abriu: bool            # o ffmpeg conseguiu abrir o arquivo?
    codec: str | None      # codec da 1ª faixa de áudio (None = vídeo sem áudio)
    duracao: float | None  # em segundos
    capa: int | None       # número da faixa com a capa (imagem embutida), se houver
    link: str | None       # de onde o arquivo foi baixado (o baixar_video.py grava)
    codigo: str | None     # código do vídeo no site (também do baixar_video.py)


def analisar(ffmpeg: str, arquivo: Path) -> Analise:
    """Lê o cabeçalho do arquivo com o ffmpeg."""
    saida = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-i", str(arquivo)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        **sem_janela(),
    ).stderr

    codec   = re.search(r"Stream #\d+:\d+\S*: Audio: (\w+)", saida)
    capa    = re.search(r"Stream #0:(\d+)\S*: Video: .*\(attached pic\)", saida)
    duracao = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", saida)
    link    = re.search(r"^\s+(?:comment|purl)\s*: (https?://\S+)", saida, re.M | re.I)
    codigo  = re.search(r"^\s+keywords\s*: baixador-(\w+)", saida, re.M | re.I)

    segundos = None
    if duracao:
        horas, minutos, seg = duracao.groups()
        segundos = int(horas) * 3600 + int(minutos) * 60 + float(seg)

    return Analise(
        abriu="Input #0" in saida,
        codec=codec[1] if codec else None,
        duracao=segundos,
        capa=int(capa[1]) if capa else None,
        link=link[1] if link else None,
        codigo=codigo[1] if codigo else None,
    )


def montar_comando(
    ffmpeg: str, video: Path, destino: Path,
    formato: str, bitrate: str, analise: Analise,
) -> tuple[list[str], str]:
    """Monta o comando do ffmpeg e a frase que aparece na tela."""
    encoder, copiavel, usa_bitrate = FORMATOS[formato]
    comando = [
        ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", str(video),
        "-map", "0:a:0", "-map_metadata", "0",
    ]

    if analise.codec == copiavel:
        comando += ["-c:a", "copy"]
        acao = f"Copiando o áudio original ({analise.codec}, sem perda)"
    else:
        comando += ["-c:a", encoder] + (["-b:a", bitrate] if usa_bitrate else [])
        acao = f"Convertendo {analise.codec} para {formato.upper()}"

    if analise.capa is not None and formato in FORMATOS_COM_CAPA:
        # leva a capa do vídeo (os baixados pelo baixar_video.py têm) para o áudio
        comando += [
            "-map", f"0:{analise.capa}", "-c:v", "copy",
            "-disposition:v:0", "attached_pic",
        ]
        if formato == "mp3":
            comando += [
                "-metadata:s:v", "title=Album cover",
                "-metadata:s:v", "comment=Cover (front)",
            ]
        acao += " + capa"

    if formato == "mp3":
        # versão das tags (título, artista) que o Windows consegue ler
        comando += ["-id3v2_version", "3"]

    comando += ["-loglevel", "error", "-progress", "pipe:1", "-nostats", str(destino)]
    return comando, acao


def preparar_conversao(
    ffmpeg: str, video: Path, destino: Path, formato: str, bitrate: str
) -> tuple[list[str], str, Analise]:
    """Confere o vídeo e monta o comando. Erros: ErroConversao."""
    analise = analisar(ffmpeg, video)
    if not analise.abriu:
        raise ErroConversao(
            "não consegui abrir esse arquivo (não parece ser um vídeo)."
        )
    if not analise.codec:
        raise ErroConversao("esse vídeo não tem áudio.")

    comando, acao = montar_comando(ffmpeg, video, destino, formato, bitrate, analise)
    return comando, acao, analise


def rodar_ffmpeg(
    comando: list[str],
    destino: Path,
    duracao: float | None,
    ao_progredir: Callable[[float | None, float], None],
) -> None:
    """Roda o ffmpeg e chama ao_progredir(fração, segundos convertidos) no caminho.

    A fração vai de 0 a 1 (None quando não se sabe a duração). Se o ffmpeg der erro,
    ou se ao_progredir interromper (é assim que a janela cancela), o ffmpeg é parado e
    o arquivo pela metade é apagado. Erros do ffmpeg: ErroConversao.
    """
    erros = []
    processo = subprocess.Popen(
        comando, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", **sem_janela(),
    )

    try:
        for texto in processo.stdout:
            texto = texto.strip()
            chave, _, valor = texto.partition("=")

            if chave == "out_time_us" and valor.isdigit():
                feito = int(valor) / 1_000_000
                ao_progredir(min(feito / duracao, 1.0) if duracao else None, feito)

            # o que não é linha de progresso ("chave=valor") é mensagem de erro
            elif texto and not re.fullmatch(r"\w+=\S*", texto):
                erros.append(texto)

        processo.wait()

    except BaseException:
        processo.kill()
        processo.wait()
        destino.unlink(missing_ok=True)
        raise

    if processo.returncode != 0:
        destino.unlink(missing_ok=True)
        motivo = " / ".join(erros[-3:]) or f"código {processo.returncode}"
        raise ErroConversao(f"o ffmpeg não conseguiu converter: {motivo}")


def rodar_com_progresso(
    comando: list[str], acao: str, duracao: float | None, destino: Path
) -> bool:
    """Roda o ffmpeg mostrando a porcentagem no terminal. False se deu erro."""
    linha = LinhaDeProgresso()

    def mostrar(fracao: float | None, feito: float) -> None:
        if fracao is not None:
            linha.mostrar(f"  {acao}: {fracao:6.1%}")
        else:
            minutos, segundos = divmod(int(feito), 60)
            linha.mostrar(f"  {acao}: {minutos:02d}:{segundos:02d}")

    try:
        rodar_ffmpeg(comando, destino, duracao, mostrar)
    except ErroConversao as erro:
        linha.fechar()
        print(f"  Erro: {erro}", file=sys.stderr)
        return False
    except KeyboardInterrupt:
        linha.fechar()
        raise

    linha.mostrar(f"  {acao}: 100.0%")
    linha.fechar()
    print(f"  Salvo em: {destino}")
    return True


def converter(
    ffmpeg: str, video: Path, destino: Path, formato: str, bitrate: str
) -> bool:
    try:
        comando, acao, analise = preparar_conversao(
            ffmpeg, video, destino, formato, bitrate
        )
    except ErroConversao as erro:
        texto = str(erro)
        print(f"  {texto[:1].upper()}{texto[1:]}", file=sys.stderr)
        return False

    return rodar_com_progresso(comando, acao, analise.duracao, destino)


# ──────────────────────────────────────────────────────────────────────────────────────
# Escolha dos vídeos
# ──────────────────────────────────────────────────────────────────────────────────────

def separar_caminhos(texto: str) -> list[str]:
    """Interpreta o que foi digitado ou arrastado para o terminal (com ou sem aspas)."""
    texto = texto.strip()

    # o PowerShell às vezes cola o arquivo arrastado como "& 'C:\...'"
    if texto.startswith("& "):
        texto = texto[2:].strip()

    # um caminho só, mesmo que tenha espaços
    if Path(texto.strip("\"'")).exists():
        return [texto.strip("\"'")]

    try:
        return [parte.strip("\"'") for parte in shlex.split(texto, posix=False)]
    except ValueError:
        return [texto]


def pedir_entradas() -> list[str]:
    tem_pasta_padrao = PASTA_VIDEOS.is_dir()
    sufixo = f" [Enter = todos de {PASTA_VIDEOS.name}]" if tem_pasta_padrao else ""
    try:
        texto = input(
            f"Arraste o vídeo para cá ou digite o caminho (arquivo ou pasta){sufixo}: "
        )
    except EOFError:
        texto = ""

    # alguns terminais mandam um caractere invisível (BOM) no início
    texto = texto.replace("\ufeff", "")
    if not texto.strip():
        return [str(PASTA_VIDEOS)] if tem_pasta_padrao else []
    return separar_caminhos(texto)


def listar_videos(entradas: list[str]) -> tuple[list[Path], int]:
    """Transforma os arquivos e pastas informados na lista de vídeos a converter."""
    videos, nao_encontrados = [], 0

    for entrada in entradas:
        caminho = Path(entrada).expanduser()

        if caminho.is_dir():
            achados = sorted(
                p for p in caminho.iterdir()
                if p.is_file() and p.suffix.lower() in EXTENSOES_VIDEO
            )
            if not achados:
                print(f"Nenhum vídeo encontrado na pasta: {caminho}")
            videos += achados

        elif caminho.is_file():
            videos.append(caminho)

        else:
            print(f"Não encontrei: {caminho}", file=sys.stderr)
            nao_encontrados += 1

    return videos, nao_encontrados


# ──────────────────────────────────────────────────────────────────────────────────────
# Linha de comando
# ──────────────────────────────────────────────────────────────────────────────────────

def ler_argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extrai o áudio de vídeos e salva como MP3 ou outro formato.",
        epilog='Exemplo: python extrair_audio.py "videos_baixados\\meu video.mp4"',
    )
    parser.add_argument(
        "entradas", nargs="*", metavar="VIDEO_OU_PASTA",
        help="arquivo(s) de vídeo ou pasta(s) com vídeos",
    )
    parser.add_argument(
        "-f", "--formato", choices=list(FORMATOS), default="mp3",
        help="formato do áudio (padrão: mp3)",
    )
    parser.add_argument(
        "-b", "--bitrate", default="192k",
        help="qualidade para mp3, m4a, ogg e opus: 128k, 192k, 320k... (padrão: 192k)",
    )
    parser.add_argument(
        "-o", "--pasta", type=Path, default=PASTA_PADRAO,
        help="pasta onde salvar os áudios (padrão: %(default)s)",
    )
    parser.add_argument(
        "--sobrescrever", action="store_true",
        help="refaz o áudio mesmo que o arquivo já exista",
    )

    args = parser.parse_args()
    bitrate = args.bitrate.lower()
    if not re.fullmatch(r"\d+k?", bitrate):
        parser.error("bitrate inválido. Exemplos: 128k, 192k, 320k")
    args.bitrate = bitrate if bitrate.endswith("k") else bitrate + "k"
    return args


def main() -> int:
    configurar_console()
    args = ler_argumentos()

    ffmpeg = encontrar_ffmpeg()
    if not ffmpeg:
        print("Não encontrei o ffmpeg. Instale com:\n"
              "  python -m pip install -U imageio-ffmpeg", file=sys.stderr)
        return 1

    entradas = args.entradas or pedir_entradas()
    if not entradas:
        print("Nenhum vídeo informado. "
              'Exemplo: python extrair_audio.py "meu video.mp4"')
        return 1

    videos, falhas = listar_videos(entradas)
    if not videos:
        return 1

    args.pasta.mkdir(parents=True, exist_ok=True)
    convertidos = pulados = 0

    try:
        for numero, video in enumerate(videos, 1):
            print(f"\n[{numero}/{len(videos)}] {video.name}")
            destino = args.pasta / f"{video.stem}.{args.formato}"

            if destino.resolve() == video.resolve():
                print("  Esse arquivo já é o áudio pedido; nada a fazer.")
                pulados += 1
            elif destino.exists() and not args.sobrescrever:
                print(f"  Já existe: {destino}  (use --sobrescrever para refazer)")
                pulados += 1
            elif converter(ffmpeg, video, destino, args.formato, args.bitrate):
                convertidos += 1
            else:
                falhas += 1

    except KeyboardInterrupt:
        print("\nConversão cancelada.")
        return 130

    if len(videos) > 1 or falhas:
        print(f"\nConcluído: {convertidos} convertido(s), {pulados} pulado(s), "
              f"{falhas} com problema.")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
