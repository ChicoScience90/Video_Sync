r"""
baixar_gif.py — baixa GIFs e stickers do GIPHY (giphy.com) pelo link.

Como usar:
    python baixar_gif.py "URL"                   baixa o GIF
    python baixar_gif.py "URL1" "URL2"           vários GIFs de uma vez
    python baixar_gif.py                         pergunta a URL

Opções:
    -f mp4            salva em MP4: arquivo bem menor, bom para WhatsApp e editores
                      de vídeo (mas o sticker perde o fundo transparente)
    -o "D:\GIFs"      salva em outra pasta

Onde pegar o link:
    Abra o GIF no giphy.com e copie o endereço da barra do navegador (ou clique com o
    botão direito no GIF > "Copiar endereço da imagem"). Todos estes funcionam:

    https://giphy.com/gifs/gato-dancando-AbC123xyz        página do GIF
    https://giphy.com/stickers/gato-dancando-AbC123xyz    sticker (fundo transparente)
    https://giphy.com/embed/AbC123xyz                     GIF incorporado em outro site
    https://media.giphy.com/media/AbC123xyz/giphy.gif     link direto da imagem
    https://gph.is/...                                    link curto de compartilhamento

Onde ficam os arquivos:
    Na pasta "gifs_baixados", ao lado deste arquivo, na qualidade original, com o
    título e o código do GIF no nome, por exemplo "Gato Dancando [AbC123xyz].gif".

Não precisa instalar nada: usa só o Python.
"""

from __future__ import annotations

import argparse
import html
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path


# ──────────────────────────────────────────────────────────────────────────────────────
# Configurações
# ──────────────────────────────────────────────────────────────────────────────────────

PASTA_PADRAO = Path(__file__).resolve().parent / "gifs_baixados"
FORMATOS     = ["gif", "mp4"]
ID_DO_GIF    = re.compile(r"[A-Za-z0-9]{6,40}")

# caracteres que o Windows não aceita em nomes de arquivo
PROIBIDOS_NO_NOME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# identifica o pedido como um navegador comum (alguns servidores recusam o
# "Python-urllib" padrão)
NAVEGADOR = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)


# ──────────────────────────────────────────────────────────────────────────────────────
# Funções de apoio
# ──────────────────────────────────────────────────────────────────────────────────────

class ErroGiphy(Exception):
    """Erro com a mensagem já pronta para mostrar."""


def configurar_console() -> None:
    """Evita que emojis em títulos derrubem o script e mantém as mensagens em ordem."""
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(errors="replace", line_buffering=True)
        except (AttributeError, ValueError):
            pass


def tamanho(num_bytes: float | None) -> str:
    """1536 -> '1.5 KB'"""
    valor = float(num_bytes or 0)
    for unidade in ("B", "KB", "MB"):
        if valor < 1024:
            return f"{valor:.1f} {unidade}"
        valor /= 1024
    return f"{valor:.2f} GB"


class LinhaDeProgresso:
    """Uma linha do terminal reescrita no mesmo lugar (ex.: 'Baixando:  42.0%')."""

    def __init__(self) -> None:
        self.largura = 0

    def mostrar(self, texto: str) -> None:
        print("\r" + texto.ljust(self.largura), end="", flush=True)
        self.largura = len(texto)

    def fechar(self) -> None:
        if self.largura:
            print(flush=True)
            self.largura = 0


def abrir(url: str, aceita: str = "*/*"):
    """Faz o pedido ao servidor (os redirecionamentos são seguidos sozinhos)."""
    cabecalhos = {"User-Agent": NAVEGADOR, "Accept": aceita}
    pedido = urllib.request.Request(url, headers=cabecalhos)
    return urllib.request.urlopen(pedido, timeout=30)


# ──────────────────────────────────────────────────────────────────────────────────────
# Link e título
# ──────────────────────────────────────────────────────────────────────────────────────

def eh_do_giphy(host: str) -> bool:
    return host == "giphy.com" or host.endswith(".giphy.com")


def extrair_id(url: str) -> str | None:
    """Acha o código do GIF no link: .../gifs/gato-dancando-AbC123xyz -> 'AbC123xyz'."""
    partes = urllib.parse.urlsplit(url)
    host = partes.hostname or ""
    pedacos = [p for p in partes.path.split("/") if p]
    if not eh_do_giphy(host) or not pedacos:
        return None

    if host == "i.giphy.com" or host.startswith("media"):
        # media2.giphy.com/media/<id>/giphy.gif
        # media.giphy.com/media/v1.xxxx/<id>/giphy.gif
        # i.giphy.com/<id>.gif
        pedacos = [p for p in pedacos if p != "media" and not p.startswith("v1.")]
        candidato = pedacos[0].split(".")[0] if pedacos else ""

    elif pedacos[0] in ("gifs", "stickers", "clips", "embed") and len(pedacos) > 1:
        # o código é a última parte do nome: gato-dancando-AbC123xyz
        candidato = pedacos[1].split("-")[-1]

    else:
        return None

    return candidato if ID_DO_GIF.fullmatch(candidato) else None


