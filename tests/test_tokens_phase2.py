"""Testes da Fase 2: orçamento real por provedor, spill-to-scratch, resumo rolante e sanitização."""

import os
import stat
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config.paths import SCRATCH_DIR  # noqa: E402
from core import llm, privacy  # noqa: E402
from memory import memory  # noqa: E402
from memory.scratch_spill import read_scratch, spill_tool_output  # noqa: E402


class Phase2TokensTests(unittest.TestCase):
    def setUp(self) -> None:
        memory.reset_history()
        privacy.reset_sensitive_turn()

    def tearDown(self) -> None:
        memory.reset_history()
        privacy.reset_sensitive_turn()

    def test_12_turns_with_large_reads_stay_under_groq_and_local_budgets(self) -> None:
        system_original = memory.HISTORY[0]["content"]
        large_file = ("linha de codigo exemplo com detalhes tecnicos\n" * 180)  # ~8k chars

        for turn in range(1, 13):
            if turn == 1:
                memory.HISTORY.append({"role": "user", "content": "Meu projeto principal se chama Kepler e usa Qt6."})
                memory.HISTORY.append({"role": "assistant", "content": "Anotado: projeto Kepler em Qt6."})
            else:
                memory.HISTORY.append({"role": "user", "content": f"Analise o passo {turn} " + ("detalhe " * 80)})
                if turn in (3, 6, 9):
                    digest, _ref = spill_tool_output(f"t{turn}", turn, "filesystem", large_file)
                    memory.HISTORY.append({"role": "tool", "content": digest})
                memory.HISTORY.append({"role": "assistant", "content": f"Conclusão do passo {turn}: " + ("texto " * 120)})
            memory.collapse_turn_tools(1)
            memory.fit_history(provider="groq", tools_tokens=400, tool_output_cap=300, reply_reserve=700)

        # System prompt nunca é truncado
        self.assertEqual(memory.HISTORY[0]["content"], system_original)
        # Orçamento Groq (<= 4200 tok total) respeitado
        total_groq = memory.get_history_token_estimate() + 400 + 300 + 700
        self.assertLessEqual(total_groq, memory.PROVIDER_INPUT_BUDGETS["groq"])
        # Fato do turno 1 preservado no resumo rolante
        summary = memory.get_rolling_summary()
        self.assertIn("Kepler", summary)

        # Orçamento local (<= 7000 tok total) também respeitado
        memory.fit_history(provider="local", tools_tokens=450, tool_output_cap=300, reply_reserve=700)
        total_local = memory.get_history_token_estimate() + 450 + 300 + 700
        self.assertLessEqual(total_local, memory.PROVIDER_INPUT_BUDGETS["local"])

    def test_spill_to_scratch_permissions_and_read_back(self) -> None:
        big = "\n".join(f"item-{i}: valor {i * 10}" for i in range(120))
        digest, ref_id = spill_tool_output("utest2", 1, "filesystem", big)
        self.assertIsNotNone(ref_id)
        self.assertIn(f"ref={ref_id}", digest)
        path = SCRATCH_DIR / f"{ref_id}.txt"
        try:
            self.assertTrue(path.is_file())
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o600)
            chunk = read_scratch(ref_id or "", offset=0, limit=80)
            self.assertIn("item-0: valor 0", chunk)
            hit = read_scratch(ref_id or "", grep="item-99")
            self.assertIn("item-99: valor 990", hit)
        finally:
            path.unlink(missing_ok=True)

    def test_collapse_turn_tools_turns_large_output_into_receipt(self) -> None:
        memory.HISTORY.append({"role": "user", "content": "leia o arquivo"})
        memory.HISTORY.append({"role": "tool", "content": "Conteudo longo\n" + ("x" * 500) + " ref=spill_abc_1_fs"})
        memory.collapse_turn_tools(1)
        collapsed = memory.HISTORY[2]["content"]
        self.assertTrue(collapsed.startswith("[tool#1"))
        self.assertIn("ref=spill_abc_1_fs", collapsed)
        self.assertLess(len(collapsed), 200)

    def test_scrub_secrets_and_sensitive_turn_forces_local(self) -> None:
        sample = (
            "GEMINI_API_KEY=AIzaSyDummyKeyValueForTesting1234567\n"
            "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc.def\n"
            "password=supersecretpass\n"
            "sk-1234567890abcdef12345678\n"
            "-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n-----END RSA PRIVATE KEY-----"
        )
        cleaned = privacy.scrub_secrets(sample)
        self.assertNotIn("AIzaSyDummyKeyValueForTesting", cleaned)
        self.assertNotIn("supersecretpass", cleaned)
        self.assertNotIn("sk-1234567890abcdef12345678", cleaned)
        self.assertNotIn("MIIE...", cleaned)
        self.assertIn("***", cleaned)

        with patch("core.cloud.answering", return_value="gemini"):
            self.assertEqual(llm._cloud(), "gemini")
            privacy.mark_sensitive_turn()
            self.assertEqual(llm._cloud(), "")


if __name__ == "__main__":
    unittest.main()
