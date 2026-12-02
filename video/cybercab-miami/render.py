"""Cut the Cybercab Miami preview Short. Nothing is uploaded or published.

Picture is the official 1 Dec 2026 Cybercab Miami teaser, the Austin fleet
film, Giga Texas exteriors, and the official 16 Nov Miami geofence map.
No cabin point of view, no steering wheel, no people dominating a frame,
no music, no whistle, no swoosh, no sound effect, no audio from the clips.
The thumbnail is frame 0.

The voice is given the numbers as words. Captions stay numerals: 12/10, 250, 25,000.
"""
import json
import math
import os
import struct
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

HERE = Path(__file__).resolve().parent
CLIPS = Path("/tmp/cybercab-miami")
OUT = HERE / "render-out"
W, H, FPS = 1080, 1920, 30
FONT = str(HERE.parent / "fonts" / "Inter-Black.otf")
YELLOW = (255, 214, 0)
WHITE = (255, 255, 255)
CAPTION_Y = 1592
TEASER_SCALE = 1.15
TEASER_Y0 = 48

LINES = ("s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8", "s9", "s10", "s11", "s12")

# crop is x, y, w, h on the source. w/h is 9:16. avail is the clean window.
# stretch is how far that window may be slowed. Map shots are a push-in on the still.
SHOTS = [
    {"id": "hook", "line": "s1", "file": "miami-916.mp4", "ss": 0.35, "avail": 2.80,
     "stretch": 1.15, "hook": True, "zoom": (1.00, 1.045), "crop": (0, 0, 1080, 1920), "grade": "poster",
     "shows": "Gold Cybercab on the official Miami teaser. Hook, and frame 0 is the thumbnail."},
    {"id": "date", "line": "s2", "file": "miami-916.mp4", "ss": 4.10, "avail": 2.20,
     "stretch": 1.25, "hook": True, "zoom": (1.03, 1.07), "crop": (0, 0, 1080, 1920), "grade": "poster",
     "shows": "Same teaser while the date is said. Giant 12/10 stays up."},
    {"id": "city", "line": "s3", "file": "miami-916.mp4", "ss": 6.60, "avail": 2.00,
     "stretch": 1.40, "zoom": (1.02, 1.05), "crop": (0, 0, 1080, 1920), "grade": "poster",
     "shows": "Teaser poster as the city name lands. Official Cybercab Miami lettering stays in frame."},
    {"id": "post", "line": "s4", "file": "miami-916.mp4", "ss": 8.40, "avail": 2.10,
     "stretch": 1.25, "zoom": (1.00, 1.04), "crop": (0, 0, 1080, 1920), "grade": "poster",
     "shows": "The teaser the Robotaxi account posted."},
    {"id": "posta", "line": "s4", "file": "miami-916.mp4", "ss": 10.40, "avail": 1.80,
     "stretch": 1.30, "zoom": (1.03, 1.06), "crop": (0, 0, 1080, 1920), "grade": "poster",
     "shows": "Teaser again, palm shadows shifted, still the posted film."},
    {"id": "caption", "line": "s5", "file": "miami-916.mp4", "ss": 12.30, "avail": 2.00,
     "stretch": 1.30, "zoom": (1.02, 1.06), "crop": (0, 0, 1080, 1920), "grade": "poster",
     "shows": "Teaser under the line that the only caption was the date."},
    {"id": "captionb", "line": "s5", "file": "miami-916.mp4", "ss": 14.50, "avail": 1.80,
     "stretch": 1.30, "zoom": (1.04, 1.07), "crop": (0, 0, 1080, 1920), "grade": "poster",
     "shows": "Teaser holds through the end of the caption line."},
    {"id": "rows", "line": "s6", "file": "austin300-4k.mp4", "ss": 28.50, "avail": 2.10,
     "stretch": 1.35, "zoom": (1.00, 1.05), "crop": (1360, 0, 1216, 2160),
     "shows": "Rows of gold Cybercabs in Austin. Third city, after Austin."},
    {"id": "lot", "line": "s6", "file": "austin300-4k.mp4", "ss": 36.20, "avail": 2.20,
     "stretch": 1.30, "zoom": (1.00, 1.05), "crop": (1180, 0, 1216, 2160),
     "shows": "Overhead Austin lot of gold Cybercabs."},
    {"id": "line", "line": "s6", "file": "austin300-4k.mp4", "ss": 0.50, "avail": 1.70,
     "stretch": 1.30, "zoom": (1.02, 1.06), "crop": (1288, 0, 1216, 2160),
     "shows": "A gold Cybercab on the line at Giga Texas. First city outside Texas."},
    {"id": "door", "line": "s7", "file": "giga-4k.mp4", "ss": 0.22, "avail": 1.15,
     "stretch": 1.70, "zoom": (1.00, 1.04), "crop": (1020, 200, 860, 1528),
     "shows": "Butterfly door, Cybercab script, seat. The crop stays off the people beside the car. No steering wheel."},
    {"id": "side", "line": "s7", "file": "giga-4k.mp4", "ss": 16.95, "avail": 0.72,
     "stretch": 2.20, "zoom": (1.00, 1.03), "crop": (1680, 50, 1080, 1920),
     "shows": "Gold Cybercab driving past, the script on the door. No steering wheel in frame."},
    {"id": "nose", "line": "s7", "file": "austin300-4k.mp4", "ss": 25.40, "avail": 1.70,
     "stretch": 1.40, "zoom": (1.02, 1.07), "crop": (1280, 0, 1216, 2160),
     "shows": "One gold Cybercab from above. Two-seater, no wheel in frame."},
    {"id": "map1", "line": "s8", "file": "miami-map.jpg", "ss": 0.0, "avail": 2.40,
     "stretch": 1.20, "zoom": (1.00, 1.16), "fit": "map", "grade": "map",
     "shows": "Official Miami geofence map. Model Y robotaxis already run here."},
    {"id": "map2", "line": "s8", "file": "miami-map.jpg", "ss": 0.0, "avail": 2.40,
     "stretch": 1.20, "zoom": (1.16, 1.32), "fit": "map", "grade": "map",
     "shows": "Push-in on the official map, old geofence and new geofence."},
    {"id": "map3", "line": "s9", "file": "miami-map.jpg", "ss": 0.0, "avail": 2.40,
     "stretch": 1.20, "zoom": (1.32, 1.46), "fit": "map", "grade": "map",
     "shows": "The push continues as the line says the zone got bigger in November."},
    {"id": "map4", "line": "s9", "file": "miami-map.jpg", "ss": 0.0, "avail": 2.20,
     "stretch": 1.20, "zoom": (1.46, 1.58), "fit": "map", "grade": "map",
     "shows": "Tighter on the Miami zone. Blue new geofence outside the white line."},
    {"id": "body", "line": "s10", "file": "austin300-4k.mp4", "ss": 6.80, "avail": 1.80,
     "stretch": 1.35, "zoom": (1.00, 1.05), "crop": (860, 0, 1216, 2160),
     "shows": "Cybercab body on the line, under the firefighter-training line."},
    {"id": "ride", "line": "s10", "file": "austin300-4k.mp4", "ss": 34.10, "avail": 1.85,
     "stretch": 1.40, "zoom": (1.00, 1.05), "crop": (1000, 0, 1216, 2160),
     "shows": "Austin Cybercabs in the lot, one driving between the rows."},
    {"id": "yard", "line": "s10", "file": "austin300-4k.mp4", "ss": 2.40, "avail": 1.20,
     "stretch": 1.70, "zoom": (1.02, 1.06), "crop": (1200, 0, 1216, 2160),
     "shows": "A gold Cybercab still on the line."},
    {"id": "count", "line": "s11", "file": "austin300-4k.mp4", "ss": 39.05, "avail": 2.15,
     "stretch": 1.35, "zoom": (1.00, 1.05), "crop": (1560, 0, 1216, 2160),
     "shows": "Overhead Austin rows under 250."},
    {"id": "count2", "line": "s11", "file": "austin300-4k.mp4", "ss": 41.10, "avail": 1.90,
     "stretch": 1.40, "zoom": (1.00, 1.05), "crop": (860, 0, 1216, 2160),
     "shows": "Another overhead of the Austin Cybercab rows."},
    {"id": "count3", "line": "s11", "file": "austin300-4k.mp4", "ss": 29.60, "avail": 2.05,
     "stretch": 1.35, "zoom": (1.02, 1.06), "crop": (1900, 0, 1216, 2160),
     "shows": "Tighter Austin row under 25,000 rides a week."},
    {"id": "ask", "line": "s12", "file": "miami-916.mp4", "ss": 17.80, "avail": 1.80,
     "stretch": 1.30, "zoom": (1.00, 1.04), "crop": (0, 0, 1080, 1920), "grade": "poster",
     "shows": "Back to the teaser for the question."},
    {"id": "loop", "line": "s12", "file": "miami-916.mp4", "ss": 0.20, "avail": 2.40,
     "stretch": 1.20, "zoom": (1.00, 1.035), "crop": (0, 0, 1080, 1920), "grade": "poster",
     "shows": "The teaser's Cybercab Miami frame, so the cut loops into the hook."},
]

