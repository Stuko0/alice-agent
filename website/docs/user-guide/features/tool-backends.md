---
title: "Tool Backends"
description: "Configure the search, image, speech, and browser providers behind Alice' tools using your own API keys."
sidebar_label: "Tool Backends"
sidebar_position: 2
---

# Tool Backends

Alice' tools are thin front ends over pluggable backends. Web search, page
extraction, image generation, text-to-speech, speech-to-text, and cloud
browsers each work with several providers, and you can pick a different
provider per capability. Every backend uses a standard account and API key
from that provider — there is no bundled subscription service.

Use `alice native` for an interactive picker (it writes the matching
`config.yaml` keys for you), or configure the keys and `config.yaml` blocks
below directly.

## Web search and extraction

`web_search` and `web_extract` support eight backends:

| Backend | Env var | Search | Extract | Crawl |
|---------|---------|--------|---------|-------|
| **Firecrawl** (default) | `FIRECRAWL_API_KEY` | ✔ | ✔ | ✔ |
| **Tavily** | `TAVILY_API_KEY` | ✔ | ✔ | ✔ |
| **Exa** | `EXA_API_KEY` | ✔ | ✔ | — |
| **Parallel** | `PARALLEL_API_KEY` | ✔ | ✔ | — |
| **SearXNG** | `SEARXNG_URL` | ✔ | — | — |
| **Brave** (free tier) | `BRAVE_SEARCH_API_KEY` | ✔ | — | — |
| **DuckDuckGo** (`ddgs`) | _(none)_ | ✔ | — | — |
| **xAI** | `XAI_API_KEY` | ✔ | — | — |

Set the shared backend, or split search and extraction across two
providers:

```yaml
web:
  backend: firecrawl        # firecrawl | tavily | exa | parallel | searxng | brave-free | ddgs | xai
  search_backend: searxng   # optional per-capability override
  extract_backend: firecrawl
```

If `web.backend` is unset, Alice auto-detects the backend from whichever
API key is available. Self-hosted Firecrawl is supported via
`FIRECRAWL_API_URL`. See [Web Search](web-search.md) for the full
per-capability behavior and [Browser Automation](browser.md) for page
interaction.

## Image generation

Image generation supports six backends:

| Backend | Env var | Notes |
|---------|---------|-------|
| **FAL.ai** (default) | `FAL_KEY` | FLUX, GPT Image, Nano Banana, Ideogram, Recraft, Qwen, Z-Image |
| **OpenAI** | `OPENAI_API_KEY` | GPT Image models |
| **OpenRouter** | `OPENROUTER_API_KEY` | Image-capable models available on your OpenRouter account |
| **xAI** | `XAI_API_KEY` or xAI OAuth | Grok image models |
| **Krea** | `KREA_API_KEY` | Krea-hosted models |

Pick a backend and default model with `alice native` → **Image Generation**,
or in `config.yaml`:

```yaml
image_gen:
  provider: fal
  model: fal-ai/flux-2/klein/9b
```

The model picker lists the models the selected backend supports. See
[Image Generation](image-generation.md) for model IDs and editing support.

## Text-to-speech and speech-to-text

TTS providers include Edge TTS (free, no key), ElevenLabs
(`ELEVENLABS_API_KEY`), OpenAI TTS (`OPENAI_API_KEY` or the dedicated
`VOICE_TOOLS_OPENAI_KEY`), MiniMax (`MINIMAX_API_KEY`), Mistral, Google
Gemini, xAI, NeuTTS, KittenTTS, and Piper. You can also declare a custom
command provider that wraps any local TTS CLI.

```yaml
tts:
  provider: elevenlabs
```

Speech-to-text supports local faster-whisper (free, on-device), a local
command wrapper, Groq, OpenAI Whisper, Mistral, and xAI. See
[Voice & TTS](tts.md) and [Voice Mode](voice-mode.md) for the provider
tables and voice selection.

## Browser automation

Browser automation works locally or through a cloud provider:

| Backend | Configuration | Notes |
|---------|---------------|-------|
| **Local Chromium** | default | Installed Playwright/Chromium; no account needed |
| **Local CDP** | `/browser connect` | Attach to a running Chrome, Brave, Chromium, or Edge |
| **Camofox** | Camofox REST endpoint | Stealth-oriented local browser server |
| **Browserbase** | `BROWSERBASE_API_KEY` + `BROWSERBASE_PROJECT_ID` | Managed cloud browsers, proxies, CAPTCHA handling |
| **Browser Use** | `BROWSER_USE_API_KEY` | Alternative managed cloud browser provider |
| **Firecrawl browser** | `FIRECRAWL_API_KEY` | Firecrawl-hosted browser sessions |

```yaml
browser:
  cloud_provider: browserbase   # browserbase | browser-use | firecrawl
```

Leave `cloud_provider` unset to use the local browser. See
[Browser Automation](browser.md) for CDP setup, dialog policy, and
troubleshooting.

## Configuring providers

The interactive route is `alice native`:

```bash
alice native
```

It lists each tool category, the providers it found credentials for, and
lets you switch backends one at a time. Picking a provider writes the
corresponding `config.yaml` block; keys live in `~/.alice/.env`.

You can also set keys directly:

```bash
# ~/.alice/.env
FIRECRAWL_API_KEY=fc-...
FAL_KEY=...
ELEVENLABS_API_KEY=...
BROWSERBASE_API_KEY=...
BROWSERBASE_PROJECT_ID=...
```

Then confirm what Alice resolved:

```bash
alice status
```

The tool status section shows which backend each capability is using. If
a tool says it has no backend, the key is missing or the configured
provider is not installed/enabled.
