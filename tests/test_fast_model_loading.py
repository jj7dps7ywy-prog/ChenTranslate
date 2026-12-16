"""Verify when the quick model starts and how its process is retired."""

from io import BytesIO
from pathlib import Path
from subprocess import TimeoutExpired
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from offline_models import FAST_Q6_MODEL, LocalModel, MODEL_FILES, ModelError, fast_embedding_device, request
from translate import handle_request, serve


class FastModelLoadingTests(unittest.TestCase):
    def test_model_close_waits_again_after_forcing_exit(self):
        model = LocalModel("fast", "absent.gguf", "absent.exe")
        process = model.process = Mock()
        model.port, model.key = 54321, "fixture"
        process.poll.return_value = None
        process.wait.side_effect = [TimeoutExpired("llama-server", 1), 0]

        model.close()

        self.assertEqual(process.mock_calls, [call.poll(), call.terminate(), call.wait(timeout=1),
                                              call.kill(), call.wait(timeout=1)])
        self.assertIsNone(model.process)
        self.assertIsNone(model.port)
        self.assertIsNone(model.key)

    def test_model_close_timeout_prevents_reuse_and_retries_cleanup(self):
        model = LocalModel("fast", "absent.gguf", "absent.exe")
        process = model.process = Mock()
        model.port, model.key = 54321, "fixture"
        process.poll.return_value = None
        timeout = TimeoutExpired("llama-server", 1)
        process.wait.side_effect = [timeout, timeout, 0]

        with self.assertRaises(TimeoutExpired):
            model.close()
        self.assertIs(model.process, process)
        self.assertIsNone(model.port)
        self.assertIsNone(model.key)
        with self.assertRaisesRegex(ModelError, "不完整"):
            model.start()
        self.assertIsNone(model.process)
        self.assertEqual(process.terminate.call_count, 2)

    def test_shutdown_stops_the_worker_loop_even_if_model_cleanup_times_out(self):
        source = BytesIO(b'{"command":"shutdown"}\n{"command":"warm_ocr"}\n')
        output = BytesIO()
        with (patch("translate.sys.stdin", SimpleNamespace(buffer=source)),
              patch("translate.sys.stdout", SimpleNamespace(buffer=output)),
              patch("translate.sys.stderr"),
              patch("translate.close_candidate_model", side_effect=TimeoutExpired("llama-server", 1)) as close):
            serve()

        close.assert_called_once_with()
        self.assertIn(b'"error"', output.getvalue())
        self.assertEqual(source.readline(), b'{"command":"warm_ocr"}\n')

    def test_requests_close_without_writing_if_peer_cannot_be_verified(self):
        for cancelled in (None, lambda: False):
            with (self.subTest(streaming=cancelled is not None),
                  patch("offline_models.HTTPConnection") as connection,
                  patch("offline_models._verify_model_peer", side_effect=OSError("peer unavailable")) as verify):
                with self.assertRaisesRegex(OSError, "peer unavailable"):
                    request(54321, "fixture", "/v1/chat/completions", {"fixture": True},
                            owner_pid=1234, cancelled=cancelled)
                channel = connection.return_value
                channel.connect.assert_called_once_with()
                verify.assert_called_once_with(channel.sock, 1234)
                channel.request.assert_not_called()
                channel.close.assert_called_once_with()

    def test_embedding_device_leaves_room_and_ignores_the_integrated_adapter(self):
        probe = (b"  Vulkan3: NVIDIA GeForce RTX 3060 Laptop GPU (5994 MiB, 5226 MiB free)\r\n"
                 b"  Vulkan1: Intel(R) UHD Graphics (8079 MiB, 7419 MiB free)\r\n")
        self.assertEqual(fast_embedding_device(probe), "Vulkan3")
        self.assertIsNone(fast_embedding_device(probe.replace(b"5226 MiB", b"2200 MiB")))
        self.assertIsNone(fast_embedding_device(probe + probe))

    def test_explicit_q6_runtime_reports_cuda_and_uses_the_detected_device(self):
        root = Path(__file__).resolve().parent
        name, length = FAST_Q6_MODEL
        model = LocalModel("fast", root / name, root / "llama-server.exe")
        model.cpu_only = model.device_checked = False
        probe = b"Available devices:\n  CUDA1: NVIDIA GeForce RTX 3060 Laptop GPU (5994 MiB, 5226 MiB free)\n"
        with (patch.object(Path, "is_file", return_value=True),
              patch.object(Path, "stat", return_value=Mock(st_size=length)),
              patch("offline_models.subprocess.run", return_value=Mock(returncode=0, stdout=probe)),
              patch.object(model, "launch") as launch):
            model.start()
        self.assertEqual(model.last_startup["backend"], "cuda")
        self.assertTrue(model.last_startup["shared_embedding"])
        self.assertEqual(launch.call_args.args[1][1], "CUDA1")

    def test_retry_uses_the_regular_gpu_before_cpu_on_placement_failure(self):
        root = Path(__file__).resolve().parent
        weight, server = root / "fixture.gguf", root / "llama-server.exe"
        model = LocalModel("fast", weight, server)
        model.cpu_only, model.device_checked = False, True
        model.embedding_device = "Vulkan2"
        with (patch.object(Path, "is_file", return_value=True),
              patch.object(Path, "stat", return_value=Mock(st_size=1)),
              patch.dict(MODEL_FILES, {"fast": (weight.name, 1)}),
              patch.object(model, "launch", side_effect=[ModelError("resource unavailable"), None]) as launch):
            model.start()
        self.assertEqual(launch.call_count, 2)
        self.assertTrue(launch.call_args_list[0].args[1][-1].endswith("=Vulkan2"))
        self.assertEqual(launch.call_args_list[1].args, (25,))
        self.assertFalse(model.cpu_only)

    def test_slow_probe_keeps_the_device_if_enumeration_already_returned(self):
        root = Path(__file__).resolve().parent
        weight, server = root / "fixture.gguf", root / "llama-server.exe"
        for discovered_device in (b"Available devices:\n  Vulkan0: Intel UHD Graphics\n", b""):
            with self.subTest(discovered_device=discovered_device):
                model = LocalModel("fast", weight, server)
                model.cpu_only = model.device_checked = False
                with (patch.object(Path, "is_file", return_value=True),
                      patch.object(Path, "stat", return_value=Mock(st_size=1)),
                      patch.dict(MODEL_FILES, {"fast": (weight.name, 1)}),
                      patch("offline_models.subprocess.run",
                            side_effect=TimeoutExpired([str(server)], 5, output=discovered_device)),
                      patch.object(model, "launch") as launch):
                    model.start()
                self.assertEqual(model.last_startup["device_probe_status"], "timeout")
                self.assertEqual(model.cpu_only, not discovered_device)
                launch.assert_called_once_with(25 if discovered_device else 48)

    def test_source_grounded_amounts_do_not_start_a_server(self):
        model = LocalModel("fast", "absent.gguf", "absent.exe")
        text = model.translate("The proposal sets aside $2.4 million for repairs from a total budget of $8 million.")
        self.assertEqual(text, "该提案从 800 万美元的总预算中拨出 240 万美元用于维修。")
        self.assertIsNone(model.process)

    def test_generation_starts_once_and_uses_the_current_endpoint(self):
        model = LocalModel("fast", "absent.gguf", "absent.exe")

        def start():
            model.port = 54321
            model.key = "test"
            model.process = Mock(pid=1234)

        def translate(port, key, text, tier, decode, *, record_stage=None, include_alignment=False):
            decode(port, key, text, 48)
            return decode(port, key, text, 48)

        with (patch.object(model, "start", side_effect=start) as startup,
              patch("offline_models.candidate_translation", side_effect=translate),
              patch("offline_models.complete", return_value={"text": "示例", "finish": "stop"}) as complete):
            self.assertEqual(model.translate("An example"), "示例")
        startup.assert_called_once_with()
        self.assertEqual(complete.call_count, 2)
        self.assertTrue(all(call.args[:2] == (54321, "test") for call in complete.call_args_list))
        self.assertTrue(all(call.kwargs["owner_pid"] == 1234 for call in complete.call_args_list))

    def test_partial_worker_reply_carries_verified_live_content(self):
        model = LocalModel("fast", "absent.gguf", "absent.exe")
        model_reply = {"text": "阴影\tBloom", "finish": "partial", "layout": True,
                       "aligned": {"Shadows": "阴影"}, "verified_text": "阴影",
                       "verified_blocks": [{"source": "Shadows", "text": "阴影"}],
                       "failed_blocks": 1, "preserved_blocks": 0}
        with (patch("translate.candidate_model", return_value=model),
              patch("offline_models.candidate_translation", return_value=model_reply)):
            request = {"text": "Shadows\tBloom", "language": "en"}
            live = handle_request(dict(request, align=True))
            manual = handle_request(request)
        self.assertEqual((live["status"], live["text"]), ("partial", "阴影\tBloom"))
        self.assertEqual(live["aligned"], {"Shadows": "阴影"})
        self.assertEqual(live["verified_text"], "阴影")
        self.assertEqual(live["verified_blocks"], model_reply["verified_blocks"])
        self.assertEqual((live["failed_blocks"], live["preserved_blocks"]), (1, 0))
        self.assertEqual((manual["status"], manual["text"]), ("partial", live["text"]))
        self.assertNotIn("aligned", manual)
        self.assertNotIn("verified_text", manual)
        self.assertNotIn("verified_blocks", manual)

    def test_warmup_error_reports_the_failing_phase(self):
        model = LocalModel("fast", "absent.gguf", "absent.exe")
        with (patch("translate.candidate_model", return_value=model), patch("sys.stderr")):
            reply = handle_request({"command": "warmup", "language": "en"})
        self.assertIn("本地挡位模型文件缺失或不完整。", reply["error"])
        metrics = reply["performance"]
        self.assertEqual(metrics["failure_stage"], "asset_check")
        self.assertEqual(metrics["start_attempts"], 0)
        self.assertGreaterEqual(metrics["model_load_ms"], metrics["asset_check_ms"])

    def test_warmup_reports_gpu_to_cpu_fallback_and_reuse(self):
        root = Path(__file__).resolve().parent
        weight, server = root / "fixture.gguf", root / "llama-server.exe"
        model = LocalModel("fast", weight, server)
        model.cpu_only = model.device_checked = False
        gpu, cpu = Mock(), Mock()
        gpu.poll.return_value = cpu.poll.return_value = None
        self.addCleanup(model.close)
        with (patch.object(Path, "is_file", return_value=True),
              patch.object(Path, "stat", return_value=Mock(st_size=1)),
              patch.dict(MODEL_FILES, {"fast": (weight.name, 1)}),
              patch("translate.candidate_model", return_value=model),
              patch("offline_models.subprocess.run", return_value=Mock(returncode=0, stdout=b"Vulkan0")),
              patch("offline_models.subprocess.Popen", side_effect=[gpu, cpu]),
              patch.object(model, "wait_ready", side_effect=[ModelError("GPU unavailable"), None]),
              patch("offline_models.complete", return_value={"finish": "stop", "text": "示例"})):
            reply = handle_request({"command": "warmup", "language": "en"})
            again = handle_request({"command": "warmup", "language": "en"})
        model.close()

        self.assertTrue(reply["ready"])
        metrics = reply["performance"]
        self.assertEqual(metrics["start_attempts"], 2)
        self.assertEqual(metrics["backend"], "cpu")
        self.assertEqual(metrics["recovered_from_stage"], "server_ready")
        self.assertIsNone(metrics["failure_stage"])
        self.assertTrue({"device_probe_ms", "server_start_ms", "server_ready_ms", "prewarm_ms"} <= metrics.keys())
        self.assertEqual(again["performance"]["start_attempts"], 0)
        self.assertEqual(again["performance"]["model_load_ms"], 0)
        gpu.terminate.assert_called_once_with()
        cpu.terminate.assert_called_once_with()

    def test_cold_translation_keeps_the_existing_failure_category(self):
        model = LocalModel("fast", "absent.gguf", "absent.exe")

        def translate(port, key, text, tier, decode, *, record_stage=None, include_alignment=False):
            return decode(port, key, text, 48)

        with patch("offline_models.candidate_translation", side_effect=translate):
            with self.assertRaises(ModelError):
                model.translate("An example")
        metrics = model.last_performance
        self.assertEqual(metrics["failure_stage"], "load")
        self.assertEqual(metrics["startup_failure_stage"], "asset_check")
        self.assertIn("asset_check_ms", metrics)

if __name__ == "__main__":
    unittest.main()
