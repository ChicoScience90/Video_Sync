"""Testes das tarefas do motor.py (legenda e downloads) e do baixador.py."""

from __future__ import annotations

import http.server
import importlib.util
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import baixador
import baixar_video
import extrair_audio
import legendar
import motor
from legendar import ErroLegenda, Segmento

TEM_YT_DLP = importlib.util.find_spec("yt_dlp") is not None
FFMPEG = baixar_video.encontrar_ffmpeg()


def tarefa_de_legenda(**campos) -> motor.Tarefa:
    pedido = {"id": 1, "url": "", "tipo": "legendar", "pasta": "",
              "video_local": "C:/videos/viagem.mp4"}
    return motor.Tarefa(**{**pedido, **campos})


def motor_sem_fila(ffmpeg: str | None = None) -> motor.Motor:
    """Um Motor sem chamar o __init__, que abriria a thread da fila."""
    m = motor.Motor.__new__(motor.Motor)
    m.ffmpeg, m.deno, m.navegador = ffmpeg, None, None
    m.versao, m._trava = 0, threading.RLock()
    return m


def sem_traducao(transcrever):
    """Um legendar_audio de mentira que só transcreve (a legenda sai no idioma da
    fala), a partir de um transcrever(modelo, audio, idioma, ao_progredir)."""
    def legendar_audio(modelo, audio, idioma, traducao, tradutor, ao_transcrever,
                       ao_traduzir):
        segmentos, lingua, certeza = transcrever(modelo, audio, idioma, ao_transcrever)
        return segmentos, lingua, certeza, lingua

    return legendar_audio


# ──────────────────────────────────────────────────────────────────────────────────────
# Tarefa
# ──────────────────────────────────────────────────────────────────────────────────────

class TestTarefa(unittest.TestCase):
    def test_resumo(self):
        casos = [
            ({}, "Legendas (SRT)"),
            ({"embutir": True}, "Legendas embutidas no vídeo"),
            ({"idioma": "pt"}, "Legendas (SRT) · português"),
            ({"modelo_whisper": "medium"}, "Legendas (SRT) · mais precisa"),
            ({"traducao": "pt"}, "Legendas (SRT) · em português"),
        ]
        for campos, esperado in casos:
            with self.subTest(campos=campos):
                self.assertEqual(tarefa_de_legenda(**campos).resumo(), esperado)

    def test_para_janela(self):
        janela = tarefa_de_legenda().para_janela()
        self.assertEqual(janela["titulo"], "viagem.mp4")  # o nome desde a fila
        self.assertEqual(janela["site"], "Do computador")
        self.assertEqual(janela["formato"], "srt")
        self.assertEqual(janela["url"], "C:/videos/viagem.mp4")

    def test_tentar_de_novo_guarda_as_opcoes(self):
        for campo in ("idioma", "embutir", "modelo_whisper", "traducao"):
            self.assertIn(campo, motor.CAMPOS_DO_PEDIDO)


# ──────────────────────────────────────────────────────────────────────────────────────
# Motor._legendar (com o legendar.py de mentira: nada é baixado nem transcrito)
# ──────────────────────────────────────────────────────────────────────────────────────

