r"""
baixar_video.py — baixa vídeos da internet pela URL.

Funciona com YouTube, X (Twitter), Instagram, TikTok, Facebook, Reddit, Vimeo e mais
de 1000 outros sites (usa o yt-dlp por baixo dos panos).

Como usar:
    python baixar_video.py "URL"                 baixa o vídeo
    python baixar_video.py "URL1" "URL2"         vários vídeos de uma vez
    python baixar_video.py                       pergunta a URL
    python baixar_video.py --atualizar           atualiza o yt-dlp (se der erro)

Opções (dá para combinar, ex.: --mp3 -t 0:30-1:10):
    -q 720                         resolução máxima (480, 720, 1080, 2160...)
    --mp3                          baixa só o áudio, em MP3
    -t 1:20-1:45                   baixa só um trecho ("-t 1:20-" vai até o fim)
    --playlist                     link de vídeo em playlist: baixa a playlist toda
    -o "D:\Vídeos"                 salva em outra pasta
    --cookies-navegador firefox    usa o seu login do navegador (vídeos que pedem conta)
    --cookies cookies.txt          usa um arquivo de cookies exportado do navegador

Coloque sempre a URL entre aspas: muitas URLs têm "&", que quebra o comando no
PowerShell e no CMD.

Onde ficam os arquivos:
    Na pasta "videos_baixados", ao lado deste arquivo, em MP4 (vídeo H.264 + áudio
    AAC), que abre em qualquer player, celular ou editor. Sem -q vem a melhor
    qualidade nesse formato (no YouTube, até 1080p); para 4K use -q 2160.
    A miniatura do vídeo vira a capa do arquivo, e título, autor e data vão junto.
    Playlists ganham uma subpasta com o nome delas, com os vídeos numerados.
    Se a pasta já tiver outro vídeo com o mesmo título (no Instagram é comum), o novo
    ganha um número: "Video by fulano (2).mp4".

Instalação (uma vez só):
    python -m pip install -U "yt-dlp[default,deno]" imageio-ffmpeg
"""

from __future__ import annotations

import argparse
import itertools
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import zlib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import extrair_audio


# ──────────────────────────────────────────────────────────────────────────────────────
# Configurações
# ──────────────────────────────────────────────────────────────────────────────────────

PASTA_PADRAO     = Path(__file__).resolve().parent / "videos_baixados"
PACOTES          = ["yt-dlp[default,deno]", "imageio-ffmpeg"]
COMANDO_INSTALAR = 'python -m pip install -U "yt-dlp[default,deno]" imageio-ffmpeg'
CORES_ANSI       = re.compile(r"\x1b\[[0-9;]*m")
QUALIDADE_MP3    = "192"  # kbps, o mesmo padrão do extrair_audio.py

NAVEGADORES = [
    "brave", "chrome", "chromium", "edge", "firefox",
    "opera", "safari", "vivaldi", "whale",
]

# Serviços de streaming protegidos contra cópia (DRM), recusados antes de baixar. O
# yt-dlp já recusa vários (Disney+, Paramount+, Spotify...); aqui ficam os que ele
# deixa passar. Num link da Netflix, por exemplo, ele baixa o trailer que aparece na
# página e termina como se tivesse dado certo.
SITES_COM_DRM = (
    "netflix.com", "hbomax.com", "max.com", "primevideo.com", "music.apple.com",
)
ERRO_DRM = "site protegido por DRM."

# Nome do arquivo = título do vídeo. Vídeos de playlist vão para uma pasta com o nome
# dela e ganham o número na frente ("003 - "). Um vídeo avulso fica na pasta "." (ou
# seja, direto na pasta de destino). O fim do nome é escolhido na hora de baixar, para
# não confundir vídeos com o mesmo título (veja a classe NomeDoArquivo).
PASTA_DA_PLAYLIST  = "%(playlist_title,playlist_id|.)s/"
NUMERO_NA_PLAYLIST = "%(playlist_index&{:03d} - |)s"
TITULO             = "%(title,id).150B"
FIM_DO_NOME        = "%(fim_do_nome|)s"

# Mensagem de cada etapa depois do download (a chave é o nome do pós-processador).
ETAPAS = {
    "Merger": "Juntando vídeo e áudio...",
    "Audio":  "Convertendo para MP3...",
    "Corte":  "Cortando o trecho...",
    "Capa":   "Colocando a capa...",
}

AVISO_RECODIFICAR = " (o vídeo é recortado e recodificado, então demora um pouco mais)"


# ──────────────────────────────────────────────────────────────────────────────────────
# Funções de apoio
# ──────────────────────────────────────────────────────────────────────────────────────

def configurar_console() -> None:
    """Evita que emojis em títulos derrubem o script e mantém as mensagens em ordem."""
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


def registrar_ffmpeg(ffmpeg: str) -> None:
    """Avisa o yt-dlp de onde está o ffmpeg também para os cortes de trecho (-t).

    Nos cortes o yt-dlp ignora a opção "ffmpeg_location" e só procura "ffmpeg" no PATH.
    Registrar aqui é o mesmo que o próprio comando yt-dlp faz com --ffmpeg-location.
    """
    try:
        from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

        FFmpegPostProcessor._ffmpeg_location.set(ffmpeg)
    except (ImportError, AttributeError):
        pass


