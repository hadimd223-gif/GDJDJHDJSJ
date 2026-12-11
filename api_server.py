"""HTTP API wrapper for the existing BR bot runner.

Importing this module does not import main.py or start the bot engine.
The engine starts only after an authenticated POST /api/run request.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
import uuid
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

# Set writable paths before runner/main are imported by the worker thread.
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("GLORY_DATA_DIR", str(BASE_DIR / "data"))).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
os.environ["GLORY_DATA_DIR"] = str(DATA_DIR)
os.environ.setdefault("PYTHONUNBUFFERED", "1")

# runner.py is intentionally safe to import: it does not import main.py until
# runner.start() creates the worker thread in response to POST /api/run.
import runner

runner._data_dir = str(DATA_DIR)

app = FastAPI(
    title="BR Bot API",
    version="1.0.0",
    description="Request-driven API wrapper for the existing bot runner.",
)

_origins = [x.strip() for x in os.getenv("CORS_ORIGINS", "*").split(",") if x.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins or ["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)


class AccountInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uid: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)
    region: Literal["BD", "IND"] = "BD"


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guild_id: str = Field(min_length=1, max_length=32, pattern=r"^[0-9]+$")
    bot_count: Literal[4, 8, 12] = 4
    region: Literal["BD", "IND"] = "BD"
    accounts: list[AccountInput] = Field(default_factory=list, max_length=12)
    name: str = Field(default="MHX", min_length=1, max_length=7)
    bio: str = Field(default="[b][c][00ffff]MY WEB MHX TOOLS", max_length=120)
    session_min: int = Field(default=35, ge=1, le=1440)


_jobs: dict[str, dict] = {}
_jobs_lock = threading.RLock()
_start_lock = threading.Lock()
_active_job_id: str | None = None
_MAX_JOBS = 100


def require_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    """Require a server-side secret for all bot-control endpoints."""
    expected = os.getenv("API_ACCESS_KEY", "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="API is not enabled yet. Set API_ACCESS_KEY in Railway Variables.",
        )
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")


def _runner_status() -> dict:
    try:
        return json.loads(runner.status())
    except Exception:
        return {"state": "UNKNOWN"}


def _runner_logs(since: int) -> dict:
    try:
        return json.loads(runner.get_logs(since))
    except Exception:
        return {"last": since, "lines": [], "state": "UNKNOWN"}


@app.get("/", tags=["health"])
@app.get("/health", tags=["health"])
def health() -> dict:
    """Public health check; does not import or start the bot engine."""
    return {"ok": True, "service": "br-bot-api", "engine_autostart": False}


@app.post("/api/run", status_code=202, dependencies=[Depends(require_api_key)])
def run_job(payload: RunRequest) -> dict:
    """Start one bot session. Only one engine session is allowed per process."""
    global _active_job_id

    if payload.accounts and len(payload.accounts) < payload.bot_count:
        raise HTTPException(
            status_code=422,
            detail=(
                "Provide no accounts (to generate guest accounts), or at least "
                "bot_count complete accounts. Partial account lists are not used."
            ),
        )

    with _start_lock:
        current = _runner_status()
        if current.get("state") in ("RUNNING", "STOPPING"):
            raise HTTPException(
                status_code=409,
                detail="A bot session is already active. Stop it before starting another.",
            )

        # Capture the log sequence before this job so old logs are not returned.
        start_seq = int(_runner_logs(0).get("last", 0))
        job_id = uuid.uuid4().hex

        account_data = [a.model_dump() for a in payload.accounts]
        config_data = {
            "name": payload.name,
            "bio": payload.bio,
            "region": payload.region,
            "session_min": payload.session_min,
        }

        try:
            runner.configure(
                json.dumps(account_data),
                payload.bot_count,
                json.dumps(config_data),
            )
            runner.start(payload.guild_id)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not start job: {type(exc).__name__}") from exc

        # runner.start() changes its state synchronously before its worker thread runs.
        current = _runner_status()
        if current.get("state") not in ("RUNNING", "STOPPING"):
            raise HTTPException(status_code=500, detail="Runner did not enter the running state.")

        job = {
            "job_id": job_id,
            "state": "queued",
            "guild_id": payload.guild_id,
            "bot_count": payload.bot_count,
            "region": payload.region,
            "created_at": time.time(),
            "start_seq": start_seq,
        }
        with _jobs_lock:
            _jobs[job_id] = job
            _active_job_id = job_id
            while len(_jobs) > _MAX_JOBS:
                oldest = next(iter(_jobs))
                if oldest == _active_job_id:
                    break
                _jobs.pop(oldest, None)

    return {
        "ok": True,
        "job_id": job_id,
        "status": "accepted",
        "status_url": f"/api/status/{job_id}",
        "message": "Bot session accepted and starting in the background.",
    }


@app.get("/api/status/{job_id}", dependencies=[Depends(require_api_key)])
def job_status(
    job_id: str,
    since: int = Query(default=0, ge=0),
) -> dict:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job ID not found (or server restarted).")
        snapshot = dict(job)

    live = _runner_status()
    # Read from this job's start marker to detect errors even if the caller asks
    # for only a later log page.
    all_job_logs = _runner_logs(snapshot["start_seq"])
    lines = [x for x in all_job_logs.get("lines", []) if int(x.get("i", 0)) > since]
    engine_state = live.get("state", "UNKNOWN")

    if engine_state == "RUNNING":
        state = "running"
    elif engine_state == "STOPPING":
        state = "stopping"
    elif engine_state == "WAIT_GUILD":
        has_error = any("[ERROR]" in str(x.get("m", "")) for x in all_job_logs.get("lines", []))
        state = "failed" if has_error else "completed"
    else:
        state = "starting" if time.time() - snapshot["created_at"] < 10 else "unknown"

    with _jobs_lock:
        if job_id in _jobs:
            _jobs[job_id]["state"] = state

    return {
        "ok": True,
        "job_id": job_id,
        "status": state,
        "engine_state": engine_state,
        "guild_id": snapshot["guild_id"],
        "bot_count": snapshot["bot_count"],
        "region": snapshot["region"],
        "stats": all_job_logs.get("stats", {}),
        "logs": lines,
        "next_cursor": all_job_logs.get("last", since),
    }


@app.post("/api/stop/{job_id}", dependencies=[Depends(require_api_key)])
def stop_job(job_id: str) -> dict:
    global _active_job_id
    with _jobs_lock:
        if job_id not in _jobs:
            raise HTTPException(status_code=404, detail="Job ID not found.")
    current = _runner_status()
    if current.get("state") not in ("RUNNING", "STOPPING"):
        return {"ok": True, "job_id": job_id, "status": "already_stopped"}
    runner.stop()
    with _jobs_lock:
        _jobs[job_id]["state"] = "stopping"
    return {"ok": True, "job_id": job_id, "status": "stopping"}
