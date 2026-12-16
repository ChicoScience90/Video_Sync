r"""
baixador.py — o Baixador com janela: cole o link, escolha e clique em Baixar.

Faz o mesmo que os outros scripts (vídeos, músicas em MP3, GIFs do GIPHY e vídeos
do computador que viram áudio), só que numa janela, com fila, sem precisar digitar
comandos.

Como usar:
    python baixador.py                    abre a janela

    Para mandar para quem não tem Python, gere o programa empacotado com
    "python empacotar.py" (veja o README).

Como é feito:
    interface\     a tela (HTML, CSS e JavaScript), mostrada pelo pywebview
    baixador.py    abre a janela e liga a tela ao motor (este arquivo)
    motor.py       a fila de downloads
    atualizacao.py mantém o yt-dlp em dia

Onde ficam os arquivos:
    Os downloads vão para "Downloads\Baixador" (dá para trocar nas configurações).
    Configurações e registro (o que aconteceu, para descobrir problemas) ficam em
    %LOCALAPPDATA%\Baixador.

Instalação (uma vez só):
    python -m pip install -r requirements.txt
"""

from __future__ import annotations

import argparse
import ctypes
import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import atualizacao
import baixar_video
import extrair_audio
import legendar
import motor
from atualizacao import PASTA_DO_APP


# ──────────────────────────────────────────────────────────────────────────────────────
# Configurações
# ──────────────────────────────────────────────────────────────────────────────────────

VERSAO = "1.3.0"

# no programa empacotado, os arquivos que vêm junto ficam em sys._MEIPASS
PASTA_DO_PROGRAMA = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
FERRAMENTAS       = PASTA_DO_PROGRAMA / "ferramentas"  # ffmpeg.exe e deno.exe

ARQUIVO_CONFIG   = PASTA_DO_APP / "config.json"
ARQUIVO_REGISTRO = PASTA_DO_APP / "registro.txt"

# navegadores de onde dá para usar o login (o primeiro é o que funciona melhor)
NAVEGADORES = {
    "firefox": "Firefox",
    "chrome":  "Chrome",
    "edge":    "Edge",
    "brave":   "Brave",
    "opera":   "Opera",
    "vivaldi": "Vivaldi",
}

QUALIDADES = {"", "2160", "1440", "1080", "720", "480", "360"}  # "" = a melhor

# o que aparece no "Escolher vídeos..." (lá dá para trocar para "Todos os arquivos")
EXTENSOES_AUDIO = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".wma"}
TIPOS_DE_ARQUIVO = (
    "Vídeos e áudios ({})".format(";".join(
        f"*{extensao}"
        for extensao in sorted(extrair_audio.EXTENSOES_VIDEO | EXTENSOES_AUDIO)
    )),
    "Todos os arquivos (*.*)",
)

registro = logging.getLogger("baixador")


# ──────────────────────────────────────────────────────────────────────────────────────
# Funções de apoio
# ──────────────────────────────────────────────────────────────────────────────────────

class SaidaParaORegistro(io.TextIOBase):
    """Faz o print() escrever no registro.

    O programa empacotado não tem terminal (sys.stdout é None), e qualquer print
    derrubaria o programa.
    """

    def __init__(self, nome: str) -> None:
        self._registro = logging.getLogger(nome)

    @property
    def encoding(self) -> str:
        return "utf-8"

    def writable(self) -> bool:
        return True

    def write(self, texto: str) -> int:
        if texto.strip():
            self._registro.info(texto.rstrip())
        return len(texto)


