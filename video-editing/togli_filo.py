#!/usr/bin/env python3
"""Toglie un filo sottile (cavo) che parte dalla base di una lampada, fotogramma per fotogramma.

La base viene seguita con template matching (la camera si muove); nella zona
indicata rispetto alla base si cercano le linee sottili piu' scure della tovaglia
(black-hat morfologico) e si cancellano con inpainting.

Uso: python3 togli_filo.py in.mp4 out.mp4 --base x0,y0,x1,y1 --zona dx0,dy0,dx1,dy1
  --base : rettangolo (pixel) della base della lampada nel PRIMO fotogramma
  --zona : rettangolo relativo al centro della base dove passa il filo
"""
import argparse, subprocess
import numpy as np
import cv2

ap = argparse.ArgumentParser()
ap.add_argument("src"); ap.add_argument("out")
ap.add_argument("--base", required=True)
ap.add_argument("--zona", required=True)
ap.add_argument("--soglia", type=float, default=10)
ap.add_argument("--debug", default=None)
ap.add_argument("--toppa", default=None, help="dx0,dy0,dx1,dy1 ellisse sempre cancellata")
ap.add_argument("--attacco", default=None, help="dx0,dy0,dx1,dy1 zona piccola dove il filo entra nella base")
ap.add_argument("--tovaglia", type=float, default=150, help="luminosita minima della tovaglia")
a = ap.parse_args()
bx0, by0, bx1, by1 = [int(v) for v in a.base.split(",")]
zx0, zy0, zx1, zy1 = [int(v) for v in a.zona.split(",")]
w, h = [int(v) for v in subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=width,height", "-of", "csv=p=0", a.src], capture_output=True, text=True).stdout.strip().split(",")]
dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", a.src, "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", "30", "-i", "-",
                        "-c:v", "libx264", "-crf", "14", "-preset", "fast", "-pix_fmt", "yuv420p", a.out], stdin=subprocess.PIPE)
tmpl = None
cx = cy = None
i = 0
k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
while True:
    b = dec.stdout.read(w * h * 3)
    if len(b) < w * h * 3:
        break
    f = np.frombuffer(b, np.uint8).reshape(h, w, 3).copy()
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
    if tmpl is None:
        tmpl = g[by0:by1, bx0:bx1].copy()
        cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
    else:
        # cerca la base vicino all'ultima posizione
        r = 60
        sx0, sy0 = int(max(0, cx - (bx1 - bx0) / 2 - r)), int(max(0, cy - (by1 - by0) / 2 - r))
        sx1, sy1 = int(min(w, cx + (bx1 - bx0) / 2 + r)), int(min(h, cy + (by1 - by0) / 2 + r))
        res = cv2.matchTemplate(g[sy0:sy1, sx0:sx1], tmpl, cv2.TM_CCOEFF_NORMED)
        _, mv, _, ml = cv2.minMaxLoc(res)
        if mv > 0.35:
            cx = sx0 + ml[0] + (bx1 - bx0) / 2
            cy = sy0 + ml[1] + (by1 - by0) / 2
            # aggiorna il modello piano piano (cambia luce e prospettiva)
            nx0, ny0 = int(cx - (bx1 - bx0) / 2), int(cy - (by1 - by0) / 2)
            if 0 <= nx0 and 0 <= ny0 and nx0 + (bx1 - bx0) <= w and ny0 + (by1 - by0) <= h:
                tmpl = cv2.addWeighted(tmpl, 0.8, g[ny0:ny0 + (by1 - by0), nx0:nx0 + (bx1 - bx0)], 0.2, 0)
    X0, Y0 = int(max(0, cx + zx0)), int(max(0, cy + zy0))
    X1, Y1 = int(min(w, cx + zx1)), int(min(h, cy + zy1))
    if X1 - X0 > 20 and Y1 - Y0 > 20:
        roi = g[Y0:Y1, X0:X1]
        bh = cv2.morphologyEx(roi, cv2.MORPH_BLACKHAT, k)
        linen = cv2.GaussianBlur(roi, (0, 0), 6) > a.tovaglia  # solo sulla tovaglia chiara
        m = ((bh > a.soglia) & linen).astype(np.uint8) * 255
        # tieni solo componenti allungate (il filo), non puntini
        n, lab, st, _ = cv2.connectedComponentsWithStats(m)
        keep = np.zeros_like(m)
        for j in range(1, n):
            ww, hh, area = st[j, 2], st[j, 3], st[j, 4]
            if max(ww, hh) > 35 and area > 40:
                keep[lab == j] = 255
        keep = cv2.dilate(keep, np.ones((5, 5), np.uint8))
        full = np.zeros((h, w), np.uint8)
        full[Y0:Y1, X0:X1] = keep
        if a.attacco:  # piccola zona dove il filo entra nella base: via anche i riflessi chiari
            ax0, ay0, ax1, ay1 = [int(v) for v in a.attacco.split(",")]
            AX0, AY0, AX1, AY1 = int(max(0, cx + ax0)), int(max(0, cy + ay0)), int(min(w, cx + ax1)), int(min(h, cy + ay1))
            sub = g[AY0:AY1, AX0:AX1]
            th = cv2.morphologyEx(sub, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
            bk = cv2.morphologyEx(sub, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
            mm = (th > 14).astype(np.uint8) * 255
            full[AY0:AY1, AX0:AX1] |= cv2.dilate(mm, np.ones((5, 5), np.uint8))
        if a.toppa:  # rettangolo piccolo cancellato sempre (attacco del filo sul bordo della base)
            px0, py0, px1, py1 = [int(v) for v in a.toppa.split(',')]
            cv2.ellipse(full, (int(cx + (px0 + px1) / 2), int(cy + (py0 + py1) / 2)), (max(1, (px1 - px0) // 2), max(1, (py1 - py0) // 2)), 0, 0, 360, 255, -1)
        if full.any():
            f = cv2.inpaint(f, full, 6, cv2.INPAINT_TELEA)
        if a.debug and i in (0, 40, 80, 120, 150):
            dbg = f.copy()
            cv2.rectangle(dbg, (X0, Y0), (X1, Y1), (0, 0, 255), 2)
            dbg[full > 0] = (0, 255, 0)
            cv2.imwrite(f"{a.debug}_{i}.png", dbg)
    enc.stdin.write(f.tobytes())
    i += 1
enc.stdin.close(); enc.wait(); dec.wait()
print("fatto", a.out, i)
