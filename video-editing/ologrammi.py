#!/usr/bin/env python3
"""Montaggio stile "AR / ologrammi" (tipo keanu.visuals) per un prodotto.

Ogni scena: pezzo della ripresa con speed-ramp e push-in, pannelli "vetro"
(glassmorphism: sfondo sfocato + bordo luminoso) che entrano animati,
anelli HUD, modalita' notte; tra le scene passaggi con zoom-blur.
I fotogrammi sono composti in Python (PIL) e mandati a ffmpeg.

Uso:  python3 ologrammi.py progetto.json
"""
import json, math, os, subprocess, sys, tempfile
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageChops

W, H, FPS = 1080, 1920, 30
HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
F = lambda n, s: ImageFont.truetype(os.path.join(FONTS, n), s)
SANS_B, SANS = "Montserrat-Bold.ttf", "Montserrat-Bold.ttf"
SERIF = "CormorantGaramond-Regular.ttf"
SERIF_L = "CormorantGaramond-Light.ttf"


def ease_out(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def ease_io(x):
    x = max(0.0, min(1.0, x))
    return 3 * x * x - 2 * x * x * x


# ---------------------------------------------------------------- lettura video
def read_frames(src, start, end, fps):
    """Generatore di fotogrammi RGB (numpy) tra start e end alla frequenza fps."""
    vf = f"fps={fps},scale={W}:{H}:flags=lanczos,setsar=1"
    if fps > 30:
        vf = f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:vsbmc=1,scale={W}:{H},setsar=1"
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
                          "-i", src, "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         stdout=subprocess.PIPE)
    n = W * H * 3
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        yield np.frombuffer(b, np.uint8).reshape(H, W, 3)
    p.wait()


def shot_frames(sc):
    """Fotogrammi in uscita della scena, con speed-ramp (velocita' -> fino a lenta)."""
    n_out = int(round(sc["durata"] * FPS))
    src_len = sc["a"] - sc["da"]
    slow = src_len / sc["durata"] < 0.95
    rate = 60 if slow else 30
    frames = list(read_frames(sc["src"], sc["da"], sc["a"], rate)) if src_len * rate < 160 else None
    if frames is None:  # scena lunga: lettura in streaming lineare
        gen = read_frames(sc["src"], sc["da"], sc["a"], rate)
        last, idx = None, -1
        for i in range(n_out):
            want = min(int(i / n_out * src_len * rate), int(src_len * rate) - 1)
            while idx < want:
                nxt = next(gen, None)
                if nxt is None:
                    break
                last, idx = nxt, idx + 1
            yield last
        return
    m = len(frames)
    ramp = sc.get("ramp", 0.0)  # >0: parte veloce e rallenta (tipo "impatto")
    for i in range(n_out):
        x = i / max(1, n_out - 1)
        if ramp:
            x = (1 - ramp) * x + ramp * (1 - (1 - x) ** 2)
        yield frames[min(int(x * (m - 1)), m - 1)]


# ---------------------------------------------------------------- effetti immagine
def push(img, z, cx=0.5, cy=0.5):
    if z <= 1.0001:
        return img
    w, h = W / z, H / z
    x0 = min(max(cx * W - w / 2, 0), W - w)
    y0 = min(max(cy * H - h / 2, 0), H - h)
    return img.resize((W, H), Image.BICUBIC, box=(x0, y0, x0 + w, y0 + h))


def zoom_blur(img, amount, cx=0.5, cy=0.5, n=6):
    """Sfocatura radiale (zoom blur) per i passaggi veloci."""
    if amount < 0.004:
        return img
    acc = np.zeros((H, W, 3), np.float32)
    for k in range(n):
        acc += np.asarray(push(img, 1 + amount * k / (n - 1), cx, cy), np.float32)
    return Image.fromarray((acc / n).astype(np.uint8))


def grade(img, night=0.0):
    """Look caldo e pulito; night 0..1 porta verso la sera blu con la luce della lampada."""
    a = np.asarray(img, np.float32) / 255
    a = np.clip((a - 0.5) * 1.08 + 0.5, 0, 1)
    a = a * np.array([1.03, 1.0, 0.96])
    if night > 0:
        lum = a @ np.array([0.299, 0.587, 0.114])
        hi = np.clip((lum - 0.55) / 0.35, 0, 1)[..., None]  # le parti chiare restano accese
        dark = a * np.array([0.32, 0.38, 0.55]) * 0.85
        warm = a * np.array([1.12, 0.98, 0.78])
        nightimg = dark * (1 - hi) + warm * hi
        a = a * (1 - night) + nightimg * night
    # vignetta
    yy, xx = np.ogrid[:H, :W]
    v = ((xx - W / 2) / (W * 0.75)) ** 2 + ((yy - H / 2) / (H * 0.75)) ** 2
    a = a * (1 - 0.35 * np.clip(v, 0, 1))[..., None]
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


# ---------------------------------------------------------------- elementi ologramma
def glass(base, box, radius=46, alpha=1.0, tint=(255, 255, 255)):
    """Pannello di vetro smerigliato sopra base (RGB). Ritorna base modificata."""
    x0, y0, x1, y1 = [int(v) for v in box]
    if alpha <= 0.01 or x1 - x0 < 8 or y1 - y0 < 8:
        return base
    pad = 40
    region = base.crop((x0 - pad, y0 - pad, x1 + pad, y1 + pad)).filter(ImageFilter.GaussianBlur(26))
    region = region.crop((pad, pad, pad + x1 - x0, pad + y1 - y0))
    region = Image.blend(region, Image.new("RGB", region.size, tint), 0.16)
    mask = Image.new("L", region.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), radius, fill=int(255 * alpha))
    base.paste(region, (x0, y0), mask)
    ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle((x0, y0, x1, y1), radius, outline=(255, 255, 255, int(150 * alpha)), width=3)
    # riflesso in alto
    d.rounded_rectangle((x0 + 3, y0 + 3, x1 - 3, y0 + (y1 - y0) * 0.45), radius - 3,
                        fill=(255, 255, 255, int(18 * alpha)))
    glow = ov.filter(ImageFilter.GaussianBlur(10))
    base.paste(glow, (0, 0), glow)
    base.paste(ov, (0, 0), ov)
    return base


