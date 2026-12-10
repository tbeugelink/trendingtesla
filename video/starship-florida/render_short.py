"""Render the Starship-to-Florida Short (preview only, nothing is uploaded).
Pictures: official SpaceX photos of Booster 24's trip (posted on @SpaceX, 5 and 7 Dec 2026). Voice: Kokoro am_fenrir 1.1.
No music, no sound effects. Frame 0 is the thumbnail."""
import json, subprocess, math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

HERE = Path(__file__).resolve().parent
SRC, OUT = HERE / "src", HERE / "render-out"
W, H, FPS = 1080, 1920, 30
FONT = str(HERE.parent / "fonts" / "Inter-Black.otf")
YEL, WHT = (255, 214, 0), (255, 255, 255)

# (file, t0, t1, cx, cy, zoom0, zoom1, dx) - cx/cy = crop centre as share of the photo, zoom 1 = full photo height
SHOTS = [
    ("sx4.jpg", 0.00, 1.45, 0.60, 0.45, 1.00, 1.08, -0.02, "Booster 24 rolling into the barge at the Port of Brownsville (hook, thumbnail)"),
    ("sx5.jpg", 1.45, 2.80, 0.64, 0.50, 1.30, 1.20, -0.03, "Top-down: the booster sliding into the barge's white hangar"),
    ("sx1.jpg", 2.80, 4.55, 0.62, 0.58, 1.25, 1.12, 0.00, "Night: the booster on its transporter leaving Starbase, Texas"),
    ("sx6.jpg", 4.55, 6.10, 0.72, 0.58, 1.70, 1.85, 0.00, "The barge 'You'll Thank Me Later', name on the hull"),
    ("sx6.jpg", 6.10, 7.95, 0.52, 0.52, 1.05, 1.15, 0.03, "The engineless barge on the water"),
    ("sx5.jpg", 7.95, 9.85, 0.22, 0.66, 1.80, 1.95, 0.00, "The tugboat beside the barge"),
    ("sx3.jpg", 9.85, 11.80, 0.66, 0.42, 1.15, 1.30, 0.00, "The booster's aft end: no Raptor engines fitted"),
    ("gb2.jpg", 11.80, 13.35, 0.68, 0.42, 1.10, 1.02, 0.00, "The aft dome, engines not yet installed (Starbase Gigabay)"),
    ("sx9.jpg", 13.35, 15.05, 0.45, 0.50, 1.00, 1.10, 0.00, "The Florida Gigabay, where the Raptors go in"),
    ("sx4.jpg", 15.05, 17.65, 0.72, 0.45, 1.30, 1.45, 0.00, "The barge that will dock at Kennedy this weekend"),
    ("sx8.jpg", 17.65, 19.50, 0.60, 0.45, 1.00, 1.12, 0.00, "Starship tower at Pad 39A, Florida"),
    ("sx7.jpg", 19.50, 21.55, 0.49, 0.42, 1.00, 1.08, 0.00, "Pad 39A towers reflected at dawn"),
    ("sx8.jpg", 21.55, 24.15, 0.62, 0.40, 1.45, 1.65, 0.00, "Pad 39A tower and chopstick arms"),
    ("gb1.jpg", 24.15, 26.25, 0.50, 0.50, 1.00, 1.12, 0.00, "Booster lying horizontal in the Starbase Gigabay, Texas"),
    ("sx6.jpg", 26.25, 99.00, 0.55, 0.55, 1.10, 1.30, 0.00, "The barge on the water, loop line"),
]
CAP_RAW = " ".join(b["cap"] for b in json.load(open(HERE / "script.json"))["beats"])
WORDS_CAP = CAP_RAW.replace("/", " ").split()
BREAKS = set()
_i = 0
for _tok in CAP_RAW.split():
    if _tok == "/":
        BREAKS.add(_i - 1)
    else:
        _i += 1
HOOK_END = 2.75


def load(name):
    im = Image.open(SRC / name).convert("RGB")
    s = 2600 / im.height
    im = im.resize((int(im.width * s), 2600), Image.LANCZOS)
    im = ImageEnhance.Color(im).enhance(1.12)
    return ImageEnhance.Contrast(im).enhance(1.05)


def crop_box(im, cx, cy, z, dx):
    ch = im.height / z
    cw = ch * W / H
    if cw > im.width:
        cw = im.width; ch = cw * H / W
    x = min(max(cx * im.width + dx * im.width - cw / 2, 0), im.width - cw)
    y = min(max(cy * im.height - ch / 2, 0), im.height - ch)
    return (x, y, x + cw, y + ch)


def font(sz):
    return ImageFont.truetype(FONT, sz)


def text_c(d, y, s, f, fill, stroke=8):
    while d.textlength(s, font=f) > W - 90:
        f = font(f.size - 4)
    w = d.textlength(s, font=f)
    d.text(((W - w) / 2, y), s, font=f, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0))


