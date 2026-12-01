# Inference proxy

An nginx reverse proxy to put in front of a docLM model server on the same machine. It adds a bearer token on the chat route, a request-size cap, a per-address rate limit and an IP allow-list.

**Coedit cannot use it yet: the backend sends no token** ([BETA_TASKS.md](../../docs/BETA_TASKS.md), task e). It is its own Compose project (`coedit-inference`), is not part of Coedit's stack, and is not applied to any running one.

| Route | Token | Behaviour |
|---|---|---|
| `GET /health` | no | passed to the model server |
| `POST /v1/chat/completions` | **yes** | rate limit, then token, then passed on |
| anything else | | 404 |

The allow-list applies to every route. Settings, with their defaults, are in `docker-compose.inference.yml`: listen `127.0.0.1:8011`, model server `127.0.0.1:8010`, 30 requests a minute per address with a burst of 5, body at most 64 KB, 90 s for a reply. Allowed addresses are in `allow.conf` (default: `127.0.0.1` only).

## Run

Linux only (host networking). From the repository root:

```bash
python3 deploy/inference/make_token.py ~/.config/coedit-inference    # once; prints no token

# the model server, on loopback. --api-key-file makes it check the same token itself
~/doclm-llamacpp/build/bin/llama-server -m ~/doclm-llamacpp/models/docLM-v3-Q8_0.gguf \
    --alias docLM-v3-Q8_0 --api-key-file ~/.config/coedit-inference/token \
    --host 127.0.0.1 --port 8010 -c 4096 -np 1 -t 8 --jinja --no-webui

INFERENCE_SECRETS_DIR=~/.config/coedit-inference \
    docker compose -f deploy/inference/docker-compose.inference.yml up -d
python3 deploy/inference/smoke_test.py --token-file ~/.config/coedit-inference/token \
    --model docLM-v3-Q8_0
INFERENCE_SECRETS_DIR=~/.config/coedit-inference \
    docker compose -f deploy/inference/docker-compose.inference.yml down
```

Never add `-f docker-compose.yml` or `--remove-orphans` to these commands. For a token in a `curl` call, put the header in a mode-600 file and use `-H @file`, so it stays out of the process list; do not use `-v`.

Results of a run on this repository's development PC: [CPU_SERVING.md](../../docs/doclm/CPU_SERVING.md#the-inference-proxy).

## Limits

- **No TLS.** The token and the documents travel as plain HTTP. Beyond one machine, put TLS in front of the proxy or use a private encrypted network, and only then change `INFERENCE_LISTEN` and `allow.conf`. Neither was tested here.
- **The token comparison is nginx's, not constant-time.** It is case-sensitive. There is one token, with no rotation: make new files and restart both servers.
- The token files are mode 600. The nginx image reads them as root; rootless Docker was not tried.
- **The rate limit is per client address**, and the Coedit API is one address: all its users would share 30 requests a minute. Refused guesses count too, so anyone on an allowed address can use up that address's allowance.
- **No limit on requests waiting** for the model server, which generates one reply at a time with `-np 1`, and **no cap on `max_tokens`**.
- Untested: a second machine, IPv6, a long-running deployment, and `serve_doclm.py` behind this proxy. `serve_doclm.py` uses port 8009 and its own address rules, and sees the proxy's address, not the client's.