def tamanho(num_bytes: float | None) -> str:
    """1536 -> '1.5 KB'"""
    valor = float(num_bytes or 0)
    for unidade in ("B", "KB", "MB"):
        if valor < 1024:
            return f"{valor:.1f} {unidade}"
        valor /= 1024
    return f"{valor:.2f} GB"


def limpar(mensagem: str) -> str:
    """Tira as cores de terminal e o prefixo 'ERROR:'/'WARNING:' das mensagens."""
    mensagem = CORES_ANSI.sub("", str(mensagem)).strip()
    return re.sub(r"^(ERROR|WARNING):\s*", "", mensagem)


def host_do_link(url: str) -> str:
    """'https://www.youtube.com/watch?v=...' -> 'youtube.com'"""
    if "://" not in url:
        url = "https://" + url
    host = urllib.parse.urlsplit(url).hostname or ""
    return re.sub(r"^(www|m)\.", "", host)


def tem_drm(url: str) -> bool:
    """O link é de um dos SITES_COM_DRM? (play.hbomax.com conta como hbomax.com)"""
    host = host_do_link(url)
    return any(host == site or host.endswith("." + site) for site in SITES_COM_DRM)


def tipo_do_erro(erro: str) -> str:
    """Classifica a mensagem de erro (que vem em inglês) para escolher a dica.

    Devolve "trecho", "login", "link", "drm", "indisponivel" ou "outro".
    """
    texto = erro.lower()
    pediu_login = (
        "not a bot", "sign in", "log in", "login", "cookies", "authentication",
    )
    indisponivel = (
        "private video", "video unavailable", "video is unavailable",
        "has been removed", "not available in your",
    )

    if "o trecho começa" in texto:
        return "trecho"
    if any(palavra in texto for palavra in pediu_login):
        return "login"
    if "unsupported url" in texto or "not a valid url" in texto:
        return "link"
    if re.search(r"\bdrm\b", texto):
        return "drm"
    if any(palavra in texto for palavra in indisponivel):
        return "indisponivel"
    return "outro"


# O que fazer em cada tipo de erro (o aplicativo com janela tem as dicas dele).
DICAS = {
    "trecho": "confira o início do trecho que você passou em -t.",
    "login": (
        "o site pediu login ou verificação (no YouTube isso acontece quando a "
        "sua rede fez muitos acessos). Espere um pouco e tente de novo, ou use o "
        "seu login: --cookies-navegador firefox (com o navegador fechado) ou "
        "--cookies cookies.txt"
    ),
    "link": (
        "confira se você copiou o endereço completo do vídeo "
        "(começando com https://)."
    ),
    "drm": (
        "esse site protege o conteúdo contra cópia (DRM), então não dá para baixar, "
        "nem com o seu login. Para ver sem internet, use o aplicativo oficial."
    ),
    "indisponivel": (
        "o vídeo pode ser privado, ter sido apagado "
        "ou estar bloqueado na sua região."
    ),
    "outro": (
        "se o erro continuar, atualize o yt-dlp com: "
        "python baixar_video.py --atualizar"
    ),
}


def dica_para(erro: str) -> str:
    """Sugere o que fazer a partir da mensagem de erro."""
    return DICAS[tipo_do_erro(erro)]


# ──────────────────────────────────────────────────────────────────────────────────────
# Tempos e trechos (-t)
# ──────────────────────────────────────────────────────────────────────────────────────

def ler_tempo(texto: str) -> float:
    """'1:20' -> 80.0    '1:02:03' -> 3723.0    '90' -> 90.0    '1:20.5' -> 80.5"""
    partes = texto.split(":")
    numeros_validos = all(re.fullmatch(r"\d+([.,]\d+)?", parte) for parte in partes)
    if len(partes) > 3 or not numeros_validos:
        raise argparse.ArgumentTypeError(
            f'tempo inválido: "{texto}". Use segundos (90), minutos:segundos (1:30) '
            "ou horas:minutos:segundos (1:02:03)"
        )

    segundos = 0.0
    for parte in partes:
        segundos = segundos * 60 + float(parte.replace(",", "."))
    return segundos


def ler_trecho(texto: str) -> tuple[float, float | None]:
    """'1:20-1:45' -> (80.0, 105.0)    '1:20-' -> (80.0, None), ou seja, até o fim."""
    inicio, separador, fim = texto.replace(" ", "").partition("-")
    if not separador:
        raise argparse.ArgumentTypeError(
            "use INÍCIO-FIM, por exemplo: -t 1:20-1:45 (ou -t 1:20- para ir até o fim)"
        )

    comeco = ler_tempo(inicio) if inicio else 0.0
    final  = ler_tempo(fim) if fim else None
    if final is not None and final <= comeco:
        raise argparse.ArgumentTypeError("o fim do trecho precisa vir depois do início")
    return comeco, final


