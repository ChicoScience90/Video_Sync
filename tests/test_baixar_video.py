"""Testes do baixar_video.py: erros, serviços com DRM e vídeos com o mesmo título."""

from __future__ import annotations

import importlib.util
import itertools
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import baixar_video
import motor
from baixar_video import codigo_do_video, duracao_confere, tem_drm, tipo_do_erro

TEM_YT_DLP = importlib.util.find_spec("yt_dlp") is not None


class TestTemDrm(unittest.TestCase):
    def test_servicos_protegidos(self):
        links = [
            "https://www.netflix.com/br/title/80057281",
            "netflix.com/watch/80057281?trackId=1",  # sem o https://
            "https://play.hbomax.com/show/4f6b4985",
            "https://www.max.com/br/pt/shows/game-of-thrones",
            "https://app.primevideo.com/detail?gti=amzn1.dv.gti.1",
            "https://music.apple.com/br/album/x/617154241",
        ]
        for link in links:
            with self.subTest(link=link):
                self.assertTrue(tem_drm(link))

    def test_outros_links_continuam_liberados(self):
        links = [
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://globoplay.globo.com/v/3607726/",      # tem vídeos abertos
            "https://podcasts.apple.com/br/podcast/x/id1",
            "https://www.officemax.com/x",                 # só termina como max.com
            "https://exemplo.com/?volta=https://www.netflix.com/",
            "ytsearch:trailer netflix.com",
        ]
        for link in links:
            with self.subTest(link=link):
                self.assertFalse(tem_drm(link))


class TestTipoDoErro(unittest.TestCase):
    def test_mensagens(self):
        casos = [
            ("[Globo] 123: This video is DRM protected", "drm"),
            (baixar_video.ERRO_DRM, "drm"),
            # "drm" só no endereço não quer dizer nada
            ("Unsupported URL: https://exemplo.com/drm-free", "link"),
            ("[youtube] abc: Sign in to confirm you're not a bot", "login"),
            ("[youtube] abc: Video unavailable", "indisponivel"),
            ("o trecho começa em 9:00, mas o vídeo só tem 1:20.", "trecho"),
            ("HTTP Error 403: Forbidden", "outro"),
        ]
        for mensagem, tipo in casos:
            with self.subTest(mensagem=mensagem):
                self.assertEqual(tipo_do_erro(mensagem), tipo)

    def test_todo_tipo_tem_dica_tambem_na_janela(self):
        self.assertLessEqual(set(baixar_video.DICAS), set(motor.DICAS))


@unittest.skipUnless(TEM_YT_DLP, "precisa do yt-dlp instalado")
class TestBaixarUm(unittest.TestCase):
    def setUp(self):
        self.tela = baixar_video.Tela()
        troca = mock.patch.object(self.tela, "escrever")
        self.escrever = troca.start()
        self.addCleanup(troca.stop)

    def dica_mostrada(self) -> str:
        return self.escrever.call_args.args[0]

    def test_netflix_nem_chega_no_yt_dlp(self):
        import yt_dlp

        ydl = mock.Mock()
        link = "https://www.netflix.com/title/80057281"
        self.assertFalse(baixar_video.baixar_um(ydl, link, self.tela, yt_dlp))
        ydl.download.assert_not_called()
        self.assertIn("DRM", self.dica_mostrada())

    def test_site_que_o_proprio_yt_dlp_recusa(self):
        # a mensagem é do yt-dlp: se uma versão nova mudar o texto, este teste avisa
        import yt_dlp

        # ele recusa só pelo endereço; se for à internet, algo mudou
        sem_internet = mock.patch.object(yt_dlp.YoutubeDL, "urlopen",
                                         side_effect=OSError("usou a internet"))
        link = "https://www.disneyplus.com/play/x"
        opcoes = {"logger": self.tela, "ignoreerrors": True}
        with sem_internet, yt_dlp.YoutubeDL(opcoes) as ydl:
            self.assertFalse(baixar_video.baixar_um(ydl, link, self.tela, yt_dlp))
        self.assertIn("contra cópia (DRM)", self.dica_mostrada())


# ──────────────────────────────────────────────────────────────────────────────────────
# Vídeos com o mesmo título (os downloads de verdade estão no test_motor_e_api.py)
# ──────────────────────────────────────────────────────────────────────────────────────

