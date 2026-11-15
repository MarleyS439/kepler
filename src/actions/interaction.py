import json
import os
import re
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np
import requests
import sounddevice as sd
from colorama import Fore, Style

from config import config
from memory.memory import HISTORY
from skills.registry import registry


class Interaction:
    @staticmethod
    def record() -> str:
        """
        Grava áudio do microfone.
        Pressione ENTER para iniciar e ENTER para parar.
        """
        print(f"\n{Fore.YELLOW}[Pressione ENTER para falar, ou digite seu comando direto e aperte ENTER]{Style.RESET_ALL}")
        typed = input().strip()

        # Se o usuário digitou diretamente pelo teclado em vez de falar:
        if typed:
            return f"__TEXT__:{typed}"

        print(f"{Fore.GREEN}🎙️  Gravando voz... [Pressione ENTER para finalizar a fala]{Style.RESET_ALL}")
        frames = []

        def callback(indata, frame_count, time_info, status):
            frames.append(indata.copy())

        try:
            stream = sd.InputStream(
                samplerate=config.SAMPLE_RATE,
                channels=1,
                dtype="int16",
                callback=callback,
            )
            with stream:
                input()
        except Exception as e:
            print(f"{Fore.RED}Aviso do microfone: {e}. Usando entrada de texto.{Style.RESET_ALL}")
            print(f"{Fore.YELLOW}Digite o que deseja:{Style.RESET_ALL} ", end="")
            text = input().strip()
            return f"__TEXT__:{text}"

        if not frames:
            return ""

        audio = np.concatenate(frames, axis=0)
        temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)

        with wave.open(temp.name, mode="wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(config.SAMPLE_RATE)
            wf.writeframes(audio.tobytes())

        return temp.name

    @staticmethod
    def transcribe(path_wav: str) -> str:
        if not path_wav:
            return ""

        if path_wav.startswith("__TEXT__:"):
            return path_wav.replace("__TEXT__:", "").strip()

        try:
            whisper = config.get_whisper()
            segments, _ = whisper.transcribe(path_wav, language=config.WHISPER_LANG)
            text = " ".join(seg.text.strip() for seg in segments)
            return text.strip()
        except Exception as e:
            print(f"{Fore.RED}Erro na transcrição: {e}{Style.RESET_ALL}")
            return ""
        finally:
            if os.path.exists(path_wav) and not path_wav.startswith("__TEXT__:"):
                try:
                    os.unlink(path_wav)
                except Exception:
                    pass

    @staticmethod
    def ask(text: str) -> str:
        """Envia mensagem ao Ollama, processa chamadas de ferramentas e retorna a resposta final."""
        HISTORY.append({"role": "user", "content": text})

        payload = {
            "model": config.OLLAMA_MODEL,
            "messages": HISTORY,
            "tools": registry.to_ollama_tools(),
            "stream": False,
            "keep_alive": "5m",
            "options": {
                "num_ctx": 4096,
                "temperature": 0.3,
            },
        }

        try:
            resp = requests.post(config.OLLAMA_URL, json=payload, timeout=90)
            resp.raise_for_status()
            data = resp.json()
            message = data.get("message", {})
        except Exception as e:
            return f"Desculpe, tive um problema ao conectar com o modelo local Ollama: {e}"

        tool_calls = message.get("tool_calls")
        content = message.get("content", "").strip()

        # Verifica se o modelo chamou tools nativas ou retornou JSON de tool no content
        executed_any_tool = False

        if tool_calls:
            for tc in tool_calls:
                func = tc.get("function", {})
                name = func.get("name")
                args = func.get("arguments", {})
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {}
                print(f"{Fore.MAGENTA}⚡ Executando ferramenta: {name} ({args}){Style.RESET_ALL}")
                result = registry.execute(name, **args)
                print(f"{Fore.MAGENTA}✔ Resultado: {result}{Style.RESET_ALL}")
                HISTORY.append({"role": "tool", "content": str(result), "name": name})
                executed_any_tool = True

        elif "{" in content and "}" in content:
            # Fallback para modelos que imprimem JSON na resposta
            try:
                m = re.search(r"\{.*\}", content, re.DOTALL)
                if m:
                    j = json.loads(m.group(0))
                    name = j.get("name") or j.get("action") or j.get("tool")
                    args = j.get("arguments") or j.get("params") or {}
                    if name and registry.get(name):
                        print(f"{Fore.MAGENTA}⚡ Executando ferramenta (JSON): {name} ({args}){Style.RESET_ALL}")
                        result = registry.execute(name, **args)
                        print(f"{Fore.MAGENTA}✔ Resultado: {result}{Style.RESET_ALL}")
                        HISTORY.append({
                            "role": "tool",
                            "content": f"Resultado da ferramenta {name}: {result}",
                        })
                        executed_any_tool = True
            except Exception:
                pass

        # Se executou ferramenta, pede ao modelo a fala final para o usuário
        if executed_any_tool:
            try:
                second_payload = {
                    "model": config.OLLAMA_MODEL,
                    "messages": HISTORY,
                    "stream": False,
                    "keep_alive": "5m",
                    "options": {"num_ctx": 4096, "temperature": 0.4},
                }
                sec_resp = requests.post(config.OLLAMA_URL, json=second_payload, timeout=90)
                final_content = sec_resp.json().get("message", {}).get("content", "").strip()
                HISTORY.append({"role": "assistant", "content": final_content})
                return final_content
            except Exception as e:
                return f"Ação executada com sucesso. (Erro na resposta falada: {e})"

        HISTORY.append({"role": "assistant", "content": content})
        return content

    @staticmethod
    def talk(text: str):
        """
        Sintetiza a voz via Piper e toca o áudio no terminal com CAVA exibindo as ondas da voz.
        """
        if not text:
            return

        print(f"\n{Fore.CYAN}🤖 Assistente:{Style.RESET_ALL} {text}\n")

        temp_wav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
        cava_cfg = str(config.BASE_DIR / "cava_voice.conf")

        try:
            # Sintetiza com Piper
            p_cmd = [config.PIPER_BIN, "--model", config.PIPER_VOICE, "--output_file", temp_wav]
            subprocess.run(
                p_cmd,
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )

            # Inicia o CAVA para transmitir as ondas da voz no terminal
            cava_cmd = [config.CAVA_BIN]
            if os.path.exists(cava_cfg):
                cava_cmd.extend(["-p", cava_cfg])

            cava_proc = None
            try:
                cava_proc = subprocess.Popen(cava_cmd)
            except Exception:
                cava_proc = None

            # Toca o áudio com PipeWire / PulseAudio
            play_cmd = [config.AUDIO_PLAYER, temp_wav]
            subprocess.run(
                play_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )

            # Aguarda breve decaimento do som e finaliza o CAVA
            time.sleep(0.15)
            if cava_proc and cava_proc.poll() is None:
                cava_proc.terminate()
                try:
                    cava_proc.wait(timeout=1.0)
                except Exception:
                    cava_proc.kill()

        except Exception as e:
            print(f"{Fore.RED}[Aviso áudio/cava: {e}]{Style.RESET_ALL}")
        finally:
            # Restaura cursor do terminal e cores
            sys.stdout.write("\033[?25h\033[0m\n")
            sys.stdout.flush()
            if os.path.exists(temp_wav):
                try:
                    os.unlink(temp_wav)
                except Exception:
                    pass
