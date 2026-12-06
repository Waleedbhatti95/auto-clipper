"""Auto Clipper web app.

Run:  python server.py            (then open http://127.0.0.1:8000)
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import webbrowser

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from src import captions
from src.ingest import VIDEO_EXTS
from src.pipeline import DEFAULT_OPTIONS, MODELS, JobStore, sanitize_options

ROOT = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(ROOT, "output")
MODELS_DIR = os.path.join(ROOT, "models")
WEB_DIR = os.path.join(ROOT, "web")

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


if __name__ == "__main__":
    import uvicorn

    ap = argparse.ArgumentParser(description="Auto Clipper web app")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    if not args.no_browser:
        webbrowser.open(f"http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
