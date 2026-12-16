"""Testes do legendar.py, sem internet e sem baixar o modelo de verdade."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy

import legendar
from legendar import ErroLegenda, Segmento


# ──────────────────────────────────────────────────────────────────────────────────────
# Peças de mentira
# ──────────────────────────────────────────────────────────────────────────────────────

class ModeloDeMentira:
    """Faz de conta que é o WhisperModel: devolve trechos fixos."""

    def __init__(self, trechos: list[tuple[float, float, str]], duracao: float = 10.0):
        self.trechos = trechos
        self.duracao = duracao
        self.idioma_pedido = "nunca chamado"

    def transcribe(self, audio, language=None, **opcoes):
        self.idioma_pedido = language
        info = SimpleNamespace(
            duration=self.duracao, language="pt", language_probability=0.97
        )
        gerador = (SimpleNamespace(start=a, end=b, text=t) for a, b, t in self.trechos)
        return gerador, info


class RespostaDeMentira(io.BytesIO):
    """Faz de conta que é a resposta do urlopen (que funciona com "with")."""


# ──────────────────────────────────────────────────────────────────────────────────────
# Escrita da legenda
# ──────────────────────────────────────────────────────────────────────────────────────

class TestCarimbo(unittest.TestCase):
    def test_formatos(self):
        casos = {
            0: "00:00:00,000",
            1.5: "00:00:01,500",
            83.5: "00:01:23,500",
            3723.25: "01:02:03,250",
            59.9996: "00:01:00,000",  # arredonda sem virar "00:00:60"
            -1: "00:00:00,000",
        }
        for segundos, esperado in casos.items():
            with self.subTest(segundos=segundos):
                self.assertEqual(legendar.formatar_carimbo(segundos), esperado)


class TestQuebrarLinhas(unittest.TestCase):
    def test_frase_curta_nao_muda(self):
        frase = "A previsão do tempo é de chuva amanhã."
        self.assertEqual(legendar.quebrar_linhas(frase), frase)

    def test_frase_longa_respeita_o_limite_e_nao_perde_palavras(self):
        frase = ("Quando a gente chegou na praia, o sol já tinha ido embora e o vento "
                 "estava gelado demais para alguém ter coragem de entrar no mar.")
        linhas = legendar.quebrar_linhas(frase).split("\n")
        self.assertGreater(len(linhas), 1)
        for linha in linhas:
            self.assertLessEqual(len(linha), legendar.LETRAS_POR_LINHA)
        self.assertEqual(" ".join(linhas), frase)

    def test_divide_em_partes_parecidas(self):
        frase = "Amanhã cedo a gente passa na padaria e depois pega a estrada?"
        linhas = legendar.quebrar_linhas(frase).split("\n")
        self.assertEqual(len(linhas), 2)
        self.assertLess(abs(len(linhas[0]) - len(linhas[1])), 10)


class TestSrt(unittest.TestCase):
    def test_blocos_numerados(self):
        texto = legendar.montar_srt([
            Segmento(0.0, 2.3, "Olá."),
            Segmento(2.3, 7.0, "Tudo bem?"),
        ])
        self.assertEqual(
            texto,
            "1\n00:00:00,000 --> 00:00:02,300\nOlá.\n\n"
            "2\n00:00:02,300 --> 00:00:07,000\nTudo bem?\n",
        )

    def test_escrever_srt_nao_deixa_part(self):
        with tempfile.TemporaryDirectory() as pasta:
            destino = Path(pasta) / "video.srt"
            legendar.escrever_srt([Segmento(0, 1, "Ação")], destino)
            self.assertTrue(destino.exists())
            self.assertFalse(destino.with_name("video.srt.part").exists())
            # a marca utf-8 no início protege os acentos em players antigos
            self.assertTrue(destino.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertIn("Ação", destino.read_text("utf-8-sig"))


class TestNomes(unittest.TestCase):
    def test_nome_livre(self):
        with tempfile.TemporaryDirectory() as pasta:
            destino = Path(pasta) / "video.srt"
            self.assertEqual(legendar.nome_livre(destino), destino)
            destino.touch()
            self.assertEqual(legendar.nome_livre(destino).name, "video (2).srt")
            (Path(pasta) / "video (2).srt").touch()
            self.assertEqual(legendar.nome_livre(destino).name, "video (3).srt")

    def test_destino_embutido(self):
        self.assertEqual(
            legendar.destino_embutido(Path("a/video.MP4")).name, "video (legendado).MP4"
        )
        self.assertEqual(
            legendar.destino_embutido(Path("video.mkv")).name, "video (legendado).mkv"
        )

    def test_destino_embutido_recusa_formato_sem_faixa(self):
        with self.assertRaises(ErroLegenda) as contexto:
            legendar.destino_embutido(Path("video.webm"))
        self.assertIn(".srt", contexto.exception.dica)


# ──────────────────────────────────────────────────────────────────────────────────────
# Transcrição
# ──────────────────────────────────────────────────────────────────────────────────────

def silencio(segundos: float):
    return numpy.zeros(int(segundos * legendar.AMOSTRAS_POR_SEGUNDO), numpy.float32)


class ModeloEmBlocos:
    """Faz de conta que é o WhisperModel, com uma frase por bloco de áudio."""

    def __init__(self, frases: list[str]):
        self.frases = list(frases)
        self.pedidos = []  # (segundos de áudio recebidos, idioma pedido)

    def transcribe(self, audio, language=None, **opcoes):
        self.pedidos.append((len(audio) / legendar.AMOSTRAS_POR_SEGUNDO, language))
        frase = self.frases.pop(0)
        info = SimpleNamespace(language=language or "es", language_probability=0.8)
        trechos = [SimpleNamespace(start=1.0, end=2.0, text=frase)] if frase else []
        return iter(trechos), info


class TestTranscrever(unittest.TestCase):
    def test_devolve_trechos_e_avisa_o_progresso(self):
        modelo = ModeloDeMentira([(0, 4, " Olá. "), (4, 6, "  "), (6, 10, "Tchau.")])
        progresso = []
        segmentos, lingua, certeza = legendar.transcrever(
            modelo, silencio(10), "auto", lambda f, s: progresso.append(f)
        )
        # o trecho só com espaços é pulado, e o texto vem sem espaços nas pontas
        self.assertEqual([s.texto for s in segmentos], ["Olá.", "Tchau."])
        self.assertEqual((lingua, certeza), ("pt", 0.97))
        self.assertEqual(progresso, [0.0, 0.4, 0.6, 1.0])
        self.assertIsNone(modelo.idioma_pedido)  # "auto" = o Whisper detecta

    def test_idioma_forcado(self):
        modelo = ModeloDeMentira([(0, 1, "Hi.")])
        legendar.transcrever(modelo, silencio(1), "en")
        self.assertEqual(modelo.idioma_pedido, "en")

    def test_video_longo_vai_em_blocos(self):
        # 12 min = 3 blocos; o primeiro é só música, então o idioma é detectado no
        # segundo e vale para o terceiro
        modelo = ModeloEmBlocos(["", "Hola.", "Adiós."])
        progresso = []
        segmentos, lingua, certeza = legendar.transcrever(
            modelo, silencio(12 * 60), "auto", lambda f, s: progresso.append(s)
        )
        self.assertEqual([p[1] for p in modelo.pedidos], [None, None, "es"])
        self.assertEqual((lingua, certeza), ("es", 0.8))
        self.assertEqual(sum(p[0] for p in modelo.pedidos), 12 * 60)
        # os tempos do .srt contam do começo do vídeo, não do começo do bloco
        comeco_do_bloco_2 = modelo.pedidos[0][0]
        self.assertAlmostEqual(segmentos[0].inicio, comeco_do_bloco_2 + 1.0)
        # o progresso passa pelo começo de cada bloco (é onde o cancelar é atendido)
        self.assertIn(0.0, progresso)
        self.assertIn(comeco_do_bloco_2, progresso)

    def test_corte_cai_na_pausa(self):
        som = numpy.ones(int(11 * 60 * legendar.AMOSTRAS_POR_SEGUNDO), numpy.float32)
        pausa = int((5 * 60 - 7) * legendar.AMOSTRAS_POR_SEGUNDO)  # 7 s antes do bloco
        som[pausa:pausa + legendar.AMOSTRAS_POR_SEGUNDO // 2] = 0.0
        cortes = legendar.pontos_de_corte(som)
        self.assertEqual(len(cortes), 4)  # 0, dois cortes, fim
        self.assertEqual((cortes[0], cortes[-1]), (0, len(som)))
        self.assertTrue(pausa <= cortes[1] < pausa + legendar.AMOSTRAS_POR_SEGUNDO // 2)

    def test_audio_curto_nao_corta(self):
        self.assertEqual(legendar.pontos_de_corte(silencio(60)), [0, 60 * 16_000])

    def test_sem_fala(self):
        with self.assertRaises(ErroLegenda) as contexto:
            legendar.transcrever(ModeloDeMentira([]), silencio(1), "auto")
        self.assertIn("fala", str(contexto.exception))
        self.assertTrue(contexto.exception.dica)

    def test_cancelar_para_a_transcricao(self):
        class Cancelado(Exception):
            pass

        def cancelar(fracao, segundos):
            raise Cancelado

        modelo = ModeloDeMentira([(0, 1, "Um."), (1, 2, "Dois.")])
        with self.assertRaises(Cancelado):
            legendar.transcrever(modelo, silencio(1), "auto", cancelar)


# ──────────────────────────────────────────────────────────────────────────────────────
# Tradução
# ──────────────────────────────────────────────────────────────────────────────────────

class TradutorDeMentira:
    """Faz de conta que é o par (ctranslate2.Translator, SentencePieceProcessor):
    "traduz" pondo o texto em maiúsculas, com o "▁" no lugar dos espaços."""

    def __init__(self):
        self.lotes = []

    def encode(self, texto, out_type=str):
        return texto.split()

    def translate_batch(self, lote, beam_size=1):
        self.lotes.append(len(lote))
        return [SimpleNamespace(hypotheses=[["▁" + "▁".join(p).upper()]])
                for p in lote]


class TestTraduzirSegmentos(unittest.TestCase):
    def test_traduz_mantendo_os_tempos(self):
        falso = TradutorDeMentira()
        segmentos = [Segmento(0, 2, "Hello there."), Segmento(2, 4, "Bye.")]
        traduzidos = legendar.traduzir_segmentos((falso, falso), segmentos)
        self.assertEqual(traduzidos, [Segmento(0, 2, "HELLO THERE."),
                                      Segmento(2, 4, "BYE.")])

    def test_traduz_em_lotes_e_avisa_o_progresso(self):
        falso = TradutorDeMentira()
        segmentos = [Segmento(i, i + 1, f"Frase {i}.") for i in range(40)]
        progresso = []
        legendar.traduzir_segmentos((falso, falso), segmentos, progresso.append)
        self.assertEqual(falso.lotes, [16, 16, 8])
        self.assertEqual(progresso, [0.0, 0.4, 0.8])

    def test_cancelar_para_a_traducao(self):
        class Cancelado(Exception):
            pass

        def cancelar(fracao):
            raise Cancelado

        falso = TradutorDeMentira()
        with self.assertRaises(Cancelado):
            legendar.traduzir_segmentos((falso, falso), [Segmento(0, 1, "Oi.")],
                                        cancelar)
        self.assertEqual(falso.lotes, [])

    def test_trecho_que_continua_a_frase_fica_sem_maiuscula(self):
        originais = [Segmento(0, 1, "You mix the flour and"),
                     Segmento(1, 2, "the eggs, then bake."),
                     Segmento(2, 3, "Done.")]
        traduzidos = [Segmento(0, 1, "Misture a farinha e"),
                      Segmento(1, 2, "Os ovos, e asse."),
                      Segmento(2, 3, "Pronto.")]
        textos = [s.texto for s in legendar.continuar_frases(originais, traduzidos)]
        self.assertEqual(textos, ["Misture a farinha e", "os ovos, e asse.",
                                  "Pronto."])


class TestLegendarAudio(unittest.TestCase):
    """Qual caminho é seguido conforme o idioma da fala e o da legenda."""

    def rodar(self, idioma, traducao, falada="en"):
        modelo = ModeloDeMentira([(0, 1, "hello")])
        pedidos = []
        original = modelo.transcribe

        def transcribe(audio, language=None, task="transcribe", **opcoes):
            pedidos.append((language, task))
            return original(audio, language=language)

        modelo.transcribe = transcribe
        falso = TradutorDeMentira()
        with mock.patch.object(legendar, "detectar_idioma",
                               return_value=(falada, 0.95)) as detectar:
            resultado = legendar.legendar_audio(
                modelo, silencio(1), idioma, traducao, (falso, falso)
            )
        return resultado, pedidos, detectar.called, bool(falso.lotes)

    def test_sem_traducao_so_transcreve(self):
        (_, lingua, _, legenda), pedidos, detectou, traduziu = self.rodar("auto", "")
        self.assertEqual(pedidos, [(None, "transcribe")])
        self.assertFalse(detectou or traduziu)
        self.assertEqual(legenda, lingua)

    def test_ingles_para_portugues_usa_o_tradutor(self):
        (segmentos, lingua, certeza, legenda), pedidos, detectou, traduziu = \
            self.rodar("auto", "pt", falada="en")
        self.assertTrue(detectou)  # o idioma é descoberto antes, para escolher
        self.assertEqual(pedidos, [("en", "transcribe")])
        self.assertTrue(traduziu)
        self.assertEqual((lingua, certeza, legenda), ("en", 0.95, "pt"))
        self.assertEqual(segmentos[0].texto, "HELLO")

    def test_qualquer_lingua_para_ingles_e_o_whisper_que_traduz(self):
        _, pedidos, detectou, traduziu = self.rodar("pt", "en")
        self.assertFalse(detectou)  # o idioma da fala foi informado
        self.assertEqual(pedidos, [("pt", "translate")])
        self.assertFalse(traduziu)

    def test_espanhol_para_portugues_passa_pelo_ingles(self):
        _, pedidos, _, traduziu = self.rodar("auto", "pt", falada="es")
        self.assertEqual(pedidos, [("es", "translate")])
        self.assertTrue(traduziu)

    def test_legenda_no_mesmo_idioma_da_fala_nao_traduz(self):
        (_, _, _, legenda), pedidos, _, traduziu = self.rodar("auto", "pt",
                                                              falada="pt")
        self.assertEqual(pedidos, [("pt", "transcribe")])
        self.assertFalse(traduziu)
        self.assertEqual(legenda, "pt")

    def test_avisa_quando_o_idioma_escolhido_parece_errado(self):
        modelo = ModeloDeMentira([])
        casos = [
            ("pt", ("en", 0.98), "inglês"),  # escolheu português, mas ouve inglês
            ("pt", ("pt", 0.99), ""),        # bate: sem aviso
            ("pt", ("en", 0.55), ""),        # a detecção não tem certeza: sem aviso
        ]
        for idioma, detectado, trecho in casos:
            with self.subTest(detectado=detectado), \
                    mock.patch.object(legendar, "detectar_idioma",
                                      return_value=detectado):
                aviso = legendar.conferir_idioma(modelo, silencio(1), idioma)
                self.assertEqual(bool(aviso), bool(trecho))
                self.assertIn(trecho, aviso)

    def test_nao_confere_quando_o_idioma_e_detectado(self):
        with mock.patch.object(legendar, "detectar_idioma") as detectar:
            self.assertEqual(
                legendar.conferir_idioma(ModeloDeMentira([]), silencio(1), "auto"), "")
        detectar.assert_not_called()

    def test_quando_precisa_baixar_tradutor(self):
        self.assertTrue(legendar.precisa_de_tradutor("pt"))
        self.assertTrue(legendar.precisa_de_tradutor("es", "en"))
        self.assertFalse(legendar.precisa_de_tradutor("pt", "pt"))  # já é português
        self.assertFalse(legendar.precisa_de_tradutor("en"))  # o Whisper faz
        self.assertFalse(legendar.precisa_de_tradutor(""))


class TestExtrairTradutor(unittest.TestCase):
    def zip_com(self, arquivos: dict[str, bytes]):
        import zipfile

        memoria = io.BytesIO()
        with zipfile.ZipFile(memoria, "w") as zip_:
            for nome, dados in arquivos.items():
                zip_.writestr(nome, dados)
        return zipfile.ZipFile(memoria)

    def test_guarda_so_o_que_o_tradutor_usa(self):
        zip_ = self.zip_com({
            "translate-en_pb-1_9/model/model.bin": b"modelo",
            "translate-en_pb-1_9/model/config.json": b"{}",
            "translate-en_pb-1_9/sentencepiece.model": b"sp",
            "translate-en_pb-1_9/stanza/en/tokenize/ewt.pt": b"nao precisa",
            "translate-en_pb-1_9/README.md": b"leia",
        })
        with tempfile.TemporaryDirectory() as pasta:
            manifesto = legendar.extrair_tradutor(zip_, Path(pasta))
            self.assertEqual(set(manifesto), {
                "model/model.bin", "model/config.json", "sentencepiece.model"})
            self.assertEqual((Path(pasta) / "model" / "model.bin").read_bytes(),
                             b"modelo")
            self.assertFalse((Path(pasta) / "stanza").exists())

    def test_recusa_caminho_que_sai_da_pasta(self):
        zip_ = self.zip_com({
            "en_es/model/../../../fora.txt": b"perigo",
            "en_es/model/model.bin": b"m",
            "en_es/sentencepiece.model": b"sp",
        })
        with tempfile.TemporaryDirectory() as pasta:
            with self.assertRaises(ErroLegenda):
                legendar.extrair_tradutor(zip_, Path(pasta) / "tradutor")
            self.assertFalse((Path(pasta).parent / "fora.txt").exists())

    def test_pacote_sem_o_modelo_e_recusado(self):
        zip_ = self.zip_com({"en_es/README.md": b"so isso"})
        with tempfile.TemporaryDirectory() as pasta:
            with self.assertRaises(ErroLegenda):
                legendar.extrair_tradutor(zip_, Path(pasta))


# ──────────────────────────────────────────────────────────────────────────────────────
# Modelo: manifesto, defesa de caminho e download
# ──────────────────────────────────────────────────────────────────────────────────────

TAMANHOS = {"config.json": 3, "tokenizer.json": 4, "vocabulary.txt": 5, "model.bin": 6}


class ComPastaDeModelos(unittest.TestCase):
    """Cada teste usa uma pasta de modelos temporária, nunca a de verdade."""

    def setUp(self):
        self._temporaria = tempfile.TemporaryDirectory()
        pasta = Path(self._temporaria.name)
        self._troca = mock.patch.object(legendar, "PASTA_DE_MODELOS", pasta)
        self._troca.start()

    def tearDown(self):
        self._troca.stop()
        self._temporaria.cleanup()

    def criar_modelo(self, manifesto: dict | None = TAMANHOS) -> Path:
        pasta = legendar.caminho_do_modelo("small")
        pasta.mkdir(parents=True)
        for nome, tamanho in TAMANHOS.items():
            (pasta / nome).write_bytes(b"x" * tamanho)
        if manifesto is not None:
            (pasta / legendar.MANIFESTO).write_text(json.dumps(manifesto), "utf-8")
        return pasta


class TestModeloPronto(ComPastaDeModelos):
    def test_com_manifesto_esta_pronto(self):
        self.criar_modelo()
        self.assertTrue(legendar.modelo_pronto("small"))
        self.assertTrue(legendar.estado_do_modelo("small")["pronto"])

    def test_sem_manifesto_nao_esta_pronto(self):
        self.criar_modelo(manifesto=None)
        self.assertFalse(legendar.modelo_pronto("small"))

    def test_arquivo_com_tamanho_errado_nao_esta_pronto(self):
        pasta = self.criar_modelo()
        (pasta / "model.bin").write_bytes(b"pela metade")
        self.assertFalse(legendar.modelo_pronto("small"))

    def test_manifesto_estragado_nao_esta_pronto(self):
        pasta = self.criar_modelo()
        (pasta / legendar.MANIFESTO).write_text("[1, 2", "utf-8")
        self.assertFalse(legendar.modelo_pronto("small"))


class TestDefesaDeCaminho(unittest.TestCase):
    def test_arquivos_validos_ignora_o_resto(self):
        itens = [{"path": nome, "size": tamanho} for nome, tamanho in TAMANHOS.items()]
        itens += [{"path": "README.md", "size": 10}, {"path": "../evil", "size": 1}]
        self.assertEqual(legendar.arquivos_validos(itens), TAMANHOS)

    def test_arquivos_validos_recusa_modelo_incompleto(self):
        with self.assertRaises(ErroLegenda):
            legendar.arquivos_validos([{"path": "model.bin", "size": 10}])
        with self.assertRaises(ErroLegenda):
            legendar.arquivos_validos({"nao": "é lista"})

    def test_nome_que_sai_da_pasta_e_recusado(self):
        with tempfile.TemporaryDirectory() as pasta:
            with self.assertRaises(ErroLegenda):
                legendar.dentro_da_pasta(Path(pasta), "../evil")
            self.assertEqual(
                legendar.dentro_da_pasta(Path(pasta), "model.bin").name, "model.bin"
            )


class TestBaixarModelo(ComPastaDeModelos):
    def abrir_de_mentira(self, url, tempo=30):
        nome = url.rsplit("/", 1)[-1]
        return RespostaDeMentira(b"x" * TAMANHOS[nome])

    def test_baixa_tudo_e_escreve_o_manifesto_por_ultimo(self):
        progresso = []
        with mock.patch.object(legendar, "listar_arquivos_do_repo",
                               return_value=dict(TAMANHOS)), \
             mock.patch.object(legendar, "abrir_url", self.abrir_de_mentira):
            pasta = legendar.baixar_modelo(
                "small", lambda lidos, total: progresso.append((lidos, total))
            )
        self.assertTrue(legendar.modelo_pronto("small"))
        self.assertEqual(progresso[-1], (18, 18))
        self.assertEqual(list(pasta.glob("*.part")), [])

    def test_cancelar_apaga_o_part_e_nao_marca_pronto(self):
        class Cancelado(Exception):
            pass

        def cancelar(lidos, total):
            raise Cancelado

        with mock.patch.object(legendar, "listar_arquivos_do_repo",
                               return_value=dict(TAMANHOS)), \
             mock.patch.object(legendar, "abrir_url", self.abrir_de_mentira):
            with self.assertRaises(Cancelado):
                legendar.baixar_modelo("small", cancelar)

        pasta = legendar.caminho_do_modelo("small")
        self.assertEqual(list(pasta.glob("*.part")), [])
        self.assertFalse((pasta / legendar.MANIFESTO).exists())
        self.assertFalse(legendar.modelo_pronto("small"))

    def test_download_incompleto_vira_erro(self):
        def curto(url, tempo=30):
            return RespostaDeMentira(b"x")

        with mock.patch.object(legendar, "listar_arquivos_do_repo",
                               return_value=dict(TAMANHOS)), \
             mock.patch.object(legendar, "abrir_url", curto):
            with self.assertRaises(ErroLegenda):
                legendar.baixar_modelo("small")
        self.assertFalse(legendar.modelo_pronto("small"))


if __name__ == "__main__":
    unittest.main()
