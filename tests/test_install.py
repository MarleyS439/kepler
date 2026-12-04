"""Testes do instalador: o que ele planeja em cada distribuição, sem instalar nada."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ("bash", "uname", "id", "awk", "grep", "tr", "dirname", "realpath", "cat", "ls")


class InstallerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "casa"
        self.bin = Path(tmp.name) / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        for tool in TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))
        # Sistema glibc sem nenhuma biblioteca opcional
        self.fake("ldd", "echo 'ldd (GNU libc) 2.36'")
        self.fake("ldconfig", "true")
        self.fake("curl", "exit 7")

    def fake(self, name, body):
        path = self.bin / name
        path.write_text(f"#!{shutil.which('bash')}\n{body}\n")
        path.chmod(0o755)

    def run_script(self, *args, script="install.sh", **env):
        return subprocess.run(
            [shutil.which("bash"), str(ROOT / script), *args], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
            env={"PATH": str(self.bin), "HOME": str(self.home), **env},
            start_new_session=True,
        )

    def test_packages_have_the_name_each_distro_uses(self):
        expected = {
            "apt-get": {"zstd", "libportaudio2", "pulseaudio-utils", "tesseract-ocr-por", "libnotify-bin", "wl-clipboard"},
            "dnf": {"zstd", "portaudio", "pulseaudio-utils", "tesseract-langpack-por", "libnotify"},
            "zypper": {"zstd", "libportaudio2", "tesseract-ocr-traineddata-por", "libnotify-tools"},
            "pacman": {"ollama", "portaudio", "libpulse", "tesseract-data-por"},
            "xbps-install": {"zstd", "portaudio", "tesseract-ocr-por", "libnotify"},
        }
        for manager, packages in expected.items():
            self.fake(manager, "exit 1")
            result = self.run_script("--dry-run")
            (self.bin / manager).unlink()
            self.assertEqual(result.returncode, 0, result.stderr)
            line = next(text for text in result.stdout.splitlines() if "Pacotes:" in text)
            self.assertLessEqual(packages, set(line.split()), manager)

    def test_only_what_is_missing_is_requested(self):
        self.fake("apt-get", "exit 1")
        # Saída longa: com 'ldconfig | grep -q' sob pipefail, encontrar cedo virava "não encontrado"
        self.fake("ldconfig", "for ((i=0; i<20000; i++)); do echo libportaudio.so.2; done")
        self.fake("tesseract", "echo por")
        for tool in ("tar", "gzip", "zstd", "paplay", "notify-send", "xdg-open", "xclip"):
            self.fake(tool, "true")
        result = self.run_script("--dry-run", XDG_SESSION_TYPE="x11")
        self.assertIn("nenhum, o sistema já tem tudo", result.stdout)

    def test_text_only_skips_audio(self):
        self.fake("apt-get", "exit 1")
        output = self.run_script("--dry-run", "--text", "--no-model").stdout
        self.assertNotIn("portaudio", output)
        self.assertNotIn("Voz:", output)
        self.assertNotIn("zstd", output)

    def test_unsupported_systems_are_refused_with_a_reason(self):
        self.fake("ldd", "echo 'musl libc (x86_64)' >&2; exit 1")
        result = self.run_script("--dry-run")
        self.assertEqual(result.returncode, 1)
        self.assertIn("musl", result.stderr)

    def test_never_touches_a_folder_it_did_not_create(self):
        self.fake("apt-get", "exit 1")
        folder = self.home / "documentos"
        folder.mkdir()
        (folder / "importante.txt").write_text("x")
        result = self.run_script("--yes", "--dir", str(folder))
        self.assertEqual(result.returncode, 1)
        self.assertEqual([p.name for p in folder.iterdir()], ["importante.txt"])

    def test_nothing_happens_without_confirmation(self):
        self.fake("apt-get", "exit 1")
        self.fake("df", "echo; echo 'x 9 9 99999 1% /'")
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("--yes", result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])


class UninstallerTest(unittest.TestCase):
    def uninstall(self, installed):
        with tempfile.TemporaryDirectory() as tmp:
            home, folder = Path(tmp) / "casa", Path(tmp) / "casa" / "app"
            (folder / ".venv").mkdir(parents=True)
            (home / ".voice_assistant").mkdir()
            (home / ".local/bin").mkdir(parents=True)
            (home / ".local/bin/jarvis").write_text("# criado pelo instalador do Jarvis\n")
            (folder / "main.py").write_text("")
            shutil.copy(ROOT / "uninstall.sh", folder)
            if installed:
                (folder / ".jarvis-install").touch()
            env = {**os.environ, "HOME": str(home)}
            env.pop("XDG_DATA_HOME", None)
            subprocess.run(["bash", str(folder / "uninstall.sh"), "--yes"], check=True, capture_output=True, env=env, timeout=30)
            return {str(p.relative_to(home)) for p in (folder, folder / "main.py", folder / ".venv", home / ".voice_assistant",
                                                       home / ".local/bin/jarvis") if p.exists()}

    def test_removes_the_installation_and_keeps_personal_data(self):
        self.assertEqual(self.uninstall(installed=True), {".voice_assistant"})

    def test_never_deletes_a_source_checkout(self):
        self.assertEqual(self.uninstall(installed=False), {"app", "app/main.py", ".voice_assistant"})


if __name__ == "__main__":
    unittest.main()