class TestMotorLegendar(unittest.TestCase):
    def setUp(self):
        self._temporaria = tempfile.TemporaryDirectory()
        self.pasta = Path(self._temporaria.name)
        self.video = self.pasta / "viagem.mp4"
        self.video.write_bytes(b"video")

        analise = mock.Mock(abriu=True, codec="aac", duracao=10.0, capa=None)
        trocas = [
            mock.patch.object(motor.extrair_audio, "analisar", return_value=analise),
            mock.patch.object(motor, "miniatura_do_video", return_value=""),
            mock.patch.object(legendar, "modelo_pronto", return_value=True),
            mock.patch.object(legendar, "abrir_modelo", return_value=object()),
            mock.patch.object(legendar, "ler_audio", return_value=[0.0]),
        ]
        for troca in trocas:
            troca.start()
            self.addCleanup(troca.stop)
        self.addCleanup(self._temporaria.cleanup)

        self.motor = motor_sem_fila(ffmpeg="ffmpeg")

    def legendar(self, transcrever, **campos):
        tarefa = tarefa_de_legenda(video_local=str(self.video), **campos)
        with mock.patch.object(legendar, "legendar_audio", sem_traducao(transcrever)):
            self.motor._legendar(tarefa)
        return tarefa

    def test_traducao_baixa_o_tradutor_e_mostra_os_idiomas(self):
        pedidos = []

        def legendar_audio(modelo, audio, idioma, traducao, tradutor, *chamadas):
            pedidos.append((traducao, tradutor))
            chamadas[1](0.5)  # o andamento da tradução
            return [Segmento(0, 1, "Olá.")], "en", 1.0, "pt"

        tarefa = tarefa_de_legenda(video_local=str(self.video), traducao="pt",
                                   embutir=True)
        with mock.patch.object(legendar, "legendar_audio", legendar_audio), \
                mock.patch.object(legendar, "tradutor_pronto", return_value=True), \
                mock.patch.object(legendar, "abrir_tradutor",
                                  return_value="tradutor") as abrir, \
                mock.patch.object(legendar, "embutir_no_video") as embutir:
            self.motor._legendar(tarefa)
        self.assertEqual(tarefa.estado, motor.CONCLUIDO)
        self.assertEqual(pedidos, [("pt", "tradutor")])
        self.assertEqual(abrir.call_args.args[0], "pt")
        self.assertEqual(tarefa.detalhe, "inglês (100%) → português")
        # a faixa embutida leva o idioma do texto, que é o traduzido
        self.assertEqual(embutir.call_args.args[-1], "pt")

    def test_idioma_escolhido_errado_vira_aviso(self):
        tarefa = tarefa_de_legenda(video_local=str(self.video), idioma="pt")
        with mock.patch.object(legendar, "conferir_idioma",
                               return_value="A fala parece ser em inglês."), \
                mock.patch.object(legendar, "legendar_audio",
                                  sem_traducao(lambda *a: ([Segmento(0, 1, "Oi.")],
                                                           "pt", 1.0))):
            self.motor._legendar(tarefa)
        self.assertEqual(tarefa.estado, motor.CONCLUIDO)  # a legenda sai mesmo assim
        self.assertEqual(len(tarefa.avisos), 1)
        self.assertIn("Detectar sozinho", tarefa.avisos[0])

    def test_legenda_em_ingles_nao_baixa_tradutor(self):
        tarefa = tarefa_de_legenda(video_local=str(self.video), traducao="en")
        with mock.patch.object(legendar, "legendar_audio",
                               lambda *a: ([Segmento(0, 1, "Hi.")], "pt", 0.9, "en")), \
                mock.patch.object(legendar, "abrir_tradutor") as abrir:
            self.motor._legendar(tarefa)
        self.assertEqual(tarefa.estado, motor.CONCLUIDO)
        abrir.assert_not_called()

    def test_sucesso_salva_o_srt_ao_lado_do_video(self):
        def transcrever(modelo, audio, idioma, ao_progredir):
            ao_progredir(0.5, 5.0)
            return [Segmento(0, 2, "Olá.")], "pt", 0.99

        tarefa = self.legendar(transcrever)
        self.assertEqual(tarefa.estado, motor.CONCLUIDO)
        self.assertEqual(tarefa.arquivos, [str(self.pasta / "viagem.srt")])
        self.assertEqual(tarefa.detalhe, "português (99%)")
        self.assertIn("Olá.", (self.pasta / "viagem.srt").read_text("utf-8-sig"))

    def test_nao_apaga_legenda_que_ja_existe(self):
        (self.pasta / "viagem.srt").write_text("minha legenda", "utf-8")
        tarefa = self.legendar(lambda *a: ([Segmento(0, 1, "Oi.")], "pt", 0.9))
        self.assertEqual(Path(tarefa.arquivos[0]).name, "viagem (2).srt")
        self.assertEqual((self.pasta / "viagem.srt").read_text("utf-8"),
                         "minha legenda")

    def test_erro_mostra_mensagem_e_dica(self):
        def transcrever(*args):
            raise ErroLegenda("não achei fala nesse vídeo.", "Tente o mais preciso.")

        tarefa = self.legendar(transcrever)
        self.assertEqual(tarefa.estado, motor.ERRO)
        self.assertEqual(tarefa.erro, "Não achei fala nesse vídeo.")
        self.assertEqual(tarefa.dica, "Tente o mais preciso.")
        self.assertEqual(list(self.pasta.glob("*.srt")), [])

    def test_cancelar_no_meio(self):
        def transcrever(modelo, audio, idioma, ao_progredir):
            tarefa.cancelar = True  # a pessoa clicou em Cancelar
            ao_progredir(0.3, 3.0)
            return [Segmento(0, 1, "Nunca chega aqui.")], "pt", 0.9

        tarefa = tarefa_de_legenda(video_local=str(self.video))
        with mock.patch.object(legendar, "legendar_audio", sem_traducao(transcrever)):
            self.motor._legendar(tarefa)
        self.assertEqual(tarefa.estado, motor.CANCELADO)
        self.assertEqual(list(self.pasta.glob("*.srt")), [])

    def test_embutir_em_formato_sem_faixa_vira_aviso(self):
        self.video = self.pasta / "clipe.webm"
        self.video.write_bytes(b"video")
        tarefa = self.legendar(lambda *a: ([Segmento(0, 1, "Oi.")], "pt", 0.9),
                               embutir=True)
        self.assertEqual(tarefa.estado, motor.CONCLUIDO)  # o .srt foi salvo
        self.assertEqual(len(tarefa.arquivos), 1)
        self.assertTrue(tarefa.avisos)

    def test_video_que_sumiu(self):
        self.video.unlink()
        tarefa = self.legendar(lambda *a: self.fail("não devia transcrever"))
        self.assertEqual(tarefa.estado, motor.ERRO)


