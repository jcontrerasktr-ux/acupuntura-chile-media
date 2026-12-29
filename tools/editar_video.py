"""Edita VIDEOS PROPIOS de Julio (grabados a cámara) como Reel 1080x1920: cortes de silencio, planos cerrados (zoom y paneo),
gancho de texto en los primeros 3 segundos, motion graphics (etiquetas con rebote, barrido de luz, subtítulos palabra por palabra),
mejora de voz y cierre de marca.

Uso: python3 tools/editar_video.py spec.json salida.mp4 [portada.jpg]

Spec:
{
  "tag": "TIP DE ACUPUNTURA", "hook": "¿Dolor de *cabeza* leve?", "web": "acupuntura-chile.cl",
  "gancho": {"titulo": "¿Dolor de *cabeza* leve?", "chip": "Tip de acupuntura con tus manos", "hasta": 4.8},
  "fuentes": {"tip": "/ruta/video1.mov", "cta": "/ruta/video2.mov"},
  "aviso": "Tip educativo: no reemplaza una evaluación",              # línea pequeña permanente
  "cierre": {"texto": "Guárdalo y envíaselo a alguien que lo necesite", "linea": "Escríbenos por WhatsApp o redes", "dur": 3.4},
  "segmentos": [            # cada uno: tramo de AUDIO de una fuente (se cortan los silencios entre ellos)
    {"id": "a1", "fuente": "tip", "ini": 0.58, "fin": 5.80, "texto": "texto hablado (subtítulos)", "pausa": 0.15,
     "planos": [ {"t": 0.0, "dur": 2.4, "fuente": "tip", "ini": 10.9, "zoom": [1.0, 1.12], "cx": 0.5, "cy": 0.35},
                 {"t": 2.4, "ini": 3.4, "zoom": [1.25, 1.35], "cx": 0.5, "cy": 0.38} ],      # opcional; t relativo al segmento
     "etiquetas": [ {"desde": 2.0, "hasta": 7.0, "texto": "① Zona", "tipo": "info"} ] }          # tipo: info | ok | no
  ]
}
Si un segmento no trae "planos", se usa su propio video con un zoom suave. El audio y el video de la misma fuente quedan sincronizados.
"""
import json
import math
import os
import subprocess
import sys
import tempfile
import wave

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from lib import *  # noqa
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
import numpy as np

FPS_ = FPS if "FPS" in globals() else 30
SW, SH = 480, 854                      # tamaño de las fuentes (se detecta abajo)


def ease(u):
    u = max(0.0, min(1.0, u))
    return 1 - (1 - u) ** 3


def rebote(u):
    u = max(0.0, min(1.0, u))
    c = 1.70158
    return 1 + (c + 1) * (u - 1) ** 3 + c * (u - 1) ** 2


def sonda(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path],
                       capture_output=True, text=True).stdout.strip().split(",")
    return int(r[0]), int(r[1])


def audio_fuente(path):
    wavp = tempfile.mktemp(suffix=".wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-vn", "-ac", "1", "-ar", "48000", wavp], check=True)
    w = wave.open(wavp)
    x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return x, w.getframerate()


_SR = None


def superres(im, forzar=False):
    """Súper-resolución x2 (FSRCNN de OpenCV) si el modelo está disponible; si no, devuelve la imagen igual."""
    global _SR
    if _SR is None:
        _SR = False
        try:
            import cv2
            m = os.environ.get("FSRCNN", "/tmp/sr/FSRCNN_x2.pb")
            if os.path.exists(m) and (im.width < 600 or forzar):
                r = cv2.dnn_superres.DnnSuperResImpl_create()
                r.readModel(m)
                r.setModel("fsrcnn", 2)
                _SR = r
        except Exception:
            _SR = False
    if not _SR or (im.width >= 600 and not forzar):
        return im
    import cv2
    a = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    return Image.fromarray(cv2.cvtColor(_SR.upsample(a), cv2.COLOR_BGR2RGB))


class Lector:
    """Lee cuadros de una fuente (fps fijo) de forma secuencial."""

    def __init__(self, path, ini, dur, w, h):
        self.n = w * h * 3
        self.w, self.h = w, h
        self.p = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{ini:.3f}", "-t", f"{dur + 0.5:.3f}", "-i", path, "-vf", f"fps={FPS},hqdn3d=2:1.5:3:3",
                                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        self.ultimo = None

    def siguiente(self):
        b = self.p.stdout.read(self.n)
        if len(b) == self.n:
            im = Image.frombytes("RGB", (self.w, self.h), b)
            self.ultimo = superres(im)
        return self.ultimo

    def cerrar(self):
        try:
            self.p.stdout.close()
            self.p.kill()
        except Exception:
            pass