def descobrir_id(url: str) -> str:
    # aceita "giphy.com/gifs/..." sem o https://
    if not re.match(r"https?://", url, re.IGNORECASE):
        url = "https://" + url

    if gif_id := extrair_id(url):
        return gif_id

    # link curto (gph.is): vê para onde ele leva
    host = urllib.parse.urlsplit(url).hostname or ""
    if host == "gph.is" or host.endswith(".gph.is"):
        with abrir(url, "text/html") as resposta:
            if gif_id := extrair_id(resposta.url):
                return gif_id

    if eh_do_giphy(host) or host.endswith("gph.is"):
        raise ErroGiphy(
            "esse link não leva a um GIF específico. "
            "Abra o GIF no site e copie o link dele."
        )
    raise ErroGiphy(
        "esse link não é do GIPHY. Copie o endereço de um GIF do giphy.com."
    )


def limpar_titulo(titulo: str) -> str:
    """'Happy Dance GIF by Disney - Find & Share on GIPHY' -> 'Happy Dance by Disney'"""
    titulo = html.unescape(titulo).strip()
    titulo = re.sub(r"\s*[-|]\s*(Find & Share on )?GIPHY$", "", titulo)
    titulo = re.sub(r"\s+for iOS & Android$", "", titulo)
    return re.sub(r"\s+(GIF|Sticker|Clip)(?=\s+by\s|$)", "", titulo)


def buscar_titulo(gif_id: str) -> str:
    """Pergunta o título ao GIPHY (pelo oEmbed, o mesmo das prévias de link)."""
    pagina = urllib.parse.quote(f"https://giphy.com/gifs/{gif_id}", safe="")
    endereco = f"https://giphy.com/services/oembed?url={pagina}"
    try:
        with abrir(endereco, "application/json") as resposta:
            return limpar_titulo(json.load(resposta).get("title") or "")
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        # sem título o GIF baixa igual; o nome do arquivo fica só com o código
        return ""


# ──────────────────────────────────────────────────────────────────────────────────────
# Download
# ──────────────────────────────────────────────────────────────────────────────────────

def nome_do_arquivo(titulo: str, gif_id: str, formato: str) -> str:
    titulo = re.sub(r"\s+", " ", PROIBIDOS_NO_NOME.sub("", titulo))
    # o Windows não aceita nome terminando em ponto ou espaço
    titulo = titulo.strip(" .")[:100].rstrip(" .")
    return f"{titulo} [{gif_id}].{formato}" if titulo else f"{gif_id}.{formato}"


def ja_baixado(pasta: Path, gif_id: str, formato: str) -> Path | None:
    """Procura um arquivo deste GIF na pasta (o código no nome identifica o GIF)."""
    for arquivo in pasta.glob(f"*.{formato}"):
        nome = arquivo.name
        if nome == f"{gif_id}.{formato}" or nome.endswith(f"[{gif_id}].{formato}"):
            return arquivo
    return None


def parece_valido(cabeca: bytes, formato: str) -> bool:
    """Confere o começo do arquivo: todo GIF começa com 'GIF8' e todo MP4 tem 'ftyp'."""
    if formato == "gif":
        return cabeca.startswith(b"GIF8")
    return cabeca[4:8] == b"ftyp"


def baixar_arquivo(
    url: str,
    destino: Path,
    formato: str,
    ao_progredir: Callable[[int, int], None] | None = None,
) -> None:
    """Baixa num arquivo .part e só renomeia no fim (não sobra GIF pela metade).

    Sem "ao_progredir", o andamento aparece no terminal. Com ela (o aplicativo com
    janela usa), ela é chamada com (bytes baixados, total) a cada pedaço; o total é 0
    quando o servidor não informa o tamanho.
    """
    temporario = destino.with_name(destino.name + ".part")
    linha = LinhaDeProgresso()

    try:
        with abrir(url) as resposta, temporario.open("wb") as arquivo:
            total = int(resposta.headers.get("Content-Length") or 0)
            baixado, ultimo_desenho = 0, 0.0

            while bloco := resposta.read(64 * 1024):
                arquivo.write(bloco)
                baixado += len(bloco)

                if ao_progredir:
                    ao_progredir(baixado, total)
                    continue

                # não precisa redesenhar a cada pedacinho
                if time.monotonic() - ultimo_desenho < 0.2:
                    continue
                ultimo_desenho = time.monotonic()
                if total:
                    fracao = min(baixado / total, 1)
                    linha.mostrar(f"  Baixando: {fracao:6.1%} de {tamanho(total)}")
                else:
                    linha.mostrar(f"  Baixando: {tamanho(baixado)}")

        with temporario.open("rb") as arquivo:
            if not parece_valido(arquivo.read(8), formato):
                raise ErroGiphy(
                    "o GIPHY mandou outra coisa em vez do arquivo. "
                    "Tente de novo daqui a pouco."
                )

        if not ao_progredir:
            linha.mostrar(f"  Baixando: 100.0% de {tamanho(baixado)}")
            linha.fechar()
        temporario.replace(destino)

    except BaseException:
        linha.fechar()
        temporario.unlink(missing_ok=True)
        raise