# ──────────────────────────────────────────────────────────────────────────────────────
# Motor._baixar_video com links protegidos (nada disso usa a internet)
# ──────────────────────────────────────────────────────────────────────────────────────

@unittest.skipUnless(TEM_YT_DLP, "precisa do yt-dlp instalado")
class TestMotorComDrm(unittest.TestCase):
    def test_mostra_so_a_dica_em_portugues(self):
        import yt_dlp

        # se a recusa quebrar, o teste falha em vez de baixar algo de verdade
        sem_internet = mock.patch.object(yt_dlp.YoutubeDL, "urlopen",
                                         side_effect=OSError("usou a internet"))
        # o primeiro é recusado por nós, e o segundo pelo próprio yt-dlp
        for url in ("https://www.netflix.com/title/80057281",
                    "https://www.disneyplus.com/play/x"):
            with self.subTest(url=url), sem_internet:
                tarefa = motor.Tarefa(id=1, url=url, tipo="video", pasta="")
                motor_sem_fila()._baixar_video(tarefa)
                self.assertEqual(tarefa.estado, motor.ERRO)
                self.assertEqual(tarefa.dica, motor.DICAS["drm"])
                self.assertEqual(tarefa.erro, "")


# ──────────────────────────────────────────────────────────────────────────────────────
# Motor._baixar_video de verdade, com um vídeo servido pelo próprio computador
# ──────────────────────────────────────────────────────────────────────────────────────

