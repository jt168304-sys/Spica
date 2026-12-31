import unittest
from unittest.mock import patch

from src.services import offline


class OfflineCommandTests(unittest.TestCase):
    def test_calculates_without_network(self):
        self.assertEqual(offline.executar_comando("quanto é 15% de 2300?"), "O resultado é 345.0.")
        self.assertEqual(offline.executar_comando("calcule 1250 vezes 1,15 dividido por 12"),
                         "O resultado é 119.7916666667.")

    @patch("src.services.acoes.criar_timer", return_value={"ok": True, "resultado": "timer iniciado"})
    def test_timer_is_handled_locally(self, criar_timer):
        self.assertEqual(offline.executar_comando("timer de 25 minutos"), "timer iniciado")
        criar_timer.assert_called_once_with(25.0, "Timer da Spica")

    @patch("src.services.acoes.criar_lembrete", return_value={"ok": True, "resultado": "alarme criado"})
    def test_alarm_is_handled_locally(self, criar_lembrete):
        self.assertEqual(offline.executar_comando("me lembra às 15:30 de estudar"), "alarme criado")
        criar_lembrete.assert_called_once_with("15:30", "estudar")

    @patch("src.services.acoes.preparar_sms", return_value={"ok": True, "resultado": "rascunho aberto"})
    def test_sms_only_opens_a_user_reviewable_draft(self, preparar_sms):
        self.assertEqual(
            offline.executar_comando("manda um SMS para +5511999999999 dizendo oi"),
            "rascunho aberto",
        )
        preparar_sms.assert_called_once_with("+5511999999999", "oi")

    @patch("src.services.acoes.criar_texto", return_value={"ok": True, "resultado": "nota salva"})
    def test_saves_portuguese_note_locally(self, criar_texto):
        self.assertEqual(offline.executar_comando("anota aí: comprar leite"), "nota salva")
        criar_texto.assert_called_once()
        self.assertEqual(criar_texto.call_args.args[1], "comprar leite")

    def test_asks_for_note_content_when_missing(self):
        self.assertEqual(offline.executar_comando("anota aí"), "Me diga o que devo anotar.")

    def test_freeform_chat_is_not_misclassified_as_an_offline_command(self):
        self.assertIsNone(offline.executar_comando("me conta uma história"))

    def test_basic_greetings_and_help_work_without_ai(self):
        self.assertIn("Tô aqui", offline.executar_comando("Oi, Spica!"))
        self.assertIn("Sem internet", offline.executar_comando("o que dá pra fazer offline?"))


