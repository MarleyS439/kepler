"""Kepler Eyes: detector, movimento e estabilidade, o gerente do processo, a habilidade e os pedidos."""

import os
import stat
import struct
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from eyes import detector, guard, manager, tracking  # noqa: E402
from eyes.manager import Eyes, EyesError  # noqa: E402


def candidates(*items):
    """Saída falsa do modelo: (posição na lista, classe, confiança, deslocamento e tamanho) para cada candidato."""
    raw = np.zeros((1, len(detector.GRID), 85), dtype=np.float32)
    raw[0, :, 4] = 0.0
    for index, label, score, offset, size in items:
        raw[0, index, :2] = offset
        raw[0, index, 2:4] = np.log(np.asarray(size, dtype=np.float32) / detector.GRID_STEP[index])
        raw[0, index, 4] = 1.0
        raw[0, index, 5 + label] = score
    return raw


class DetectorTest(unittest.TestCase):
    def test_decode_places_the_box(self):
        # Candidato da grade de passo 8, na célula (10, 5): centro em ((10 + 0,5) × 8, (5 + 0,5) × 8) = (84, 44)
        index = 5 * 52 + 10
        found = detector.decode(candidates((index, 0, 0.9, (0.5, 0.5), (40, 20))), ratio=1.0, width=416, height=416)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].name, "pessoa")
        x, y, w, h = found[0].box
        self.assertAlmostEqual(x * 416, 64, places=0)
        self.assertAlmostEqual(y * 416, 34, places=0)
        self.assertAlmostEqual(w * 416, 40, places=0)
        self.assertAlmostEqual(h * 416, 20, places=0)
        self.assertIsInstance(x, float, "as caixas vão em JSON")

    def test_overlapping_duplicates_and_weak_guesses_are_dropped(self):
        index = 5 * 52 + 10
        found = detector.decode(candidates((index, 67, 0.9, (0.5, 0.5), (40, 40)), (index + 1, 67, 0.8, (-0.4, 0.5), (40, 40)),
                                           (index + 200, 41, 0.2, (0.5, 0.5), (40, 40))), 1.0, 416, 416)
        self.assertEqual([d.name for d in found], ["celular"])

    def test_prepare_pads_like_yolox(self):
        image, ratio = detector.prepare(np.zeros((480, 640), dtype=np.uint8))
        self.assertEqual(image.shape, (1, 3, 416, 416))
        self.assertAlmostEqual(ratio, 0.65)
        self.assertEqual(image[0, 0, 0, 0], 0)
        self.assertEqual(image[0, 0, 415, 0], detector.PAD, "a parte de baixo fica preenchida")

    def test_sentences_in_portuguese(self):
        self.assertEqual(detector.describe(["pessoa"]), "uma pessoa")
        self.assertEqual(detector.describe(["pessoa", "celular", "celular", "copo"]), "uma pessoa, dois celulares e um copo")
        self.assertEqual(detector.describe(["garrafa", "garrafa"]), "duas garrafas")
        self.assertEqual(detector.describe(["cachorro-quente", "cachorro-quente", "ônibus", "ônibus"]), "dois cachorros-quentes e dois ônibus")
        self.assertEqual(detector.describe(["vaso de planta"] * 3), "três vasos de planta")
        self.assertEqual(len(detector.LABELS), 80)

    @unittest.skipUnless(manager.MODEL_FILE.is_file(), "modelo não baixado")
    def test_real_model_runs_on_gray(self):
        found = detector.Detector(manager.MODEL_FILE).detect(np.full((480, 640), 128, dtype=np.uint8))
        self.assertEqual(found, [], "uma imagem lisa não tem objetos")


class TrackingTest(unittest.TestCase):
    def test_motion_skips_still_scenes(self):
        motion, frame = tracking.Motion(), np.full((480, 640), 100, dtype=np.uint8)
        self.assertTrue(motion.should_analyze(frame, 0.0, False))
        motion.analyzed(frame, 0.0)
        self.assertFalse(motion.should_analyze(frame, 1.0, False))
        moved = frame.copy()
        moved[:, :320] = 180
        self.assertTrue(motion.should_analyze(moved, 1.0, False))
        self.assertTrue(motion.should_analyze(frame, tracking.CONFIRM_SECONDS + 0.1, True), "com algo à vista, confirma de tempos em tempos")
        self.assertFalse(motion.should_analyze(frame, tracking.CONFIRM_SECONDS + 0.1, False))

    def test_one_frame_mistakes_are_ignored(self):
        stable = tracking.Stable()
        self.assertFalse(stable.update(["pessoa", "gato"]))
        self.assertTrue(stable.update(["pessoa"]))
        self.assertEqual(stable.objects, {"pessoa": 1}, "o gato apareceu numa análise só")
        stable.update(["pessoa", "celular", "celular"])
        stable.update(["pessoa", "celular", "celular"])
        self.assertEqual(stable.listing(), [("celular", 2), ("pessoa", 1)])
        for _ in range(2):
            stable.update([])
        self.assertIn("pessoa", stable.objects, "some só depois de faltar em todas as últimas")
        stable.update([])
        self.assertEqual(stable.objects, {})


FAKE_WORKER = textwrap.dedent('''
    import json, os, sys, time
    mode = os.environ.get("FAKE_EYES", "ok")
    def emit(kind, **data):
        print(json.dumps({"type": kind, **data}), flush=True)
    if mode == "busy":
        emit("error", text="A câmera está em uso por outro programa.")
        sys.exit(3)
    emit("ready", seconds=0.1)
    emit("seen", objects=[{"name": "pessoa", "count": 1}], sentence="uma pessoa")
    if mode == "crash":
        counter = sys.argv[3] + ".vezes"
        times = int(open(counter).read()) if os.path.exists(counter) else 0
        open(counter, "w").write(str(times + 1))
        sys.exit(1)
    for line in sys.stdin:
        command = json.loads(line)
        if command["cmd"] == "snapshot":
            open(command["path"], "wb").write(b"jpeg")
            emit("snapshot", path=command["path"])
        elif command["cmd"] == "identify":
            emit("identified", name="uma caneca", score=0.62, others=["um copo"])
        elif command["cmd"] == "stop":
            break
''')


class ManagerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "worker.py").write_text(FAKE_WORKER)
        (self.folder / "modelo.onnx").write_bytes(b"x")
        for target in (patch.object(manager, "WORKER", self.folder / "worker.py"), patch.object(manager, "MODEL_FILE", self.folder / "modelo.onnx"),
                       patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.folder)})):
            target.start()
            self.addCleanup(target.stop)
        for target in (patch.object(guard, "screen_locked", return_value=False), patch.object(guard.Guard, "_watch_lock")):
            target.start()
            self.addCleanup(target.stop)
        self.eyes = Eyes()
        self.addCleanup(self.eyes.stop)
        self.changes = []
        self.eyes.listener = self.changes.append

    def wait(self, condition, limit=5.0):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(0.05)
        return False

    def test_start_see_snapshot_and_stop(self):
        self.eyes.start()
        self.assertTrue(self.wait(lambda: self.eyes.summary()["sentence"] == "uma pessoa"))
        self.assertTrue(self.eyes.summary()["ready"])
        path = self.eyes.snapshot()
        self.assertEqual(path.parent, self.folder, "a foto fica na pasta temporária da sessão")
        path.unlink()
        process = self.eyes._process
        self.eyes.stop()
        self.assertIsNotNone(process.poll(), "o processo encerra")
        self.assertFalse(self.eyes.summary()["on"])
        self.assertFalse(self.changes[-1]["on"])

    def test_busy_camera_is_not_retried(self):
        with patch.dict(os.environ, {"FAKE_EYES": "busy"}):
            self.eyes.start()
            self.assertTrue(self.wait(lambda: not self.eyes.on))
        state = self.eyes.summary()
        self.assertIn("em uso", state["error"])
        self.assertEqual(len(self.eyes._restarts), 1)

    def test_crashes_are_restarted_a_few_times(self):
        with patch.dict(os.environ, {"FAKE_EYES": "crash"}), patch.object(manager.time, "sleep", lambda _: None):
            self.eyes.start()
            self.assertTrue(self.wait(lambda: not self.eyes.on, limit=10))
        preview = next(self.folder.glob("*.vezes"))
        self.assertEqual(int(preview.read_text()), manager.MAX_RESTARTS + 1)
        self.assertIn("várias vezes", self.eyes.summary()["error"])

    def test_turns_itself_off_when_unused(self):
        reasons = []
        self.eyes.stopped_listener = reasons.append
        real_sleep = time.sleep
        with patch.object(manager, "IDLE_MINUTES", 0.001), patch.object(manager.time, "sleep", lambda _: real_sleep(0.05)):
            self.eyes.start()
            # O aviso vem depois do processo encerrar
            self.assertTrue(self.wait(lambda: reasons))
        self.assertFalse(self.eyes.on)
        self.assertIn("sem uso", reasons[0])

    def test_snapshot_needs_eyes_on(self):
        with self.assertRaises(EyesError):
            self.eyes.snapshot()
        with self.assertRaises(EyesError):
            self.eyes.identify()

    def test_identify_asks_the_worker(self):
        self.eyes.start()
        self.assertTrue(self.wait(lambda: self.eyes.summary()["ready"]))
        found = self.eyes.identify()
        self.assertEqual((found["name"], found["others"]), ("uma caneca", ["um copo"]))


    def test_pause_frees_the_camera_and_resume_brings_it_back(self):
        self.eyes.start()
        self.assertTrue(self.wait(lambda: self.eyes.summary()["ready"]))
        first = self.eyes._process
        self.eyes.pause(manager.HOWDY)
        self.assertIsNotNone(first.poll(), "o processo morre na hora")
        state = self.eyes.summary()
        self.assertTrue(state["on"])
        self.assertIn("Howdy", state["paused"])
        with self.assertRaises(EyesError):
            self.eyes.snapshot()
        self.eyes.pause(manager.LOCK)
        self.eyes.resume(manager.HOWDY)
        self.assertIsNone(self.eyes._process, "ainda bloqueada")
        self.assertIn("bloqueada", self.eyes.summary()["paused"])
        self.eyes.resume(manager.LOCK)
        self.assertTrue(self.wait(lambda: self.eyes.summary()["ready"]))
        self.assertIsNot(self.eyes._process, first)
        self.assertEqual(self.eyes.summary()["paused"], "")

    def test_starts_paused_when_the_screen_is_locked(self):
        with patch.object(guard, "screen_locked", return_value=True):
            self.eyes.start()
        self.assertIsNone(self.eyes._process)
        self.assertIn("bloqueada", self.eyes.summary()["paused"])


def _capability(card, capabilities, device_caps=0):
    """Monta uma struct v4l2_capability (104 bytes) para os testes de _query_capture."""
    buffer = bytearray(104)
    buffer[16:16 + len(card)] = card.encode()
    struct.pack_into("<II", buffer, 84, capabilities, device_caps)
    return bytes(buffer)