SOURCES = {
    "miami-916.mp4": {
        "post": "https://x.com/robotaxi/status/2127949844925026805",
        "file": "https://video.twimg.com/amplify_video/2127949706018136064/vid/avc1/1080x1350/Gm4o3q6MRTz5o_ph.mp4",
        "what": "Robotaxi, 1 Dec 2026 9:15 pm ET, Cybercab Miami teaser, 20 s, 1080x1350, fitted to 9:16",
    },
    "austin300-4k.mp4": {
        "post": "https://x.com/robotaxi/status/2108981691436224816",
        "file": "https://video.twimg.com/amplify_video/2108981082184196096/vid/avc1/3840x2160/JMXBg-QsjE5QIYbt.mp4",
        "what": "Robotaxi, 10 Oct 2026, 300+ Cybercabs serving Austin, 45 s, 4K",
    },
    "giga-4k.mp4": {
        "post": "https://x.com/robotaxi/status/2075766457242415386",
        "file": "https://video.twimg.com/amplify_video/2075766313142845440/vid/avc1/3840x2026/o3gSBKFtdG087qgx.mp4",
        "what": "Robotaxi, 11 Jul 2026, Cool news from Giga Texas, 47 s, 4K",
    },
    "miami-map.jpg": {
        "post": "https://x.com/robotaxi/status/2122234442328740005",
        "file": "https://pbs.twimg.com/media/HXOw6foaIAAQGwx.jpg?name=orig",
        "what": "Robotaxi, 16 Nov 2026, official Miami geofence map",
    },
}


