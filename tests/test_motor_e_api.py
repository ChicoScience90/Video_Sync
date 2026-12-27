"""Testes das tarefas do motor.py (legenda e downloads) e do baixador.py."""

from __future__ import annotations

import functools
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

class ServidorCalado(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@unittest.skipUnless(TEM_YT_DLP and FFMPEG, "precisa do yt-dlp e do ffmpeg")
class TestMotorBaixando(unittest.TestCase):
    """O link entrega imagem e som num arquivo só, como fazem vários sites."""

    @classmethod
    def setUpClass(cls):
        origem = tempfile.TemporaryDirectory()
        cls.addClassCleanup(origem.cleanup)
        subprocess.run(
            [FFMPEG, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=64x64",
             "-f", "lavfi", "-i", "sine=d=1", str(Path(origem.name) / "clipe.mp4")],
            check=True,
        )
        pedidos = functools.partial(ServidorCalado, directory=origem.name)
        servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), pedidos)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        cls.addClassCleanup(servidor.server_close)
        cls.addClassCleanup(servidor.shutdown)
        cls.link = f"http://127.0.0.1:{servidor.server_port}/clipe.mp4"

    def setUp(self):
        temporaria = tempfile.TemporaryDirectory()
        self.addCleanup(temporaria.cleanup)
        self.pasta = Path(temporaria.name)

    def tarefa(self, tipo: str) -> motor.Tarefa:
        return motor.Tarefa(id=1, url=self.link, tipo=tipo, pasta=str(self.pasta))

    def baixar(self, tarefa: motor.Tarefa) -> motor.Tarefa:
        motor_sem_fila(FFMPEG)._baixar_video(tarefa)
        return tarefa

    def na_pasta(self) -> list[str]:
        return sorted(arquivo.name for arquivo in self.pasta.iterdir())

    def test_mp3_nao_apaga_o_video_do_mesmo_link(self):
        self.baixar(self.tarefa("video"))
        video = (self.pasta / "clipe.mp4").read_bytes()
        tarefa = self.baixar(self.tarefa("audio"))
        self.assertEqual(self.na_pasta(), ["clipe.mp3", "clipe.mp4"])
        self.assertEqual((self.pasta / "clipe.mp4").read_bytes(), video)
        # o vídeo já existia, mas o MP3 é novo: "Pronto", e não "Já estava baixado"
        self.assertEqual((tarefa.estado, tarefa.ja_existiam), (motor.CONCLUIDO, 0))

    def test_mp3_sozinho_nao_deixa_sobras(self):
        self.baixar(self.tarefa("audio"))
        self.assertEqual(self.na_pasta(), ["clipe.mp3"])
        # de novo, o mesmo MP3: aí sim já estava baixado
        self.assertEqual(self.baixar(self.tarefa("audio")).ja_existiam, 1)
        self.assertEqual(self.na_pasta(), ["clipe.mp3"])

    def test_cancelar_a_conversao_nao_apaga_o_video(self):
        from yt_dlp.postprocessor.ffmpeg import FFmpegExtractAudioPP

        self.baixar(self.tarefa("video"))
        tarefa = self.tarefa("audio")
        converter = FFmpegExtractAudioPP.run_ffmpeg

        def cancelar_no_meio(*args):
            tarefa.cancelar = True  # a pessoa clicou em Cancelar
            return converter(*args)

        with mock.patch.object(FFmpegExtractAudioPP, "run_ffmpeg", cancelar_no_meio):
            self.baixar(tarefa)
        self.assertEqual(tarefa.estado, motor.CANCELADO)
        self.assertIn("clipe.mp4", self.na_pasta())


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