def preparar_registro() -> None:
    """Guarda o que acontece em registro.txt (e a vez anterior em registro_anterior)."""
    PASTA_DO_APP.mkdir(parents=True, exist_ok=True)
    try:
        ARQUIVO_REGISTRO.replace(PASTA_DO_APP / "registro_anterior.txt")
    except OSError:
        pass

    logging.basicConfig(
        filename=ARQUIVO_REGISTRO,
        encoding="utf-8",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if sys.stdout is None:
        sys.stdout = SaidaParaORegistro("saida")
    if sys.stderr is None:
        sys.stderr = SaidaParaORegistro("erros")


def pasta_de_downloads() -> Path:
    """A pasta Downloads do Windows, mesmo que a pessoa tenha mudado ela de lugar."""
    try:
        from ctypes import wintypes
        import uuid

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        # código que o Windows usa para a pasta Downloads (FOLDERID_Downloads)
        codigo = uuid.UUID("374DE290-123F-4565-9164-39C4925E467B")
        guid = GUID.from_buffer_copy(codigo.bytes_le)
        caminho = ctypes.c_wchar_p()

        shell32 = ctypes.windll.shell32
        if shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None,
                                        ctypes.byref(caminho)) == 0:
            try:
                return Path(caminho.value)
            finally:
                ctypes.windll.ole32.CoTaskMemFree(caminho)
    except (AttributeError, OSError, ValueError):
        pass
    return Path.home() / "Downloads"


def ler_area_de_transferencia() -> str:
    """O texto copiado (Ctrl+C) no Windows."""
    if os.name != "nt":
        return ""
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    kernel32 = ctypes.WinDLL("kernel32")
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    texto_unicode = 13  # CF_UNICODETEXT

    # outro programa pode estar usando a área de transferência agora
    for _ in range(10):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return ""

    try:
        dados = user32.GetClipboardData(texto_unicode)
        ponteiro = kernel32.GlobalLock(dados) if dados else None
        if not ponteiro:
            return ""
        try:
            return ctypes.wstring_at(ponteiro)
        finally:
            kernel32.GlobalUnlock(dados)
    finally:
        user32.CloseClipboard()


