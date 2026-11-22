"""
Módulo de Interação de Entrada, Saída, Transcrição e Síntese de Voz.

Contém a classe principal Interaction, responsável pela captura de áudio via microfone,
detecção de silêncio e nível de voz, transcrição rápida via Faster-Whisper,
chamada com Function Calling ao Ollama e síntese de voz neural via Piper TTS + CAVA.
"""

import json
import os
import queue
import re
import select
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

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


def _strip_tool_json_blocks(text: str) -> str:
    """Remove objetos JSON residuais de tool_call (ex: {"name": ..., "arguments": ...}) do texto."""
    if not text or "{" not in text:
        return text
    decoder = json.JSONDecoder()
    out: List[str] = []
    idx = 0
    n = len(text)
    while idx < n:
        brace_pos = text.find("{", idx)
        if brace_pos == -1:
            out.append(text[idx:])
            break
        out.append(text[idx:brace_pos])
        try:
            obj, end_pos = decoder.raw_decode(text, brace_pos)
            if isinstance(obj, dict) and any(k in obj for k in ("name", "tool", "action")) and (
                "arguments" in obj or "params" in obj or "parameters" in obj or len(obj) <= 3
            ):
                idx = end_pos
                continue
        except Exception:
            pass
        out.append("{")
        idx = brace_pos + 1
    return "".join(out)


def _extract_text_tool_calls(content: str) -> List[Tuple[str, Dict[str, Any]]]:
    """
    Extrai chamadas de ferramentas emitidas em texto puro (<tool_call>...</tool_call> ou JSONs),
    suportando múltiplos blocos e chaves aninhadas sem regex guloso.
    """
    if not content:
        return []
    calls: List[Tuple[str, Dict[str, Any]]] = []
    decoder = json.JSONDecoder()

    # 1. Blocos explícitos <tool_call>...</tool_call>
    tag_blocks = re.findall(r"<tool_call>\s*([\s\S]*?)\s*</tool_call>", content)
    search_targets = tag_blocks if tag_blocks else [content]

    for block in search_targets:
        idx = 0
        n = len(block)
        while idx < n:
            pos = block.find("{", idx)
            if pos == -1:
                break
            try:
                obj, end_pos = decoder.raw_decode(block, pos)
                if isinstance(obj, dict):
                    name = obj.get("name") or obj.get("action") or obj.get("tool")
                    args = obj.get("arguments") or obj.get("params") or obj.get("parameters") or {}
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except Exception:
                            args = {}
                    if name and isinstance(args, dict):
                        calls.append((str(name), args))
                idx = end_pos
            except Exception:
                idx = pos + 1
    return calls


