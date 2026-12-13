#!/usr/bin/env python3
"""Montaggio "scenico di lusso" per prodotti (es. lampade GLOWA).

Ogni inquadratura: rallentamento fluido opzionale, lento push-in, color grading caldo
da cinema (neri profondi, alte luci dorate, bagliore sulle luci, vignetta, grana),
dissolvenze sui battiti della musica e chiusura con logo in serif spaziato.

Uso: lusso.py progetto.json
progetto.json:
{
  "out": "finale.mp4",
  "musica": "gap.mp4",            # file da cui prendere l'audio (opzionale)
  "musica_da": 0.0,
  "dissolvenza": 0.4,
  "scene": [{"src": "gap.mp4", "da": 0.0, "a": 2.7, "durata": 2.9, "zoom": 1.07}, ...],
  "finale": {"durata": 3.0, "logo": "GLOWA", "sotto": "LIGHTS MEETS EXPERIENCE", "modello": "GAP", "sito": "glowa.it"}
}
"""
import json, os, shutil, subprocess, sys, tempfile
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
W, H, FPS = 1080, 1920, 30

# grading: alte luci calde, ombre leggermente fredde e profonde, bagliore sulle luci
GRADE = ("eq=contrast=1.10:saturation=0.90:gamma=0.97,"
         "curves=r='0/0 0.25/0.22 0.6/0.63 1/1':g='0/0 0.25/0.22 0.6/0.60 1/0.97':b='0/0.02 0.25/0.23 0.6/0.55 1/0.88',"
         "split[g0][g1];[g1]lutyuv=y='if(gt(val,190),val,0)':u=128:v=128,gblur=sigma=28[glow];"
         "[g0][glow]blend=all_mode=screen:all_opacity=0.35,"
         "vignette=angle=PI/4.2,noise=alls=4:allf=t")


def run(cmd):
    subprocess.run(cmd, check=True)


def render_shot(sc, path, tmp, idx, extra):
    """Una scena -> clip 1080x1920 della durata voluta (+extra per la dissolvenza)."""
    src_len = sc["a"] - sc["da"]
    out_len = sc["durata"] + extra
    speed = src_len / out_len                      # <1 = rallentato
    z1 = sc.get("zoom", 1.06)
    n = int(round(out_len * FPS))
    chain = [f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2}"]
    if speed < 0.95:
        # rallentamento fluido con interpolazione di movimento
        chain = [f"setpts={1/speed:.4f}*PTS", f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:vsbmc=1"] + chain
    else:
        chain = [f"setpts={1/speed:.4f}*PTS", f"fps={FPS}"] + chain
    # push-in lento e continuo (zoompan su immagine 2x per evitare scatti)
    chain.append(f"zoompan=z='1+{z1 - 1:.4f}*on/{n}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                 f":s={W}x{H}:fps={FPS}")
    vf = ",".join(chain) + "," + GRADE + ",format=yuv420p"
    out = os.path.join(tmp, f"shot{idx:02d}.mp4")
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(sc["da"]), "-t", f"{src_len:.3f}",
         "-i", sc.get("src", path), "-an", "-filter_complex", vf, "-frames:v", str(n),
         "-c:v", "libx264", "-preset", "fast", "-crf", "14", out])
    return out


def tracked(draw, cx, y, text, font, track, fill):
    widths = [font.getlength(c) for c in text]
    total = sum(widths) + track * (len(text) - 1)
    x = cx - total / 2
    for c, w in zip(text, widths):
        draw.text((x, y), c, font=font, fill=fill)
        x += w + track