def formatar_tempo(segundos: float, para_arquivo: bool = False) -> str:
    """80 -> '1:20'. Para nome de arquivo, que não aceita ':', 80 -> '1m20s'."""
    horas, resto = divmod(segundos, 3600)
    minutos, seg = divmod(resto, 60)
    seg_txt = f"{seg:02.0f}" if seg == int(seg) else f"{seg:04.1f}"

    if para_arquivo:
        if horas:
            return f"{horas:.0f}h{minutos:02.0f}m{seg_txt}s"
        return f"{minutos:.0f}m{seg_txt}s" if minutos else f"{seg:g}s"

    if horas:
        return f"{horas:.0f}:{minutos:02.0f}:{seg_txt}"
    return f"{minutos:.0f}:{seg_txt}"


def descrever_trecho(trecho: tuple[float, float | None]) -> str:
    """(80, None) -> 'de 1:20 até o fim'"""
    inicio, fim = trecho
    ate = "o fim" if fim is None else formatar_tempo(fim)
    return f"de {formatar_tempo(inicio)} até {ate}"


def sufixo_do_trecho(trecho: tuple[float, float | None] | None) -> str:
    """(80, 105) -> ' (trecho 1m20s-1m45s)', que vai no nome do arquivo."""
    if not trecho:
        return ""
    inicio, fim = trecho
    fim_txt = "fim" if fim is None else formatar_tempo(fim, para_arquivo=True)
    return f" (trecho {formatar_tempo(inicio, para_arquivo=True)}-{fim_txt})"


def conferir_trecho(trecho: tuple[float, float | None]):
    """Cria a função que recusa o vídeo, antes de baixar, se o trecho passa do fim."""
    inicio, _ = trecho

    def conferir(info: dict) -> None:
        duracao = info.get("duration")
        if duracao and inicio >= duracao:
            raise ValueError(
                f"o trecho começa em {formatar_tempo(inicio)}, "
                f"mas o vídeo só tem {formatar_tempo(duracao)}."
            )

    return conferir


# ──────────────────────────────────────────────────────────────────────────────────────
# Nome do arquivo (vídeos diferentes podem ter o mesmo título)
# ──────────────────────────────────────────────────────────────────────────────────────

def numeros() -> Iterator[str]:
    """'', ' (2)', ' (3)'... (o fim do nome dos arquivos com o mesmo título)"""
    yield ""
    for numero in itertools.count(2):
        yield f" ({numero})"


def codigo_do_video(info: dict, formato: str | None = None) -> str:
    """Um código curto, como '1a2b3c4d', que é sempre o mesmo para o mesmo vídeo."""
    partes = [info.get("extractor_key"), info.get("id"), formato]
    if info.get("extractor_key") == "Generic":
        # site que o yt-dlp não conhece: o id pode ser só "video", e o link entra junto
        partes.append(info.get("webpage_url"))
    return f"{zlib.crc32(repr(partes).encode()):08x}"


def duracao_confere(
    info: dict, trecho: tuple[float, float | None] | None, duracao: float | None
) -> bool:
    """O arquivo tem a duração do vídeo (ou do trecho) pedido? Sem saber, False."""
    esperada = info.get("duration")  # o Instagram, por exemplo, não informa
    if not esperada or not duracao:
        return False
    if trecho:
        inicio, fim = trecho
        esperada = min(fim or esperada, esperada) - inicio
    # os sites arredondam a duração
    return abs(duracao - esperada) <= max(2, esperada * 0.02)


def renomear(origem: Path, destino: Path) -> bool:
    """Tenta por alguns segundos: o antivírus pode estar olhando o arquivo novo."""
    for _ in range(20):
        try:
            origem.rename(destino)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            time.sleep(0.25)
    return False


