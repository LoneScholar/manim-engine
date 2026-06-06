# MANIM Engine — Prompt-Based Mathematical Animation

Prompt-to-video engine for engineering education. Type a natural-language description of a concept (Taylor series, RC filter step response, block on an incline, convolution of pulses, …) and get back a rendered MANIM animation.

Built for the SURGE program.

## Architecture

```
prompt ──▶ CodeGenerator ──▶ validator ──▶ Renderer ──▶ .mp4
                  │                            │
                  └────── repair loop on error ┘
```

- **`engine/code_generator.py`** — Claude API client (Sonnet 4.6) with prompt caching on the large system prompt.
- **`engine/prompts/system.md`** — system prompt covering MANIM conventions + 4 worked examples (math, signals, mechanics, circuits).
- **`engine/validator.py`** — static AST/regex checks (blocks `ImageMobject`, network calls, banned imports, syntax errors).
- **`engine/renderer.py`** — runs `manim render` as a subprocess in a tempdir, extracts the produced `.mp4`.
- **`engine/pipeline.py`** — orchestrates generate → validate → render with automatic repair retries.
- **`api.py`** — FastAPI backend with an async job queue.
- **`static/`** — single-page UI (vanilla HTML/CSS/JS).
- **`generate.py`** — CLI entry point.

## Setup

```bash
cd manim-engine
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# manim needs LaTeX + cairo; on macOS:
brew install --cask mactex     # full LaTeX (or BasicTeX if disk space is tight)
brew install cairo pango ffmpeg

export ANTHROPIC_API_KEY=sk-ant-...
```

## CLI

```bash
# Render to outputs/<job_id>.mp4
python generate.py "Visualize the Taylor series of sin(x) around 0 up to the 5th-order term"

# Higher quality (1080p, 60fps)
python generate.py --quality high_quality "Convolution of two rectangular pulses"

# Generate code only, skip rendering
python generate.py --code-only "RC low-pass filter and its step response"
```

## Web UI

```bash
uvicorn api:app --reload --port 8000
# open http://localhost:8000
```

Endpoints for the UI / integration:

| Method | Path                          | Purpose                              |
|--------|-------------------------------|--------------------------------------|
| POST   | `/api/generate`               | start a job (`{prompt, quality}`)    |
| GET    | `/api/jobs/{job_id}`          | poll status + event timeline         |
| GET    | `/api/jobs/{job_id}/code`     | fetch generated Python source        |
| GET    | `/api/video/{job_id}`         | stream the rendered `.mp4`           |
| GET    | `/api/jobs`                   | list recent jobs                     |
| GET    | `/api/health`                 | health + model + active job count    |

## Configuration

| Env var               | Default              | Purpose                            |
|-----------------------|----------------------|------------------------------------|
| `ANTHROPIC_API_KEY`   | —                    | Required.                          |
| `MANIM_MODEL`         | `claude-sonnet-4-6`  | Anthropic model id.                |
| `MANIM_WORKERS`       | `2`                  | Concurrent render workers.         |
| `MANIM_TIMEOUT`       | `240`                | Per-render timeout (seconds).      |
| `MANIM_MAX_RETRIES`   | `2`                  | Repair retries on failure.         |

## What's next (team backlog)

- Topic-aware routing (detect topic from prompt → tailor few-shots in the system prompt)
- Multi-scene videos (intro / derivation / example / recap)
- Voice-over via TTS, time-aligned with animation beats
- Persistent job store (SQLite) so history survives restarts
- User accounts + sharable video URLs
