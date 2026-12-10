"""Cybercab Miami Short, preview only. Nothing is uploaded.
Picture: official @robotaxi footage (Miami teaser, 10 Dec 2026 post; Austin fleet film; Giga Texas film) and the
@robotaxi Miami geofence map (7 Dec 2026). Voice: Kokoro am_fenrir 1.1. No music, no sound effects. Frame 0 = thumbnail."""
import json, subprocess, math
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageEnhance

HERE = Path(__file__).resolve().parent
SRC, OUT = HERE / "src", HERE / "render"
W, H, FPS = 1080, 1920, 30
FONT = str(HERE / "Inter-Black.otf")
YEL, WHT = (255, 214, 0), (255, 255, 255)
DH = 2100  # decoded height

# (file, ss, t0, t1, cx, zoom0, zoom1, dx, shows). cx = share of source width. kind video unless .jpg
SHOTS = [
    # file, ss, t0, t1, cx0, cx1, z0, z1, stretch, shows
    ("teaser-1210.mp4", 0.2, 0.00, 2.55, 0.50, 0.50, 1.00, 1.04, 1.0, "Official Miami teaser: top-down gold Cybercab, CYBERCAB MIAMI (hook, thumbnail)"),
    ("austin300-4k.mp4", 27.5, 2.55, 4.80, 0.50, 0.50, 1.00, 1.06, 1.0, "Gold Cybercabs lined up in Austin (after Austin and Dallas)"),
    ("teaser-1210.mp4", 6.0, 4.80, 7.30, 0.50, 0.50, 1.04, 1.00, 1.0, "Miami teaser again (first one outside Texas)"),
    ("giga-4k.mp4", 18.45, 7.30, 10.05, 0.46, 0.50, 1.00, 1.05, 1.1, "Gold Cybercab driving toward camera (rides begin)"),
    ("giga-4k.mp4", 13.5, 10.05, 12.45, 0.55, 0.55, 1.00, 1.05, 1.0, "Butterfly door up, passenger seated (two seats, butterfly doors)"),
    ("giga-4k.mp4", 31.5, 12.45, 13.75, 0.50, 0.50, 1.00, 1.05, 1.0, "Cabin POV with screen and no steering wheel"),
    ("austin300-4k.mp4", 27.55, 13.75, 15.62, 0.55, 0.55, 1.00, 1.06, 1.0, "Gold Cybercabs lined up, Austin (cannot pick it)"),
    ("miami-serving.jpg", 0, 15.62, 19.65, 0.255, 0.28, 1.00, 1.06, 1.0, "Official Miami service-area map (Model Y robotaxis since July, area grown 7 Dec)"),
    ("giga-4k.mp4", 22.6, 19.65, 21.95, 0.55, 0.55, 1.00, 1.05, 1.15, "Cybercab with door up, passenger seated (either car)"),
    ("austin300-4k.mp4", 0.4, 21.95, 24.70, 0.50, 0.50, 1.00, 1.08, 1.0, "Cybercab on the Giga Texas line gantry (fares not published)"),
    ("austin300-4k.mp4", 36.3, 24.70, 27.65, 0.55, 0.55, 1.00, 1.06, 1.0, "Overhead gold Cybercab lot (Waymo line)"),
    ("teaser-1210.mp4", 12.0, 27.65, 99.0, 0.50, 0.50, 1.00, 1.05, 1.0, "Miami teaser, end loop to the hook"),
]
CAP_RAW = " ".join(b["cap"] for b in json.load(open(HERE / "script.json"))["beats"])
WORDS_CAP = CAP_RAW.replace("/", " ").split()
BREAKS = set(); _i = 0
for _tok in CAP_RAW.split():
    if _tok == "/": BREAKS.add(_i - 1)
    else: _i += 1