class NomeDoArquivo:
    """Escolhe o nome de cada arquivo sem confundir vídeos com o mesmo título.

    Isso é comum: no Instagram, todos os vídeos de uma conta se chamam "Video by" e o
    nome dela. Por isso:

    - Enquanto é baixado, o arquivo tem um nome provisório, com um código do vídeo:
      "Título [1a2b3c4d].mp4". Assim, um download que parou no meio só é continuado
      pelo mesmo vídeo, e nunca por outro com o mesmo título.
    - Pronto, ele fica só com o título. Se esse nome já for de outro vídeo, ganha um
      número: "Título (2).mp4". Para saber de que vídeo é cada arquivo da pasta, o
      código também vai gravado dentro dele, junto do título e do autor.

    O que foi decidido vai nos campos "ja_na_pasta", "fim_do_nome" e "numero" do info.
    """

    def __init__(
        self, ydl, trecho: tuple[float, float | None] | None, ffmpeg: str | None
    ) -> None:
        self.ydl    = ydl
        self.trecho = trecho
        self.ffmpeg = ffmpeg

    def escolher(self, info: dict) -> None:
        """Antes de baixar: vê se o vídeo já está na pasta e escolhe o nome dele."""
        # o yt-dlp grava no arquivo tudo o que estiver em campos "meta_..."
        info["meta_keywords"] = f"baixador-{codigo_do_video(info)}"

        info["fim_do_nome"] = ""
        arquivo  = Path(self.ydl.prepare_filename(info))
        na_pasta = self.com_o_mesmo_titulo(arquivo, info)

        # O yt-dlp aproveita o primeiro destes que encontrar. No MP3, o segundo é o
        # arquivo de onde sai o som, que pode ser o vídeo do mesmo link.
        extensao_final = self.ydl.params.get("final_ext")
        aproveitaveis  = [f".{extensao_final}"] if extensao_final else []
        aproveitaveis.append(arquivo.suffix)

        for numero, arquivos in na_pasta.items():
            achado = next((ext for ext in aproveitaveis if ext in arquivos), None)
            if achado and arquivos[achado]:
                info["ja_na_pasta"] = True
                info["fim_do_nome"] = info["numero"] = numero
                return

        # o primeiro número que não é de outro vídeo; um mesmo vídeo, baixado em vídeo
        # e em MP3, fica com o mesmo número nos dois
        info["ja_na_pasta"] = False
        info["numero"] = next(
            numero for numero in numeros() if all(na_pasta.get(numero, {}).values())
        )

        # o Windows só aceita caminhos de até 260 letras: se o nome já é comprido, o
        # código poderia não caber, e o arquivo é baixado direto com o nome definitivo
        if len(str(arquivo.absolute())) > 200:
            info["fim_do_nome"] = info["numero"]
            return

        # imagem e som num arquivo só: um pedaço de 480p não serve para o de 1080p
        # (quando vêm separados, o yt-dlp já põe a qualidade no nome)
        formato = None if info.get("requested_formats") else info.get("format_id")
        info["fim_do_nome"] = f" [{codigo_do_video(info, formato)}]"

    def com_o_mesmo_titulo(
        self, arquivo: Path, info: dict
    ) -> dict[str, dict[str, bool]]:
        """Procura na pasta os arquivos com esse nome, com e sem número.

        Devolve, para cada número e extensão, se o arquivo é mesmo deste vídeo:
        {"": {".mp4": False}, " (2)": {".mp4": True, ".mp3": True}}
        """
        nome = re.compile(re.escape(arquivo.stem) + r"( \(\d+\))?(\.\w+)", re.I)
        extensoes = {".mp4", ".mp3", arquivo.suffix}
        try:
            existentes = list(arquivo.parent.iterdir())
        except OSError:  # a pasta ainda não existe
            return {}

        achados = {}
        for existente in existentes:
            partes = nome.fullmatch(existente.name)
            if partes and partes[2].lower() in extensoes:
                achados[existente] = (partes[1] or "", partes[2].lower())

        # vários de uma vez: a conta favorita da pessoa pode ter centenas de vídeos
        with ThreadPoolExecutor(max_workers=8) as grupo:
            respostas = grupo.map(lambda achado: self.eh_deste_video(achado, info),
                                  achados)
            na_pasta: dict[str, dict[str, bool]] = {}
            for (numero, extensao), resposta in zip(achados.values(), respostas):
                na_pasta.setdefault(numero, {})[extensao] = resposta
        return na_pasta

    def eh_deste_video(self, arquivo: Path, info: dict) -> bool:
        if not self.ffmpeg:
            return True  # sem o ffmpeg não dá para ler o arquivo: vale o título
        analise = extrair_audio.analisar(self.ffmpeg, arquivo)
        if analise.codigo:
            return analise.codigo == codigo_do_video(info)

        # Até a versão 1.3.0 só o link era gravado, e às vezes no arquivo errado: um
        # segundo vídeo com o mesmo título não era baixado, mas o link dele ia parar no
        # arquivo do primeiro. Por isso a duração também precisa conferir; na dúvida, é
        # melhor baixar de novo do que dizer que já estava baixado.
        mesmo_link = analise.link == info.get("webpage_url")
        return mesmo_link and duracao_confere(info, self.trecho, analise.duracao)

    def concluir(self, info: dict) -> None:
        """Depois da última etapa: troca o nome provisório pelo definitivo."""
        if info["fim_do_nome"] == info["numero"]:  # já está com o nome certo
            return

        # o download pode ter demorado, então confere de novo se o nome está livre
        provisorio = Path(info["filepath"])
        titulo = provisorio.stem.removesuffix(info["fim_do_nome"])
        opcoes = (
            provisorio.with_name(titulo + numero + provisorio.suffix)
            for numero in itertools.chain([info["numero"]], numeros())
        )
        definitivo = next(opcao for opcao in opcoes if not opcao.exists())
        if renomear(provisorio, definitivo):
            info["filepath"] = str(definitivo)


# ──────────────────────────────────────────────────────────────────────────────────────
# Pós-processadores (etapas que o yt-dlp roda antes e depois de cada download)
# ──────────────────────────────────────────────────────────────────────────────────────

def criar_pp_que_chama(funcao):
    """Cria um pós-processador que só chama funcao(info).

    Serve para rodar código nosso num momento certo do download, por exemplo mostrar o
    título logo antes de começar.
    """
    from yt_dlp.postprocessor.common import PostProcessor

    class ChamarPP(PostProcessor):
        def run(self, info):
            funcao(info)
            return [], info

    return ChamarPP


