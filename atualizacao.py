r"""
atualizacao.py — mantém o yt-dlp em dia no aplicativo com janela (baixador.py).

Os sites mudam o tempo todo e o yt-dlp lança versões novas para acompanhar: quando um
download começa a falhar do nada, quase sempre atualizar resolve.

Como funciona:
    Rodando pelo Python (python baixador.py), a atualização é feita pelo pip, igual
    ao "python baixar_video.py --atualizar".

    No programa empacotado (Baixador.exe) não existe pip. A versão nova é baixada do
    PyPI (o site oficial dos pacotes do Python), conferida e guardada em
    %LOCALAPPDATA%\Baixador\pacotes. Ao abrir, o programa usa essa versão no lugar
    da que veio junto com ele, se ela for mais nova.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path


# ──────────────────────────────────────────────────────────────────────────────────────
# Configurações
# ──────────────────────────────────────────────────────────────────────────────────────

# pasta do programa no computador de quem usa (configurações, registro, atualizações)
PASTA_DO_APP  = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Baixador"
PASTA_PACOTES = PASTA_DO_APP / "pacotes"

PYPI        = "https://pypi.org/pypi/{pacote}/json"
PYPI_VERSAO = "https://pypi.org/pypi/{pacote}/{versao}/json"
AGENTE      = "Baixador (atualizador do yt-dlp)"

# cada versão do yt-dlp pede uma versão exata do yt-dlp-ejs (o que resolve as
# proteções do YouTube); a exigência fica escrita dentro do pacote
EXIGENCIA_DO_EJS = re.compile(
    r"^Requires-Dist:\s*yt-dlp-ejs\s*==\s*([\w.]+)", re.MULTILINE | re.IGNORECASE
)

registro = logging.getLogger("baixador")
_trava_do_import = threading.Lock()


class ErroAtualizacao(Exception):
    """Erro com a mensagem já pronta para mostrar."""


# ──────────────────────────────────────────────────────────────────────────────────────
# Versões
# ──────────────────────────────────────────────────────────────────────────────────────

def empacotado() -> bool:
    """True no Baixador.exe, False rodando pelo Python."""
    return bool(getattr(sys, "frozen", False))


def numeros(versao: str) -> tuple[int, ...]:
    """'2026.12.06' -> (2026, 12, 6), para comparar versões."""
    return tuple(int(numero) for numero in re.findall(r"\d+", versao))


def versao_na_pasta(pasta: Path) -> str | None:
    """Versão do yt-dlp guardada numa pasta (lida da ficha do pacote, sem importar)."""
    for pacote in importlib.metadata.distributions(name="yt-dlp", path=[str(pasta)]):
        return pacote.version
    return None


def usar_versao_baixada() -> None:
    """Põe a versão atualizada na frente da que veio junto com o programa.

    Precisa ser chamada ao abrir o programa, antes de qualquer import do yt-dlp.
    """
    if not empacotado() or not (PASTA_PACOTES / "yt_dlp").is_dir():
        return

    baixada  = versao_na_pasta(PASTA_PACOTES)
    embutida = versao_na_pasta(Path(sys._MEIPASS))
    if baixada and (not embutida or numeros(baixada) > numeros(embutida)):
        sys.path.insert(0, str(PASTA_PACOTES))
        registro.info("Usando o yt-dlp %s, baixado por uma atualização", baixada)
    else:
        # o programa novo já veio com um yt-dlp igual ou mais novo
        shutil.rmtree(PASTA_PACOTES, ignore_errors=True)


def importar_yt_dlp():
    """Importa o yt-dlp. Se a versão baixada não abrir, volta para a que veio junto."""
    with _trava_do_import:
        try:
            import yt_dlp

            return yt_dlp
        except Exception:
            if str(PASTA_PACOTES) not in sys.path:
                raise
            registro.exception("O yt-dlp atualizado não abriu; usando o que veio junto")

        # esquece a versão com problema e importa a que veio no programa
        sys.path.remove(str(PASTA_PACOTES))
        for modulo in list(sys.modules):
            if modulo.split(".")[0] in ("yt_dlp", "yt_dlp_ejs"):
                del sys.modules[modulo]
        importlib.invalidate_caches()
        shutil.rmtree(PASTA_PACOTES, ignore_errors=True)

        import yt_dlp

        return yt_dlp


def versao_em_uso() -> str:
    importar_yt_dlp()
    from yt_dlp.version import __version__

    return __version__


# ──────────────────────────────────────────────────────────────────────────────────────
# Conversa com o PyPI
# ──────────────────────────────────────────────────────────────────────────────────────

def baixar(url: str) -> bytes:
    pedido = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(pedido, timeout=60) as resposta:
        return resposta.read()


def ficha_no_pypi(pacote: str, versao: str | None = None) -> dict:
    """Os dados de um pacote no PyPI (versão mais nova, arquivos para baixar...)."""
    if versao:
        url = PYPI_VERSAO.format(pacote=pacote, versao=versao)
    else:
        url = PYPI.format(pacote=pacote)
    return json.loads(baixar(url))


def versao_nova() -> str | None:
    """A versão mais nova do yt-dlp, se for mais nova que a em uso.

    Devolve None se já está em dia ou se não deu para ver (sem internet, por exemplo):
    é só uma consulta ao abrir o programa, não vale mostrar erro.
    """
    try:
        nova = ficha_no_pypi("yt-dlp")["info"]["version"]
    except (OSError, ValueError, KeyError) as erro:
        registro.info("Não deu para ver se há yt-dlp novo: %s", erro)
        return None
    return nova if numeros(nova) > numeros(versao_em_uso()) else None


def baixar_pacote(ficha: dict) -> bytes:
    """Baixa o pacote pronto (.whl) e confere se chegou igual ao publicado no PyPI."""
    for arquivo in ficha["urls"]:
        if arquivo["packagetype"] != "bdist_wheel":
            continue
        if not arquivo["filename"].endswith("-none-any.whl"):
            continue

        conteudo = baixar(arquivo["url"])
        if hashlib.sha256(conteudo).hexdigest() != arquivo["digests"]["sha256"]:
            raise ErroAtualizacao("o arquivo chegou corrompido. Tente de novo.")
        return conteudo

    nome = ficha["info"]["name"]
    raise ErroAtualizacao(f"o PyPI não tem o pacote pronto do {nome}.")


def ejs_exigido(pacote_yt_dlp: bytes) -> str | None:
    """Lê dentro do pacote do yt-dlp qual versão do yt-dlp-ejs ele pede."""
    with zipfile.ZipFile(io.BytesIO(pacote_yt_dlp)) as arquivo_zip:
        for nome in arquivo_zip.namelist():
            if nome.endswith(".dist-info/METADATA"):
                ficha = arquivo_zip.read(nome).decode("utf-8", "replace")
                if exigencia := EXIGENCIA_DO_EJS.search(ficha):
                    return exigencia[1]
    return None


def extrair(pacote: bytes, destino: Path) -> None:
    """Extrai o código e a ficha do pacote (o .whl é um zip).

    A pasta ".data" fica de fora: ela traz manual e atalhos para o terminal, que o
    programa não usa.
    """
    with zipfile.ZipFile(io.BytesIO(pacote)) as arquivo_zip:
        raiz = destino.resolve()
        nomes = [
            nome for nome in arquivo_zip.namelist()
            if not nome.split("/")[0].endswith(".data")
        ]
        for nome in nomes:
            # um pacote honesto nunca tem arquivos fora da própria pasta
            if not (raiz / nome).resolve().is_relative_to(raiz):
                raise ErroAtualizacao("o pacote baixado é estranho; nada foi mudado.")
        arquivo_zip.extractall(destino, members=nomes)


# ──────────────────────────────────────────────────────────────────────────────────────
# Atualizar
# ──────────────────────────────────────────────────────────────────────────────────────

def atualizar() -> dict:
    """Atualiza o yt-dlp.

    Devolve {"versao": versão mais nova, "mudou": se há versão nova instalada}. A
    versão nova só passa a valer quando o programa é aberto de novo, então "mudou"
    quer dizer "precisa reabrir". Erros: ErroAtualizacao.
    """
    try:
        if empacotado():
            return _atualizar_empacotado()
        return _atualizar_com_pip()
    except (urllib.error.URLError, TimeoutError, ConnectionError) as erro:
        registro.info("Erro de conexão ao atualizar: %s", erro)
        raise ErroAtualizacao(
            "não consegui falar com o PyPI. Confira a sua conexão com a internet."
        ) from erro
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as erro:
        registro.exception("Erro ao atualizar")
        raise ErroAtualizacao(f"não deu para atualizar ({erro}).") from erro


def _atualizar_empacotado() -> dict:
    ficha = ficha_no_pypi("yt-dlp")
    nova = ficha["info"]["version"]
    if numeros(nova) <= numeros(versao_em_uso()):
        return {"versao": nova, "mudou": False}

    # já foi baixada antes e só falta reabrir o programa
    if numeros(versao_na_pasta(PASTA_PACOTES) or "0") == numeros(nova):
        return {"versao": nova, "mudou": True}

    registro.info("Atualizando o yt-dlp para %s", nova)
    pacote = baixar_pacote(ficha)
    pacote_ejs = baixar_pacote(ficha_no_pypi("yt-dlp-ejs", ejs_exigido(pacote)))

    # monta a pasta nova ao lado e só troca no fim: se algo falhar no meio, a
    # versão que estava funcionando continua lá
    nova_pasta  = PASTA_DO_APP / "pacotes.novo"
    pasta_velha = PASTA_DO_APP / "pacotes.velho"
    shutil.rmtree(nova_pasta, ignore_errors=True)
    shutil.rmtree(pasta_velha, ignore_errors=True)

    extrair(pacote, nova_pasta)
    extrair(pacote_ejs, nova_pasta)

    if PASTA_PACOTES.exists():
        PASTA_PACOTES.rename(pasta_velha)
    nova_pasta.rename(PASTA_PACOTES)
    shutil.rmtree(pasta_velha, ignore_errors=True)
    return {"versao": nova, "mudou": True}


def _atualizar_com_pip() -> dict:
    from baixar_video import PACOTES

    em_uso = versao_em_uso()
    comando = [sys.executable, "-m", "pip", "install", "-U", *PACOTES]
    sem_janela = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

    resultado = subprocess.run(
        comando, capture_output=True, text=True, errors="replace",
        creationflags=sem_janela,
    )
    registro.info("pip:\n%s%s", resultado.stdout, resultado.stderr)
    if resultado.returncode != 0:
        raise ErroAtualizacao("o pip não conseguiu atualizar (os detalhes estão no "
                              "registro).")

    # lê do disco a versão que o pip deixou instalada
    depois = importlib.metadata.version("yt-dlp")
    return {"versao": depois, "mudou": numeros(depois) > numeros(em_uso)}
