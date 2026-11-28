#!/usr/bin/env python3
"""Scoped docLM server: the bf16 base once, with the v2 adapter used ONLY for suggest_edits.

Same /v1/chat/completions request and response as serve_hf.py (which is not changed). The
response's "model" field names the path that ran: docLM-v2 (adapter on) or phi4-mini-base
(adapter disabled). A request is suggest_edits when its system message is exactly
scoring.SYSTEM_PROMPTS["suggest_edits"], the prompt the adapter was trained on; an optional
"task" field, if sent, decides instead. Everything else runs on the base. GET /health.
Loopback only, no auth, one generation at a time. Never use on a shared host.

  ~/doclm-env/bin/python scripts/doclm/serve_doclm.py \
      --model-path ~/doclm-models/Phi-4-mini-instruct --adapter ~/doclm-runs/v2-lora/adapter
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import threading
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import serve_hf
from scoring import SYSTEM_PROMPTS

DEFAULT_PORT = 8009
ADAPTER_TASK = "suggest_edits"
ADAPTER_NAME = "docLM-v2"
BASE_NAME = "phi4-mini-base"
DEFAULT_MAX_TOKENS = 1024  # as serve_hf.py


def use_adapter(req: dict) -> bool:
    """True only for suggest_edits. A user message can never switch the adapter on."""
    if "task" in req:
        return req["task"] == ADAPTER_TASK
    first = (req.get("messages") or [{}])[0]
    return first.get("role") == "system" and first.get("content") == SYSTEM_PROMPTS[ADAPTER_TASK]


class Engine:
    def __init__(self, model, tok) -> None:
        self.model, self.tok = model, tok
        self.lock = threading.Lock()

    def generate(
        self, messages: list, max_new: int, gen: dict, adapter: bool, seed: int | None
    ) -> tuple[str, int, int, int]:
        """(reply, prompt tokens, completion tokens, peak VRAM MiB). disable_adapter() changes
        the whole model, so it is entered and left INSIDE the same lock as generation."""
        with self.lock, contextlib.nullcontext() if adapter else self.model.disable_adapter():
            return self._run(messages, max_new, gen, seed)

    def _run(self, messages: list, max_new: int, gen: dict, seed: int | None):
        import torch

        enc = self.tok.apply_chat_template(
            messages, add_generation_prompt=True, return_tensors="pt", return_dict=True
        ).to("cuda")
        with torch.inference_mode():
            if gen["do_sample"] and seed is not None:
                torch.manual_seed(seed)  # best effort; CUDA is not bit-exact
            out = self.model.generate(**enc, max_new_tokens=max_new, **gen)
        n_in = enc["input_ids"].shape[1]
        text = self.tok.decode(out[0][n_in:], skip_special_tokens=True)
        return text, n_in, int(out.shape[1] - n_in), torch.cuda.max_memory_allocated() // 2**20


def _parse(raw: bytes) -> dict | None:
    """The request with its numbers converted, or None if it is not a usable chat request."""
    try:
        req = json.loads(raw)
        messages = req["messages"]
        if not (isinstance(messages, list) and messages):
            return None
        if not all(isinstance(m, dict) for m in messages):
            return None
        seed = req.get("seed")
        return req | {
            "max_tokens": int(req.get("max_tokens") or DEFAULT_MAX_TOKENS),
            "seed": None if seed is None else int(seed),
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def make_handler(engine: Engine) -> type[BaseHTTPRequestHandler]:
    class H(BaseHTTPRequestHandler):
        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path.rstrip("/") != "/health":
                self.send_error(404)
                return
            self._send(
                200,
                {
                    "status": "ok",
                    "adapter_model": ADAPTER_NAME,
                    "base_model": BASE_NAME,
                    "adapter_tasks": [ADAPTER_TASK],
                },
            )

        def do_POST(self) -> None:
            if not self.path.rstrip("/").endswith("/chat/completions"):
                self.send_error(404)
                return
            req = _parse(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            if req is None:
                self._send(400, {"error": "not a usable chat completion request"})
                return
            adapter = use_adapter(req)
            try:
                text, n_in, n_out, vram = engine.generate(
                    req["messages"],
                    req["max_tokens"],
                    serve_hf.generation_kwargs(req),
                    adapter,
                    req["seed"],
                )
            except Exception as exc:  # noqa: BLE001 - the message may quote the document
                print(f"generation failed: {type(exc).__name__}", file=sys.stderr, flush=True)
                self._send(500, {"error": "generation failed"})
                return
            self._send(
                200,
                {
                    "model": ADAPTER_NAME if adapter else BASE_NAME,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": text},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": n_in,
                        "completion_tokens": n_out,
                        "peak_vram_mib": vram,
                    },
                },
            )

        def log_message(self, *_a: object) -> None:  # request bodies may be private documents
            return

    return H


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--model-path", type=Path, required=True)
    ap.add_argument("--adapter", type=Path, required=True, help="the v2 LoRA directory")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = ap.parse_args(argv)
    model_path, adapter = args.model_path.expanduser(), args.adapter.expanduser()
    if problems := serve_hf.check_weights(str(model_path)):
        print("docLM server NOT started: " + "; ".join(problems), file=sys.stderr)
        return 3
    if not (adapter / "adapter_config.json").exists():
        print(f"docLM server NOT started: no adapter in {adapter}", file=sys.stderr)
        return 3

    import torch  # imported late so the tests and --help work without the training env

    if not torch.cuda.is_available():  # never fall back to CPU silently
        print("ERROR: torch.cuda.is_available() is False; refusing to run on CPU", file=sys.stderr)
        return 4
    import dev_check

    model, tok = dev_check.load_models(model_path, adapter)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(Engine(model, tok)))
    print(f"serving docLM (scoped) on http://127.0.0.1:{args.port}/v1", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
