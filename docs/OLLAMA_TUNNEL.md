# Ollama on the laptop, reachable from Render

For Congress Day: the live API on Render can use a small model running on the demo laptop, free, through a
Cloudflare quick tunnel. Ollama counts as `local` privacy, so patient-page questions may go to it in pilot mode too.

```text
Render API ──https──> https://<random>.trycloudflare.com ──> cloudflared ──> ollama_gate.py :11435 ──> Ollama :11434
                       (Cloudflare quick tunnel)                               (checks X-Ollama-Token)
```

The gate is the only thing the tunnel reaches. It refuses any request without the token (401) and opens only
`POST /v1/chat/completions`, `GET /v1/models` and `GET /api/tags`; pulling, deleting or creating models stays
impossible from outside (404). The token is not passed on to Ollama.

When the laptop is off, asleep or offline, the API skips Ollama quietly: three failed calls open its breaker for
60 s, and the next provider in the chain answers.

## 1. Install Ollama and pull a model (once)

PowerShell:

```powershell
winget install Ollama.Ollama
ollama pull gemma3:4b
```

Ollama starts in the tray and listens on `http://127.0.0.1:11434`. Measured results for the two models tried on
this laptop are at the end of this page.

## 2. Start the gate

Pick a long random token (at least 16 characters; the gate refuses a shorter one) and keep it out of chat and
git:

```powershell
$env:OLLAMA_TUNNEL_TOKEN = -join ((48..57)+(65..90)+(97..122) | Get-Random -Count 40 | % {[char]$_})
$env:OLLAMA_TUNNEL_TOKEN   # copy this into Render in step 4
backend\.venv\Scripts\python backend\scripts\ollama_gate.py
```

It prints `gate on http://127.0.0.1:11435 -> http://127.0.0.1:11434 (needs the X-Ollama-Token header)`.
Leave the window open.

## 3. Start the tunnel

In a second PowerShell window:

```powershell
winget install Cloudflare.cloudflared
cloudflared tunnel --url http://127.0.0.1:11435
```

It prints a `https://<random-words>.trycloudflare.com` address. A quick tunnel needs no Cloudflare account, but
its address changes every time it starts, and Cloudflare offers it for testing, with no uptime guarantee. Start it
on the morning of the demo and keep the laptop plugged in with sleep off.

Check it from any machine (expect 401 without the token, 200 with it):

```powershell
curl.exe -s -o NUL -w "%{http_code}`n" https://<random-words>.trycloudflare.com/api/tags
curl.exe -s -o NUL -w "%{http_code}`n" -H "X-Ollama-Token: <token>" https://<random-words>.trycloudflare.com/api/tags
```

## 4. Set the Render values

In the Render dashboard, API service, Environment:

| Key | Value |
|---|---|
| `OLLAMA_BASE_URL` | `https://<random-words>.trycloudflare.com/v1` |
| `OLLAMA_MODEL` | `gemma3:4b` (the model you pulled) |
| `OLLAMA_TUNNEL_TOKEN` | the token from step 2 |
| `OLLAMA_DISABLED` | blank |

Save; Render restarts the service. `/health` then reports Ollama as reachable. The address changes each time
cloudflared starts, so update `OLLAMA_BASE_URL` after every restart of the tunnel.

On Render the API uses Ollama only when the URL is https and the token is set; a localhost URL is skipped there.
The token is sent only to Ollama, never to the other providers.

## Measured on the demo laptop (2026-12-16)

AMD Ryzen 9 5900HX, Radeon RX 6800M, 16 GB RAM, Ollama 0.40.22. Five Bangla app questions from
`eval/sathi_cases.csv`, the `sathi_bn` prompt and keyword-matched guide entries, sent through the gate (a call
without the token got 401). The backend test suite was running at the same time, so the times are a little pessimistic.

| Model | Size | Median | Max | Good Bangla |
|---|---|---|---|---|
| `gemma3:4b` | 3.4 GB | 3.0 s | 3.6 s | 3 of 5 |
| `qwen2.5:3b` | 1.9 GB | 3.7 s | 9.2 s | 1 of 5 |

gemma3:4b writes fluent Bangla close to the guide ("একজন নিবন্ধিত ফার্মাসিস্ট বা ডাক্তার সবকিছু দেখবেন।"). Its
two misses were an empty reply and a repetition loop that Ollama stopped with an error; both count as failures,
so the chain moves to the next provider. qwen2.5:3b doubles letters ("ফোনন", "চাপপুন") and mixes in other scripts, so
the Bangla check rejects most of its answers. Use gemma3:4b.

## End-to-end test through a quick tunnel (2026-12-17)

cloudflared 2026.12.0, the gate on 11435 with a throwaway token, gemma3:4b. What worked:

- The gate on the laptop: a request without the token got 401.
- cloudflared created the quick tunnel and registered a connection (Mumbai edge, QUIC); its pre-checks passed.

What did not: for more than 5 minutes after the tunnel registered, the public address answered nothing useful. The
laptop's DNS could not resolve the new `*.trycloudflare.com` name, Cloudflare's public DNS (1.1.1.1) returned
NXDOMAIN for it, and requests sent to the Cloudflare edge with that name got HTTP 530 (Cloudflare could not reach
the tunnel). Four tries, each with a new tunnel, gave the same result. So the 5 Bangla questions were not answered
through the public URL, and the tunnel's 401 could not be seen from outside. This is Cloudflare's side
(quick tunnels have no uptime guarantee); the gate and the chain behave the same with any https URL.

If quick tunnels stay unreachable, use a named tunnel on a free Cloudflare account (stable address, set up the day
before), or leave `OLLAMA_BASE_URL` blank: the chain then goes NVIDIA, nararouter (general questions only),
openrouter-zdr, the fixed answer.

## Congress Day checklist

The day before:

1. Laptop on mains power; sleep and hibernate off (Settings, Power: Never); Windows Update paused for the day.
2. `ollama pull gemma3:4b` done; `ollama list` shows it.
3. Do a full dry run of steps 2 to 4 above, including the two `curl.exe` checks (401, then 200), and confirm it
   answers within a few minutes. If not, prepare the fallback (named tunnel, or leave Ollama off).

On the morning:

1. Start Ollama (tray icon), then the gate (step 2) with a NEW token, then cloudflared (step 3).
2. Wait for the address to answer: `curl.exe` without the token must give 401 (530 or a DNS error means not yet).
3. Check with the token: 200.
4. Render, API service, Environment: `OLLAMA_BASE_URL` = the new address + `/v1`, `OLLAMA_TUNNEL_TOKEN` = the new
   token, `OLLAMA_MODEL=gemma3:4b`, `OLLAMA_DISABLED` blank. Save (Render restarts).
5. `/health` shows Ollama reachable; ask Sathi one general question in Bangla.
6. Keep both windows open. If cloudflared restarts, its address changes: repeat steps 2 to 4.

If anything fails, do nothing else: the API skips Ollama by itself and the other providers answer.

## After the demo

Stop cloudflared and the gate (Ctrl+C in each window), then clear `OLLAMA_BASE_URL` and `OLLAMA_TUNNEL_TOKEN`
on Render, or set `OLLAMA_DISABLED=1`.