def run(cmd):
    subprocess.run(cmd, check=True)


def dur(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def font(size):
    return ImageFont.truetype(FONT, size)


def words_of(sentence):
    chars, starts, ends = sentence["chars"], sentence["starts"], sentence["ends"]
    text = "".join(chars)
    words = []
    i = 0
    while i < len(chars):
        while i < len(chars) and chars[i].isspace():
            i += 1
        if i >= len(chars):
            break
        j = i
        while j < len(chars) and not chars[j].isspace():
            j += 1
        words.append((text[i:j], starts[i], ends[j - 1]))
        i = j
    return words


# Longer phrases first.
NUMERALS = (
    (["december", "tenth"], "12/10"),
    (["two", "hundred", "and", "fifty"], "250"),
    (["two", "hundred", "fifty"], "250"),
    (["twenty", "five", "thousand"], "25,000"),
)


def _pieces(token):
    core = token.strip(".,;:!?")
    return [p.lower() for p in core.replace("-", " ").split() if p]


def collapse_numbers(words):
    """Swap a spoken quantity for the numeral caption, keeping the spoken timing."""
    out = []
    i = 0
    while i < len(words):
        hit = None
        for phrase, numeral in NUMERALS:
            got, acc = [], []
            k = i
            while len(got) < len(phrase):
                if k >= len(words):
                    break
                piece = _pieces(words[k][0])
                if phrase[len(got):len(got) + len(piece)] != piece:
                    break
                got.extend(piece)
                acc.append(words[k])
                k += 1
            if got == phrase and acc:
                punct = acc[-1][0][-1:] if acc[-1][0][-1:] in ".!?" else ""
                hit = ((numeral + punct, acc[0][1], acc[-1][2]), k)
                break
        if hit:
            out.append(hit[0])
            i = hit[1]
        else:
            out.append(words[i])
            i += 1
    return out


def caption_cards(sentence, t0):
    """3 to 5 words per card. Spoken quantities are drawn as numerals when they are said."""
    words = collapse_numbers(words_of(sentence))
    cards, cur = [], []

    def flush():
        nonlocal cur
        if cur:
            cards.append(cur)
            cur = []

    for w in words:
        is_num = any(ch.isdigit() for ch in w[0])
        if is_num and len(cur) >= 2:
            flush()
        cur.append(w)
        endish = w[0][-1:] in ".!?"
        if len(cur) >= 4 or (endish and (len(cur) >= 3 or is_num)):
            flush()
    if cur:
        lone = len(cur) == 1 and not any(ch.isdigit() for ch in cur[0][0])
        if cards and lone:
            cards[-1].extend(cur)
        else:
            cards.append(cur)
    out = []
    for i, group in enumerate(cards):
        start = t0 + group[0][1]
        end = t0 + group[-1][2]
        if i + 1 < len(cards):
            end = min(max(end, t0 + cards[i + 1][0][1] - 0.04), t0 + cards[i + 1][0][1])
        else:
            end += 0.06
        shown = " ".join(w[0].strip(".,;:!?") for w in group)
        out.append((start, end, shown))
    return out


def draw_text(base, text, size, y, fill, max_w, stroke=None):
    d = ImageDraw.Draw(base)
    f = font(size)
    while f.size > 28 and d.textlength(text, font=f) > max_w:
        f = font(f.size - 4)
    x = (W - d.textlength(text, font=f)) / 2
    d.text((x, y), text, font=f, fill=fill,
           stroke_width=stroke if stroke is not None else max(8, f.size // 12),
           stroke_fill=(0, 0, 0))
    return f.size


def overlay(im, caption, hook):
    if hook:
        draw_text(im, "MIAMI", 164, 28, YELLOW, W * 0.94)
        draw_text(im, "12/10", 118, 206, WHITE, W * 0.88)
    if caption:
        words = caption.split()
        size = 68
        d = ImageDraw.Draw(im)
        max_w = W * 0.88
        while size > 42 and sum(d.textlength(w, font=font(size)) for w in words) + 14 * (len(words) - 1) > max_w:
            size -= 4
        f = font(size)
        gap = 14
        width = sum(d.textlength(w, font=f) for w in words) + gap * (len(words) - 1)
        x = (W - width) / 2
        y = CAPTION_Y
        for w in words:
            fill = YELLOW if any(ch.isdigit() for ch in w) else WHITE
            d.text((x, y), w, font=f, fill=fill, stroke_width=8, stroke_fill=(0, 0, 0))
            x += d.textlength(w, font=f) + gap
    return im


def grade_frame(im, mode):
    if mode == "map":
        return im
    if mode == "poster":
        hi, lift, sat, contrast, head = 0.94, 0.012, 1.03, 1.03, 0.10
    else:
        hi, lift, sat, contrast, head = 0.90, 0.035, 1.04, 1.05, 0.16
    lut = []
    for i in range(256):
        x = i / 255.0
        x = x + lift * (1.0 - x) ** 2
        if x > hi:
            t = (x - hi) / (1.0 - hi)
            x = hi + head * (t ** 0.75)
        lut.append(max(0, min(255, int(round(x * 255)))))
    im = im.point(lut * 3)
    im = ImageEnhance.Color(im).enhance(sat)
    im = ImageEnhance.Contrast(im).enhance(contrast)
    return im


def _smooth_cols(v, k=41):
    ker = np.ones(k) / k
    pad = k // 2
    vp = np.pad(v, ((pad, pad), (0, 0)), mode="edge")
    out = np.empty_like(v)
    for c in range(3):
        out[:, c] = np.convolve(vp[:, c], ker, mode="valid")
    return out


def place_teaser(src_rgb):
    """Fit the 1080x1350 poster to 1080x1920 without cutting the Cybercab Miami lettering.

    The sides are cropped only through empty purple. Above and below, the
    frame continues the poster's own edge gradient, so the pad is the same
    purple rather than a blurred letterbox.
    """
    im = Image.fromarray(src_rgb).resize(
        (int(round(1080 * TEASER_SCALE)), int(round(1350 * TEASER_SCALE))),
        Image.Resampling.LANCZOS)
    arr = np.asarray(im).astype(np.float32)
    x0 = (arr.shape[1] - W) // 2
    arr = arr[:, x0:x0 + W]
    h = arr.shape[0]
    y0 = TEASER_Y0
    if y0 + h > H:
        raise SystemExit(f"teaser placement {y0}+{h} exceeds {H}")
    canvas = np.zeros((H, W, 3), np.float32)
    canvas[y0:y0 + h] = arr
    left = _smooth_cols(arr[:, 8:36].mean(axis=1))
    right = _smooth_cols(arr[:, -36:-8].mean(axis=1))
    t = np.linspace(0.0, 1.0, W)[None, :, None]
    if y0:
        dist = np.arange(y0, 0, -1, dtype=np.float32)[:, None]
        sl_l = (left[60] - left[0]) / 60.0
        sl_r = (right[60] - right[0]) / 60.0
        ell = np.clip(left[0] - dist * sl_l, 0, 255)
        arr_r = np.clip(right[0] - dist * sl_r, 0, 255)
        canvas[:y0] = ell[:, None, :] * (1.0 - t) + arr_r[:, None, :] * t
    dist = np.arange(1, H - (y0 + h) + 1, dtype=np.float32)[:, None]
    sl_l = (left[-1] - left[-60]) / 60.0
    sl_r = (right[-1] - right[-60]) / 60.0
    ell = np.clip(left[-1] + dist * sl_l, 0, 255)
    arr_r = np.clip(right[-1] + dist * sl_r, 0, 255)
    canvas[y0 + h:] = ell[:, None, :] * (1.0 - t) + arr_r[:, None, :] * t
    return np.ascontiguousarray(canvas.astype(np.uint8))


def prepare_teaser():
    dest = CLIPS / "miami-916.mp4"
    src = CLIPS / "miami-teaser.mp4"
    if dest.exists() and dest.stat().st_size > 100_000:
        return
    if not src.exists():
        raise SystemExit(f"missing {src}")
    decode = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(src), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE)
    encode = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
         "-r", "24", "-i", "-", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "14", str(dest)],
        stdin=subprocess.PIPE)
    frame = 1080 * 1350 * 3
    n = 0
    while True:
        buf = decode.stdout.read(frame)
        if len(buf) < frame:
            break
        rgb = np.frombuffer(buf, dtype=np.uint8).reshape(1350, 1080, 3)
        encode.stdin.write(place_teaser(rgb).tobytes())
        n += 1
    encode.stdin.close()
    decode.wait()
    if encode.wait() != 0 or decode.returncode != 0 or n < 400:
        raise SystemExit(f"teaser fit failed frames={n} decode={decode.returncode} encode={encode.returncode}")
    print(f"fitted teaser {n} frames -> {dest}", flush=True)


