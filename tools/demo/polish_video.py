"""Polish the raw Claw recording: collapse dead air, then encode an MP4.

Reads the WebM in tmp/video_raw/, samples it at 5 fps, finds stretches where
nothing on screen changes for longer than CAP seconds (model waiting, pauses),
collapses each stretch to a single frame held for at most CAP seconds, and
re-encodes at 25 fps. Existing frames in tmp/video_frames/ are reused.

Usage: python3 tools/demo/polish_video.py [--keep-frames]
"""

import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "tmp" / "video_raw"
FRAMES = ROOT / "tmp" / "video_frames"
OUT = ROOT / "tmp" / "claw_demo.mp4"

EXTRACT_FPS = 5
CAP = 4.0  # seconds of stillness to keep as a beat between actions
DIFF_W, DIFF_H = 360, 225
STRONG = 24  # grayscale delta that counts as a real pixel change
MIN_PIX = 40  # strongly changed pixels needed to call a frame "new"


def analyze(files: list[Path]) -> tuple[list[bool], list[tuple[int, int]]]:
    small = [Image.open(f).convert("L").resize((DIFF_W, DIFF_H)) for f in files]
    n = len(small)

    runs: list[tuple[int, int]] = []
    start = 0
    for i in range(1, n):
        hist = ImageChops.difference(small[i], small[start]).histogram()
        if sum(hist[STRONG + 1 :]) >= MIN_PIX:
            runs.append((start, i - 1))
            start = i
    runs.append((start, n - 1))

    keep = [True] * n
    for s, e in runs:
        if s == 0:
            continue
        # a static stretch (model waiting) collapses to a single held frame;
        # its duration is capped by CAP when the timeline is built
        if (e - s + 1) / EXTRACT_FPS > CAP:
            for i in range(s, e):
                keep[i] = False
    return keep, runs


def main() -> int:
    webm = next(iter(sorted(RAW.glob("*.webm"))), None)
    if webm is None:
        print("no raw video in", RAW, file=sys.stderr)
        return 1

    existing = sorted(FRAMES.glob("f*.jpg")) if FRAMES.exists() else []
    if len(existing) >= 5:
        print(f"reusing {len(existing)} extracted frames", flush=True)
    else:
        if FRAMES.exists():
            shutil.rmtree(FRAMES)
        FRAMES.mkdir(parents=True)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(webm),
             "-vf", f"fps={EXTRACT_FPS}", "-q:v", "3", str(FRAMES / "f%06d.jpg")],
            check=True,
        )
    files = sorted(FRAMES.glob("f*.jpg"))
    if len(files) < 5:
        print("not enough frames:", len(files), file=sys.stderr)
        return 1

    keep, runs = analyze(files)
    kept = [i for i, k in enumerate(keep) if k]
    dropped = len(files) - len(kept)
    long_runs = sum(1 for s, e in runs if s and (e - s + 1) / EXTRACT_FPS > CAP)
    print(f"frames: {len(files)}  kept: {len(kept)}  dropped: {dropped}  "
          f"static beats: {long_runs}", flush=True)

    # concat list: a held frame lasts until the next kept frame, but never longer
    # than CAP — that is what actually removes the dead air from the timeline.
    lines = []
    total = 0.0
    for pos, idx in enumerate(kept):
        nxt = kept[pos + 1] if pos + 1 < len(kept) else idx + 1
        dur = min((nxt - idx) / EXTRACT_FPS, CAP)
        total += dur
        lines.append(f"file '{files[idx].resolve()}'")
        lines.append(f"duration {dur:.3f}")
    lines.append(f"file '{files[kept[-1]].resolve()}'")
    list_file = FRAMES / "list.txt"
    list_file.write_text("\n".join(lines) + "\n")
    print(f"timeline: {len(files)/EXTRACT_FPS:.0f}s -> {total:.0f}s", flush=True)

    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", str(list_file), "-vf", "fps=25,format=yuv420p",
         "-c:v", "libx264", "-preset", "faster", "-crf", "21",
         "-movflags", "+faststart", str(OUT)],
        check=True,
    )

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(OUT)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    print(f"raw {len(files)/EXTRACT_FPS:.0f}s -> {float(probe):.0f}s  written {OUT}")
    if "--keep-frames" not in sys.argv:
        shutil.rmtree(FRAMES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