class SiteDeMentira(http.server.BaseHTTPRequestHandler):
    """Cada página tem um vídeo diferente, todos com o mesmo título.

    /curto é a página do vídeo /curto.mp4. Como nos sites de verdade, dá para pedir só
    o fim do arquivo, que é como o yt-dlp continua um download interrompido.
    """

    def do_GET(self):
        nome = self.path.strip("/")
        if not nome.endswith(".mp4"):
            endereco = f"http://127.0.0.1:{self.server.server_port}/{nome}.mp4"
            video = {"@context": "https://schema.org", "@type": "VideoObject",
                     "name": "Video by fulano", "contentUrl": endereco,
                     "duration": f"PT{DURACOES[nome]}S"}
            pagina = f'<script type="application/ld+json">{json.dumps(video)}</script>'
            self.responder(200, "text/html", pagina.encode())
            return

        dados = (self.server.pasta / nome).read_bytes()
        comeco = int(self.headers.get("Range", "bytes=0-")[6:].split("-")[0])
        self.server.pedidos.append((nome, comeco))
        faixa = {"Content-Range": f"bytes {comeco}-{len(dados) - 1}/{len(dados)}"}
        # "a internet caiu": manda só até a metade do vídeo
        limite = len(dados) // 2 if self.server.internet_ruim else len(dados)
        self.responder(206 if comeco else 200, "video/mp4", dados[comeco:],
                       faixa if comeco else {}, max(limite - comeco, 0))

    def responder(self, codigo, tipo, dados, cabecalhos={}, enviar=None):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        for nome, valor in cabecalhos.items():
            self.send_header(nome, valor)
        self.end_headers()
        self.wfile.write(dados[:enviar])

    def log_message(self, *args):
        pass


# vídeos do SiteDeMentira e a duração de cada um, em segundos
DURACOES = {"curto": 1, "outro_curto": 1, "longo": 4}


@unittest.skipUnless(TEM_YT_DLP and FFMPEG, "precisa do yt-dlp e do ffmpeg")
class ComSiteDeMentira(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        origem = tempfile.TemporaryDirectory()
        cls.addClassCleanup(origem.cleanup)
        for nome, duracao in DURACOES.items():
            subprocess.run(
                [FFMPEG, "-loglevel", "error",
                 "-f", "lavfi", "-i", f"testsrc=d={duracao}:s=64x64",
                 "-f", "lavfi", "-i", f"sine=d={duracao}",
                 str(Path(origem.name) / f"{nome}.mp4")],
                check=True,
            )
        cls.site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), SiteDeMentira)
        cls.site.pasta = Path(origem.name)
        threading.Thread(target=cls.site.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.site.server_close)
        cls.addClassCleanup(cls.site.shutdown)

    def setUp(self):
        temporaria = tempfile.TemporaryDirectory()
        self.addCleanup(temporaria.cleanup)
        self.pasta = Path(temporaria.name)
        self.site.pedidos = []
        self.site.internet_ruim = False

    def tarefa(self, pagina: str, tipo: str = "video") -> motor.Tarefa:
        link = f"http://127.0.0.1:{self.site.server_port}/{pagina}"
        return motor.Tarefa(id=1, url=link, tipo=tipo, pasta=str(self.pasta))

    def baixar(self, pagina: str, tipo: str = "video") -> motor.Tarefa:
        return self.rodar(self.tarefa(pagina, tipo))

    def rodar(self, tarefa: motor.Tarefa) -> motor.Tarefa:
        motor_sem_fila(FFMPEG)._baixar_video(tarefa)
        return tarefa

    def na_pasta(self) -> list[str]:
        return sorted(arquivo.name for arquivo in self.pasta.iterdir())

    def duracoes(self) -> dict[str, int]:
        """A duração mostra qual dos vídeos está em cada arquivo."""
        return {
            nome: round(extrair_audio.analisar(FFMPEG, self.pasta / nome).duracao)
            for nome in self.na_pasta()
        }


