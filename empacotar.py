r"""
empacotar.py — gera o Baixador.zip, o programa pronto para mandar para os amigos.

Quem recebe só precisa extrair o zip e abrir o Baixador.exe: não precisa instalar
Python nem nada, porque o ffmpeg e o deno vão junto.

Como usar:
    python -m pip install -r requirements.txt pyinstaller
    python empacotar.py

O resultado:
    dist\Baixador\        o programa (teste abrindo o Baixador.exe daqui)
    dist\Baixador.zip     o mesmo, compactado, para mandar

Para lançar uma versão nova:
    Mude VERSAO no baixador.py, rode este script de novo e mande o zip novo. Quem já
    tinha o programa apaga a pasta velha e extrai a nova no lugar: os downloads e as
    configurações ficam em outras pastas, então nada se perde.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import sysconfig
import zipfile
from pathlib import Path


# ──────────────────────────────────────────────────────────────────────────────────────
# Configurações
# ──────────────────────────────────────────────────────────────────────────────────────

PROJETO     = Path(__file__).resolve().parent
CONSTRUCAO  = PROJETO / "build"      # arquivos de trabalho (pode apagar)
SAIDA       = PROJETO / "dist"
NOME        = "Baixador"
FERRAMENTAS = CONSTRUCAO / "ferramentas"

# O que não precisa ir junto (deixa o programa menor). O imageio_ffmpeg traria uma
# segunda cópia do ffmpeg (100 MB): o programa empacotado usa a da pasta ferramentas.
# O av (PyAV, 78 MB) também é um ffmpeg: o faster-whisper o usaria para ler o áudio,
# mas o legendar.py lê com o ffmpeg da pasta ferramentas (veja importar_whisper).
# O hf_xet (10 MB) acelera downloads do Hugging Face, mas o modelo de legendas é
# baixado pelo próprio legendar.py.
DEIXAR_DE_FORA = [
    "imageio_ffmpeg", "av", "hf_xet",
    "tkinter", "unittest", "pydoc", "test", "lib2to3",
]

LEIA_ME = """\
BAIXADOR — vídeos, músicas e GIFs                                   versão {versao}

COMO ABRIR
  1. Extraia o zip: botão direito nele > "Extrair tudo...".
     (Não abra direto de dentro do zip, senão não funciona.)
  2. Entre na pasta Baixador e dê dois cliques em Baixador.exe.
  3. Se aparecer "O Windows protegeu o computador", clique em "Mais informações" e
     depois em "Executar assim mesmo". Isso acontece com todo programa novo que não
     tem assinatura digital paga, e só precisa fazer uma vez.

  Dica: botão direito no Baixador.exe > "Mostrar mais opções" > "Enviar para" >
  "Área de trabalho (criar atalho)", para abrir mais fácil da próxima vez.

COMO USAR
  Copie o link do vídeo (YouTube, Instagram, TikTok, X, Facebook, GIPHY e muitos
  outros), clique em "Colar" e depois em "Baixar". Os arquivos vão para a pasta
  Downloads\\Baixador (dá para trocar nas configurações, no botão de ajustes).

  Para tirar o áudio de um vídeo que já está no computador, arraste o vídeo para a
  janela (ou use a aba "Converter em áudio" > "Escolher vídeos..."). Ele vira MP3,
  ou o formato escolhido, na mesma pasta dos downloads.

COMO LEGENDAR
  Abra a aba "Legendar vídeo" e arraste o vídeo para a janela. A fala vira legenda
  num arquivo .srt ao lado do vídeo, com o mesmo nome (o VLC e outros players
  mostram sozinhos). Marque "Embutir no vídeo" para ganhar também uma cópia do
  vídeo com a legenda dentro.

  Na primeira vez, o programa baixa o modelo de transcrição (464 MB, uma vez só).
  Depois, tudo é feito no seu computador, sem internet. A transcrição leva mais ou
  menos o tempo do vídeo e usa cerca de 1 GB de memória.

  Para a legenda sair traduzida (um vídeo em inglês com legenda em português, por
  exemplo), escolha o idioma em "Legenda em". Para português e espanhol, o programa
  baixa um tradutor na primeira vez (63 MB ou 83 MB); para inglês, não baixa nada.

SE ALGUM SITE PARAR DE FUNCIONAR
  Clique em "Atualizar", no rodapé da janela, e abra o programa de novo.

VERSÃO NOVA DO BAIXADOR
  Apague esta pasta e extraia a nova no lugar. Seus downloads e configurações não
  ficam aqui dentro, então nada se perde.