def criar_audio_pp(tela: Tela):
    """Cria o pós-processador que converte para MP3 sem apagar um vídeo da pessoa.

    Depois de converter, o yt-dlp apaga o arquivo de onde tirou o som. Só que, em
    sites que entregam imagem e som juntos, esse arquivo pode ser o vídeo do mesmo
    link, baixado antes: ele já está na pasta e é aproveitado.
    """
    from yt_dlp.postprocessor.ffmpeg import FFmpegExtractAudioPP

    class AudioPP(FFmpegExtractAudioPP):
        def run(self, info):
            sobras, info = super().run(info)
            # só é sobra o que foi baixado agora; o que já estava na pasta fica
            if sobras and info["ja_na_pasta"]:
                sobras = []
                tela.ja_existia = False  # o vídeo já existia, mas o MP3 é novo
            return sobras, info

    return AudioPP


def criar_corte_mp3_pp(trecho: tuple[float, float | None]):
    """Cria o pós-processador que corta o MP3 já pronto.

    No MP3 o áudio é baixado inteiro (é pequeno) e cortado depois: cortar durante o
    download falha em alguns formatos de áudio do YouTube, e cortar o MP3 é exato e não
    perde qualidade.
    """
    from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor
    from yt_dlp.utils import prepend_extension

    inicio, fim = trecho
    entrada = ["-ss", str(inicio)] + ([] if fim is None else ["-t", str(fim - inicio)])
    saida   = ["-map", "0", "-c", "copy", "-map_chapters", "-1", "-id3v2_version", "3"]

    class CortePP(FFmpegPostProcessor):
        def run(self, info):
            if info["ja_na_pasta"]:  # então já foi cortado antes
                return [], info

            arquivo = info["filepath"]
            temporario = prepend_extension(arquivo, "temp")
            self.real_run_ffmpeg([(arquivo, entrada)], [(temporario, saida)])
            os.replace(temporario, arquivo)
            return [], info

    return CortePP


def criar_capa_pp(yt_dlp):
    """Cria o pós-processador que põe a miniatura do vídeo como capa do MP4 ou do MP3.

    É o EmbedThumbnail do próprio yt-dlp, só que, se o arquivo não aceitar capa (alguns
    formatos não aceitam), ele só avisa, em vez de dizer que o download deu erro.
    """
    from yt_dlp.postprocessor import EmbedThumbnailPP
    from yt_dlp.utils import PostProcessingError

    class CapaPP(EmbedThumbnailPP):
        def run(self, info):
            try:
                return super().run(info)
            except PostProcessingError as erro:
                self.report_warning(
                    f"não deu para colocar a capa ({erro}); "
                    "o arquivo foi salvo sem ela."
                )
                # devolve as miniaturas que sobraram, para o yt-dlp apagar
                miniaturas = info.get("thumbnails") or []
                return [m["filepath"] for m in miniaturas if m.get("filepath")], info

    return CapaPP


# ──────────────────────────────────────────────────────────────────────────────────────
# Tela: tudo o que aparece no terminal
# ──────────────────────────────────────────────────────────────────────────────────────