class TestMotorBaixando(ComSiteDeMentira):
    """O link entrega imagem e som num arquivo só, como fazem vários sites."""

    def test_mp3_nao_apaga_o_video_do_mesmo_link(self):
        self.baixar("curto.mp4")
        video = (self.pasta / "curto.mp4").read_bytes()
        tarefa = self.baixar("curto.mp4", "audio")
        self.assertEqual(self.na_pasta(), ["curto.mp3", "curto.mp4"])
        self.assertEqual((self.pasta / "curto.mp4").read_bytes(), video)
        # o vídeo já existia, mas o MP3 é novo: "Pronto", e não "Já estava baixado"
        self.assertEqual((tarefa.estado, tarefa.ja_existiam), (motor.CONCLUIDO, 0))

    def test_mp3_sozinho_nao_deixa_sobras(self):
        self.baixar("curto.mp4", "audio")
        self.assertEqual(self.na_pasta(), ["curto.mp3"])
        # de novo, o mesmo MP3: aí sim já estava baixado
        self.assertEqual(self.baixar("curto.mp4", "audio").ja_existiam, 1)
        self.assertEqual(self.na_pasta(), ["curto.mp3"])

    def test_cancelar_um_video_ja_baixado_nao_apaga_ele(self):
        self.baixar("curto.mp4")
        tarefa = self.tarefa("curto.mp4")

        def cancelar(tela, d):
            # a pessoa clicou em Cancelar nas etapas finais (só elas têm o arquivo)
            tarefa.cancelar = "filepath" in d["info_dict"]

        with mock.patch.object(motor.Tela, "ao_processar", cancelar):
            self.rodar(tarefa)
        self.assertEqual(tarefa.estado, motor.CANCELADO)
        self.assertEqual(self.na_pasta(), ["curto.mp4"])

    def test_cancelar_a_conversao_nao_apaga_o_video(self):
        from yt_dlp.postprocessor.ffmpeg import FFmpegExtractAudioPP

        self.baixar("curto.mp4")
        tarefa = self.tarefa("curto.mp4", "audio")
        converter = FFmpegExtractAudioPP.run_ffmpeg

        def cancelar_no_meio(*args):
            tarefa.cancelar = True  # a pessoa clicou em Cancelar
            return converter(*args)

        with mock.patch.object(FFmpegExtractAudioPP, "run_ffmpeg", cancelar_no_meio):
            self.rodar(tarefa)
        self.assertEqual(tarefa.estado, motor.CANCELADO)
        self.assertIn("curto.mp4", self.na_pasta())


