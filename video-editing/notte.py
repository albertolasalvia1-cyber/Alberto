#!/usr/bin/env python3
"""Effetto "giorno per notte" su un primo piano di lampada accesa.

Scurisce la scena verso un blu notte, toglie il sole, aggiunge stelle tenui,
e ricostruisce la luce della lampada: l'anello luminoso sotto il paralume
(trovato da solo in ogni fotogramma come la macchia chiara piu' in alto),
un alone caldo e una pozza di luce sul tavolo sotto la base.

Uso: python3 notte.py input.mp4 da a output.mp4 [--zona-buia x0,y0,x1,y1]
  --zona-buia: rettangolo (frazioni 0-1) da scurire di piu' (es. un filo da nascondere)
"""
import argparse, subprocess
import numpy as np
from PIL import Image, ImageFilter

ap = argparse.ArgumentParser()
ap.add_argument("src"); ap.add_argument("da", type=float); ap.add_argument("a", type=float); ap.add_argument("out")
ap.add_argument("--zona-buia", default=None)
ap.add_argument("--orizzonte", type=float, default=0.45, help="altezza (0-1) dove finisce il cielo")
ap.add_argument("--transizione", type=float, default=0.0, help="secondi iniziali in cui passa da giorno a notte")
args = ap.parse_args()

probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", args.src], capture_output=True, text=True).stdout.strip().split(",")
w, h = int(probe[0]), int(probe[1])
W, H, FPS = 1080, 1920, 30
dec = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", str(args.da), "-to", str(args.a), "-i", args.src,
                        "-vf", "fps=30", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", "30",
                        "-i", "-", "-vf", f"scale={W}:{H}:flags=lanczos,noise=alls=4:allf=t,format=yuv420p",
                        "-c:v", "libx264", "-crf", "15", "-preset", "fast", args.out], stdin=subprocess.PIPE)
yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
rng = np.random.default_rng(5)
stars = np.zeros((h, w), np.float32)
for _ in range(90):
    sx, sy = rng.integers(0, w), rng.integers(0, int(h * 0.30))
    stars[sy, sx] = rng.uniform(0.25, 0.8)