def clean_terminal_markdown(text: str) -> str:
    """
    Remove marcadores de negrito (**), tags/JSONs residuais de tool_call e clichês de abertura,
    preservando parágrafos, quebras de linha e marcadores para visualização limpa no terminal.
    """
    if not text:
        return ""
    cleaned = re.sub(r"<tool_call>[\s\S]*?</tool_call>", "", text)
    cleaned = re.sub(r"<tool_call>[\s\S]*$", "", cleaned)
    cleaned = _strip_tool_json_blocks(cleaned)
    cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
    cleaned = cleaned.replace("**", "")

    # Remove aberturas prolixas e clichês de IA corporativa
    cleaned = re.sub(
        r"^(certamente[!.,]?|com certeza[!.,]?|com prazer[!.,]?|olá[!.,]?|claro[!.,]?|com certeza vou ajudar[!.,]?)\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.strip()


def _split_complete_sentences(buffer: str) -> Tuple[List[str], str]:
    """
    Extrai sentenças completas de um buffer de streaming para síntese TTS incremental,
    mantendo o fragmento incompleto restante no buffer.
    """
    sentences: List[str] = []
    # Quebra em pontuação final seguida de espaço/quebra de linha, ou em quebras de linha
    pattern = re.compile(r"(?<!\d)(?:[.!?]+|\n)\s+")
    last_end = 0
    for match in pattern.finditer(buffer):
        chunk = buffer[last_end:match.end()].strip()
        if chunk:
            sentences.append(chunk)
        last_end = match.end()
    return sentences, buffer[last_end:]


class _TTSStreamSession:
    """
    Sessão assíncrona de síntese e reprodução de voz por sentença usando PiperVoice
    em memória (singleton) + CAVA, com interrupção imediata via Enter.
    """

    def __init__(self) -> None:
        self._text_queue: "queue.Queue[Optional[str]]" = queue.Queue()
        self._wav_queue: "queue.Queue[Optional[str]]" = queue.Queue(maxsize=3)
        self._stop_event = threading.Event()
        self._cava_proc: Optional[subprocess.Popen] = None
        self._synth_thread = threading.Thread(target=self._synth_worker, daemon=True)
        self._play_thread = threading.Thread(target=self._play_worker, daemon=True)
        self._started = False

    def start(self) -> None:
        if not self._started:
            self._started = True
            self._start_cava()
            self._synth_thread.start()
            self._play_thread.start()

    def push_text(self, text: str) -> None:
        if self._stop_event.is_set():
            return
        spoken = normalize_for_speech(text)
        if spoken.strip():
            self.start()
            self._text_queue.put(spoken)

    def finish(self) -> None:
        if not self._started:
            return
        self._text_queue.put(None)
        self._synth_thread.join()
        self._play_thread.join()
        self._stop_cava()

    def _start_cava(self) -> None:
        cava_cfg = str(config.BASE_DIR / "cava_voice.conf")
        cava_cmd = [config.CAVA_BIN]
        if os.path.exists(cava_cfg):
            cava_cmd.extend(["-p", cava_cfg])
        try:
            self._cava_proc = subprocess.Popen(cava_cmd)
        except Exception:
            self._cava_proc = None

    def _stop_cava(self) -> None:
        time.sleep(0.05)
        if self._cava_proc and self._cava_proc.poll() is None:
            self._cava_proc.terminate()
            try:
                self._cava_proc.wait(timeout=0.5)
            except Exception:
                self._cava_proc.kill()
        sys.stdout.write("\033[?25h\033[0m\n")
        sys.stdout.flush()

    def _synthesize_to_wav(self, spoken_text: str, out_path: str) -> None:
        voice = config.get_piper_voice()
        if voice is not None:
            from piper.config import SynthesisConfig
            syn_cfg = SynthesisConfig(length_scale=0.95, noise_scale=0.667, noise_w_scale=0.8)
            with wave.open(out_path, "wb") as wf:
                voice.synthesize_wav(spoken_text, wf, syn_config=syn_cfg)
            return

        subprocess.run(
            [
                config.PIPER_BIN,
                "--model", config.PIPER_VOICE,
                "--output_file", out_path,
                "--length-scale", "0.95",
                "--noise-scale", "0.667",
                "--noise-w-scale", "0.8",
            ],
            input=spoken_text.encode("utf-8"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )

    def _synth_worker(self) -> None:
        try:
            while not self._stop_event.is_set():
                item = self._text_queue.get()
                if item is None:
                    break
                tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
                try:
                    self._synthesize_to_wav(item, tmp)
                    self._wav_queue.put(tmp)
                except Exception:
                    if os.path.exists(tmp):
                        try:
                            os.unlink(tmp)
                        except Exception:
                            pass
        finally:
            self._wav_queue.put(None)

    def _play_worker(self) -> None:
        while True:
            wav_path = self._wav_queue.get()
            if wav_path is None:
                break
            if self._stop_event.is_set():
                if os.path.exists(wav_path):
                    try:
                        os.unlink(wav_path)
                    except Exception:
                        pass
                continue
            play_proc = None
            try:
                play_proc = subprocess.Popen(
                    [config.AUDIO_PLAYER, wav_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                while play_proc.poll() is None:
                    r, _, _ = select.select([sys.stdin], [], [], 0.05)
                    if r:
                        sys.stdin.readline()
                        self._stop_event.set()
                        break
            except KeyboardInterrupt:
                self._stop_event.set()
            finally:
                if play_proc and play_proc.poll() is None:
                    play_proc.terminate()
                    try:
                        play_proc.wait(timeout=0.3)
                    except Exception:
                        play_proc.kill()
                if os.path.exists(wav_path):
                    try:
                        os.unlink(wav_path)
                    except Exception:
                        pass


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

        # Se o modo Wake Word estiver ativado, aguarda 'Jarvis' em modo sentinela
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

        if not frames or len(frames) < 8 or not has_spoken:
            return None

        audio_int16 = np.concatenate(frames, axis=0)
        # VAD leve: ignora buffers com energia média muito baixa (ruído de fundo sem fala real)
        mean_rms = float(np.sqrt(np.mean(audio_int16.astype(np.float32) ** 2)))
        if mean_rms < max(120.0, baseline * 0.9):
            return None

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
            text_val = audio
            for prefix in ("__TEXT_PROMPTED__:", "__TEXT__:"):
                if text_val.startswith(prefix):
                    text_val = text_val[len(prefix):]
                    break
            # Remove sequências ANSI (ex: ^[[3~ de tecla Delete) e caracteres de controle (ex: ^L)
            text_val = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z~]", "", text_val)
            text_val = re.sub(r"[\x00-\x1f\x7f]", "", text_val)
            return text_val.strip()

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

        max_turns = 6
        current_turn = 0
        final_content = ""
        threads_limit = max(2, (os.cpu_count() or 4) - 2)
        tools = registry.to_ollama_tools(query=text)
        selected_skills = [t["function"]["name"] for t in tools if "function" in t]

        # System prompt enxuto apenas com as diretrizes das skills selecionadas neste turno
        dynamic_sys_msg = {
            "role": "system",
            "content": config.build_system_prompt(selected_skills, is_offline=config.OFFLINE_MODE),
        }

        # num_ctx adaptativo: 4096 por padrão (menor RAM e prefill rápido), 8192 para documentos/RAG/histórico longo
        heavy_skills = {"document", "knowledge", "vision"}
        needs_large_ctx = (
            is_doc_related
            or any(s in heavy_skills for s in selected_skills)
            or get_history_token_estimate() > 2800
        )
        num_ctx = 8192 if needs_large_ctx else 4096

        executed_calls: Set[Tuple[str, str]] = set()
        allow_tools = bool(tools)

        while current_turn < max_turns:
            current_turn += 1
            messages_for_turn = [dynamic_sys_msg] + HISTORY[1:]
            payload: Dict[str, Any] = {
                "model": config.OLLAMA_MODEL,
                "messages": messages_for_turn,
                "stream": False,
                "keep_alive": "30m",
                "options": {
                    "num_ctx": num_ctx,
                    "temperature": 0.25 if current_turn == 1 else 0.3,
                    "top_p": 0.9,
                    "repeat_penalty": 1.15,
                    "num_predict": 500,
                    "num_thread": threads_limit,
                },
            }
            if allow_tools and tools:
                payload["tools"] = tools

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
            repeated_call = False

            if tool_calls:
                valid_tool_calls = []
                for tc in tool_calls:
                    func = tc.get("function", {})
                    name = func.get("name")
                    args = func.get("arguments", {})
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except Exception:
                            args = {}
                    call_sig = (str(name), json.dumps(args, sort_keys=True, ensure_ascii=False))
                    if call_sig in executed_calls:
                        repeated_call = True
                        continue
                    executed_calls.add(call_sig)
                    valid_tool_calls.append((name, args, tc))

                if valid_tool_calls:
                    HISTORY.append({
                        "role": "assistant",
                        "content": content,
                        "tool_calls": [item[2] for item in valid_tool_calls],
                    })
                    for name, args, _ in valid_tool_calls:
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
                elif repeated_call:
                    # Modelo tentou repetir exatamente a mesma chamada já executada: força síntese direta
                    allow_tools = False
                    break

            elif "{" in content and "}" in content:
                extracted = _extract_text_tool_calls(content)
                for name, args in extracted:
                    if not registry.get(name):
                        continue
                    call_sig = (str(name), json.dumps(args, sort_keys=True, ensure_ascii=False))
                    if call_sig in executed_calls:
                        repeated_call = True
                        continue
                    executed_calls.add(call_sig)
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
                if repeated_call and not executed_any_tool:
                    allow_tools = False
                    break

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

                        call_sig = (str(t_name), json.dumps(args, sort_keys=True, ensure_ascii=False))
                        if call_sig in executed_calls:
                            repeated_call = True
                        else:
                            executed_calls.add(call_sig)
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
                if repeated_call:
                    allow_tools = False
                    break

            if executed_any_tool:
                # Se a consulta é simples (não composta e só 1 skill selecionada), após executar uma ferramenta
                # que já retornou resultado definitivo, continua permitindo no máximo mais um passo se necessário,
                # mas se o modelo repetir ou não precisar, sintetiza imediatamente.
                continue

            # Se nenhuma ferramenta foi chamada nesta iteração, temos a resposta final do assistente
            if not content:
                try:
                    plain_payload = {
                        "model": config.OLLAMA_MODEL,
                        "messages": [dynamic_sys_msg] + HISTORY[1:],
                        "stream": False,
                        "keep_alive": "30m",
                        "options": {"num_ctx": num_ctx, "temperature": 0.25, "top_p": 0.9, "repeat_penalty": 1.15, "num_thread": threads_limit},
                    }
                    fb_resp = requests.post(config.OLLAMA_URL, json=plain_payload, timeout=90)
                    if fb_resp.status_code == 200:
                        content = fb_resp.json().get("message", {}).get("content", "").strip()
                except Exception:
                    pass

            final_content = clean_terminal_markdown(content)
            HISTORY.append({"role": "assistant", "content": final_content})
            break

        # Síntese final sem tools caso tenha saído por repetição de chamada ou limite de turnos
        if not final_content:
            try:
                final_payload = {
                    "model": config.OLLAMA_MODEL,
                    "messages": [dynamic_sys_msg] + HISTORY[1:],
                    "stream": False,
                    "keep_alive": "30m",
                    "options": {"num_ctx": num_ctx, "temperature": 0.25, "top_p": 0.9, "repeat_penalty": 1.15, "num_thread": threads_limit},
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
        if not final_content:
            # Caso o modelo tenha emitido apenas JSON/tool_call inválido sem texto útil, solicita resposta em texto puro
            try:
                retry_msgs = [dynamic_sys_msg] + HISTORY[1:] + [{
                    "role": "user",
                    "content": "Responda diretamente em português natural, sem JSON e sem chamadas de ferramenta.",
                }]
                retry_payload = {
                    "model": config.OLLAMA_MODEL,
                    "messages": retry_msgs,
                    "stream": False,
                    "keep_alive": "30m",
                    "options": {"num_ctx": num_ctx, "temperature": 0.25, "top_p": 0.9, "repeat_penalty": 1.15, "num_thread": threads_limit},
                }
                r_resp = requests.post(config.OLLAMA_URL, json=retry_payload, timeout=60)
                if r_resp.status_code == 200:
                    final_content = clean_terminal_markdown(r_resp.json().get("message", {}).get("content", "").strip())
            except Exception:
                pass
        if not final_content:
            final_content = "Não consegui executar essa ação automaticamente. Pode reformular o pedido?"

        if len(HISTORY) >= 18 or get_history_token_estimate() > 5000:
            compact_history()
        fast_cache.set(text, final_content)
        return final_content

    @staticmethod
    def _stream_final_synthesis(messages: List[Dict[str, Any]], num_ctx: int, threads_limit: int, speak_stream: bool = True) -> str:
        """
        Realiza streaming de resposta textual do Ollama imprimindo tokens em tempo real
        e alimentando a síntese Piper TTS sentença por sentença, suprimindo JSONs/tags de tool_call.
        """
        payload = {
            "model": config.OLLAMA_MODEL,
            "messages": messages,
            "stream": True,
            "keep_alive": "30m",
            "options": {
                "num_ctx": num_ctx,
                "temperature": 0.25,
                "top_p": 0.9,
                "repeat_penalty": 1.15,
                "num_predict": 500,
                "num_thread": threads_limit,
            },
        }
        tts_session = _TTSStreamSession() if (speak_stream and config.SPEAK_ENABLED) else None
        full_chunks: List[str] = []
        sentence_buf = ""
        prefix_buf = ""
        stream_mode = "buffering"  # 'buffering' -> 'text' ou 'suppressed'
        header_printed = False

        try:
            with requests.post(config.OLLAMA_URL, json=payload, stream=True, timeout=90) as resp:
                resp.raise_for_status()
                for raw_line in resp.iter_lines(decode_unicode=True):
                    if not raw_line:
                        continue
                    try:
                        chunk_json = json.loads(raw_line)
                    except Exception:
                        continue
                    delta = chunk_json.get("message", {}).get("content", "")
                    if delta:
                        full_chunks.append(delta)
                        if stream_mode == "buffering":
                            prefix_buf += delta
                            stripped_prefix = prefix_buf.lstrip()
                            if stripped_prefix.startswith("<tool_call") or re.match(r'^\{\s*"(name|tool|action)"', stripped_prefix):
                                stream_mode = "suppressed"
                                continue
                            if len(stripped_prefix) >= 24 or ("\n" in prefix_buf and not stripped_prefix.startswith("{")):
                                stream_mode = "text"
                                delta_to_emit = prefix_buf.replace("**", "")
                                prefix_buf = ""
                            else:
                                continue
                        elif stream_mode == "suppressed":
                            continue
                        else:
                            delta_to_emit = delta.replace("**", "")

                        if not header_printed:
                            sys.stdout.write(" " * 75 + "\r")
                            sys.stdout.write(f"\n{Fore.CYAN}🤖 Assistente:{Style.RESET_ALL} ")
                            header_printed = True
                        sys.stdout.write(delta_to_emit)
                        sys.stdout.flush()
                        if tts_session is not None:
                            sentence_buf += delta_to_emit
                            completed, sentence_buf = _split_complete_sentences(sentence_buf)
                            for sent in completed:
                                tts_session.push_text(sent)
                    if chunk_json.get("done"):
                        break
        except Exception as e:
            if not header_printed:
                sys.stdout.write(" " * 75 + "\r")
                sys.stdout.flush()
            return f"Desculpe, tive um problema ao conectar com o modelo local Ollama: {e}"

        # Se terminou ainda em buffering (resposta curta), limpa e imprime normalmente
        raw_full = "".join(full_chunks)
        cleaned_full = clean_terminal_markdown(raw_full)

        if stream_mode == "buffering" and cleaned_full:
            sys.stdout.write(" " * 75 + "\r")
            sys.stdout.write(f"\n{Fore.CYAN}🤖 Assistente:{Style.RESET_ALL} {cleaned_full}\n\n")
            sys.stdout.flush()
            if tts_session is not None:
                tts_session.push_text(cleaned_full)
                tts_session.finish()
            return cleaned_full

        if stream_mode == "suppressed":
            sys.stdout.write(" " * 75 + "\r")
            sys.stdout.flush()
            if not cleaned_full:
                cleaned_full = "Não consegui processar esse pedido diretamente. Pode reformular?"
            sys.stdout.write(f"\n{Fore.CYAN}🤖 Assistente:{Style.RESET_ALL} {cleaned_full}\n\n")
            sys.stdout.flush()
            if tts_session is not None:
                tts_session.push_text(cleaned_full)
                tts_session.finish()
            return cleaned_full

        if header_printed:
            sys.stdout.write("\n\n")
            sys.stdout.flush()

        if tts_session is not None:
            if sentence_buf.strip():
                tts_session.push_text(sentence_buf.strip())
            tts_session.finish()

        return cleaned_full

    @staticmethod
    def ask_and_talk(text: str) -> str:
        """
        Orquestra resposta com streaming em tempo real + Piper TTS por sentença quando possível,
        mantendo execução de ferramentas com deduplicação anti-loop.
        """
        # 1. Bypass determinístico, cache ou fast-path de documento usam ask() + talk() diretamente
        det_response = handle_deterministic_command(text)
        if det_response:
            print(f"{Fore.GREEN}⚡ [Bypass Determinístico Instantâneo]{Style.RESET_ALL}")
            HISTORY.append({"role": "user", "content": text})
            HISTORY.append({"role": "assistant", "content": det_response})
            Interaction.talk(det_response)
            return det_response

        cached_res = fast_cache.get(text)
        if cached_res:
            print(f"{Fore.GREEN}⚡ [Cache Rápido em RAM]{Style.RESET_ALL} Resposta recuperada instantaneamente.")
            HISTORY.append({"role": "user", "content": text})
            HISTORY.append({"role": "assistant", "content": cached_res})
            Interaction.talk(cached_res)
            return cached_res

        tools = registry.to_ollama_tools(query=text)
        is_doc_related = active_context.is_query_related(text)
        has_action = active_context.has_action_intent(text)

        # Caso puramente conversacional (sem tools e fora de documento): streaming direto!
        if not tools and not (is_doc_related and not has_action):
            HISTORY.append({"role": "user", "content": text})
            threads_limit = max(2, (os.cpu_count() or 4) - 2)
            num_ctx = 8192 if get_history_token_estimate() > 2800 else 4096
            dynamic_sys_msg = {
                "role": "system",
                "content": config.build_system_prompt([], is_offline=config.OFFLINE_MODE),
            }
            print(f"{Fore.LIGHTBLACK_EX}🧠 Processando com Ollama ({config.OLLAMA_MODEL})...{Style.RESET_ALL}", end="\r", flush=True)
            final_content = Interaction._stream_final_synthesis(
                [dynamic_sys_msg] + HISTORY[1:],
                num_ctx=num_ctx,
                threads_limit=threads_limit,
                speak_stream=True,
            )
            HISTORY.append({"role": "assistant", "content": final_content})
            if len(HISTORY) >= 18 or get_history_token_estimate() > 5000:
                compact_history()
            fast_cache.set(text, final_content)
            return final_content

        # Caso com ferramentas ou documento ativo: usa ask() (com deduplicação e prompt enxuto) e fala com Piper singleton
        response = Interaction.ask(text)
        Interaction.talk(response)
        return response

    @staticmethod
    def talk(text: str) -> None:
        """
        Apresenta a resposta do assistente ao usuário.
        Usa PiperVoice em memória (singleton) com reprodução por sentença e CAVA.
        """
        if not text:
            return

        clean_display = clean_terminal_markdown(text)
        print(f"\n{Fore.CYAN}🤖 Assistente:{Style.RESET_ALL} {clean_display}\n")

        if not config.SPEAK_ENABLED:
            return

        spoken_text = normalize_for_speech(text)
        if not spoken_text.strip():
            return

        tts_session = _TTSStreamSession()
        sentences, remainder = _split_complete_sentences(spoken_text + " ")
        for sent in sentences:
            tts_session.push_text(sent)
        if remainder.strip():
            tts_session.push_text(remainder.strip())
        tts_session.finish()