class TestTitulosIguais(ComSiteDeMentira):
    """Vídeos diferentes com o mesmo título, como acontece no Instagram."""

    PRIMEIRO, SEGUNDO = "Video by fulano.mp4", "Video by fulano (2).mp4"

    def test_ficam_os_dois(self):
        self.baixar("curto")
        tarefa = self.baixar("longo")
        self.assertEqual((tarefa.estado, tarefa.ja_existiam), (motor.CONCLUIDO, 0))
        self.assertEqual(Path(tarefa.arquivos[0]).name, self.SEGUNDO)
        self.assertEqual(self.duracoes(), {self.PRIMEIRO: 1, self.SEGUNDO: 4})

    def test_ficam_os_dois_mesmo_com_a_mesma_duracao(self):
        paginas = ("curto", "outro_curto")
        for pagina in paginas:
            self.assertEqual(self.baixar(pagina).ja_existiam, 0)
        for pagina, nome in zip(paginas, (self.PRIMEIRO, self.SEGUNDO)):
            link = extrair_audio.analisar(FFMPEG, self.pasta / nome).link
            self.assertEqual(link, self.tarefa(pagina).url)

    def test_pedir_de_novo_nao_baixa_outra_vez(self):
        for pagina in ("curto", "longo"):
            self.baixar(pagina)
        for pagina, nome in (("curto", self.PRIMEIRO), ("longo", self.SEGUNDO)):
            tarefa = self.baixar(pagina)
            self.assertEqual(tarefa.ja_existiam, 1)
            self.assertEqual(Path(tarefa.arquivos[0]).name, nome)
        self.assertEqual(self.duracoes(), {self.PRIMEIRO: 1, self.SEGUNDO: 4})

    def test_o_mp3_e_o_video_ficam_com_o_mesmo_numero(self):
        pasta = self.pasta
        for ordem in (("video", "audio"), ("audio", "video")):
            with self.subTest(ordem=ordem):
                self.pasta = pasta / ordem[0]
                self.baixar("curto")
                for tipo in ordem:
                    self.baixar("longo", tipo)
                self.assertEqual(self.duracoes(), {
                    self.PRIMEIRO: 1, self.SEGUNDO: 4, "Video by fulano (2).mp3": 4,
                })

    def test_download_interrompido_nao_continua_com_outro_video(self):
        self.site.internet_ruim = True
        self.assertEqual(self.baixar("curto").estado, motor.ERRO)

        self.site.internet_ruim = False
        self.site.pedidos.clear()
        self.baixar("longo")
        self.assertIn(("longo.mp4", 0), self.site.pedidos)  # baixou desde o começo

        # o interrompido continua de onde parou, e não sobra nenhum resto
        self.baixar("curto")
        nome, comeco = self.site.pedidos[-1]
        self.assertEqual(nome, "curto.mp4")
        self.assertGreater(comeco, 0)
        self.assertEqual(self.duracoes(), {self.PRIMEIRO: 4, self.SEGUNDO: 1})

    def test_cancelar_nao_mexe_no_outro(self):
        self.baixar("curto")
        video = (self.pasta / self.PRIMEIRO).read_bytes()
        tarefa = self.tarefa("longo")

        def cancelar_no_fim(tela, d):
            tarefa.cancelar = d["status"] == "finished"  # a pessoa clicou em Cancelar

        with mock.patch.object(motor.Tela, "ao_processar", cancelar_no_fim):
            self.rodar(tarefa)
        self.assertEqual(tarefa.estado, motor.CANCELADO)
        self.assertEqual(self.na_pasta(), [self.PRIMEIRO])
        self.assertEqual((self.pasta / self.PRIMEIRO).read_bytes(), video)

    def como_se_fosse_antigo(self, link: str) -> None:
        """Deixa o primeiro arquivo como os da versão 1.3.0: sem o código, só o link."""
        arquivo = self.pasta / self.PRIMEIRO
        novo = arquivo.with_name("novo.mp4")
        subprocess.run(
            [FFMPEG, "-loglevel", "error", "-i", str(arquivo), "-c", "copy",
             "-metadata", f"comment={link}", "-metadata", "keywords=", str(novo)],
            check=True,
        )
        novo.replace(arquivo)

    def test_video_baixado_por_uma_versao_antiga(self):
        self.baixar("curto")
        self.como_se_fosse_antigo(self.tarefa("curto").url)
        self.assertEqual(self.baixar("curto").ja_existiam, 1)
        self.assertEqual(self.na_pasta(), [self.PRIMEIRO])

    def test_link_trocado_por_uma_versao_antiga(self):
        # até a 1.3.0, pedir o segundo só gravava o link dele no arquivo do primeiro
        self.baixar("curto")
        self.como_se_fosse_antigo(self.tarefa("longo").url)
        self.assertEqual(self.baixar("longo").ja_existiam, 0)
        self.assertEqual(self.duracoes(), {self.PRIMEIRO: 1, self.SEGUNDO: 4})

    def test_versao_antiga_e_site_que_nao_informa_a_duracao(self):
        # como o Instagram: não dá para saber se o link está certo, então baixa de novo
        self.baixar("longo.mp4")
        (self.pasta / "longo.mp4").rename(self.pasta / self.PRIMEIRO)
        self.como_se_fosse_antigo(self.tarefa("longo.mp4").url)
        (self.pasta / self.PRIMEIRO).rename(self.pasta / "longo.mp4")
        for ja_existiam in (0, 1):  # uma vez só: o novo já tem o código
            self.assertEqual(self.baixar("longo.mp4").ja_existiam, ja_existiam)
        self.assertEqual(self.na_pasta(), ["longo (2).mp4", "longo.mp4"])

    def test_arquivo_que_nao_veio_do_programa_fica_como_esta(self):
        self.baixar("curto")
        self.como_se_fosse_antigo("")
        arquivo = (self.pasta / self.PRIMEIRO).read_bytes()
        self.baixar("curto")
        self.assertEqual(self.na_pasta(), [self.SEGUNDO, self.PRIMEIRO])
        self.assertEqual((self.pasta / self.PRIMEIRO).read_bytes(), arquivo)


# ──────────────────────────────────────────────────────────────────────────────────────
# baixador.py: configuração e Api
# ──────────────────────────────────────────────────────────────────────────────────────

class ComConfigTemporaria(unittest.TestCase):
    def setUp(self):
        self._temporaria = tempfile.TemporaryDirectory()
        arquivo = Path(self._temporaria.name) / "config.json"
        troca = mock.patch.object(baixador, "ARQUIVO_CONFIG", arquivo)
        troca.start()
        self.addCleanup(troca.stop)
        self.addCleanup(self._temporaria.cleanup)
        self.arquivo = arquivo

    def gravar(self, config: dict) -> None:
        self.arquivo.write_text(json.dumps(config), "utf-8")