def encuadre(src, zoom, cx, cy):
    """Recorte (zoom y centro relativos) de un cuadro fuente, llevado a 1080x1920 con una versión suave de nitidez."""
    w, h = src.size
    cw, ch = w / zoom, h / zoom
    x0 = min(max(cx * w - cw / 2, 0), w - cw)
    y0 = min(max(cy * h - ch / 2, 0), h - ch)
    # fuente de baja resolución: subir en dos pasos, afinar y dar algo de contraste y color
    f = src.resize((W // 2, H // 2), Image.LANCZOS, box=(x0, y0, x0 + cw, y0 + ch))
    f = f.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
    f = f.resize((W, H), Image.LANCZOS)
    f = f.filter(ImageFilter.UnsharpMask(radius=2.0, percent=55, threshold=3))
    f = ImageEnhance.Contrast(f).enhance(1.07)
    f = ImageEnhance.Color(f).enhance(1.10)
    return ImageEnhance.Brightness(f).enhance(1.04)


def encuadre_tv(src, zoom, cx, cy, rec, PW, PH):
    """Modo TV: la fuente es horizontal. Se recorta la zona útil `rec` (sin logos ni cintillos del canal), se toma una ventana de
    proporción PW:PH según zoom y centro (relativos a `rec`), súper-resolución x2 y se lleva al tamaño del panel."""
    reg = src.crop(tuple(rec))
    rw, rh = reg.size
    ch = rh / zoom
    cw = ch * PW / PH
    if cw > rw:
        cw = rw
        ch = cw * PH / PW
    x0 = min(max(cx * rw - cw / 2, 0), rw - cw)
    y0 = min(max(cy * rh - ch / 2, 0), rh - ch)
    v = reg.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch)))
    v = superres(v, True)
    v = v.resize((PW, PH), Image.LANCZOS)
    v = v.filter(ImageFilter.UnsharpMask(radius=2.0, percent=70, threshold=3))
    v = ImageEnhance.Contrast(v).enhance(1.06)
    v = ImageEnhance.Color(v).enhance(1.08)
    return v


def degradados():
    a = np.zeros((H, W, 4), np.uint8)
    y = np.arange(H)[:, None].astype(np.float32)
    top = np.clip(1 - y / 560, 0, 1) ** 1.6 * 120
    bot = np.clip((y - 1180) / 740, 0, 1) ** 1.4 * 150
    a[..., 3] = np.clip(top + bot, 0, 255).astype(np.uint8)[:, :1].repeat(W, axis=1)
    return Image.fromarray(a, "RGBA")


def barrido():
    h = 160
    a = np.zeros((h, W, 4), np.uint8)
    prof = np.clip(1 - np.abs(np.linspace(-1, 1, h)), 0, 1) ** 2
    a[..., 0], a[..., 1], a[..., 2] = 170, 215, 255
    a[..., 3] = (prof[:, None] * 80).astype(np.uint8)
    return Image.fromarray(a, "RGBA")


def con_alpha(layer, a):
    if a >= 1:
        return layer
    lay = layer.copy()
    lay.putalpha(lay.getchannel("A").point(lambda v: int(v * max(0.0, a))))
    return lay


def con_escala(layer, s):
    if abs(s - 1) < 0.01:
        return layer
    return layer.resize((max(1, int(layer.width * s)), max(1, int(layer.height * s))), Image.LANCZOS)


def tiempos(texto, a0, a1):
    words = texto.split()
    wts = [len(w) + 2 + (5 if w[-1:] in ",.?!:;" else 0) for w in words]
    tot = float(sum(wts))
    out, acc = [], 0.0
    for w, wt in zip(words, wts):
        out.append(a0 + (a1 - a0) * acc / tot)
        acc += wt
    return words, out


_CAP = {}


