#!/usr/bin/env python3
"""Montaggio "da cinema" per prodotti di design (luce, arredo, lusso).

- legge clip iPhone HDR (HLG / Dolby Vision) e le converte in SDR (tonemap)
- per ogni scena: ritaglio dal 4K, velocita' / slow-motion, push-in morbido
- look: color grading cinema (ombre fredde, luci calde), bloom, flare anamorfico
  orizzontale sulle luci, vignetta, grana; "riflettore" per isolare il prodotto
- testi eleganti (serif sottile spaziato, entrata sfocata->nitida)
- apertura "palpebra", lampi caldi, rack-focus
- colonna sonora sintetizzata (pad, note di piano, battito, riser, impatto)
  sincronizzata sui tagli; poi loudness -14 LUFS

Uso:  python3 cinema.py progetto.json
"""
import json, math, os, subprocess, sys, tempfile, wave
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1080, 1920, 30
HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
F = lambda n, s: ImageFont.truetype(os.path.join(FONTS, n), s)
TONEMAP = ("zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,"
           "tonemap=mobius:desat=0:param=0.3,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def eo(x):
    x = max(0.0, min(1.0, x)); return 1 - (1 - x) ** 3


def eio(x):
    x = max(0.0, min(1.0, x)); return 3 * x * x - 2 * x ** 3


# ------------------------------------------------------------------ lettura
def is_hdr(src):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=color_transfer", "-of", "csv=p=0", src], capture_output=True, text=True).stdout
    return any(k in out for k in ("arib-std-b67", "smpte2084"))


def read_shot(sc):
    """Tutti i fotogrammi della scena gia' a 1080x1920 (lista numpy), con ritardo/accelerazione."""
    n_out = int(round(sc["durata"] * FPS))
    da, a = sc["da"], sc["a"]
    speed = (a - da) / sc["durata"]
    vf = []
    if is_hdr(sc["src"]):
        vf.append(TONEMAP)
    if "crop" in sc:  # [x, y, larghezza] normalizzati sul fotogramma verticale; altezza = 16/9 larghezza
        x, y, w = sc["crop"]
        vf.append(f"crop=iw*{w}:iw*{w}*16/9:iw*{x}:ih*{y}")
    vf.append(f"scale={W}:{H}:flags=lanczos,setsar=1")
    rate = 30
    if speed < 0.9:
        rate = 60 if speed >= 0.5 else 90
        vf.append(f"minterpolate=fps={rate}:mi_mode=mci:mc_mode=aobmc:vsbmc=1")
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{da:.3f}", "-to", f"{a:.3f}", "-i", sc["src"],
                          "-vf", ",".join(vf), "-r", str(rate), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         stdout=subprocess.PIPE)
    frames, n = [], W * H * 3
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        frames.append(np.frombuffer(b, np.uint8).reshape(H, W, 3))
    p.wait()
    m = len(frames)
    out = []
    for i in range(n_out):
        x = i / max(1, n_out - 1)
        r = sc.get("ramp", 0)  # >0 parte veloce e frena
        if r:
            x = (1 - r) * x + r * (1 - (1 - x) ** 2)
        out.append(frames[min(int(round(x * (m - 1))), m - 1)])
    return out


# ------------------------------------------------------------------ look
YY, XX = np.mgrid[0:H, 0:W].astype(np.float32)
VIGN = 1 - 0.42 * np.clip(((XX - W / 2) / (W * 0.72)) ** 2 + ((YY - H / 2) / (H * 0.70)) ** 2, 0, 1)