class ImageFormatTests(unittest.TestCase):
    def test_default_is_square_and_requested_formats_are_detected(self):
        from src.services.ferramentas import _formato_do_pedido, _tamanho

        self.assertIsNone(_formato_do_pedido("desenha uma flor"))
        self.assertEqual(_tamanho(formato="quadrado"), (1024, 1024))
        self.assertEqual(_tamanho(formato=_formato_do_pedido("imagem vertical para story")), (864, 1536))
        self.assertEqual(_tamanho(formato="16:9"), (1536, 864))
        self.assertEqual(_formato_do_pedido("uma imagem de cores variadas, formato retrato"), "3:4")

    def test_requested_orientation_overrides_model_tool_argument(self):
        import json
        import tempfile
        from src.services import ferramentas

        with tempfile.TemporaryDirectory() as pasta:
            ferramentas.definir_pedido("uma imagem abstrata de cores variadas em formato vertical")
            ferramentas.pegar_imagens_geradas()
            with patch.object(ferramentas, "_pasta_imagens", return_value=pasta), \
                    patch.object(ferramentas, "_imagem_cloudflare", return_value=(b"fake-image", "")) as gerar, \
                    patch.object(ferramentas, "_analisar_imagem_gerada", return_value=""), \
                    patch.object(ferramentas, "_cerebro_refinar_prompt", side_effect=lambda pedido, prompt: prompt), \
                    patch("src.services.memoria.registrar_imagem"):
                resposta = json.loads(ferramentas.gerar_imagem(
                    assunto="colorful abstract composition", categoria="anime", formato="quadrado",
                ))

            self.assertTrue(resposta["ok"])
            gerar.assert_called_once()
            self.assertEqual(gerar.call_args.args[1:], (864, 1536))
            self.assertNotIn("anime", gerar.call_args.args[0].lower())
            self.assertIn("no people, no characters", gerar.call_args.args[0])
            ferramentas.pegar_imagens_geradas()

    def test_follow_up_uses_saved_visual_description(self):
        import json
        import tempfile
        from src.services import ferramentas

        with tempfile.TemporaryDirectory() as pasta:
            ferramentas.definir_pedido("faz uma imagem parecida com a imagem anterior")
            ferramentas.pegar_imagens_geradas()
            with patch.object(ferramentas, "_pasta_imagens", return_value=pasta), \
                    patch.object(ferramentas, "_imagem_cloudflare", return_value=(b"fake-image", "")) as gerar, \
                    patch.object(ferramentas, "_analisar_imagem_gerada", return_value=""), \
                    patch.object(ferramentas, "_cerebro_refinar_prompt", side_effect=lambda pedido, prompt: prompt), \
                    patch("src.services.memoria.ultima_imagem", return_value={
                        "caminho": "", "assunto": "abstract color composition", "prompt": "",
                        "observacao_visual": "blue and amber translucent ribbons on a black background",
                    }), \
                    patch("src.services.memoria.registrar_imagem"):
                resposta = json.loads(ferramentas.gerar_imagem(
                    assunto="abstract color composition", mesma_personagem=True,
                ))

            self.assertTrue(resposta["ok"])
            self.assertIn("blue and amber translucent ribbons", gerar.call_args.args[0])
            ferramentas.pegar_imagens_geradas()


class ImageMemoryMigrationTests(unittest.TestCase):
    def test_existing_image_database_migrates_with_empty_visual_description(self):
        import os
        import sqlite3
        import tempfile
        from src.services import memoria

        with tempfile.TemporaryDirectory() as pasta:
            with sqlite3.connect(os.path.join(pasta, "memoria.db")) as con:
                con.execute(
                    "CREATE TABLE imagens (id INTEGER PRIMARY KEY, caminho TEXT, assunto TEXT, prompt TEXT, criado REAL)"
                )
                con.execute("INSERT INTO imagens VALUES (1, 'old.jpg', 'old subject', 'old prompt', 1)")
            with patch.object(memoria, "_pasta", return_value=pasta):
                ultima = memoria.ultima_imagem()

        self.assertEqual(ultima["observacao_visual"], "")
        self.assertEqual(ultima["assunto"], "old subject")


class UserProfileTests(unittest.TestCase):
    def test_serious_name_preference_is_saved_and_added_to_prompt(self):
        import os
        import tempfile
        from src.services import memoria

        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, "perfil_usuario.json")
            with patch.object(memoria, "_caminho_perfil", return_value=caminho), \
                    patch.object(memoria, "_pasta", return_value=pasta):
                resposta = memoria.tratar_comando("Quando for algo mais sério, me chama de Nome Formal")
                bloco = memoria.bloco_prompt("oi")

            self.assertIn("Nome Formal", resposta)
            self.assertIn("Yui", bloco)
            self.assertIn("Nome Formal", bloco)
            self.assertIn("tom natural", bloco)

    def test_user_can_explicitly_correct_casual_name(self):
        import os
        import tempfile
        from src.services import memoria

        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, "perfil_usuario.json")
            with patch.object(memoria, "_caminho_perfil", return_value=caminho):
                self.assertIn("Combinado", memoria.tratar_comando("me chama de Yui"))
                self.assertEqual(memoria.perfil_usuario()["nome_casual"], "Yui")

    def test_forgetting_everything_also_removes_private_profile(self):
        import os
        import tempfile
        from src.services import memoria

        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, "perfil_usuario.json")
            with open(caminho, "w", encoding="utf-8") as arquivo:
                arquivo.write("{}")
            with patch.object(memoria, "_caminho_perfil", return_value=caminho), \
                    patch.object(memoria, "_pasta", return_value=pasta):
                memoria.apagar_tudo()
            self.assertFalse(os.path.exists(caminho))


if __name__ == "__main__":
    unittest.main()