class Tela:
    """Mostra o andamento em português.

    É passada ao yt-dlp como "logger" (recebe as mensagens dele) e como "hooks" (é
    avisada a cada pedaço baixado e a cada etapa).
    """

    # textos que mudam no aplicativo com janela (lá não existe linha de comando)
    COMO_ATUALIZAR = "Atualize com: python baixar_video.py --atualizar"
    COMO_BAIXAR_A_PLAYLIST = "Para baixar a playlist inteira, use --playlist"

    def __init__(self) -> None:
        self.largura_progresso = 0          # linha de progresso aberta (0 = nenhuma)
        self.ultimo_desenho = 0.0           # quando a linha de progresso foi desenhada
        self.ja_existia = False             # o arquivo já estava baixado?
        self.erro_mostrado = False
        self.ultimo_erro = ""
        self.etapas_mostradas: set[str] = set()  # o yt-dlp repete a mesma etapa
        self.aviso_youtube_mostrado = False

    # ── Saída na tela ─────────────────────────────────────────────────────────────────

    def escrever(self, texto: str, erro: bool = False) -> None:
        self.fechar_progresso()
        print(texto, file=sys.stderr if erro else sys.stdout, flush=True)

    def progresso(self, texto: str) -> None:
        print("\r" + texto.ljust(self.largura_progresso), end="", flush=True)
        self.largura_progresso = len(texto)

    def fechar_progresso(self) -> None:
        if self.largura_progresso:
            print(flush=True)
            self.largura_progresso = 0

    # ── "Logger" do yt-dlp ────────────────────────────────────────────────────────────

    def debug(self, msg: str) -> None:
        msg = limpar(msg)

        if playlist := re.match(r"\[download\] Downloading playlist: (.+)", msg):
            self.escrever(f"  Playlist: {playlist[1]}")

        elif item := re.match(r"\[download\] Downloading item (\d+) of (\d+)", msg):
            self.escrever(f"\n  Vídeo {item[1]} de {item[2]} da playlist")

        elif "Downloading just the video" in msg:
            self.escrever(
                "  (Esse link é de um vídeo dentro de uma playlist: baixando só o "
                f"vídeo. {self.COMO_BAIXAR_A_PLAYLIST})"
            )

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        if aviso := self.traduzir_aviso(msg):
            self.mostrar_aviso(aviso)

    def traduzir_aviso(self, msg: str) -> str | None:
        """Deixa o aviso curto e em português (None = não precisa mostrar)."""
        # alguns avisos trazem dezenas de linhas técnicas; a primeira basta
        msg = (limpar(msg).splitlines() or [""])[0]

        # o ffmpeg do pip não traz o ffprobe, mas o download funciona igual
        if "ffprobe" in msg:
            return None

        if "older than 90 days" in msg:
            return f"seu yt-dlp tem mais de 90 dias. {self.COMO_ATUALIZAR}"

        if "[jsc]" in msg or "challenge solving failed" in msg:
            if self.aviso_youtube_mostrado:
                return None
            self.aviso_youtube_mostrado = True
            return (
                "o YouTube mudou a proteção dos vídeos e o seu yt-dlp ainda não "
                "acompanhou, então algumas qualidades podem faltar. "
                f"{self.COMO_ATUALIZAR}"
            )

        return msg

    def mostrar_aviso(self, aviso: str) -> None:
        self.escrever(f"  Aviso: {aviso}", erro=True)

    def error(self, msg: str) -> None:
        self.erro_mostrado = True
        self.ultimo_erro = limpar(msg)
        self.escrever(f"  Erro: {self.ultimo_erro}", erro=True)

    # ── Hooks do yt-dlp ───────────────────────────────────────────────────────────────

    def novo_video(self, info: dict) -> None:
        """Chamada antes de cada vídeo, mesmo quando ele já tinha sido baixado."""
        self.ja_existia = info["ja_na_pasta"]
        self.etapas_mostradas.clear()
        self.escrever(f"  Título: {info.get('title') or info.get('id')}")

    def ao_baixar(self, d: dict) -> None:
        # o yt-dlp avisa "terminou" também quando só encontrou o arquivo pronto
        if self.ja_existia:
            return

        info = d.get("info_dict") or {}
        parte = "áudio" if info.get("vcodec") == "none" else "vídeo"

        if d["status"] == "downloading":
            # não precisa redesenhar a cada pedacinho
            agora = time.monotonic()
            if agora - self.ultimo_desenho < 0.2:
                return
            self.ultimo_desenho = agora
            self.progresso(f"  Baixando {parte}: {self.andamento(d)}")

        elif d["status"] == "finished":
            total = d.get("total_bytes") or d.get("downloaded_bytes")
            self.progresso(f"  Baixando {parte}: 100.0% de {tamanho(total)}")
            self.fechar_progresso()

        else:  # "error"
            self.fechar_progresso()

    @staticmethod
    def andamento(d: dict) -> str:
        """' 45.3% de ~12.0 MB  (2.1 MB/s)', a partir do que o yt-dlp informa."""
        baixado = d.get("downloaded_bytes") or 0
        exato   = d.get("total_bytes")
        total   = exato or d.get("total_bytes_estimate")

        if d.get("fragment_count"):
            # vídeo que chega em pedaços (HLS/DASH): conta os pedaços
            fracao = (d.get("fragment_index") or 0) / d["fragment_count"]
        else:
            fracao = baixado / total if total else None

        if fracao is None:
            texto = tamanho(baixado)
        else:
            texto = f"{min(fracao, 1):6.1%}"
            if total:
                texto += f" de {'' if exato else '~'}{tamanho(total)}"

        if d.get("speed"):
            texto += f"  ({tamanho(d['speed'])}/s)"
        return texto

    def ao_processar(self, d: dict) -> None:
        nome = d.get("postprocessor")
        if d["status"] != "started" or self.ja_existia:
            return
        if nome in ETAPAS and nome not in self.etapas_mostradas:
            self.etapas_mostradas.add(nome)
            self.escrever(f"  {ETAPAS[nome]}")

    def ao_terminar(self, caminho: str) -> None:
        rotulo = "Esse arquivo já tinha sido baixado" if self.ja_existia else "Salvo em"
        self.escrever(f"  {rotulo}: {caminho}")
        self.ja_existia = False
        self.etapas_mostradas.clear()


# ──────────────────────────────────────────────────────────────────────────────────────
# Download
# ──────────────────────────────────────────────────────────────────────────────────────