Baixe só o que você tem direito de baixar.
"""

# informações que aparecem em Propriedades > Detalhes do Baixador.exe
FICHA_DO_EXE = """\
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={numeros}, prodvers={numeros}, mask=0x3f, flags=0x0,
    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0),
  ),
  kids=[
    StringFileInfo([StringTable("041604B0", [
      StringStruct("FileDescription", "Baixador de vídeos, músicas e GIFs"),
      StringStruct("FileVersion", "{versao}"),
      StringStruct("InternalName", "{nome}"),
      StringStruct("OriginalFilename", "{nome}.exe"),
      StringStruct("ProductName", "{nome}"),
      StringStruct("ProductVersion", "{versao}"),
    ])]),
    VarFileInfo([VarStruct("Translation", [0x0416, 1200])]),
  ],
)
"""


# ──────────────────────────────────────────────────────────────────────────────────────
# Passos
# ──────────────────────────────────────────────────────────────────────────────────────

def ler_versao() -> str:
    """A VERSAO escrita no baixador.py."""
    texto = (PROJETO / "baixador.py").read_text("utf-8")
    return re.search(r'^VERSAO = "([\d.]+)"', texto, re.MULTILINE)[1]


def encontrar_deno() -> Path | None:
    """O deno que o pip instalou junto com o yt-dlp."""
    exe = sysconfig.get_config_var("EXE") or ""
    candidatos = [
        Path(sysconfig.get_path("scripts")) / f"deno{exe}",
        shutil.which("deno"),
    ]
    for candidato in candidatos:
        if candidato and Path(candidato).is_file():
            return Path(candidato)
    return None


def copiar_se_mudou(origem: Path, destino: Path) -> None:
    """Copia só se for diferente (são arquivos grandes, de ~100 MB cada)."""
    if destino.exists():
        a, b = origem.stat(), destino.stat()
        if a.st_size == b.st_size and int(a.st_mtime) == int(b.st_mtime):
            return
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(origem, destino)


def preparar_ferramentas() -> None:
    """Junta o ffmpeg.exe e o deno.exe numa pasta, com esses nomes."""
    import imageio_ffmpeg

    ffmpeg = Path(imageio_ffmpeg.get_ffmpeg_exe())
    deno = encontrar_deno()
    if not deno:
        sys.exit("Não achei o deno. Instale com: python -m pip install -r "
                 "requirements.txt")

    print(f"  ffmpeg: {ffmpeg}")
    print(f"  deno:   {deno}")
    copiar_se_mudou(ffmpeg, FERRAMENTAS / "ffmpeg.exe")
    copiar_se_mudou(deno, FERRAMENTAS / "deno.exe")


def rodar_pyinstaller(versao: str) -> None:
    import PyInstaller.__main__

    numeros = tuple(int(n) for n in versao.split(".")) + (0,) * 4
    ficha = CONSTRUCAO / "ficha_do_exe.txt"
    ficha.write_text(
        FICHA_DO_EXE.format(numeros=numeros[:4], versao=versao, nome=NOME), "utf-8"
    )

    argumentos = [
        str(PROJETO / "baixador.py"),
        "--name", NOME,
        "--onedir",       # uma pasta (abre mais rápido e o antivírus implica menos)
        "--windowed",     # sem a janela preta do terminal
        "--noconfirm",
        "--clean",
        "--icon", str(PROJETO / "interface" / "icone.ico"),
        "--version-file", str(ficha),
        "--add-data", f"{PROJETO / 'interface'}{os.pathsep}interface",
        "--add-data", f"{FERRAMENTAS}{os.pathsep}ferramentas",
        # corrige o caminho do Python.Runtime.dll do pythonnet em qualquer pasta
        "--runtime-hook", str(PROJETO / "hook_pythonnet.py"),
        # a ficha do yt-dlp diz a versão que veio junto (veja atualizacao.py)
        "--copy-metadata", "yt-dlp",
        # o modelo do VAD (silero_vad_v6.onnx), que pula os trechos sem fala nas
        # legendas: é um arquivo de dados, que o PyInstaller não acha sozinho
        "--collect-data", "faster_whisper",
        "--distpath", str(SAIDA),
        "--workpath", str(CONSTRUCAO / "pyinstaller"),
        "--specpath", str(CONSTRUCAO),
    ]
    for modulo in DEIXAR_DE_FORA:
        argumentos += ["--exclude-module", modulo]

    PyInstaller.__main__.run(argumentos)


def escrever_leia_me(versao: str) -> None:
    pasta = SAIDA / NOME
    (pasta / "LEIA-ME.txt").write_text(LEIA_ME.format(versao=versao), "utf-8-sig")


def compactar() -> Path:
    """dist\\Baixador -> dist\\Baixador.zip (com a pasta Baixador dentro)."""
    pasta = SAIDA / NOME
    destino = SAIDA / f"{NOME}.zip"
    destino.unlink(missing_ok=True)

    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zip_:
        for arquivo in sorted(pasta.rglob("*")):
            if arquivo.is_file():
                zip_.write(arquivo, Path(NOME) / arquivo.relative_to(pasta))
    return destino


def tamanho_em_mb(caminho: Path) -> float:
    if caminho.is_file():
        return caminho.stat().st_size / 1024**2
    return sum(f.stat().st_size for f in caminho.rglob("*") if f.is_file()) / 1024**2


# ──────────────────────────────────────────────────────────────────────────────────────
# Começo
# ──────────────────────────────────────────────────────────────────────────────────────

def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("Falta o PyInstaller. Instale com:\n"
              "  python -m pip install pyinstaller", file=sys.stderr)
        return 1

    versao = ler_versao()
    print(f"Empacotando o {NOME} {versao}\n")

    print("1/4 Juntando o ffmpeg e o deno...")
    preparar_ferramentas()

    print("\n2/4 Montando o programa (demora alguns minutos)...")
    rodar_pyinstaller(versao)

    print("\n3/4 Escrevendo o LEIA-ME...")
    escrever_leia_me(versao)

    print("4/4 Compactando...")
    zip_pronto = compactar()

    print(f"\nPronto!\n"
          f"  Programa: {SAIDA / NOME} ({tamanho_em_mb(SAIDA / NOME):.0f} MB)\n"
          f"  Para mandar: {zip_pronto} ({tamanho_em_mb(zip_pronto):.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