def text(base, xy, s, font, fill=(255, 255, 255), alpha=1.0, anchor="la", track=0):
    ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    col = fill + (int(255 * alpha),)
    if track:
        widths = [font.getlength(c) for c in s]
        total = sum(widths) + track * (len(s) - 1)
        x = xy[0] - (total / 2 if anchor[0] == "m" else 0)
        for c, w in zip(s, widths):
            d.text((x, xy[1]), c, font=font, fill=col, anchor="l" + anchor[1])
            x += w + track
    else:
        d.text(xy, s, font=font, fill=col, anchor=anchor)
    sh = ov.filter(ImageFilter.GaussianBlur(6))
    sh = Image.merge("RGBA", (*[Image.new("L", ov.size, 0)] * 3, sh.getchannel("A").point(lambda v: v // 2)))
    base.paste(sh, (0, 0), sh)
    base.paste(ov, (0, 0), ov)


def pop(t, t0, dur=0.45):
    """Animazione di entrata: (scala, alpha, offset) con piccolo rimbalzo."""
    x = (t - t0) / dur
    if x <= 0:
        return 0.0, 0.0
    if x >= 1:
        return 1.0, 1.0
    s = 1 - (1 - x) ** 3 * math.cos(x * 4.0)
    return 0.8 + 0.2 * s, min(1, x * 2)


def panel_card(base, t, el):
    """Scheda prodotto: titolo grande, sottotitolo, riga prezzo/etichetta."""
    s, a = pop(t, el["t"])
    a *= fade_out(t, el)
    if a <= 0:
        return
    cx, cy = el["x"] * W, el["y"] * H
    bw, bh = el.get("w", 0.62) * W * s, el.get("h", 0.17) * H * s
    fl = math.sin(t * 2.2) * 6  # galleggia
    box = (cx - bw / 2, cy - bh / 2 + fl, cx + bw / 2, cy + bh / 2 + fl)
    glass(base, box, alpha=a)
    if s < 0.95:
        return
    x0, y0 = box[0] + 48, box[1] + 40
    if el.get("label"):
        text(base, (x0, y0), el["label"].upper(), F(SANS_B, 26), (225, 232, 240), a, track=5)
        y0 += 52
    text(base, (x0, y0), el["title"], F(SERIF, el.get("size", 104)), (255, 255, 255), a)
    y0 += el.get("size", 104) * 1.02
    if el.get("sub"):
        text(base, (x0, y0), el["sub"], F(SERIF, 40), (235, 235, 235), a)
    if el.get("chip"):
        f = F(SANS_B, 30)
        tw = f.getlength(el["chip"])
        chip = (box[2] - tw - 100, box[1] + 36, box[2] - 40, box[1] + 92)
        ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
        ImageDraw.Draw(ov).rounded_rectangle(chip, 28, fill=(255, 255, 255, int(235 * a)))
        base.paste(ov, (0, 0), ov)
        text(base, ((chip[0] + chip[2]) / 2, (chip[1] + chip[3]) / 2), el["chip"], f, (20, 20, 22), a, anchor="mm")


def panel_dial(base, t, el):
    """Widget circolare con anello che si riempie (es. luminosita')."""
    s, a = pop(t, el["t"])
    a *= fade_out(t, el)
    if a <= 0:
        return
    cx, cy = el["x"] * W, el["y"] * H + math.sin(t * 2.0 + 1) * 6
    r = el.get("r", 0.17) * W * s
    box = (cx - r, cy - r * 1.18, cx + r, cy + r * 1.18)
    glass(base, box, radius=int(r * 0.35), alpha=a)
    if s < 0.95:
        return
    prog = ease_io((t - el["t"] - 0.3) / 1.4) * el.get("valore", 1.0)
    rr = r * 0.62
    ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    rc = (cx - rr, cy - rr - r * 0.12, cx + rr, cy + rr - r * 0.12)
    d.arc(rc, 0, 360, fill=(255, 255, 255, int(60 * a)), width=14)
    if prog > 0.002:
        d.arc(rc, -90, -90 + 360 * prog, fill=(255, 214, 150, int(255 * a)), width=14)
    g = ov.filter(ImageFilter.GaussianBlur(8))
    base.paste(g, (0, 0), g)
    base.paste(ov, (0, 0), ov)
    text(base, (cx, cy - r * 0.12), f"{int(round(prog * 100))}%", F(SANS_B, int(r * 0.34)), (255, 255, 255), a, anchor="mm")
    text(base, (cx, cy + r * 0.86), el["label"].upper(), F(SANS_B, int(r * 0.14)), (230, 230, 235), a, anchor="mm", track=4)


def panel_toggle(base, t, el):
    """Pillola con icona luna/sole e interruttore che scatta."""
    s, a = pop(t, el["t"])
    a *= fade_out(t, el)
    if a <= 0:
        return
    cx, cy = el["x"] * W, el["y"] * H + math.sin(t * 2.4 + 2) * 5
    bw, bh = el.get("w", 0.66) * W * s, 0.085 * H * s
    box = (cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2)
    glass(base, box, radius=int(bh / 2), alpha=a)
    if s < 0.95:
        return
    on = ease_out((t - el.get("scatto", el["t"] + 0.6)) / 0.25)
    ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    ix, iy, ir = box[0] + bh * 0.55, cy, bh * 0.24
    if el.get("icona", "luna") == "luna":
        d.ellipse((ix - ir, iy - ir, ix + ir, iy + ir), fill=(255, 226, 170, int(255 * a)))
        d.ellipse((ix - ir + ir * 0.6, iy - ir - ir * 0.2, ix + ir + ir * 0.6, iy + ir - ir * 0.2), fill=(0, 0, 0, 0))
    elif el.get("icona") == "batteria":
        bw2, bh2 = ir * 2.0, ir * 1.1
        d.rounded_rectangle((ix - bw2 / 2, iy - bh2 / 2, ix + bw2 / 2, iy + bh2 / 2), 5,
                            outline=(255, 226, 170, int(255 * a)), width=4)
        d.rectangle((ix + bw2 / 2 + 2, iy - bh2 * 0.2, ix + bw2 / 2 + 7, iy + bh2 * 0.2), fill=(255, 226, 170, int(255 * a)))
        fillw = (bw2 - 12) * ease_io((t - el["t"] - 0.3) / 1.0)
        d.rectangle((ix - bw2 / 2 + 6, iy - bh2 / 2 + 6, ix - bw2 / 2 + 6 + fillw, iy + bh2 / 2 - 6), fill=(255, 214, 150, int(255 * a)))
    if not el.get("interruttore", True):
        base.paste(ov, (0, 0), ov)
        text(base, (ix + ir * 2.2, cy - bh * 0.16), el["label"], F(SANS_B, int(bh * 0.25)), (255, 255, 255), a, anchor="lm")
        if el.get("sub"):
            text(base, (ix + ir * 2.2, cy + bh * 0.2), el["sub"], F(SERIF, int(bh * 0.27)), (225, 225, 230), a, anchor="lm")
        return
    # interruttore
    sw, sh = bh * 1.05, bh * 0.56
    sx1, sy0 = box[2] - bh * 0.4, cy - sh / 2
    col = tuple(int(c0 + (c1 - c0) * on) for c0, c1 in zip((120, 120, 128), (255, 196, 110)))
    d.rounded_rectangle((sx1 - sw, sy0, sx1, sy0 + sh), sh / 2, fill=col + (int(235 * a),))
    kx = sx1 - sw + sh / 2 + (sw - sh) * on
    d.ellipse((kx - sh * 0.42, cy - sh * 0.42, kx + sh * 0.42, cy + sh * 0.42), fill=(255, 255, 255, int(255 * a)))
    base.paste(ov, (0, 0), ov)
    text(base, (ix + ir * 2.2, cy - bh * 0.16), el["label"], F(SANS_B, int(bh * 0.25)), (255, 255, 255), a, anchor="lm")
    if el.get("sub"):
        text(base, (ix + ir * 2.2, cy + bh * 0.2), el["sub"], F(SERIF, int(bh * 0.27)), (225, 225, 230), a, anchor="lm")


def hud_rings(base, t, el):
    """Anelli HUD che si espandono dal punto toccato + tacche che ruotano."""
    t0 = el["t"]
    if t < t0 or t > t0 + el.get("dur", 2.0):
        return
    a = fade_out(t, el)
    cx, cy = el["x"] * W, el["y"] * H
    ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for k in range(3):  # onde
        x = (t - t0 - k * 0.22) / 0.9
        if 0 < x < 1:
            r = 40 + 320 * ease_out(x)
            d.ellipse((cx - r, cy - r * 0.42, cx + r, cy + r * 0.42), outline=(170, 225, 255, int(230 * (1 - x) * a)), width=5)
    g = ease_out((t - t0) / 0.5)
    rot = (t - t0) * 70
    for rr, w, span, sp in ((230, 6, 250, 1), (290, 3, 120, -1.6), (340, 10, 40, 0.7)):
        r = rr * g
        box = (cx - r, cy - r * 0.42, cx + r, cy + r * 0.42)
        st = rot * sp
        d.arc(box, st, st + span, fill=(190, 235, 255, int(210 * a)), width=w)
    d.ellipse((cx - 26, cy - 11, cx + 26, cy + 11), fill=(220, 245, 255, int(200 * a * g)))
    gl = ov.filter(ImageFilter.GaussianBlur(12))
    base.paste(gl, (0, 0), gl)
    base.paste(ov, (0, 0), ov)
    if el.get("label") and t > t0 + 0.4:
        la = min(1, (t - t0 - 0.4) / 0.3) * a
        text(base, (cx, cy - 300 * 0.42 - 70), el["label"].upper(), F(SANS_B, 34), (220, 242, 255), la, anchor="mm", track=8)


def fade_out(t, el):
    if "fine" not in el:
        return 1.0
    return max(0.0, min(1.0, (el["fine"] - t) / 0.3))


ELEM = {"scheda": panel_card, "anello": panel_dial, "interruttore": panel_toggle, "hud": hud_rings}


# ---------------------------------------------------------------- finale
def end_frames(fin):
    n = int(round(fin["durata"] * FPS))
    logo = Image.open(fin["logo_png"]).convert("RGBA").resize((W, H))
    small = F(SERIF, 34)
    for i in range(n):
        t = i / FPS
        a1 = min(t / 1.0, 1)
        a2 = max(0, min((t - 0.8) / 0.8, 1))
        img = Image.new("RGB", (W, H), (8, 7, 6))
        s = 1.05 - 0.05 * ease_out(t / fin["durata"])
        lw, lh = int(W * s), int(H * s)
        lg = logo.resize((lw, lh), Image.LANCZOS)
        lg.putalpha(lg.getchannel("A").point(lambda v: int(v * a1)))
        img.paste(lg, ((W - lw) // 2, (H - lh) // 2), lg)
        if fin.get("sito"):
            text(img, (W / 2, H * 0.82), fin["sito"], small, (200, 188, 170), a2, anchor="mm", track=6)
        yield img


# ---------------------------------------------------------------- main
def main():
    pj = json.load(open(sys.argv[1]))
    os.chdir(os.path.dirname(os.path.abspath(sys.argv[1])))
    tmp = tempfile.mkdtemp(prefix="olo_", dir=".")
    video = os.path.join(tmp, "v.mp4")
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                            "-vf", "noise=alls=4:allf=t,format=yuv420p",
                            "-c:v", "libx264", "-preset", "medium", "-crf", "17", video],
                           stdin=subprocess.PIPE)
    TR = pj.get("passaggio", 0.18)  # durata zoom-blur a cavallo dei tagli
    scene = pj["scene"]
    t_glob, cuts = 0.0, []
    for si, sc in enumerate(scene):
        n = int(round(sc["durata"] * FPS))
        z0, z1 = sc.get("zoom", [1.0, 1.08])
        cx, cy = sc.get("centro", [0.5, 0.5])
        for i, fr in enumerate(shot_frames(sc)):
            t = i / FPS
            x = i / max(1, n - 1)
            z = z0 + (z1 - z0) * (ease_out(x) if sc.get("ramp") else ease_io(x))
            img = push(Image.fromarray(fr), z, cx, cy)
            nt = sc.get("notte")
            night = ease_io((t - nt[0]) / (nt[1] - nt[0])) if nt else 0.0
            img = grade(img, night)
            # zoom blur in ingresso / in uscita
            if si > 0 and t < TR:
                img = zoom_blur(img, 0.22 * (1 - t / TR) ** 2, cx, cy)
            if si < len(scene) - 1 and sc["durata"] - t < TR and not scene[si + 1].get("lampo"):
                img = zoom_blur(img, 0.22 * (1 - (sc["durata"] - t) / TR) ** 2, cx, cy)
            for el in sc.get("ologrammi", []):
                ELEM[el["tipo"]](img, t, el)
            # lampo bianco all'inizio della scena se richiesto
            if sc.get("lampo") and t < 0.35:
                img = Image.blend(img, Image.new("RGB", (W, H), (255, 250, 240)), 0.85 * (1 - t / 0.35) ** 2)
            # sfuma al nero alla fine dell'ultima scena
            if si == len(scene) - 1 and sc["durata"] - t < 0.6:
                img = Image.blend(img, Image.new("RGB", (W, H), (8, 7, 6)), 1 - (sc["durata"] - t) / 0.6)
            enc.stdin.write(img.tobytes())
        cuts.append((t_glob, sc))
        t_glob += n / FPS
    fin = pj.get("finale")
    if fin:
        for img in end_frames(fin):
            enc.stdin.write(img.tobytes())
        t_glob += int(round(fin["durata"] * FPS)) / FPS
    enc.stdin.close()
    enc.wait()

    # ---- audio: musica + whoosh sui tagli + "blip" quando appaiono gli ologrammi
    sr = 48000
    total = t_glob
    fx = np.zeros(int(total * sr) + sr, np.float32)
    rng = np.random.default_rng(3)

    def add(sig, at, vol):
        i = int(at * sr)
        j = min(len(fx), i + len(sig))
        if 0 <= i < len(fx):
            fx[i:j] += sig[: j - i] * vol

    def whoosh(d=0.45):
        n = int(d * sr)
        noise = rng.standard_normal(n).astype(np.float32)
        env = np.sin(np.linspace(0, np.pi, n)) ** 2
        # filtro passa-banda che sale
        out, lp = np.zeros(n, np.float32), 0.0
        for k in range(n):
            c = 0.02 + 0.25 * k / n
            lp += c * (noise[k] - lp)
            out[k] = lp
        return out * env * 2.2

    def blip(f0=1400, d=0.12):
        tt = np.arange(int(d * sr)) / sr
        return (np.sin(2 * np.pi * f0 * tt) * 0.5 + np.sin(2 * np.pi * f0 * 1.5 * tt) * 0.25) * np.exp(-tt * 38)

    def boom(d=0.7):
        tt = np.arange(int(d * sr)) / sr
        return np.sin(2 * np.pi * (55 * np.exp(-tt * 3)) * tt) * np.exp(-tt * 5) * 1.2

    for k, (t0, sc) in enumerate(cuts):
        if k == 0:
            add(boom(), 0.02, 0.8)
            continue
        add(whoosh(), t0 - 0.25, 0.55)
        if sc.get("lampo"):
            add(boom(), t0, 0.6)
        for el in sc.get("ologrammi", []):
            add(blip(1600 if el["tipo"] != "hud" else 900), t0 + el["t"], 0.35)
            if el["tipo"] == "interruttore":
                add(blip(2200, 0.06), t0 + el.get("scatto", el["t"] + 0.6), 0.4)
    fxpath = os.path.join(tmp, "fx.wav")
    import wave
    with wave.open(fxpath, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(fx, -1, 1) * 32767).astype(np.int16).tobytes())
    m0 = pj.get("musica_da", 0.0)
    af = (f"[1:a]atrim={m0}:{m0 + total},asetpts=N/SR/TB,afade=t=out:st={total - 1.8}:d=1.8,volume=0.9[m];"
          f"[2:a]volume={pj.get('volume_effetti', 0.6)}[f];[m][f]amix=inputs=2:normalize=0,alimiter=limit=0.95,"
          f"loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video, "-i", pj["musica"], "-i", fxpath,
                    "-filter_complex", af, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", "-movflags", "+faststart",
                    pj["out"]], check=True)
    subprocess.run(["rm", "-rf", tmp])
    print(f"Fatto: {pj['out']} ({total:.1f}s)")


if __name__ == "__main__":
    main()