HOOK_END = 2.66
CY = {'giga-4k.mp49.9': 0.60}
HI = {"11", "A.M.", "TEXAS", "JULY", "JANUARY", "NO", "THIRD", "FIRST", "TODAY", "FARES", "EITHER", "TWO", "MIAMI"}


def font(sz): return ImageFont.truetype(FONT, sz)


def text_c(d, y, s, f, fill, stroke=8):
    while d.textlength(s, font=f) > W - 90: f = font(f.size - 4)
    w = d.textlength(s, font=f)
    d.text(((W - w) / 2, y), s, font=f, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0))


def hook_layer():
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = Image.new("L", (1, H))
    for y in range(H): g.putpixel((0, y), int(190 * max(0, 1 - y / 760) ** 1.3))
    lay.paste(Image.new("RGBA", (W, H), (10, 0, 30, 255)), (0, 0), g.resize((W, H)))
    d = ImageDraw.Draw(lay)
    text_c(d, 150, "CYBERCAB RIDES", font(112), WHT, 8)
    text_c(d, 280, "START", font(190), YEL, 11)
    text_c(d, 490, "TODAY", font(190), YEL, 11)
    return lay


def chunks(words):
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(i)
        if w[0].rstrip()[-1] in ".,?" or i in BREAKS:
            out.append(cur); cur = []
    if cur: out.append(cur)
    return out


def caption_layer(txt_words, y0=1200):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    f = font(96)
    parts = [w.upper().strip(",?") for w in txt_words]
    parts = [p[:-1] if p.endswith(".") and p.count(".") == 1 else p for p in parts]
    widths = [d.textlength(p, font=f) for p in parts]; sp = d.textlength(" ", font=f)
    lines, line, lw = [], [], 0
    for p, wd in zip(parts, widths):
        if line and lw + sp + wd > W - 120: lines.append(line); line, lw = [], 0
        line.append((p, wd)); lw += (sp if len(line) > 1 else 0) + wd
    lines.append(line)
    y = y0
    for ln in lines:
        tot = sum(wd for _, wd in ln) + sp * (len(ln) - 1); x = (W - tot) / 2
        for p, wd in ln:
            col = YEL if p.strip(".") in HI or p in HI else WHT
            d.text((x, y), p, font=f, fill=col, stroke_width=9, stroke_fill=(0, 0, 0)); x += wd + sp
        y += 120
    return lay


