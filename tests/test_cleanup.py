"""Testes unitários da limpeza completa de dados do usuário (preservando modelos e configs)."""

import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from memory.cleanup import delete_all_user_data  # noqa: E402


class DeleteAllUserDataTests(unittest.TestCase):
    def test_removes_user_data_and_preserves_models_and_configs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Dados gerados pelo app / modelo (devem ser removidos)
            for name in (
                "memoria.db",
                "memoria.db-wal",
                "memoria.db-shm",
                "notes.txt",
                "input_history",
                "audit.log",
                "perf.log",
                "cloudflare_uso.json",
                "knowledge.json",
                "knowledge.json.migrado",
            ):
                (root / name).write_text("dados", encoding="utf-8")

            for folder in ("historico", "scratch", "undo", "screenshots", "avaliacoes", "conversas"):
                sub = root / folder
                sub.mkdir()
                (sub / "item.txt").write_text("temp", encoding="utf-8")
                nested = sub / "sub"
                nested.mkdir()
                (nested / "nested.json").write_text("{}", encoding="utf-8")

            # Modelos e configurações (DEVEM ser preservados)
            models_dir = root / "modelos"
            (models_dir / "clip-texto").mkdir(parents=True)
            (models_dir / "yolox_nano.onnx").write_bytes(b"ONNX")
            (models_dir / "clip-texto" / "model.onnx").write_bytes(b"CLIP")
            (models_dir / "local.llamafile").write_bytes(b"LLAMA")
            (root / "settings.json").write_text('{"model":"qwen"}', encoding="utf-8")
            (root / "mcp.json").write_text('{"mcpServers":{}}', encoding="utf-8")
            (root / "remote_devices.json").write_text('[]', encoding="utf-8")

            stats = delete_all_user_data(root)
            self.assertEqual(stats["files"], 10)
            self.assertGreaterEqual(stats["items"], 12)

            # Verifica remoção
            for name in ("memoria.db", "memoria.db-wal", "notes.txt", "audit.log", "perf.log", "knowledge.json.migrado"):
                self.assertFalse((root / name).exists(), f"{name} deveria ter sido removido")
            for folder in ("historico", "scratch", "undo", "screenshots", "avaliacoes", "conversas"):
                self.assertEqual(list((root / folder).iterdir()), [], f"{folder} deveria estar vazia")

            # Verifica preservação intacta de modelos e configs
            self.assertEqual((models_dir / "yolox_nano.onnx").read_bytes(), b"ONNX")
            self.assertEqual((models_dir / "clip-texto" / "model.onnx").read_bytes(), b"CLIP")
            self.assertEqual((models_dir / "local.llamafile").read_bytes(), b"LLAMA")
            self.assertTrue((root / "settings.json").is_file())
            self.assertTrue((root / "mcp.json").is_file())
            self.assertTrue((root / "remote_devices.json").is_file())


if __name__ == "__main__":
    unittest.main()