def montar_opcoes(
    args: argparse.Namespace, tela: Tela, ffmpeg: str | None, yt_dlp
) -> dict:
    """Traduz o que foi pedido na linha de comando para as opções do yt-dlp."""
    sufixo = sufixo_do_trecho(args.trecho)
    modelo = PASTA_DA_PLAYLIST + NUMERO_NA_PLAYLIST + TITULO + sufixo + FIM_DO_NOME

    opcoes = {
        "paths": {"home": str(args.pasta)},
        # "pl_thumbnail" vazio: não salva a miniatura da playlist, só a de cada vídeo
        "outtmpl": {"default": modelo + ".%(ext)s", "pl_thumbnail": ""},
        "concurrent_fragment_downloads": 4,
        "warn_when_outdated": True,
        # sem --playlist, um link de vídeo dentro de playlist baixa só o vídeo
        "noplaylist": not args.playlist,
        # numa playlist, um vídeo com erro não interrompe os outros
        "ignoreerrors": "only_download",
        # as mensagens e a barra de progresso são as da Tela; "quiet" cala o ffmpeg
        "logger": tela,
        "quiet": True,
        "noprogress": True,
        "progress_hooks": [tela.ao_baixar],
        "postprocessor_hooks": [tela.ao_processar],
        "post_hooks": [tela.ao_terminar],
    }

    if args.mp3:
        # só o áudio; "final_ext" faz o yt-dlp reconhecer um MP3 que já foi baixado
        opcoes["format"] = "bestaudio/best"
        opcoes["final_ext"] = "mp3"
    else:
        # prefere H.264 + AAC, que abre em qualquer lugar; com -q, a resolução vem antes
        if args.qualidade:
            ordem = [f"res:{args.qualidade}", "vcodec:h264", "acodec:m4a"]
        else:
            ordem = ["vcodec:h264", "res", "acodec:m4a"]
        opcoes["format_sort"] = ordem
        opcoes["merge_output_format"] = "mp4"

    if ffmpeg:
        opcoes["ffmpeg_location"] = ffmpeg
        registrar_ffmpeg(ffmpeg)

        # baixa a miniatura e converte para JPG, o formato de capa que todo player lê
        opcoes["writethumbnail"] = True
        opcoes["postprocessors"] = [{
            "key": "FFmpegThumbnailsConvertor",
            "format": "jpg",
            "when": "before_dl",
        }]

    if args.trecho and not args.mp3:
        # O vídeo é cortado durante o download: só a parte pedida é baixada (inf = até
        # o fim). Sem "force_keyframes_at_cuts" o corte cai no quadro-chave mais
        # próximo e pode errar por alguns segundos.
        inicio, fim = args.trecho
        faixa = (inicio, float("inf") if fim is None else fim)
        opcoes["download_ranges"] = yt_dlp.utils.download_range_func(None, [faixa])
        opcoes["force_keyframes_at_cuts"] = True

    if args.cookies_navegador:
        opcoes["cookiesfrombrowser"] = (args.cookies_navegador,)
    if args.cookies:
        opcoes["cookiefile"] = str(args.cookies)

    return opcoes


def adicionar_posprocessadores(
    ydl, args: argparse.Namespace, tela: Tela, ffmpeg: str | None, yt_dlp
) -> None:
    """Adiciona as etapas feitas antes e depois de cada download.

    As de depois ("post_process") rodam na ordem em que são adicionadas aqui.
    """
    from yt_dlp.postprocessor.ffmpeg import FFmpegMetadataPP

    # escolhe o nome do arquivo ("video" é logo antes de o yt-dlp montar o nome)
    nome = NomeDoArquivo(ydl, args.trecho, ffmpeg)
    ydl.add_post_processor(criar_pp_que_chama(nome.escolher)(ydl), when="video")

    # mostra o título antes de cada download
    ydl.add_post_processor(criar_pp_que_chama(tela.novo_video)(ydl), when="before_dl")

    if args.trecho:
        # recusa o vídeo antes de baixar, se o trecho começa depois do fim
        conferir = criar_pp_que_chama(conferir_trecho(args.trecho))
        ydl.add_post_processor(conferir(ydl), when="pre_process")

    if args.mp3:
        audio = criar_audio_pp(tela)
        ydl.add_post_processor(audio(ydl, "mp3", QUALIDADE_MP3), when="post_process")

    if ffmpeg:
        # título, autor e data dentro do arquivo (o extrair_audio.py leva isso para o
        # MP3); num trecho, os capítulos do vídeo inteiro ficariam com tempos errados
        metadados = FFmpegMetadataPP(ydl, add_chapters=not args.trecho)
        ydl.add_post_processor(metadados, when="post_process")

    # o MP3 é cortado depois da conversão e dos metadados, antes da capa
    if args.trecho and args.mp3:
        corte = criar_corte_mp3_pp(args.trecho)
        ydl.add_post_processor(corte(ydl), when="post_process")

    # a capa entra depois de tudo
    if ffmpeg:
        ydl.add_post_processor(criar_capa_pp(yt_dlp)(ydl), when="post_process")

    # com o arquivo pronto, troca o nome provisório pelo definitivo
    ydl.add_post_processor(criar_pp_que_chama(nome.concluir)(ydl), when="post_process")


def recusar_drm(url: str, yt_dlp) -> None:
    """Para com erro, antes de baixar, se o link é de um dos SITES_COM_DRM."""
    if tem_drm(url):
        raise yt_dlp.utils.DownloadError(ERRO_DRM)


def baixar_um(ydl, url: str, tela: Tela, yt_dlp) -> bool:
    """Baixa um link (vídeo ou playlist). Devolve False se algo deu erro."""
    tela.erro_mostrado, tela.ultimo_erro = False, ""
    try:
        recusar_drm(url, yt_dlp)
        ydl.download([url])
    except yt_dlp.utils.DownloadError as erro:
        if not tela.erro_mostrado:
            tela.escrever(f"  Erro: {limpar(str(erro))}", erro=True)
        tela.erro_mostrado = True
        tela.ultimo_erro = tela.ultimo_erro or str(erro)

    if tela.erro_mostrado:
        tela.escrever(f"  Dica: {dica_para(tela.ultimo_erro)}", erro=True)
        return False
    return True


