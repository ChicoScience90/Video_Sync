"""
motor.py — a fila de downloads do aplicativo com janela (baixador.py).

Não mostra nada na tela: recebe os pedidos da janela, faz um de cada vez numa
thread separada e guarda o andamento de cada um, que a janela consulta algumas vezes
por segundo.

As regras são as mesmas da linha de comando: vídeos e músicas passam pelo
baixar_video.py (yt-dlp), GIFs pelo baixar_gif.py (GIPHY), vídeos do computador
que viram áudio pelo extrair_audio.py (ffmpeg) e os que ganham legenda pelo
legendar.py (Whisper).
"""

from __future__ import annotations

import argparse
import base64
import glob
import http.client
import itertools
import logging
import os
import queue
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import atualizacao
import baixar_gif
import baixar_video
import extrair_audio
import legendar
from baixar_video import Tela, formatar_tempo, host_do_link, tipo_do_erro


# ──────────────────────────────────────────────────────────────────────────────────────
# Configurações
# ──────────────────────────────────────────────────────────────────────────────────────

# Situação de cada download, na ordem em que acontecem
NA_FILA     = "fila"
COMECANDO   = "comecando"    # o yt-dlp está lendo a página do vídeo
BAIXANDO    = "baixando"     # também o modelo de legendas, na primeira vez
CONVERTENDO = "convertendo"  # vídeo do computador virando áudio, ou legenda
PROCESSANDO = "processando"  # juntando, convertendo, cortando, colocando a capa
CONCLUIDO   = "concluido"
ERRO        = "erro"
CANCELADO   = "cancelado"

FINAIS = (CONCLUIDO, ERRO, CANCELADO)

# o que a pessoa pediu (o resto da Tarefa é o andamento)
CAMPOS_DO_PEDIDO = (
    "url", "tipo", "pasta", "qualidade", "trecho", "playlist", "formato_gif",
    "video_local", "formato_audio", "idioma", "embutir", "modelo_whisper",
    "traducao",
)

# tipos de tarefa que trabalham com um vídeo do computador, e não com um link
TIPOS_LOCAIS = ("converter", "legendar")

# qualidade do áudio convertido (a mesma do --mp3 do baixar_video.py)
BITRATE = baixar_video.QUALIDADE_MP3 + "k"

# o que fazer em cada tipo de erro (as chaves são as de baixar_video.tipo_do_erro)
DICAS = {
    "trecho": "Confira o início do trecho.",
    "login": (
        "O site pediu login ou uma verificação. No YouTube isso acontece quando a "
        "sua internet fez muitos downloads seguidos: espere um pouco e tente de novo, "
        "ou use o login do navegador nas configurações (botão de ajustes, no alto)."
    ),
    "link": "Confira se o link foi copiado inteiro (começando com https://).",
    "drm": (
        "Esse site protege o conteúdo contra cópia (DRM), então não dá para baixar, "
        "nem com o seu login. Para ver sem internet, use o aplicativo oficial."
    ),
    "indisponivel": (
        "O vídeo pode ser privado, ter sido apagado ou estar bloqueado no Brasil."
    ),
    "outro": (
        "Tente de novo. Se continuar dando erro, clique em “Atualizar”, no rodapé."
    ),
    "cookies": (
        "Não consegui usar o login do navegador. Feche o navegador e tente de novo. "
        "Com o Chrome e o Edge isso costuma falhar: prefira o Firefox."
    ),
}

registro = logging.getLogger("baixador")


class Cancelado(Exception):
    """A pessoa clicou em Cancelar."""


# ──────────────────────────────────────────────────────────────────────────────────────
# Funções de apoio
# ──────────────────────────────────────────────────────────────────────────────────────

def eh_do_giphy(url: str) -> bool:
    host = host_do_link(url)
    return baixar_gif.eh_do_giphy(host) or host == "gph.is" or host.endswith(".gph.is")


def tamanho(num_bytes: float | None) -> str:
    """1536 -> '1,5 KB' (com vírgula, como se escreve aqui)."""
    return baixar_video.tamanho(num_bytes).replace(".", ",")


def maiuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def sem_prefixo(erro: str) -> str:
    """'[youtube] abc123: Video unavailable' -> 'Video unavailable'"""
    return re.sub(r"^\[[\w:]+\]\s*([\w-]+:\s*)?", "", erro).strip()


def fracao_baixada(d: dict) -> float | None:
    """Quanto do arquivo já veio, de 0 a 1 (None quando não dá para saber)."""
    if d.get("fragment_count"):
        # vídeo que chega em pedaços (HLS/DASH): conta os pedaços
        return min((d.get("fragment_index") or 0) / d["fragment_count"], 1.0)

    total = d.get("total_bytes") or d.get("total_bytes_estimate")
    if not total:
        return None
    return min((d.get("downloaded_bytes") or 0) / total, 1.0)


