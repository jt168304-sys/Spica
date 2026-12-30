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


class ImageFormatTests(unittest.TestCase):
    def test_default_is_square_and_requested_aspect_ratios_are_preserved(self):
        from src.services.ferramentas import _formato_do_pedido, _tamanho

        self.assertEqual(_formato_do_pedido("desenha uma flor"), "quadrado")
        self.assertEqual(_tamanho(formato=_formato_do_pedido("imagem vertical para story")), (864, 1536))
        self.assertEqual(_tamanho(formato="16:9"), (1536, 864))


if __name__ == "__main__":
    unittest.main()