def tema_escuro() -> bool:
    """O Windows está no modo escuro? (só para a cor da janela enquanto ela abre)"""
    try:
        import winreg

        chave = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chave) as aberta:
            return winreg.QueryValueEx(aberta, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def separar_links(texto: str) -> list[str]:
    """Cada link do texto colado (podem vir vários, separados por espaço ou linha)."""
    texto = texto.replace("﻿", "")
    links = []
    for parte in texto.split():
        parte = parte.strip("\"'<>")
        # aceita "youtube.com/watch?v=..." sem o https://
        if parte and not re.match(r"[a-z][a-z0-9+.-]*://", parte, re.IGNORECASE):
            parte = "https://" + parte
        if parte:
            links.append(parte)
    return links


def parece_link(link: str) -> bool:
    return bool(re.match(r"https?://[^/\s]+\.[^/\s]+", link, re.IGNORECASE))


# ──────────────────────────────────────────────────────────────────────────────────────
# Configurações salvas (pasta, login do navegador, últimas escolhas)
# ──────────────────────────────────────────────────────────────────────────────────────

def config_padrao() -> dict:
    return {
        "pasta":            str(pasta_de_downloads() / "Baixador"),
        "navegador":        "",
        "tipo":             "video",
        "qualidade":        "",
        "formato_gif":      "gif",
        "formato_audio":    "mp3",
        # de onde foi escolhido o último vídeo do computador
        "pasta_dos_videos": str(pasta_de_downloads()),
        # aba "Legendar vídeo"
        "idioma_legenda":   "auto",
        "modelo_legenda":   "small",
        "embutir_legenda":  False,
        "traducao_legenda": "",       # "" = a legenda sai no idioma da fala
    }


def ler_config() -> dict:
    config = config_padrao()
    try:
        salva = json.loads(ARQUIVO_CONFIG.read_text("utf-8"))
    except (OSError, ValueError):
        return config

    # só aproveita o que faz sentido (o arquivo pode ter sido editado à mão): cada
    # valor precisa ser do mesmo tipo que o padrão (texto, ou sim/não no embutir)
    for chave, valor in salva.items() if isinstance(salva, dict) else []:
        if chave in config and type(valor) is type(config[chave]):
            config[chave] = valor
    if config["navegador"] not in NAVEGADORES:
        config["navegador"] = ""
    if config["qualidade"] not in QUALIDADES:
        config["qualidade"] = ""
    if config["formato_audio"] not in extrair_audio.FORMATOS:
        config["formato_audio"] = "mp3"
    if config["idioma_legenda"] not in legendar.LINGUAS:
        config["idioma_legenda"] = "auto"
    if config["modelo_legenda"] not in legendar.MODELOS:
        config["modelo_legenda"] = "small"
    if config["traducao_legenda"] not in legendar.TRADUCOES:
        config["traducao_legenda"] = ""
    return config


# o pywebview atende cada pedido da tela numa thread: sem a trava, duas opções
# mudadas quase juntas gravariam o mesmo .tmp ao mesmo tempo, e uma se perderia
_trava_da_config = threading.Lock()


def salvar_config(config: dict) -> None:
    with _trava_da_config:
        ARQUIVO_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        temporario = ARQUIVO_CONFIG.with_suffix(".tmp")
        texto = json.dumps(config, ensure_ascii=False, indent=2)
        temporario.write_text(texto, "utf-8")
        temporario.replace(ARQUIVO_CONFIG)


# ──────────────────────────────────────────────────────────────────────────────────────
# Api: o que a tela (JavaScript) pode pedir ao Python
# ──────────────────────────────────────────────────────────────────────────────────────

class Api:
    """No JavaScript, cada método vira window.pywebview.api.<nome>().

    Os atributos começam com "_" para o pywebview não os oferecer à tela. A tela só
    fala de downloads pelo número deles, nunca por caminhos de arquivo.
    """

    def __init__(self, motor_de_downloads: motor.Motor, config: dict) -> None:
        self._motor = motor_de_downloads
        self._config = config
        self._janela = None
        self._pode_fechar = False
        # aba aberta na tela: decide se o vídeo arrastado vira áudio ou legenda
        self._aba = "internet"

    # ── Começo ────────────────────────────────────────────────────────────────────────

    def iniciar(self) -> dict:
        return {
            **self._config,
            "versao":      VERSAO,
            "navegadores": NAVEGADORES,
            # para a tela dizer "baixa 464 MB" só enquanto o modelo não foi baixado
            "modelos_legenda": {
                nome: legendar.estado_do_modelo(nome) for nome in legendar.MODELOS
            },
            # idem para os tradutores ("baixa 63 MB" na opção da tradução)
            "tradutores": {
                lingua: legendar.estado_do_tradutor(lingua)
                for lingua in legendar.TRADUTORES
            },
        }

    def versoes(self) -> dict:
        return {"app": VERSAO, "yt_dlp": atualizacao.versao_em_uso()}

    # ── Downloads ─────────────────────────────────────────────────────────────────────

    def adicionar(self, pedido: dict) -> dict:
        """Põe na fila cada link colado. Devolve {"ids": [...]} ou {"erro": "..."}."""
        links = separar_links(str(pedido.get("links") or ""))
        if not links:
            return {"erro": "Cole um link primeiro."}
        for link in links:
            if not parece_link(link):
                return {"erro": f"Isso não parece um link: {link}"}

        trecho = None
        if pedido.get("trecho"):
            inicio = str(pedido.get("inicio") or "").strip()
            fim = str(pedido.get("fim") or "").strip()
            if not inicio and not fim:
                return {"erro": "Diga onde o trecho começa, termina ou os dois."}
            try:
                trecho = baixar_video.ler_trecho(f"{inicio}-{fim}")
            except argparse.ArgumentTypeError as erro:
                return {"erro": motor.maiuscula(str(erro)) + "."}

        qualidade = str(pedido.get("qualidade") or "")
        tipo_pedido = "audio" if pedido.get("tipo") == "audio" else "video"
        formato_gif = "mp4" if pedido.get("formato_gif") == "mp4" else "gif"

        ids = []
        for link in links:
            # link do GIPHY é sempre GIF, mesmo colado junto com vídeos
            tipo = "gif" if motor.eh_do_giphy(link) else tipo_pedido
            tarefa = self._motor.adicionar(
                url=link,
                tipo=tipo,
                pasta=self._config["pasta"],
                qualidade=int(qualidade) if tipo == "video" and qualidade else None,
                trecho=trecho if tipo != "gif" else None,
                playlist=bool(pedido.get("playlist")) and tipo != "gif",
                formato_gif=formato_gif,
            )
            ids.append(tarefa.id)
        return {"ids": ids}

    def estado(self, versao: int = -1) -> dict:
        """A lista de downloads, só se algo mudou desde a "versao" que a tela tem."""
        atual, tarefas = self._motor.estado()
        if versao == atual:
            return {"versao": atual}
        return {"versao": atual, "tarefas": tarefas}

    def cancelar(self, id_tarefa: int) -> None:
        self._motor.cancelar(int(id_tarefa))

    def remover(self, id_tarefa: int) -> None:
        self._motor.remover(int(id_tarefa))

    def tentar_de_novo(self, id_tarefa: int) -> None:
        self._motor.tentar_de_novo(int(id_tarefa))

    def limpar_terminados(self) -> None:
        self._motor.limpar_terminadas()

    # ── Vídeos do computador (viram áudio ou ganham legenda) ──────────────────────────

    def definir_aba(self, aba: str) -> None:
        """A tela avisa a cada troca de aba."""
        if aba in ("internet", "computador", "legenda"):
            self._aba = aba

    def escolher_videos(self) -> dict:
        """Abre o "Abrir arquivo" do Windows; os vídeos escolhidos entram na fila.

        Na aba de legendas eles ganham legenda; nas outras, viram áudio.
        """
        import webview

        inicial = Path(self._config["pasta_dos_videos"])
        if not inicial.is_dir():
            inicial = pasta_de_downloads()

        escolhidos = self._janela.create_file_dialog(
            webview.FileDialog.OPEN,
            directory=str(inicial),
            allow_multiple=True,
            file_types=TIPOS_DE_ARQUIVO,
        )
        if isinstance(escolhidos, str):
            escolhidos = [escolhidos]
        if not escolhidos:
            return {"ids": []}

        # da próxima vez, o diálogo já abre nessa pasta
        self._config["pasta_dos_videos"] = str(Path(escolhidos[0]).parent)
        salvar_config(self._config)
        return {"ids": self._adicionar_locais(list(escolhidos))}

    def miniatura(self, id_tarefa: int) -> str:
        """O quadro do vídeo do computador (a tela pede uma vez para cada vídeo)."""
        return self._motor.miniatura_local(int(id_tarefa))

    def _adicionar_locais(self, caminhos: list[str]) -> list[int]:
        """Põe cada vídeo na fila (uma pasta vale pelos vídeos que tem dentro).

        Na aba de legendas, cada um ganha legenda; nas outras, vira áudio.
        """
        videos, _ = extrair_audio.listar_videos(caminhos)
        config = self._config
        if self._aba == "legenda":
            pedido = {
                "tipo":           "legendar",
                "idioma":         config["idioma_legenda"],
                "modelo_whisper": config["modelo_legenda"],
                "embutir":        config["embutir_legenda"],
                "traducao":       config["traducao_legenda"],
            }
        else:
            pedido = {"tipo": "converter", "formato_audio": config["formato_audio"]}

        ids = []
        for video in videos:
            tarefa = self._motor.adicionar(
                url="", pasta=config["pasta"], video_local=str(video), **pedido
            )
            ids.append(tarefa.id)
        return ids

    def _ao_carregar(self) -> None:
        """Quando a tela termina de abrir: passa a aceitar vídeos arrastados."""
        from webview.dom import DOMEventHandler

        # só com o "soltar" tratado aqui o pywebview diz o caminho de cada arquivo
        try:
            self._janela.dom.document.events.drop += DOMEventHandler(
                self._ao_soltar, prevent_default=True
            )
        except Exception:
            registro.exception("Arrastar arquivos para a janela não vai funcionar")

    def _ao_soltar(self, evento: dict) -> None:
        """Arquivos arrastados para a janela, como no "Escolher".

        Na aba de legendas eles ganham legenda; nas outras, viram áudio.
        """
        arquivos = (evento.get("dataTransfer") or {}).get("files") or []
        if not arquivos:
            return  # foi um link arrastado: a tela cuida dele

        caminhos = [a.get("pywebviewFullPath") for a in arquivos]
        quantidade = len(self._adicionar_locais([c for c in caminhos if c]))
        if self._aba == "legenda":
            self._janela.evaluate_js(f"aoAdicionarLegendas({quantidade})")
        else:
            formato = json.dumps(self._config["formato_audio"].upper())
            self._janela.evaluate_js(f"aoAdicionarConversoes({quantidade}, {formato})")

    # ── Arquivos e pastas ─────────────────────────────────────────────────────────────

    def abrir(self, id_tarefa: int) -> None:
        """Abre o arquivo baixado (ou a pasta, quando foi uma playlist)."""
        arquivos = [Path(a) for a in self._motor.arquivos(int(id_tarefa))]
        if len(arquivos) == 1 and arquivos[0].exists():
            os.startfile(arquivos[0])
        elif arquivos and arquivos[0].parent.exists():
            os.startfile(arquivos[0].parent)

    def mostrar_na_pasta(self, id_tarefa: int) -> None:
        """Abre a pasta com o arquivo já selecionado."""
        arquivos = [Path(a) for a in self._motor.arquivos(int(id_tarefa))]
        if arquivos and arquivos[-1].exists():
            subprocess.Popen(f'explorer /select,"{arquivos[-1]}"')
        elif arquivos and arquivos[-1].parent.exists():
            os.startfile(arquivos[-1].parent)

    def abrir_pasta(self) -> None:
        pasta = Path(self._config["pasta"])
        pasta.mkdir(parents=True, exist_ok=True)
        os.startfile(pasta)

    def abrir_registro(self) -> None:
        if ARQUIVO_REGISTRO.exists():
            os.startfile(ARQUIVO_REGISTRO)

    def escolher_pasta(self) -> dict:
        import webview

        # o diálogo abre na pasta atual (ou na primeira que já existir acima dela)
        inicial = Path(self._config["pasta"])
        while not inicial.exists() and inicial.parent != inicial:
            inicial = inicial.parent

        escolhida = self._janela.create_file_dialog(
            webview.FileDialog.FOLDER, directory=str(inicial)
        )
        if isinstance(escolhida, str):
            escolhida = [escolhida]
        if escolhida:
            self._config["pasta"] = str(escolhida[0])
            salvar_config(self._config)
        return {"pasta": self._config["pasta"]}

    def colar(self) -> str:
        return ler_area_de_transferencia()

    # ── Preferências ──────────────────────────────────────────────────────────────────

    def salvar_preferencias(self, preferencias: dict) -> None:
        """Lembra as últimas escolhas (tipo, qualidade, formatos, navegador...)."""
        valores_aceitos = {
            "tipo":             {"video", "audio"},
            "qualidade":        QUALIDADES,
            "formato_gif":      {"gif", "mp4"},
            "formato_audio":    set(extrair_audio.FORMATOS),
            "navegador":        {"", *NAVEGADORES},
            "idioma_legenda":   set(legendar.LINGUAS),
            "modelo_legenda":   set(legendar.MODELOS),
            "traducao_legenda": set(legendar.TRADUCOES),
        }
        for chave, aceitos in valores_aceitos.items():
            valor = preferencias.get(chave)
            if isinstance(valor, str) and valor in aceitos:
                self._config[chave] = valor
        if isinstance(preferencias.get("embutir_legenda"), bool):
            self._config["embutir_legenda"] = preferencias["embutir_legenda"]

        self._motor.navegador = self._config["navegador"] or None
        salvar_config(self._config)

    # ── Atualização do yt-dlp ─────────────────────────────────────────────────────────

    def buscar_atualizacao(self) -> dict:
        return {"nova": atualizacao.versao_nova()}

    def atualizar(self) -> dict:
        try:
            return atualizacao.atualizar()
        except atualizacao.ErroAtualizacao as erro:
            return {"erro": motor.maiuscula(str(erro))}

    # ── Fechar ────────────────────────────────────────────────────────────────────────

    def sair(self) -> None:
        self._pode_fechar = True
        self._motor.cancelar_tudo()
        self._janela.destroy()

    def reabrir(self) -> None:
        """Fecha e abre o programa de novo (para usar o yt-dlp atualizado)."""
        if atualizacao.empacotado():
            comando = [sys.executable]
        else:
            comando = [sys.executable, str(Path(__file__).resolve())]
        subprocess.Popen(comando, cwd=str(Path.home()))
        self.sair()

    def _ao_fechar(self) -> bool:
        """Chamada quando clicam no X da janela. False = não fecha ainda."""
        if self._pode_fechar or not self._motor.ocupado():
            self._motor.cancelar_tudo()
            return True

        # tem download em andamento: a tela pergunta se quer mesmo fechar
        threading.Thread(
            target=self._janela.evaluate_js, args=("confirmarSaida()",), daemon=True
        ).start()
        return False


# ──────────────────────────────────────────────────────────────────────────────────────
# Janela
# ──────────────────────────────────────────────────────────────────────────────────────

def encontrar_ferramentas() -> tuple[str | None, str | None]:
    """O ffmpeg e o deno. No programa empacotado eles vêm na pasta ferramentas."""
    if atualizacao.empacotado():
        ffmpeg = FERRAMENTAS / "ffmpeg.exe"
        deno = FERRAMENTAS / "deno.exe"
        return (
            str(ffmpeg) if ffmpeg.exists() else None,
            str(deno) if deno.exists() else None,
        )
    # rodando pelo Python, usa os do pip (o deno o yt-dlp encontra sozinho)
    return baixar_video.encontrar_ffmpeg(), None


def mostrar_erro_fatal(mensagem: str) -> None:
    registro.error(mensagem)
    try:
        ctypes.windll.user32.MessageBoxW(None, mensagem, "Baixador", 0x10)
    except (AttributeError, OSError):
        print(mensagem, file=sys.stderr)


def main() -> int:
    preparar_registro()
    registro.info("Baixador %s abrindo (Python %s)", VERSAO, sys.version.split()[0])
    atualizacao.usar_versao_baixada()

    try:
        import webview
    except ImportError:
        print("Falta o pywebview. Instale com:\n"
              "  python -m pip install -r requirements.txt", file=sys.stderr)
        return 1

    ffmpeg, deno = encontrar_ferramentas()
    if not ffmpeg:
        registro.warning("ffmpeg não encontrado: sem MP3, trechos e capas")

    config = ler_config()
    motor_de_downloads = motor.Motor(ffmpeg, deno)
    motor_de_downloads.navegador = config["navegador"] or None
    api = Api(motor_de_downloads, config)

    janela = webview.create_window(
        "Baixador",
        url="interface/index.html",
        js_api=api,
        width=860,
        height=780,
        min_size=(620, 600),
        background_color="#0f1115" if tema_escuro() else "#f4f5f7",
    )
    api._janela = janela
    janela.events.loaded += api._ao_carregar
    janela.events.closing += api._ao_fechar

    depurar = os.environ.get("BAIXADOR_DEPURAR") == "1"
    try:
        webview.start(gui="edgechromium", debug=depurar)
    except Exception:
        registro.exception("A janela não abriu")
        mostrar_erro_fatal(
            "Não consegui abrir a janela do Baixador.\n\n"
            "Ele precisa do Microsoft Edge WebView2, que já vem no Windows 11. "
            "No Windows 10, instale pelo site da Microsoft: procure por "
            "\"WebView2 Runtime\" e baixe o \"Evergreen Bootstrapper\"."
        )
        return 1

    # a janela fechou: dá um tempinho para os downloads cancelados apagarem os restos
    motor_de_downloads.cancelar_tudo()
    motor_de_downloads.esperar(5)
    registro.info("Baixador fechado")
    return 0


if __name__ == "__main__":
    sys.exit(main())