class TestNomeDoArquivo(unittest.TestCase):
    def test_numeros(self):
        self.assertEqual(list(itertools.islice(baixar_video.numeros(), 3)),
                         ["", " (2)", " (3)"])

    def test_codigo_do_video(self):
        instagram = {"extractor_key": "Instagram", "id": "aye83DjauH",
                     "webpage_url": "https://www.instagram.com/reel/aye83DjauH/?igsh=1"}
        codigo = codigo_do_video(instagram)
        self.assertRegex(codigo, r"^[0-9a-f]{8}$")

        # o "igsh" muda cada vez que o link é copiado no celular
        outro_link = {"webpage_url": "https://www.instagram.com/p/aye83DjauH/?igsh=2"}
        self.assertEqual(codigo_do_video({**instagram, **outro_link}), codigo)
        self.assertNotEqual(codigo_do_video({**instagram, "id": "CDUMkliABpa"}), codigo)

        # num site desconhecido o id não garante nada: aí é o link que vale
        qualquer = {"extractor_key": "Generic", "id": "video",
                    "webpage_url": "https://exemplo.com/video.mp4?id=1"}
        outro_link = {"webpage_url": "https://exemplo.com/video.mp4?id=2"}
        self.assertNotEqual(codigo_do_video({**qualquer, **outro_link}),
                            codigo_do_video(qualquer))

    def test_pedaco_de_uma_qualidade_nao_serve_para_outra(self):
        ydl = mock.Mock(params={})
        ydl.prepare_filename.return_value = "pasta que não existe/Título.mp4"
        nome = baixar_video.NomeDoArquivo(ydl, None, None)

        def nome_provisorio(**campos) -> str:
            info = {"extractor_key": "Twitter", "id": "123", **campos}
            nome.escolher(info)
            return info["fim_do_nome"]

        self.assertNotEqual(nome_provisorio(format_id="480p"),
                            nome_provisorio(format_id="1080p"))
        # com imagem e som separados, o yt-dlp já põe a qualidade em cada pedaço
        separados = {"requested_formats": [{}, {}]}
        self.assertEqual(nome_provisorio(format_id="137+140", **separados),
                         nome_provisorio(format_id="136+140", **separados))

    def test_caminho_comprido_nao_ganha_o_codigo(self):
        # o Windows só aceita caminhos de até 260 letras
        ydl = mock.Mock(params={})
        nome = baixar_video.NomeDoArquivo(ydl, None, None)
        for letras, provisorio in ((50, r" \[\w{8}\]"), (200, "")):
            ydl.prepare_filename.return_value = f"C:/{'p' * letras}/Título.mp4"
            info = {"extractor_key": "Youtube", "id": "123"}
            nome.escolher(info)
            self.assertRegex(info["fim_do_nome"], f"^{provisorio}$")

    def test_duracao(self):
        casos = [
            # (do site, trecho pedido, do arquivo, confere?)
            (60, None, 60.9, True),               # os sites arredondam
            (60, None, 33.0, False),
            (7200, None, 7260.0, True),           # 1 minuto em 2 horas
            (60, (10, 25), 15.0, True),
            (60, (10, 25), 60.0, False),
            (60, (50, None), 10.0, True),         # até o fim
            (60, (50, 90), 10.0, True),           # o trecho passa do fim
            (None, None, 60.0, False),            # sem como saber
            (60, None, None, False),
        ]
        for do_site, trecho, do_arquivo, confere in casos:
            with self.subTest(do_site=do_site, trecho=trecho, do_arquivo=do_arquivo):
                info = {"duration": do_site}
                self.assertIs(duracao_confere(info, trecho, do_arquivo), confere)

    def test_renomear_espera_o_antivirus(self):
        with tempfile.TemporaryDirectory() as pasta:
            origem = Path(pasta) / "Título [1a2b3c4d].mp4"
            origem.touch()
            renomear = Path.rename
            em_uso = [PermissionError(13, "em uso")] * 2

            def tentar(arquivo, destino):
                if em_uso:
                    raise em_uso.pop()
                return renomear(arquivo, destino)

            destino = Path(pasta) / "Título.mp4"
            with (mock.patch.object(Path, "rename", tentar),
                  mock.patch.object(baixar_video.time, "sleep")):
                self.assertTrue(baixar_video.renomear(origem, destino))
            self.assertTrue(destino.exists())


if __name__ == "__main__":
    unittest.main()