def extract(shot, dest):
    nframes = max(1, int(round(float(shot["dur"]) * FPS)))
    if shot.get("fit") == "map":
        im = Image.open(CLIPS / shot["file"]).convert("RGB")
        fitted = im.resize((W, W), Image.Resampling.LANCZOS)
        bg = fitted.getpixel((6, 6))
        canvas = Image.new("RGB", (W, H), bg)
        canvas.paste(fitted, (0, (H - W) // 2))
        raw = OUT / "_still.rgb"
        blob = canvas.tobytes()
        with raw.open("wb") as out:
            for _ in range(nframes):
                out.write(blob)
        encode_frames(raw, dest)
        raw.unlink(missing_ok=True)
        return
    x, y, w, h = shot["crop"]
    if w % 2 or h % 2:
        raise SystemExit(f"{shot['id']} crop {w}x{h} is not even")
    if abs((w / h) - (9 / 16)) > 0.004:
        raise SystemExit(f"{shot['id']} crop is {w/h:.4f}, not 9:16")
    src_dur = float(shot["src_dur"])
    factor = nframes / (src_dur * FPS)
    ss = float(shot["ss"])
    pre = min(0.25, ss)
    vf = (f"trim=start={pre:.3f}:duration={src_dur:.5f},setpts=PTS-STARTPTS,"
          f"crop={w}:{h}:{x}:{y},scale={W}:{H}:flags=lanczos,fps={FPS}")
    if abs(factor - 1.0) > 0.01:
        vf += f",setpts={factor:.6f}*PTS"
    vf += ",tpad=stop_mode=clone:stop_duration=0.08"
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{ss - pre:.3f}", "-i", str(CLIPS / shot["file"]),
         "-vf", vf, "-frames:v", str(nframes), "-an",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", str(dest)])


def encode_frames(frames_path, dest):
    run(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", str(frames_path), "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-crf", "16", str(dest)])


def paint_video(src, dest, cards, hook, t0, zoom, grade):
    raw = OUT / "raw.rgb"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-f", "rawvideo", "-pix_fmt", "rgb24", str(raw)])
    frame = W * H * 3
    nframes = raw.stat().st_size // frame
    graded = OUT / "graded.rgb"
    with raw.open("rb") as inp, graded.open("wb") as outp:
        n = 0
        while True:
            buf = inp.read(frame)
            if len(buf) < frame:
                break
            t = t0 + n / FPS
            im = Image.frombytes("RGB", (W, H), buf)
            z0, z1 = zoom or (1.0, 1.0)
            z = z0 + (z1 - z0) * (n / max(1, nframes - 1))
            if z > 1.005:
                cw = int(W / z)
                ch = int(H / z)
                cw -= cw % 2
                ch -= ch % 2
                x0 = (W - cw) // 2
                y0 = (H - ch) // 2
                im = im.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.Resampling.LANCZOS)
            im = grade_frame(im, grade)
            cap = ""
            for a, b, text in cards:
                if a - 0.02 <= t < b:
                    cap = text
                    break
            overlay(im, cap, hook)
            outp.write(im.tobytes())
            n += 1
    raw.unlink(missing_ok=True)
    encode_frames(graded, dest)
    graded.unlink(missing_ok=True)


def lufs(path):
    proc = subprocess.run(
        ["ffmpeg", "-i", str(path), "-af", "ebur128=framelog=verbose", "-f", "null", "-"],
        capture_output=True, text=True)
    import re
    found = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", proc.stderr)
    if not found:
        raise SystemExit(f"no LUFS reading for {path}\n{proc.stderr[-400:]}")
    return float(found[-1])


def quietest_db(path, window=0.08):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
        capture_output=True, check=True).stdout
    count = len(raw) // 2
    samples = struct.unpack("<" + "h" * count, raw[:count * 2])
    win = max(1, int(window * 16000))
    quiet = 0.0
    for i in range(0, count - win, win // 2):
        chunk = samples[i:i + win]
        rms = math.sqrt(sum(s * s for s in chunk) / len(chunk)) / 32768.0
        if rms > 0.0 and (quiet == 0.0 or rms < quiet):
            quiet = rms
    if quiet <= 0.0:
        return -120.0
    return 20.0 * math.log10(quiet)


def audit(path):
    raw = OUT / "audit.rgb"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", str(raw)])
    frame = W * H * 3
    step = 6
    worst_clip = (0.0, 0.0)
    worst_black = (0.0, 0.0)
    notes = []
    n = 0
    with raw.open("rb") as inp:
        while True:
            buf = inp.read(frame)
            if len(buf) < frame:
                break
            clip = black = seen = 0
            for i in range(0, frame, 3 * step):
                r, g, b = buf[i], buf[i + 1], buf[i + 2]
                seen += 1
                if r >= 250 and g >= 250 and b >= 250:
                    clip += 1
                if max(r, g, b) < 16:
                    black += 1
            c = clip / seen
            b = black / seen
            t = n / FPS
            if c > worst_clip[0]:
                worst_clip = (c, t)
            if b > worst_black[0]:
                worst_black = (b, t)
            if n % FPS == 0:
                notes.append({"t": round(t, 2), "clip": round(c, 4), "black": round(b, 4)})
            if c > 0.12:
                raise SystemExit(f"frame {t:.2f}s is {c:.1%} clipped white")
            n += 1
    raw.unlink(missing_ok=True)
    print(f"audit frames {n}  worst clip {worst_clip[0]:.1%} at {worst_clip[1]:.2f}s  "
          f"worst black {worst_black[0]:.1%} at {worst_black[1]:.2f}s", flush=True)
    return notes, worst_clip, worst_black


def timeline_of():
    alignment = json.loads((HERE / "out" / "alignment.json").read_text(encoding="utf-8"))
    if alignment.get("voice_id") != "q1OMOTZNtqpS50TIQtu4":
        raise SystemExit(f"voice is {alignment.get('voice_id')}, not Tony Smyles")
    if alignment.get("model") != "eleven_multilingual_v2":
        raise SystemExit(f"model is {alignment.get('model')}")
    settings = alignment.get("voice_settings") or {}
    print(
        "voice id=q1OMOTZNtqpS50TIQtu4 model=eleven_multilingual_v2 "
        f"stability={settings.get('stability')} similarity_boost={settings.get('similarity_boost')} "
        f"style={settings.get('style')} use_speaker_boost={str(settings.get('use_speaker_boost')).lower()} "
        f"speed={settings.get('speed')} no_delivery_tags=true music=off",
        flush=True,
    )
    by_id = {s["id"]: s for s in alignment["sentences"]}
    timeline = []
    t = 0.0
    for i, key in enumerate(LINES):
        s = by_id[key]
        length = dur(HERE / "out" / f"{s['id']}.mp3")
        timeline.append({**s, "t0": t, "length": length})
        t += length
        if i < len(LINES) - 1:
            t += 0.06
    return timeline, t


def fit_duration(timeline):
    by = {m["id"]: m for m in timeline}
    groups = []
    for key in LINES:
        shots = [s for s in SHOTS if s["line"] == key]
        if not shots:
            raise SystemExit(f"no shots for {key}")
        groups.append((by[key], shots))
    gap = 0.06
    for sent, shots in groups:
        need = sent["length"] + (0.0 if sent["id"] == LINES[-1] else gap)
        weights = [s["avail"] * s["stretch"] for s in shots]
        scale = need / sum(weights)
        for s, w in zip(shots, weights):
            s["dur"] = w * scale
    for s in SHOTS:
        if s["dur"] > 3.05:
            raise SystemExit(f"{s['id']} is {s['dur']:.2f}s")
        if s["dur"] < 0.62:
            raise SystemExit(f"{s['id']} is only {s['dur']:.2f}s")
        cap = s["avail"] * s["stretch"]
        if s["dur"] > cap + 0.04:
            raise SystemExit(f"{s['id']} needs {s['dur']:.2f}s but source allows {cap:.2f}s")
        s["src_dur"] = min(s["avail"], s["dur"])
    got = sum(s["dur"] for s in SHOTS)
    total = timeline[-1]["t0"] + timeline[-1]["length"]
    delta = total - got
    if abs(delta) > 0.05:
        raise SystemExit(f"timeline {got:.3f}s vs voice {total:.3f}s")
    SHOTS[-1]["dur"] += delta
    for s in SHOTS:
        s["dur"] = round(s["dur"], 3)
        s["src_dur"] = round(min(s["avail"], s["src_dur"]), 3)


def main():
    needed = ["miami-teaser.mp4", "austin300-4k.mp4", "giga-4k.mp4", "miami-map.jpg"]
    for name in needed:
        if not (CLIPS / name).exists():
            raise SystemExit(f"missing {CLIPS / name}")
    timeline, total = timeline_of()
    if not 26.0 <= total <= 36.5:
        raise SystemExit(f"voice length {total:.2f}s is outside 26-36.5s")
    if not 28.0 <= total <= 35.0:
        print(f"WARNING duration {total:.2f}s is outside 28-35s", flush=True)
    OUT.mkdir(exist_ok=True)
    fit_duration(timeline)
    print(f"voice {total:.2f}s  shots {len(SHOTS)}  graphics 0", flush=True)
    for s in SHOTS:
        print(f"  plan {s['id']:10} {s['dur']:.2f}s  src {s['src_dur']:.2f}s  {s['line']}", flush=True)
    if os.environ.get("PLAN"):
        print("PLAN only", flush=True)
        return

    prepare_teaser()
    by_id = {s["id"]: s for s in timeline}
    cards = []
    for i, m in enumerate(timeline):
        sent = dict(by_id[m["id"]])
        nxt = timeline[i + 1]["t0"] if i + 1 < len(timeline) else m["t0"] + m["length"] + 0.2
        for a, b, text in caption_cards(sent, m["t0"]):
            b = min(b, nxt - 0.02)
            if b > a + 0.04:
                cards.append((a, b, text))
    print("captions", flush=True)
    for a, b, text in cards:
        print(f"  {a:6.2f}-{b:6.2f}  {text}", flush=True)

    segs = []
    t = 0.0
    for shot in SHOTS:
        graded = OUT / f"{shot['id']}.mp4"
        print(f"shot {shot['id']} {shot['dur']:.2f}s", flush=True)
        plain = OUT / f"{shot['id']}-plain.mp4"
        extract(shot, plain)
        paint_video(plain, graded, cards, bool(shot.get("hook")), t, shot.get("zoom"), shot.get("grade", "photo"))
        plain.unlink(missing_ok=True)
        segs.append(graded)
        t += shot["dur"]

    listing = OUT / "video.txt"
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in segs), encoding="utf-8")
    silent = OUT / "silent.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17", "-r", str(FPS), str(silent)])

    voice_inputs, voice_filters = [], []
    for i, m in enumerate(timeline):
        voice_inputs += ["-i", str(HERE / "out" / f"{m['id']}.mp3")]
        ms = int(round(m["t0"] * 1000))
        voice_filters.append(f"[{i}:a]adelay={ms}|{ms},apad=pad_dur=2[v{i}]")
    voice_mix = "".join(f"[v{i}]" for i in range(len(timeline))) + f"amix=inputs={len(timeline)}:normalize=0:duration=longest[voice]"
    voice = OUT / "voice.m4a"
    run(["ffmpeg", "-y", "-v", "error", *voice_inputs, "-filter_complex", ";".join(voice_filters) + ";" + voice_mix,
         "-map", "[voice]", "-t", f"{total:.3f}", "-c:a", "aac", "-b:a", "192k", str(voice)])

    voice_lufs = lufs(voice)
    voice_gain = -14.0 - voice_lufs
    print(f"voice {voice_lufs:.1f} LUFS gain {voice_gain:+.1f} dB  (no music bed)", flush=True)

    final = OUT / "cybercab-miami-1210-short.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(silent), "-i", str(voice),
         "-filter_complex",
         f"[1:a]volume={voice_gain:.2f}dB,alimiter=limit=0.95:level=false[a]",
         "-map", "0:v", "-map", "[a]", "-t", f"{total:.3f}",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(final)])
    mix = lufs(final)
    floor = quietest_db(final)
    print(f"LUFS mix {mix:.1f}  quietest 80 ms {floor:.1f} dBFS", flush=True)
    if floor > -36.0:
        raise SystemExit(f"quietest window is {floor:.1f} dBFS, so a bed or a sound effect is still under the voice")

    thumb = OUT / "cybercab-miami-1210-thumb.jpg"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(final), "-frames:v", "1", "-q:v", "2", str(thumb)])

    rows = []
    t = 0.0
    for g in SHOTS:
        src = SOURCES[g["file"]]
        rows.append({
            "id": g["id"], "line": g["line"], "file": g["file"],
            "source_ss": g["ss"], "video_in": round(t, 3), "video_out": round(t + g["dur"], 3),
            "duration": round(g["dur"], 3), "shows": g["shows"],
            "post": src["post"], "source_file": src["file"],
        })
        print(f"{t:6.2f}-{t + g['dur']:6.2f}  {g['id']:10} {g['dur']:.2f}s  {g['shows']}", flush=True)
        t += g["dur"]
    notes, worst_clip, worst_black = audit(final)
    (OUT / "shots.json").write_text(json.dumps({
        "duration": round(total, 3),
        "graphics_s": 0,
        "lufs": {"mix": mix, "voice_raw": voice_lufs, "voice_gain_db": round(voice_gain, 2),
                 "quietest_80ms_dbfs": round(floor, 2), "music": False},
        "voice": "q1OMOTZNtqpS50TIQtu4 eleven_multilingual_v2 stability 0.45 similarity_boost 0.8 style 0.3 use_speaker_boost true speed 1.07",
        "worst_clip": {"share": worst_clip[0], "t": worst_clip[1]},
        "worst_black": {"share": worst_black[0], "t": worst_black[1]},
        "per_second": notes,
        "shots": rows,
        "sources": SOURCES,
        "rejected": "Giga cabin point of view (hands on a wheel, around 30-34 s) is out. Door frames with a person in the seat or two people beside the car are out; the cut uses only the butterfly door at 0.22 s. The front-on drive-by shows plate 003, so that angle is out. The black flash near 8 s is out. No Model Y is used as a Cybercab. The firefighter slide is not on screen, because the post that shared it carries a personal name.",
    }, indent=2) + "\n", encoding="utf-8")
    print("RENDER", final, f"{total:.2f}s")


if __name__ == "__main__":
    main()
