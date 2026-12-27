"""Testes dos erros do baixar_video.py: a dica de cada um e os serviços com DRM."""

from __future__ import annotations

import importlib.util
import unittest
from unittest import mock

import baixar_video
import motor
from baixar_video import tem_drm, tipo_do_erro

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


if __name__ == "__main__":
    unittest.main()