def end_card(fin, tmp):
    """Logo su nero: le lettere si allargano lentamente mentre appaiono."""
    n = int(round(fin["durata"] * FPS))
    big = ImageFont.truetype(os.path.join(FONTS, "CormorantGaramond-Light.ttf"), 170)
    small = ImageFont.truetype(os.path.join(FONTS, "CormorantGaramond-Regular.ttf"), 34)
    fdir = os.path.join(tmp, "card")
    os.makedirs(fdir)
    logo = Image.open(fin["logo_png"]).convert("RGBA").resize((W, H)) if fin.get("logo_png") else None
    for i in range(n):
        t = i / FPS
        ease = 1 - (1 - min(t / 1.6, 1)) ** 3
        a1 = int(255 * min(t / 1.2, 1))
        a2 = int(255 * max(0, min((t - 0.8) / 1.0, 1)))
        img = Image.new("RGB", (W, H), (8, 7, 6))
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        if logo is not None:
            # logo del cliente (PNG trasparente 1080x1920): appare e si assesta piano
            s = 1.05 - 0.05 * (1 - (1 - min(t / fin["durata"], 1)) ** 2)
            lw, lh = int(W * s), int(H * s)
            lg = logo.resize((lw, lh), Image.LANCZOS)
            al = lg.getchannel("A").point(lambda v: v * a1 // 255)
            lg.putalpha(al)
            layer.alpha_composite(lg, ((W - lw) // 2, (H - lh) // 2))
            if fin.get("sito"):
                tracked(d, W / 2, H * 0.82, fin["sito"], small, 6, (200, 188, 170, a2))
            img.paste(layer, (0, 0), layer)
            img.save(os.path.join(fdir, f"{i:04d}.png"))
            continue
        tracked(d, W / 2, H * 0.42, fin["logo"], big, 38 + 30 * ease, (240, 232, 220, a1))
        if fin.get("sotto"):
            tracked(d, W / 2, H * 0.42 + 230, fin["sotto"], small, 9, (225, 214, 196, a2))
        if fin.get("modello"):
            tracked(d, W / 2, H * 0.42 + 290, fin["modello"], small, 14, (225, 214, 196, a2))
        if fin.get("sito"):
            tracked(d, W / 2, H * 0.82, fin["sito"], small, 6, (200, 188, 170, a2))
        img.paste(layer, (0, 0), layer)
        img.save(os.path.join(fdir, f"{i:04d}.png"))
    out = os.path.join(tmp, "card.mp4")
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(FPS), "-i",
         os.path.join(fdir, "%04d.png"), "-vf", "noise=alls=3:allf=t,format=yuv420p",
         "-c:v", "libx264", "-preset", "fast", "-crf", "14", out])
    return out


def main():
    pj = json.load(open(sys.argv[1]))
    base = os.path.dirname(os.path.abspath(sys.argv[1]))
    os.chdir(base)
    xf = pj.get("dissolvenza", 0.4)
    tmp = tempfile.mkdtemp(prefix="lusso_", dir=base)
    try:
        scenes = pj["scene"]
        clips = [render_shot(sc, sc["src"], tmp, i, xf) for i, sc in enumerate(scenes)]
        fin = pj.get("finale")
        if fin:
            clips.append(end_card(fin, tmp))
        durs = [sc["durata"] + xf for sc in scenes] + ([fin["durata"]] if fin else [])
        total = sum(durs) - xf * (len(durs) - 1)
        # catena di dissolvenze (verso il finale: passaggio dal nero)
        fc, prev, off = [], "[0:v]", 0.0
        for i in range(1, len(clips)):
            off += durs[i - 1] - xf
            trans = "fadeblack" if (fin and i == len(clips) - 1) else "fade"
            dur = 0.8 if trans == "fadeblack" else xf
            o = off - (dur - xf)
            fc.append(f"{prev}[{i}:v]xfade=transition={trans}:duration={dur}:offset={o:.3f}[x{i}]")
            prev = f"[x{i}]"
        inputs = sum((["-i", c] for c in clips), [])
        amap = []
        if pj.get("musica"):
            inputs += ["-ss", str(pj.get("musica_da", 0)), "-i", pj["musica"]]
            k = len(clips)
            fc.append(f"[{k}:a]atrim=0:{total:.3f},afade=t=out:st={total - 1.8:.3f}:d=1.8,"
                      f"loudnorm=I=-14:TP=-1.5[a]")
            amap = ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs,
             "-filter_complex", ";".join(fc), "-map", prev, *amap,
             "-c:v", "libx264", "-preset", "slow", "-crf", "19", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", "-t", f"{total:.3f}", pj["out"]])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"Fatto: {pj['out']} ({total:.1f}s)")


if __name__ == "__main__":
    main()