def baixar_um(url: str, pasta: Path, formato: str) -> None:
    gif_id = descobrir_id(url)
    if existente := ja_baixado(pasta, gif_id, formato):
        print(f"  Esse GIF já tinha sido baixado: {existente}")
        return

    titulo = buscar_titulo(gif_id)
    print(f"  Título: {titulo or '(sem título)'}")

    destino = pasta / nome_do_arquivo(titulo, gif_id, formato)
    endereco = f"https://media.giphy.com/media/{gif_id}/giphy.{formato}"
    baixar_arquivo(endereco, destino, formato)
    print(f"  Salvo em: {destino}")


def explicar(erro: Exception) -> str:
    """Transforma o erro numa mensagem dizendo o que fazer."""
    sem_conexao = (
        urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException,
    )

    if isinstance(erro, ErroGiphy):
        return str(erro)

    if isinstance(erro, urllib.error.HTTPError):
        if erro.code == 404:
            return ("GIF não encontrado. Ele pode ter sido apagado, "
                    "ou o link foi copiado pela metade.")
        if erro.code in (403, 429):
            return ("o GIPHY recusou o pedido (talvez por muitos downloads seguidos). "
                    "Espere alguns minutos e tente de novo.")
        return f"o GIPHY respondeu com erro {erro.code}. Tente de novo daqui a pouco."

    if isinstance(erro, sem_conexao):
        return "não consegui falar com o GIPHY. Confira a sua conexão com a internet."

    return f"não consegui salvar o arquivo ({erro})."


# ──────────────────────────────────────────────────────────────────────────────────────
# Linha de comando
# ──────────────────────────────────────────────────────────────────────────────────────

def pedir_urls() -> list[str]:
    try:
        texto = input(
            "Cole o link do GIF (ou vários, separados por espaço) e aperte Enter: "
        )
    except EOFError:
        return []

    # alguns terminais mandam um caractere invisível (BOM) no início
    texto = texto.replace("\ufeff", "")
    return [parte.strip("\"'") for parte in texto.split()]


def ler_argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Baixa GIFs e stickers do GIPHY (giphy.com) pelo link.",
        epilog='Exemplo: python baixar_gif.py "https://giphy.com/gifs/..."',
    )
    parser.add_argument(
        "urls", nargs="*", metavar="URL",
        help="link do GIF, entre aspas (pode passar vários)",
    )
    parser.add_argument(
        "-f", "--formato", choices=FORMATOS, default="gif",
        help="gif (padrão) ou mp4 (bem menor, mas sem fundo transparente)",
    )
    parser.add_argument(
        "-o", "--pasta", type=Path, default=PASTA_PADRAO,
        help="pasta onde salvar (padrão: %(default)s)",
    )
    return parser.parse_args()


def main() -> int:
    configurar_console()
    args = ler_argumentos()

    urls = args.urls or pedir_urls()
    if not urls:
        print("Nenhuma URL informada. "
              'Exemplo: python baixar_gif.py "https://giphy.com/gifs/..."')
        return 1

    args.pasta.mkdir(parents=True, exist_ok=True)
    falhas = 0

    try:
        for numero, url in enumerate(urls, 1):
            print(f"\n[{numero}/{len(urls)}] {url}")
            try:
                baixar_um(url, args.pasta, args.formato)
            except (ErroGiphy, OSError, http.client.HTTPException) as erro:
                falhas += 1
                print(f"  Erro: {explicar(erro)}", file=sys.stderr)

    except KeyboardInterrupt:
        print("\nDownload cancelado.")
        return 130

    if len(urls) > 1 or falhas:
        certos = len(urls) - falhas
        print(f"\nConcluído: {certos} de {len(urls)} GIF(s) baixado(s) com sucesso.")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