class TestConfig(ComConfigTemporaria):
    def test_padrao(self):
        config = baixador.ler_config()
        self.assertEqual(config["idioma_legenda"], "auto")
        self.assertEqual(config["modelo_legenda"], "small")
        self.assertIs(config["embutir_legenda"], False)

    def test_aceita_valores_certos(self):
        self.gravar({"idioma_legenda": "es", "modelo_legenda": "medium",
                     "embutir_legenda": True, "traducao_legenda": "pt"})
        config = baixador.ler_config()
        self.assertEqual(config["idioma_legenda"], "es")
        self.assertEqual(config["traducao_legenda"], "pt")
        self.assertEqual(config["modelo_legenda"], "medium")
        self.assertIs(config["embutir_legenda"], True)

    def test_recusa_valores_errados(self):
        self.gravar({"idioma_legenda": "klingon", "modelo_legenda": "large",
                     "embutir_legenda": "sim", "pasta": 42, "traducao_legenda": "fr"})
        config = baixador.ler_config()
        self.assertEqual(config["idioma_legenda"], "auto")
        self.assertEqual(config["traducao_legenda"], "")
        self.assertEqual(config["modelo_legenda"], "small")
        self.assertIs(config["embutir_legenda"], False)
        self.assertIsInstance(config["pasta"], str)


class MotorDeMentira:
    def __init__(self):
        self.pedidos = []
        self.navegador = None

    def adicionar(self, **pedido):
        self.pedidos.append(pedido)
        return mock.Mock(id=len(self.pedidos))


class TestApi(ComConfigTemporaria):
    def setUp(self):
        super().setUp()
        self.motor = MotorDeMentira()
        self.api = baixador.Api(self.motor, baixador.ler_config())
        pasta = Path(self._temporaria.name)
        self.video = pasta / "viagem.mp4"
        self.video.write_bytes(b"video")

    def test_salvar_preferencias(self):
        self.api.salvar_preferencias({
            "idioma_legenda": "pt", "modelo_legenda": "large", "embutir_legenda": 1,
        })
        salvo = json.loads(self.arquivo.read_text("utf-8"))
        self.assertEqual(salvo["idioma_legenda"], "pt")
        self.assertEqual(salvo["modelo_legenda"], "small")  # "large" não existe
        self.assertIs(salvo["embutir_legenda"], False)       # 1 não é sim/não

    def test_aba_decide_entre_audio_e_legenda(self):
        self.api._adicionar_locais([str(self.video)])
        self.api.definir_aba("legenda")
        self.api._adicionar_locais([str(self.video)])
        self.api.definir_aba("qualquer coisa")  # ignorado: continua na de legenda
        self.api._adicionar_locais([str(self.video)])
        self.assertEqual([p["tipo"] for p in self.motor.pedidos],
                         ["converter", "legendar", "legendar"])

    def test_legenda_usa_as_preferencias(self):
        self.api.salvar_preferencias({"idioma_legenda": "en", "embutir_legenda": True,
                                      "traducao_legenda": "pt"})
        self.api.definir_aba("legenda")
        self.api._adicionar_locais([str(self.video)])
        pedido = self.motor.pedidos[-1]
        self.assertEqual(pedido["idioma"], "en")
        self.assertEqual(pedido["traducao"], "pt")
        self.assertIs(pedido["embutir"], True)
        self.assertEqual(pedido["modelo_whisper"], "small")

    def test_salvar_ao_mesmo_tempo_nao_perde_nada(self):
        erros = []

        def salvar(valor):
            try:
                for _ in range(20):
                    self.api.salvar_preferencias({"embutir_legenda": valor})
            except OSError as erro:
                erros.append(erro)

        linhas = [threading.Thread(target=salvar, args=(v,)) for v in (True, False)]
        for linha in linhas:
            linha.start()
        for linha in linhas:
            linha.join()
        self.assertEqual(erros, [])


if __name__ == "__main__":
    unittest.main()