def baixar(urls: list[str], args: argparse.Namespace) -> int:
    try:
        import yt_dlp
    except ImportError:
        print(f"O yt-dlp não está instalado. Instale com:\n  {COMANDO_INSTALAR}",
              file=sys.stderr)
        return 1

    ffmpeg = encontrar_ffmpeg()
    if not ffmpeg and (args.mp3 or args.trecho):
        print("Para usar --mp3 ou -t é preciso ter o ffmpeg. Instale com:\n"
              "  python -m pip install imageio-ffmpeg", file=sys.stderr)
        return 1

    tela = Tela()
    if not ffmpeg:
        tela.escrever(
            "Aviso: ffmpeg não encontrado, então a qualidade pode ser menor e o "
            "arquivo fica sem capa. Instale com: python -m pip install imageio-ffmpeg",
            erro=True,
        )

    falhas = 0
    with yt_dlp.YoutubeDL(montar_opcoes(args, tela, ffmpeg, yt_dlp)) as ydl:
        adicionar_posprocessadores(ydl, args, tela, ffmpeg, yt_dlp)

        for numero, url in enumerate(urls, 1):
            tela.escrever(f"\n[{numero}/{len(urls)}] {url}")
            if args.trecho:
                demora = "" if args.mp3 else AVISO_RECODIFICAR
                tela.escrever(f"  Trecho: {descrever_trecho(args.trecho)}{demora}")

            if not baixar_um(ydl, url, tela, yt_dlp):
                falhas += 1

    if len(urls) > 1 or falhas:
        resumo = f"{len(urls) - falhas} de {len(urls)} link(s) baixado(s) sem erros"
        tela.escrever(f"\nConcluído: {resumo}.")
    return 1 if falhas else 0


# ──────────────────────────────────────────────────────────────────────────────────────
# Linha de comando
# ──────────────────────────────────────────────────────────────────────────────────────

def atualizar() -> int:
    print("Atualizando o yt-dlp e o ffmpeg do pip...")
    return subprocess.call([sys.executable, "-m", "pip", "install", "-U", *PACOTES])


def pedir_urls() -> list[str]:
    try:
        texto = input(
            "Cole a URL do vídeo (ou várias, separadas por espaço) e aperte Enter: "
        )
    except EOFError:
        return []

    # alguns terminais mandam um caractere invisível (BOM) no início
    texto = texto.replace("\ufeff", "")
    return [parte.strip("\"'") for parte in texto.split()]


def ler_argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Baixa vídeos do YouTube, X, Instagram e mais de 1000 sites.",
        epilog='Exemplo: python baixar_video.py "https://www.youtube.com/watch?v=..."',
    )
    parser.add_argument(
        "urls", nargs="*", metavar="URL",
        help="endereço do vídeo, entre aspas (pode passar vários)",
    )
    parser.add_argument(
        "-o", "--pasta", type=Path, default=PASTA_PADRAO,
        help="pasta onde salvar (padrão: %(default)s)",
    )
    parser.add_argument(
        "-q", "--qualidade", type=int, metavar="ALTURA",
        help="resolução máxima, ex.: 480, 720, 1080, 2160 (padrão: a melhor em H.264)",
    )
    parser.add_argument(
        "--mp3", action="store_true",
        help="baixa só o áudio, em MP3 (com capa, título e autor)",
    )
    parser.add_argument(
        "-t", "--trecho", type=ler_trecho, metavar="INÍCIO-FIM",
        help="baixa só um trecho, ex.: 1:20-1:45, 90-120 (segundos), 1:02:03-1:05:00, "
             "ou 1:20- (até o fim)",
    )
    parser.add_argument(
        "--playlist", action="store_true",
        help="link de vídeo dentro de playlist: baixa a playlist inteira",
    )
    parser.add_argument(
        "--cookies-navegador", choices=NAVEGADORES, metavar="NAVEGADOR",
        help="usa o seu login deste navegador: " + ", ".join(NAVEGADORES),
    )
    parser.add_argument(
        "--cookies", type=Path, metavar="ARQUIVO",
        help="usa um arquivo cookies.txt exportado do navegador",
    )
    parser.add_argument(
        "--atualizar", action="store_true",
        help="atualiza o yt-dlp e sai",
    )

    args = parser.parse_args()
    if args.qualidade is not None and args.qualidade <= 0:
        parser.error("a qualidade precisa ser um número positivo, ex.: 720")
    if args.mp3 and args.qualidade:
        parser.error("--mp3 baixa só o áudio, então não dá para usar junto com -q")
    return args


def main() -> int:
    configurar_console()
    args = ler_argumentos()
    if args.atualizar:
        return atualizar()

    urls = args.urls or pedir_urls()
    if not urls:
        print("Nenhuma URL informada. "
              'Exemplo: python baixar_video.py "https://www.youtube.com/watch?v=..."')
        return 1

    try:
        return baixar(urls, args)
    except KeyboardInterrupt:
        print("\nDownload cancelado. "
              "Rode de novo com a mesma URL para continuar de onde parou.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