class Shot:
    def __init__(self, spec, total):
        self.f, self.ss, self.t0, self.t1, self.cx0, self.cx1, self.z0, self.z1, self.stretch, _ = spec
        self.t1 = min(self.t1, total)
        self.still = self.f.endswith(".jpg")
        self.teaser = self.f.startswith("teaser")
        n = int(round((self.t1 - self.t0) * FPS)) + 8
        if self.still:
            im = Image.open(SRC / self.f).convert("RGB")
            s = DH / im.height
            self.frames = [im.resize((int(im.width * s), DH), Image.LANCZOS)]
            self.x0s, self.rws = 0.0, 1.0
        else:
            probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(SRC / self.f)]))["streams"][0]
            sw, sh = probe["width"], probe["height"]
            c9 = sh * 9 / 16
            rw = min(sw, max(c9 * 1.35, abs(self.cx1 - self.cx0) * sw + c9 * 1.3))
            x0 = min(max((self.cx0 + self.cx1) / 2 * sw - rw / 2, 0), sw - rw)
            self.x0s, self.rws = x0 / sw, rw / sw
            dw = int(round(rw * DH / sh / 2) * 2)
            cmd = ["ffmpeg", "-loglevel", "error", "-ss", str(self.ss), "-i", str(SRC / self.f), "-t", str((n / FPS + 0.2) / self.stretch), "-an",
                   "-vf", f"setpts={self.stretch}*PTS,fps={FPS},crop={int(rw)}:{sh}:{int(x0)}:0,scale={dw}:{DH}:flags=lanczos", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
            raw = subprocess.run(cmd, capture_output=True, check=True).stdout
            fs = dw * DH * 3
            self.frames = [Image.frombuffer("RGB", (dw, DH), raw[i * fs:(i + 1) * fs], "raw", "RGB", 0, 1).copy() for i in range(len(raw) // fs)]
            assert len(self.frames) >= n - 8, (self.f, len(self.frames), n)

    def frame(self, t):
        p = min(max((t - self.t0) / max(self.t1 - self.t0, 0.01), 0), 1)
        e = 0.5 - 0.5 * math.cos(math.pi * p)
        z = self.z0 + (self.z1 - self.z0) * e
        im = self.frames[0] if self.still else self.frames[min(int(round((t - self.t0) * FPS)), len(self.frames) - 1)]
        ch = DH / z; cw = ch * W / H
        cx = self.cx0 + (self.cx1 - self.cx0) * e
        x = min(max((cx - self.x0s) / self.rws * im.width - cw / 2, 0), im.width - cw)
        y = min(max(CY.get(self.f + str(self.ss), 0.5) * DH - ch / 2, 0), DH - ch)
        return im.resize((W, H), Image.BILINEAR, box=(x, y, x + cw, y + ch))


def main():
    words = json.load(open(OUT / "words.json"))["words"]
    assert len(words) == len(WORDS_CAP), (len(words), len(WORDS_CAP))
    words = [(WORDS_CAP[i], w[1], w[2]) for i, w in enumerate(words)]
    dur_voice = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(OUT / "voice.mp3")]))
    total = round(dur_voice + 0.45, 2)
    caps = [[words[c[0]][1], None, [words[i][0] for i in c]] for c in chunks(words)]
    for k in range(len(caps)): caps[k][1] = caps[k + 1][0] if k + 1 < len(caps) else total
    caps = [c for c in caps if c[1] > HOOK_END]
    class Lazy(dict):
        def __missing__(self, i):
            for k in [k for k in self if k < i - 1]: del self[k]
            self[i] = Shot(SHOTS[i], total); return self[i]
    shots = Lazy()
    nshots = len(SHOTS)
    hook = hook_layer(); cap_cache = {}
    n = int(round(total * FPS))
    enc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                            "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", str(OUT / "video_only.mp4")], stdin=subprocess.PIPE)
    for k in range(n):
        t = k / FPS
        si = max(i for i, s in enumerate(SHOTS) if s[2] <= t + 1e-6)
        fr = shots[si].frame(t)
        if False and si and t - SHOTS[si][2] < 0.12:
            fr = Image.blend(shots[si - 1].frame(t), fr, (t - SHOTS[si][2]) / 0.12)
        if t < HOOK_END: fr.paste(hook, (0, 0), hook)
        else:
            cur = [c for c in caps if c[0] <= t < c[1]]
            if cur:
                key = " ".join(cur[0][2])
                top = SHOTS[si][0].startswith('teaser')
                if (key, top) not in cap_cache: cap_cache[(key, top)] = caption_layer(cur[0][2], 140 if top else 1200)
                fr.paste(cap_cache[(key, top)], (0, 0), cap_cache[(key, top)])
        if k == 0: fr.save(OUT / "thumb.jpg", quality=93)
        enc.stdin.write(fr.tobytes())
    enc.stdin.close(); enc.wait()
    final = OUT / "cybercab-rides-start-in-miami-today-short.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(OUT / "video_only.mp4"), "-i", str(OUT / "voice.mp3"),
                    "-af", "apad,loudnorm=I=-14:TP=-1.5:LRA=7", "-t", str(total), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(final)], check=True)
    json.dump({"duration": total, "shots": [dict(zip(["file", "ss", "t0", "t1", "cx0", "cx1", "z0", "z1", "stretch", "shows"], s)) for s in SHOTS], "captions": caps}, open(OUT / "shots.json", "w"), indent=1)
    print("RENDER", final, total)

if __name__ == "__main__": main()
