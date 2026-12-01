#!/usr/bin/env python3
"""Scoped docLM server: the bf16 base once, with the v2 adapter used ONLY for suggest_edits.

Same /v1/chat/completions request and response as serve_hf.py (which is not changed). The
response's "model" field names the path that ran: --adapter-name (default docLM-v2; adapter on)
or phi4-mini-base (adapter disabled). The name is only a label: pass --adapter-name docLM-v3
when --adapter is v3. Coedit's Fix accepts docLM-v2, docLM-v3 and the names in
DOCLM_EXTRA_MODELS. A request is suggest_edits when its system message is exactly
scoring.SYSTEM_PROMPTS["suggest_edits"], the prompt the adapter was trained on; an optional
"task" field, if sent, decides instead. Everything else runs on the base. GET /health.
An optional "repetition_penalty" (1.0 to 2.0, default 1.0) applies only when the adapter is off.
One generation at a time, NO AUTHENTICATION. Never use on a shared host.

By default it listens on 127.0.0.1 only. For a Docker container to reach it, also listen on the
Docker bridge gateway (what host.docker.internal:host-gateway resolves to) and name the clients
that may connect; every other address gets 403:

      --host 127.0.0.1 --host 172.17.0.1 --allow-client 172.19.0.0/16

(172.19.0.0/16 stands for the subnet of the Compose network:
`docker network inspect <project>_default`.) 0.0.0.0 is refused. The check is made by this
program, not by a firewall: other containers and hosts can still open a connection to the port.

  ~/doclm-env/bin/python scripts/doclm/serve_doclm.py \
      --model-path ~/doclm-models/Phi-4-mini-instruct --adapter ~/doclm-runs/v2-lora/adapter
"""

from __future__ import annotations

import argparse
import contextlib
import ipaddress
import json
import re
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
MAX_PENALTY = 2.0
LOOPBACK = ipaddress.ip_network("127.0.0.0/8")
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")  # as backend/app/config.py
VERSION = re.compile(r"(?<![A-Za-z])v(\d+[a-z]?)(?![A-Za-z0-9])", re.IGNORECASE)


def check_adapter_name(name: str, adapter: Path) -> None:
    """ValueError for a name that cannot label this adapter. The version check compares only the
    last two folder names of the adapter's path with the name: it catches v3 left under the
    default docLM-v2, but proves nothing about the weights."""
    if not MODEL_NAME.fullmatch(name) or name.lower() == BASE_NAME:
        raise ValueError(f"--adapter-name {name!r}: give an exact name, not the base model's")
    named = {v.lower() for v in VERSION.findall(name)}
    folders = "/".join(adapter.resolve().parts[-2:])
    found = {v.lower() for v in VERSION.findall(folders)}
    if named and found and not named & found:
        raise ValueError(
            f"the adapter folder says v{'/v'.join(sorted(found))} but the reported name would "
            f"be {name}: set --adapter-name to match"
        )


def exposure(hosts: list[str] | None, allow: list[str] | None) -> tuple[list[str], list]:
    """(addresses to listen on, networks that may connect), or ValueError. Listening beyond
    loopback needs an explicit list, and only private addresses and networks are accepted."""
    hosts = hosts or ["127.0.0.1"]
    beyond = False
    for host in hosts:
        address = ipaddress.ip_address(host)  # a literal address: no names
        if address.version != 4 or address.is_unspecified or not address.is_private:
            raise ValueError(f"refusing to listen on {host}: give a private IPv4 address")
        beyond = beyond or not address.is_loopback
    networks = [LOOPBACK]
    for cidr in allow or []:
        network = ipaddress.ip_network(cidr)
        if network.version != 4 or not network.is_private or network.prefixlen < 12:
            raise ValueError(f"--allow-client {cidr}: give a private IPv4 network, /12 or smaller")
        networks.append(network)
    if beyond and not allow:
        raise ValueError("listening beyond loopback needs --allow-client")
    return hosts, networks


def may_connect(client: str, allowed: list) -> bool:
    try:
        address = ipaddress.ip_address(client)
    except ValueError:
        return False
    return any(address in network for network in allowed)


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
        penalty = req.get("repetition_penalty", 1.0)
        if isinstance(penalty, bool) or not isinstance(penalty, int | float):
            return None
        if not 1.0 <= penalty <= MAX_PENALTY:
            return None
        return req | {
            "repetition_penalty": float(penalty),
            "max_tokens": int(req.get("max_tokens") or DEFAULT_MAX_TOKENS),
            "seed": None if seed is None else int(seed),
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def make_handler(
    engine: Engine, allowed: list | None = None, adapter_name: str = ADAPTER_NAME
) -> type[BaseHTTPRequestHandler]:
    allowed = [LOOPBACK] if allowed is None else allowed

    class H(BaseHTTPRequestHandler):
        def _refused(self) -> bool:
            if may_connect(self.client_address[0], allowed):
                return False
            print(f"refused a client: {self.client_address[0]}", file=sys.stderr, flush=True)
            self.send_error(403)
            return True

        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self._refused():
                return
            if self.path.rstrip("/") != "/health":
                self.send_error(404)
                return
            self._send(
                200,
                {
                    "status": "ok",
                    "adapter_model": adapter_name,
                    "base_model": BASE_NAME,
                    "adapter_tasks": [ADAPTER_TASK],
                },
            )

        def do_POST(self) -> None:
            if self._refused():
                return
            if not self.path.rstrip("/").endswith("/chat/completions"):
                self.send_error(404)
                return
            req = _parse(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            if req is None:
                self._send(400, {"error": "not a usable chat completion request"})
                return
            adapter = use_adapter(req)
            gen = serve_hf.generation_kwargs(req)
            if not adapter and req["repetition_penalty"] != 1.0:
                gen["repetition_penalty"] = req["repetition_penalty"]
            try:
                text, n_in, n_out, vram = engine.generate(
                    req["messages"],
                    req["max_tokens"],
                    gen,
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
                    "model": adapter_name if adapter else BASE_NAME,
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


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--model-path", type=Path, required=True)
    ap.add_argument("--adapter", type=Path, required=True, help="the LoRA directory")
    ap.add_argument(
        "--adapter-name",
        default=ADAPTER_NAME,
        help=f"the model name reported when the adapter is on (default {ADAPTER_NAME})",
    )
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--host", action="append", help="repeatable; default 127.0.0.1")
    ap.add_argument(
        "--allow-client", action="append", help="repeatable CIDR; loopback is always allowed"
    )
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        hosts, allowed = exposure(args.host, args.allow_client)
        check_adapter_name(args.adapter_name, args.adapter.expanduser())
    except ValueError as exc:
        print(f"docLM server NOT started: {exc}", file=sys.stderr)
        return 2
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
    # one engine: one lock for all
    handler = make_handler(Engine(model, tok), allowed, args.adapter_name)
    servers = [ThreadingHTTPServer((host, args.port), handler) for host in hosts]
    for server in servers[1:]:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    where = ", ".join(f"http://{host}:{args.port}/v1" for host in hosts)
    print(f"serving docLM (scoped) on {where}", flush=True)
    print(f"adapter reported as: {args.adapter_name}", flush=True)
    print(f"clients allowed: {', '.join(map(str, allowed))}", flush=True)
    servers[0].serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