def detalhe_do_download(d: dict, parte: str = "") -> str:
    """'vídeo: 12,3 MB de 40,0 MB · 2,1 MB/s · faltam 0:12'"""
    baixado = d.get("downloaded_bytes") or 0
    exato   = d.get("total_bytes")
    total   = exato or d.get("total_bytes_estimate")

    if total:
        texto = f"{tamanho(baixado)} de {'' if exato else '~'}{tamanho(total)}"
    else:
        texto = tamanho(baixado)

    pedacos = [f"{parte}: {texto}" if parte else texto]
    if d.get("speed"):
        pedacos.append(f"{tamanho(d['speed'])}/s")
    if d.get("eta") is not None:
        pedacos.append(f"faltam {formatar_tempo(d['eta'])}")
    return " · ".join(pedacos)


def nome_livre(destino: Path) -> Path:
    """'musica.mp3' -> 'musica (2).mp3', se já existir um arquivo com esse nome.

    Dois vídeos diferentes podem ter o mesmo nome (estando em pastas diferentes), e
    nenhum áudio pode apagar outro.
    """
    livre, numero = destino, 2
    while livre.exists():
        livre = destino.with_name(f"{destino.stem} ({numero}){destino.suffix}")
        numero += 1
    return livre


def miniatura_do_video(ffmpeg: str, video: Path, duracao: float | None) -> str:
    """Um quadro pequeno do vídeo, para a lista (como imagem embutida no texto).

    Devolve "" se não der (por exemplo, num arquivo que só tem áudio).
    """
    # um pouco depois do começo, que costuma ser uma tela preta
    instante = min(duracao * 0.1, 30) if duracao else 0
    comando = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error",
        "-ss", f"{instante:.2f}", "-i", str(video), "-frames:v", "1",
        "-vf", "scale=320:180:force_original_aspect_ratio=increase,crop=320:180",
        "-q:v", "5", "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1",
    ]
    try:
        saida = subprocess.run(
            comando, capture_output=True, timeout=30, **extrair_audio.sem_janela()
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""

    # todo JPEG começa com os bytes FF D8
    if saida.returncode != 0 or not saida.stdout.startswith(b"\xff\xd8"):
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(saida.stdout).decode()


def dividir_em_partes(info: dict) -> dict[str, tuple[float, float]]:
    """Quanto cada parte do vídeo vale na barra: {código do formato: (início, peso)}.

    No YouTube a imagem e o som vêm separados, um depois do outro. Sem isso a barra
    chegaria a 100% duas vezes.
    """
    formatos = info.get("requested_formats") or [info]
    tamanhos = [f.get("filesize") or f.get("filesize_approx") or 0 for f in formatos]
    if not all(tamanhos):
        tamanhos = [1] * len(formatos)

    total = sum(tamanhos)
    partes, inicio = {}, 0
    for formato, peso in zip(formatos, tamanhos):
        partes[str(formato.get("format_id"))] = (inicio / total, peso / total)
        inicio += peso
    return partes


# ──────────────────────────────────────────────────────────────────────────────────────
# Tarefa: um link pedido e o andamento dele
# ──────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Tarefa:
    # o pedido
    id: int
    url: str                                   # link ("" ao converter)
    tipo: str                                  # "video", "audio", "gif",
                                               # "converter" ou "legendar"
    pasta: str
    qualidade: int | None = None               # altura máxima (None = a melhor)
    trecho: tuple[float, float | None] | None = None
    playlist: bool = False                     # baixar a playlist inteira
    formato_gif: str = "gif"                   # "gif" ou "mp4"
    video_local: str = ""                      # vídeo do computador a converter
    formato_audio: str = "mp3"                 # formato do áudio convertido
    idioma: str = "auto"                       # da fala, para legendar
    embutir: bool = False                      # legenda também dentro do vídeo
    modelo_whisper: str = "small"              # "small" ou "medium"
    traducao: str = ""                         # idioma da legenda ("" = o da fala)

    # o andamento (o que a janela mostra)
    estado: str = NA_FILA
    titulo: str = ""
    miniatura: str = ""
    miniatura_local: str = ""                  # quadro do vídeo do computador
    progresso: float | None = None             # de 0 a 1 (None = sem como medir)
    detalhe: str = ""                          # tamanho e velocidade, ou a etapa
    nome_playlist: str = ""
    item: int = 0                              # vídeo atual da playlist
    total_itens: int = 0
    arquivos: list[str] = field(default_factory=list)
    ja_existiam: int = 0                       # arquivos que já estavam na pasta
    erros: int = 0                             # vídeos que deram erro
    avisos: list[str] = field(default_factory=list)
    erro: str = ""
    dica: str = ""
    cancelar: bool = False                     # a thread de download confere isso

    def __post_init__(self) -> None:
        # o vídeo do computador já tem nome: ele é o título desde a fila
        if self.tipo in TIPOS_LOCAIS and not self.titulo:
            self.titulo = Path(self.video_local).name

    def resumo(self) -> str:
        """'Vídeo · até 720p · trecho 1:20 até 1:45'"""
        if self.tipo == "gif":
            return "GIF" if self.formato_gif == "gif" else "GIF em MP4"
        if self.tipo == "converter":
            return f"Converter para {self.formato_audio.upper()}"
        if self.tipo == "legendar":
            texto = "Legendas embutidas no vídeo" if self.embutir else "Legendas (SRT)"
            if self.idioma != "auto":
                texto += f" · {legendar.nome_da_lingua(self.idioma)}"
            if self.traducao:
                texto += f" · em {legendar.nome_da_lingua(self.traducao)}"
            if self.modelo_whisper != "small":
                texto += " · mais precisa"
            return texto

        if self.tipo == "audio":
            partes = ["Só áudio (MP3)"]
        elif self.qualidade:
            partes = ["Vídeo", f"até {self.qualidade}p"]
        else:
            partes = ["Vídeo", "melhor qualidade"]

        if self.trecho:
            inicio, fim = self.trecho
            ate = "o fim" if fim is None else formatar_tempo(fim)
            partes.append(f"trecho {formatar_tempo(inicio)} até {ate}")
        if self.playlist:
            partes.append("playlist inteira")
        return " · ".join(partes)

    def formato(self) -> str:
        if self.tipo == "gif":
            return self.formato_gif
        if self.tipo == "converter":
            return self.formato_audio
        if self.tipo == "legendar":
            return "srt"
        return "mp3" if self.tipo == "audio" else "mp4"

    def para_janela(self) -> dict:
        local = self.tipo in TIPOS_LOCAIS
        return {
            "id":          self.id,
            "url":         self.url or self.video_local,
            "tipo":        self.tipo,
            "formato":     self.formato(),
            "site":        "Do computador" if local else host_do_link(self.url),
            "resumo":      self.resumo(),
            "estado":      self.estado,
            "titulo":      self.titulo,
            # o quadro do vídeo do computador é grande para ir a cada consulta: a
            # tela pede uma vez só, pelo método miniatura da Api
            "miniatura":   "local" if self.miniatura_local else self.miniatura,
            "progresso":   self.progresso,
            "detalhe":     self.detalhe,
            "playlist":    self.nome_playlist,
            "item":        self.item,
            "total_itens": self.total_itens,
            "arquivos":    len(self.arquivos),
            "arquivo":     Path(self.arquivos[-1]).name if self.arquivos else "",
            "ja_existiam": self.ja_existiam,
            "erros":       self.erros,
            "avisos":      self.avisos[-3:],
            "erro":        self.erro,
            "dica":        self.dica,
            "cancelando":  self.cancelar,
        }


# ──────────────────────────────────────────────────────────────────────────────────────
# TelaDaTarefa: a Tela do baixar_video.py, só que guardando o andamento na tarefa
# ──────────────────────────────────────────────────────────────────────────────────────

class TelaDaTarefa(Tela):
    """Recebe as mensagens e os avisos do yt-dlp e atualiza a tarefa.

    O texto que a linha de comando mostraria vai para o registro (registro.txt), que
    ajuda a descobrir o que aconteceu quando algo dá errado.
    """

    COMO_ATUALIZAR = "Clique em “Atualizar”, no rodapé da janela."
    COMO_BAIXAR_A_PLAYLIST = "Para baixar a playlist toda, marque “Playlist inteira”."

    def __init__(self, motor: Motor, tarefa: Tarefa, yt_dlp) -> None:
        super().__init__()
        self.motor  = motor
        self.tarefa = tarefa
        self.yt_dlp = yt_dlp
        self.partes: dict[str, tuple[float, float]] = {}
        # arquivos do vídeo atual, para apagar se a pessoa cancelar no meio
        self.restos: set[str] = set()
        self.miniaturas: list[str] = []

    def mudar(self, **campos) -> None:
        self.motor.mudar(self.tarefa, **campos)

    def conferir_cancelamento(self) -> None:
        if self.tarefa.cancelar:
            raise self.yt_dlp.utils.DownloadCancelled("cancelado na janela")

    def fracao_total(self, fracao_do_video: float) -> float:
        """Numa playlist, a barra mostra o andamento da playlist toda."""
        tarefa = self.tarefa
        if tarefa.total_itens and tarefa.item:
            return (tarefa.item - 1 + fracao_do_video) / tarefa.total_itens
        return fracao_do_video

    # ── Saída: vai para o registro em vez do terminal ────────────────────────────────

    def escrever(self, texto: str, erro: bool = False) -> None:
        if texto := texto.strip():
            registro.info("[%s] %s", self.tarefa.id, texto)

    def progresso(self, texto: str) -> None:
        pass

    def fechar_progresso(self) -> None:
        pass

    # ── "Logger" do yt-dlp ────────────────────────────────────────────────────────────

    def debug(self, msg: str) -> None:
        super().debug(msg)
        msg = baixar_video.limpar(msg)

        if playlist := re.match(r"\[download\] Downloading playlist: (.+)", msg):
            self.mudar(nome_playlist=playlist[1])

        elif item := re.match(r"\[download\] Downloading item (\d+) of (\d+)", msg):
            self.conferir_cancelamento()
            self.mudar(item=int(item[1]), total_itens=int(item[2]))

    def mostrar_aviso(self, aviso: str) -> None:
        super().mostrar_aviso(aviso)
        if aviso not in self.tarefa.avisos:
            self.mudar(avisos=[*self.tarefa.avisos, aviso])

    def error(self, msg: str) -> None:
        super().error(msg)
        self.mudar(erros=self.tarefa.erros + 1)

    # ── Hooks do yt-dlp ───────────────────────────────────────────────────────────────

    def novo_video(self, info: dict) -> None:
        super().novo_video(info)
        self.conferir_cancelamento()

        self.restos.clear()
        self.miniaturas = [
            miniatura["filepath"]
            for miniatura in info.get("thumbnails") or []
            if miniatura.get("filepath")
        ]
        self.partes = dividir_em_partes(info)
        self.mudar(
            estado=BAIXANDO,
            titulo=info.get("title") or info.get("id") or "",
            miniatura=info.get("thumbnail") or "",
            progresso=self.fracao_total(0.0),
            detalhe="",
        )

    def ao_baixar(self, d: dict) -> None:
        self.conferir_cancelamento()

        # mesma regra da Tela: "baixando" é download de verdade
        if d["status"] == "downloading":
            self.ja_existia = False
        if self.ja_existia:
            return

        for arquivo in (d.get("tmpfilename"), d.get("filename")):
            if arquivo:
                self.restos.add(arquivo)

        info = d.get("info_dict") or {}
        inicio, peso = self.partes.get(str(info.get("format_id")), (0.0, 1.0))

        if d["status"] == "downloading":
            # não precisa atualizar a janela a cada pedacinho
            agora = time.monotonic()
            if agora - self.ultimo_desenho < 0.25:
                return
            self.ultimo_desenho = agora

            fracao = fracao_baixada(d)
            if fracao is not None:
                fracao = self.fracao_total(inicio + peso * fracao)

            # com imagem e som separados, diz qual das duas está vindo
            parte = ""
            if len(self.partes) > 1:
                parte = "áudio" if info.get("vcodec") == "none" else "vídeo"

            self.mudar(
                estado=BAIXANDO,
                progresso=fracao,
                detalhe=detalhe_do_download(d, parte),
            )

        elif d["status"] == "finished":
            self.mudar(progresso=self.fracao_total(inicio + peso))

    def ao_processar(self, d: dict) -> None:
        self.conferir_cancelamento()
        super().ao_processar(d)
        if self.ja_existia or d["status"] != "started":
            return

        if arquivo := (d.get("info_dict") or {}).get("filepath"):
            self.restos.add(arquivo)
        if etapa := baixar_video.ETAPAS.get(d.get("postprocessor")):
            self.mudar(estado=PROCESSANDO, detalhe=etapa)

    def ao_terminar(self, caminho: str) -> None:
        ja_existia = self.ja_existia
        super().ao_terminar(caminho)

        # este vídeo está pronto: nada dele é apagado se cancelarem depois
        self.restos.clear()
        self.miniaturas = []
        self.mudar(
            arquivos=[*self.tarefa.arquivos, caminho],
            ja_existiam=self.tarefa.ja_existiam + ja_existia,
            progresso=self.fracao_total(1.0),
            detalhe="",
        )

    def apagar_restos(self) -> None:
        """Depois de cancelar: apaga os pedaços do vídeo que estava sendo baixado."""
        for caminho in [*self.restos, *self.miniaturas]:
            pedacos = glob.glob(glob.escape(caminho) + "-Frag*")
            for arquivo in [caminho, caminho + ".ytdl", *pedacos]:
                try:
                    os.remove(arquivo)
                except OSError:
                    pass


# ──────────────────────────────────────────────────────────────────────────────────────
# Motor: a fila
# ──────────────────────────────────────────────────────────────────────────────────────

class Motor:
    """Recebe os pedidos e baixa um de cada vez, numa thread separada."""

    def __init__(self, ffmpeg: str | None, deno: str | None = None) -> None:
        self.ffmpeg = ffmpeg
        # None = o yt-dlp procura o deno sozinho
        self.deno = deno
        # usar o login deste navegador (cookies), como o --cookies-navegador
        self.navegador: str | None = None
        # muda a cada novidade; a janela só redesenha a lista quando ela muda
        self.versao = 0

        self._tarefas: dict[int, Tarefa] = {}
        self._fila: queue.SimpleQueue[int] = queue.SimpleQueue()
        self._trava = threading.RLock()
        self._ids = itertools.count(1)

        threading.Thread(target=self._trabalhar, name="downloads", daemon=True).start()

    # ── Pedidos da janela ─────────────────────────────────────────────────────────────

    def adicionar(self, **pedido) -> Tarefa:
        with self._trava:
            tarefa = Tarefa(id=next(self._ids), **pedido)
            self._tarefas[tarefa.id] = tarefa
            self.versao += 1
        self._fila.put(tarefa.id)
        return tarefa

    def mudar(self, tarefa: Tarefa, **campos) -> None:
        with self._trava:
            for nome, valor in campos.items():
                setattr(tarefa, nome, valor)
            self.versao += 1

    def estado(self) -> tuple[int, list[dict]]:
        with self._trava:
            return self.versao, [t.para_janela() for t in self._tarefas.values()]

    def cancelar(self, id_tarefa: int) -> None:
        with self._trava:
            tarefa = self._tarefas.get(id_tarefa)
            if not tarefa or tarefa.estado in FINAIS:
                return
            if tarefa.estado == NA_FILA:
                self.mudar(tarefa, estado=CANCELADO)
            else:
                self.mudar(tarefa, cancelar=True, detalhe="Cancelando...")

    def cancelar_tudo(self) -> None:
        for id_tarefa in list(self._tarefas):
            self.cancelar(id_tarefa)

    def remover(self, id_tarefa: int) -> None:
        """Tira da lista (os arquivos continuam na pasta)."""
        with self._trava:
            tarefa = self._tarefas.get(id_tarefa)
            if tarefa and tarefa.estado in (*FINAIS, NA_FILA):
                del self._tarefas[id_tarefa]
                self.versao += 1

    def limpar_terminadas(self) -> None:
        with self._trava:
            for id_tarefa, tarefa in list(self._tarefas.items()):
                if tarefa.estado in FINAIS:
                    del self._tarefas[id_tarefa]
            self.versao += 1

    def tentar_de_novo(self, id_tarefa: int) -> None:
        with self._trava:
            antiga = self._tarefas.get(id_tarefa)
            if not antiga or antiga.estado not in (ERRO, CANCELADO):
                return
            pedido = {campo: getattr(antiga, campo) for campo in CAMPOS_DO_PEDIDO}
            self._tarefas[id_tarefa] = Tarefa(id=id_tarefa, **pedido)
            self.versao += 1
        self._fila.put(id_tarefa)

    def arquivos(self, id_tarefa: int) -> list[str]:
        with self._trava:
            tarefa = self._tarefas.get(id_tarefa)
            return list(tarefa.arquivos) if tarefa else []

    def miniatura_local(self, id_tarefa: int) -> str:
        with self._trava:
            tarefa = self._tarefas.get(id_tarefa)
            return tarefa.miniatura_local if tarefa else ""

    def ocupado(self) -> bool:
        with self._trava:
            return any(t.estado not in FINAIS for t in self._tarefas.values())

    def esperar(self, segundos: float) -> None:
        """Espera os downloads pararem (usado ao fechar, depois de cancelar tudo)."""
        limite = time.monotonic() + segundos
        while self.ocupado() and time.monotonic() < limite:
            time.sleep(0.1)

    # ── A thread de download ──────────────────────────────────────────────────────────

    def _trabalhar(self) -> None:
        # abre o yt-dlp logo, para o primeiro download não demorar
        try:
            atualizacao.importar_yt_dlp()
        except Exception:
            registro.exception("O yt-dlp não abriu")

        while True:
            id_tarefa = self._fila.get()
            with self._trava:
                tarefa = self._tarefas.get(id_tarefa)
                # removida ou cancelada enquanto esperava na fila
                if not tarefa or tarefa.estado != NA_FILA:
                    continue
                self.mudar(tarefa, estado=COMECANDO, detalhe="Preparando...")

            registro.info("[%s] Começando: %s (%s)", tarefa.id,
                          tarefa.url or tarefa.video_local, tarefa.resumo())
            try:
                if tarefa.tipo == "gif":
                    self._baixar_gif(tarefa)
                elif tarefa.tipo == "converter":
                    self._converter_audio(tarefa)
                elif tarefa.tipo == "legendar":
                    self._legendar(tarefa)
                else:
                    self._baixar_video(tarefa)
            except Exception as erro:
                registro.exception("[%s] Erro inesperado", tarefa.id)
                self.mudar(
                    tarefa, estado=ERRO, progresso=None, detalhe="",
                    erro=f"Algo deu errado ({erro}).", dica=DICAS["outro"],
                )

    def _baixar_video(self, tarefa: Tarefa) -> None:
        yt_dlp = atualizacao.importar_yt_dlp()

        # o mesmo que a linha de comando receberia
        args = argparse.Namespace(
            pasta=Path(tarefa.pasta),
            qualidade=tarefa.qualidade,
            mp3=tarefa.tipo == "audio",
            trecho=tarefa.trecho,
            playlist=tarefa.playlist,
            cookies_navegador=self.navegador,
            cookies=None,
        )
        tela = TelaDaTarefa(self, tarefa, yt_dlp)
        opcoes = baixar_video.montar_opcoes(args, tela, self.ffmpeg, yt_dlp)
        if self.deno:
            opcoes["js_runtimes"] = {"deno": {"path": self.deno}}

        try:
            baixar_video.recusar_drm(tarefa.url, yt_dlp)
            with yt_dlp.YoutubeDL(opcoes) as ydl:
                baixar_video.adicionar_posprocessadores(
                    ydl, args, tela, self.ffmpeg, yt_dlp
                )
                ydl.download([tarefa.url])

        except yt_dlp.utils.DownloadCancelled:
            if not tarefa.cancelar:
                raise
            tela.apagar_restos()
            self.mudar(tarefa, estado=CANCELADO, progresso=None, detalhe="",
                       cancelar=False)
            return

        except yt_dlp.utils.YoutubeDLError as erro:
            # quase sempre o yt-dlp já mostrou o erro pelo "logger"; alguns (como
            # não conseguir ler o login do navegador) só chegam por aqui
            if not tela.erro_mostrado:
                tela.error(str(erro))

        self._concluir_video(tarefa, tela)

    def _concluir_video(self, tarefa: Tarefa, tela: TelaDaTarefa) -> None:
        if tarefa.arquivos:
            self.mudar(tarefa, estado=CONCLUIDO, progresso=1.0, detalhe="")
            return

        erro = sem_prefixo(tela.ultimo_erro) or "nada foi baixado."
        tipo = tipo_do_erro(erro)
        if "cookie" in erro.lower() and self.navegador:
            tipo = "cookies"
        if tipo == "drm":
            # a dica já explica tudo; o texto do yt-dlp, em inglês, só confundiria
            erro = ""
        self.mudar(
            tarefa, estado=ERRO, progresso=None, detalhe="",
            erro=maiuscula(erro), dica=DICAS[tipo],
        )

    def _baixar_gif(self, tarefa: Tarefa) -> None:
        pasta = Path(tarefa.pasta)
        formato = tarefa.formato_gif
        ultima_mudanca = 0.0

        def ao_progredir(baixado: int, total: int) -> None:
            nonlocal ultima_mudanca
            if tarefa.cancelar:
                raise Cancelado
            # não precisa atualizar a janela a cada pedacinho
            if time.monotonic() - ultima_mudanca < 0.25:
                return
            ultima_mudanca = time.monotonic()

            if total:
                self.mudar(tarefa, progresso=baixado / total,
                           detalhe=f"{tamanho(baixado)} de {tamanho(total)}")
            else:
                self.mudar(tarefa, progresso=None, detalhe=tamanho(baixado))

        try:
            gif_id = baixar_gif.descobrir_id(tarefa.url)
            miniatura = f"https://media.giphy.com/media/{gif_id}/200w_s.gif"
            self.mudar(tarefa, miniatura=miniatura)
            pasta.mkdir(parents=True, exist_ok=True)

            if existente := baixar_gif.ja_baixado(pasta, gif_id, formato):
                titulo = existente.stem.removesuffix(f" [{gif_id}]")
                self.mudar(
                    tarefa, estado=CONCLUIDO, progresso=1.0, detalhe="",
                    titulo="GIF sem título" if titulo == gif_id else titulo,
                    arquivos=[str(existente)], ja_existiam=1,
                )
                return

            titulo = baixar_gif.buscar_titulo(gif_id)
            self.mudar(tarefa, estado=BAIXANDO, titulo=titulo or "GIF sem título",
                       progresso=0.0, detalhe="")

            destino = pasta / baixar_gif.nome_do_arquivo(titulo, gif_id, formato)
            endereco = f"https://media.giphy.com/media/{gif_id}/giphy.{formato}"
            baixar_gif.baixar_arquivo(endereco, destino, formato, ao_progredir)

        except Cancelado:
            self.mudar(tarefa, estado=CANCELADO, progresso=None, detalhe="",
                       cancelar=False)
            return

        except (baixar_gif.ErroGiphy, OSError, http.client.HTTPException) as erro:
            self.mudar(tarefa, estado=ERRO, progresso=None, detalhe="",
                       erro=maiuscula(baixar_gif.explicar(erro)))
            return

        self.mudar(tarefa, estado=CONCLUIDO, progresso=1.0, detalhe="",
                   arquivos=[str(destino)])

    def _converter_audio(self, tarefa: Tarefa) -> None:
        """Vídeo do computador -> áudio, com o extrair_audio.py."""
        video = Path(tarefa.video_local)
        formato = tarefa.formato_audio

        def falhar(mensagem: str) -> None:
            self.mudar(tarefa, estado=ERRO, progresso=None, detalhe="",
                       erro=maiuscula(mensagem))

        if not self.ffmpeg:
            return falhar("falta o ffmpeg. Instale com: python -m pip install "
                          "imageio-ffmpeg")
        if not video.is_file():
            return falhar("não encontrei o vídeo. Ele foi apagado ou mudou de lugar?")

        pasta = Path(tarefa.pasta)
        pasta.mkdir(parents=True, exist_ok=True)
        destino = nome_livre(pasta / f"{video.stem}.{formato}")

        try:
            comando, acao, analise = extrair_audio.preparar_conversao(
                self.ffmpeg, video, destino, formato, BITRATE
            )
        except extrair_audio.ErroConversao as erro:
            return falhar(str(erro))

        self.mudar(
            tarefa,
            estado=CONVERTENDO,
            progresso=0.0 if analise.duracao else None,
            detalhe=acao,
            miniatura_local=miniatura_do_video(self.ffmpeg, video, analise.duracao),
        )

        inicio = ultima_mudanca = time.monotonic()

        def ao_progredir(fracao: float | None, feito: float) -> None:
            nonlocal ultima_mudanca
            if tarefa.cancelar:
                raise Cancelado
            # não precisa atualizar a janela a cada linha do ffmpeg
            agora = time.monotonic()
            if agora - ultima_mudanca < 0.25:
                return
            ultima_mudanca = agora

            if fracao is None:
                detalhe = f"{acao} · {formatar_tempo(int(feito))} prontos"
            elif fracao > 0.02:
                faltam = (agora - inicio) * (1 - fracao) / fracao
                detalhe = f"{acao} · faltam {formatar_tempo(round(faltam))}"
            else:
                detalhe = acao
            self.mudar(tarefa, progresso=fracao, detalhe=detalhe)

        try:
            extrair_audio.rodar_ffmpeg(comando, destino, analise.duracao, ao_progredir)
        except Cancelado:
            self.mudar(tarefa, estado=CANCELADO, progresso=None, detalhe="",
                       cancelar=False)
            return
        except extrair_audio.ErroConversao as erro:
            return falhar(str(erro))

        self.mudar(tarefa, estado=CONCLUIDO, progresso=1.0, detalhe="",
                   arquivos=[str(destino)])

    def _legendar(self, tarefa: Tarefa) -> None:
        """Vídeo do computador -> legenda .srt ao lado dele, com o legendar.py."""
        video = Path(tarefa.video_local)

        def falhar(mensagem: str, dica: str = "") -> None:
            self.mudar(tarefa, estado=ERRO, progresso=None, detalhe="",
                       erro=maiuscula(mensagem), dica=dica)

        def cancelado() -> None:
            self.mudar(tarefa, estado=CANCELADO, progresso=None, detalhe="",
                       cancelar=False)

        if not self.ffmpeg:
            return falhar("falta o ffmpeg. Instale com: python -m pip install "
                          "imageio-ffmpeg")
        if not video.is_file():
            return falhar("não encontrei o vídeo. Ele foi apagado ou mudou de lugar?")

        analise = extrair_audio.analisar(self.ffmpeg, video)
        self.mudar(tarefa, miniatura_local=miniatura_do_video(
            self.ffmpeg, video, analise.duracao
        ))
        ultima_mudanca = 0.0

        def pode_desenhar() -> bool:
            """Confere o Cancelar e não atualiza a janela a cada pedacinho."""
            nonlocal ultima_mudanca
            if tarefa.cancelar:
                raise Cancelado
            agora = time.monotonic()
            if agora - ultima_mudanca < 0.25:
                return False
            ultima_mudanca = agora
            return True

        # 1. o modelo: na primeira vez é baixado, e a barra mostra esse download
        def ao_baixar_modelo(lidos: int, total: int) -> None:
            if pode_desenhar():
                self.mudar(
                    tarefa, estado=BAIXANDO, progresso=lidos / total,
                    detalhe=f"Baixando o modelo de legendas (uma vez só): "
                            f"{tamanho(lidos)} de {tamanho(total)}",
                )

        def ao_baixar_tradutor(lidos: int, total: int) -> None:
            if pode_desenhar():
                self.mudar(
                    tarefa, estado=BAIXANDO, progresso=lidos / total,
                    detalhe=f"Baixando o tradutor (uma vez só): "
                            f"{tamanho(lidos)} de {tamanho(total)}",
                )

        nome = tarefa.modelo_whisper
        detalhe = ("Carregando o modelo de legendas..." if legendar.modelo_pronto(nome)
                   else "Preparando o download do modelo de legendas...")
        self.mudar(tarefa, detalhe=detalhe)
        try:
            modelo = legendar.abrir_modelo(nome, ao_baixar_modelo)
            if tarefa.cancelar:
                raise Cancelado

            # o tradutor (só para legenda em português ou espanhol; o inglês é o
            # próprio Whisper que faz), baixado antes de transcrever: se faltar
            # internet, o erro aparece logo, e não depois de minutos transcrevendo
            tradutor = None
            if legendar.precisa_de_tradutor(tarefa.traducao, tarefa.idioma):
                if not legendar.tradutor_pronto(tarefa.traducao):
                    self.mudar(tarefa, detalhe="Preparando o download do tradutor...")
                tradutor = legendar.abrir_tradutor(tarefa.traducao, ao_baixar_tradutor)
                if tarefa.cancelar:
                    raise Cancelado

            # 2. o áudio e a transcrição
            self.mudar(tarefa, estado=CONVERTENDO, progresso=None,
                       detalhe="Lendo o áudio...")
            audio = legendar.ler_audio(self.ffmpeg, video)
            self.mudar(tarefa, progresso=0.0, detalhe="Transcrevendo a fala...")
            inicio = time.monotonic()

            # sem o limite de 4 por segundo: o Whisper entrega os trechos em rajadas,
            # um bloco de 30 s por vez, e o limite jogaria fora o último da rajada
            def ao_transcrever(fracao: float, feito: float) -> None:
                if tarefa.cancelar:
                    raise Cancelado
                detalhe = "Transcrevendo"
                if fracao > 0.02:
                    faltam = (time.monotonic() - inicio) * (1 - fracao) / fracao
                    detalhe += f" · faltam {formatar_tempo(round(faltam))}"
                self.mudar(tarefa, progresso=fracao, detalhe=detalhe)

            def ao_traduzir(fracao: float) -> None:
                if tarefa.cancelar:
                    raise Cancelado
                self.mudar(tarefa, progresso=fracao, detalhe=(
                    f"Traduzindo para o {legendar.nome_da_lingua(tarefa.traducao)}"
                ))

            # com o idioma da fala escolhido à mão, confere se ele bate com o que se
            # ouve (a escolha pode ter ficado de outro vídeo)
            aviso = legendar.conferir_idioma(modelo, audio, tarefa.idioma,
                                             ao_transcrever)
            if aviso:
                self.mudar(tarefa, avisos=[
                    *tarefa.avisos,
                    f'{aviso} Escolha "Detectar sozinho" em "Idioma da fala".',
                ])

            segmentos, lingua, certeza, legenda = legendar.legendar_audio(
                modelo, audio, tarefa.idioma, tarefa.traducao, tradutor,
                ao_transcrever, ao_traduzir,
            )
            del audio  # pode ter centenas de MB

            destino = nome_livre(video.with_suffix(".srt"))
            legendar.escrever_srt(segmentos, destino)

        except Cancelado:
            return cancelado()
        except legendar.ErroLegenda as erro:
            return falhar(str(erro), erro.dica)

        idioma = legendar.nome_da_lingua(lingua)
        if tarefa.idioma == "auto":
            idioma += f" ({certeza:.0%})"
        if legenda != lingua:  # "inglês (100%) → português"
            idioma += f" → {legendar.nome_da_lingua(legenda)}"
        registro.info("[%s] Idioma: %s; %s trechos", tarefa.id, idioma, len(segmentos))
        arquivos = [str(destino)]

        # 3. a cópia do vídeo com a legenda dentro (se der errado, o .srt fica)
        if tarefa.embutir:
            self.mudar(tarefa, estado=PROCESSANDO, progresso=None,
                       detalhe="Embutindo a legenda no vídeo...")
            try:
                alvo = nome_livre(legendar.destino_embutido(video))
                # a faixa leva o idioma do texto (o traduzido, se houve tradução)
                legendar.embutir_no_video(self.ffmpeg, video, destino, alvo, legenda)
                arquivos.append(str(alvo))
            except legendar.ErroLegenda as erro:
                self.mudar(tarefa, avisos=[*tarefa.avisos, f"{erro} {erro.dica}"])

        # o idioma vai no detalhe para a tela mostrar junto do "Pronto"
        self.mudar(tarefa, estado=CONCLUIDO, progresso=1.0, detalhe=idioma,
                   arquivos=arquivos)