def hook_layer():
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = Image.new("L", (1, H))
    for y in range(H):
        g.putpixel((0, y), int(200 * max(0, 1 - y / 900) ** 1.4))
    lay.paste(Image.new("RGBA", (W, H), (0, 0, 0, 255)), (0, 0), g.resize((W, H)))
    d = ImageDraw.Draw(lay)
    text_c(d, 190, "STARSHIP BOOSTER", font(84), WHT, 7)
    text_c(d, 300, "DAYS AWAY", font(178), YEL, 10)
    text_c(d, 500, "FROM FLORIDA", font(120), WHT, 9)
    return lay


def chunks(words):
    """3-word caption chunks that never cross a sentence or comma."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(i)
        end = w[0].rstrip()[-1] in ".," or i in BREAKS
        if end or (len(cur) == 3 and not BREAKS) :
            out.append(cur); cur = []
    if cur: out.append(cur)
    return out


def caption_layer(txt_words):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    f = font(96)
    parts = [w.upper().strip(",.") for w in txt_words]
    widths = [d.textlength(p, font=f) for p in parts]
    sp = d.textlength(" ", font=f)
    lines, line, lw = [], [], 0
    for p, wd in zip(parts, widths):
        if line and lw + sp + wd > W - 120:
            lines.append(line); line, lw = [], 0
        line.append((p, wd)); lw += (sp if len(line) > 1 else 0) + wd
    lines.append(line)
    y = 1180
    for ln in lines:
        tot = sum(wd for _, wd in ln) + sp * (len(ln) - 1)
        x = (W - tot) / 2
        for p, wd in ln:
            col = YEL if any(c.isdigit() for c in p) or p in ("FLORIDA", "TEXAS", "NO", "WEEKEND", "APOLLO", "SEA") else WHT
            d.text((x, y), p, font=f, fill=col, stroke_width=9, stroke_fill=(0, 0, 0))
            x += wd + sp
        y += 120
    return lay


def main():
    wj = json.load(open(OUT / "words_small.json"))
    words = wj["words"]
    assert len(words) == len(WORDS_CAP), (len(words), len(WORDS_CAP))
    words = [(WORDS_CAP[i], w[1], w[2]) for i, w in enumerate(words)]
    dur_voice = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(OUT / "voice.mp3")]))
    total = round(dur_voice + 0.45, 2)
    caps = []
    for c in chunks(words):
        caps.append([words[c[0]][1], None, [words[i][0] for i in c]])
    for k in range(len(caps)):
        caps[k][1] = caps[k + 1][0] if k + 1 < len(caps) else total
    caps = [c for c in caps if c[1] > HOOK_END]  # the hook text is the caption during the hook
    srcs = {}
    hook = hook_layer()
    cap_cache = {}
    n = int(round(total * FPS))
    enc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                            "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", str(OUT / "video_only.mp4")],
                           stdin=subprocess.PIPE)
    for k in range(n):
        t = k / FPS
        si = max(i for i, s in enumerate(SHOTS) if s[1] <= t + 1e-6)
        f, t0, t1, cx, cy, z0, z1, dx, _ = SHOTS[si]
        t1e = min(t1, total)
        p = min(max((t - t0) / max(t1e - t0, 0.01), 0), 1)
        e = 0.5 - 0.5 * math.cos(math.pi * p)
        if f not in srcs: srcs[f] = load(f)
        im = srcs[f]
        fr = im.resize((W, H), Image.BILINEAR, box=crop_box(im, cx, cy, z0 + (z1 - z0) * e, dx * e))
        # 0.15 s crossfade from the previous shot
        if si and t - t0 < 0.15:
            pf = SHOTS[si - 1]
            if pf[0] not in srcs: srcs[pf[0]] = load(pf[0])
            pim = srcs[pf[0]]
            prev = pim.resize((W, H), Image.BILINEAR, box=crop_box(pim, pf[3], pf[4], pf[6], pf[7]))
            fr = Image.blend(prev, fr, (t - t0) / 0.15)
        if t < HOOK_END:
            fr.paste(hook, (0, 0), hook)
        else:
            cur = [c for c in caps if c[0] <= t < c[1]]
            if cur:
                key = " ".join(cur[0][2])
                if key not in cap_cache: cap_cache[key] = caption_layer(cur[0][2])
                fr.paste(cap_cache[key], (0, 0), cap_cache[key])
        if k == 0:
            fr.save(OUT / "thumb.jpg", quality=93)
        enc.stdin.write(fr.tobytes())
    enc.stdin.close(); enc.wait()
    final = OUT / "starship-booster-days-from-florida-short.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(OUT / "video_only.mp4"), "-i", str(OUT / "voice.mp3"),
                    "-af", "apad,loudnorm=I=-14:TP=-1.5:LRA=7", "-t", str(total), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(final)], check=True)
    json.dump({"duration": total, "shots": [dict(zip(["file", "t0", "t1", "cx", "cy", "z0", "z1", "dx", "shows"], s)) for s in SHOTS],
               "captions": caps}, open(OUT / "shots.json", "w"), indent=1)
    print("RENDER", final, total)


if __name__ == "__main__":
    main()