def look(fr, sc, t):
    a = fr.astype(np.float32) / 255
    g = sc.get("look", {})
    # esposizione / contrasto a S
    a = np.clip(a * g.get("esposizione", 1.0), 0, 1)
    c = g.get("contrasto", 1.12)
    a = np.clip(0.5 + (a - 0.5) * c, 0, 1)
    a = a * a * (3 - 2 * a) * 0.35 + a * 0.65
    lum = a @ np.array([0.299, 0.587, 0.114], np.float32)
    # saturazione
    s = g.get("saturazione", 0.88)
    a = lum[..., None] + (a - lum[..., None]) * s
    # split-tone: ombre fredde, luci calde
    sh = (1 - lum)[..., None] ** 2
    hi = lum[..., None] ** 2
    a = a + sh * np.array([-0.035, 0.0, 0.03]) * 1.0 + hi * np.array([0.04, 0.012, -0.035])
    # riflettore (isola il prodotto nel buio = "cambio di location")
    sp = sc.get("riflettore")
    if sp:
        k = eio((t - sp.get("da", 0)) / sp.get("in", 0.8)) * sp.get("forza", 0.85)
        cx, cy, rx, ry = sp["x"] * W, sp["y"] * H, sp["rx"] * W, sp["ry"] * H
        d = ((XX - cx) / rx) ** 2 + ((YY - cy) / ry) ** 2
        mask = np.clip(1 - (d - 0.6) / 1.4, 0, 1) ** 1.5
        dark = a * np.array([0.10, 0.11, 0.15])
        a = a * (1 - k) + (a * mask[..., None] + dark * (1 - mask[..., None])) * k
    a = np.clip(a, 0, 1)
    img = Image.fromarray((a * 255).astype(np.uint8))
    # bloom + flare anamorfico (calcolati in piccolo)
    bl = g.get("bloom", 0.35)
    fl = g.get("flare", 0.25)
    if bl or fl:
        small = img.resize((W // 4, H // 4), Image.BILINEAR)
        sa = np.asarray(small, np.float32) / 255
        sl = sa @ np.array([0.299, 0.587, 0.114], np.float32)
        thr = g.get("soglia", 0.78)
        hl = (sa * np.clip((sl - thr) / (1 - thr), 0, 1)[..., None] * 255).astype(np.uint8)
        hli = Image.fromarray(hl)
        add = np.zeros((H, W, 3), np.float32)
        if bl:
            b = hli.filter(ImageFilter.GaussianBlur(9)).resize((W, H), Image.BILINEAR)
            add += np.asarray(b, np.float32) / 255 * bl
        if fl:
            st = hli.resize((6, H // 4), Image.BILINEAR).resize((W, H // 4), Image.BILINEAR)
            st = st.filter(ImageFilter.GaussianBlur(2)).resize((W, H), Image.BILINEAR)
            sa2 = np.asarray(st, np.float32) / 255
            sa2 = sa2.mean(axis=2, keepdims=True) * np.array([0.75, 0.85, 1.0])  # striscia azzurrina
            add += sa2 * fl * 3.0
        a = np.asarray(img, np.float32) / 255
        a = 1 - (1 - a) * (1 - np.clip(add, 0, 1))  # screen
    else:
        a = np.asarray(img, np.float32) / 255
    a = a * VIGN[..., None]
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


def push(img, z, cx=0.5, cy=0.5):
    if abs(z - 1) < 1e-4:
        return img
    w, h = W / z, H / z
    x0 = min(max(cx * W - w / 2, 0), W - w)
    y0 = min(max(cy * H - h / 2, 0), H - h)
    return img.resize((W, H), Image.BICUBIC, box=(x0, y0, x0 + w, y0 + h))


def zoom_blur(img, amount, cx=0.5, cy=0.5, n=6):
    if amount < 0.004:
        return img
    acc = np.zeros((H, W, 3), np.float32)
    for k in range(n):
        acc += np.asarray(push(img, 1 + amount * k / (n - 1), cx, cy), np.float32)
    return Image.fromarray((acc / n).astype(np.uint8))


# ------------------------------------------------------------------ testi
def tracked_text(base, y, s, font, alpha, blur, track, color=(246, 238, 226), shift=0.0):
    if alpha <= 0.01:
        return
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    widths = [font.getlength(c) for c in s]
    total = sum(widths) + track * (len(s) - 1)
    x = W / 2 - total / 2
    for c, w in zip(s, widths):
        d.text((x, y + shift), c, font=font, fill=color + (int(255 * alpha),), anchor="lm")
        x += w + track
    if blur > 0.3:
        lay = lay.filter(ImageFilter.GaussianBlur(blur))
    # ombra morbida per leggibilita'
    sh = lay.filter(ImageFilter.GaussianBlur(14))
    sh = Image.merge("RGBA", (*[Image.new("L", (W, H), 0)] * 3, sh.getchannel("A").point(lambda v: int(v * 0.6))))
    base.paste(sh, (0, 0), sh)
    base.paste(lay, (0, 0), lay)


def draw_texts(img, sc, t):
    for tx in sc.get("testi", []):
        t0, t1 = tx["t"], tx.get("fine", sc["durata"] + 1)
        if t < t0 or t > t1:
            continue
        x_in = (t - t0) / 0.7
        x_out = (t1 - t) / 0.35
        a = min(eo(x_in), eo(x_out) if t1 <= sc["durata"] else 1)
        blur = 10 * (1 - eo(x_in))
        track = tx.get("spazio", 10) + 8 * (1 - eo(x_in))
        y = tx.get("y", 0.80) * H
        # velo scuro morbido dietro al testo (leggibile anche sul muro bianco)
        band = np.exp(-((YY[:, :1] - y - 20) / (H * 0.09)) ** 2) * 0.38 * a
        arr = np.asarray(img, np.float32) * (1 - band[..., None])
        img.paste(Image.fromarray(arr.astype(np.uint8)))
        font = F(tx.get("font", "CormorantGaramond-Light.ttf"), tx.get("size", 66))
        tracked_text(img, y, tx["testo"], font, a, blur, track, shift=12 * (1 - eo(x_in)))
        if tx.get("sotto"):
            f2 = F("CormorantGaramond-Regular.ttf", tx.get("size_sotto", 30))
            a2 = min(eo((t - t0 - 0.35) / 0.7), a)
            tracked_text(img, y + tx.get("size", 66) * 0.95, tx["sotto"].upper(), f2, a2, 0, 9)


# ------------------------------------------------------------------ finale
def end_frames(fin):
    n = int(round(fin["durata"] * FPS))
    logo = Image.open(fin["logo_png"]).convert("RGBA").resize((W, H))
    small = F("CormorantGaramond-Regular.ttf", 34)
    for i in range(n):
        t = i / FPS
        a1 = eo(t / 1.3)
        img = Image.new("RGB", (W, H), (7, 6, 5))
        # alone caldo dietro il logo
        glow = np.exp(-(((XX - W / 2) / (W * 0.55)) ** 2 + ((YY - H * 0.43) / (H * 0.18)) ** 2))
        arr = np.asarray(img, np.float32) + glow[..., None] * np.array([38, 28, 16]) * a1
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        s = 1.06 - 0.06 * eo(t / fin["durata"])
        lw, lh = int(W * s), int(H * s)
        lg = logo.resize((lw, lh), Image.LANCZOS)
        if t < 1.0:
            lg = lg.filter(ImageFilter.GaussianBlur(8 * (1 - eo(t / 1.0))))
        lg.putalpha(lg.getchannel("A").point(lambda v: int(v * a1)))
        img.paste(lg, ((W - lw) // 2, (H - lh) // 2), lg)
        if fin.get("sito"):
            tracked_text(img, H * 0.84, fin["sito"], small, eo((t - 1.0) / 0.8) * 0.85, 0, 7, (205, 192, 172))
        yield img


# ------------------------------------------------------------------ musica
SR = 48000


def note_hz(n):
    names = {"C": -9, "C#": -8, "D": -7, "D#": -6, "E": -5, "F": -4, "F#": -3, "G": -2, "G#": -1, "A": 0, "A#": 1, "B": 2}
    return 440 * 2 ** ((names[n[:-1]] + (int(n[-1]) - 4) * 12) / 12)


def onepole(x, c):
    y = np.empty_like(x); acc = 0.0
    # filtro passa-basso veloce a blocchi
    from itertools import accumulate
    for i in range(len(x)):
        acc += c * (x[i] - acc); y[i] = acc
    return y


def lowpass(x, cutoff):
    """Passa-basso via FFT (morbido)."""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    X *= 1 / np.sqrt(1 + (f / cutoff) ** 4)
    return np.fft.irfft(X, len(x)).astype(np.float32)


def reverb(x, secs=2.8, wet=0.35, seed=1):
    rng = np.random.default_rng(seed)
    n = int(secs * SR)
    ir = rng.standard_normal(n).astype(np.float32) * np.exp(-np.arange(n) / (SR * secs / 6.5))
    ir = lowpass(ir, 5000)
    ir /= np.sqrt((ir ** 2).sum())
    L = len(x) + n
    nfft = 1 << (L - 1).bit_length()
    y = np.fft.irfft(np.fft.rfft(x, nfft) * np.fft.rfft(ir, nfft), nfft)[: len(x)].astype(np.float32)
    return x * (1 - wet) + y * wet * 2.2


def score(total, cues, bpm=84):
    """cues: dict con tempi (s): inizio_battito, riser_fino, impatto, logo, tagli[]"""
    n = int((total + 0.5) * SR)
    tt = np.arange(n) / SR
    rng = np.random.default_rng(7)
    out = np.zeros(n, np.float32)
    beat = 60 / bpm
    # --- pad: accordi che cambiano ogni 4 battiti
    chords = [["D2", "A2", "F#3", "C#4", "E4"], ["B1", "F#2", "D3", "A3", "C#4"],
              ["G1", "D2", "B2", "F#3", "C#4"], ["A1", "E2", "C#3", "B3", "E4"]]
    pad = np.zeros(n, np.float32)
    seg = 4 * beat
    for k in range(int(total / seg) + 2):
        ch = chords[k % 4]
        s0, s1 = int(k * seg * SR), min(n, int((k + 1) * seg * SR + 0.6 * SR))
        if s0 >= n:
            break
        tl = np.arange(s1 - s0) / SR
        env = np.clip(tl / 1.2, 0, 1) * np.clip((tl[-1] - tl) / 0.8, 0, 1)
        sig = np.zeros(s1 - s0, np.float32)
        for nt in ch:
            f0 = note_hz(nt)
            for det in (-0.12, 0.12):
                ph = rng.uniform(0, 6.28)
                for h in range(1, 6):
                    sig += np.sin(2 * np.pi * f0 * (1 + det / 100) * h * tl + ph * h) / (h ** 1.6)
        pad[s0:s1] += sig * env * 0.035
    pad = lowpass(pad, 1400)
    # volume pad: sale piano, cala prima dell'impatto
    pv = np.clip(tt / 2.5, 0.25, 1.0)
    out += pad * pv
    # --- drone basso
    out += (np.sin(2 * np.pi * note_hz("D1") * tt) * 0.16 + np.sin(2 * np.pi * note_hz("A1") * tt) * 0.06) * np.clip(tt / 3, 0, 1)
    # --- piano: arpeggio sparso
    arp = ["F#4", "A4", "C#5", "E5", "D5", "A4", "B4", "F#4"]
    k = 0
    tp = cues.get("piano_da", 0.4)
    while tp < cues["impatto"] - 0.4:
        f0 = note_hz(arp[k % len(arp)])
        s0 = int(tp * SR); L = int(2.5 * SR); s1 = min(n, s0 + L)
        tl = np.arange(s1 - s0) / SR
        sig = (np.sin(2 * np.pi * f0 * tl) + 0.35 * np.sin(4 * np.pi * f0 * tl) * np.exp(-tl * 3)
               + 0.12 * np.sin(6 * np.pi * f0 * tl) * np.exp(-tl * 6))
        out[s0:s1] += sig * np.exp(-tl * 2.2) * np.clip(tl / 0.004, 0, 1) * 0.10
        tp += beat * (1 if k % 4 != 3 else 2)
        k += 1
    # --- battito (kick morbido) dal momento indicato fino all'impatto
    tb = cues["battito_da"]
    while tb < cues["riser_fino"] - 0.05:
        s0 = int(tb * SR); L = int(0.5 * SR); s1 = min(n, s0 + L)
        tl = np.arange(s1 - s0) / SR
        f = 48 + 70 * np.exp(-tl * 30)
        out[s0:s1] += np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tl * 7) * 0.55
        tb += beat
    # --- riser: rumore filtrato che sale prima dell'impatto
    r0, r1 = cues["riser_fino"] - 2.2, cues["riser_fino"]
    s0, s1 = int(r0 * SR), int(r1 * SR)
    tl = np.linspace(0, 1, s1 - s0)
    noise = rng.standard_normal(s1 - s0).astype(np.float32)
    ris = np.zeros_like(noise); acc = 0.0
    cs = 0.01 + 0.3 * tl ** 2
    for i in range(len(noise)):
        acc += cs[i] * (noise[i] - acc); ris[i] = acc
    out[s0:s1] += ris * tl ** 2 * 0.9
    sw = np.sin(2 * np.pi * np.cumsum(200 + 1400 * tl ** 2) / SR) * tl ** 3 * 0.06
    out[s0:s1] += sw
    # --- silenzio (vuoto d'aria) tra riser e impatto
    g0, g1 = int(cues["riser_fino"] * SR), int(cues["impatto"] * SR)
    out[g0:g1] *= 0.15
    # --- impatto "braam" + sub
    s0 = int(cues["impatto"] * SR); L = int(3.5 * SR); s1 = min(n, s0 + L)
    tl = np.arange(s1 - s0) / SR
    br = np.zeros(s1 - s0, np.float32)
    for f0 in (note_hz("D1"), note_hz("A1"), note_hz("D2"), note_hz("F#2")):
        for h in range(1, 9):
            br += np.sin(2 * np.pi * f0 * h * tl * (1 + 0.002 * h)) / h
    br = lowpass(br, 700) * np.exp(-tl * 1.1) * np.clip(tl / 0.02, 0, 1) * 0.12
    sub = np.sin(2 * np.pi * np.cumsum(38 + 60 * np.exp(-tl * 8)) / SR) * np.exp(-tl * 2.5) * 0.7
    out[s0:s1] += br + sub
    # --- tagli: piccoli whoosh d'aria
    for tc in cues.get("whoosh", []):
        L = int(0.5 * SR); s0 = int((tc - 0.3) * SR); s1 = min(n, s0 + L)
        if s0 < 0:
            continue
        tl = np.linspace(0, 1, s1 - s0)
        nz = lowpass(rng.standard_normal(s1 - s0).astype(np.float32), 2500)
        out[s0:s1] += nz * np.sin(np.pi * tl) ** 3 * 0.25
    # --- logo: nota bassa di piano + scintillio
    tl0 = cues["logo"]
    s0 = int(tl0 * SR); s1 = min(n, s0 + int(4 * SR))
    tl = np.arange(s1 - s0) / SR
    for f0, v in ((note_hz("D3"), 0.16), (note_hz("A3"), 0.08), (note_hz("D5"), 0.04), (note_hz("F#5"), 0.03)):
        out[s0:s1] += np.sin(2 * np.pi * f0 * tl) * np.exp(-tl * 1.4) * v
    # coda: dissolve
    fade = np.clip((total - tt) / 1.5, 0, 1)
    out *= fade
    out = reverb(out, 3.2, 0.32)
    out /= max(1e-6, np.abs(out).max()) / 0.9
    return out


def write_wav(path, x):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


# ------------------------------------------------------------------ main
def main():
    pj = json.load(open(sys.argv[1]))
    os.chdir(os.path.dirname(os.path.abspath(sys.argv[1])))
    tmp = tempfile.mkdtemp(prefix="cine_", dir=".")
    video = os.path.join(tmp, "v.mp4")
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-vf", "noise=alls=5:allf=t,format=yuv420p",
                            "-c:v", "libx264", "-preset", "medium", "-crf", "17", video], stdin=subprocess.PIPE)
    scene = pj["scene"]
    t_glob, starts = 0.0, []
    for si, sc in enumerate(scene):
        frames = read_shot(sc)
        n = len(frames)
        z0, z1 = sc.get("zoom", [1.0, 1.06])
        cx, cy = sc.get("centro", [0.5, 0.5])
        starts.append(t_glob)
        for i, fr in enumerate(frames):
            t = i / FPS
            x = i / max(1, n - 1)
            img = look(fr, sc, t)
            img = push(img, z0 + (z1 - z0) * (eo(x) if sc.get("ramp") else eio(x)), cx, cy)
            if sc.get("fuoco") and t < sc["fuoco"]:  # rack focus: da sfocato a nitido
                img = img.filter(ImageFilter.GaussianBlur(14 * (1 - eio(t / sc["fuoco"]))))
            if sc.get("whip_in") and t < 0.2:
                img = zoom_blur(img, 0.25 * (1 - t / 0.2) ** 2, cx, cy)
            if sc.get("whip_out") and sc["durata"] - t < 0.2:
                img = zoom_blur(img, 0.25 * (1 - (sc["durata"] - t) / 0.2) ** 2, cx, cy)
            draw_texts(img, sc, t)
            if sc.get("palpebra"):  # apertura a fessura dal nero
                o = eio((t - 0.15) / sc["palpebra"])
                gap = int(H / 2 * o)
                d = ImageDraw.Draw(img)
                d.rectangle((0, 0, W, H / 2 - gap), fill=(0, 0, 0))
                d.rectangle((0, H / 2 + gap, W, H), fill=(0, 0, 0))
            if sc.get("lampo") and t < 0.4:
                img = Image.blend(img, Image.new("RGB", (W, H), (255, 236, 205)), 0.9 * (1 - t / 0.4) ** 2)
            if sc.get("al_nero") and sc["durata"] - t < sc["al_nero"]:
                img = Image.blend(img, Image.new("RGB", (W, H), (7, 6, 5)), 1 - (sc["durata"] - t) / sc["al_nero"])
            enc.stdin.write(img.tobytes())
        t_glob += n / FPS
        print(f"  scena {si + 1}/{len(scene)} ok", flush=True)
    fin = pj.get("finale")
    t_logo = t_glob
    if fin:
        for img in end_frames(fin):
            enc.stdin.write(img.tobytes())
        t_glob += int(round(fin["durata"] * FPS)) / FPS
    enc.stdin.close(); enc.wait()

    cues = dict(pj.get("musica", {}))
    # i riferimenti "scena:N" diventano l'inizio della scena N (1 = prima)
    for k, v in list(cues.items()):
        if isinstance(v, str) and v.startswith("scena:"):
            cues[k] = starts[int(v.split(":")[1]) - 1]
        elif isinstance(v, list):
            cues[k] = [starts[int(s.split(":")[1]) - 1] if isinstance(s, str) else s for s in v]
    cues["logo"] = t_logo
    cues.setdefault("riser_fino", cues["impatto"] - 0.15)
    audio = score(t_glob, cues, pj.get("bpm", 84))
    wav = os.path.join(tmp, "a.wav")
    write_wav(wav, audio)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video, "-i", wav, "-filter_complex",
                    "[1:a]loudnorm=I=-14:TP=-1.5:LRA=11,aformat=channel_layouts=stereo[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                    "-shortest", "-movflags", "+faststart", pj["out"]], check=True)
    subprocess.run(["rm", "-rf", tmp])
    print(f"Fatto: {pj['out']} ({t_glob:.1f}s)")


if __name__ == "__main__":
    main()