stars = np.asarray(Image.fromarray((stars * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8)), np.float32) / 255 * 3
zb = [float(v) for v in args.zona_buia.split(",")] if args.zona_buia else None
prev = None
i = 0
while True:
    b = dec.stdout.read(w * h * 3)
    if len(b) < w * h * 3:
        break
    a = np.frombuffer(b, np.uint8).reshape(h, w, 3).astype(np.float32) / 255
    lum = a @ np.array([0.299, 0.587, 0.114], np.float32)
    # trova anello luminoso del paralume: pixel molto chiari nella parte alta (sopra il sole)
    br = lum > 0.9
    ys, xs = np.nonzero(br)
    if len(ys):
        order = np.sort(np.unique(ys))
        gaps = np.diff(order)
        cut = order[np.argmax(gaps)] if len(gaps) and gaps.max() > 40 else order[-1]
        sel = ys <= cut
        sy, sx = ys[sel].mean(), xs[sel].mean()
        rw = xs[sel].max() - xs[sel].min()
        pos = np.array([sx, sy, rw])
        prev = pos if prev is None else prev * 0.7 + pos * 0.3  # morbido
    cx, cy, rw = prev
    ring = (br & (yy <= cy + rw * 0.25) & (np.abs(xx - cx) < rw * 0.7)).astype(np.float32)
    ring = np.asarray(Image.fromarray((ring * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2)), np.float32) / 255
    # notte: scuro e blu, cielo con gradiente
    night = a * np.array([0.16, 0.19, 0.30], np.float32)
    sky = np.clip(1 - yy / (h * 0.42), 0, 1)[..., None]
    night = night * (1 - sky * 0.6) + sky * 0.6 * np.array([0.02, 0.035, 0.09]) + stars[..., None] * np.array([0.8, 0.85, 1.0]) * sky
    # luce della lampada: alone + luce che scende sugli steli e sulla base + pozza sul tavolo
    d_shade = ((xx - cx) / (rw * 1.1)) ** 2 + ((yy - cy) / (rw * 0.55)) ** 2
    halo = np.exp(-d_shade * 1.2)
    base_y = cy + rw * 3.35
    d_cone = ((xx - cx) / (rw * (0.45 + 0.5 * np.clip((yy - cy) / (base_y - cy), 0, 1)))) ** 2
    cone = np.exp(-d_cone) * np.clip((yy - cy) / (rw * 0.3), 0, 1) * np.clip(1 - (yy - base_y) / (rw * 0.9), 0, 1)
    d_pool = ((xx - cx) / (rw * 1.5)) ** 2 + ((yy - base_y - rw * 0.15) / (rw * 0.45)) ** 2
    pool = np.exp(-d_pool * 1.3)
    warm = np.array([1.0, 0.72, 0.42], np.float32)
    # sorgente per la luce: nel cielo tengo solo i dettagli sottili (steli), non il sole
    g8 = Image.fromarray((lum * 255).astype(np.uint8))
    blur = np.asarray(g8.filter(ImageFilter.GaussianBlur(5)), np.float32) / 255
    hp = np.clip(lum - blur, 0, 1)[..., None] * np.array([3.0, 2.8, 2.5], np.float32)
    hor = h * args.orizzonte
    skym = np.clip((hor - yy) / 40, 0, 1)[..., None]
    # sole: macchia chiara sotto il paralume e sopra l'orizzonte -> spento
    sunm = ((lum > 0.86) & (yy > cy + rw * 0.4) & (yy < hor) & (np.abs(xx - cx) < rw * 0.8)).astype(np.float32)
    sunm = np.asarray(Image.fromarray((sunm * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(9)), np.float32) / 255
    sunm = np.clip(sunm * 3, 0, 1)[..., None]
    src = a * (1 - skym) + hp * skym
    lit = src * (cone * 1.15 + pool * 1.0)[..., None] * warm
    out = night + lit + halo[..., None] * warm * 0.35 + (cone * 0.10)[..., None] * warm * skym
    # riempi il punto del sole con i colori intorno (inpaint per sfocatura normalizzata)
    keep = 1 - sunm[..., 0]
    def gb(x, r):
        return np.asarray(Image.fromarray(np.clip(x * 255, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(r)), np.float32) / 255
    num = np.stack([gb(out[..., c] * keep, 28) for c in range(3)], -1)
    den = gb(keep, 28)[..., None] + 1e-3
    out = out * keep[..., None] + np.clip(num / den, 0, 1) * sunm
    # gli steli restano sopra
    out = np.maximum(out, hp * sunm * np.array([1.0, 0.8, 0.6]) * 0.0 + out * 0)
    out = out * (1 - ring[..., None]) + ring[..., None] * np.array([1.0, 0.93, 0.80])
    if zb:
        m = ((xx > zb[0] * w) & (xx < zb[2] * w) & (yy > zb[1] * h) & (yy < zb[3] * h)).astype(np.float32)
        m = np.asarray(Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(25)), np.float32) / 255
        out = out * (1 - 0.85 * m[..., None])
    # vignetta
    v = ((xx - w / 2) / (w * 0.7)) ** 2 + ((yy - h / 2) / (h * 0.7)) ** 2
    out = out * (1 - 0.5 * np.clip(v, 0, 1))[..., None]
    if args.transizione > 0:
        k = min(1.0, (i / 30) / args.transizione)
        k = k * k * (3 - 2 * k)
        out = a * (1 - k) + out * k
    enc.stdin.write((np.clip(out, 0, 1) * 255).astype(np.uint8).tobytes())
    i += 1
enc.stdin.close(); enc.wait(); dec.wait()
print("fatto", args.out, i, "fotogrammi")
