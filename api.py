"""FastAPI backend for the MANIM prompt-to-video engine.

Endpoints:
    POST /api/generate         → starts an async render job, returns {job_id}
    GET  /api/jobs/{job_id}    → returns current status + timeline of events
    GET  /api/jobs/{job_id}/code → returns the generated Python source
    GET  /api/video/{job_id}   → streams the rendered .mp4
    GET  /api/jobs              → lists all jobs (most recent first)
    GET  /                      → serves the static UI
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from engine import CodeGenerator, Renderer
from engine.pipeline import Pipeline

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")
log = logging.getLogger("manim_engine.api")

ROOT = Path(__file__).parent
OUTPUT_DIR = ROOT / "outputs"
STATIC_DIR = ROOT / "static"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Job state
# ---------------------------------------------------------------------------

@dataclass
class JobEvent:
    ts: float
    stage: str
    data: dict


@dataclass
class Job:
    job_id: str
    prompt: str
    status: str = "queued"  # queued | generating | rendering | repairing | done | failed
    created_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    events: list[JobEvent] = field(default_factory=list)
    video_path: Optional[str] = None
    code: Optional[str] = None
    error: Optional[str] = None
    attempts: int = 0
    quality: str = "medium_quality"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["events"] = [asdict(e) for e in self.events]
        return d


class JobStore:
    """In-memory job registry. Persistent enough for a dev / demo deployment."""

    def __init__(self):
        self._jobs: dict[str, Job] = {}
        self._lock = asyncio.Lock()

    async def create(self, prompt: str, quality: str) -> Job:
        job = Job(job_id=uuid.uuid4().hex[:12], prompt=prompt, quality=quality)
        async with self._lock:
            self._jobs[job.job_id] = job
        return job

    def get(self, job_id: str) -> Optional[Job]:
        return self._jobs.get(job_id)

    def all(self) -> list[Job]:
        return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)


# ---------------------------------------------------------------------------
# App wiring
# ---------------------------------------------------------------------------

app = FastAPI(title="MANIM Prompt-to-Video Engine", version="0.1.0")
store = JobStore()
executor = ThreadPoolExecutor(max_workers=int(os.environ.get("MANIM_WORKERS", "2")))

DEFAULT_MODEL = os.environ.get("MANIM_MODEL", "claude-sonnet-4-6")
RENDER_TIMEOUT = int(os.environ.get("MANIM_TIMEOUT", "240"))
MAX_RETRIES = int(os.environ.get("MANIM_MAX_RETRIES", "2"))


class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=4, max_length=2000)
    quality: str = Field(default="medium_quality", pattern="^(low_quality|medium_quality|high_quality|production_quality)$")


@app.post("/api/generate")
async def api_generate(req: GenerateRequest):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(status_code=500, detail="ANTHROPIC_API_KEY not configured on server")

    job = await store.create(req.prompt, req.quality)
    asyncio.create_task(_run_job(job))
    return {"job_id": job.job_id, "status": job.status}


@app.get("/api/jobs/{job_id}")
async def api_job_status(job_id: str):
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    return job.to_dict()


@app.get("/api/jobs/{job_id}/code")
async def api_job_code(job_id: str):
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    if not job.code:
        raise HTTPException(status_code=404, detail="code not yet generated")
    return JSONResponse({"job_id": job_id, "code": job.code})


@app.get("/api/video/{job_id}")
async def api_video(job_id: str):
    job = store.get(job_id)
    if not job or not job.video_path:
        raise HTTPException(status_code=404, detail="video not found")
    path = Path(job.video_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="video file missing on disk")
    return FileResponse(path, media_type="video/mp4", filename=f"{job_id}.mp4")


@app.get("/api/jobs")
async def api_jobs():
    return {"jobs": [
        {
            "job_id": j.job_id, "prompt": j.prompt, "status": j.status,
            "created_at": j.created_at, "finished_at": j.finished_at,
            "attempts": j.attempts, "error": j.error,
            "has_video": j.video_path is not None,
        }
        for j in store.all()
    ]}


@app.get("/api/health")
async def api_health():
    return {
        "ok": True,
        "anthropic_configured": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "model": DEFAULT_MODEL,
        "active_jobs": sum(1 for j in store.all() if j.status not in {"done", "failed"}),
    }


# Static UI — served at /
if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


# ---------------------------------------------------------------------------
# Job runner
# ---------------------------------------------------------------------------

async def _run_job(job: Job):
    job.status = "generating"
    job.events.append(JobEvent(time.time(), "queued", {}))
    loop = asyncio.get_running_loop()

    def progress_sync(stage: str, data: dict):
        job.events.append(JobEvent(time.time(), stage, data))
        if stage in {"generating", "rendering", "repairing", "done"}:
            job.status = stage if stage != "done" else "done"

    def run_blocking():
        generator = CodeGenerator(model=DEFAULT_MODEL)
        renderer = Renderer(output_dir=OUTPUT_DIR, quality=job.quality, timeout_seconds=RENDER_TIMEOUT)
        pipeline = Pipeline(generator=generator, renderer=renderer, max_retries=MAX_RETRIES)
        return pipeline.run(job.prompt, job_id=job.job_id, on_progress=progress_sync)

    try:
        result = await loop.run_in_executor(executor, run_blocking)
    except Exception as e:
        log.exception("job %s crashed", job.job_id)
        job.status = "failed"
        job.error = f"internal error: {e}"
        job.finished_at = time.time()
        job.events.append(JobEvent(time.time(), "failed", {"error": str(e)}))
        return

    job.attempts = result.attempts
    job.code = result.code
    job.finished_at = time.time()

    if result.ok:
        job.status = "done"
        job.video_path = str(result.video_path)
    else:
        job.status = "failed"
        job.error = result.error
