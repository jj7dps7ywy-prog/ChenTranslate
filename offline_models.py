"""Authenticated loopback client for the application's offline Index-Translate models."""

from collections import Counter
from contextlib import contextmanager
from functools import lru_cache
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
from secrets import token_urlsafe
import socket
from struct import Struct
import subprocess
from threading import Event, Thread
from time import perf_counter, sleep

from candidate_layout import literal_spans, translate_layout
from translate import PROTECTED_ENGLISH
from fidelity_recovery import glossary_intact
from model_fidelity import (LONG_SOURCE_CHARS, movable_instrument, protected_spans,
                            translation_token_budget, verified_translation)
from screen_symbols import is_verbatim_line, key_prompt
from screen_terms import build_context, clarify_source_relations, exact_translation, translate_structured_crop
from source_web_spans import clarify_web_relations


HOST = "127.0.0.1"
PROMPT = "请将以下文本翻译为简体中文，直接输出翻译结果，不要进行任何解释。\n\n{source}"
_PROSE_DASH = re.compile(
    r"(?<=[.,;!?])[ \t]*(--(?:That|Which|Who|When|Where|While|But|And|For|So))(?=[ \t]+[a-z])"
)
_EVENT_NAME = re.compile(r"Local\\ChenTranslate-[0-9a-f]{32}\Z")
_GPU_DEVICE = re.compile(rb"\s*(Vulkan|CUDA)\d+\b")
_DISCRETE_DEVICE = re.compile(rb"\s*((?:Vulkan|CUDA)\d+): NVIDIA GeForce RTX [^\r\n]+ \(\d+ MiB, (\d+) MiB free\)")


def fast_embedding_device(probe_output):
    # Sharing the tied embedding on the discrete device needs the model's
    # measured allocation plus the existing 1 GiB margin for other windows.
    devices = [match for line in probe_output.splitlines() if (match := _DISCRETE_DEVICE.fullmatch(line))]
    if len(devices) == 1 and int(devices[0][2]) >= 3072:
        return devices[0][1].decode("ascii")
    return None


class TranslationCancelled(Exception):
    pass


@contextmanager
def cancellation_signal(name):
    """Open only the request-scoped event owned by the Windows UI."""
    if os.name != "nt" or not isinstance(name, str) or not _EVENT_NAME.fullmatch(name):
        yield None
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenEventW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.OpenEventW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenEventW(0x100000, False, name)  # SYNCHRONIZE
    try:
        yield (lambda: kernel.WaitForSingleObject(handle, 0) == 0) if handle else None
    finally:
        if handle:
            kernel.CloseHandle(handle)


def payload(source, prompt):
    return {"messages": [{"role": "user", "content": prompt.format(source=source)}],
            "chat_template_kwargs": {"enable_thinking": False}}


@lru_cache(maxsize=1)
def _tcp_table_api():
    import ctypes
    from ctypes import wintypes

    api = ctypes.WinDLL("iphlpapi.dll", winmode=0x800).GetExtendedTcpTable  # System32
    api.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL,
                    wintypes.ULONG, ctypes.c_int, wintypes.ULONG)
    api.restype = wintypes.DWORD
    return api


def _verify_model_peer(transport, pid):
    import ctypes
    from ctypes import wintypes

    client_address, client_port = transport.getsockname()
    server_address, server_port = transport.getpeername()
    word, row = Struct("=I"), Struct("=6I")
    expected = (5, word.unpack(socket.inet_aton(server_address))[0], socket.htons(server_port),
                word.unpack(socket.inet_aton(client_address))[0], socket.htons(client_port), pid)
    # Compare the established server-side endpoint, including the client's ephemeral port.
    get_table = _tcp_table_api()
    size = wintypes.DWORD(4096)
    for _ in range(3):
        table = ctypes.create_string_buffer(size.value)
        result = get_table(table, ctypes.byref(size), False, socket.AF_INET, 4, 0)  # OWNER_PID_CONNECTIONS
        if result == 0:
            count = word.unpack_from(table)[0]
            end = word.size + count * row.size
            if end <= len(table) and expected in row.iter_unpack(memoryview(table)[word.size:end]):
                return
            break
        if result != 122:  # ERROR_INSUFFICIENT_BUFFER
            break
    raise OSError("无法确认本地翻译服务属于当前模型进程。")


