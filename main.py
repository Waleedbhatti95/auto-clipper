"""Auto Clipper - command line.

Examples:
    python main.py input/gameplay.mp4
    python main.py "https://www.youtube.com/watch?v=..." -n 5 -l 45 --layout split --style karaoke

For the web app run:  python server.py
"""
import argparse
import os
import sys
import time

from src import captions
from src.pipeline import JobStore, sanitize_options

ROOT = os.path.dirname(os.path.abspath(__file__))


def main() -> None:
    ap = argparse.ArgumentParser(description="Clip viral moments from a video file or link.")
    ap.add_argument("source", help="Video file path or link (YouTube, Twitch, Kick, TikTok…)")
    ap.add_argument("-n", "--num-clips", type=int, default=3)
    ap.add_argument("-l", "--length", type=float, default=30, help="Target clip length in seconds")
    ap.add_argument("--layout", choices=["original", "crop", "blur", "split"], default="crop")
    ap.add_argument("--cam", default="0.02,0.04,0.26,0.30",
                    help="Facecam box for split layout as x,y,w,h fractions of the frame")
    ap.add_argument("--style", choices=list(captions.STYLES) + ["none"], default="bold")
    ap.add_argument("--language", default="", help="Language code (en, ur, hi…); empty = auto")
    ap.add_argument("--model", default="small", help="Whisper model: tiny, base, small, medium, large-v3")
    args = ap.parse_args()

    x, y, w, h = (float(v) for v in args.cam.split(","))
    opts = sanitize_options({
        "num_clips": args.num_clips, "clip_length": args.length, "layout": args.layout,
        "cam_box": {"x": x, "y": y, "w": w, "h": h}, "language": args.language, "model": args.model,
        "captions": {"enabled": args.style != "none", "style": args.style if args.style != "none" else "bold"},
    })

    store = JobStore(os.path.join(ROOT, "output"), os.path.join(ROOT, "models"))
    if os.path.isfile(args.source):
        job_id = store.create(os.path.splitext(os.path.basename(args.source))[0], "file")
        store.submit_file(job_id, os.path.abspath(args.source))
    else:
        job_id = store.create("link", "url", args.source)
        store.submit_url(job_id, args.source)

    def wait() -> dict:
        last = ""
        while True:
            job = store.get(job_id)
            line = f"[{job['progress'] * 100:5.1f}%] {job['message']}"
            if line != last:
                print(line, flush=True)
                last = line
            if store.tasks.unfinished_tasks == 0:
                return store.get(job_id)
            time.sleep(0.5)

    job = wait()
    if job["status"] != "ready":
        sys.exit(f"Failed to load video: {job.get('error')}")
    store.submit_generate(job_id, opts)
    job = wait()
    if job["status"] != "done":
        sys.exit(f"Failed: {job.get('error')}")
    print(f"\nDone - {len(job['clips'])} clip(s) in {os.path.join(store.dir(job_id), 'clips')}")
    for c in job["clips"]:
        print(f"  #{c['rank']}  score {c['score']:>2}  {c['start']:.1f}s-{c['end']:.1f}s  "
              f"{', '.join(c['reasons'])}  | {c['title']}")


if __name__ == "__main__":
    main()
