"""Respostas breves: a geração para no fim de uma frase, e o resto vem com "continue"."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core import agent as agent_module  # noqa: E402
from core.agent import Agent, AgentOutput, Reply, wants_detail  # noqa: E402
from core.llm import Chunk  # noqa: E402


def fake_stream(pieces, closed):
    """Imita o streaming do Ollama, em fragmentos, e registra se o gerador foi fechado antes do fim."""
    def stream(_messages, num_predict=700):
        try:
            for piece in pieces:
                yield Chunk(text=piece)
            yield Chunk(done=True, tokens=len(pieces), tokens_per_second=10.0)
        except GeneratorExit:
            closed.append(True)
            raise
    return stream


class BriefAnswerTest(unittest.TestCase):
    def generate(self, pieces, brief):
        closed, reply = [], Reply()
        with patch.object(agent_module.llm, "stream_chat", fake_stream(pieces, closed)):
            content, calls = Agent._generate([], [], AgentOutput(), reply, 0.0, 700, brief)
        return reply, content, calls, closed

    def test_stops_at_the_end_of_a_sentence(self):
        sentence = "Esta é uma frase de teste com algumas palavras. "
        reply, content, calls, closed = self.generate([sentence] * 30, 120)
        self.assertTrue(reply.shortened)
        self.assertTrue(closed, "o gerador precisa ser fechado para o Ollama parar de gerar")
        self.assertTrue(reply.text.endswith("palavras."))
        self.assertGreaterEqual(len(reply.text), 120)
        self.assertLess(len(reply.text), 120 + len(sentence))
        self.assertEqual(content, reply.text)
        self.assertEqual(calls, [])
        self.assertGreater(reply.tokens, 0)

    def test_short_answer_is_untouched(self):
        reply, _, _, closed = self.generate(["Tudo certo. ", "Pronto."], 120)
        self.assertFalse(reply.shortened)
        self.assertFalse(closed)
        self.assertEqual(reply.text, "Tudo certo. Pronto.")

    def test_never_stops_inside_a_code_block(self):
        pieces = ["Veja:\n```sh\n"] + ["echo uma linha bem comprida aqui.\n"] * 10 + ["```\n", "Pronto. ", "Depois mais."]
        reply, *_ = self.generate(pieces, 40)
        self.assertEqual(reply.text.count("```"), 2)
        self.assertTrue(reply.shortened)

    def test_does_not_stop_after_a_colon(self):
        pieces = ["x" * 50, " Os passos são:\n", "1. Abra o terminal.\n", "2. Rode o comando.\n"]
        reply, *_ = self.generate(pieces, 50)
        self.assertFalse(reply.text.rstrip().endswith(":"))

    def test_without_limit_everything_is_kept(self):
        sentence = "Frase. "
        reply, *_ = self.generate([sentence] * 40, None)
        self.assertFalse(reply.shortened)
        self.assertEqual(reply.text, (sentence * 40))

    def test_detail_requests_are_not_shortened(self):
        for query in ("explique como funciona o systemd", "me dê um passo a passo", "compare o cron e o systemd",
                      "escreva um script em bash", "continue", "como faço para instalar o docker"):
            self.assertTrue(wants_detail(query), query)
        for query in ("que horas são em Tóquio?", "quem descobriu o Brasil?", "qual o sentido geral disso?"):
            self.assertFalse(wants_detail(query), query)


if __name__ == "__main__":
    unittest.main()
