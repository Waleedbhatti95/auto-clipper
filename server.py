"""Auto Clipper web app.

Run:  python server.py            (then open http://127.0.0.1:8000)
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import socket
import sys
import webbrowser

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from src import captions, media
from src.ingest import VIDEO_EXTS
from src.pipeline import DEFAULT_OPTIONS, MODELS, JobStore, sanitize_options

FROZEN = getattr(sys, "frozen", False)  # running as Clipper.exe (PyInstaller)
ROOT = os.path.dirname(os.path.abspath(__file__))
RESOURCES = getattr(sys, "_MEIPASS", ROOT)


def _data_dir() -> str:
    """Where projects and models live: next to Clipper.exe if writable, else %LOCALAPPDATA%/Clipper."""
    if not FROZEN:
        return ROOT
    here = os.path.join(media.app_dir(), "data")
    try:
        os.makedirs(here, exist_ok=True)
        probe = os.path.join(here, ".write-test")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
        return here
    except OSError:
        return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Clipper")


DATA_DIR = _data_dir()
OUTPUT_DIR = os.path.join(DATA_DIR, "output")
MODELS_DIR = os.path.join(DATA_DIR, "models")
WEB_DIR = os.path.join(RESOURCES, "web")
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(MODELS_DIR, exist_ok=True)

app = FastAPI(title="Auto Clipper")
store = JobStore(OUTPUT_DIR, MODELS_DIR)

LANGUAGES = [
    ("", "Auto-detect"), ("en", "English"), ("ur", "Urdu"), ("hi", "Hindi"), ("ar", "Arabic"),
    ("es", "Spanish"), ("pt", "Portuguese"), ("fr", "French"), ("de", "German"), ("it", "Italian"),
    ("ru", "Russian"), ("tr", "Turkish"), ("id", "Indonesian"), ("ja", "Japanese"), ("ko", "Korean"),
    ("zh", "Chinese"), ("bn", "Bengali"), ("pa", "Punjabi"),
]


@app.get("/api/config")
def config():
    return {"styles": captions.style_catalog(), "defaults": DEFAULT_OPTIONS,
            "ffmpeg_ok": media.has_tools(), "ffmpeg_help": media.FFMPEG_HELP,
            "languages": [{"code": c, "name": n} for c, n in LANGUAGES], "models": list(MODELS)}


@app.get("/api/jobs")
def list_jobs():
    return store.list()


@app.post("/api/jobs")
async def create_job(url: str = Form(""), file: UploadFile | None = File(None)):
    url = url.strip()
    if file is not None and file.filename:
        name = os.path.basename(file.filename)
        ext = os.path.splitext(name)[1].lower()
        if ext not in VIDEO_EXTS:
            raise HTTPException(400, f"Unsupported file type '{ext}'. Use MP4, MKV, MOV, WEBM…")
        job_id = store.create(os.path.splitext(name)[0], "upload")
        dest = os.path.join(store.dir(job_id), "source" + ext)
        with open(dest, "wb") as out:
            shutil.copyfileobj(file.file, out, 4 * 1024 * 1024)
        store.submit_file(job_id, dest)
        return {"id": job_id}
    if url:
        if not re.match(r"^https?://", url, re.I):
            raise HTTPException(400, "Paste a full link starting with http:// or https://")
        job_id = store.create("Loading link…", "url", url)
        store.submit_url(job_id, url)
        return {"id": job_id}
    raise HTTPException(400, "Provide a video link or upload a file.")


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = store.get(job_id)
    if not job:
        raise HTTPException(404, "Project not found")
    job.pop("source_path", None)
    return job


@app.post("/api/jobs/{job_id}/generate")
def generate(job_id: str, options: dict = Body(...)):
    job = store.get(job_id)
    if not job:
        raise HTTPException(404, "Project not found")
    if job["status"] in ("loading", "queued", "processing"):
        raise HTTPException(409, "This project is busy - wait for it to finish.")
    if not job.get("info"):
        raise HTTPException(409, "The video has not loaded successfully.")
    store.submit_generate(job_id, sanitize_options(options))
    return {"ok": True}


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    if not store.delete(job_id):
        raise HTTPException(409, "Cannot delete a project that is running.")
    return {"ok": True}


@app.get("/download/{job_id}/{name}")
def download(job_id: str, name: str):
    if not re.fullmatch(r"clip_\d{2}\.mp4", name):
        raise HTTPException(404)
    job = store.get(job_id)
    path = os.path.join(store.dir(job_id), "clips", name)
    if not job or not os.path.isfile(path):
        raise HTTPException(404)
    safe = re.sub(r"[^\w\- ]+", "", job.get("title") or "clip").strip()[:50] or "clip"
    return FileResponse(path, media_type="video/mp4", filename=f"{safe} - {name}")


@app.exception_handler(Exception)
async def unhandled(_, exc: Exception):
    return JSONResponse({"detail": str(exc)}, status_code=500)


app.mount("/files", StaticFiles(directory=OUTPUT_DIR), name="files")
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


def _free_port(host: str, start: int) -> int:
    for port in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    raise SystemExit(f"No free port found between {start} and {start + 19}.")


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser(description="Auto Clipper web app")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    port = _free_port(args.host, args.port)
    url = f"http://{args.host}:{port}"

    print("=" * 60)
    print("  Clipper is running at", url)
    print("  Keep this window open while you use it. Close it to quit.")
    print("  Projects and models are stored in:", DATA_DIR)
    if not media.has_tools():
        print()
        print("  WARNING:", media.FFMPEG_HELP)
    print("=" * 60, flush=True)

    if not args.no_browser:
        webbrowser.open(url)
    uvicorn.run(app, host=args.host, port=port, log_level="warning", log_config=None)


if __name__ == "__main__":
    main()