class DeviceDetectionTest(unittest.TestCase):
    """A câmera é descoberta sozinha, sem depender do v4l2-ctl: ioctl VIDIOC_QUERYCAP puro."""

    def _query(self, payload):
        def fake_ioctl(fd, request, buffer, mutate):
            buffer[:] = payload
            return 0
        with patch.object(manager.os, "open", return_value=7), \
             patch.object(manager.os, "close"), \
             patch.object(manager.fcntl, "ioctl", side_effect=fake_ioctl):
            return manager._query_capture("/dev/video0")

    def test_capture_node_returns_its_name(self):
        payload = _capability("USB2.0 PC CAMERA", manager._CAP_VIDEO_CAPTURE)
        self.assertEqual(self._query(payload), "USB2.0 PC CAMERA")

    def test_metadata_node_is_discarded(self):
        # Nó só de metadados (sem V4L2_CAP_VIDEO_CAPTURE), como /dev/video1
        self.assertIsNone(self._query(_capability("Integrated Camera", 0x00400000)))

    def test_device_caps_take_precedence_over_device_wide_caps(self):
        # O aparelho todo captura, mas este nó específico não: device_caps manda quando a flag está ligada
        payload = _capability("Integrated Camera", manager._CAP_VIDEO_CAPTURE | manager._CAP_DEVICE_CAPS, device_caps=0)
        self.assertIsNone(self._query(payload))

    def test_cannot_open_returns_none(self):
        with patch.object(manager.os, "open", side_effect=OSError):
            self.assertIsNone(manager._query_capture("/dev/video9"))

    def test_prefers_the_external_webcam_over_the_built_in(self):
        names = {"/dev/video0": "Integrated Camera", "/dev/video1": None,
                 "/dev/video2": "USB2.0 PC CAMERA", "/dev/video3": None}
        with patch.object(manager.glob, "glob", return_value=list(names)), \
             patch.object(manager, "_query_capture", side_effect=lambda path: names[path]):
            self.assertEqual(manager.detect_device(), "/dev/video2")

    def test_falls_back_to_the_lowest_capture_node_when_all_are_built_in(self):
        names = {"/dev/video2": "Integrated Camera", "/dev/video0": "Integrated Camera"}
        with patch.object(manager.glob, "glob", return_value=list(names)), \
             patch.object(manager, "_query_capture", side_effect=lambda path: names[path]):
            self.assertEqual(manager.detect_device(), "/dev/video0")

    def test_no_camera_detected(self):
        with patch.object(manager.glob, "glob", return_value=[]):
            self.assertIsNone(manager.detect_device())

    def test_env_variable_wins_over_detection(self):
        with patch.object(manager, "ENV_DEVICE", "/dev/video5"), \
             patch.object(manager, "detect_device") as detect:
            self.assertEqual(manager.resolve_device(), "/dev/video5")
            detect.assert_not_called()

    def test_resolve_falls_back_when_nothing_is_found(self):
        with patch.object(manager, "ENV_DEVICE", ""), \
             patch.object(manager, "detect_device", return_value=None):
            self.assertEqual(manager.resolve_device(), "/dev/video0")


class GuardTest(unittest.TestCase):
    def test_recognizes_howdy(self):
        self.assertTrue(guard.is_howdy(b"/usr/bin/python3\0/lib/security/howdy/compare.py\0marley\0"))
        self.assertTrue(guard.is_howdy(b"/usr/bin/python3\0/usr/bin/howdy\0add\0"))
        self.assertFalse(guard.is_howdy(b"/usr/bin/python3\0main.py\0"))
        self.assertFalse(guard.is_howdy(b"vim\0notas\0mais\0howdy/compare.py\0"), "só o começo da linha de comando conta")

    def test_pauses_while_howdy_runs(self):
        events, processes = [], {"1": b"init\0"}
        watcher = guard.Guard(lambda r: events.append(("pausa", r)), lambda r: events.append(("volta", r)))
        with patch.object(guard.os, "listdir", side_effect=lambda _: list(processes)), \
                patch.object(guard, "_command_line", side_effect=lambda pid: processes.get(pid, b"")), \
                patch.object(guard, "screen_locked", return_value=False), patch.object(guard.Guard, "_watch_lock"):
            watcher.start()
            processes["50"] = b"/usr/bin/python3\0/lib/security/howdy/compare.py\0marley\0"
            time.sleep(0.3)
            self.assertTrue(watcher.howdy_running)
            del processes["50"]
            time.sleep(0.3)
            watcher.stop()
        self.assertEqual(events, [("pausa", "howdy"), ("volta", "howdy")])

    def test_follows_the_screen_lock(self):
        events = []
        monitor = MagicMock()
        monitor.stdout = iter(["/ScreenSaver: org.freedesktop.ScreenSaver.ActiveChanged (true,)\n",
                               "/ScreenSaver: org.freedesktop.ScreenSaver.ActiveChanged (false,)\n"])
        watcher = guard.Guard(lambda r: events.append(("pausa", r)), lambda r: events.append(("volta", r)))
        with patch.object(guard.subprocess, "Popen", return_value=monitor):
            watcher._watch_lock()
        self.assertEqual(events, [("pausa", "lock"), ("volta", "lock")])


class ModelTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        target = patch.object(manager, "MODEL_FILE", Path(folder.name) / "modelos" / "yolox_nano.onnx")
        target.start()
        self.addCleanup(target.stop)

    def test_offline_without_model(self):
        with self.assertRaises(EyesError) as raised:
            manager.ensure_model(offline=True)
        self.assertIn("offline", str(raised.exception))

    def test_wrong_download_is_discarded(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.iter_content.return_value = [b"isto nao e o modelo"]
        with patch("requests.get", return_value=response), self.assertRaises(EyesError):
            manager.ensure_model()
        self.assertFalse(manager.MODEL_FILE.exists())
        self.assertEqual(list(manager.MODEL_FILE.parent.iterdir()), [])


class SkillTest(unittest.TestCase):
    def test_answers(self):
        from skills.eyes import skill

        fake = MagicMock(on=True)
        with patch.object(skill, "eyes", fake):
            fake.summary.return_value = {"on": True, "ready": True, "sentence": "uma pessoa e um copo", "error": ""}
            self.assertEqual(skill.look(), "Estou vendo uma pessoa e um copo.")
            fake.summary.return_value = {"on": True, "ready": True, "sentence": "", "error": ""}
            self.assertIn("Não reconheço", skill.look())
            fake.summary.return_value = {"on": True, "ready": False, "sentence": "", "error": ""}
            self.assertIn("abrindo a câmera", skill.look())
            fake.summary.return_value = {"on": False, "ready": False, "sentence": "", "error": ""}
            self.assertEqual(skill.look(), skill.OFF)

    def test_turning_on_resumes_a_pending_request(self):
        """Pediu para ver com os olhos desligados; ligar por comando/interface atende sozinho, sem repetir."""
        import time

        from skills.eyes import requests, skill

        with patch.object(skill, "eyes", MagicMock(on=False)), patch.object(skill, "_wait_ready"), \
                patch.object(skill, "ask", return_value="Vejo uma pessoa de camiseta azul.") as ask:
            requests._pending = ("ask", time.monotonic() + 60, "Descreva essa pessoa.")
            answer = skill.start()  # como /eyes on ou a alternância da interface (sem 'then')
        self.assertEqual(answer, "Liguei os olhos. Vejo uma pessoa de camiseta azul.")
        ask.assert_called_once_with("Descreva essa pessoa.")
        self.assertIsNone(requests._pending)  # consumido

    def test_turning_on_ignores_an_expired_request(self):
        import time

        from skills.eyes import requests, skill

        with patch.object(skill, "eyes", MagicMock(on=False)), patch.object(skill, "describe") as describe:
            requests._pending = ("describe", time.monotonic() - 1, "")  # passou do prazo
            answer = skill.start()
        self.assertIn("Olhos ligados", answer)
        describe.assert_not_called()
        self.assertIsNone(requests._pending)

    def test_offers_to_turn_on_instead_of_refusing(self):
        from skills.eyes import requests
        from skills.registry import registry

        with patch.object(manager.eyes, "_wanted", False):
            self.assertIn("eyes", [t["function"]["name"] for t in registry.to_ollama_tools("veja o que estou mostrando na câmera")])
            self.assertIn("Quer que eu ligue", registry.execute("eyes", action="identify"))
        self.assertEqual(requests._pending[0], "identify")
        calls = []
        with patch.object(requests, "eyes", MagicMock(on=False)):
            requests.handle("sim, pode ligar", lambda skill, **args: calls.append(args) or "ok")
        self.assertEqual(calls, [{"action": "start", "then": "identify"}])
        with patch.object(requests, "eyes", MagicMock(on=False)):
            requests.offer("look")
            self.assertEqual(requests.handle("não", lambda *a, **k: "x"), "Tudo bem, a câmera continua desligada.")
            self.assertIsNone(requests.handle("sim", lambda *a, **k: "x"), "a pergunta vale uma vez")

    def test_its_me_and_the_follow_up(self):
        from skills.eyes import requests

        calls = []
        fake = MagicMock(on=True)
        fake.summary.return_value = {"sentence": "uma pessoa e um celular"}
        with patch.object(requests, "eyes", fake):
            self.assertIn("é você que estou vendo", requests.handle("Essa pessoa sou eu.", lambda *a, **k: "x"))
            requests.handle("sim", lambda skill, **args: calls.append(args) or "ok")
            fake.summary.return_value = {"sentence": "um copo"}
            self.assertIsNone(requests.handle("sou eu", lambda *a, **k: "x"), "sem pessoa à vista, não é com os olhos")
        self.assertEqual(calls, [{"action": "identify"}])

    def test_the_model_is_told_what_the_eyes_see(self):
        from core import agent

        messages = [{"role": "system", "content": "prompt"}, {"role": "user", "content": "essa pessoa sou eu"}]
        with patch.object(manager.eyes, "summary", return_value={"on": True, "sentence": "uma pessoa", "paused": ""}):
            agent._add_senses(messages, 1)
        self.assertEqual(messages[0]["content"], "prompt", "o início da conversa não muda")
        self.assertIn("vendo agora uma pessoa", messages[1]["content"])
        self.assertEqual(messages[2]["role"], "user")
        with patch.object(manager.eyes, "summary", return_value={"on": False}):
            agent._add_senses(messages, 1)
        self.assertEqual(len(messages), 3)

    def test_identify_names_the_object_in_portuguese(self):
        from skills.eyes import skill

        cases = {
            "A man is sitting in a room, holding up a spiral notebook in front of the camera.": "Parece um caderno.",
            "A person is holding a small white box of medicine close to the camera.": "Parece uma caixa de remédio branca.",
            "A woman shows a smartphone to the camera, the screen is on.": "Parece um celular.",
            "A person holds a blue pen in their right hand near their face.": "Parece uma caneta azul.",
            "A girl is holding a picture of a cat.": "Parece uma foto.",
        }
        for description, expected in cases.items():
            with patch.object(skill, "_look_closely", return_value=description), patch.object(skill, "_recognize", return_value=None):
                self.assertEqual(skill.identify(), expected)
        self.assertEqual(skill.held_object("A man is holding his hand up to the camera."), "")
        self.assertEqual(skill.held_object("A dog sits on a porch."), "")

    def test_identify_tries_the_quick_recognizer_first(self):
        from eyes import open_vocab
        from skills.eyes import skill

        slow = MagicMock(return_value="A person is holding up a spiral notebook in front of the camera.")
        with patch.object(open_vocab, "model_ready", return_value=True), patch.object(skill, "_look_closely", slow):
            with patch.object(manager.eyes, "identify", return_value={"name": "uma caneca", "others": ["um copo"]}):
                self.assertEqual(skill.identify(), "Parece uma caneca, ou talvez um copo.")
            with patch.object(manager.eyes, "identify", return_value={"name": "um grampeador", "others": []}):
                self.assertEqual(skill.identify(), "Parece um grampeador.")
            slow.assert_not_called()
            # Sem certeza, quem responde é o modelo visual
            with patch.object(manager.eyes, "identify", return_value={"name": "", "others": []}):
                self.assertEqual(skill.identify(), "Parece um caderno.")
        slow.assert_called_once()

    def test_missing_recognizer_downloads_in_the_background(self):
        from eyes import open_vocab
        from skills.eyes import skill

        with patch.object(open_vocab, "model_ready", return_value=False), patch.object(skill, "_download_in_background") as download, \
                patch.object(manager.eyes, "identify") as quick:
            self.assertIsNone(skill._recognize())
        download.assert_called_once()
        quick.assert_not_called()

    def test_visual_model_always_gets_the_long_question(self):
        # Perguntas curtas fazem o moondream responder só "urn"
        from skills.eyes import skill

        self.assertEqual(skill.VISUAL_PROMPT, "Describe this image.")

    def test_read_cleans_up_the_snapshot(self):
        from skills.eyes import skill

        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / "foto.jpg"
            photo.write_bytes(b"x")
            fake = MagicMock()
            fake.snapshot.return_value = photo
            with patch.object(skill, "eyes", fake), patch("skills.vision.skill.VisionSkill._run_ocr", return_value="PROMOÇÃO 50%"):
                self.assertEqual(skill.read(), "Li isto:\nPROMOÇÃO 50%")
            self.assertFalse(photo.exists())


class RequestsTest(unittest.TestCase):
    def route(self, text, on):
        from skills.eyes import requests

        calls = []
        requests._pending = None
        with patch.object(requests, "eyes", MagicMock(on=on)):
            requests.handle(text, lambda skill, **args: calls.append(args["action"]) or "ok")
        return calls

    def test_phrases(self):
        cases = [
            ("Kepler, eu preciso que você vejo o que está exibindo aqui agora para ti.", False, "identify"),
            ("Kepler use a sua habilidade de olhos e veja o que estou exibindo.", True, "identify"),
            ("o que eu estou segurando?", False, "identify"),
            ("que objeto é esse?", False, "identify"),
            ("olha isso", True, "identify"),
            ("olha isso", False, None),
            ("o que é isso?", True, "identify"),
            ("o que é isso?", False, None),
            ("o que você está vendo?", False, "look"),
            ("Kepler, o que você vê agora", True, "look"),
            ("Kepler, olhe ao redor", True, "look"),
            ("descreva o que você está vendo", True, "describe"),
            # "Descreva essa pessoa." caía no modelo de texto (sem visão) e dava resposta sem sentido
            ("Descreva essa pessoa.", False, "ask"),
            ("Descreva essa pessoa.", True, "ask"),
            ("descreva a pessoa", True, "ask"),
            ("descreva", True, "describe"),
            ("descreva", False, None),
            ("descreva isso", True, "describe"),
            ("descreva o processo de fotossíntese", False, None),
            ("descreva o processo de fotossíntese", True, None),
            ("leia o que estou mostrando", True, "read"),
            ("leia isso", False, None),
            ("o que você acha disso?", True, None),
            ("veja o tempo amanhã", True, None),
            ("olha o que eu tenho na agenda", True, None),
            ("O que é isso que estou exibindo?", False, "identify"),
            ("O que essa pessoa nos seus olhos está fazendo?", False, "activity"),
            ("o que eu estou fazendo?", True, "activity"),
            ("o que eu estou fazendo?", False, None),
            ("o que estou mostrando para a câmera?", False, "identify"),
            ("Você deve usar os eyes e ver o que tem.", False, "look"),
            ("usa os olhos e vê o que tem aí", True, "look"),
            ("Kepler, use o eyes", True, "look"),
            ("o que tem pra hoje?", True, None),
            ("Kepler", True, None),
            ("Kepler, por favor", False, None),
            ("o que está exibindo na tela?", True, None),
            ("o que estou exibindo na tela?", True, None),
        ]
        for text, on, action in cases:
            self.assertEqual(self.route(text, on), [action] if action else [], text)

    def test_command_phrases(self):
        import re

        from ui import commands

        command = next(c for c in commands.COMMANDS if c.names[0] == "/eyes")
        words = [re.fullmatch(command.pattern, phrase, re.IGNORECASE)[1] for phrase in
                 ("ligue os olhos", "desligue os olhos", "ativar o Kepler Eyes", "feche os seus olhos")]
        self.assertEqual([w.lower() for w in words], ["ligue", "desligue", "ativar", "feche"])
        self.assertIsNone(re.fullmatch(command.pattern, "ligue a luz", re.IGNORECASE))

    def test_eyes_command_runs_with_the_real_activity_indicator(self):
        """/eyes on mostrava o indicador chamando 'activity' como função e derrubava o assistente."""
        from skills.eyes import skill
        from ui import commands

        notices = []
        with patch.object(skill, "start", return_value="Olhos ligados."), patch.object(skill, "stop", return_value="Olhos desligados."), \
                patch.object(commands, "notice", lambda text, *args: notices.append(text)):
            self.assertTrue(commands.handle_command("/eyes on"))
            self.assertTrue(commands.handle_command("desligue os olhos"))
        self.assertEqual(notices, ["Olhos ligados.", "Olhos desligados."])

    def test_a_broken_command_does_not_close_kepler(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("kepler_main", SRC_DIR.parent / "main.py")
        main = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(main)
        notices = []
        with patch("ui.commands.handle_command", side_effect=TypeError("quebrou")), \
                patch("ui.render.notice", lambda text, *args: notices.append(text)), patch("sys.stderr"):
            self.assertTrue(main._run_command("/eyes on"))
        self.assertIn("quebrou", notices[0])

class ScreenOrCameraTest(unittest.TestCase):
    def test_screen_requests_never_get_the_eyes(self):
        from skills.registry import registry

        def tools(text):
            return [t["function"]["name"] for t in registry.to_ollama_tools(text)]

        with patch.object(manager.eyes, "_wanted", True):
            for text in ("o que está exibindo na tela?", "veja o que está na minha tela", "olha a minha tela", "leia o que está na tela"):
                self.assertNotIn("eyes", tools(text), text)
                self.assertIn("desktop", tools(text), text)
            for text in ("o que você vê na câmera?", "o que estou segurando na mão?"):
                self.assertNotIn("desktop", tools(text), text)


class OpenVocabularyTest(unittest.TestCase):
    NAMES = ["uma caneca", "um copo", "parede"]
    BACKGROUND = np.array([False, False, True])

    def test_center_needs_confidence_and_ignores_the_background(self):
        from eyes import open_vocab

        center = open_vocab.Center(self.NAMES, self.BACKGROUND)
        self.assertTrue(center.update(np.array([0.7, 0.2, 0.1])))
        self.assertEqual(center.current[0], "uma caneca")
        self.assertEqual(center.current[2], ["um copo"])
        # Uma leitura diferente não basta para trocar: as últimas são somadas
        self.assertFalse(center.update(np.array([0.3, 0.6, 0.1])))
        self.assertEqual(center.current[0], "uma caneca")
        # A parede ganhando com folga: nada no centro
        center = open_vocab.Center(self.NAMES, self.BACKGROUND)
        center.update(np.array([0.1, 0.05, 0.85]))
        self.assertIsNone(center.current)

    def test_vocabulary_and_vectors_match(self):
        from eyes import open_vocab

        rows = open_vocab.read_vocabulary()
        data = np.load(open_vocab.VOCABULARY_VECTORS)
        self.assertEqual([name for _, name, _ in rows], list(data["names"]))
        self.assertEqual(data["vectors"].shape, (len(rows), 512))
        self.assertEqual(str(data["model"]), open_vocab.MODEL_ID)


class WorkerIdentifyTest(unittest.TestCase):
    def make(self):
        from PIL import Image

        from eyes import worker

        eyes = object.__new__(worker.Eyes)
        eyes.emit = MagicMock()
        eyes.camera = MagicMock()
        eyes.camera.next.side_effect = lambda after, timeout: (None, after + 1)
        eyes.camera.latest_color.return_value = Image.new("RGB", (64, 48))
        eyes._recognizer, eyes._release = None, None
        eyes._recognizer_lock = __import__("threading").Lock()
        self.addCleanup(lambda: eyes._release and eyes._release.cancel())
        return worker, eyes

    def test_identify_loads_once_reads_a_few_frames_and_lets_go(self):
        from eyes import open_vocab

        worker, eyes = self.make()
        recognizer = MagicMock(names=["uma caneca", "um copo", "parede"], background=np.array([False, False, True]))
        recognizer.embedding.return_value = np.ones(512, np.float32)
        recognizer.probabilities_from.return_value = np.array([0.8, 0.15, 0.05])
        with patch.object(open_vocab, "Recognizer", return_value=recognizer) as load:
            eyes._identify()
            eyes._identify()
        load.assert_called_once()
        self.assertEqual(recognizer.probabilities_from.call_count, 2 * open_vocab.WINDOW)
        kind, data = eyes.emit.call_args.args[0], eyes.emit.call_args.kwargs
        self.assertEqual((kind, data["name"], data["others"]), ("identified", "uma caneca", []))
        self.assertEqual(len(data["embedding"]), 512, "o vetor do CLIP vai junto, para ensinar e reconhecer objetos")
        self.assertTrue(eyes._release.is_alive(), "o modelo sai da memória depois de um tempo")
        eyes._release.cancel()
        eyes._drop_recognizer()
        self.assertIsNone(eyes._recognizer)

    def test_identify_reports_a_broken_model(self):
        from eyes import open_vocab

        worker, eyes = self.make()
        with patch.object(open_vocab, "Recognizer", side_effect=OSError("arquivo ruim")):
            eyes._identify()
        self.assertEqual(eyes.emit.call_args.args[0], "identified")
        self.assertIn("não abriu", eyes.emit.call_args.kwargs["error"])


class WorkerFilesTest(unittest.TestCase):
    def test_snapshots_are_private_and_atomic(self):
        from PIL import Image

        from eyes import worker

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "foto.jpg"
            worker._save_private(Image.new("L", (8, 8)), path, quality=70)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["foto.jpg"])


class TaughtObjectsTest(unittest.TestCase):
    """Objetos que o usuário ensina mostrando à câmera: guarda só o vetor do CLIP e o rótulo."""

    def store(self):
        from eyes import open_vocab

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return open_vocab.Taught(Path(folder.name) / "objetos.npz")

    @staticmethod
    def unit(index):
        vector = np.zeros(512, np.float32)
        vector[index] = 1.0
        return vector

    def test_learns_matches_persists_and_forgets(self):
        from eyes import open_vocab

        store = self.store()
        self.assertIsNone(store.match(self.unit(0)), "nada ensinado ainda")
        store.add("minha caneca", self.unit(0))
        store.add("meu crachá", self.unit(1))
        near = self.unit(0)
        near[2] = 0.05  # quase igual ao vetor da caneca
        self.assertEqual(store.match(near)[0], "minha caneca")
        self.assertIsNone(store.match(self.unit(7)), "vetor diferente não reconhece nada")
        # Persiste no disco, só com o vetor e o rótulo
        reopened = open_vocab.Taught(store.path)
        self.assertEqual(sorted(reopened.labels), ["meu crachá", "minha caneca"])
        self.assertEqual(stat.S_IMODE(store.path.stat().st_mode), 0o600)
        # Reaprender o mesmo rótulo substitui, não duplica
        store.add("minha caneca", self.unit(3))
        self.assertEqual(store.labels.count("minha caneca"), 1)
        # Esquecer ignora a caixa; esquecer o que não existe não quebra
        self.assertTrue(store.remove("Minha Caneca"))
        self.assertFalse(store.remove("inexistente"))
        self.assertEqual(store.labels, ["meu crachá"])


class TeachSkillTest(unittest.TestCase):
    def setUp(self):
        from eyes import open_vocab

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        target = patch.object(open_vocab, "TAUGHT_FILE", Path(folder.name) / "objetos.npz")
        target.start()
        self.addCleanup(target.stop)

    def test_learn_recognize_list_and_forget(self):
        from skills.eyes import skill

        vector = [1.0] + [0.0] * 511
        with patch.object(skill, "_recognize", return_value={"embedding": vector}):
            self.assertIn("Guardei", skill.learn("minha caneca"))
        self.assertIn("minha caneca", skill.learned())
        # Um objeto ensinado tem prioridade sobre o nome genérico do reconhecimento aberto
        reply = {"name": "um copo", "others": [], "embedding": vector}
        with patch.object(skill, "_recognize", return_value=reply):
            self.assertEqual(skill.identify(), "Parece minha caneca.")
        self.assertIn("esqueci", skill.forget("minha caneca").lower())
        self.assertIn("ainda não me ensinou", skill.learned().lower())

    def test_learn_without_a_name_asks_for_one(self):
        from skills.eyes import skill

        self.assertIn("como quer que eu chame", skill.learn("  "))


class SceneLanguageTest(unittest.TestCase):
    """Com um modelo que fala português, descreve direto em PT; com o moondream, descreve em inglês e traduz."""

    def scene(self, model):
        from skills.eyes import skill

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        photo = Path(folder.name) / "foto.jpg"
        photo.write_bytes(b"x")
        fake = MagicMock()
        fake.snapshot.return_value = photo
        asked = {}

        def ask(_model, _image, prompt):
            asked["prompt"] = prompt
            return "a person waving at the camera" if model.startswith("moondream") else "uma pessoa acenando para a câmera"

        with patch.object(skill, "eyes", fake), \
             patch("skills.vision.skill.VisionSkill._find_available_vlm", return_value=model), \
             patch("skills.vision.skill.VisionSkill._prepare_image_base64", return_value="BASE64"), \
             patch.object(skill, "_ask_visual_model", side_effect=ask), \
             patch.object(skill, "_to_portuguese", side_effect=lambda text, task: f"traduzido: {text}"):
            answer = skill.describe()
        return answer, asked["prompt"]

    def test_portuguese_model_skips_the_translation(self):
        from skills.eyes import skill

        answer, prompt = self.scene("qwen2.5vl:3b")
        self.assertEqual(answer, "uma pessoa acenando para a câmera")
        self.assertEqual(prompt, skill.SCENE_PT)

    def test_english_model_is_translated(self):
        from skills.eyes import skill

        answer, prompt = self.scene("moondream:latest")
        self.assertEqual(answer, "traduzido: a person waving at the camera")
        self.assertEqual(prompt, skill.VISUAL_PROMPT)


class TeachRoutingTest(unittest.TestCase):
    def run_phrase(self, text, on=True, taught=None):
        from eyes import open_vocab
        from skills.eyes import requests

        calls = []
        requests._pending = None
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with patch.object(open_vocab, "TAUGHT_FILE", Path(folder.name) / "o.npz"), \
             patch.object(requests, "eyes", MagicMock(on=on)):
            if taught:
                store = open_vocab.Taught()
                for name in taught:
                    store.add(name, np.ones(512, np.float32))
            result = requests.handle(text, lambda skill, **args: calls.append(args) or "ok")
        return result, calls

    def test_learn_and_list_phrases(self):
        _, calls = self.run_phrase("guarde isto como minha caneca azul")
        self.assertEqual(calls, [{"action": "learn", "label": "minha caneca azul"}])
        _, calls = self.run_phrase("isto é o meu crachá da empresa")
        self.assertEqual(calls, [{"action": "learn", "label": "o meu crachá da empresa"}])
        _, calls = self.run_phrase("o que você aprendeu a reconhecer?")
        self.assertEqual(calls, [{"action": "learned"}])

    def test_forget_only_hijacks_taught_objects(self):
        result, calls = self.run_phrase("esquece isso", taught=["minha caneca"])
        self.assertEqual((result, calls), (None, []), "não sequestra um 'esquece' comum")
        _, calls = self.run_phrase("esqueça minha caneca", taught=["minha caneca"])
        self.assertEqual(calls, [{"action": "forget", "label": "minha caneca"}])
        _, calls = self.run_phrase("esqueça tudo o que aprendeu", taught=["minha caneca"])
        self.assertEqual(calls[0]["action"], "forget")


if __name__ == "__main__":
    unittest.main()


class FeedbackFixesTest(unittest.TestCase):
    """Correções das avaliações de 06–07/12: perguntas sobre a pessoa, foto, retrato e leitura pelo modelo visual."""

    def route(self, text, on):
        from skills.eyes import requests

        calls = []
        requests._pending = None
        with patch.object(requests, "eyes", MagicMock(on=on)):
            requests.handle(text, lambda skill, **args: calls.append(args) or "ok")
        return calls

    def test_questions_about_the_person_go_to_the_camera_with_the_question(self):
        for text in ("Qual a cor do meu cabelo?", "Qual a cor do cabelo da pessoa que você vê?", "Estou de óculos?",
                     "Eu estou acenando?", "Como você me vê?"):
            self.assertEqual(self.route(text, False), [{"action": "ask", "question": text.rstrip("?")}], text)
        self.assertEqual(self.route("O que você acha dessa pessoa?", True)[0]["action"], "ask")
        self.assertEqual(self.route("Você consegue tirar uma foto minha?", False), [{"action": "photo"}])
        self.assertEqual(self.route("Quero que você me descreva e gere uma imagem de como você me vê.", True), [{"action": "portrait"}])
        self.assertEqual(self.route("Sim, o que estou fazendo agora?", True), [{"action": "activity"}])
        for text in ("Quais roupas devo levar na viagem?", "qual a cor do céu?", "como eu faço café?", "como eu estou?"):
            self.assertEqual(self.route(text, False), [], text)

    def test_the_question_survives_turning_the_camera_on(self):
        from skills.eyes import requests

        requests.offer("ask", "Qual a cor do meu cabelo")
        calls = []
        with patch.object(requests, "eyes", MagicMock(on=False)):
            requests.handle("sim", lambda skill, **args: calls.append(args) or "ok")
        self.assertEqual(calls, [{"action": "start", "then": "ask", "question": "Qual a cor do meu cabelo"}])

    def test_ask_sends_the_exact_question_to_the_visual_model(self):
        from skills.eyes import skill

        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / "foto.jpg"
            photo.write_bytes(b"x")
            asked = {}
            with patch.object(skill, "eyes", MagicMock(snapshot=MagicMock(return_value=photo))), \
                 patch("skills.vision.skill.VisionSkill._find_available_vlm", return_value="qwen2.5vl:3b"), \
                 patch("skills.vision.skill.VisionSkill._prepare_image_base64", return_value="BASE64"), \
                 patch.object(skill, "_ask_visual_model", side_effect=lambda m, i, prompt: asked.setdefault("p", prompt) and "Seu cabelo é preto e cacheado."), \
                 patch.object(skill, "_to_portuguese", side_effect=lambda text, task: text):
                self.assertEqual(skill.ask("Qual a cor do meu cabelo?"), "Seu cabelo é preto e cacheado.")
        self.assertIn("Qual a cor do meu cabelo?", asked["p"])

    def test_photo_is_saved_privately_in_pictures(self):
        from skills.eyes import skill

        with tempfile.TemporaryDirectory() as folder:
            shot = Path(folder) / "quadro.jpg"
            shot.write_bytes(b"jpeg")
            with patch.object(skill, "eyes", MagicMock(snapshot=MagicMock(return_value=shot))), \
                 patch.object(skill, "_pictures", return_value=Path(folder) / "Imagens" / "Kepler"):
                answer = skill.photo()
            saved = Path(answer.split("salvei em ")[1])
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
            self.assertFalse(shot.exists())

    def test_portrait_describes_then_draws(self):
        from skills.eyes import skill
        from skills.registry import registry

        with patch.object(skill, "ask", return_value="Uma pessoa de cabelo cacheado e camisa preta."), \
             patch.object(registry, "execute", return_value="Imagem salva em /tmp/x.png") as draw:
            answer = skill.portrait()
        self.assertIn("cabelo cacheado", draw.call_args.kwargs["description"])
        self.assertTrue(answer.startswith("Vejo você assim: Uma pessoa"))
        self.assertIn("Imagem salva", answer)

    def test_read_falls_back_to_the_visual_model_when_ocr_finds_nothing(self):
        from skills.eyes import skill

        for seen, expected in (("Bom dia!\nReunião às 15h", "Li isto:\nBom dia!\nReunião às 15h"), ("SEM TEXTO", "Não consegui ler")):
            with tempfile.TemporaryDirectory() as folder:
                photo = Path(folder) / "foto.jpg"
                photo.write_bytes(b"x")
                with patch.object(skill, "eyes", MagicMock(snapshot=MagicMock(return_value=photo))), \
                     patch("skills.vision.skill.VisionSkill._run_ocr", return_value=""), \
                     patch("skills.vision.skill.VisionSkill._find_available_vlm", return_value="qwen2.5vl:3b"), \
                     patch("skills.vision.skill.VisionSkill._prepare_image_base64", return_value="BASE64"), \
                     patch.object(skill, "_ask_visual_model", return_value=seen):
                    self.assertTrue(skill.read().startswith(expected), seen)
                self.assertFalse(photo.exists())


class PretendedToolTest(unittest.TestCase):
    def test_narrated_tool_use_is_detected(self):
        from core.agent import pretends_tool_use

        for text in ("Posso usar essa ferramenta.\n\nExecutando 'identify'... Não consegui identificar.",
                     "Executado 'generate': Uma pessoa sentada diante da câmera.",
                     "Executando consulta ao status do computador...  - CPU: 50%"):
            self.assertTrue(pretends_tool_use(text), text)
        for text in ("O script executando em segundo plano consome CPU.", "Executei o backup ontem?", "Como posso ajudar?"):
            self.assertFalse(pretends_tool_use(text), text)


class SearchRoutingTest(unittest.TestCase):
    def test_lone_search_asks_and_things_to_do_are_searched(self):
        from actions.deterministic_router import handle_deterministic_command
        from skills.registry import registry

        calls = []
        with patch.object(registry, "execute", side_effect=lambda name, **args: calls.append((name, args)) or "ok"):
            self.assertEqual(handle_deterministic_command("busca"), "O que você quer que eu pesquise?")
            handle_deterministic_command("receita de pão de queijo")
            handle_deterministic_command("E o que tem de legal pra fazer em Ferraz de Vasconcelos?")
            self.assertEqual(handle_deterministic_command("pesquise"), "O que você quer que eu pesquise?")
            self.assertEqual(handle_deterministic_command("deixa"), "Tudo bem.")
            self.assertIsNone(handle_deterministic_command("o que fazer com o arroz que sobrou?"))
        self.assertEqual(calls, [("browser", {"action": "search", "query": "receita de pão de queijo"}),
                                 ("browser", {"action": "search", "query": "o que fazer em Ferraz de Vasconcelos"})])
