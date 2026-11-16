"""
Módulo de Interação de Entrada, Saída, Transcrição e Síntese de Voz.

Contém a classe principal Interaction, responsável pela captura de áudio via microfone,
detecção de silêncio e nível de voz, transcrição rápida via Faster-Whisper,
chamada com Function Calling ao Ollama e síntese de voz neural via Piper TTS + CAVA.
"""

import json
import os
import re
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import numpy as np
import requests
import sounddevice as sd
from colorama import Fore, Style

from config import config
from actions.deterministic_router import handle_deterministic_command
from actions.speech_normalizer import normalize_for_speech
from memory.active_context import active_context
from memory.fast_cache import fast_cache
from memory.memory import HISTORY, compact_history, get_history_token_estimate, trim_history
from skills.registry import registry


def clean_terminal_markdown(text: str) -> str:
    """
    Remove marcadores de negrito (**) e podas de clichês prolixos de abertura,
    preservando parágrafos, quebras de linha e marcadores para visualização limpa no terminal.
    """
    if not text:
        return ""
    cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    cleaned = cleaned.replace("**", "")

    # Remove aberturas prolixas e clichês de IA corporativa
    cleaned = re.sub(
        r"^(certamente[!.,]?|com certeza[!.,]?|com prazer[!.,]?|olá[!.,]?|claro[!.,]?|com certeza vou ajudar[!.,]?)\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.strip()


class Interaction:
    """
    Controlador de ciclo de interação do assistente local.
    Gerencia gravação de áudio, transcrição STT, raciocínio LLM com tools e síntese TTS.
    """

    @staticmethod
    def record() -> Optional[Union[str, np.ndarray]]:
        """
        Captura a entrada do usuário de acordo com o modo atual de operação.

        - Modo Texto ou Híbrido: leitura direta do teclado via stdin.
        - Modo Voz: microfone ativo em tempo real com calibração de ruído ambiente,
          VU status dinâmico e detecção de silêncio para encerramento automático.

        Returns:
            Optional[Union[str, np.ndarray]]: Buffer de áudio 1D float32 capturado pelo microfone,
            ou string com prefixo '__TEXT__:' se digitado no teclado, ou None se áudio nulo/vazio.
        """
        # Se a escuta de microfone estiver desativada (Modo Texto ou Híbrido)
        if not config.LISTEN_ENABLED:
            print(f"\n{Fore.LIGHTGREEN_EX}👤 Você: {Style.RESET_ALL}", end="", flush=True)
            try:
                line = input().strip()
                return f"__TEXT_PROMPTED__:{line}" if line else ""
            except (EOFError, KeyboardInterrupt):
                return "__TEXT_PROMPTED__:sair"

        # Se o modo Wake Word estiver ativado, aguarda 'Hey Jarvis' em modo sentinela
        if config.WAKEWORD_ENABLED:
            from actions.wakeword import wakeword_detector
            woke, text_input = wakeword_detector.wait_for_wake()
            if text_input:
                return text_input

        # Modo Voz: escuta dinâmica do microfone
        frames: List[np.ndarray] = []

        def callback(indata: np.ndarray, frame_count: int, time_info: Any, status: Any) -> None:
            """Callback de bufferização contínua do sounddevice."""
            frames.append(indata.copy())

        print(
            f"\n{Fore.CYAN}🎙️  Microfone ativo — pode falar agora!{Style.RESET_ALL} "
            f"{Fore.LIGHTBLACK_EX}([Enter] conclui fala | ou digite seu comando){Style.RESET_ALL}"
        )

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
            print(f"{Fore.LIGHTGREEN_EX}👤 Você: {Style.RESET_ALL}", end="", flush=True)
            typed = input().strip()
            return f"__TEXT_PROMPTED__:{typed}"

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
        silence_start: Optional[float] = None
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

                    # Poda adaptativa de silêncio: se já houve fala substancial (>1.2s), conclui com 0.75s de silêncio
                    silence_limit = 0.75 if (time.time() - start_time >= 1.2) else 1.15
                    if has_spoken and silence_start and (time.time() - silence_start >= silence_limit):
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
        # Converte para float32 1D no padrão aceito diretamente pelo Whisper
        audio_float32 = audio_int16.astype(np.float32).flatten() / 32768.0
        return audio_float32

    @staticmethod
    def transcribe(audio_input: Optional[Union[str, np.ndarray]] = None, path_wav: Optional[str] = None) -> str:
        """
        Transcreve um bloco de áudio ou repassa texto direto.

        Args:
            audio_input: Vetor NumPy 1D com o áudio, ou string de texto direto ('__TEXT__:conteudo').
            path_wav: Caminho de arquivo WAV alternativo (legado).

        Returns:
            str: Texto resultante decodificado pelo Faster-Whisper ou texto inserido via teclado.
        """
        audio = audio_input if audio_input is not None else path_wav
        if audio is None:
            return ""

        if isinstance(audio, str):
            for prefix in ("__TEXT_PROMPTED__:", "__TEXT__:"):
                if audio.startswith(prefix):
                    return audio[len(prefix):].strip()
            return audio.strip()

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
                initial_prompt="Jarvis, CachyOS, Arch Linux, Ollama, Python, PDF, Excel, terminal, script, Konsole, Piper, CAVA, RA, Markdown, bash, zsh, Linux, RAM, CPU.",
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
        """
        Envia a mensagem ao modelo Ollama com suporte a Agent Loop Multi-Turn (Ações Encadeadas),
        executa as ferramentas solicitadas em sequência e sintetiza a resposta final estruturada.

        Args:
            text: Mensagem ou pergunta do usuário.

        Returns:
            str: Resposta final gerada pelo assistente.
        """
        # 1. Bypass Determinístico Instantâneo ('Zero-LLM' em ~1ms para horas, volume e sistema)
        det_response = handle_deterministic_command(text)
        if det_response:
            print(f"{Fore.GREEN}⚡ [Bypass Determinístico Instantâneo]{Style.RESET_ALL}")
            HISTORY.append({"role": "user", "content": text})
            HISTORY.append({"role": "assistant", "content": det_response})
            return det_response

        # 2. Checagem ultrarrápida de cache efêmero em RAM (0ms de CPU para perguntas idênticas)
        cached_res = fast_cache.get(text)
        if cached_res:
            print(f"{Fore.GREEN}⚡ [Cache Rápido em RAM]{Style.RESET_ALL} Resposta recuperada instantaneamente.")
            HISTORY.append({"role": "user", "content": text})
            HISTORY.append({"role": "assistant", "content": cached_res})
            return cached_res

        is_doc_related = active_context.is_query_related(text)
        has_action = active_context.has_action_intent(text)

        # FAST-PATH: Perguntas conversacionais sobre documento ativo (sem tools e com consumo mínimo de recursos)
        if is_doc_related and not has_action:
            doc_ctx = active_context.get_surgical_context(text)
            active_doc = active_context.get_active_document()
            doc_name = active_doc.get("name", "documento") if active_doc else "documento"

            HISTORY.append({"role": "user", "content": text})

            fast_messages = list(HISTORY[:-1])
            prompt_instruction = (
                f"{text}\n\n"
                f"{doc_ctx}\n\n"
                f"(Instrução: Responda à pergunta do usuário com base nas informações do documento acima de forma objetiva, natural e em português.)"
            )
            fast_messages.append({"role": "user", "content": prompt_instruction})

            print(f"{Fore.LIGHTBLACK_EX}🧠 Consultando contexto do documento ({doc_name})...{Style.RESET_ALL}", end="\r", flush=True)

            try:
                threads_limit = max(2, (os.cpu_count() or 4) - 2)
                fast_payload = {
                    "model": config.OLLAMA_MODEL,
                    "messages": fast_messages,
                    "stream": False,
                    "keep_alive": "30m",
                    "options": {
                        "num_ctx": 8192,
                        "temperature": 0.25,
                        "top_p": 0.9,
                        "repeat_penalty": 1.15,
                        "num_predict": 500,
                        "num_thread": threads_limit,
                    },
                }
                resp = requests.post(config.OLLAMA_URL, json=fast_payload, timeout=60)
                sys.stdout.write(" " * 75 + "\r")
                sys.stdout.flush()
                if resp.status_code == 200:
                    answer = resp.json().get("message", {}).get("content", "").strip()
                    if answer:
                        answer = clean_terminal_markdown(answer)
                        HISTORY.append({"role": "assistant", "content": answer})
                        fast_cache.set(text, answer)
                        if len(HISTORY) >= 18 or get_history_token_estimate() > 5000:
                            compact_history()
                        return answer
            except Exception:
                sys.stdout.write(" " * 75 + "\r")
                sys.stdout.flush()
                pass

        # Se houver menção ao documento mas exigir ferramentas de ação (ex: gravar arquivo, buscar)
        if is_doc_related and has_action:
            doc_ctx = active_context.get_surgical_context(text)
            enriched_user_text = f"{text}\n\n{doc_ctx}"
            HISTORY.append({"role": "user", "content": enriched_user_text})
        elif not (is_doc_related and not has_action):
            HISTORY.append({"role": "user", "content": text})

        max_turns = 4
        current_turn = 0
        final_content = ""
        threads_limit = max(2, (os.cpu_count() or 4) - 2)

        while current_turn < max_turns:
            current_turn += 1
            payload = {
                "model": config.OLLAMA_MODEL,
                "messages": HISTORY,
                "tools": registry.to_ollama_tools(query=text),
                "stream": False,
                "keep_alive": "30m",
                "options": {
                    "num_ctx": 8192,
                    "temperature": 0.25 if current_turn == 1 else 0.3,
                    "top_p": 0.9,
                    "repeat_penalty": 1.15,
                    "num_predict": 500,
                    "num_thread": threads_limit,
                },
            }

            step_label = f" (passo {current_turn}/{max_turns})" if current_turn > 1 else ""
            print(f"{Fore.LIGHTBLACK_EX}🧠 Processando com Ollama ({config.OLLAMA_MODEL}){step_label}...{Style.RESET_ALL}", end="\r", flush=True)

            try:
                resp = requests.post(config.OLLAMA_URL, json=payload, timeout=90)
                sys.stdout.write(" " * 75 + "\r")
                sys.stdout.flush()
                resp.raise_for_status()
                data = resp.json()
                message = data.get("message", {})
            except Exception as e:
                sys.stdout.write(" " * 75 + "\r")
                sys.stdout.flush()
                return f"Desculpe, tive um problema ao conectar com o modelo local Ollama: {e}"

            tool_calls = message.get("tool_calls")
            content = message.get("content", "").strip()

            executed_any_tool = False

            if tool_calls:
                HISTORY.append({
                    "role": "assistant",
                    "content": content,
                    "tool_calls": tool_calls,
                })
                for tc in tool_calls:
                    func = tc.get("function", {})
                    name = func.get("name")
                    args = func.get("arguments", {})
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except Exception:
                            args = {}
                    print(f"{Fore.MAGENTA}⚡ Executando ferramenta [{current_turn}]: {name} ({args}){Style.RESET_ALL}")
                    result = registry.execute(name, **args)
                    preview_res = str(result)[:300] + ("..." if len(str(result)) > 300 else "")
                    print(f"{Fore.MAGENTA}✔ Resultado: {preview_res}{Style.RESET_ALL}")
                    HISTORY.append({
                        "role": "tool",
                        "content": str(result),
                        "name": name,
                    })
                    executed_any_tool = True

            elif "{" in content and "}" in content:
                try:
                    m = re.search(r"\{.*\}", content, re.DOTALL)
                    if m:
                        j = json.loads(m.group(0))
                        name = j.get("name") or j.get("action") or j.get("tool")
                        args = j.get("arguments") or j.get("params") or {}
                        if name and registry.get(name):
                            print(f"{Fore.MAGENTA}⚡ Executando ferramenta (JSON) [{current_turn}]: {name} ({args}){Style.RESET_ALL}")
                            result = registry.execute(name, **args)
                            preview_res = str(result)[:300] + ("..." if len(str(result)) > 300 else "")
                            print(f"{Fore.MAGENTA}✔ Resultado: {preview_res}{Style.RESET_ALL}")
                            HISTORY.append({"role": "assistant", "content": content})
                            HISTORY.append({
                                "role": "tool",
                                "content": f"Resultado da ferramenta {name}: {result}",
                            })
                            executed_any_tool = True
                except Exception:
                    pass

            elif "Action:" in content:
                try:
                    import textwrap
                    m_action = re.search(r"Action:\s*(\w+)", content, re.IGNORECASE)
                    m_path = re.search(r"(?:Path|File|Caminho):\s*['\"]?([^\r\n'\"]+)['\"]?", content, re.IGNORECASE)
                    if m_action and registry.get(m_action.group(1).lower()):
                        t_name = m_action.group(1).lower()
                        if t_name == "filesystem" and m_path:
                            f_path = m_path.group(1).strip()
                            m_code_block = re.search(r"```(?:\w+)?\s*\n([\s\S]+?)```", content)
                            if m_code_block:
                                f_content = m_code_block.group(1).strip()
                            else:
                                m_yaml = re.search(
                                    r"(?:content|conteúdo):\s*(?:\||>)?\s*\n([\s\S]+?)(?:\n[A-ZÀ-Úa-z_]+:|\n\n[A-ZÀ-Ú]|\Z)",
                                    content,
                                    re.IGNORECASE,
                                )
                                if m_yaml:
                                    f_content = textwrap.dedent(m_yaml.group(1)).strip()
                                else:
                                    m_quote = re.search(r"content=[\'\"]{1,3}([\s\S]+?)[\'\"]{1,3}", content, re.IGNORECASE)
                                    f_content = m_quote.group(1).strip() if m_quote else ""
                            args = {"action": "write", "path": f_path, "content": f_content}
                        else:
                            m_query = re.search(r"(?:Path|Query|Args?):\s*(.+)", content, re.IGNORECASE)
                            t_arg = m_query.group(1).strip() if m_query else ""
                            args = {"action": "search", "query": t_arg} if t_name == "browser" else {}

                        print(f"{Fore.MAGENTA}⚡ Executando ferramenta detectada em texto [{current_turn}]: {t_name} ({args}){Style.RESET_ALL}")
                        result = registry.execute(t_name, **args)
                        preview_res = str(result)[:300] + ("..." if len(str(result)) > 300 else "")
                        print(f"{Fore.MAGENTA}✔ Resultado: {preview_res}{Style.RESET_ALL}")
                        HISTORY.append({"role": "assistant", "content": content})
                        HISTORY.append({
                            "role": "tool",
                            "content": f"Resultado da ferramenta {t_name}: {result}",
                        })
                        executed_any_tool = True
                except Exception:
                    pass

            if executed_any_tool:
                # O assistente executou uma ação; o loop continua para permitir ação encadeada
                continue

            # Se nenhuma ferramenta foi chamada nesta iteração, temos a resposta final do assistente
            if not content:
                try:
                    plain_payload = {
                        "model": config.OLLAMA_MODEL,
                        "messages": HISTORY,
                        "stream": False,
                        "keep_alive": "30m",
                        "options": {"num_ctx": 4096, "temperature": 0.25, "top_p": 0.9, "repeat_penalty": 1.15},
                    }
                    fb_resp = requests.post(config.OLLAMA_URL, json=plain_payload, timeout=90)
                    if fb_resp.status_code == 200:
                        content = fb_resp.json().get("message", {}).get("content", "").strip()
                except Exception:
                    pass

            final_content = clean_terminal_markdown(content)
            HISTORY.append({"role": "assistant", "content": final_content})
            break

        # Se atingiu o limite de turnos e ainda não sintetizou a resposta final em texto
        if not final_content and current_turn >= max_turns:
            try:
                final_payload = {
                    "model": config.OLLAMA_MODEL,
                    "messages": HISTORY,
                    "stream": False,
                    "keep_alive": "30m",
                    "options": {"num_ctx": 4096, "temperature": 0.25, "top_p": 0.9, "repeat_penalty": 1.15},
                }
                print(f"{Fore.LIGHTBLACK_EX}🤖 Sintetizando resposta final...{Style.RESET_ALL}", end="\r", flush=True)
                sec_resp = requests.post(config.OLLAMA_URL, json=final_payload, timeout=90)
                sys.stdout.write(" " * 65 + "\r")
                sys.stdout.flush()
                final_content = clean_terminal_markdown(sec_resp.json().get("message", {}).get("content", "").strip())
                HISTORY.append({"role": "assistant", "content": final_content})
            except Exception as e:
                trim_history(10)
                final_content = f"Ações concluídas. (Erro na síntese: {e})"

        final_content = clean_terminal_markdown(final_content)
        if len(HISTORY) >= 18 or get_history_token_estimate() > 5000:
            compact_history()
        fast_cache.set(text, final_content)
        return final_content

    @staticmethod
    def talk(text: str) -> None:
        """
        Apresenta a resposta do assistente ao usuário.

        - Sempre imprime o texto formatado no terminal.
        - Se SPEAK_ENABLED for True: sintetiza áudio usando Piper TTS e sincroniza
          com a visualização espectral em tempo real do CAVA. Permite cancelamento
          imediato ao pressionar qualquer tecla ou [Enter].
        - Se SPEAK_ENABLED for False (Modo Texto): saída puramente silenciosa no terminal.

        Args:
            text: Conteúdo textual da resposta a ser apresentada ou falada.
        """
        if not text:
            return

        clean_display = clean_terminal_markdown(text)
        print(f"\n{Fore.CYAN}🤖 Assistente:{Style.RESET_ALL} {clean_display}\n")

        # Se o modo de fala estiver desativado, apenas encerra aqui
        if not config.SPEAK_ENABLED:
            return

        spoken_text = normalize_for_speech(text)
        if not spoken_text.strip():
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
                input=spoken_text.encode("utf-8"),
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