def read_completion_stream(response):
    text = []
    reasoning = False
    finish = None
    usage = timings = None
    for line in response:
        if not line.startswith(b"data:"):
            continue
        body = line[5:].strip()
        if body == b"[DONE]":
            break
        packet = json.loads(body)
        usage = packet.get("usage") or usage
        timings = packet.get("timings") or timings
        if packet.get("choices"):
            choice = packet["choices"][0]
            delta = choice.get("delta", {})
            text.append(delta.get("content") or "")
            reasoning = reasoning or bool(delta.get("reasoning_content"))
            finish = choice.get("finish_reason") or finish
    if finish is None:
        raise RuntimeError("The local model did not complete its stream.")
    message = {"content": "".join(text), "reasoning_content": reasoning}
    return {"choices": [{"message": message, "finish_reason": finish}], "usage": usage, "timings": timings}


def request(port, key, route, payload=None, timeout=30, *, owner_pid=None, cancelled=None):
    if cancelled is not None and cancelled():
        raise TranslationCancelled()
    deadline = perf_counter() + timeout
    channel = HTTPConnection(HOST, port, timeout=timeout)
    reason = None
    watcher = None
    try:
        channel.connect()
        transport = channel.sock
        if owner_pid is not None:
            _verify_model_peer(transport, owner_pid)
        channel.auto_open = False  # Send only on the socket whose peer we just checked.
        if cancelled is not None:
            done = Event()

            def watch():
                nonlocal reason
                while not done.wait(0.025):
                    if cancelled():
                        reason = TranslationCancelled
                    elif perf_counter() >= deadline:
                        reason = TimeoutError
                    if reason:
                        try:
                            transport.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                        return

            payload = dict(payload, stream=True)
            watcher = Thread(target=watch, daemon=True)
            watcher.start()
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        channel.request("POST" if body is not None else "GET", route, body,
                        {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        with channel.getresponse() as response:
            if cancelled is not None:
                return response.status, read_completion_stream(response) if response.status == 200 else {}
            return response.status, json.loads(response.read())
    except (OSError, HTTPException, RuntimeError) as error:
        if reason is not None:
            raise reason() from error
        raise
    finally:
        if watcher:
            done.set()
        channel.close()
        if watcher:
            watcher.join()


def complete(port, key, source, limit=1024, preserve_markers=False, instructions=(), heading=None,
             base_prompt=PROMPT, timeout=90, cancelled=None, *, owner_pid=None):
    start = perf_counter()
    prompt = base_prompt
    guidance = list(instructions)
    if "score" in source.lower() or "dozen" in source.lower():
        from fidelity_checks import counted_year_offsets

        for phrase, count, direction in counted_year_offsets(source):
            guidance.append(f"原文的 {phrase} 表示 {count} 年{direction}。")
    if preserve_markers:
        guidance.append("按原顺序逐一保留每个方括号占位符，不能翻译或省略占位符。")
    if heading:
        guidance.append(f"仅用标题理解正文，译文中不要输出标题：{heading}")
    if guidance:
        safe_guidance = "\n".join(guidance).replace("{", "{{").replace("}", "}}")
        prompt = (base_prompt.replace("\n\n", f"\n{safe_guidance}\n\n", 1) if base_prompt == PROMPT
                  else f"{safe_guidance}\n\n{base_prompt}")
    body = {
        **payload(source, prompt), "temperature": 0, "max_tokens": limit, "cache_prompt": False,
    }
    status, data = request(port, key, "/v1/chat/completions", body, timeout, owner_pid=owner_pid, cancelled=cancelled)
    if status != 200:
        raise RuntimeError(f"Model returned HTTP {status}.")
    choice = data["choices"][0]
    message = choice["message"]
    answer = (message.get("content") or "").strip()
    reasoning = bool(message.get("reasoning_content") or "<think>" in answer or "</think>" in answer)
    return {
        "text": answer, "finish": "reasoning" if reasoning else choice["finish_reason"], "reasoning_returned": reasoning,
        "wall_ms": round((perf_counter() - start) * 1000, 3),
        "usage": data.get("usage"), "timings": data.get("timings"),
    }


MODEL_FILES = {
    "fast": ("Index-Translate-2B.Q8_0.gguf", 2076674560),
    "quality": ("Index-Translate-9B.Q3_K_M.gguf", 4737609152),
}
FAST_Q6_MODEL = ("Index-Translate-2B.Q6_K.gguf", 1606323712)
WARMUP = "The archive will be available on Monday."


class ModelError(RuntimeError):
    def __init__(self, message, *, partial=None, aligned=None, verified_text=None,
                 verified_blocks=None, failed_blocks=None, preserved_blocks=None):
        super().__init__(message)
        self.partial = partial
        self.aligned = aligned
        self.verified_text = verified_text
        self.verified_blocks = verified_blocks
        self.failed_blocks = failed_blocks
        self.preserved_blocks = preserved_blocks


def candidate_translation(port, key, text, tier, decoder, *, prefer_glossary=False, record_stage=None,
                          include_alignment=False):
    context = build_context(text)
    if "\n" not in text:
        if direct := key_prompt(text) or exact_translation(text, context):
            return {"text": direct, "finish": "stop", "direct": True, "wall_ms": 0.0}
        literal = PROTECTED_ENGLISH.fullmatch(text.strip().rstrip(".,;:!?"))
        if is_verbatim_line(text) or (literal and (literal["url"] or literal["email"])):
            return {"text": text, "finish": "stop", "direct": True, "wall_ms": 0.0}
    if direct := translate_structured_crop(text):
        return {"text": direct, "finish": "stop", "direct": True, "wall_ms": 0.0}
    fast = tier == "fast"

    def with_literal_spans(source, exact):
        spans = protected_spans(source, protect_permissions=fast, label_context=context)
        preserved = []
        covered = set()
        for left, right, target in spans:
            inside = [span for span in exact if span[0] < right and span[1] > left]
            if any(start < left or end > right for start, end, _ in inside):
                continue
            required = Counter(value for _, _, value in inside)
            if all(target.count(value) >= count for value, count in required.items()):
                preserved.append((left, right, target))
                covered.update(inside)
        return sorted(preserved + [span for span in exact if span not in covered])

    def decode_layout(source, exact, *, instructions=()):
        spans = with_literal_spans(source, exact)
        if instructions:
            # Framed labels are verified one by one after decoding. Running
            # paragraph repair here can split the numbered response itself.
            if record_stage:
                record_stage("layout_batch")
            return decoder(port, key, source, translation_token_budget(source), instructions=instructions)

        remaining_calls = 2
        if record_stage:
            record_stage("layout_single")

        def framed(port, key, value, limit, **options):
            nonlocal remaining_calls
            if not remaining_calls:
                return {"text": "", "finish": "retry_limit", "wall_ms": 0.0}
            remaining_calls -= 1
            return decoder(port, key, value, limit, **options)

        return verified_translation(port, key, source, source, spans,
                                    policy=tier, decoder=framed)

    def preserves_terms(source, target):
        spans = with_literal_spans(source, literal_spans(source))
        order = [index for index, span in enumerate(spans) if not movable_instrument(source, span)]
        return glossary_intact(target, spans, order)

    layout = translate_layout(text, decode_layout, context, preserves_terms=preserves_terms,
                              include_alignment=include_alignment)
    if layout is not None:
        return layout
    source = clarify_web_relations(clarify_source_relations(text, clarify_deletion=fast))
    # A double hyphen following clause punctuation can be a printed em dash.
    # Keep explicit code spans and standalone command-line options protected.
    prose_dashes = {match.span(1) for match in _PROSE_DASH.finditer(source)}
    exact = [span for span in literal_spans(source) if span[:2] not in prose_dashes]
    spans = with_literal_spans(source, exact)
    return verified_translation(port, key, text, source, spans, policy=tier, decoder=decoder,
                                prefer_glossary=prefer_glossary, keep_partial=source == text,
                                include_alignment=include_alignment)


@contextmanager
def measure_startup(metrics, phase):
    started = perf_counter()
    try:
        yield
    except Exception:
        metrics["failure_stage"] = phase
        raise
    finally:
        key = phase + "_ms"
        metrics[key] = round(metrics.get(key, 0) + (perf_counter() - started) * 1000, 2)


class LocalModel:
    def __init__(self, tier, model, server):
        self.tier = tier
        self.model = Path(model)
        self.server = Path(server)
        self.process = None
        self.port = None
        self.key = None
        self.cpu_only = os.environ.get("SCREEN_TRANSLATION_CPU_ONLY") == "1"
        self.gpu_backend = "vulkan"
        self.device_checked = self.cpu_only
        self.embedding_device = None
        self.last_performance = None
        self.last_startup = None

    def start(self):
        self.last_startup = None
        if self.port is not None and self.process is not None and self.process.poll() is None:
            return

        metrics = {"start_attempts": 0, "failure_stage": None}
        self.last_startup = metrics
        started = perf_counter()
        try:
            self._start_new(metrics)
        finally:
            metrics["backend"] = "cpu" if self.cpu_only else self.gpu_backend
            metrics["model_load_ms"] = round((perf_counter() - started) * 1000, 2)

    def _start_new(self, metrics):
        with measure_startup(metrics, "startup_cleanup"):
            self.close()
        with measure_startup(metrics, "asset_check"):
            expected = (FAST_Q6_MODEL if self.tier == "fast" and self.model.name == FAST_Q6_MODEL[0]
                        else MODEL_FILES.get(self.tier))
            if (expected is None or not self.model.is_absolute() or not self.server.is_absolute()
                    or self.model.name != expected[0] or not self.model.is_file()
                    or self.model.stat().st_size != expected[1] or not self.server.is_file()):
                raise ModelError("本地挡位模型文件缺失或不完整。")

        if not self.device_checked:
            with measure_startup(metrics, "device_probe"):
                devices = b""
                status = "unavailable"
                try:
                    probe = subprocess.run([str(self.server), "--list-devices"],
                                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, cwd=self.server.parent, timeout=5,
                                           creationflags=subprocess.CREATE_NO_WINDOW)
                    if probe.returncode == 0:
                        devices = probe.stdout
                    else:
                        status = "failed"
                except subprocess.TimeoutExpired as error:
                    # Device enumeration can finish before a driver delays the probe process's exit.
                    devices = error.stdout or b""
                    status = "timeout"
                except OSError:
                    status = "failed"
                backend = next((match[1].decode("ascii").lower() for line in devices.splitlines()
                                if (match := _GPU_DEVICE.match(line))), None)
                self.cpu_only = backend is None
                if backend is not None:
                    self.gpu_backend = backend
                metrics["device_probe_status"] = "available" if not self.cpu_only and status == "unavailable" else status
                if not self.cpu_only and self.tier == "fast":
                    self.embedding_device = fast_embedding_device(devices)
                self.device_checked = True
        if self.tier == "quality" and self.cpu_only:
            metrics["failure_stage"] = "device_probe"
            raise ModelError("质量模型需要可用的 Vulkan 显卡。请使用快速模型。")
        if self.embedding_device and not self.cpu_only:
            device = self.embedding_device
            try:
                self.launch(12, ("--device", device, "--override-tensor", rf"^token_embd\.weight$={device}"))
                metrics["shared_embedding"] = True
                return
            except (ModelError, OSError):
                # The driver's available memory can change after probing. Retry
                # with the regular placement before falling back to CPU.
                metrics["recovered_from_stage"] = metrics["failure_stage"]
                metrics["failure_stage"] = None
                self.embedding_device = None
        try:
            self.launch(25 if self.tier == "fast" and not self.cpu_only else 48)
        except (ModelError, OSError):
            if self.tier != "fast" or self.cpu_only:
                raise
            self.cpu_only = True
            failed_stage = metrics["failure_stage"]
            metrics["failure_stage"] = None
            self.launch(40)
            metrics["recovered_from_stage"] = failed_stage

    def launch(self, load_timeout, device_flags=()):
        metrics = self.last_startup if self.last_startup is not None else {"start_attempts": 0}
        if self.process is not None:
            with measure_startup(metrics, "startup_cleanup"):
                self.close()
        metrics["start_attempts"] += 1
        with measure_startup(metrics, "server_start"):
            with socket.socket() as reservation:
                reservation.bind((HOST, 0))
                self.port = reservation.getsockname()[1]
            self.key = token_urlsafe(24)
            env = {name: value for name, value in os.environ.items() if not name.upper().startswith("LLAMA_ARG_")}
            env["LLAMA_API_KEY"] = self.key
            logical = os.cpu_count() or 4
            threads = str(max(1, min(5, (logical + 1) // 3))) if self.cpu_only else "3"
            self.process = subprocess.Popen([
                str(self.server), "--host", HOST, "--port", str(self.port), "--model", str(self.model),
                "--jinja", "--offline", "--no-webui", "--no-webui-mcp-proxy", "--no-slots", "--no-mmproj",
                "--reasoning", "off", "--ctx-size", "2048", "--fit", "on", "--fit-target", "1024",
                "--parallel", "1", "--batch-size", "256", "--ubatch-size", "128", "--threads", threads,
                "--threads-batch", threads, "--poll", "0", "--poll-batch", "0", "--cache-ram", "0",
                "--no-context-shift", "--load-mode", "none", "--no-warmup", "--log-disable",
                *device_flags,
                *(["--device", "none"] if self.cpu_only else []),
            ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                cwd=self.server.parent, env=env,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        try:
            with measure_startup(metrics, "server_ready"):
                self.wait_ready(load_timeout)
            with measure_startup(metrics, "prewarm"):
                probe = complete(self.port, self.key, WARMUP, 64, timeout=8, owner_pid=self.process.pid)
                if probe["finish"] != "stop" or not probe["text"]:
                    raise ModelError("本地挡位模型未能完成加载测试。")
        except BaseException:
            with measure_startup(metrics, "startup_cleanup"):
                self.close()
            raise

    def wait_ready(self, timeout):
        deadline = perf_counter() + timeout
        while perf_counter() < deadline:
            if self.process.poll() is not None:
                raise ModelError("本地挡位模型未能启动。")
            try:
                status, data = request(self.port, self.key, "/health", timeout=1, owner_pid=self.process.pid)
                if status == 200 and data.get("status") == "ok" and self.process.poll() is None:
                    return
            except OSError:
                pass
            sleep(0.15)
        raise ModelError("本地挡位模型加载超时。")

    def translate(self, text, cancelled=None, include_alignment=False):
        self.last_alignment = None
        deadline = None
        timed_out = False
        stage = "translation"
        metrics = dict(backend=None, model_load_ms=0, decode_ms=0, decode_calls=0,
                       cleanup_ms=0, failure_stage=None)
        self.last_performance = metrics

        def record_stage(value):
            nonlocal stage
            stage = value

        def prepare():
            started = perf_counter()
            try:
                self.start()
            except (ModelError, OSError, subprocess.SubprocessError):
                metrics["failure_stage"] = "load"
                raise
            finally:
                metrics["backend"] = "cpu" if self.cpu_only else self.gpu_backend
                if self.last_startup is not None:
                    metrics["model_load_ms"] = round((perf_counter() - started) * 1000, 2)
                    metrics.update({key: value for key, value in self.last_startup.items()
                                    if key not in ("backend", "model_load_ms", "failure_stage")})
                    metrics["startup_failure_stage"] = self.last_startup["failure_stage"]

        if self.tier != "fast":
            prepare()
            deadline = perf_counter() + 42

        def decode(_port, _key, source, limit, **guidance):
            nonlocal deadline, timed_out
            if cancelled is not None and cancelled():
                raise TranslationCancelled()
            if deadline is None:
                # Fully covered labels and structured rows never enter the decoder.
                prepare()
                extra = min(12, 3 + (len(text) - LONG_SOURCE_CHARS) / 80) if len(text) >= LONG_SOURCE_CHARS else 0
                deadline = perf_counter() + (35 + 2 * extra if self.cpu_only else 12 + extra)
            left = deadline - perf_counter()
            if timed_out or left <= 0:
                metrics["failure_stage"] = metrics["failure_stage"] or stage
                return {"text": "", "finish": "timeout", "wall_ms": 0.0}
            start = perf_counter()
            cleanup = 0.0
            metrics["decode_calls"] += 1
            try:
                if cancelled is not None:
                    guidance["cancelled"] = cancelled
                response = complete(self.port, self.key, source, limit, timeout=left,
                                    owner_pid=self.process.pid, **guidance)
                timings = response.get("timings") or {}
                for key in ("prompt_n", "prompt_ms", "predicted_n", "predicted_ms"):
                    value = timings.get(key)
                    if isinstance(value, (int, float)):
                        metrics[key] = round(metrics.get(key, 0) + value, 3)
                return response
            except TimeoutError:
                # A disconnected request may still be decoding. End it before accepting new work.
                timed_out = True
                metrics["failure_stage"] = stage
                cleanup = perf_counter()
                if cancelled is None:
                    self.close()
                cleanup = perf_counter() - cleanup
                return {"text": "", "finish": "timeout", "wall_ms": (perf_counter() - start) * 1000}
            finally:
                metrics["cleanup_ms"] += round(cleanup * 1000, 2)
                metrics["decode_ms"] += round((perf_counter() - start - cleanup) * 1000, 2)

        reply = candidate_translation(self.port, self.key, text, self.tier, decode, record_stage=record_stage,
                                      include_alignment=include_alignment)
        if reply.get("verification", {}).get("remaining"):
            metrics["failure_stage"] = metrics["failure_stage"] or "fidelity"
            raise ModelError("译文未能保留原文中的操作或条件，请缩小圈选范围后重试。")
        if reply["finish"] == "partial":
            metrics["failure_stage"] = metrics["failure_stage"] or ("layout_validation" if reply.get("layout") else "fidelity")
            raise ModelError("部分内容未能核验，可保留原文重试。", partial=reply["text"],
                             aligned=reply.get("aligned"), verified_text=reply.get("verified_text"),
                             verified_blocks=reply.get("verified_blocks"), failed_blocks=reply.get("failed_blocks"),
                             preserved_blocks=reply.get("preserved_blocks"))
        if reply["finish"] != "stop" or not reply["text"]:
            metrics["failure_stage"] = metrics["failure_stage"] or stage
            if timed_out or (deadline is not None and perf_counter() >= deadline):
                raise ModelError("挡位翻译超时，请缩小圈选范围后重试。")
            raise ModelError("本地挡位模型未能生成完整译文，请缩小圈选范围后重试。")
        self.last_alignment = reply.get("aligned")
        return reply["text"]

    def close(self):
        self.port = self.key = None
        process = self.process
        if process is None:
            return
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1)
        # Retain the process handle if cleanup failed, so a retry can finish before relaunching.
        self.process = None
