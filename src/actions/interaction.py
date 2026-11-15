import json
import os
import re
import select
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
from memory.memory import HISTORY, compact_history, get_history_token_estimate, trim_history
from skills.registry import registry


class Interaction:
    @staticmethod
    def record() -> str:
        """
        Captura a entrada do usuário de acordo com o modo atual:
        - Modo Texto: digitação direta via teclado.
        - Modo Voz: microfone ativo em tempo real com indicador visual VU e detecção de silêncio.
        """
        # Se a escuta de microfone estiver desativada (Modo Texto ou Híbrido)
        if not config.LISTEN_ENABLED:
            print(f"\n{Fore.GREEN}👤 Você (digite): {Style.RESET_ALL}", end="", flush=True)
            try:
                line = input().strip()
                return f"__TEXT__:{line}" if line else ""
            except (EOFError, KeyboardInterrupt):
                return "__TEXT__:sair"

        # Modo Voz: escuta dinâmica do microfone
        frames = []

        def callback(indata, frame_count, time_info, status):
            frames.append(indata.copy())

        print(f"\n{Fore.CYAN}🎙️  Microfone ativo — pode falar agora!{Style.RESET_ALL} {Fore.LIGHTBLACK_EX}([Enter] conclui fala | ou digite seu comando){Style.RESET_ALL}")

        try:
            stream = sd.InputStream(
                samplerate=config.SAMPLE_RATE,
                channels=1,
                dtype="int16",
                blocksize=1024,
                callback=callback,
            )
            stream.start()
        except Exception as e:
            print(f"{Fore.RED}Aviso do microfone: {e}. Alternando para entrada de teclado.{Style.RESET_ALL}")
            print(f"{Fore.YELLOW}Digite sua mensagem:{Style.RESET_ALL} ", end="", flush=True)
            typed = input().strip()
            return f"__TEXT__:{typed}"

        # Calibra ruído ambiente nos primeiros 200ms
        time.sleep(0.20)
        recent = frames[-4:] if len(frames) >= 4 else frames
        if recent:
            baseline = int(np.mean([np.sqrt(np.mean(f.astype(float) ** 2)) for f in recent]))
        else:
            baseline = 600

        # Limiar de fala ajustado dinamicamente para falar suave ou alto
        speech_threshold = max(500, int(baseline * 1.35))

        has_spoken = False
        silence_start = None
        start_time = time.time()
        max_duration = 30.0

        try:
            while True:
                # Verifica entrada por teclado sem bloquear o loop de áudio
                r, _, _ = select.select([sys.stdin], [], [], 0.04)
                if r:
                    raw_line = sys.stdin.readline()
                    if raw_line == "":  # EOF (Ctrl+D)
                        return "__TEXT__:sair"
                    line = raw_line.strip()
                    if line:
                        return f"__TEXT__:{line}"
                    else:
                        # Pressionar [Enter] conclui a fala imediatamente
                        break

                # Analisa áudio
                if frames:
                    last_chunk = frames[-1]
                    rms = int(np.sqrt(np.mean(last_chunk.astype(float) ** 2)))

                    if rms > speech_threshold:
                        has_spoken = True
                        silence_start = None
                        status_str = f"{Fore.GREEN}● Ouvindo sua voz...{Style.RESET_ALL}"
                    else:
                        if has_spoken:
                            if silence_start is None:
                                silence_start = time.time()
                            status_str = f"{Fore.YELLOW}⏱ Concluindo fala...{Style.RESET_ALL}"
                        else:
                            status_str = f"{Fore.LIGHTBLACK_EX}○ Aguardando fala...{Style.RESET_ALL}"

                    sys.stdout.write(f"\r  {status_str}       ")
                    sys.stdout.flush()

                    if has_spoken and silence_start and (time.time() - silence_start >= 1.3):
                        break

                if time.time() - start_time > max_duration:
                    break

        finally:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
            sys.stdout.write("\r" + " " * 50 + "\r")
            sys.stdout.flush()

        if not frames or len(frames) < 8:
            return None

        audio_int16 = np.concatenate(frames, axis=0)
        # Converte para float32 1D no padrão aceito diretamente pelo Whisper (sem passar por bibliotecas externas de decodificação)
        audio_float32 = audio_int16.astype(np.float32).flatten() / 32768.0
        return audio_float32

    @staticmethod
    def transcribe(audio_input=None, path_wav=None) -> str:
        audio = audio_input if audio_input is not None else path_wav
        if audio is None:
            return ""

        if isinstance(audio, str):
            if audio.startswith("__TEXT__:"):
                return audio.replace("__TEXT__:", "").strip()
            if not audio:
                return ""

        if isinstance(audio, np.ndarray):
            audio = audio.flatten()

        print(f"{Fore.LIGHTBLACK_EX}🔄 Processando fala (Whisper)...{Style.RESET_ALL}", end="\r", flush=True)

        try:
            whisper = config.get_whisper()
            segments, _ = whisper.transcribe(
                audio,
                language=config.WHISPER_LANG,
                beam_size=1,
                best_of=1,
                temperature=0.0,
                vad_filter=True,
            )
            text = " ".join(seg.text.strip() for seg in segments)
            sys.stdout.write(" " * 60 + "\r")
            sys.stdout.flush()
            return text.strip()
        except Exception as e:
            print(f"\n{Fore.RED}Erro na transcrição: {e}{Style.RESET_ALL}")
            return ""

    @staticmethod
    def ask(text: str) -> str:
        """Envia mensagem ao Ollama, processa chamadas de ferramentas e retorna a resposta final."""
        HISTORY.append({"role": "user", "content": text})

        payload = {
            "model": config.OLLAMA_MODEL,
            "messages": HISTORY,
            "tools": registry.to_ollama_tools(),
            "stream": False,
            "keep_alive": "30m",
            "options": {
                "num_ctx": 4096,
                "temperature": 0.3,
            },
        }

        print(f"{Fore.LIGHTBLACK_EX}🧠 Processando com Ollama ({config.OLLAMA_MODEL})...{Style.RESET_ALL}", end="\r", flush=True)

        try:
            resp = requests.post(config.OLLAMA_URL, json=payload, timeout=90)
            sys.stdout.write(" " * 65 + "\r")
            sys.stdout.flush()
            resp.raise_for_status()
            data = resp.json()
            message = data.get("message", {})
        except Exception as e:
            sys.stdout.write(" " * 65 + "\r")
            sys.stdout.flush()
            return f"Desculpe, tive um problema ao conectar com o modelo local Ollama: {e}"

        tool_calls = message.get("tool_calls")
        content = message.get("content", "").strip()

        # Fallback: Se o modelo retornou vazio tanto em content quanto em tool_calls, refaz sem tools
        if not content and not tool_calls:
            try:
                plain_payload = {
                    "model": config.OLLAMA_MODEL,
                    "messages": HISTORY,
                    "stream": False,
                    "keep_alive": "30m",
                    "options": {"num_ctx": 4096, "temperature": 0.4},
                }
                fb_resp = requests.post(config.OLLAMA_URL, json=plain_payload, timeout=90)
                if fb_resp.status_code == 200:
                    content = fb_resp.json().get("message", {}).get("content", "").strip()
            except Exception:
                pass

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

        elif "Action:" in content:
            # Captura simulação de ferramenta em formato texto gerada por alguns modelos (ex: Action: browser \n Path/Query: ...)
            try:
                m_action = re.search(r"Action:\s*(\w+)", content, re.IGNORECASE)
                m_path = re.search(r"(?:Path|File):\s*['\"]?([^'\"\n]+)['\"]?", content, re.IGNORECASE)
                m_content = re.search(r"content=['\"]{1,3}([\s\S]+?)['\"]{1,3}", content, re.IGNORECASE)
                if m_action and registry.get(m_action.group(1).lower()):
                    t_name = m_action.group(1).lower()
                    if t_name == "filesystem" and m_path:
                        f_path = m_path.group(1).strip()
                        f_content = m_content.group(1) if m_content else ""
                        args = {"action": "write", "path": f_path, "content": f_content}
                    else:
                        m_query = re.search(r"(?:Path|Query|Args?):\s*(.+)", content, re.IGNORECASE)
                        t_arg = m_query.group(1).strip() if m_query else ""
                        args = {"action": "search", "query": t_arg} if t_name == "browser" else {}

                    print(f"{Fore.MAGENTA}⚡ Executando ferramenta detectada em texto: {t_name} ({args}){Style.RESET_ALL}")
                    result = registry.execute(t_name, **args)
                    print(f"{Fore.MAGENTA}✔ Resultado: {result}{Style.RESET_ALL}")
                    HISTORY.append({
                        "role": "tool",
                        "content": f"Resultado da ferramenta {t_name}: {result}",
                    })
                    executed_any_tool = True
            except Exception:
                pass

        if executed_any_tool:
            try:
                second_payload = {
                    "model": config.OLLAMA_MODEL,
                    "messages": HISTORY,
                    "stream": False,
                    "keep_alive": "30m",
                    "options": {"num_ctx": 4096, "temperature": 0.4},
                }
                print(f"{Fore.LIGHTBLACK_EX}🤖 Sintetizando resposta final...{Style.RESET_ALL}", end="\r", flush=True)
                sec_resp = requests.post(config.OLLAMA_URL, json=second_payload, timeout=90)
                sys.stdout.write(" " * 65 + "\r")
                sys.stdout.flush()
                final_content = sec_resp.json().get("message", {}).get("content", "").strip()
                HISTORY.append({"role": "assistant", "content": final_content})
                if len(HISTORY) >= 12 or get_history_token_estimate() > 2500:
                    compact_history()
                return final_content
            except Exception as e:
                trim_history(10)
                return f"Ação executada com sucesso. (Erro na resposta falada: {e})"

        HISTORY.append({"role": "assistant", "content": content})
        if len(HISTORY) >= 12 or get_history_token_estimate() > 2500:
            compact_history()
        return content

    @staticmethod
    def talk(text: str):
        """
        Apresenta a resposta do assistente:
        - Sempre exibe o texto no terminal.
        - Se SPEAK_ENABLED for True: sintetiza voz com Piper e exibe ondas sonoras com CAVA.
        - Se SPEAK_ENABLED for False (Modo Texto): responde silenciosamente apenas no terminal.
        """
        if not text:
            return

        print(f"\n{Fore.CYAN}🤖 Assistente:{Style.RESET_ALL} {text}\n")

        # Se o modo de fala estiver desativado, apenas encerra aqui
        if not config.SPEAK_ENABLED:
            return

        temp_wav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
        cava_cfg = str(config.BASE_DIR / "cava_voice.conf")

        try:
            p_cmd = [
                config.PIPER_BIN,
                "--model", config.PIPER_VOICE,
                "--output_file", temp_wav,
                "--length-scale", "0.95",
                "--noise-scale", "0.667",
                "--noise-w-scale", "0.8",
            ]
            subprocess.run(
                p_cmd,
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )

            cava_cmd = [config.CAVA_BIN]
            if os.path.exists(cava_cfg):
                cava_cmd.extend(["-p", cava_cfg])

            cava_proc = None
            try:
                cava_proc = subprocess.Popen(cava_cmd)
            except Exception:
                cava_proc = None

            play_cmd = [config.AUDIO_PLAYER, temp_wav]
            play_proc = None
            try:
                play_proc = subprocess.Popen(
                    play_cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                # Monitora a reprodução e permite cancelar/interromper imediatamente com Ctrl+C ou Enter
                while play_proc.poll() is None:
                    # Verifica se o usuário pressionou Enter ou digitou algo durante a fala para interromper
                    r, _, _ = select.select([sys.stdin], [], [], 0.05)
                    if r:
                        sys.stdin.readline()
                        break
            except KeyboardInterrupt:
                # Interrupção graciosa via Ctrl+C durante a fala
                pass
            finally:
                if play_proc and play_proc.poll() is None:
                    play_proc.terminate()
                    try:
                        play_proc.wait(timeout=0.3)
                    except Exception:
                        play_proc.kill()

            time.sleep(0.05)
            if cava_proc and cava_proc.poll() is None:
                cava_proc.terminate()
                try:
                    cava_proc.wait(timeout=0.5)
                except Exception:
                    cava_proc.kill()

        except Exception as e:
            print(f"{Fore.RED}[Aviso áudio/cava: {e}]{Style.RESET_ALL}")
        finally:
            sys.stdout.write("\033[?25h\033[0m\n")
            sys.stdout.flush()
            if os.path.exists(temp_wav):
                try:
                    os.unlink(temp_wav)
                except Exception:
                    pass