def subtitulo(words, starts, tt, n=3):
    if tt < starts[0]:
        return None
    idx = max(i for i, s in enumerate(starts) if s <= tt)
    c0 = (idx // n) * n
    chunk = words[c0:c0 + n]
    key = (tuple(chunk), idx - c0)
    if key not in _CAP:
        marked = " ".join(f"*{w}*" if k == idx - c0 else w for k, w in enumerate(chunk))
        _CAP[key] = text_layer(marked, 80, maxw=940, line_h=1.12, stroke=5)
    return _CAP[key]


# ---------------------------------------------------------------- sonidos extra y música (propios, sintetizados)
SRA = 48000


def _env(n, a=0.01, d=0.2):
    t = np.arange(n) / SRA
    return np.minimum(1, t / a) * np.exp(-t / d)


def sfx_whoosh(dur=0.5, vol=0.5, seed=1):
    rng = np.random.default_rng(seed)
    n = int(dur * SRA)
    x = rng.standard_normal(n).astype(np.float32)
    y = np.zeros(n, np.float32)
    lp = 0.0
    u = np.linspace(0, 1, n)
    k = 0.02 + 0.55 * np.sin(np.pi * u) ** 1.5          # el filtro se abre y se cierra
    for i in range(n):
        lp += k[i] * (x[i] - lp)
        y[i] = lp
    y = y - np.concatenate([[0], y[:-1]]) * 0.6          # algo de aire
    env = np.sin(np.pi * u) ** 2
    y = y * env
    return (y / (np.abs(y).max() + 1e-6) * vol).astype(np.float32)


def sfx_pop(vol=0.45):
    n = int(0.16 * SRA)
    t = np.arange(n) / SRA
    f = 520 + 520 * np.exp(-t / 0.03)
    y = np.sin(2 * np.pi * np.cumsum(f) / SRA) * _env(n, 0.002, 0.045)
    return (y * vol).astype(np.float32)


def sfx_ding(vol=0.35, notas=(1318.5, 1760.0), dur=0.7):
    n = int(dur * SRA)
    t = np.arange(n) / SRA
    y = sum(np.sin(2 * np.pi * f * t) * (0.6 ** i) for i, f in enumerate(notas)) * _env(n, 0.003, 0.22)
    return (y / len(notas) * 2 * vol).astype(np.float32)


def sfx_cierre(vol=0.32):
    out = np.zeros(int(1.6 * SRA), np.float32)
    for k, f in enumerate((659.3, 830.6, 987.8, 1318.5)):
        d = sfx_ding(vol, (f, f * 2), 0.9)
        i0 = int(k * 0.11 * SRA)
        out[i0:i0 + len(d)] += d[: len(out) - i0]
    return out


def musica(total, vol=0.5):
    """Colchón suave (acordes Am-F-C-G) con pulso muy leve."""
    n = int((total + 1) * SRA)
    t = np.arange(n) / SRA
    acordes = [(110.0, 130.8, 164.8, 220.0), (87.3, 130.8, 174.6, 220.0), (130.8, 164.8, 196.0, 261.6), (98.0, 146.8, 196.0, 246.9)]
    y = np.zeros(n, np.float32)
    seg = 4.0
    for k in range(int(total / seg) + 2):
        a, b = k * seg, k * seg + seg + 1.2
        i0, i1 = int(a * SRA), min(n, int(b * SRA))
        if i0 >= n:
            break
        tt = t[i0:i1] - a
        w = np.minimum(1, tt / 1.2) * np.minimum(1, (b - a - tt) / 1.2)
        for f in acordes[k % 4]:
            y[i0:i1] += (np.sin(2 * np.pi * f * tt) + 0.35 * np.sin(2 * np.pi * 2 * f * tt + 1) + 0.12 * np.sin(2 * np.pi * 3 * f * tt)) * w * 0.08
    pulso = 0.75 + 0.25 * np.sin(2 * np.pi * t / 2.0)
    y *= pulso
    fin = np.minimum(1, t / 1.5) * np.minimum(1, np.maximum(0, (total - t)) / 1.5)
    return (y * fin * vol).astype(np.float32)


def mezcla_sonora(voz, eventos, total, con_musica, vol_musica=0.55):
    """voz: float32 mono 48 kHz. eventos: lista de (tiempo, 'whoosh'|'pop'|'ding'|'cierre', volumen)."""
    out = np.zeros(int((total + 0.5) * SRA), np.float32)
    n = min(len(out), len(voz))
    out[:n] += voz[:n]
    if con_musica:
        m = musica(total, vol_musica)[: len(out)]
        # la música baja cuando se habla (compresión lateral simple)
        paso = int(0.05 * SRA)
        niv = np.array([np.sqrt((voz[i:i + paso] ** 2).mean() + 1e-9) for i in range(0, len(voz), paso)])
        niv = np.convolve(niv, np.ones(6) / 6, mode="same")
        duck = np.clip(1.0 - niv / 0.06, 0.22, 1.0)
        duck = np.repeat(duck, paso)[: len(m)]
        if len(duck) < len(m):
            duck = np.concatenate([duck, np.ones(len(m) - len(duck))])
        k = np.ones(int(0.15 * SRA)) / int(0.15 * SRA)
        duck = np.convolve(duck, k, mode="same")
        out[: len(m)] += m * duck.astype(np.float32)
    for k, (te, tipo, v) in enumerate(sorted(eventos)):
        if tipo == "whoosh":
            e = sfx_whoosh(0.5, v, seed=k + 3)
            i0 = max(0, int((te - 0.15) * SRA))
        elif tipo == "pop":
            e, i0 = sfx_pop(v), int(te * SRA)
        elif tipo == "ding":
            e, i0 = sfx_ding(v), int(te * SRA)
        else:
            e, i0 = sfx_cierre(v), int(te * SRA)
        if i0 < len(out):
            out[i0:i0 + len(e)] += e[: len(out) - i0]
    pico = np.abs(out).max()
    if pico > 0.97:
        out *= 0.97 / pico
    return out


def main():
    global SW, SH
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    out = sys.argv[2]
    cover = sys.argv[3] if len(sys.argv) > 3 else None
    fuentes = spec["fuentes"]
    dims = {k: sonda(v) for k, v in fuentes.items()}
    aud = {k: audio_fuente(v) for k, v in fuentes.items()}
    SR = 48000

    # ---- línea de tiempo (audio sin silencios)
    t = 0.0
    segs = []
    for s in spec["segmentos"]:
        dur = s["fin"] - s["ini"]
        s = dict(s)
        s["t0"], s["t1"] = t, t + dur
        s["words"], s["starts"] = tiempos(s["texto"], t + 0.04, t + dur - 0.08)
        t += dur + float(s.get("pausa", 0.15))
        segs.append(s)
    total_video = segs[-1]["t1"] + 0.3
    cierre = spec.get("cierre", {})
    dur_cierre = float(cierre.get("dur", 3.4))
    total = total_video + dur_cierre

    # ---- pista de audio
    pista = np.zeros(int((total + 0.5) * SR), dtype=np.float32)
    for s in segs:
        x, sr = aud[s["fuente"]]
        a = x[int(s["ini"] * sr):int(s["fin"] * sr)].copy()
        fi = min(len(a) // 4, int(0.02 * sr))
        a[:fi] *= np.linspace(0, 1, fi)
        a[-fi:] *= np.linspace(1, 0, fi)
        i0 = int(s["t0"] * SR)
        pista[i0:i0 + len(a)] += a[: len(pista) - i0]
    wavp = os.path.join(tempfile.mkdtemp(), "audio.wav")
    pk = np.clip(pista, -1, 1)
    w = wave.open(wavp, "wb")
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((pk * 32767).astype(np.int16).tobytes())
    w.close()

    # ---- planos de video (en línea de tiempo)
    planos = []
    for s in segs:
        dur = s["t1"] - s["t0"]
        pl = s.get("planos") or [{"t": 0.0, "fuente": s["fuente"], "ini": s["ini"], "zoom": [1.0, 1.1], "cx": 0.5, "cy": 0.5}]
        for k, p in enumerate(pl):
            p = dict(p)
            p.setdefault("fuente", s["fuente"])
            ini_rel = float(p["t"])
            fin_rel = float(pl[k + 1]["t"]) if k + 1 < len(pl) else dur
            if k == len(pl) - 1:
                fin_rel = dur + float(s.get("pausa", 0.15)) if s is not segs[-1] else dur + 0.3
            p["a"], p["b"] = s["t0"] + ini_rel, s["t0"] + fin_rel
            p.setdefault("ini", s["ini"] + ini_rel)
            p.setdefault("zoom", [1.0, 1.1])
            planos.append(p)
    planos[0]["a"] = 0.0
    planos[-1]["b"] = total_video

    # ---- elementos gráficos
    TV = spec.get("formato") == "tv"
    if TV:
        REC = spec["recorte"]
        PW, PH, PY = W, int(spec.get("panel_h", 840)), int(spec.get("panel_y", 500))
        masc_panel = Image.new("L", (PW, PH), 255)
        marco = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        _d = ImageDraw.Draw(marco)
        _d.rectangle((0, PY - 6, W, PY), fill=YEL + (235,))
        _d.rectangle((0, PY + PH, W, PY + PH + 6), fill=YEL + (235,))
        sombra = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    degr = degradados()
    BAR = barrido()
    logo_top = logo(250)
    logo_l = logo(420)
    web = spec.get("web", "acupuntura-chile.cl")
    web_l = text_layer(web, 50, color=YEL, bold=False, maxw=800)
    save_l = text_layer(cierre.get("texto", "Guárdalo y envíaselo a alguien que lo necesite"), 42, maxw=860)
    linea_l = text_layer(cierre.get("linea", ""), 36, color=(205, 222, 236), bold=False, maxw=860) if cierre.get("linea") else None
    aviso_c = text_layer("Ante síntomas intensos o nuevos, consulta a un profesional de salud", 30, color=(205, 222, 236), bold=False, maxw=860, line_h=1.2)
    peq = text_layer(spec.get("aviso", ""), 27, color=(235, 242, 248), bold=False, maxw=940) if spec.get("aviso") else None
    g = spec.get("gancho")
    if g:
        g_tit = text_layer(g["titulo"], 86 if TV else 108, maxw=960, line_h=1.06, stroke=6)
        g_peq = text_layer(g["titulo"], 54, maxw=960, line_h=1.05, stroke=4) if TV else None
        g_chip = chip_layer(g["chip"], "info", 44) if g.get("chip") else None
    chips = []
    for s in segs:
        for e in s.get("etiquetas", []):
            chips.append((s["t0"] + float(e["desde"]), s["t0"] + float(e["hasta"]), chip_layer(e["texto"], e.get("tipo", "info"), 46), e.get("y", 400), e.get("tipo", "info")))
    if cover:
        import make_reel as mr
        mr.portada({"tag": spec.get("tag", ""), "hook": spec.get("hook", g["titulo"] if g else "")}, cover)

    af = "highpass=f=80,afftdn=nr=10:nf=-45,acompressor=threshold=-22dB:ratio=3:attack=5:release=90,loudnorm=I=-16:TP=-1.5:LRA=7,aresample=48000"
    if spec.get("sfx") or spec.get("musica"):
        # voz limpia y nivelada primero; luego se mezclan sonidos extra y música
        vozp = wavp.replace("audio.wav", "voz.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wavp, "-af", af, "-ar", str(SRA), "-ac", "1", vozp], check=True)
        wv = wave.open(vozp)
        voz = np.frombuffer(wv.readframes(wv.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        wv.close()
        ev = []
        if spec.get("sfx"):
            ev.append((0.0, "pop", 0.4))
            for k, pl in enumerate(planos):
                if k > 0:
                    ev.append((pl["a"], "whoosh", 0.38 if pl.get("fuerte") else 0.22))
            for a, b, lay, yy, tp in chips:
                ev.append((a, "ding" if tp == "ok" else "pop", 0.30 if tp == "ok" else 0.36))
            ev.append((total_video - 0.1, "whoosh", 0.45))
            ev.append((total_video + 0.5, "cierre", 0.30))
        mix = mezcla_sonora(voz, ev, total, bool(spec.get("musica")), float(spec.get("musica_vol", 0.55)))
        wavp = wavp.replace("audio.wav", "mezcla.wav")
        wm = wave.open(wavp, "wb")
        wm.setnchannels(1)
        wm.setsampwidth(2)
        wm.setframerate(SRA)
        wm.writeframes((np.clip(mix, -1, 1) * 32767).astype(np.int16).tobytes())
        wm.close()
        af = "alimiter=limit=0.95,aresample=48000"

    ff = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", wavp,
         "-af", af,
         "-ac", "2", "-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p", "-profile:v", "high",
         "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out], stdin=subprocess.PIPE)

    n = int(total * FPS)
    pi, lector, plano = -1, None, None
    for fi in range(n):
        tt = fi / FPS
        if tt < total_video:
            while pi + 1 < len(planos) and tt >= planos[pi + 1]["a"] - 1e-6:
                pi += 1
                if lector:
                    lector.cerrar()
                plano = planos[pi]
                sw, sh = dims[plano["fuente"]]
                lector = Lector(fuentes[plano["fuente"]], plano["ini"], plano["b"] - plano["a"], sw, sh)
            src = lector.siguiente()
            lt = tt - plano["a"]
            u = lt / max(0.1, plano["b"] - plano["a"])
            z0, z1 = plano["zoom"]
            z = z0 + (z1 - z0) * u
            z *= 1 + 0.07 * (1 - ease(lt / 0.35)) if pi > 0 else 1.0           # golpe de zoom al cortar
            cx = plano["cx"] if not isinstance(plano.get("cx"), list) else plano["cx"][0] + (plano["cx"][1] - plano["cx"][0]) * ease(u * 1.4)
            cy = plano.get("cy", 0.5)
            cy = cy if not isinstance(cy, list) else cy[0] + (cy[1] - cy[0]) * ease(u * 1.4)
            if TV:
                v = encuadre_tv(src, z, cx, cy, REC, PW, PH).convert("RGBA")
                v.putalpha(masc_panel)
                f = bg_frame(tt).convert("RGBA")
                f.alpha_composite(marco)
                f.alpha_composite(v, (0, PY))
                paste_center(f, logo_top, 100, ease(tt / 0.5))
            else:
                f = encuadre(src, z, cx, cy)
                f = ImageEnhance.Contrast(f).enhance(1.06)
                f = ImageEnhance.Color(f).enhance(1.10).convert("RGBA")
                f.alpha_composite(degr)
                paste_center(f, logo_top, 110, ease(tt / 0.5))
            seg = next((s for s in segs if s["t0"] - 0.05 <= tt <= s["t1"] + 0.10), None)
            # gancho
            if g and tt < g.get("hasta", 4.8) + 0.4:
                ta = ease(tt / 0.25)
                tb = min(1.0, (g.get("hasta", 4.8) + 0.4 - tt) / 0.4)
                paste_center(f, con_alpha(con_escala(g_tit, 0.6 + 0.4 * rebote(tt / 0.5)), ta * tb), 290 if TV else 520)
                if g_chip:
                    paste_center(f, con_alpha(con_escala(g_chip, 0.6 + 0.4 * rebote((tt - 0.35) / 0.5)), min(1, max(0, (tt - 0.35) / 0.2)) * tb), 455 if TV else 700)
            if TV and g and tt >= g.get("hasta", 4.8) + 0.4:
                paste_center(f, g_peq, 330, ease((tt - g.get("hasta", 4.8) - 0.4) / 0.4))
            # etiquetas de pasos
            for a, b, lay, yy, _tp in chips:
                if a <= tt <= b:
                    ia = min(1.0, (tt - a) / 0.35)
                    ib = min(1.0, (b - tt) / 0.25)
                    paste_center(f, con_alpha(con_escala(lay, 0.6 + 0.4 * rebote((tt - a) / 0.45)), ia * ib), yy)
            # subtítulos palabra por palabra
            if seg:
                cap = subtitulo(seg["words"], seg["starts"], tt)
                if cap is not None:
                    paste_center(f, cap, 1470 if TV else 1400, min(1.0, (tt - seg["t0"]) / 0.15 + 0.4))
            if peq:
                paste_center(f, peq, 1590 if TV else 1560, 0.85)
            if lt < 0.4 and pi > 0:
                f.alpha_composite(BAR, (0, int(-160 + (H + 160) * ease(lt / 0.4))))
            if plano.get("destello") and lt < 0.3:
                f.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, int(150 * (1 - lt / 0.3) ** 2))))
        else:
            lt = tt - total_video
            f = bg_frame(tt)
            ia = ease(lt / 0.4)
            paste_center(f, logo_l, 800, ease((lt - 0.1) / 0.5))
            paste_center(f, web_l, 1070, ease((lt - 0.4) / 0.5))
            if linea_l:
                paste_center(f, linea_l, 1160, ease((lt - 0.6) / 0.5))
            paste_center(f, save_l, 1290, ease((lt - 0.8) / 0.5))
            paste_center(f, aviso_c, 1470, ease((lt - 1.0) / 0.5))
            if lt < 0.4:
                f.alpha_composite(BAR, (0, int(-160 + (H + 160) * ease(lt / 0.4))))
        d = ImageDraw.Draw(f)
        d.rounded_rectangle((90, 1620, 90 + int((W - 180) * tt / total), 1630), 5, fill=YEL + (230,))
        ff.stdin.write(f.convert("RGB").tobytes())
    if lector:
        lector.cerrar()
    ff.stdin.close()
    ff.wait()
    print(f"ok {out} {total:.1f}s")


if __name__ == "__main__":
    main()
