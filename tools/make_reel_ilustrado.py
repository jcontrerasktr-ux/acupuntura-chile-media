"""Reel educativo ILUSTRADO (1080x1920, 30 fps): dibujos animados propios + subtítulos palabra a palabra + voz.

Uso: python3 tools/make_reel_ilustrado.py spec.json salida.mp4 [portada.jpg]

Spec:
{
  "tag": "QUIROPRAXIA · KINESIOLOGÍA · MEDICINA CHINA",
  "hook": "¿Sabías que tu columna tiene *33* vértebras?",   # para la portada
  "web": "acupuntura-chile.cl",
  "voz_id": 28,
  "escenas": [
    {"voz": "texto que se lee y se subtitula", "ilu": "columna", "regiones": [["7 cervicales", 0, 6], ...]},
    {"voz": "...", "ilu": "movimiento", "etiqueta": "Kinesiología"},
    {"voz": "...", "ilu": "meridianos", "etiqueta": "Medicina china"},
    {"voz": "...", "ilu": "cierre"}
  ]
}
Ilustraciones de objetos con luz: taza (infusión con planta), moxa, ventosas, agujas; cualquier escena ilustrada admite "cuenta": segundos (cuenta regresiva tras la voz, para pausas guiadas) y "callout": "TEXTO" con "callout_tipo": ok|no|info (etiqueta con insignia) o "dato": "Texto con *número* amarillo". Ilustraciones: tarjeta (ícono de la marca "icono": leaf|moon|body|head|wave|curve y "chip": MITO|VERDAD|texto), pergamino (texto antiguo que se escribe) y yinyang (con los cinco elementos) para datos históricos; punto (con "zona": cara|mano|pierna|oreja y opcional "puntos": ["Yintang"]), columna (vértebras 0-23: cervical 0-6, dorsal 7-18, lumbar 19-23), movimiento, meridianos, cierre (logo + web).
Todos los dibujos son originales y usan la paleta de la marca. Nunca copiar ilustraciones de otras cuentas.
"""
import json
import math
import os
import sys
import tempfile
import subprocess

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from lib import *  # noqa
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import numpy as np

CW, CH, SS = 800, 820, 2          # lienzo de la ilustración (se dibuja al doble y se reduce)
LINE = (236, 244, 250)
SOFT = (130, 170, 200)
BODY = (50, 88, 116)
BODY_L = (92, 134, 164)
OFF = 0.45                         # la voz entra un poco después de iniciar la escena


def new_canvas():
    return Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))


def sp(p):
    return (p[0] * SS, p[1] * SS)


def halo(dyn, r=14, k=0.9):
    """Resplandor suave para los elementos amarillos."""
    small = dyn.resize((dyn.width // 4, dyn.height // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(r * SS / 4))
    g = small.resize(dyn.size, Image.BILINEAR)
    g.putalpha(g.getchannel("A").point(lambda v: int(v * k)))
    return Image.alpha_composite(g, dyn)



SKIN_L = (244, 208, 180)
SKIN_D = (176, 122, 98)
BONE_L = (240, 231, 214)
BONE_D = (196, 178, 152)
_BASES = {}


def mask_new():
    return Image.new("L", (CW * SS, CH * SS), 0)


def mline(dm, pts, w, v=255):
    dm.line([sp(q) for q in pts], fill=v, width=int(w * SS), joint="curve")
    for q in (pts[0], pts[-1]):
        r, (x, y) = w * SS / 2, sp(q)
        dm.ellipse((x - r, y - r, x + r, y + r), fill=v)


def shaded(mask, light=SKIN_L, dark=SKIN_D, r=26):
    """Rellena una silueta con degradado: bordes más oscuros, centro claro y luz desde arriba a la izquierda."""
    m = np.asarray(mask, dtype=np.float32) / 255
    b = np.asarray(mask.filter(ImageFilter.GaussianBlur(r * SS)), dtype=np.float32) / 255
    k = np.clip((b - 0.18) / 0.62, 0, 1)
    h, w = m.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    lit = 0.90 + 0.20 * ((1 - yy / h) * 0.55 + (1 - xx / w) * 0.45)
    col = np.array(dark, np.float32) + (np.array(light, np.float32) - np.array(dark, np.float32)) * k[..., None]
    col = np.clip(col * lit[..., None], 0, 255)
    return Image.fromarray(np.dstack([col, m * 255]).astype(np.uint8), "RGBA")


def soft(base, drawfn, blur=10):
    """Dibuja una sombra o brillo difuminado sobre la capa base."""
    lay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    drawfn(ImageDraw.Draw(lay))
    lay = lay.filter(ImageFilter.GaussianBlur(blur * SS))
    # no se sale de la silueta
    a = np.minimum(np.asarray(lay.getchannel("A")), np.asarray(base.getchannel("A")))
    lay.putalpha(Image.fromarray(a))
    base.alpha_composite(lay)


def thick(d, pts, w, fill):
    d.line([sp(p) for p in pts], fill=fill, width=int(w * SS), joint="curve")
    for p in (pts[0], pts[-1]):
        r = w * SS / 2
        x, y = sp(p)
        d.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def label(d, text, cx, cy, fill=YEL, fg=TEAL_D, size=38):
    f = font(size * SS)
    tw = d.textlength(text, font=f)
    x, y = cx * SS, cy * SS
    pad = 26 * SS
    d.rounded_rectangle((x - tw / 2 - pad, y - 34 * SS, x + tw / 2 + pad, y + 34 * SS), 34 * SS, fill=fill + (255,))
    d.text((x, y), text, font=f, fill=fg, anchor="mm")


def smooth(p, n=3):
    for _ in range(n):
        q = [p[0]]
        for i in range(len(p) - 1):
            a, b = p[i], p[i + 1]
            q += [(0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]), (0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1])]
        q.append(p[-1])
        p = q
    return p


def along(path, u):
    """Punto a la fracción u (0-1) del recorrido de una polilínea."""
    seg = [math.dist(path[i], path[i + 1]) for i in range(len(path) - 1)]
    target = (u % 1.0) * sum(seg)
    for i, s in enumerate(seg):
        if target <= s:
            k = target / s if s else 0
            return (path[i][0] + (path[i + 1][0] - path[i][0]) * k, path[i][1] + (path[i + 1][1] - path[i][1]) * k)
        target -= s
    return path[-1]


# ---------------------------------------------------------------- columna
def vertebra_xy(i):
    y = 70 + i * 25
    return 400 + 36 * math.sin(2 * math.pi * (y - 70) / 620), y


def ilu_columna(t, lt, sc):
    im, dyn = new_canvas(), new_canvas()
    d, dd = ImageDraw.Draw(im), ImageDraw.Draw(dyn)
    regiones = sc.get("regiones") or [[sc.get("etiqueta", ""), 0, 23]]
    dur = max(0.1, sc["end"] - sc["start"])
    ri = min(len(regiones) - 1, int(max(0.0, lt - 0.4) / (dur - 0.6) * len(regiones)))
    name, a, b = regiones[ri]
    wave = (b - a) > 12
    pos = a + ((lt * 7) % (b - a + 8)) if wave else None
    sway = 4 * math.sin(t * 1.3)
    # nervios que salen de cada vértebra, con señales que viajan
    for i in range(24):
        x, y = vertebra_xy(i)
        w = 56 + (i / 23) * 62
        x0 = x + w / 2 + sway
        pts = smooth([(x0, y), (x0 + 50, y + 4), (x0 + 95 + (i % 2) * 18, y + 22)], 2)
        d.line([sp(p) for p in pts], fill=SOFT + (110,), width=2 * SS)
        if a <= i <= b:
            px, py = along(pts, (t * 0.9 + i * 0.17) % 1.0)
            r = 6 * SS
            dd.ellipse((px * SS - r, py * SS - r, px * SS + r, py * SS + r), fill=YEL + (255,))
    # sacro y cóccix
    sx, sy = vertebra_xy(23)
    sac = [(sx - 50 + sway, sy + 22), (sx + 50 + sway, sy + 22), (sx + 30 + sway, sy + 112), (sx + sway, sy + 138), (sx - 24 + sway, sy + 100)]
    d.polygon([sp(p) for p in sac], fill=BONE_D + (255,), outline=BONE_L + (255,))
    # vértebras
    for i in range(24):
        x, y = vertebra_xy(i)
        x += sway
        w = 56 + (i / 23) * 62
        lit = a <= i <= b
        if wave:
            lit = lit and abs(i - pos) < 3.2
        fl, fd = (YEL, (214, 158, 20)) if lit else (BONE_L, BONE_D)
        # apófisis espinosa (hacia atrás)
        thick(d, [(x - w / 2, y), (x - w / 2 - 30, y + 7)], 8, (fd if lit else BONE_D) + (255,))
        d.rounded_rectangle((sp((x - w / 2, y - 10)), sp((x + w / 2, y + 10))), 8 * SS, fill=fd + (255,))
        d.rounded_rectangle((sp((x - w / 2 + 2, y - 10)), sp((x + w / 2 - 2, y + 4))), 8 * SS, fill=fl + (255,))
        if i < 23:   # disco
            d.ellipse((sp((x - w / 2 + 8, y + 10)), sp((x + w / 2 - 8, y + 17))), fill=(120, 175, 210, 200))
    out = Image.alpha_composite(im, halo(dyn))
    od = ImageDraw.Draw(out)
    if name:
        y_mid = vertebra_xy((a + b) // 2)[1]
        label(od, name, 150, max(80, min(740, y_mid)))
    return out


# ---------------------------------------------------------------- movimiento (sentadilla)
def ilu_movimiento(t, lt, sc):
    im, dyn = new_canvas(), new_canvas()
    d, dd = ImageDraw.Draw(im), ImageDraw.Draw(dyn)
    a = 0.5 - 0.5 * math.cos(2 * math.pi * lt / 3.2)          # 0 de pie, 1 sentadilla
    ground = 700
    ankle = (400, ground)
    L1, L2, L3 = 190, 190, 215
    th = math.radians(34 * a)
    knee = (ankle[0] + L2 * math.sin(th), ankle[1] - L2 * math.cos(th))
    ph = math.radians(78 * a)
    hip = (knee[0] - L1 * math.sin(ph), knee[1] - L1 * math.cos(ph))
    ps = math.radians(38 * a)
    sho = (hip[0] + L3 * math.sin(ps), hip[1] - L3 * math.cos(ps))
    head = (sho[0] + 26 * math.sin(ps), sho[1] - 62 * math.cos(ps))
    hand = (sho[0] + 40 + 150 * a, sho[1] + 160 * (1 - a) * 0.9 + 6 * a)
    elbow = ((sho[0] + hand[0]) / 2, (sho[1] + hand[1]) / 2 + 20 * (1 - a))
    # suelo
    d.line([sp((120, ground + 26)), sp((680, ground + 26))], fill=SOFT + (200,), width=4 * SS)
    # extremidad trasera (más tenue) y delantera
    def limb(pts, w, base, hi):
        thick(d, pts, w, base + (255,))
        thick(d, [(q[0] - w * 0.16, q[1] - w * 0.1) for q in pts], w * 0.42, hi + (255,))
    for base, hi, dx in (((78, 118, 148), (110, 152, 182), -34), ((205, 225, 240), (248, 252, 255), 0)):
        limb([(ankle[0] + dx, ankle[1]), (knee[0] + dx, knee[1]), (hip[0] + dx, hip[1])], 32, base, hi)
    limb([hip, sho], 46, (205, 225, 240), (248, 252, 255))
    limb([sho, elbow, hand], 26, (205, 225, 240), (248, 252, 255))
    r = 54 * SS
    hx, hy = head[0] * SS, head[1] * SS
    d.ellipse((hx - r, hy - r, hx + r, hy + r), fill=(205, 225, 240, 255))
    d.ellipse((hx - r * 0.65 - 10 * SS, hy - r * 0.7, hx + r * 0.2 - 10 * SS, hy - r * 0.05), fill=(248, 252, 255, 255))
    # articulaciones resaltadas con arco de ángulo en la rodilla
    for p in (hip, knee, ankle):
        r = 15 * SS
        dd.ellipse((p[0] * SS - r, p[1] * SS - r, p[0] * SS + r, p[1] * SS + r), fill=YEL + (255,))
    v1 = (ankle[0] - knee[0], ankle[1] - knee[1])
    v2 = (hip[0] - knee[0], hip[1] - knee[1])
    a1 = math.degrees(math.atan2(v1[1], v1[0]))
    a2 = math.degrees(math.atan2(v2[1], v2[0]))
    rr = 62 * SS
    kx, ky = knee[0] * SS, knee[1] * SS
    lo, hi = sorted((a1, a2))
    if hi - lo > 180:
        lo, hi = hi, lo + 360
    dd.arc((kx - rr, ky - rr, kx + rr, ky + rr), lo, hi, fill=YEL + (255,), width=5 * SS)
    out = Image.alpha_composite(im, halo(dyn))
    od = ImageDraw.Draw(out)
    if sc.get("etiqueta"):
        label(od, sc["etiqueta"], 170, 40)
    # tres conceptos que se encienden por turnos
    words = ["Movimiento", "Fuerza", "Postura"]
    for k, wd in enumerate(words):
        on = int((lt / 3.2 * 3) % 3) == k
        label(od, wd, 150 + k * 250, 760, fill=YEL if on else (70, 108, 136), fg=TEAL_D if on else (200, 220, 235), size=30)
    return out


# ---------------------------------------------------------------- meridianos
def cuerpo_paths():
    smooth_ = lambda p: smooth(p, 3)
    L = [(346, 715), (352, 590), (362, 470), (372, 330), (385, 230), (396, 150)]
    R = [(800 - x, y) for x, y in L]
    AL = [(248, 465), (262, 360), (318, 250), (372, 215), (396, 170)]
    AR = [(800 - x, y) for x, y in AL]
    return [smooth_(p) for p in (L, R, AL, AR)]


def base_cuerpo():
    m = mask_new()
    dm = ImageDraw.Draw(m)
    dm.ellipse((sp((342, 62)), sp((458, 178))), fill=255)
    dm.rounded_rectangle((sp((308, 205)), sp((492, 475))), 60 * SS, fill=255)
    mline(dm, [(376, 180), (424, 180)], 40)
    for mx in (lambda x: x, lambda x: 800 - x):
        mline(dm, [(mx(318), 248), (mx(262), 360), (mx(248), 470)], 46)
        mline(dm, [(mx(360), 450), (mx(352), 590), (mx(346), 722)], 58)
    base = shaded(m, light=(120, 168, 200), dark=(40, 72, 98), r=20)
    d = ImageDraw.Draw(base)
    d.ellipse((sp((342, 62)), sp((458, 178))), outline=(170, 210, 235, 140), width=3 * SS)
    soft(base, lambda x: x.ellipse((sp((340, 70)), sp((420, 140))), fill=(210, 235, 250, 90)), 14)
    return base


def ilu_meridianos(t, lt, sc):
    if "cuerpo" not in _BASES:
        _BASES["cuerpo"] = base_cuerpo()
    im = _BASES["cuerpo"].copy()
    dyn = new_canvas()
    dd = ImageDraw.Draw(im)
    dd2 = ImageDraw.Draw(dyn)
    for p in cuerpo_paths():
        dd.line([sp(q) for q in p], fill=(205, 232, 248, 190), width=3 * SS)
        for k in range(4):
            x, y = along(p, (t * 0.28 + k / 4) % 1.0)
            r = 8 * SS
            dd2.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), fill=YEL + (255,))
    pts = [(400, 66), (250, 455), (550, 455), (352, 590), (448, 590), (346, 712), (454, 712), (400, 330)]
    for i, (x, y) in enumerate(pts):
        ph = (lt * 0.9 + i * 0.37) % 1.0
        r = (12 + 34 * ph) * SS
        dd2.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), outline=YEL + (int(255 * (1 - ph)),), width=4 * SS)
        r0 = 9 * SS
        dd2.ellipse((x * SS - r0, y * SS - r0, x * SS + r0, y * SS + r0), fill=YEL + (255,))
    out = Image.alpha_composite(im, halo(dyn))
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(out), sc["etiqueta"], 190, 40)
    return out


# ---------------------------------------------------------------- puntos de acupuntura (zoom a una zona)
# nombre -> (x, y, pista en español). Coordenadas del lienzo 800x820.
HANZI = {"Yintang": "印堂", "Taiyang": "太陽", "Hegu": "合谷", "Zusanli": "足三里", "Shenmen": "神門"}
CJK = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
PUNTOS = {
    "cara": {"Yintang": (400, 322, "entre las cejas"), "Taiyang": (232, 345, "en la sien"), "Taiyang ": (568, 345, "en la sien")},
    "mano": {"Hegu": (306, 432, "entre el pulgar y el índice")},
    "pierna": {"Zusanli": (436, 292, "cuatro dedos bajo la rodilla, por fuera")},
    "oreja": {"Shenmen": (418, 252, "parte alta de la oreja")},
}


def base_cara():
    m = mask_new()
    dm = ImageDraw.Draw(m)
    dm.ellipse((sp((205, 130)), sp((595, 640))), fill=255)
    for ex in (205, 595):
        dm.ellipse((sp((ex - 30, 340)), sp((ex + 30, 440))), fill=255)
    dm.rounded_rectangle((sp((330, 570)), sp((470, 790))), 40 * SS, fill=255)
    base = shaded(m)
    mh = mask_new()
    dh = ImageDraw.Draw(mh)
    dh.ellipse((sp((186, 96)), sp((614, 470))), fill=255)
    dh.ellipse((sp((228, 188)), sp((572, 540))), fill=0)
    base.alpha_composite(shaded(mh, light=(104, 76, 64), dark=(38, 26, 24), r=14))
    d = ImageDraw.Draw(base)
    soft(base, lambda x: x.ellipse((sp((330, 400)), sp((470, 500))), fill=(150, 100, 80, 90)), 22)   # sombra de nariz
    for sx in (1, -1):
        mx = (lambda x: x) if sx == 1 else (lambda x: 800 - x)
        d.polygon([sp((mx(310), 334)), sp((mx(346), 311)), sp((mx(388), 318)), sp((mx(388), 330)), sp((mx(346), 325)), sp((mx(312), 344))], fill=(62, 42, 34, 255))
        cx = mx(345)
        d.ellipse((sp((cx - 36, 347)), sp((cx + 36, 377))), fill=(252, 250, 247, 255))
        d.ellipse((sp((cx - 12, 349)), sp((cx + 12, 375))), fill=(92, 62, 44, 255))
        d.ellipse((sp((cx - 5, 358)), sp((cx + 5, 368))), fill=(20, 14, 12, 255))
        d.ellipse((sp((cx - 9, 352)), sp((cx - 3, 358))), fill=(255, 255, 255, 255))
        d.arc((sp((cx - 36, 340)), sp((cx + 36, 384))), 200, 340, fill=(80, 52, 42, 255), width=4 * SS)
    d.line([sp((394, 385)), sp((389, 452))], fill=(200, 146, 120, 200), width=4 * SS)
    d.arc((sp((372, 440)), sp((428, 480))), 20, 160, fill=(150, 100, 82, 255), width=4 * SS)
    d.polygon([sp((352, 524)), sp((380, 509)), sp((400, 516)), sp((420, 509)), sp((448, 524)), sp((400, 532))], fill=(190, 100, 102, 255))
    d.ellipse((sp((362, 524)), sp((438, 558))), fill=(206, 122, 120, 255))
    return base


def base_mano():
    m = mask_new()
    dm = ImageDraw.Draw(m)
    dm.rounded_rectangle((sp((300, 330)), sp((520, 600))), 70 * SS, fill=255)
    dm.rounded_rectangle((sp((332, 570)), sp((490, 705))), 40 * SS, fill=255)
    dedos = [([(338, 380), (338, 175)], 46), ([(402, 360), (402, 125)], 48), ([(464, 380), (464, 165)], 46),
             ([(516, 410), (528, 250)], 38), ([(312, 540), (232, 470), (190, 378)], 50)]
    for pts, w in dedos:
        mline(dm, pts, w)
    base = shaded(m, r=16)
    d = ImageDraw.Draw(base)
    for pts, w in dedos:
        x, y = pts[-1]
        d.ellipse((sp((x - w * 0.34, y - 6)), sp((x + w * 0.34, y + 34))), fill=(250, 222, 210, 255), outline=(204, 150, 130, 255), width=2 * SS)
    for x in (338, 402, 464):
        d.line([sp((x - 14, 398)), sp((x + 14, 398))], fill=(190, 136, 112, 200), width=3 * SS)
        d.line([sp((x - 12, 408)), sp((x + 12, 408))], fill=(190, 136, 112, 120), width=2 * SS)
        d.line([sp((x, 430)), sp((x + (5 if x > 400 else -3), 575))], fill=(196, 144, 118, 150), width=4 * SS)
    return base


def base_pierna():
    m = mask_new()
    dm = ImageDraw.Draw(m)
    poly = [(332, 140), (468, 140), (486, 330), (448, 640), (352, 640), (314, 330)]
    dm.polygon([sp(q) for q in smooth(poly, 2)], fill=255)
    dm.ellipse((sp((320, 628)), sp((480, 715))), fill=255)
    base = shaded(m, r=30)
    d = ImageDraw.Draw(base)
    soft(base, lambda x: x.ellipse((sp((356, 78)), sp((444, 176))), fill=(255, 238, 222, 120)), 12)     # rótula
    d.arc((sp((350, 70)), sp((450, 190))), 20, 340, fill=(176, 122, 98, 150), width=3 * SS)
    d.line([sp((400, 215)), sp((397, 620))], fill=(190, 136, 110, 170), width=4 * SS)
    soft(base, lambda x: x.ellipse((sp((318, 260)), sp((372, 440))), fill=(150, 100, 78, 90)), 18)    # gemelo
    for i, x in enumerate((345, 372, 400, 428, 455)):
        d.ellipse((sp((x - 13, 690)), sp((x + 13, 714))), fill=(248, 218, 205, 255), outline=(190, 136, 112, 255), width=2 * SS)
    return base


def base_oreja():
    m = mask_new()
    dm = ImageDraw.Draw(m)
    dm.ellipse((sp((270, 110)), sp((540, 700))), fill=255)
    base = shaded(m, r=28)
    d = ImageDraw.Draw(base)
    d.ellipse((sp((320, 175)), sp((490, 600))), outline=(168, 114, 92, 255), width=5 * SS)       # hélix interno
    soft(base, lambda x: x.ellipse((sp((362, 398)), sp((448, 492))), fill=(150, 96, 78, 110)), 12)   # concha
    d.polygon([sp((380, 232)), sp((456, 246)), sp((408, 300))], fill=(196, 140, 116, 255), outline=(150, 100, 82, 255))
    d.line([sp((360, 330)), sp((395, 255)), sp((440, 200))], fill=(168, 114, 92, 255), width=6 * SS, joint="curve")
    d.ellipse((sp((330, 440)), sp((372, 490))), fill=(214, 160, 136, 255), outline=(150, 100, 82, 255), width=2 * SS)   # trago
    soft(base, lambda x: x.ellipse((sp((310, 580)), sp((500, 690))), fill=(255, 235, 218, 110)), 14)   # lóbulo
    return base


BASES_ZONA = {"cara": base_cara, "mano": base_mano, "pierna": base_pierna, "oreja": base_oreja}


def ilu_punto(t, lt, sc):
    zona = sc["zona"]
    if zona not in _BASES:
        _BASES[zona] = BASES_ZONA[zona]()
    im = _BASES[zona].copy()
    dyn = new_canvas()
    dd = ImageDraw.Draw(dyn)
    elegidos = [n for n in PUNTOS[zona] if (not sc.get("puntos")) or n.strip() in sc["puntos"]]
    for n in elegidos:
        x, y, _ = PUNTOS[zona][n]
        for k in range(3):
            ph = ((lt * 0.7) + k / 3) % 1.0
            r = (16 + 80 * ph) * SS
            dd.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), outline=YEL + (int(255 * (1 - ph) ** 1.3),), width=5 * SS)
        r = (15 + 3 * math.sin(lt * 5)) * SS
        dd.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), fill=YEL + (255,))
        dd.ellipse((x * SS - r * 0.45, y * SS - r * 0.45, x * SS + r * 0.45, y * SS + r * 0.45), fill=(255, 250, 220, 255))
    out = Image.alpha_composite(im, halo(dyn, r=18, k=1.0))
    od = ImageDraw.Draw(out)
    nombres = sorted({n.strip() for n in elegidos})
    pistas = {n.strip(): PUNTOS[zona][n][2] for n in elegidos}
    if len(nombres) == 1 and nombres[0] in HANZI and os.path.exists(CJK):
        fl, fc = font(36 * SS), ImageFont.truetype(CJK, 36 * SS)
        wl, wc = od.textlength(nombres[0], font=fl), od.textlength(HANZI[nombres[0]], font=fc)
        tot, pad, gap = wl + wc, 28 * SS, 18 * SS
        x0 = 400 * SS - (tot + gap) / 2
        od.rounded_rectangle((x0 - pad, 738 * SS, x0 + tot + gap + pad, 806 * SS), 34 * SS, fill=YEL + (255,))
        od.text((x0, 772 * SS), nombres[0], font=fl, fill=TEAL_D, anchor="lm")
        od.text((x0 + wl + gap, 772 * SS), HANZI[nombres[0]], font=fc, fill=TEAL_D, anchor="lm")
    else:
        label(od, nombres[0] if len(nombres) == 1 else " · ".join(nombres), 400, 772, size=36)
    if len(nombres) == 1:
        f = font(26 * SS, False)
        tw = od.textlength(pistas[nombres[0]], font=f)
        od.rounded_rectangle((400 * SS - tw / 2 - 16 * SS, 706 * SS, 400 * SS + tw / 2 + 16 * SS, 742 * SS), 18 * SS, fill=TEAL_D + (225,))
        od.text((400 * SS, 724 * SS), pistas[nombres[0]], font=f, fill=(225, 238, 247, 255), anchor="mm")
    if sc.get("etiqueta"):
        label(od, sc["etiqueta"], 190, 40)
    return out


# ---------------------------------------------------------------- historia: pergamino y yin-yang con estaciones
import random

PERG_COLS = 7


def base_pergamino():
    im = Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))
    soft(im, lambda x: x.ellipse((sp((150, 640)), sp((650, 720))), fill=(0, 0, 0, 0)), 4)
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((sp((190, 650)), sp((610, 705))), fill=(8, 18, 28, 150))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(16 * SS)))
    m = mask_new()
    ImageDraw.Draw(m).rectangle((sp((196, 215)), sp((604, 605))), fill=255)
    papel = shaded(m, light=(251, 240, 214), dark=(212, 182, 134), r=24)
    soft(papel, lambda x: x.rectangle((sp((196, 205)), sp((604, 262))), fill=(80, 50, 30, 150)), 12)     # sombra de la vara superior
    soft(papel, lambda x: x.rectangle((sp((196, 560)), sp((604, 615))), fill=(80, 50, 30, 120)), 12)
    im.alpha_composite(papel)
    for y0, y1 in ((182, 236), (582, 636)):
        mr = mask_new()
        dr = ImageDraw.Draw(mr)
        dr.rounded_rectangle((sp((166, y0)), sp((634, y1))), 26 * SS, fill=255)
        vara = shaded(mr, light=(196, 138, 96), dark=(96, 58, 40), r=11)
        im.alpha_composite(vara)
        d = ImageDraw.Draw(im)
        d.line([sp((190, y0 + 12)), sp((610, y0 + 12))], fill=(236, 190, 150, 170), width=5 * SS)
        for ex in (150, 650):
            d.ellipse((sp((ex - 14, y0 + 4)), sp((ex + 14, y1 - 4))), fill=(238, 214, 170, 255), outline=(150, 108, 76, 255), width=3 * SS)
    return im


def ilu_pergamino(t, lt, sc):
    if "perg" not in _BASES:
        _BASES["perg"] = base_pergamino()
    im = _BASES["perg"].copy()
    d = ImageDraw.Draw(im)
    rnd = random.Random(7)
    total = PERG_COLS * 9
    visibles = int(min(1.0, lt / 3.2) * total)
    n = 0
    for c in range(PERG_COLS):
        x = 250 + c * 50
        y = 272
        for j in range(9):
            h = rnd.choice((14, 20, 26, 18))
            ancho = rnd.choice((18, 24, 30))
            ticks = rnd.random() < 0.4
            if n < visibles:
                lado = rnd.choice((-1, 1))
                d.rounded_rectangle((sp((x - 2.5, y)), sp((x + 2.5, y + h))), 2 * SS, fill=(74, 50, 40, 225))
                d.line([sp((x, y + h * 0.35)), sp((x + lado * ancho * 0.55, y + h * 0.35 + 6))], fill=(74, 50, 40, 215), width=5 * SS)
                if ticks:
                    d.line([sp((x - ancho * 0.45, y + h)), sp((x + ancho * 0.4, y + h - 4))], fill=(74, 50, 40, 200), width=4 * SS)
            n += 1
            y += h + 10
    if lt > 3.0:      # sello rojo
        a = min(1.0, (lt - 3.0) / 0.5)
        sx, sy = 520, 520
        d.rounded_rectangle((sp((sx - 30, sy - 30)), sp((sx + 30, sy + 30))), 8 * SS, fill=(196, 64, 54, int(235 * a)))
        d.rectangle((sp((sx - 17, sy - 17)), sp((sx + 17, sy + 17))), outline=(250, 226, 214, int(230 * a)), width=4 * SS)
        d.rectangle((sp((sx - 6, sy - 6)), sp((sx + 6, sy + 6))), fill=(250, 226, 214, int(230 * a)))
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.alpha_composite(im, (0, int(7 * SS * math.sin(lt * 1.8))))
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(out), sc["etiqueta"], 190, 40)
    return out


def base_yinyang():
    R = 190
    n = 2 * R * SS
    lay = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    clara, osc = (244, 249, 253), (30, 66, 92)
    c = R * SS
    box = (0, 0, n - 1, n - 1)
    d.ellipse(box, fill=clara + (255,))
    d.pieslice(box, 270, 90, fill=osc + (255,))
    r2 = R * SS // 2
    d.ellipse((c - r2, c - 2 * r2, c + r2, c), fill=clara + (255,))
    d.ellipse((c - r2, c, c + r2, c + 2 * r2), fill=osc + (255,))
    r3 = R * SS // 8
    d.ellipse((c - r3, c - r2 - r3, c + r3, c - r2 + r3), fill=osc + (255,))
    d.ellipse((c - r3, c + r2 - r3, c + r3, c + r2 + r3), fill=clara + (255,))
    # volumen: luz arriba a la izquierda, sombra abajo a la derecha
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    lit = 1.12 - 0.34 * np.clip(((xx - c) * 0.6 + (yy - c) * 0.8) / c * 0.5 + 0.5, 0, 1)
    rgb = np.asarray(lay.convert("RGB"), dtype=np.float32) * lit[..., None]
    a = np.asarray(lay.getchannel("A"))
    lay = Image.fromarray(np.dstack([np.clip(rgb, 0, 255), a]).astype(np.uint8), "RGBA")
    ImageDraw.Draw(lay).ellipse(box, outline=(170, 200, 222, 255), width=4 * SS)
    return lay


def ilu_yinyang(t, lt, sc):
    if "yy" not in _BASES:
        _BASES["yy"] = base_yinyang()
    cx, cy = 400, 410
    im = Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((sp((cx - 175, cy + 150)), sp((cx + 175, cy + 215))), fill=(6, 16, 26, 130))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(18 * SS)))
    giro = _BASES["yy"].rotate(-lt * 28, resample=Image.BICUBIC)
    im.alpha_composite(giro, (int((cx - 190) * SS), int((cy - 190) * SS)))
    dyn = new_canvas()
    dd = ImageDraw.Draw(dyn)
    estaciones = [(110, 190, 120), (232, 96, 72), (240, 190, 70), (205, 212, 222), (92, 150, 214)]   # cinco elementos: madera, fuego, tierra, metal, agua
    d = ImageDraw.Draw(im)
    for i, col in enumerate(estaciones):
        ang = lt * 0.55 + i * 2 * math.pi / 5 - math.pi / 2
        x, y = cx + 290 * math.cos(ang), cy + 290 * math.sin(ang)
        r = 30 * SS
        d.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), fill=tuple(int(v * 0.72) for v in col) + (255,))
        r2 = 24 * SS
        d.ellipse((x * SS - r2 - 3 * SS, y * SS - r2 - 3 * SS, x * SS + r2 - 3 * SS, y * SS + r2 - 3 * SS), fill=col + (255,))
        rh = 8 * SS
        d.ellipse((x * SS - 12 * SS - rh, y * SS - 12 * SS - rh, x * SS - 12 * SS + rh, y * SS - 12 * SS + rh), fill=(255, 255, 255, 170))
        dd.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), fill=col + (90,))
    out = Image.alpha_composite(im, halo(dyn, r=16, k=0.8))
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(out), sc["etiqueta"], 190, 40)
    return out


# ---------------------------------------------------------------- guía: personaje propio de AcupunturaChile
GS, GX, GY = 0.78, 120, 806          # escala y posición de los pies en el lienzo 800x820
G_TUN, G_TUN_L, G_TUN_D = (57, 93, 119), (104, 148, 178), (30, 58, 80)
G_PEL, G_PEL_L = (30, 24, 26), (92, 72, 68)


def gt(x, y):
    return (GX + x * GS, GY + y * GS)


def gpoly(pts):
    return [sp(gt(*q)) for q in pts]


def gmask_poly(pts, grow=3):
    m = mask_new()
    ImageDraw.Draw(m).polygon(gpoly(smooth(pts, grow)), fill=255)
    return m


def gmask_ell(cx, cy, rx, ry):
    m = mask_new()
    ImageDraw.Draw(m).ellipse((sp(gt(cx - rx, cy - ry)), sp(gt(cx + rx, cy + ry))), fill=255)
    return m


def gline(d, pts, w, fill):
    d.line([sp(gt(*q)) for q in pts], fill=fill, width=max(1, int(w * GS * SS)), joint="curve")
    for q in (pts[0], pts[-1]):
        r = w * GS * SS / 2
        x, y = sp(gt(*q))
        d.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def base_guia():
    im = Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((sp(gt(-90, -14)), sp(gt(90, 16))), fill=(6, 16, 26, 140))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8 * SS)))
    # piernas y zapatos
    for x0 in (-44, 6):
        im.alpha_composite(shaded(gmask_poly([(x0, -150), (x0 + 38, -150), (x0 + 36, -30), (x0 + 2, -30)], 2), light=(86, 98, 128), dark=(30, 36, 54), r=7))
    for x0, x1 in ((-56, 0), (2, 58)):
        im.alpha_composite(shaded(gmask_ell((x0 + x1) / 2, -16, (x1 - x0) / 2, 17), light=(176, 122, 90), dark=(84, 52, 38), r=6))
    # túnica
    cuerpo = [(-50, -278), (50, -278), (72, -214), (68, -112), (0, -100), (-68, -112), (-72, -214)]
    im.alpha_composite(shaded(gmask_poly(cuerpo, 3), light=G_TUN_L, dark=G_TUN_D, r=16))
    d = ImageDraw.Draw(im)
    im.alpha_composite(shaded(gmask_poly([(-70, -176), (70, -176), (68, -152), (-68, -152)], 1), light=(255, 224, 120), dark=(214, 150, 30), r=5))   # faja amarilla
    im.alpha_composite(shaded(gmask_poly([(-30, -282), (30, -282), (0, -226)], 1), light=(250, 252, 255), dark=(190, 206, 222), r=5))               # cuello blanco
    gline(d, [(-30, -282), (0, -226), (30, -282)], 3, (140, 168, 190, 255))
    # brazo izquierdo (colgando, del lado del lector a la derecha)
    brazo = mask_new()
    mline(ImageDraw.Draw(brazo), [sp(gt(60, -262)), sp(gt(78, -190)), sp(gt(70, -128))] and [gt(60, -262), gt(78, -190), gt(70, -128)], 32 * GS)
    im.alpha_composite(shaded(brazo, light=G_TUN_L, dark=G_TUN_D, r=8))
    im.alpha_composite(shaded(gmask_ell(70, -112, 17, 17), light=SKIN_L, dark=SKIN_D, r=5))
    # cabeza
    im.alpha_composite(shaded(gmask_ell(0, -345, 64, 62), light=SKIN_L, dark=SKIN_D, r=14))
    hair = gmask_ell(0, -362, 71, 70)
    ImageDraw.Draw(hair).ellipse((sp(gt(-58, -386)), sp(gt(58, -280))), fill=0)
    im.alpha_composite(shaded(hair, light=G_PEL_L, dark=G_PEL, r=10))
    im.alpha_composite(shaded(gmask_ell(0, -436, 27, 25), light=G_PEL_L, dark=G_PEL, r=8))                 # moño
    d = ImageDraw.Draw(im)
    d.ellipse((sp(gt(-17, -419)), sp(gt(17, -408))), fill=(255, 205, 60, 255))                             # cinta amarilla
    # cara
    for ex in (-26, 26):
        d.ellipse((sp(gt(ex - 13, -358)), sp(gt(ex + 13, -326))), fill=(252, 250, 247, 255))
        d.ellipse((sp(gt(ex - 9, -355)), sp(gt(ex + 9, -331))), fill=(70, 44, 34, 255))
        d.ellipse((sp(gt(ex - 4.5, -349)), sp(gt(ex + 4.5, -338))), fill=(16, 10, 10, 255))
        d.ellipse((sp(gt(ex - 7, -354)), sp(gt(ex - 1, -347))), fill=(255, 255, 255, 255))
        d.arc((sp(gt(ex - 17, -376)), sp(gt(ex + 17, -344))), 205, 335, fill=(60, 40, 34, 255), width=int(4 * GS * SS))
    for ex in (-42, 42):
        soft(im, lambda x, ex=ex: x.ellipse((sp(gt(ex - 14, -326)), sp(gt(ex + 14, -308))), fill=(230, 110, 110, 150)), 5)
    d.arc((sp(gt(-17, -322)), sp(gt(17, -296))), 20, 160, fill=(150, 70, 70, 255), width=int(4 * GS * SS))
    return im


def guia_layer(lt, gesto):
    if "guia" not in _BASES:
        _BASES["guia"] = base_guia()
    im = _BASES["guia"].copy()
    d = ImageDraw.Draw(im)
    if (lt % 3.4) < 0.13:       # parpadeo
        for ex in (-26, 26):
            d.ellipse((sp(gt(ex - 15, -360)), sp(gt(ex + 15, -324))), fill=SKIN_L + (255,))
            d.arc((sp(gt(ex - 13, -349)), sp(gt(ex + 13, -331))), 10, 170, fill=(60, 40, 34, 255), width=int(4 * GS * SS))
    # brazo animado (del lado izquierdo del lector)
    if gesto == "quieta":
        pts = [(-60, -262), (-80, -192), (-74, -128)]
        mano = pts[-1]
    else:
        pts = [(-60, -262), (-104, -228), (-116 + 14 * math.sin(lt * 7), -318)]
        mano = pts[-1]
    brazo = mask_new()
    mline(ImageDraw.Draw(brazo), [gt(*q) for q in pts], 32 * GS)
    im.alpha_composite(shaded(brazo, light=G_TUN_L, dark=G_TUN_D, r=8))
    im.alpha_composite(shaded(gmask_ell(mano[0], mano[1], 18, 18), light=SKIN_L, dark=SKIN_D, r=5))
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.alpha_composite(im, (0, int(4 * SS * math.sin(lt * 3))))
    return out


def ilu_tarjeta(t, lt, sc):
    """Tarjeta con un ícono de la marca (leaf, moon, body, head, wave, curve) y una etiqueta opcional (MITO, VERDAD...)."""
    im = Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))
    f = SS / 1.15
    ic = icon(sc.get("icono", "leaf"))
    k = 0.8 * f * (1 + 0.025 * math.sin(lt * 2.2))
    ic = ic.resize((int(ic.width * k), int(ic.height * k)), Image.LANCZOS)
    cx = CW * SS // 2 + (60 * SS if sc.get("guia") else 0)
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((cx - 150 * SS, 640 * SS, cx + 150 * SS, 690 * SS), fill=(6, 16, 26, 120))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14 * SS)))
    im.alpha_composite(ic, (cx - ic.width // 2, int(420 * SS - ic.height / 2 + 6 * SS * math.sin(lt * 1.8))))
    if sc.get("chip"):
        kind = {"MITO": "no", "VERDAD": "ok"}.get(sc["chip"], "info")
        pl = chip_layer(sc["chip"], kind, 50)
        pl = pl.resize((int(pl.width * f), int(pl.height * f)), Image.LANCZOS)
        im.alpha_composite(pl, (cx - pl.width // 2, int(100 * SS)))
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(im), sc["etiqueta"], 190, 40)
    return im


# ---------------------------------------------------------------- objetos con luz (estilo oscuro)
def _hoja(d, base, ang, largo, w, col):
    tip = (base[0] + largo * math.cos(ang), base[1] - largo * math.sin(ang))
    mid = (base[0] + largo * 0.5 * math.cos(ang), base[1] - largo * 0.5 * math.sin(ang))
    nx, ny = -math.sin(ang), -math.cos(ang)
    d.polygon([sp(base), sp((mid[0] + nx * w, mid[1] + ny * w)), sp(tip), sp((mid[0] - nx * w, mid[1] - ny * w))], fill=col)


def base_taza():
    m = mask_new()
    dm = ImageDraw.Draw(m)
    dm.pieslice((sp((160, 250)), sp((640, 700))), 0, 180, fill=255)
    dm.ellipse((sp((160, 430)), sp((640, 520))), fill=255)
    dm.ellipse((sp((310, 668)), sp((490, 716))), fill=255)
    base = shaded(m, light=(130, 208, 196), dark=(28, 84, 92), r=34)
    d = ImageDraw.Draw(base)
    d.ellipse((sp((160, 430)), sp((640, 520))), outline=(190, 240, 232, 255), width=4 * SS)
    d.ellipse((sp((184, 442)), sp((616, 508))), fill=(86, 168, 188, 255))
    soft(base, lambda x: x.ellipse((sp((250, 452)), sp((420, 492))), fill=(190, 236, 244, 150)), 10)
    return base


def ilu_taza(t, lt, sc):
    if "taza" not in _BASES:
        _BASES["taza"] = base_taza()
    im = _BASES["taza"].copy()
    dyn = new_canvas()
    dd = ImageDraw.Draw(dyn)
    d = ImageDraw.Draw(im)
    sway = 0.06 * math.sin(lt * 1.4)
    d.line([sp((400, 474)), sp((400 + 22 * math.sin(lt * 1.4), 250))], fill=(150, 200, 100, 255), width=6 * SS)
    for i in range(8):
        y = 462 - i * 27
        x = 400 + 22 * math.sin(lt * 1.4) * (474 - y) / 224
        L = 92 - i * 7
        for s in (1, -1):
            ang = math.pi / 2 - s * (0.95 - i * 0.04) + sway
            _hoja(dd, (x, y), ang, L, 13, (200, 240, 120, 255))
    for k in range(3):
        ph = (lt * 0.5 + k / 3) % 1.0
        rx, ry = (40 + 190 * ph), (8 + 36 * ph)
        dd.ellipse((sp((400 - rx, 476 - ry)), sp((400 + rx, 476 + ry))), outline=(220, 250, 255, int(200 * (1 - ph))), width=3 * SS)
    out = Image.alpha_composite(im, halo(dyn, r=20, k=0.9))
    ov = new_canvas()
    od = ImageDraw.Draw(ov)
    for k in range(3):
        for j in range(26):
            u = j / 26
            ph = (lt * 0.35 + k * 0.33 + u * 0.0) % 1.0
            y = 430 - 300 * (u * 0.9 + 0.1 * ph)
            x = 330 + k * 70 + 18 * math.sin(u * 7 + lt * 1.6 + k * 2)
            r = (10 + 22 * u) * SS
            od.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), fill=(236, 244, 250, int(46 * (1 - u))))
    out = Image.alpha_composite(out, ov.filter(ImageFilter.GaussianBlur(5 * SS)))
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(out), sc["etiqueta"], 190, 40)
    return out


def ilu_moxa(t, lt, sc):
    if "moxa" not in _BASES:
        m = mask_new()
        dm = ImageDraw.Draw(m)
        mline(dm, [(220, 650), (520, 340)], 74)
        dm.ellipse((sp((170, 660)), sp((440, 730))), fill=255)
        b = shaded(m, light=(246, 232, 200), dark=(150, 118, 84), r=14)
        d0 = ImageDraw.Draw(b)
        for k in range(7):
            u = 0.15 + k * 0.11
            x, y = 220 + 300 * u, 650 - 310 * u
            d0.line([sp((x - 22, y - 22)), sp((x + 22, y + 22))], fill=(170, 138, 100, 140), width=3 * SS)
        _BASES["moxa"] = b
    im = _BASES["moxa"].copy()
    dyn = new_canvas()
    dd = ImageDraw.Draw(dyn)
    pulse = 0.85 + 0.15 * math.sin(lt * 5)
    for r, col in ((56, (255, 110, 30, 150)), (38, (255, 160, 50, 220)), (22, (255, 226, 130, 255))):
        r *= pulse * SS
        dd.ellipse((540 * SS - r, 322 * SS - r, 540 * SS + r, 322 * SS + r), fill=col)
    for k in range(6):
        ph = (lt * 0.9 + k / 6) % 1.0
        x = 540 + 70 * ph + 20 * math.sin(lt * 6 + k * 3)
        y = 322 - 160 * ph
        dd.ellipse((x * SS - 4 * SS, y * SS - 4 * SS, x * SS + 4 * SS, y * SS + 4 * SS), fill=(255, 190, 80, int(255 * (1 - ph))))
    out = Image.alpha_composite(im, halo(dyn, r=26, k=1.0))
    ov = new_canvas()
    od = ImageDraw.Draw(ov)
    for k in range(2):
        for j in range(30):
            u = j / 30
            y = 300 - 280 * u
            x = 548 + 38 * math.sin(u * 6 + lt * 1.3 + k * 3) + u * 70
            r = (8 + 26 * u) * SS
            od.ellipse((x * SS - r, y * SS - r, x * SS + r, y * SS + r), fill=(215, 218, 226, int(70 * (1 - u))))
    out = Image.alpha_composite(out, ov.filter(ImageFilter.GaussianBlur(6 * SS)))
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(out), sc["etiqueta"], 190, 40)
    return out


def ilu_ventosas(t, lt, sc):
    if "ventosas" not in _BASES:
        m = mask_new()
        dm = ImageDraw.Draw(m)
        poly = [(170, 190), (630, 190), (585, 430), (530, 740), (270, 740), (215, 430)]
        dm.polygon([sp(q) for q in smooth(poly, 3)], fill=255)
        b = shaded(m, r=40)
        d0 = ImageDraw.Draw(b)
        d0.line([sp((400, 170)), sp((400, 735))], fill=(160, 106, 84, 150), width=5 * SS)
        for y in range(200, 730, 38):
            d0.ellipse((sp((394, y)), sp((406, y + 12))), fill=(150, 98, 78, 190))
        _BASES["ventosas"] = b
    im = _BASES["ventosas"].copy()
    d = ImageDraw.Draw(im)
    for (cx, cy) in ((330, 440), (470, 440), (330, 580), (470, 580)):
        r = 64 + 1.5 * math.sin(lt * 1.5 + cx)
        d.ellipse((sp((cx - r + 10, cy - r + 14)), sp((cx + r + 10, cy + r + 14))), fill=(60, 24, 20, 70))
        d.ellipse((sp((cx - r, cy - r)), sp((cx + r, cy + r))), fill=(196, 96, 88, 255))
        d.ellipse((sp((cx - r * 0.72, cy - r * 0.72)), sp((cx + r * 0.72, cy + r * 0.72))), fill=(150, 56, 60, 255))
        d.ellipse((sp((cx - r, cy - r)), sp((cx + r, cy + r))), fill=(200, 230, 245, 70), outline=(232, 246, 255, 235), width=5 * SS)
        d.arc((sp((cx - r * 0.82, cy - r * 0.82)), sp((cx + r * 0.82, cy + r * 0.82))), 200, 260, fill=(255, 255, 255, 230), width=6 * SS)
    glow = new_canvas()
    dd = ImageDraw.Draw(glow)
    ph = (lt * 0.6) % 1.0
    for (cx, cy) in ((330, 440), (470, 440), (330, 580), (470, 580)):
        r = (70 + 40 * ph) * SS
        dd.ellipse((cx * SS - r, cy * SS - r, cx * SS + r, cy * SS + r), outline=YEL + (int(200 * (1 - ph)),), width=4 * SS)
    out = Image.alpha_composite(im, halo(glow, r=16, k=0.8))
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(out), sc["etiqueta"], 190, 40)
    return out


def ilu_agujas(t, lt, sc):
    if "agujas" not in _BASES:
        m = mask_new()
        dm = ImageDraw.Draw(m)
        dm.rounded_rectangle((sp((70, 470)), sp((730, 740))), 60 * SS, fill=255)
        b = shaded(m, r=30)
        d0 = ImageDraw.Draw(b)
        _BASES["agujas"] = b
    im = _BASES["agujas"].copy()
    d = ImageDraw.Draw(im)
    dyn = new_canvas()
    dd = ImageDraw.Draw(dyn)
    for i, x in enumerate((190, 290, 400, 510, 610)):
        u = min(1.0, max(0.0, (lt - 0.15 * i) / 0.5))
        top = (x + 72, 170 + 20 * (1 - u) - 40 * (1 - u))
        ins = (x, 480)
        tip = (x - 18 * u, 480 + 70 * u)
        d.line([sp(ins), sp(tip)], fill=(205, 214, 224, 150), width=3 * SS)
        d.line([sp(top), sp(ins)], fill=(228, 235, 242, 255), width=5 * SS)
        d.line([sp(top), sp((top[0] + 12, top[1] - 16))], fill=(240, 196, 80, 255), width=10 * SS)
        d.line([sp((top[0] + 10, top[1] - 30)), sp((top[0] + 16, top[1] - 8))], fill=(250, 214, 110, 255), width=8 * SS)
        ph = (lt * 0.8 + i * 0.2) % 1.0
        r = (14 + 46 * ph) * SS
        dd.ellipse((ins[0] * SS - r, ins[1] * SS - r, ins[0] * SS + r, ins[1] * SS + r), outline=YEL + (int(230 * (1 - ph)),), width=4 * SS)
        r0 = 9 * SS
        dd.ellipse((ins[0] * SS - r0, ins[1] * SS - r0, ins[0] * SS + r0, ins[1] * SS + r0), fill=YEL + (255,))
    out = Image.alpha_composite(im, halo(dyn, r=18, k=1.0))
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(out), sc["etiqueta"], 190, 40)
    return out


def con_aviso(out, sc):
    """Etiqueta grande con insignia (callout) y/o dato destacado bajo la ilustración, como en las referencias."""
    f = SS / 1.15
    if sc.get("callout"):
        kind = sc.get("callout_tipo", "ok")
        pl = chip_layer(sc["callout"], kind, 44)
        pl = pl.resize((int(pl.width * f), int(pl.height * f)), Image.LANCZOS)
        out.alpha_composite(pl, (int(CW * SS / 2 - pl.width / 2), int(772 * SS - pl.height / 2)))
    if sc.get("dato"):
        tl = text_layer(sc["dato"], 58, color=(255, 214, 90), hl_color=(255, 240, 170), maxw=700, line_h=1.1, stroke=0)
        bw, bh = tl.width + 70, tl.height + 26
        box = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        ImageDraw.Draw(box).rounded_rectangle((0, 0, bw - 1, bh - 1), 26, fill=(18, 16, 10, 235), outline=(214, 170, 60, 255), width=4)
        box.alpha_composite(tl, (35, 6))
        box = box.resize((int(box.width * f), int(box.height * f)), Image.LANCZOS)
        out.alpha_composite(box, (int(CW * SS / 2 - box.width / 2), int(735 * SS - box.height / 2)))
    return out


def con_cuenta(out, u, total):
    """Cuenta regresiva (anillo que se vacía y número grande) arriba a la derecha de la ilustración."""
    cx, cy, r = 690 * SS, 120 * SS, 92 * SS
    d = ImageDraw.Draw(out)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=TEAL_D + (235,))
    resta = max(0.0, total - u)
    d.arc((cx - r, cy - r, cx + r, cy + r), -90, -90 + 360 * resta / total, fill=YEL + (255,), width=14 * SS)
    d.text((cx, cy), str(max(0, math.ceil(resta))), font=font(88 * SS), fill=(255, 255, 255, 255), anchor="mm")
    return out


# ---------------------------------------------------------------- CUENTO: personajes animados (títeres propios)
K = 0.88                       # escala de los personajes
RT, RH, RA = 170, 150, 150     # radio (unidades de lienzo) de los sprites de torso, cabeza y brazo
PISO = 695                     # y del piso
_PJ = {}


def _cc(R, x, y):
    return ((R + x * K) * SS, (R + y * K) * SS)


def _msk(R):
    return Image.new("L", (2 * R * SS, 2 * R * SS), 0)


def over(dst, spr, x, y):
    """alpha_composite que admite posiciones fuera del lienzo."""
    x, y = int(x), int(y)
    sx0, sy0 = max(0, -x), max(0, -y)
    sx1, sy1 = min(spr.width, dst.width - x), min(spr.height, dst.height - y)
    if sx1 <= sx0 or sy1 <= sy0:
        return
    dst.alpha_composite(spr.crop((sx0, sy0, sx1, sy1)), (x + sx0, y + sy0))


PJ = {
    "doc": dict(rl=(160, 206, 170), rd=(56, 108, 84), faja=((214, 170, 112), (132, 88, 52)), trim=(255, 226, 150)),
    "huangdi": dict(rl=(240, 196, 70), rd=(160, 104, 20), faja=((200, 60, 60), (120, 24, 34)), trim=(255, 236, 170)),
    "duque": dict(rl=(214, 70, 76), rd=(112, 24, 38), faja=((255, 214, 96), (186, 130, 30)), trim=(255, 214, 96)),
    "dong": dict(rl=(124, 176, 214), rd=(40, 82, 122), faja=((214, 170, 112), (132, 88, 52)), trim=(255, 226, 150)),
    "huatuo": dict(rl=(150, 130, 200), rd=(64, 48, 110), faja=((214, 170, 112), (132, 88, 52)), trim=(255, 226, 150)),
    "shennong": dict(rl=(120, 190, 110), rd=(40, 100, 60), faja=((214, 170, 112), (132, 88, 52)), trim=(255, 226, 150)),
    "simiao": dict(rl=(236, 190, 96), rd=(150, 96, 36), faja=((120, 150, 110), (62, 88, 60)), trim=(255, 236, 170)),
    "wupu": dict(rl=(120, 190, 170), rd=(36, 100, 92), faja=((240, 206, 150), (160, 116, 66)), trim=(250, 224, 190)),
    "aldeano": dict(rl=(206, 156, 100), rd=(112, 74, 46), faja=((120, 150, 110), (62, 88, 60)), trim=(226, 200, 160)),
    "vecina": dict(rl=(190, 130, 180), rd=(98, 56, 104), faja=((240, 206, 150), (160, 116, 66)), trim=(250, 224, 190)),
}


def spr_torso(kind):
    k = ("torso", kind)
    if k in _PJ:
        return _PJ[k]
    c, R = PJ[kind], RT
    m = _msk(R)
    ImageDraw.Draw(m).polygon([_cc(R, *q) for q in smooth([(-52, -150), (52, -150), (72, -60), (86, 100), (-86, 100), (-72, -60)], 3)], fill=255)
    im = shaded(m, light=c["rl"], dark=c["rd"], r=14)
    # faja
    fm = _msk(R)
    ImageDraw.Draw(fm).polygon([_cc(R, *q) for q in [(-74, -10), (74, -10), (75, 22), (-75, 22)]], fill=255)
    im.alpha_composite(shaded(fm, light=c["faja"][0], dark=c["faja"][1], r=5))
    # cuello blanco en V
    vm = _msk(R)
    ImageDraw.Draw(vm).polygon([_cc(R, *q) for q in [(-30, -152), (30, -152), (0, -96)]], fill=255)
    im.alpha_composite(shaded(vm, light=(252, 252, 255), dark=(190, 204, 220), r=5))
    d = ImageDraw.Draw(im)
    d.line([_cc(R, -30, -152), _cc(R, 0, -96), _cc(R, 30, -152)], fill=(130, 150, 170, 255), width=3 * SS)
    if kind in ("duque", "huangdi"):
        for r_, col in ((26, (255, 226, 130)), (17, (200, 40, 50)), (9, (255, 226, 130))):
            x0, y0 = _cc(R, -r_, -70 - r_)
            x1, y1 = _cc(R, r_, -70 + r_)
            d.ellipse((x0, y0, x1, y1), fill=col + (255,))
        fm2 = _msk(R)
        ImageDraw.Draw(fm2).polygon([_cc(R, *q) for q in [(-85, 80), (85, 80), (86, 98), (-86, 98)]], fill=255)
        im.alpha_composite(shaded(fm2, light=(255, 226, 130), dark=(190, 134, 36), r=4))
    elif kind in ("doc", "dong", "huatuo", "shennong", "simiao"):
        # morral de hierbas
        d.line([_cc(R, -38, -140), _cc(R, 52, 36)], fill=(120, 80, 48, 255), width=int(9 * K * SS))
        for ang, ln in ((100, 40), (70, 46), (125, 34)):
            _hoja(d, ((R + 52 * K) * SS / SS, (R + 28 * K)), math.radians(ang), ln * K, 8 * K, (96, 190, 120, 255))
        pm = _msk(R)
        ImageDraw.Draw(pm).ellipse((_cc(R, 28, 28)[0], _cc(R, 28, 28)[1], _cc(R, 76, 84)[0], _cc(R, 76, 84)[1]), fill=255)
        im.alpha_composite(shaded(pm, light=(190, 140, 90), dark=(104, 68, 40), r=6))
    _PJ[k] = im
    return im


def spr_brazo(kind):
    k = ("brazo", kind)
    if k in _PJ:
        return _PJ[k]
    c, R = PJ[kind], RA
    m = _msk(R)
    ImageDraw.Draw(m).polygon([_cc(R, *q) for q in smooth([(-17, 0), (17, 0), (32, 118), (-32, 118)], 2)], fill=255)
    im = shaded(m, light=c["rl"], dark=c["rd"], r=8)
    cm = _msk(R)
    ImageDraw.Draw(cm).polygon([_cc(R, *q) for q in [(-31, 100), (31, 100), (33, 120), (-33, 120)]], fill=255)
    im.alpha_composite(shaded(cm, light=c["trim"], dark=(190, 140, 50), r=4))
    hm = _msk(R)
    ImageDraw.Draw(hm).ellipse((_cc(R, -15, 114)[0], _cc(R, -15, 114)[1], _cc(R, 15, 146)[0], _cc(R, 15, 146)[1]), fill=255)
    im.alpha_composite(shaded(hm, light=SKIN_L, dark=SKIN_D, r=4))
    _PJ[k] = im
    return im


def spr_cabeza(kind, expr, ab=False, bl=False):
    k = ("cab", kind, expr, ab, bl)
    if k in _PJ:
        return _PJ[k]
    R = RH
    cy = -52                                     # centro de la cabeza respecto del cuello (centro del sprite)
    im = Image.new("RGBA", (2 * R * SS, 2 * R * SS), (0, 0, 0, 0))

    def ell(cx, cyy, rx, ry, light, dark, r=8):
        m = _msk(R)
        ImageDraw.Draw(m).ellipse((_cc(R, cx - rx, cyy - ry)[0], _cc(R, cx - rx, cyy - ry)[1], _cc(R, cx + rx, cyy + ry)[0], _cc(R, cx + rx, cyy + ry)[1]), fill=255)
        im.alpha_composite(shaded(m, light=light, dark=dark, r=r))

    ell(0, -18, 20, 24, SKIN_D, (120, 80, 64), 4)                    # cuello
    for ex in (-44, 44):
        ell(ex, cy + 4, 8, 12, SKIN_L, SKIN_D, 3)                    # orejas
    ell(0, cy, 44, 47, SKIN_L, SKIN_D, 14)                           # cara
    d = ImageDraw.Draw(im)

    def C(x, y):
        return _cc(R, x, cy + y)

    if kind == "doc":
        ell(0, cy - 30, 48, 36, (240, 240, 246), (150, 156, 176), 8)   # pelo canoso
        face_cut = _msk(R)
        ImageDraw.Draw(face_cut).ellipse((C(-40, -22)[0], C(-40, -22)[1], C(40, 44)[0], C(40, 44)[1]), fill=255)
        ell(0, cy - 66, 20, 18, (240, 240, 246), (150, 156, 176), 6)   # moño
        ell(0, cy - 48, 30, 6, (96, 190, 120), (46, 120, 78), 3)       # cinta verde
        d = ImageDraw.Draw(im)
        # cara encima del pelo (frente)
        ell(0, cy + 4, 38, 40, SKIN_L, SKIN_D, 10)
        d = ImageDraw.Draw(im)
    elif kind in ("dong", "aldeano", "vecina", "huatuo", "wupu", "shennong", "simiao"):
        pelo = ((150, 146, 156), (70, 66, 76)) if kind == "huatuo" else ((84, 70, 76), (24, 18, 24))
        ell(0, cy - 30, 48, 36, pelo[0], pelo[1], 8)
        ell(0, cy - 66, 20, 18, pelo[0], pelo[1], 6)
        if kind == "vecina":
            for sx in (-40, 40):
                ell(sx, cy + 6, 12, 34, pelo[0], pelo[1], 5)
            ell(18, cy - 70, 7, 7, (255, 150, 150), (190, 60, 80), 2)
        cinta = {"dong": ((255, 214, 96), (186, 130, 30)), "aldeano": ((200, 150, 100), (120, 80, 50)), "vecina": ((240, 206, 150), (160, 116, 66)), "huatuo": ((150, 110, 210), (70, 44, 120)), "wupu": ((96, 190, 120), (46, 120, 78)), "shennong": ((120, 200, 100), (46, 120, 60)), "simiao": ((255, 214, 96), (186, 130, 30))}[kind]
        ell(0, cy - 48, 30, 6, cinta[0], cinta[1], 3)
        ell(0, cy + 4, 38, 40, SKIN_L, SKIN_D, 10)
        d = ImageDraw.Draw(im)
    else:
        # sombrero del duque: tabla plana con borlas
        sm = _msk(R)
        ImageDraw.Draw(sm).polygon([C(-48, -34), (C(48, -34)), C(40, -62), C(-40, -62)], fill=255)
        im.alpha_composite(shaded(sm, light=(60, 52, 60), dark=(18, 14, 20), r=6))
        bm = _msk(R)
        ImageDraw.Draw(bm).polygon([C(-74, -70), C(74, -70), C(74, -60), C(-74, -60)], fill=255)
        im.alpha_composite(shaded(bm, light=(46, 40, 48), dark=(14, 10, 16), r=3))
        gm = _msk(R)
        ImageDraw.Draw(gm).polygon([C(-48, -40), C(48, -40), C(48, -33), C(-48, -33)], fill=255)
        im.alpha_composite(shaded(gm, light=(255, 226, 130), dark=(190, 134, 36), r=3))
        d = ImageDraw.Draw(im)
        for sx in (-70, 70):
            for j in range(5):
                x0, y0 = C(sx - 4, -58 + j * 13)
                x1, y1 = C(sx + 4, -50 + j * 13)
                d.ellipse((x0, y0, x1, y1), fill=(250, 240, 214, 255))
    # ojos
    esc = 1.0
    abierto = {"sorpresa": 1.3, "enojo": 0.8, "triste": 0.85, "grita": 0.9, "enfermo": 0.5}.get(expr, 1.0)
    mir = {"triste": (0, 4), "preocupado": (3, 0), "enojo": (-3, 0), "enfermo": (0, 5), "grita": (-2, 0)}.get(expr, (0, 0))
    for ex in (-18, 18):
        if bl:
            d.arc((C(ex - 11, -12)[0], C(ex - 11, -12)[1], C(ex + 11, 2)[0], C(ex + 11, 2)[1]), 15, 165, fill=(70, 44, 34, 255), width=int(4 * K * SS))
            continue
        d.ellipse((C(ex - 11, -6 - 10 * abierto)[0], C(ex - 11, -6 - 10 * abierto)[1], C(ex + 11, -6 + 10 * abierto)[0], C(ex + 11, -6 + 10 * abierto)[1]), fill=(252, 250, 247, 255))
        px, py = ex + mir[0], -6 + mir[1]
        d.ellipse((C(px - 7, py - 7)[0], C(px - 7, py - 7)[1], C(px + 7, py + 7)[0], C(px + 7, py + 7)[1]), fill=(70, 44, 34, 255))
        d.ellipse((C(px - 3.5, py - 3.5)[0], C(px - 3.5, py - 3.5)[1], C(px + 3.5, py + 3.5)[0], C(px + 3.5, py + 3.5)[1]), fill=(16, 10, 10, 255))
        d.ellipse((C(px - 5, py - 5)[0], C(px - 5, py - 5)[1], C(px - 1, py - 1)[0], C(px - 1, py - 1)[1]), fill=(255, 255, 255, 255))
    # cejas
    bc = (236, 236, 244, 255) if kind == "doc" else (30, 22, 24, 255)
    if kind in ("dong", "aldeano", "vecina", "huatuo", "wupu"):
        bc = (40, 30, 32, 255)
    bw = int((5 if kind == "duque" else 4) * K * SS)
    for sgn in (-1, 1):
        if expr in ("enojo", "grita"):
            pts = [C(sgn * 30, -34 if expr == "grita" else -30), C(sgn * 8, -17 if expr == "grita" else -20)]
        elif expr in ("preocupado", "enfermo"):
            pts = [C(sgn * 30, -22), C(sgn * 8, -31)]
        elif expr == "sorpresa":
            pts = [C(sgn * 28, -34), C(sgn * 10, -37)]
        elif expr == "triste":
            pts = [C(sgn * 30, -24), C(sgn * 9, -30)]
        else:
            pts = [C(sgn * 28, -28), C(sgn * 9, -29)]
        d.line(pts, fill=bc, width=bw)
    # mejillas y boca
    for ex in (-28, 28):
        soft(im, lambda x, ex=ex: x.ellipse((C(ex - 9, 6)[0], C(ex - 9, 6)[1], C(ex + 9, 16)[0], C(ex + 9, 16)[1]), fill=(230, 110, 110, 140)), 4)
    d = ImageDraw.Draw(im)
    mc = (140, 64, 64, 255)
    if expr == "grita":
        d.ellipse((C(-13, 16)[0], C(-13, 16)[1], C(13, 42)[0], C(13, 42)[1]), fill=(110, 30, 40, 255))
        d.ellipse((C(-8, 31)[0], C(-8, 31)[1], C(8, 42)[0], C(8, 42)[1]), fill=(220, 100, 110, 255))
        d.rectangle((C(-9, 16)[0], C(-9, 16)[1], C(9, 21)[0], C(9, 21)[1]), fill=(250, 246, 240, 255))
    elif expr == "sorpresa":
        d.ellipse((C(-7, 18)[0], C(-7, 18)[1], C(7, 34)[0], C(7, 34)[1]), fill=(110, 40, 44, 255))
    elif ab:
        d.ellipse((C(-8, 20)[0], C(-8, 20)[1], C(8, 32)[0], C(8, 32)[1]), fill=(110, 40, 44, 255))
    elif expr in ("enojo", "triste", "preocupado", "enfermo"):
        d.arc((C(-11, 22)[0], C(-11, 22)[1], C(11, 38)[0], C(11, 38)[1]), 200, 340, fill=mc, width=int(4 * K * SS))
    else:
        d.arc((C(-10, 14)[0], C(-10, 14)[1], C(10, 28)[0], C(10, 28)[1]), 20, 160, fill=mc, width=int(4 * K * SS))
    # barba / bigote
    if kind == "doc":
        bm2 = _msk(R)
        ImageDraw.Draw(bm2).polygon([C(-14, 30), C(14, 30), C(8, 74), C(0, 88), C(-8, 74)], fill=255)
        im.alpha_composite(shaded(bm2, light=(246, 246, 252), dark=(160, 166, 184), r=4))
        d = ImageDraw.Draw(im)
        d.arc((C(-22, 10)[0], C(-22, 10)[1], C(0, 26)[0], C(0, 26)[1]), 200, 340, fill=(226, 226, 236, 255), width=int(5 * K * SS))
        d.arc((C(0, 10)[0], C(0, 10)[1], C(22, 26)[0], C(22, 26)[1]), 200, 340, fill=(226, 226, 236, 255), width=int(5 * K * SS))
    elif kind in ("dong", "huatuo", "shennong", "simiao"):
        bm2 = _msk(R)
        if kind == "huatuo":
            ImageDraw.Draw(bm2).polygon([C(-15, 32), C(15, 32), C(8, 66), C(0, 80), C(-8, 66)], fill=255)
            im.alpha_composite(shaded(bm2, light=(170, 166, 176), dark=(80, 76, 88), r=4))
        else:
            ImageDraw.Draw(bm2).polygon([C(-13, 36), C(13, 36), C(6, 56), C(0, 64), C(-6, 56)], fill=255)
            im.alpha_composite(shaded(bm2, light=(84, 70, 76), dark=(24, 18, 24), r=4))
        d = ImageDraw.Draw(im)
        d.arc((C(-20, 11)[0], C(-20, 11)[1], C(0, 25)[0], C(0, 25)[1]), 200, 340, fill=(46, 34, 38, 255), width=int(4 * K * SS))
        d.arc((C(0, 11)[0], C(0, 11)[1], C(20, 25)[0], C(20, 25)[1]), 200, 340, fill=(46, 34, 38, 255), width=int(4 * K * SS))
    elif kind in ("aldeano", "vecina", "wupu"):
        pass
    else:
        d.arc((C(-26, 8)[0], C(-26, 8)[1], C(0, 24)[0], C(0, 24)[1]), 200, 345, fill=(30, 22, 24, 255), width=int(6 * K * SS))
        d.arc((C(0, 8)[0], C(0, 8)[1], C(26, 24)[0], C(26, 24)[1]), 195, 340, fill=(30, 22, 24, 255), width=int(6 * K * SS))
        d.polygon([C(-5, 34), C(5, 34), C(0, 50)], fill=(30, 22, 24, 255))
    if expr == "enfermo":
        a = np.asarray(im, dtype=np.float32).copy()
        a[..., 0] *= 0.80
        a[..., 1] = np.minimum(255, a[..., 1] * 1.02 + 6)
        a[..., 2] *= 0.82
        im = Image.fromarray(a.astype(np.uint8), "RGBA")
    _PJ[k] = im
    return im


def _rot(spr, ang):
    return spr.rotate(ang, resample=Image.BICUBIC) if ang else spr


def personaje(kind, x, hip_y, lt, alpha=1.0, walk=0.0, aF=8.0, aB=-8.0, head=0.0, expr="neutral", sentado=False,
              habla=False, lean=0.0, oscuro=0.0):
    """Capa con un personaje armado con partes. x/hip_y son la cadera; walk>0 anima el paso; habla mueve la boca; lean inclina el cuerpo."""
    lay = new_canvas()
    fase = lt * 9.0
    s = math.sin(fase) * walk
    bob = abs(math.sin(fase)) * 7 * walk + math.sin(lt * 2.2) * 2
    hx, hy = x, hip_y - bob
    d = ImageDraw.Draw(lay)
    if not sentado:                                      # zapatos
        for sg in (-1, 1):
            off = sg * 26 + sg * 24 * s
            lift = max(0.0, -sg * math.cos(fase)) * 8 * walk
            cx, cy = hx + off * K, hy + 118 * K - lift
            d.ellipse(((cx - 24 * K) * SS, (cy - 11 * K) * SS, (cx + 24 * K) * SS, (cy + 11 * K) * SS), fill=(58, 40, 34, 255))
    tor = spr_torso(kind)
    over(lay, tor, hx * SS - tor.width / 2, hy * SS - tor.height / 2)
    ab = bool(habla and math.sin(lt * 15 + (0 if kind == "doc" else 2)) > 0.0)
    bl = ((lt + (1.3 if kind == "duque" else 0.0)) % 3.2) < 0.14
    cab = _rot(spr_cabeza(kind, expr, ab, bl), head)
    ny = hy - 150 * K
    over(lay, cab, hx * SS - cab.width / 2, ny * SS - cab.height / 2)
    br = spr_brazo(kind)
    for lado, ang in ((-1, aB), (1, aF)):
        b = _rot(br, ang)
        over(lay, b, (hx + lado * 52 * K) * SS - b.width / 2, (hy - 142 * K) * SS - b.height / 2)
    if lean:
        lay = lay.rotate(lean, center=(hx * SS, hy * SS), resample=Image.BICUBIC)
    if oscuro > 0:
        a = np.asarray(lay, dtype=np.float32).copy()
        a[..., :3] *= (1 - oscuro)
        lay = Image.fromarray(a.astype(np.uint8), "RGBA")
    if alpha < 1.0:
        lay.putalpha(lay.getchannel("A").point(lambda v: int(v * max(0.0, alpha))))
    return lay


def _palacio(trono=True):
    key = ("palacio", trono)
    if key in _BASES:
        return _BASES[key]
    im = new_canvas()
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((sp((20, 640)), sp((780, 735))), fill=(4, 10, 18, 150))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10 * SS)))
    # ventana redonda con luna (fondo)
    wm = mask_new()
    ImageDraw.Draw(wm).ellipse((sp((242, 170)), sp((418, 346))), fill=255)
    ven = shaded(wm, light=(52, 96, 122), dark=(10, 28, 44), r=26)
    dv = ImageDraw.Draw(ven)
    dv.ellipse((sp((330, 200)), sp((384, 254))), fill=(236, 240, 250, 255))
    dv.ellipse((sp((344, 194)), sp((402, 252))), fill=(30, 62, 84, 255))
    for (sx, sy) in ((284, 214), (300, 306), (386, 292), (262, 268)):
        dv.ellipse((sp((sx - 2, sy - 2)), sp((sx + 2, sy + 2))), fill=(220, 232, 250, 220))
    dv.ellipse((sp((242, 170)), sp((418, 346))), outline=(255, 214, 96, 255), width=6 * SS)
    im.alpha_composite(ven)
    ImageDraw.Draw(im).rounded_rectangle((sp((24, 690)), sp((776, 702))), 6 * SS, fill=(24, 40, 56, 255))
    base = Image.new("RGBA", im.size, (0, 0, 0, 0))
    if trono:
        m = mask_new()
        ImageDraw.Draw(m).rounded_rectangle((sp((476, 190)), sp((706, 640))), 40 * SS, fill=255)
        tr = shaded(m, light=(150, 40, 52), dark=(70, 14, 28), r=22)
        d = ImageDraw.Draw(tr)
        d.rounded_rectangle((sp((476, 190)), sp((706, 640))), 40 * SS, outline=(255, 214, 96, 255), width=6 * SS)
        d.rounded_rectangle((sp((498, 214)), sp((684, 600))), 30 * SS, outline=(255, 214, 96, 150), width=3 * SS)
        im.alpha_composite(tr)
        bm = mask_new()
        ImageDraw.Draw(bm).rounded_rectangle((sp((440, 612)), sp((742, 702))), 14 * SS, fill=255)
        base = shaded(bm, light=(182, 50, 62), dark=(84, 18, 30), r=14)
        ImageDraw.Draw(base).rounded_rectangle((sp((440, 612)), sp((742, 702))), 14 * SS, outline=(255, 214, 96, 255), width=5 * SS)
        ImageDraw.Draw(base).line([sp((450, 640)), sp((732, 640))], fill=(255, 214, 96, 200), width=3 * SS)
    _BASES[key] = (im, base)
    return _BASES[key]


def linterna(im, lt, brillo=1.0):
    fl = (0.85 + 0.15 * math.sin(lt * 9.0) * math.sin(lt * 3.1)) * brillo
    gl = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(gl).ellipse((sp((70, 50)), sp((200, 180))), fill=(255, 170, 70, int(120 * fl)))
    im.alpha_composite(gl.filter(ImageFilter.GaussianBlur(26 * SS)))
    d = ImageDraw.Draw(im)
    sw = math.sin(lt * 1.4) * 4
    d.line([sp((135 + sw, 0)), sp((135 + sw, 60))], fill=(210, 170, 90, 255), width=3 * SS)
    d.rounded_rectangle((sp((108 + sw, 60)), sp((162 + sw, 122))), 18 * SS, fill=(214, 60, 52, 255), outline=(255, 214, 96, 255), width=3 * SS)
    d.ellipse((sp((122 + sw, 76)), sp((148 + sw, 106))), fill=(255, min(255, int(190 * fl) + 40), 90, 255))
    d.rectangle((sp((120 + sw, 120)), sp((150 + sw, 126))), fill=(255, 214, 96, 255))


def chispas(im, lt):
    """Motas de luz cálidas que suben por el salón."""
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for i in range(18):
        x0 = (i * 97) % 760 + 20
        y = 700 - (lt * (22 + (i % 5) * 7) + i * 61) % 640
        x = x0 + 16 * math.sin(lt * 1.2 + i)
        r = 2 + (i % 3)
        a = int(80 + 120 * (0.5 + 0.5 * math.sin(lt * 3 + i)))
        d.ellipse(((x - r) * SS, (y - r) * SS, (x + r) * SS, (y + r) * SS), fill=(255, 214, 140, a))
    im.alpha_composite(lay.filter(ImageFilter.GaussianBlur(1.2 * SS)))


def marca(im, cx, cy, lt, u, rondas=True, alerta=False):
    """Mancha brillante en la piel (u de 0 a 1: más grande y más oscura)."""
    r = (10 + 17 * u) * K
    col = (int(255 - 55 * u), int(176 - 110 * u), int(60 - 20 * u))
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(lay)
    pul = 1 + 0.12 * math.sin(lt * 6) * u
    dl.ellipse(((cx - r * pul) * SS, (cy - r * pul) * SS, (cx + r * pul) * SS, (cy + r * pul) * SS), fill=col + (220,))
    lay = halo(lay, r=10, k=0.9)
    im.alpha_composite(lay)
    if rondas:
        for j in range(2):
            ph = (lt * 0.9 + j * 0.5) % 1.0
            rr = r + 46 * ph
            ring = Image.new("RGBA", im.size, (0, 0, 0, 0))
            ImageDraw.Draw(ring).ellipse(((cx - rr) * SS, (cy - rr) * SS, (cx + rr) * SS, (cy + rr) * SS), outline=(255, 205, 40, int(210 * (1 - ph))), width=4 * SS)
            im.alpha_composite(ring)


def sudor(im, x, y, lt):
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for j in range(2):
        ph = (lt * 1.1 + j * 0.5) % 1.0
        yy, xx = y + 34 * ph, x + j * 18
        a = int(230 * (1 - ph))
        d.ellipse(((xx - 6) * SS, (yy - 3) * SS, (xx + 6) * SS, (yy + 12) * SS), fill=(150, 214, 252, a))
        d.polygon([((xx - 5) * SS, (yy + 1) * SS), ((xx + 5) * SS, (yy + 1) * SS), (xx * SS, (yy - 12) * SS)], fill=(150, 214, 252, a))
    im.alpha_composite(lay)


def vena(im, x, y, lt):
    """Marca de enojo (cruz roja que late)."""
    s = 1 + 0.18 * math.sin(lt * 14)
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
        p0 = (x + sx * 5 * s, y + sy * 5 * s)
        d.line([((p0[0] + sx * 0) * SS, (p0[1] + sy * 14 * s) * SS), (p0[0] * SS, p0[1] * SS), ((p0[0] + sx * 14 * s) * SS, p0[1] * SS)], fill=(236, 60, 60, 255), width=int(5 * SS), joint="curve")
    im.alpha_composite(halo(lay, r=6, k=0.7))


def polvo(im, x, y, lt, dir_=1):
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for j in range(3):
        ph = (lt * 2.2 + j / 3) % 1.0
        r = 5 + 15 * ph
        xx, yy = x - dir_ * (14 + 36 * ph), y - 10 * ph
        d.ellipse(((xx - r) * SS, (yy - r * 0.7) * SS, (xx + r) * SS, (yy + r * 0.7) * SS), fill=(214, 204, 196, int(130 * (1 - ph))))
    im.alpha_composite(lay.filter(ImageFilter.GaussianBlur(2 * SS)))


def burbuja(im, texto, cx, cy, u):
    f = font(34 * SS)
    d = ImageDraw.Draw(im)
    tw = d.textlength(texto, font=f)
    w, h = tw / SS / 2 + 26, 36
    s = max(0.01, rebote(u))
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(lay)
    dl.rounded_rectangle(((cx - w) * SS, (cy - h) * SS, (cx + w) * SS, (cy + h) * SS), 30 * SS, fill=(250, 250, 255, 255))
    dl.polygon([((cx - 18) * SS, (cy + h - 4) * SS), ((cx + 22) * SS, (cy + h - 4) * SS), ((cx + 6) * SS, (cy + h + 34) * SS)], fill=(250, 250, 255, 255))
    dl.text((cx * SS, cy * SS), texto, font=f, fill=(30, 50, 70, 255), anchor="mm")
    if s != 1.0:
        lay = lay.resize((max(1, int(lay.width * s)), max(1, int(lay.height * s))), Image.LANCZOS)
        full = new_canvas()
        full.alpha_composite(lay, (int(cx * SS - lay.width / 2), int((cy + 20) * SS - lay.height / 2)))
        lay = full
    im.alpha_composite(lay)


def exclama(im, cx, cy, lt, u):
    s = max(0.01, rebote(u))
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(lay)
    dl.rounded_rectangle(((cx - 13) * SS, (cy - 60) * SS, (cx + 13) * SS, (cy + 14) * SS), 12 * SS, fill=YEL + (255,))
    dl.ellipse(((cx - 13) * SS, (cy + 26) * SS, (cx + 13) * SS, (cy + 52) * SS), fill=YEL + (255,))
    for j in range(6):
        a = math.radians(-150 + j * 24)
        pul = 0.5 + 0.5 * math.sin(lt * 10 + j)
        r0, r1 = 62 + 6 * pul, 84 + 10 * pul
        dl.line([((cx + r0 * math.cos(a)) * SS, (cy - 4 + r0 * math.sin(a)) * SS), ((cx + r1 * math.cos(a)) * SS, (cy - 4 + r1 * math.sin(a)) * SS)], fill=YEL + (230,), width=5 * SS)
    lay = halo(lay, r=12, k=0.9)
    if s != 1.0:
        lay = lay.resize((max(1, int(lay.width * s)), max(1, int(lay.height * s))), Image.LANCZOS)
        full = new_canvas()
        full.alpha_composite(lay, (int(cx * SS - lay.width / 2), int(cy * SS - lay.height / 2)))
        lay = full
    im.alpha_composite(lay)


def pop_label(im, texto, cx, cy, u, fill=YEL, fg=TEAL_D, size=28):
    """Etiqueta que aparece con rebote."""
    if u <= 0:
        return
    s = max(0.05, rebote(u))
    tmp = Image.new("RGBA", (720 * SS, 110 * SS), (0, 0, 0, 0))
    label(ImageDraw.Draw(tmp), texto, 360, 55, fill=fill, fg=fg, size=size)
    tmp = tmp.resize((max(1, int(tmp.width * s)), max(1, int(tmp.height * s))), Image.LANCZOS)
    over(im, tmp, cx * SS - tmp.width / 2, cy * SS - tmp.height / 2)


def medidor(im, nivel, lt=0.0, alerta=False):
    """Profundidad del mal: piel, carne, intestinos, médula (se va encendiendo)."""
    d = ImageDraw.Draw(im)
    nom = ["Piel", "Carne", "Intestinos", "Médula"]
    ys = [300, 400, 500, 600]
    d.line([sp((100, ys[0])), sp((100, ys[-1]))], fill=(120, 150, 175, 160), width=5 * SS)
    d.line([sp((100, ys[0])), sp((100, ys[0] + (ys[-1] - ys[0]) * min(1.0, nivel / 3.0)))], fill=YEL + (255,), width=7 * SS)
    for i, (n, y) in enumerate(zip(nom, ys)):
        on = nivel >= i - 0.01
        actual = on and nivel < i + 1 - 0.01 or (i == 3 and nivel >= 2.99)
        fill = YEL if on else (54, 84, 108)
        fg = TEAL_D if on else (170, 196, 216)
        if on and alerta and i == 3:
            fill, fg = (255, 110, 96), (255, 255, 255)
        if actual:
            pop_label(im, n, 100, y, 1.0, fill=fill, fg=fg, size=28 + int(2 * math.sin(lt * 6)))
        else:
            label(d, n, 100, y, fill=fill, fg=fg, size=26)


def tabla_remedios(im, lt, u):
    """Según el cuento: remedio de cada etapa."""
    filas = [("Piel", "Compresas tibias", 0.10, YEL), ("Carne", "Agujas", 0.32, YEL), ("Intestinos", "Hierbas", 0.54, YEL), ("Médula", "Sin remedio", 0.76, (255, 110, 96))]
    ys = [190, 325, 460, 595]
    d = ImageDraw.Draw(im)
    d.line([sp((560, ys[0] + 60)), sp((560, ys[-1] - 12))], fill=(120, 150, 175, 90), width=3 * SS)
    for (a, b, t0, col), y in zip(filas, ys):
        k = (u - t0) / 0.14
        if k <= 0:
            continue
        fg = (255, 255, 255) if col != YEL else TEAL_D
        pop_label(im, a, 560, y, k, fill=(54, 84, 108), fg=(220, 236, 248), size=26)
        pop_label(im, b, 560, y + 68, k - 0.15, fill=col, fg=fg, size=30)


def astros(im, lt):
    """Sol y luna cruzando el cielo: pasan los días."""
    d = ImageDraw.Draw(im)
    pts = [(250 + 440 * i / 40, 135 - 70 * math.sin(math.pi * i / 40)) for i in range(41)]
    for p in pts[::3]:
        d.ellipse(((p[0] - 2) * SS, (p[1] - 2) * SS, (p[0] + 2) * SS, (p[1] + 2) * SS), fill=(150, 180, 205, 140))
    v = lt * 0.8
    uu = v % 1.0
    x, y = 250 + 440 * uu, 135 - 70 * math.sin(math.pi * uu)
    sol = int(v) % 2 == 0
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(lay)
    if sol:
        dl.ellipse(((x - 24) * SS, (y - 24) * SS, (x + 24) * SS, (y + 24) * SS), fill=YEL + (255,))
    else:
        dl.ellipse(((x - 22) * SS, (y - 22) * SS, (x + 22) * SS, (y + 22) * SS), fill=(226, 234, 246, 255))
    im.alpha_composite(halo(lay, r=12, k=0.9))


def ilu_cuento(t, lt, sc):
    """Escena actuada del cuento. "accion": gancho | llega | aviso | rechazo | visita | remedios | huida | medula | final | senal."""
    if sc.get("historia") == "dong":
        return ilu_dong(t, lt, sc)
    if sc.get("historia") == "huatuo":
        return ilu_huatuo(t, lt, sc)
    if sc.get("historia") == "shennong":
        return ilu_shennong(t, lt, sc)
    if sc.get("historia") == "simiao":
        return ilu_simiao(t, lt, sc)
    if sc.get("historia") == "huangdi":
        return ilu_huangdi(t, lt, sc)
    acc = sc.get("accion", "llega")
    dur = max(1.0, sc["end"] - sc["start"])
    u = lt / dur

    def ph(a, b):
        return max(0.0, min(1.0, (u - a) / (b - a)))

    im = new_canvas()
    if acc == "senal":
        ic = icon("body")
        k = 0.8 * SS / 1.15 * (1 + 0.03 * math.sin(lt * 2.2))
        ic = ic.resize((int(ic.width * k), int(ic.height * k)), Image.LANCZOS)
        cx, cy = 520, 400
        for j in range(3):
            pp = (lt * 0.8 + j / 3) % 1.0
            rr = 90 + 190 * pp
            ring = Image.new("RGBA", im.size, (0, 0, 0, 0))
            ImageDraw.Draw(ring).ellipse(((cx - rr) * SS, (cy - rr) * SS, (cx + rr) * SS, (cy + rr) * SS), outline=(255, 205, 40, int(230 * (1 - pp))), width=5 * SS)
            im.alpha_composite(ring)
        im.alpha_composite(ic, (int(cx * SS - ic.width / 2), int(cy * SS - ic.height / 2 + 6 * SS * math.sin(lt * 1.8))))
        chispas(im, lt)
        if sc.get("etiqueta"):
            label(ImageDraw.Draw(im), sc["etiqueta"], 190, 40)
        return im
    fondo, base = _palacio(acc != "remedios")
    im.alpha_composite(fondo)
    chispas(im, lt)
    ln = new_canvas()
    linterna(ln, lt, brillo=(max(0.25, 1 - 0.75 * u) if acc in ("huida", "medula", "final") else 1.0))
    over(im, ln, 570 * SS, 0)
    HIP = PISO - 122 * K
    DHIP, DX = 585, 590
    DHY = DHIP - 150 * K - 52 * K              # centro de la cara del duque
    B = dict(x=230.0, walk=0.0, aF=8.0, aB=-8.0, head=0.0, expr="neutral", alpha=1.0, habla=False, lean=0.0, oscuro=0.0)
    D = dict(expr="neutral", head=0.0, aF=-10.0, aB=10.0, habla=False, lean=0.0, oscuro=0.0)
    mk = None            # (u de la mancha, rondas)
    burb = None
    fx = []              # efectos
    mostrar_doc, mostrar_duque = True, True
    nivel, alerta = None, False
    lejos = None         # Bian Que pequeño y lejano: (x, alpha)
    s9 = math.sin(lt * 9.0)
    if acc == "gancho":
        B.update(aF=100 + 8 * math.sin(lt * 6), aB=-14, head=3 * math.sin(lt * 4), expr="preocupado", x=215, habla=lt < 3.0, lean=-4 * math.sin(lt * 5))
        if lt > 0.9:
            D.update(expr="sorpresa", lean=4, head=-4)
        fx.append(("exc", 215, 250, lt, (lt - 0.25) / 0.45))
    elif acc == "llega":
        uu = ease((lt - 0.2) / 2.6)
        mov = 0.2 < lt < 2.8
        B.update(x=-60 + 290 * uu, walk=1.0 if mov else 0.0, alpha=min(1.0, lt / 0.5))
        if mov:
            B.update(aF=28 * s9, aB=-28 * s9, lean=-3)
            fx.append(("polvo", B["x"], PISO - 4, lt))
        elif lt >= 2.8:
            f = min(1.0, (lt - 2.8) / 0.5)
            reverencia = math.sin(math.pi * min(1.0, (lt - 2.8) / 1.2))
            B.update(aF=72 * f, aB=-8, lean=-16 * reverencia, head=-8 * reverencia, habla=lt > 3.9)
        D.update(aF=-18 * ease((lt - 3.0) / 0.6) - 10, head=2 * math.sin(lt * 2))
    elif acc == "aviso":
        B.update(x=240, aF=96 + 6 * math.sin(lt * 5), aB=-12, head=4 * math.sin(lt * 3), expr="preocupado", habla=True, lean=-6 + 2 * math.sin(lt * 4))
        if 0.9 < lt < 2.0:
            D.update(expr="sorpresa", lean=3)
        if lt > 0.7:
            mk = (0.12 + 0.12 * ease((lt - 0.7) / 0.6), True)
        if lt > 2.2:
            D.update(expr="neutral", head=-6)
    elif acc == "rechazo":
        B.update(x=230 - 22 * ease(lt / 1.0), aF=14, aB=-10, head=-7, expr="triste", lean=6 * ease(lt / 1.0))
        fx.append(("sudor", 232 - 22, 330, lt))
        D.update(expr="enojo")
        if lt > 0.3:
            amp = min(1.0, (lt - 0.3) / 0.3)
            D.update(expr="grita", head=11 * math.sin((lt - 0.3) * 11) * amp, aF=-(78 + 24 * math.sin(lt * 9)), aB=24 + 10 * math.sin(lt * 9 + 1),
                     habla=True, lean=5 * math.sin(lt * 8) * amp)
            fx.append(("vena", DX + 46, DHY - 40, lt))
        mk = (0.2, False)
        burb = ("¡No tengo nada!", 590, 225, (lt - 0.4) / 0.4)
    elif acc == "visita":
        n0, n1 = float(sc.get("nivel_de", 0)), float(sc.get("nivel_a", 1))
        p1, p2 = ph(0, 0.28), ph(0.28, 0.62)
        niv = n0 + (n1 - n0) * ease(ph(0.32, 0.58))
        nivel = niv
        mk = (0.15 + 0.28 * niv, True)
        if u < 0.28:
            B.update(x=170 + 120 * ease(p1), walk=1.0 if p1 < 0.97 else 0.0, alpha=min(1.0, lt / 0.4), aF=28 * s9, aB=-28 * s9, lean=-3)
            if p1 < 0.97:
                fx.append(("polvo", B["x"], PISO - 4, lt))
        elif u < 0.62:
            B.update(x=290, aF=98 + 6 * math.sin(lt * 5), aB=-12, expr="preocupado", habla=True, lean=-6, head=3 * math.sin(lt * 3))
            if 0.34 < u < 0.46:
                D.update(expr="sorpresa", lean=3)
        else:
            q = ph(0.62, 0.8)
            B.update(x=290 - 14 * ease(q), aF=14, aB=-10, expr="triste", lean=6 * ease(q), head=-7)
            fx.append(("sudor", 276, 330, lt))
            D.update(expr=sc.get("duke_expr", "enojo"), head=9 * math.sin((u - 0.62) * dur * 10) * min(1, q * 3), aF=-(70 + 22 * math.sin(lt * 9)), aB=22,
                     habla=True, lean=4 * math.sin(lt * 8) * min(1, q * 3))
            if sc.get("frase"):
                burb = (sc["frase"], 590, 225, (u - 0.64) / 0.12)
            fx.append(("vena", DX + 46, DHY - 40, lt))
    elif acc == "remedios":
        mostrar_duque = False
        B.update(x=190, aF=80 + 12 * math.sin(lt * 3.2), aB=-12 + 8 * math.sin(lt * 2.4), expr="neutral", habla=True, head=4 * math.sin(lt * 2.5), lean=-4 + 2 * math.sin(lt * 2))
        tabla_remedios(im, lt, u)
    elif acc == "huida":
        pausa = 0.7
        moviendo = lt > pausa
        uu = ease((lt - pausa) / 3.0) if moviendo else 0.0
        B.update(x=250 - 420 * uu, walk=1.0 if moviendo else 0.0, aF=26 * s9 if moviendo else 8, aB=-26 * s9 if moviendo else -8,
                 head=-14 if not moviendo else -8, expr="triste", lean=(8 if moviendo else -3 + 3 * math.sin(lt * 5)))
        B["alpha"] = max(0.0, min(1.0, (B["x"] + 40) / 140))
        if moviendo and B["alpha"] > 0.05:
            fx.append(("polvo", B["x"] + 30, PISO - 4, lt, -1))
        D.update(expr="triste", head=-14 * ease(lt / 1.2), aF=-4, aB=4)
        mk = (0.6, False)
        if lt > 0.2:
            fx.append(("exc_pequeno",))
    elif acc == "medula":
        mostrar_doc = False
        D.update(expr="enfermo", head=-16 + 2 * math.sin(lt * 2), aF=-4, aB=4, lean=3 * math.sin(lt * 1.6), oscuro=0.18 * ph(0, 1), habla=False)
        mk = (1.0, False)
        nivel, alerta = 3.0, True
        lejos = (430 - 150 * ph(0, 1), 1 - 0.6 * ph(0.6, 1))
        fx.append(("sudor", DX - 36, DHY - 30, lt))
    elif acc == "final":
        mostrar_doc = False
        sac = 5 * math.sin(lt * 10) * min(1, ph(0.0, 0.2))
        D.update(expr="grita" if u > 0.3 else "enfermo", head=-10 + 6 * math.sin(lt * 9), aF=-30 + 20 * math.sin(lt * 8), aB=30 - 20 * math.sin(lt * 8),
                 lean=sac, oscuro=0.1 + 0.25 * ph(0.3, 1), habla=u > 0.3)
        mk = (1.0, False)
        fx.append(("sudor", DX - 36, DHY - 30, lt))
        burb = ("¡Llamen a Bian Que!", 590, 225, (u - 0.3) / 0.12)
        if u > 0.62:
            fx.append(("vacio", lt, (u - 0.62) / 0.12))
    if nivel is not None:
        medidor(im, nivel, lt, alerta)
    if acc in ("visita",):
        astros(im, lt)
    if lejos:
        lay = personaje("doc", 400, HIP, lt, walk=1.0, aF=24 * s9, aB=-24 * s9, head=-6, expr="neutral", lean=6)
        lay = lay.resize((int(lay.width * 0.4), int(lay.height * 0.4)), Image.LANCZOS)
        a_ = lejos[1]
        lay.putalpha(lay.getchannel("A").point(lambda v: int(v * a_)))
        over(im, lay, (lejos[0] - 400 * 0.4) * SS, (585 - HIP * 0.4) * SS)
    if mostrar_doc and B["alpha"] > 0:
        im.alpha_composite(personaje("doc", B["x"], HIP, lt, alpha=B["alpha"], walk=B["walk"], aF=B["aF"], aB=B["aB"], head=B["head"], expr=B["expr"],
                                     habla=B["habla"], lean=B["lean"], oscuro=B["oscuro"]))
    if mostrar_duque:
        im.alpha_composite(personaje("duque", DX, DHIP, lt, aF=D["aF"], aB=D["aB"], head=D["head"], expr=D["expr"], sentado=True,
                                     habla=D["habla"], lean=D["lean"], oscuro=D["oscuro"]))
        over(im, base, 0, 0)
        if mk:
            marca(im, DX - 27, DHY + 12, lt, mk[0], rondas=mk[1])
    for e in fx:
        if e[0] == "exc":
            exclama(im, e[1], e[2], e[3], e[4])
        elif e[0] == "polvo":
            polvo(im, e[1], e[2], e[3], e[4] if len(e) > 4 else 1)
        elif e[0] == "sudor":
            sudor(im, e[1], e[2], e[3])
        elif e[0] == "vena":
            vena(im, e[1], e[2], e[3])
    if burb:
        burbuja(im, burb[0], burb[1], burb[2], burb[3])
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(im), sc["etiqueta"], 190, 40)
    return im


# ---------------------------------------------------------------- CUENTO: Dong Feng y el bosque de albaricoqueros
def _elip(im, cx, cy, rx, ry, light, dark, r=10):
    """Elipse con volumen (mismo sombreado que los personajes), dibujada solo en su recuadro."""
    pad = 4
    w, h = int((2 * rx + 2 * pad) * SS), int((2 * ry + 2 * pad) * SS)
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).ellipse((pad * SS, pad * SS, w - pad * SS, h - pad * SS), fill=255)
    key = ("elip", w, h, light, dark, r)
    if key not in _BASES:
        a = np.asarray(m, np.float32) / 255
        b = np.asarray(m.filter(ImageFilter.GaussianBlur(r * SS)), np.float32) / 255
        k = np.clip((b - 0.18) / 0.62, 0, 1)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        lit = 0.90 + 0.20 * ((1 - yy / h) * 0.55 + (1 - xx / w) * 0.45)
        col = np.array(dark, np.float32) + (np.array(light, np.float32) - np.array(dark, np.float32)) * k[..., None]
        _BASES[key] = Image.fromarray(np.dstack([np.clip(col * lit[..., None], 0, 255), a * 255]).astype(np.uint8), "RGBA")
    over(im, _BASES[key], cx * SS - w / 2, cy * SS - h / 2)


def _fruto(im, x, y, r=9):
    _elip(im, x, y, r, r, (255, 190, 80), (214, 96, 30), 3)


def arbol(im, x, y, s=1.0, frutos=True, sway=0.0):
    """Albaricoquero. (x, y) es la base del tronco; s es el tamaño."""
    if s <= 0.03:
        return
    d = ImageDraw.Draw(im)
    tc = (122, 82, 52, 255)
    thick(d, [(x, y), (x + 3 * s, y - 70 * s), (x + sway, y - 130 * s)], max(2, 22 * s), tc)
    thick(d, [(x + 2 * s, y - 70 * s), (x - 40 * s + sway, y - 130 * s)], max(1.5, 11 * s), tc)
    thick(d, [(x + 3 * s, y - 80 * s), (x + 44 * s + sway, y - 138 * s)], max(1.5, 11 * s), tc)
    for dx, dy, r in ((-50, -140, 46), (50, -148, 46), (0, -185, 58), (-12, -135, 44), (24, -138, 40)):
        _elip(im, x + dx * s + sway, y + dy * s, r * s, r * 0.9 * s, (128, 196, 112), (34, 100, 70), 10)
    if frutos and s > 0.35:
        for dx, dy in ((-58, -134), (-22, -190), (30, -170), (58, -140), (6, -128), (-30, -150), (18, -208)):
            _fruto(im, x + dx * s + sway, y + dy * s, 9 * s)


def _campo(choza=False):
    key = ("campo", choza)
    if key in _BASES:
        return _BASES[key]
    im = new_canvas()
    _elip(im, 640, 140, 40, 40, (255, 244, 210), (222, 196, 130), 10)
    for pts, light, dark in (([(20, 600), (150, 330), (230, 420), (330, 270), (520, 600)], (66, 112, 134), (20, 48, 68)),
                             ([(260, 610), (500, 340), (580, 440), (660, 370), (780, 610)], (52, 94, 112), (16, 40, 56))):
        m = mask_new()
        ImageDraw.Draw(m).polygon([sp(q) for q in smooth(pts, 2)], fill=255)
        mt = shaded(m, light=light, dark=dark, r=30)
        a = np.asarray(mt.getchannel("A"), np.float32)
        fade = np.clip((600 * SS - np.mgrid[0:CH * SS, 0:CW * SS][0]) / (110 * SS), 0, 1)
        mt.putalpha(Image.fromarray((a * fade).astype(np.uint8)))
        im.alpha_composite(mt)
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((sp((0, 620)), sp((800, 745))), fill=(30, 76, 54, 235))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8 * SS)))
    if choza:
        m = mask_new()
        ImageDraw.Draw(m).rounded_rectangle((sp((575, 440)), sp((750, 665))), 10 * SS, fill=255)
        im.alpha_composite(shaded(m, light=(214, 178, 128), dark=(112, 80, 54), r=16))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((sp((625, 540)), sp((695, 665))), 30 * SS, fill=(58, 38, 28, 255))
        m = mask_new()
        ImageDraw.Draw(m).polygon([sp(q) for q in [(540, 462), (662, 340), (785, 462)]], fill=255)
        im.alpha_composite(shaded(m, light=(196, 150, 74), dark=(104, 70, 34), r=12))
        d = ImageDraw.Draw(im)
        for x in range(565, 770, 26):
            d.line([sp((662, 346)), sp((x, 458))], fill=(120, 84, 40, 150), width=3 * SS)
    _BASES[key] = im
    return im


def monedas(im, cx, cy, lt, tachado=0.0):
    d = ImageDraw.Draw(im)
    for dx, dy in ((-38, 18), (34, 22), (0, -4)):
        y = cy + dy + 5 * math.sin(lt * 3 + dx)
        _elip(im, cx + dx, y, 34, 34, (255, 226, 120), (190, 130, 30), 6)
        d.rectangle((sp((cx + dx - 9, y - 9)), sp((cx + dx + 9, y + 9))), fill=(120, 80, 20, 255))
    if tachado > 0:
        k = rebote(tachado)
        lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dl = ImageDraw.Draw(lay)
        for sg in (-1, 1):
            thick(dl, [(cx - 70 * k, cy - 62 * k * sg), (cx + 70 * k, cy + 62 * k * sg)], 18, (236, 66, 60, 255))
        im.alpha_composite(halo(lay, r=8, k=0.6))


def saco(im, x, y, s=1.0):
    """Saco de grano; (x, y) es el centro."""
    _elip(im, x, y + 8 * s, 40 * s, 44 * s, (232, 204, 148), (140, 106, 62), 10)
    _elip(im, x, y - 36 * s, 18 * s, 16 * s, (232, 204, 148), (140, 106, 62), 4)
    d = ImageDraw.Draw(im)
    thick(d, [(x - 18 * s, y - 28 * s), (x + 18 * s, y - 28 * s)], 6 * s, (150, 60, 44, 255))
    for dx, dy in ((-10, 6), (6, 16), (12, -2), (-4, 28)):
        d.ellipse((sp((x + (dx - 3) * s, y + (dy - 5) * s)), sp((x + (dx + 3) * s, y + (dy + 5) * s))), fill=(150, 106, 50, 255))


def cesta(im, x, y, n=7):
    for i in range(n):
        _fruto(im, x - 42 + (i % 4) * 28 + (14 if i >= 4 else 0), y - 26 - (22 if i >= 4 else 0), 16)
    m = mask_new()
    ImageDraw.Draw(m).polygon([sp(q) for q in [(x - 64, y - 24), (x + 64, y - 24), (x + 44, y + 36), (x - 44, y + 36)]], fill=255)
    im.alpha_composite(shaded(m, light=(204, 150, 90), dark=(110, 72, 40), r=8))
    d = ImageDraw.Draw(im)
    for dy in (-8, 12):
        d.line([sp((x - 54, y + dy)), sp((x + 54, y + dy))], fill=(110, 72, 40, 255), width=4 * SS)


def tigre(im, x, y, lt, correr=1.0):
    """Tigre propio mirando a la izquierda; (x, y) es el centro del cuerpo."""
    o, od = (255, 170, 60), (180, 90, 24)
    s = math.sin(lt * 11) * correr
    y = y - abs(s) * 14
    d = ImageDraw.Draw(im)
    cola = [(x + 85, y - 5), (x + 135, y - 15), (x + 148, y - 55 + 10 * s), (x + 128, y - 80 + 10 * s)]
    thick(d, smooth(cola, 3), 22, (232, 142, 44, 255))
    for dx, f in ((-55, 1), (-20, -1), (40, -1), (72, 1)):
        thick(d, [(x + dx, y + 25), (x + dx + 24 * s * f, y + 78)], 28, (220, 128, 36, 255))
        _elip(im, x + dx + 24 * s * f - 4, y + 82, 19, 12, (255, 226, 190), (200, 140, 90), 3)
    _elip(im, x + 15, y, 100, 56, o, od, 16)
    d = ImageDraw.Draw(im)
    for dx in (-5, 28, 61, 90):
        thick(d, [(x + dx, y - 50 + abs(dx - 20) * 0.22), (x + dx - 8, y - 20)], 11, (66, 34, 20, 255))
    hx, hy = x - 85, y - 32
    for ex in (-40, 40):
        _elip(im, hx + ex, hy - 42, 18, 18, o, od, 5)
        _elip(im, hx + ex, hy - 42, 9, 9, (120, 60, 40), (66, 34, 20), 3)
    _elip(im, hx, hy, 60, 54, o, od, 14)
    _elip(im, hx, hy + 22, 34, 25, (255, 240, 216), (214, 176, 130), 6)
    d = ImageDraw.Draw(im)
    for dx in (-12, 0, 12):
        thick(d, [(hx + dx, hy - 50), (hx + dx * 0.6, hy - 30)], 7, (66, 34, 20, 255))
    for ex in (-23, 23):
        d.ellipse((sp((hx + ex - 11, hy - 19)), sp((hx + ex + 11, hy + 1))), fill=(255, 232, 90, 255))
        d.ellipse((sp((hx + ex - 7, hy - 15)), sp((hx + ex + 3, hy - 3))), fill=(20, 12, 8, 255))
        thick(d, [(hx + ex * 1.6, hy - 28), (hx + ex * 0.4, hy - 19)], 6, (66, 34, 20, 255))
    d.polygon([sp((hx - 10, hy + 9)), sp((hx + 10, hy + 9)), sp((hx, hy + 20))], fill=(90, 40, 36, 255))
    d.arc((sp((hx - 17, hy + 14)), sp((hx, hy + 32))), 10, 170, fill=(90, 40, 36, 255), width=3 * SS)
    d.arc((sp((hx, hy + 14)), sp((hx + 17, hy + 32))), 10, 170, fill=(90, 40, 36, 255), width=3 * SS)
    for sg in (-1, 1):
        for dy in (18, 28):
            d.line([sp((hx + sg * 24, hy + dy)), sp((hx + sg * 66, hy + dy - 5 + (dy - 18)))], fill=(255, 248, 232, 220), width=2 * SS)


def ilu_dong(t, lt, sc):
    """"historia": "dong". "accion": gancho | llega | pago | cuantos | bosque | canje | tigre | reparto | xinglin | siembra."""
    acc = sc.get("accion", "llega")
    dur = max(1.0, sc["end"] - sc["start"])
    u = lt / dur

    def ph(a, b):
        return max(0.0, min(1.0, (u - a) / (b - a)))

    HIP = PISO - 122 * K
    s9 = math.sin(lt * 9.0)
    sway = 3 * math.sin(lt * 1.5)
    im = new_canvas()
    im.alpha_composite(_campo(acc in ("llega", "pago")))
    chispas(im, lt)

    def pj(kind, x, **kw):
        im.alpha_composite(personaje(kind, x, HIP, lt, **kw))

    if acc == "gancho":
        arbol(im, 650, 690, 0.9 * rebote(ph(0.4, 0.62)), sway=sway)
        pj("dong", 250, aF=95 + 14 * math.sin(lt * 7), aB=-14, head=7 * math.sin(lt * 7), habla=lt < 2.5, lean=-3 * math.sin(lt * 4))
        monedas(im, 480, 300, lt, ph(0.18, 0.3))
        if u > 0.5:
            exclama(im, 330, 250, lt, ph(0.5, 0.64))
    elif acc == "llega":
        uu = ease(lt / 2.4)
        mov = lt < 2.4
        pj("aldeano", 490, expr="enfermo" if u < 0.7 else "neutral", head=-8, lean=4 * math.sin(lt * 1.8), aF=-8, aB=40)
        if u < 0.7:
            sudor(im, 455, 380, lt)
        pj("dong", -60 + 290 * uu, walk=1.0 if mov else 0.0, aF=28 * s9 if mov else 70, aB=-28 * s9 if mov else -8, lean=-3 if mov else -6, habla=u > 0.7)
        if mov:
            polvo(im, -60 + 290 * uu, PISO - 4, lt)
    elif acc == "pago":
        niega = u < 0.5
        pj("aldeano", 500, expr="neutral" if niega else "sorpresa", aB=-92 + 5 * math.sin(lt * 4), aF=10, lean=3)
        pj("dong", 220, aF=100 if niega else 84, aB=-12, head=9 * math.sin(lt * 9) if niega else 0, habla=True, lean=3 if niega else -5)
        if niega:
            monedas(im, 400, 300, lt, ph(0.2, 0.32))
        else:
            k = rebote(ph(0.5, 0.65))
            _elip(im, 360, 505, 30 * k, 22 * k, (176, 112, 76), (100, 56, 36), 5)
            arbol(im, 360, 500, 0.55 * k, frutos=False, sway=sway)
            pop_label(im, "Un albaricoquero", 360, 270, ph(0.55, 0.72))
    elif acc == "cuantos":
        pop_label(im, "Mal grave", 250, 170, ph(0.02, 0.14), fill=(255, 110, 96), fg=(255, 255, 255), size=34)
        for i, (x, y) in enumerate(((95, 440), (250, 440), (405, 440), (170, 660), (330, 660))):
            arbol(im, x, y, 0.8 * rebote(ph(0.08 + i * 0.07, 0.22 + i * 0.07)), sway=sway)
        pop_label(im, "5 árboles", 250, 725, ph(0.4, 0.52), size=32)
        pop_label(im, "Mal leve", 640, 170, ph(0.55, 0.67), fill=(96, 190, 120), fg=(255, 255, 255), size=34)
        arbol(im, 640, 660, 1.0 * rebote(ph(0.62, 0.8)), sway=sway)
        pop_label(im, "1 árbol", 640, 725, ph(0.72, 0.84), size=32)
    elif acc == "bosque":
        filas = ((470, 0.55, (75, 165, 260, 350, 450, 545, 635, 725)), (560, 0.75, (90, 190, 300, 460, 600, 710)), (690, 1.0, (110, 240, 580, 690)))
        i = 0
        for y, sz, xs in filas:
            for x in xs:
                arbol(im, x, y, sz * rebote(ph(0.02 + ((i * 7) % 18) * 0.028, 0.16 + ((i * 7) % 18) * 0.028)), sway=sway)
                i += 1
        pj("dong", 410, aF=130 * ph(0.5, 0.7), aB=-130 * ph(0.5, 0.7), expr="neutral", head=3 * math.sin(lt * 2))
        astros(im, lt)
    elif acc == "canje":
        arbol(im, 130, 640, 1.1, sway=sway)
        arbol(im, 685, 640, 1.1, sway=sway)
        va = ease(lt / 1.8)
        x = 760 - 280 * va
        pj("aldeano", x, walk=1.0 if lt < 1.8 else 0.0, aF=14, aB=-50 - 20 * ph(0.55, 0.7), habla=False)
        saco(im, 240, 660, 1.1 * rebote(ph(0.35, 0.5)))
        cesta(im, x - 105 + 0, 540) if u > 0.58 else None
        if u <= 0.5:
            saco(im, x - 70, 545, 0.9)
        pop_label(im, "Dejas grano", 240, 250, ph(0.35, 0.47))
        pop_label(im, "Llevas fruta", 540, 250, ph(0.6, 0.72), fill=(255, 150, 60), fg=(255, 255, 255))
    elif acc == "tigre":
        arbol(im, 120, 600, 0.8, sway=sway)
        arbol(im, 700, 600, 0.8, sway=sway)
        va = ph(0.22, 1.0)
        x = 400 - 200 * va
        pj("aldeano", x, walk=1.0 if u > 0.22 else 0.0, expr="sorpresa" if u > 0.18 else "neutral", aF=30 * s9 if u > 0.22 else 60, aB=-70, lean=8 if u > 0.22 else 0)
        cesta(im, x - 78, 545, 8)
        for j in range(5):
            f = (lt * 1.3 + j / 5) % 1.0
            if u > 0.3:
                _fruto(im, x - 20 + 120 * f + j * 8, 540 + 150 * min(1.0, f * 1.6), 13)
        if u > 0.2:
            tigre(im, 960 - 340 * ease(ph(0.2, 0.55)) - 90 * ph(0.55, 1.0), 600, lt)
            sudor(im, x - 40, 370, lt)
        pop_label(im, "¡De más!", x, 270, ph(0.1, 0.22), fill=(255, 110, 96), fg=(255, 255, 255))
    elif acc == "reparto":
        arbol(im, 710, 600, 0.8, sway=sway)
        feliz = u > 0.4
        pj("vecina", 480, expr="neutral" if feliz else "triste", aB=-80 * ph(0.2, 0.4), aF=10, head=0 if feliz else -8)
        pj("aldeano", 650, expr="neutral" if u > 0.6 else "triste", aB=-60 * ph(0.5, 0.65), aF=8)
        pj("dong", 180, aF=88 + 5 * math.sin(lt * 3), aB=-14, lean=-5, habla=True)
        px = ease(ph(0.15, 0.45))
        saco(im, 270 + 130 * px, 535 - 40 * math.sin(math.pi * px), 1.0)
        saco(im, 70, 665, 0.9)
        pop_label(im, "Grano para quien lo necesita", 400, 250, ph(0.35, 0.5), size=30)
    elif acc == "xinglin":
        for i, x in enumerate((110, 210, 590, 690)):
            arbol(im, x, 690, 0.95, sway=sway)
        for i, x in enumerate((300, 400, 500)):
            arbol(im, x, 650, 0.55, sway=sway)
        k = max(0.01, rebote(ph(0.08, 0.28)))
        lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dl = ImageDraw.Draw(lay)
        dl.rounded_rectangle((sp((400 - 170 * k, 270 - 115 * k)), sp((400 + 170 * k, 270 + 115 * k))), 36 * SS, fill=(18, 16, 10, 240), outline=(214, 170, 60, 255), width=5 * SS)
        dl.text(sp((400, 268)), "杏林", font=ImageFont.truetype(CJK, int(140 * SS * min(1.1, k))), fill=(255, 214, 90, 255), anchor="mm")
        im.alpha_composite(halo(lay, r=14, k=0.5))
        pop_label(im, "Xìnglín: bosque de albaricoqueros", 400, 455, ph(0.3, 0.45), size=28)
    else:                                             # siembra
        arbol(im, 105, 620, 0.9, sway=sway)
        arbol(im, 695, 620, 0.9, sway=sway)
        pj("dong", 230, aF=62 + 8 * math.sin(lt * 3), aB=-10, lean=-6)
        pj("vecina", 570, aB=-62 - 8 * math.sin(lt * 3), aF=10, lean=6)
        _elip(im, 400, 668, 62, 24, (150, 100, 66), (82, 50, 32), 8)
        arbol(im, 400, 660, 0.25 + 0.75 * ease(ph(0.05, 0.75)), frutos=u > 0.55, sway=sway)
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(im), sc["etiqueta"], 210, 40)
    return im


ANIMALES = (("虎", "Tigre"), ("鹿", "Ciervo"), ("熊", "Oso"), ("猿", "Mono"), ("鳥", "Ave"))
POSES = ((112, -112, 6), (165, -35, -4), (42, -42, 9), (150, -150, 0), (95, -95, 0))   # aF, aB, lean por animal


def carta_animal(im, cx, cy, i, k, activa=False):
    """Tarjeta propia con el carácter chino del animal y su nombre (k: animación de entrada 0..1)."""
    if k <= 0.02:
        return
    ch, nom = ANIMALES[i]
    w, h = 66 * k, 82 * k
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(lay)
    dl.rounded_rectangle((sp((cx - w, cy - h)), sp((cx + w, cy + h))), 22 * SS, fill=(18, 16, 10, 235),
                         outline=(255, 214, 90, 255) if activa else (170, 130, 50, 255), width=(6 if activa else 4) * SS)
    dl.text(sp((cx, cy - 16 * k)), ch, font=ImageFont.truetype(CJK, max(8, int(70 * SS * k))), fill=(255, 214, 90, 255), anchor="mm")
    dl.text(sp((cx, cy + 50 * k)), nom, font=ImageFont.truetype(CJK, max(8, int(24 * SS * k))), fill=(255, 255, 255, 255), anchor="mm")
    im.alpha_composite(halo(lay, r=12, k=0.7 if activa else 0.35))


def puerta(im, x, y, ang, brillo=0.0):
    """Puerta de madera con su eje (gozne) a la izquierda; ang en radianes (0 = cerrada). (x, y) es la base del eje."""
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((sp((x - 18, y - 330)), sp((x + 200, y + 6))), 10 * SS, fill=(40, 28, 22, 255))
    m = mask_new()
    ImageDraw.Draw(m).rectangle((sp((x - 30, y - 345)), sp((x - 6, y + 6))), fill=255)
    ImageDraw.Draw(m).rectangle((sp((x - 30, y - 345)), sp((x + 214, y - 322))), fill=255)
    ImageDraw.Draw(m).rectangle((sp((x + 192, y - 345)), sp((x + 214, y + 6))), fill=255)
    im.alpha_composite(shaded(m, light=(176, 120, 76), dark=(92, 58, 34), r=8))
    w = 186 * max(0.08, abs(math.cos(ang)))
    m = mask_new()
    ImageDraw.Draw(m).rounded_rectangle((sp((x - 4, y - 318)), sp((x - 4 + w, y))), 6 * SS, fill=255)
    im.alpha_composite(shaded(m, light=(214, 160, 100), dark=(120, 76, 42), r=10))
    d = ImageDraw.Draw(im)
    for f in (0.12, 0.5, 0.88):
        d.line([sp((x + w * f, y - 300)), sp((x + w * f, y - 18))], fill=(130, 84, 48, 200), width=3 * SS)
    if w > 60:
        _elip(im, x - 4 + w * 0.82, y - 160, 9, 9, (255, 226, 120), (190, 130, 30), 3)
    if brillo > 0:
        lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dl = ImageDraw.Draw(lay)
        for yy in (y - 280, y - 50):
            r_ = 16 + 6 * brillo
            dl.ellipse((sp((x - 6 - r_, yy - r_)), sp((x - 6 + r_, yy + r_))), fill=(255, 214, 90, int(255 * brillo)))
        im.alpha_composite(halo(lay, r=16, k=0.9))
    for yy in (y - 280, y - 50):
        _elip(im, x - 6, yy, 12, 18, (255, 226, 120), (170, 110, 30), 4)


def ilu_huatuo(t, lt, sc):
    """"historia": "huatuo". "accion": gancho | llega | consejo | puerta | animales | practica | herencia | moraleja."""
    acc = sc.get("accion", "llega")
    dur = max(1.0, sc["end"] - sc["start"])
    u = lt / dur

    def ph(a, b):
        return max(0.0, min(1.0, (u - a) / (b - a)))

    HIP = PISO - 122 * K
    s9 = math.sin(lt * 9.0)
    sway = 3 * math.sin(lt * 1.5)
    im = new_canvas()
    im.alpha_composite(_campo(acc in ("llega", "consejo")))
    chispas(im, lt)

    def pj(kind, x, **kw):
        im.alpha_composite(personaje(kind, x, HIP, lt, **kw))

    def pose(kind, x, i, amp=1.0, fase=0.0, **kw):
        aF, aB, ln = POSES[i]
        osc = math.sin(lt * 3.2 + fase)
        if i == 4:                                   # ave: aletea
            aF, aB = aF + 24 * osc, aB - 24 * osc
        else:
            aF, aB = aF + 8 * osc, aB - 8 * osc
        pj(kind, x, aF=aF * amp, aB=aB * amp, lean=ln * amp + (5 * osc if i == 2 else 0), **kw)

    if acc == "gancho":
        tigre(im, 930 - 330 * ease(ph(0.05, 0.4)), 590, lt, correr=1.0 if u < 0.4 else 0.25)
        pose("huatuo", 220, 0, amp=ease(ph(0.35, 0.6)), habla=lt < 2.6)
        if u > 0.55:
            exclama(im, 300, 250, lt, ph(0.55, 0.7))
        pop_label(im, "¿Aprender del tigre?", 400, 150, ph(0.2, 0.34), size=32)
    elif acc == "llega":
        uu = ease(lt / 2.4)
        mov = lt < 2.4
        pj("wupu", 500, aB=-90 * ph(0.6, 0.75), aF=8, head=-4 + 6 * ph(0.6, 0.75))
        pj("huatuo", -60 + 290 * uu, walk=1.0 if mov else 0.0, aF=28 * s9 if mov else 70, aB=-28 * s9 if mov else -8, lean=-3 if mov else -6, habla=u > 0.7)
        if mov:
            polvo(im, -60 + 290 * uu, PISO - 4, lt)
        pop_label(im, "Hua Tuo", 230, 230, ph(0.45, 0.58), size=30)
        pop_label(im, "Wu Pu, su discípulo", 520, 230, ph(0.62, 0.75), fill=(96, 190, 120), fg=(255, 255, 255), size=28)
    elif acc == "consejo":
        cansado = u > 0.55
        pj("wupu", 540, expr="sorpresa" if u < 0.5 else ("enfermo" if cansado else "neutral"), aF=12, aB=-30 + 18 * math.sin(lt * 6) * (1 - ph(0.5, 0.6)), lean=6 * ph(0.55, 0.7))
        if cansado:
            sudor(im, 505, 380, lt)
        pj("huatuo", 220, aF=96 + 6 * math.sin(lt * 3), aB=-12, habla=True, lean=-4)
        pop_label(im, "El cuerpo pide moverse", 400, 160, ph(0.05, 0.18), size=32)
        pop_label(im, "…sin agotarse", 400, 250, ph(0.5, 0.62), fill=(255, 150, 60), fg=(255, 255, 255), size=32)
    elif acc == "puerta":
        ang = 1.15 * (0.5 - 0.5 * math.cos(lt * 2.4))
        puerta(im, 500, 690, ang, brillo=0.5 + 0.5 * math.sin(lt * 4) if u > 0.3 else 0.0)
        pj("huatuo", 220, aF=92 + 4 * math.sin(lt * 3), aB=-12, habla=True, lean=-4)
        pop_label(im, "Gira cada día", 600, 200, ph(0.25, 0.38), size=30)
        pop_label(im, "y no se pudre", 600, 270, ph(0.55, 0.68), fill=(96, 190, 120), fg=(255, 255, 255), size=30)
    elif acc == "animales":
        act = min(4, int(u * 5.6))
        xs = (100, 250, 400, 550, 700)
        for i, x in enumerate(xs):
            carta_animal(im, x, 200, i, rebote(ph(0.02 + i * 0.16, 0.12 + i * 0.16)), activa=(i == act and u > 0.02 + i * 0.16))
        pose("huatuo", 400, act, amp=ease(min(1.0, (u * 5.6 - act) * 2.5)) if act < 4 or u < 0.9 else 1.0)
    elif acc == "practica":
        i = min(4, int(lt / 1.3) % 5)
        pose("huatuo", 230, i)
        pose("wupu", 560, i, fase=0.6)
        carta_animal(im, 400, 170, i, 1.0, activa=True)
        pop_label(im, "Wu Pu lo transmitió", 400, 295, ph(0.45, 0.58), size=30)
    elif acc == "herencia":
        for x in (110, 690):
            arbol(im, x, 690, 0.9, frutos=False, sway=sway)
        k = max(0.01, rebote(ph(0.06, 0.26)))
        lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dl = ImageDraw.Draw(lay)
        dl.rounded_rectangle((sp((400 - 230 * k, 270 - 115 * k)), sp((400 + 230 * k, 270 + 115 * k))), 36 * SS, fill=(18, 16, 10, 240), outline=(214, 170, 60, 255), width=5 * SS)
        dl.text(sp((400, 268)), "五禽戲", font=ImageFont.truetype(CJK, int(120 * SS * min(1.1, k))), fill=(255, 214, 90, 255), anchor="mm")
        im.alpha_composite(halo(lay, r=14, k=0.5))
        pop_label(im, "Wuqinxi: juego de los cinco animales", 400, 455, ph(0.3, 0.45), size=27)
        pop_label(im, "Patrimonio cultural de China", 400, 530, ph(0.55, 0.68), fill=(96, 190, 120), fg=(255, 255, 255), size=27)
    else:                                             # moraleja
        arbol(im, 105, 620, 0.9, frutos=False, sway=sway)
        arbol(im, 695, 620, 0.9, frutos=False, sway=sway)
        st = 0.5 - 0.5 * math.cos(lt * 1.8)
        pj("huatuo", 260, aF=40 + 110 * st, aB=-40 - 110 * st, lean=-3 * st)
        pj("wupu", 540, aF=40 + 110 * st, aB=-40 - 110 * st, lean=3 * st)
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(im), sc["etiqueta"], 210, 40)
    return im


def hoja_grande(im, cx, cy, s=1.0, rot=0.0, col=(96, 190, 120, 255)):
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for ang in (90, 55, 125):
        _hoja(d, (cx, cy), math.radians(ang + rot), 80 * s if ang == 90 else 56 * s, 16 * s, col)
    thick(d, [(cx, cy + 36 * s), (cx, cy)], max(2, 5 * s), (60, 120, 70, 255))
    im.alpha_composite(halo(lay, r=6, k=0.25))


def olla(im, x, y, lt, brillo=1.0):
    """Hoguera con olla de agua hirviendo; (x, y) es la base."""
    d = ImageDraw.Draw(im)
    for dx, ang in ((-50, 20), (50, -20), (0, 0)):
        thick(d, [(x + dx, y), (x + dx * 0.2, y - 30)], 14, (110, 70, 40, 255))
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(lay)
    for i, dx in enumerate((-34, -8, 22, 46)):
        h = 60 + 18 * math.sin(lt * 9 + i * 1.7)
        dl.polygon([sp((x + dx - 18, y - 6)), sp((x + dx, y - h)), sp((x + dx + 18, y - 6))], fill=(255, 150, 40, int(230 * brillo)))
        dl.polygon([sp((x + dx - 9, y - 6)), sp((x + dx, y - h * 0.6)), sp((x + dx + 9, y - 6))], fill=(255, 226, 120, int(240 * brillo)))
    im.alpha_composite(halo(lay, r=12, k=0.8))
    _elip(im, x, y - 110, 92, 70, (176, 150, 130), (70, 52, 44), 14)
    d = ImageDraw.Draw(im)
    d.ellipse((sp((x - 80, y - 150)), sp((x + 80, y - 118))), fill=(70, 150, 120, 255), outline=(190, 150, 110, 255), width=4 * SS)
    for i in range(3):
        pp = (lt * 0.7 + i / 3) % 1.0
        d.ellipse((sp((x - 30 + 30 * i - 8 * pp, y - 160 - 90 * pp - 8)), sp((x - 30 + 30 * i + 8 * pp, y - 160 - 90 * pp + 8))), outline=(235, 240, 250, int(200 * (1 - pp))), width=3 * SS)


def ilu_shennong(t, lt, sc):
    """"historia": "shennong". "accion": gancho | llega | prueba | cuidado | te | libro | moraleja."""
    acc = sc.get("accion", "llega")
    dur = max(1.0, sc["end"] - sc["start"])
    u = lt / dur

    def ph(a, b):
        return max(0.0, min(1.0, (u - a) / (b - a)))

    HIP = PISO - 122 * K
    s9 = math.sin(lt * 9.0)
    sway = 3 * math.sin(lt * 1.5)
    im = new_canvas()
    im.alpha_composite(_campo(False))
    chispas(im, lt)

    def pj(kind, x, **kw):
        im.alpha_composite(personaje(kind, x, HIP, lt, **kw))

    if acc == "gancho":
        arbol(im, 120, 690, 0.8, frutos=False, sway=sway)
        pj("shennong", 330, aF=150 + 8 * math.sin(lt * 4), aB=-10, habla=lt < 2.8, lean=-3, head=2 * math.sin(lt * 3))
        hoja_grande(im, 560, 330 + 10 * math.sin(lt * 2.5), 1.5 * rebote(ph(0.05, 0.3)), rot=6 * math.sin(lt * 2))
        pop_label(im, "¿Probar plantas para conocerlas?", 400, 160, ph(0.25, 0.4), size=30)
    elif acc == "llega":
        uu = ease(lt / 2.4)
        mov = lt < 2.4
        for x in (110, 700):
            arbol(im, x, 690, 0.8, frutos=False, sway=sway)
        pj("shennong", -60 + 330 * uu, walk=1.0 if mov else 0.0, aF=28 * s9 if mov else 60, aB=-28 * s9 if mov else -8, lean=-3, habla=u > 0.7)
        if mov:
            polvo(im, -60 + 330 * uu, PISO - 4, lt)
        pop_label(im, "Shennong, el Agricultor Divino", 400, 190, ph(0.5, 0.65), size=28)
    elif acc == "prueba":
        for i in range(5):
            k = rebote(ph(0.05 + i * 0.12, 0.2 + i * 0.12))
            hoja_grande(im, 90 + i * 155, 520, 0.9 * k, rot=(i - 2) * 8 + 5 * math.sin(lt * 2 + i), col=[(96, 190, 120, 255), (150, 200, 90, 255), (80, 170, 150, 255), (120, 200, 110, 255), (176, 210, 100, 255)][i])
        mano = 100 + 55 * (0.5 - 0.5 * math.cos(lt * 2.0))
        pj("shennong", 400, aF=mano, aB=-10, habla=True, lean=-2)
        pop_label(im, "Hierbas y más hierbas", 400, 150, ph(0.15, 0.3), size=32)
        pop_label(im, "Probó cientos, dice el relato", 400, 235, ph(0.55, 0.7), fill=(96, 190, 120), fg=(255, 255, 255), size=28)
    elif acc == "cuidado":
        mal = u > 0.35
        pj("shennong", 400, expr="enfermo" if mal else "preocupado", aF=70, aB=-30, lean=5 * ph(0.3, 0.5), habla=False)
        if mal:
            sudor(im, 410, 380, lt)
        hoja_grande(im, 640, 560, 1.0, rot=10 * math.sin(lt * 3), col=(150, 150, 90, 255))
        pop_label(im, "No todas eran amigables", 400, 160, ph(0.1, 0.25), fill=(255, 150, 60), fg=(255, 255, 255), size=30)
        pop_label(im, "Por eso se prueba con cuidado", 400, 245, ph(0.6, 0.75), size=27)
    elif acc == "te":
        olla(im, 570, 690, lt)
        pj("shennong", 230, aF=120 + 6 * math.sin(lt * 3), aB=-10, habla=True, lean=-3)
        for i in range(4):
            pp = (u * 1.4 - i * 0.22)
            if 0 < pp < 1:
                hoja_grande(im, 520 + 40 * math.sin(pp * 5 + i) + i * 12, 130 + 330 * pp, 0.45, rot=40 * math.sin(pp * 6 + i), col=(130, 200, 90, 255))
        pop_label(im, "Hojas de té en el agua", 400, 120, ph(0.1, 0.25), size=30)
        pop_label(im, "Cuenta la leyenda", 400, 195, ph(0.5, 0.65), fill=(96, 190, 120), fg=(255, 255, 255), size=28)
    elif acc == "libro":
        for x in (105, 695):
            arbol(im, x, 690, 0.85, frutos=False, sway=sway)
        k = max(0.01, rebote(ph(0.06, 0.26)))
        lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dl = ImageDraw.Draw(lay)
        dl.rounded_rectangle((sp((400 - 300 * k, 270 - 115 * k)), sp((400 + 300 * k, 270 + 115 * k))), 36 * SS, fill=(18, 16, 10, 240), outline=(214, 170, 60, 255), width=5 * SS)
        dl.text(sp((400, 268)), "神農本草經", font=ImageFont.truetype(CJK, int(100 * SS * min(1.1, k))), fill=(255, 214, 90, 255), anchor="mm")
        im.alpha_composite(halo(lay, r=14, k=0.5))
        pop_label(im, "Shennong Bencao Jing", 400, 440, ph(0.3, 0.45), size=30)
        pop_label(im, "Texto antiguo atribuido a él", 400, 515, ph(0.55, 0.68), fill=(96, 190, 120), fg=(255, 255, 255), size=27)
    else:                                             # moraleja
        arbol(im, 105, 620, 0.9, frutos=False, sway=sway)
        arbol(im, 695, 620, 0.9, frutos=False, sway=sway)
        pj("shennong", 400, aF=100 + 8 * math.sin(lt * 3), aB=-10, lean=-2, habla=u < 0.9)
        hoja_grande(im, 560, 400 + 8 * math.sin(lt * 2.5), 1.2)
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(im), sc["etiqueta"], 210, 40)
    return im

def _boca_tigre(im, x, y, lt, abre=1.0, hueso=1.0, anillo=1.0):
    """Boca abierta sobre la cabeza del tigre (misma posición que `tigre`), con hueso y anillo opcionales."""
    hx, hy = x - 85, y - 32 + 22
    d = ImageDraw.Draw(im)
    rx, ry = 30 * abre, 24 * abre
    if abre > 0.05:
        d.ellipse((sp((hx - rx, hy - ry * 0.6)), sp((hx + rx, hy + ry * 1.2))), fill=(110, 28, 36, 255))
        if abre > 0.5:
            for ex in (-1, 1):
                d.polygon([sp((hx + ex * 18, hy - 8)), sp((hx + ex * 9, hy - 8)), sp((hx + ex * 13, hy + 6))], fill=(255, 250, 236, 255))
    if hueso > 0.05:
        bx, by = hx - 4, hy + 4
        thick(d, [(bx - 24 * hueso, by - 2), (bx + 24 * hueso, by + 4)], 9, (250, 244, 226, 255))
        for sg in (-1, 1):
            _elip(im, bx + sg * 26 * hueso, by + (1 + 3 * (sg > 0)) , 8, 8, (255, 250, 236), (214, 200, 170), 3)
    if anillo > 0.05:
        d = ImageDraw.Draw(im)
        d.ellipse((sp((hx - 36 * anillo, hy - 20 * anillo)), sp((hx + 36 * anillo, hy + 30 * anillo))), outline=(214, 150, 70, 255), width=int(6 * SS))


def campanilla(im, cx, cy, s=1.0, rot=0.0):
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    import math as _m
    a = _m.radians(rot)
    def R(px, py):
        return (cx + s * (px * _m.cos(a) - py * _m.sin(a)), cy + s * (px * _m.sin(a) + py * _m.cos(a)))
    top = R(0, -120)
    d.line([sp(top), sp(R(0, -170))], fill=(214, 170, 60, 255), width=int(8 * SS))
    d.ellipse((sp(R(-14, -190)), sp(R(14, -162))), outline=(255, 214, 90, 255), width=int(7 * SS))
    pts = [R(-30, -110), R(30, -110), R(70, 40), R(100, 70), R(-100, 70), R(-70, 40)]
    d.polygon([sp(q) for q in pts], fill=(222, 156, 70, 255), outline=(255, 226, 150, 255))
    d.line([sp(R(-100, 70)), sp(R(100, 70))], fill=(255, 226, 150, 255), width=int(8 * SS))
    d.ellipse((sp(R(-16, 66)), sp(R(16, 98))), fill=(150, 96, 40, 255))
    im.alpha_composite(halo(lay, r=14, k=0.6))


def ilu_simiao(t, lt, sc):
    """"historia": "simiao". "accion": gancho | llega | tigre | hueso | gracias | campana | libro | moraleja."""
    acc = sc.get("accion", "llega")
    dur = max(1.0, sc["end"] - sc["start"])
    u = lt / dur

    def ph(a, b):
        return max(0.0, min(1.0, (u - a) / (b - a)))

    HIP = PISO - 122 * K
    s9 = math.sin(lt * 9.0)
    sway = 3 * math.sin(lt * 1.5)
    im = new_canvas()
    im.alpha_composite(_campo(False))
    chispas(im, lt)

    def pj(kind, x, **kw):
        im.alpha_composite(personaje(kind, x, HIP, lt, **kw))

    if acc == "gancho":
        arbol(im, 110, 640, 0.8, frutos=False, sway=sway)
        pj("simiao", 230, expr="sorpresa", aF=40, aB=-20, lean=-2, habla=lt < 2.0)
        tigre(im, 590, 610, lt, correr=0.0)
        _boca_tigre(im, 590, 610, lt, abre=rebote(ph(0.2, 0.4)), hueso=0, anillo=0)
        pop_label(im, "¿Un tigre con la boca abierta?", 400, 150, ph(0.25, 0.4), size=30)
        if u > 0.5:
            exclama(im, 270, 300, lt, ph(0.5, 0.64))
    elif acc == "llega":
        uu = ease(lt / 2.4)
        mov = lt < 2.4
        for x in (110, 700):
            arbol(im, x, 690, 0.8, frutos=False, sway=sway)
        pj("simiao", -60 + 330 * uu, walk=1.0 if mov else 0.0, aF=28 * s9 if mov else 60, aB=-28 * s9 if mov else -8, lean=-3, habla=u > 0.7)
        if mov:
            polvo(im, -60 + 330 * uu, PISO - 4, lt)
        pop_label(im, "Sun Simiao", 400, 175, ph(0.45, 0.6), size=34)
        pop_label(im, "El Rey de la Medicina", 400, 255, ph(0.6, 0.75), fill=(255, 214, 90), size=28)
    elif acc == "tigre":
        arbol(im, 110, 620, 0.85, frutos=False, sway=sway)
        arbol(im, 700, 560, 0.7, frutos=False, sway=sway)
        va = ease(ph(0.1, 0.7))
        pj("simiao", 220, expr="sorpresa", aF=30, aB=-24, lean=-4 * va, head=-4)
        tigre(im, 980 - 400 * va, 610, lt, correr=1.0 if va < 1 else 0.0)
        pop_label(im, "En la montaña", 400, 150, ph(0.05, 0.2), size=30)
        pop_label(im, "Se acercó a él", 400, 235, ph(0.65, 0.8), fill=(255, 150, 60), fg=(255, 255, 255), size=28)
    elif acc == "hueso":
        arbol(im, 110, 620, 0.85, frutos=False, sway=sway)
        tigre(im, 590, 610, lt, correr=0.0)
        _boca_tigre(im, 590, 610, lt, abre=1.0, hueso=1.0 - ph(0.65, 0.85), anillo=rebote(ph(0.3, 0.45)) * (1.0 - ph(0.85, 0.95)))
        mano = 70 + 55 * ph(0.25, 0.5)
        pj("simiao", 255, aF=mano, aB=-18, lean=3 * ph(0.25, 0.5), habla=u < 0.25)
        if u > 0.65:
            d = ImageDraw.Draw(im)
            bx, by = 470 - 150 * ph(0.65, 0.95), 505 - 60 * ph(0.65, 0.95)
            thick(d, [(bx - 24, by), (bx + 24, by + 6)], 9, (250, 244, 226, 255))
        pop_label(im, "Un hueso en la garganta", 400, 140, ph(0.05, 0.2), fill=(255, 110, 96), fg=(255, 255, 255), size=29)
        pop_label(im, "Un anillo de cobre", 400, 225, ph(0.3, 0.45), size=29)
    elif acc == "gracias":
        arbol(im, 110, 620, 0.85, frutos=False, sway=sway)
        asent = 10 * math.sin(lt * 5) * (1 if u < 0.8 else 0.3)
        tigre(im, 590, 610 + asent, lt, correr=0.0)
        pj("simiao", 255, aF=90 + 6 * math.sin(lt * 3), aB=-14, lean=-3, habla=True)
        for j in range(4):
            pp = (lt * 0.8 + j / 4) % 1.0
            _elip(im, 480 + 20 * j + 10 * math.sin(pp * 6), 380 - 200 * pp, 11, 11, (255, 226, 120), (255, 170, 60), 3)
        pop_label(im, "El tigre asintió", 400, 150, ph(0.1, 0.25), size=32)
        pop_label(im, "Agradecido, dice el cuento", 400, 235, ph(0.55, 0.7), fill=(255, 150, 60), fg=(255, 255, 255), size=27)
    elif acc == "campana":
        k = rebote(ph(0.05, 0.3))
        campanilla(im, 400, 400, 1.55 * k, rot=14 * math.sin(lt * 4.5) * (1 - 0.3 * u))
        pop_label(im, "El anillo, hecho campanilla", 400, 150, ph(0.25, 0.4), size=29)
        pop_label(im, "La llevaban quienes recogían hierbas", 400, 700, ph(0.55, 0.7), fill=(96, 190, 120), fg=(255, 255, 255), size=24)
    elif acc == "libro":
        for x in (105, 695):
            arbol(im, x, 690, 0.85, frutos=False, sway=sway)
        k = max(0.01, rebote(ph(0.06, 0.26)))
        lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dl = ImageDraw.Draw(lay)
        dl.rounded_rectangle((sp((400 - 300 * k, 270 - 115 * k)), sp((400 + 300 * k, 270 + 115 * k))), 36 * SS, fill=(18, 16, 10, 240), outline=(214, 170, 60, 255), width=5 * SS)
        dl.text(sp((400, 268)), "大醫精誠", font=ImageFont.truetype(CJK, int(110 * SS * min(1.1, k))), fill=(255, 214, 90, 255), anchor="mm")
        im.alpha_composite(halo(lay, r=14, k=0.5))
        pop_label(im, "Sinceridad de los grandes médicos", 400, 440, ph(0.3, 0.45), size=26)
        pop_label(im, "Atender a todos por igual", 400, 515, ph(0.55, 0.68), fill=(96, 190, 120), fg=(255, 255, 255), size=27)
    else:                                             # moraleja
        arbol(im, 105, 620, 0.9, frutos=False, sway=sway)
        arbol(im, 695, 620, 0.9, frutos=False, sway=sway)
        pj("simiao", 400, aF=100 + 8 * math.sin(lt * 3), aB=-10, lean=-2, habla=u < 0.9)
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(im), sc["etiqueta"], 210, 40)
    return im


def ilu_huangdi(t, lt, sc):
    """"historia": "huangdi". "accion": gancho | llega | pregunta | respuesta | libro | partes | moraleja."""
    acc = sc.get("accion", "llega")
    dur = max(1.0, sc["end"] - sc["start"])
    u = lt / dur

    def ph(a, b):
        return max(0.0, min(1.0, (u - a) / (b - a)))

    HIP = PISO - 122 * K
    s9 = math.sin(lt * 9.0)
    sway = 3 * math.sin(lt * 1.5)
    im = new_canvas()
    im.alpha_composite(_campo(False))
    chispas(im, lt)

    def pj(kind, x, **kw):
        im.alpha_composite(personaje(kind, x, HIP, lt, **kw))

    def libro_cartel(txt, size, k, y=270, hh=115):
        lay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dl = ImageDraw.Draw(lay)
        dl.rounded_rectangle((sp((400 - 300 * k, y - hh * k)), sp((400 + 300 * k, y + hh * k))), 36 * SS, fill=(18, 16, 10, 240), outline=(214, 170, 60, 255), width=5 * SS)
        dl.text(sp((400, y - 2)), txt, font=ImageFont.truetype(CJK, int(size * SS * min(1.1, k))), fill=(255, 214, 90, 255), anchor="mm")
        im.alpha_composite(halo(lay, r=14, k=0.5))

    if acc == "gancho":
        arbol(im, 110, 660, 0.8, frutos=False, sway=sway)
        pj("huangdi", 230, aF=60 + 10 * math.sin(lt * 3), aB=-14, habla=lt < 2.6, lean=-2, expr="sorpresa" if u > 0.5 else "neutral")
        pj("doc", 600, aF=20, aB=-10, lean=2, habla=u > 0.7)
        pop_label(im, "¿Un emperador que pregunta?", 400, 150, ph(0.25, 0.4), size=30)
        if u > 0.5:
            exclama(im, 230, 300, lt, ph(0.5, 0.64))
    elif acc == "llega":
        uu = ease(lt / 2.2)
        mov = lt < 2.2
        for x in (110, 700):
            arbol(im, x, 690, 0.8, frutos=False, sway=sway)
        pj("huangdi", -60 + 290 * uu, walk=1.0 if mov else 0.0, aF=28 * s9 if mov else 50, aB=-28 * s9 if mov else -8, lean=-3, habla=u > 0.6)
        pj("doc", 860 - 260 * uu, walk=1.0 if mov else 0.0, aF=-28 * s9 if mov else 14, aB=28 * s9 if mov else -8, lean=3)
        if mov:
            polvo(im, -60 + 290 * uu, PISO - 4, lt)
        pop_label(im, "Emperador Amarillo", 230, 175, ph(0.45, 0.6), size=26)
        pop_label(im, "Qi Bo, su médico", 570, 255, ph(0.62, 0.78), fill=(96, 190, 120), fg=(255, 255, 255), size=26)
    elif acc == "pregunta":
        for x in (105, 695):
            arbol(im, x, 690, 0.8, frutos=False, sway=sway)
        pj("huangdi", 230, aF=75 + 8 * math.sin(lt * 4), aB=-12, habla=True, lean=-2)
        pj("doc", 600, aF=14, aB=-8, lean=2, head=3 * math.sin(lt * 2))
        pop_label(im, "La pregunta del emperador", 400, 130, ph(0.08, 0.22), size=28)
        pop_label(im, "¿Cómo se mantenían con vitalidad?", 400, 215, ph(0.35, 0.5), fill=(255, 150, 60), fg=(255, 255, 255), size=26)
    elif acc == "respuesta":
        for x in (105, 695):
            arbol(im, x, 690, 0.8, frutos=False, sway=sway)
        pj("huangdi", 230, aF=10, aB=-8, lean=-2, head=3 * math.sin(lt * 2))
        pj("doc", 600, aF=80 + 8 * math.sin(lt * 4), aB=-12, habla=True, lean=3)
        for i, (tx, fl) in enumerate((("Comer con moderación", (96, 190, 120)), ("Rutinas regulares", (96, 190, 120)), ("Vivir al ritmo de la naturaleza", (96, 190, 120)))):
            pop_label(im, tx, 400, 130 + i * 80, ph(0.12 + i * 0.22, 0.26 + i * 0.22), fill=fl, fg=(255, 255, 255), size=27)
    elif acc == "libro":
        for x in (105, 695):
            arbol(im, x, 690, 0.85, frutos=False, sway=sway)
        libro_cartel("黃帝內經", 110, max(0.01, rebote(ph(0.06, 0.26))))
        pop_label(im, "Huangdi Neijing", 400, 440, ph(0.3, 0.45), size=32)
        pop_label(im, "Clásico Interno del Emperador Amarillo", 400, 515, ph(0.55, 0.68), fill=(96, 190, 120), fg=(255, 255, 255), size=22)
    elif acc == "partes":
        for x in (105, 695):
            arbol(im, x, 690, 0.85, frutos=False, sway=sway)
        libro_cartel("素問", 85, max(0.01, rebote(ph(0.05, 0.22))), y=210, hh=80)
        libro_cartel("靈樞", 85, max(0.01, rebote(ph(0.3, 0.47))), y=470, hh=80)
        pop_label(im, "Suwen · 81 capítulos", 400, 330, ph(0.2, 0.35), size=26)
        pop_label(im, "Lingshu · 81 capítulos", 400, 590, ph(0.5, 0.65), fill=(96, 190, 120), fg=(255, 255, 255), size=26)
    else:                                             # moraleja
        arbol(im, 105, 620, 0.9, frutos=False, sway=sway)
        arbol(im, 695, 620, 0.9, frutos=False, sway=sway)
        pj("huangdi", 250, aF=70 + 8 * math.sin(lt * 3), aB=-10, lean=-2, habla=u < 0.9)
        pj("doc", 570, aF=60 + 6 * math.sin(lt * 3), aB=-10, lean=2)
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(im), sc["etiqueta"], 210, 40)
    return im


# ---------------------------------------------------------------- edades: insignia con la década y fila de días (una vez cada N días)
def _edades_dots(n):
    per = n if n <= 8 else (8 if n <= 16 else 10)
    return per, -(-n // per)


def edades_rel_oro(sc):
    n = int(sc.get("dias", 4))
    return 0.6 + n * min(0.09, 1.6 / n) + 0.1


def edades_t_oro(sc):
    return float(sc.get("resp_t", 0.0)) + edades_rel_oro(sc)


def ilu_edades(t, lt, sc):
    """Insignia con la edad y una fila de días: se llenan de a uno y el último, dorado, es 'la vez'."""
    im = Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    u = max(0.001, rebote(lt / 0.7))
    cx, cy, R = 400, 235, 150 * u
    glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((sp((cx - R - 26, cy - R - 26)), sp((cx + R + 26, cy + R + 26))), fill=(255, 205, 80, 120))
    im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(30 * SS)))
    d.ellipse((sp((cx - R, cy - R)), sp((cx + R, cy + R))), fill=(16, 38, 60, 255), outline=YEL + (255,), width=int(9 * SS))
    if R > 40:
        d.ellipse((sp((cx - R + 16, cy - R + 16)), sp((cx + R - 16, cy + R - 16))), outline=(120, 170, 210, 200), width=int(3 * SS))
    if u > 0.5:
        d.text((sp((cx, cy - 18))), str(sc.get("edad", "20")), font=font(int(150 * SS * min(1, u))), fill=(255, 255, 255, 255), anchor="mm")
        d.text((sp((cx, cy + 92))), "años", font=font(int(40 * SS)), fill=YEL + (255,), anchor="mm")
    n = int(sc.get("dias", 4))
    per, rows = _edades_dots(n)
    step = min(0.09, 1.6 / n)
    sepx, sepy, r0 = (66, 62, 22) if per > 4 else (96, 62, 28)
    x0 = 400 - (per - 1) * sepx / 2
    y0 = 500 + (3 - rows) * 22
    t_oro = edades_rel_oro(sc)
    lt = lt - float(sc.get("resp_t", 0.0))      # los días corren desde que empieza la respuesta
    for i in range(n):
        ta = 0.6 + i * step
        v = rebote((lt - ta) / 0.3)
        if lt < ta:
            continue
        x, y = x0 + (i % per) * sepx, y0 + (i // per) * sepy
        if i == n - 1:
            continue
        rr = r0 * max(0.05, v)
        d.ellipse((sp((x - rr, y - rr)), sp((x + rr, y + rr))), fill=(190, 218, 240, 235), outline=(255, 255, 255, 255), width=int(3 * SS))
    if lt >= t_oro - 0.1:
        i = n - 1
        x, y = x0 + (i % per) * sepx, y0 + (i // per) * sepy
        v = max(0.05, rebote((lt - (t_oro - 0.1)) / 0.4))
        pulse = 1 + 0.12 * math.sin((lt - t_oro) * 6)
        rr = (r0 + 8) * v * pulse
        g = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(g).ellipse((sp((x - rr - 18, y - rr - 18)), sp((x + rr + 18, y + rr + 18))), fill=(255, 205, 80, 190))
        im.alpha_composite(g.filter(ImageFilter.GaussianBlur(16 * SS)))
        d.ellipse((sp((x - rr, y - rr)), sp((x + rr, y + rr))), fill=(255, 200, 60, 255), outline=(255, 244, 190, 255), width=int(4 * SS))
        w = (lt - t_oro) * 1.6
        if 0 < w < 1:
            rw = rr + 70 * w
            d.ellipse((sp((x - rw, y - rw)), sp((x + rw, y + rw))), outline=(255, 214, 90, int(200 * (1 - w))), width=int(4 * SS))
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(im), sc["etiqueta"], 190, 40)
    return im


# ---------------------------------------------------------------- Navidad: árbol que se enciende mientras corre el reloj
_ADORNOS = [(400, 260, "oro"), (350, 335, "rojo"), (452, 345, "azul"), (310, 420, "azul"), (400, 405, "oro"), (490, 430, "rojo"),
            (270, 505, "rojo"), (352, 500, "oro"), (448, 515, "azul"), (535, 505, "oro"), (230, 600, "oro"), (320, 590, "azul"),
            (405, 610, "rojo"), (495, 595, "oro"), (580, 612, "azul")]
_COL = {"oro": (255, 205, 80), "rojo": (255, 96, 96), "azul": (110, 190, 255)}


def _estrella(d, cx, cy, r, fill, outline=None, w=0):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append(sp((cx + rr * math.cos(ang), cy + rr * math.sin(ang))))
    d.polygon(pts, fill=fill, outline=outline, width=w)


def ilu_arbol(t, lt, sc):
    """Árbol de Navidad propio. 'luces': 0..1 (fijo) o, con "cuenta" y "cuenta_tipo": "sube", se enciende con el reloj."""
    im = Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    u = rebote(lt / 0.7)
    seg = 0.0
    if sc.get("cuenta") and sc.get("cuenta_tipo") == "sube":
        total = float(sc["cuenta"])
        seg = max(0.0, min(total, lt - sc["cuenta_desde"]))
        frac = seg / total
    else:
        frac = float(sc.get("luces", 0.0))
    N = len(_ADORNOS)
    orden = sorted(range(N), key=lambda i: -_ADORNOS[i][1])
    encendidos = {orden[k] for k in range(int(frac * N + 1e-6))}
    sc_y = 0.82 + 0.18 * u
    def Y(y):
        return 420 + (y - 420) * sc_y
    # tronco y capas
    d.rounded_rectangle((sp((372, Y(668))), sp((428, Y(745)))), 10 * SS, fill=(118, 78, 46, 255))
    for (ay, by, hw, col, rim) in ((196, 385, 155, (30, 128, 78), (80, 190, 120)), (285, 525, 200, (24, 112, 70), (70, 176, 112)), (390, 680, 252, (18, 96, 62), (60, 160, 100))):
        poly = [sp((400, Y(ay))), sp((400 + hw, Y(by))), sp((400 - hw, Y(by)))]
        d.polygon(poly, fill=col + (255,))
        d.line(poly + [poly[0]], fill=rim + (255,), width=4 * SS, joint="curve")
    # guirnalda
    for k, (y0, hw) in enumerate(((330, 92), (445, 140), (565, 190))):
        pts = [sp((400 - hw + 2 * hw * i / 24, Y(y0 + 26 * math.sin(math.pi * i / 24) ** 1 + 0))) for i in range(25)]
        d.line(pts, fill=(255, 226, 150, 200), width=5 * SS, joint="curve")
    # adornos
    glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for i, (x, y, c) in enumerate(_ADORNOS):
        yy = Y(y)
        if i in encendidos:
            col = _COL[c]
            gd.ellipse((sp((x - 38, yy - 38)), sp((x + 38, yy + 38))), fill=col + (150,))
    im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(14 * SS)))
    d = ImageDraw.Draw(im)
    for i, (x, y, c) in enumerate(_ADORNOS):
        yy = Y(y)
        pulso = 1 + (0.10 * math.sin(lt * 6 + i) if i in encendidos else 0)
        r = 17 * pulso
        if i in encendidos:
            d.ellipse((sp((x - r, yy - r)), sp((x + r, yy + r))), fill=_COL[c] + (255,), outline=(255, 255, 255, 255), width=2 * SS)
            d.ellipse((sp((x - r * 0.45, yy - r * 0.55)), sp((x - r * 0.05, yy - r * 0.15))), fill=(255, 255, 255, 200))
        else:
            d.ellipse((sp((x - r, yy - r)), sp((x + r, yy + r))), fill=(40, 86, 70, 255), outline=(90, 140, 120, 255), width=2 * SS)
    # estrella
    sy = Y(178)
    if frac >= 0.999:
        pulso = 1 + 0.12 * math.sin(lt * 7)
        g = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(g).ellipse((sp((400 - 90, sy - 90)), sp((400 + 90, sy + 90))), fill=(255, 214, 90, 200))
        im.alpha_composite(g.filter(ImageFilter.GaussianBlur(22 * SS)))
        d = ImageDraw.Draw(im)
        _estrella(d, 400, sy, 44 * pulso, (255, 214, 70, 255), (255, 246, 190, 255), 3 * SS)
    else:
        _estrella(d, 400, sy, 40, (70, 100, 120, 255), (130, 170, 190, 255), 3 * SS)
    # reloj
    if sc.get("cuenta") and sc.get("cuenta_tipo") == "sube":
        txt = str(int(seg * float(sc.get("cuenta_escala", 1))))
        d.text(sp((400 - 18, 70)), txt, font=font(int(120 * SS)), fill=YEL + (255,), anchor="mm")
        d.text(sp((400 + 38 * len(txt) + 10, 100)), "seg", font=font(int(44 * SS)), fill=(255, 255, 255, 235), anchor="lm")
    if sc.get("etiqueta"):
        label(ImageDraw.Draw(im), sc["etiqueta"], 190, 40)
    return im


def nieve_layer(tt, n=70):
    """Copos que caen (determinista según el tiempo), para todo el video."""
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    rng = np.random.default_rng(7)
    xs, ys, vs, rs, ph = rng.random(n), rng.random(n), 70 + 140 * rng.random(n), 2 + 6 * rng.random(n), rng.random(n) * 6.28
    for i in range(n):
        y = (ys[i] * H + vs[i] * tt) % (H + 20) - 10
        x = (xs[i] * W + 28 * math.sin(tt * 0.9 + ph[i])) % W
        r = rs[i]
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, int(120 + 100 * (r / 8))))
    return lay


ILU = {"cuento": ilu_cuento, "taza": ilu_taza, "moxa": ilu_moxa, "ventosas": ilu_ventosas, "agujas": ilu_agujas, "punto": ilu_punto, "columna": ilu_columna, "movimiento": ilu_movimiento, "meridianos": ilu_meridianos,
       "pergamino": ilu_pergamino, "edades": ilu_edades, "arbol": ilu_arbol, "yinyang": ilu_yinyang, "tarjeta": ilu_tarjeta}


# ---------------------------------------------------------------- subtítulos
def trim_voz(x, sr):
    amp = np.abs(x)
    idx = np.where(amp > 0.02)[0]
    if len(idx) == 0:
        return 0.0, len(x) / sr
    return idx[0] / sr, (idx[-1] + 1) / sr


def tiempos_palabras(texto, a0, a1):
    words = texto.split()
    wts = [len(w) + 2 + (5 if w[-1:] in ",.?!:;" else 0) for w in words]
    tot = float(sum(wts))
    out, acc = [], 0.0
    for w, wt in zip(words, wts):
        out.append(OFF + a0 + (a1 - a0) * acc / tot)
        acc += wt
    return words, out


_CACHE = {}


def caption_layer(words, starts, lt, n=3):
    idx = max(0, max([i for i, s in enumerate(starts) if s <= lt] or [0]))
    c0 = (idx // n) * n
    chunk = words[c0:c0 + n]
    key = (tuple(chunk), idx - c0)
    if key not in _CACHE:
        marked = " ".join(f"*{w}*" if k == idx - c0 else w for k, w in enumerate(chunk))
        _CACHE[key] = text_layer(marked, 78, maxw=900, line_h=1.15, stroke=1)
    return _CACHE[key]


# ---------------------------------------------------------------- armado
TINTES = {"verde": ((0.55, 1.05, 0.80), (0, 14, 6)), "calido": ((1.30, 0.80, 0.55), (22, 6, 0))}


def teñir(f, nombre):
    """Cambia el color del fondo de una escena (azul es el original)."""
    if nombre not in TINTES:
        return f
    mul, add = TINTES[nombre]
    a = np.asarray(f.convert("RGB"), dtype=np.float32) * np.array(mul, np.float32) + np.array(add, np.float32)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).convert("RGBA")


def rebote(u):
    """Easing con rebote (overshoot) típico de motion graphics."""
    u = max(0.0, min(1.0, u))
    c = 1.70158
    return 1 + (c + 1) * (u - 1) ** 3 + c * (u - 1) ** 2


def _barrido():
    h = 160
    a = np.zeros((h, W, 4), np.uint8)
    prof = np.clip(1 - np.abs(np.linspace(-1, 1, h)), 0, 1) ** 2
    a[..., 0], a[..., 1], a[..., 2] = 170, 215, 255
    a[..., 3] = (prof[:, None] * 70).astype(np.uint8)
    return Image.fromarray(a, "RGBA")


BARRIDO = _barrido()


def ease(u):
    u = max(0.0, min(1.0, u))
    return 1 - (1 - u) ** 3


def main():
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    out = sys.argv[2]
    cover = sys.argv[3] if len(sys.argv) > 3 else None
    import voz as vozmod
    sid = int(spec.get("voz_id", 28))
    escenas = spec["escenas"]
    vel = float(spec.get("voz_velocidad", 1.0))
    clips = []
    for e in escenas:
        if not e.get("respuesta"):
            clips.append(vozmod.sintetizar(e["voz"], sid=sid, velocidad=vel))
            continue
        # pregunta y, un momento después, la respuesta (para captar la atención)
        x1, sr1 = vozmod.sintetizar(e["voz"], sid=sid, velocidad=vel)
        x2, _ = vozmod.sintetizar(e["respuesta"], sid=sid, velocidad=vel)
        a0, a1 = trim_voz(x1, sr1)
        b0, b1 = trim_voz(x2, sr1)
        q = x1[int(a0 * sr1):int(a1 * sr1)]
        r = x2[int(b0 * sr1):int(b1 * sr1)]
        lead, gap = 0.05, float(e.get("pausa", 1.0))
        x = np.concatenate([np.zeros(int(lead * sr1), np.float32), q, np.zeros(int(gap * sr1), np.float32), r]).astype(np.float32)
        wq, sq = tiempos_palabras(e["voz"], lead, lead + len(q) / sr1)
        r0 = lead + len(q) / sr1 + gap
        wr, sr_ = tiempos_palabras(e["respuesta"], r0, r0 + len(r) / sr1)
        e["_qa"] = (wq + wr, sq + sr_)
        e["resp_t"] = OFF + r0
        clips.append((x, sr1))
    t = 0.0
    for e, (x, sr) in zip(escenas, clips):
        a0, a1 = trim_voz(x, sr)
        if e.get("_qa"):
            e["words"], e["starts"] = e["_qa"]
        else:
            e["words"], e["starts"] = tiempos_palabras(e["voz"], a0, a1)
        dur = OFF + len(x) / sr + (0.9 if e["ilu"] == "cierre" else 0.8)
        if e.get("cuenta"):   # pausa guiada: la cuenta regresiva corre después de la voz
            e["cuenta_desde"] = OFF + len(x) / sr + 0.2
            if e.get("cuenta_inicio") is not None:      # adelanto (teaser): la cuenta corre junto con la voz
                e["cuenta_desde"] = float(e["cuenta_inicio"])
            dur = max(dur, e["cuenta_desde"] + float(e["cuenta"]) + 0.3) if e.get("cuenta_inicio") is not None else e["cuenta_desde"] + float(e["cuenta"]) + 0.3
        e["start"], e["end"] = t, t + max(3.2, dur)
        t = e["end"]
    total = t
    sr = clips[0][1]
    pista = np.zeros(int((total + 0.5) * sr), dtype=np.float32)
    for e, (x, _) in zip(escenas, clips):
        i0 = int((e["start"] + OFF) * sr)
        pista[i0:i0 + len(x)] += x[: len(pista) - i0]
    wav = os.path.join(tempfile.mkdtemp(), "voz.wav")
    vozmod.guardar_wav(pista, sr, wav)

    if spec.get("sfx") or spec.get("musica"):
        from editar_video import mezcla_sonora, SRA
        vozp = wav.replace("voz.wav", "voz48.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-af", "highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=7", "-ar", str(SRA), "-ac", "1", vozp], check=True)
        import wave as _wave
        wv = _wave.open(vozp)
        vz = np.frombuffer(wv.readframes(wv.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        wv.close()
        ev = []
        if spec.get("sfx"):
            for k, e in enumerate(escenas):
                if k > 0:
                    ev.append((e["start"], "whoosh", 0.30))
                if e["ilu"] == "edades":
                    ev.append((e["start"] + 0.35, "pop", 0.38))
                    ev.append((e["start"] + edades_t_oro(e), "ding", 0.32))
                elif e["ilu"] == "arbol" and e.get("cuenta_tipo") == "sube":
                    ev.append((e["start"] + e["cuenta_desde"], "pop", 0.40))
                    paso = 5.0 / float(e.get("cuenta_escala", 1))
                    kk = paso
                    while kk <= float(e["cuenta"]) + 1e-6:
                        ev.append((e["start"] + e["cuenta_desde"] + kk, "ding", 0.22))
                        kk += paso
                    ev.append((e["start"] + e["cuenta_desde"] + float(e["cuenta"]), "cierre", 0.34))
                elif e.get("resp_t") and e["ilu"] != "cierre":
                    ev.append((e["start"] + 0.45, "pop", 0.30))
                    ev.append((e["start"] + e["resp_t"], "ding", 0.30))
                elif e["ilu"] != "cierre" and (e.get("chip") or e.get("callout") or e.get("dato") or e.get("rotulo")):
                    ev.append((e["start"] + 0.45, "ding" if e.get("callout_tipo") == "ok" else "pop", 0.32))
            ev.append((escenas[-1]["start"] + 0.2, "cierre", 0.30))
        mx = mezcla_sonora(vz, ev, total, bool(spec.get("musica")), float(spec.get("musica_vol", 0.55)))
        wav = wav.replace("voz.wav", "mezcla.wav")
        wm = _wave.open(wav, "wb")
        wm.setnchannels(1)
        wm.setsampwidth(2)
        wm.setframerate(SRA)
        wm.writeframes((np.clip(mx, -1, 1) * 32767).astype(np.int16).tobytes())
        wm.close()
        af = "alimiter=limit=0.95,aresample=48000"
    else:
        af = "highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=7,aresample=48000"

    web = spec.get("web", "acupuntura-chile.cl")
    tag = pill_layer(spec.get("tag", "ACUPUNTURA · BIENESTAR"), 34, fill=TEAL_M)
    if cover:
        import make_reel as mr
        mr.portada(spec, cover)

    ff = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-i", wav, "-af", af, "-ac", "2", "-t", f"{total:.2f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-profile:v", "high",
         "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", out],
        stdin=subprocess.PIPE)
    logo_l = logo(420)
    logo_s = logo(300)
    web_l = text_layer(web, 46, color=YEL, bold=False, maxw=800)
    save_l = text_layer(spec.get("cierre_texto", "Guarda y comparte este Reel"), 40, maxw=800)
    aviso = text_layer("Ante síntomas intensos o nuevos, consulta a un profesional de salud", 30, color=(205, 222, 236), bold=False, maxw=860, line_h=1.2)
    n = int(total * FPS)
    for fi in range(n):
        tt = fi / FPS
        f = bg_frame(tt)
        sc = next((e for e in escenas if e["start"] <= tt < e["end"]), escenas[-1])
        lt = tt - sc["start"]
        f = teñir(f, sc.get("fondo"))
        a_in = ease(lt / 0.45)
        a_out = min(1.0, (sc["end"] - tt) / 0.3) if sc is not escenas[-1] else 1.0
        al = a_in * a_out
        if spec.get("nieve"):
            f.alpha_composite(nieve_layer(tt))
        if spec.get("logo_arriba") and sc["ilu"] != "cierre":
            paste_center(f, logo_s, 175, ease(tt / 0.5) * a_out)
        paste_center(f, tag, 330, ease(tt / 0.5))
        paste_center(f, caption_layer(sc["words"], sc["starts"], lt), 520, al)
        if sc["ilu"] == "cierre":
            paste_center(f, logo_l, 1010, ease((lt - 0.2) / 0.5) * a_out)
            paste_center(f, web_l, 1290, ease((lt - 0.5) / 0.5) * a_out)
            paste_center(f, save_l, 1370, ease((lt - 0.8) / 0.5) * a_out)
            paste_center(f, aviso, 1500, ease((lt - 1.0) / 0.5) * a_out)
        else:
            k, cy = (1.0, 1105) if sc["ilu"] == "punto" else (1.15, 1150)
            ill = ILU[sc["ilu"]](tt, lt, sc)
            if sc.get("guia"):
                ill.alpha_composite(guia_layer(lt, sc["guia"]))
            if sc.get("rotulo"):
                label(ImageDraw.Draw(ill), sc["rotulo"], 480, 765)
            ill = con_aviso(ill, dict(sc, dato=None, callout=None) if lt < sc.get("resp_t", 0) else sc)
            if sc.get("resp_t") and 0.25 < lt < sc["resp_t"] + 0.25:
                uq = min(rebote((lt - 0.25) / 0.45), 1.0) * (1 - ease((lt - sc["resp_t"]) / 0.25))
                qm = text_layer("?", 320, color=YEL, maxw=400, stroke=0)
                qm = qm.resize((max(2, int(qm.width * uq * (1 + 0.07 * math.sin(lt * 7)))), max(2, int(qm.height * uq * (1 + 0.07 * math.sin(lt * 7))))), Image.LANCZOS)
                ill.alpha_composite(qm, (int(CW * SS * 0.84 - qm.width / 2), int(CH * SS * 0.30 - qm.height / 2)))
            if sc.get("cuenta") and sc.get("cuenta_tipo") != "sube" and lt >= sc["cuenta_desde"]:
                ill = con_cuenta(ill, lt - sc["cuenta_desde"], float(sc["cuenta"]))
            # motion graphics: entrada con rebote, zoom lento de cámara y barrido de luz al cambiar de escena
            s = ((1.0 if sc["ilu"] == "cuento" else 0.80 + 0.20 * rebote(lt / 0.6))) * (1 + 0.045 * lt / max(1.0, sc["end"] - sc["start"]))
            ill = ill.resize((int(CW * k * s), int(CH * k * s)), Image.LANCZOS)
            paste_center(f, ill, cy, al, dy=(0 if sc["ilu"] == "cuento" else (1 - ease(lt / 0.5)) * 70), cx=W // 2 + (int(16 * math.sin(lt * 0.7)) if sc["ilu"] == "cuento" else 0))
            if lt < 0.4:
                f.alpha_composite(BARRIDO, (0, int(-160 + (H + 160) * ease(lt / 0.4))))
        d = ImageDraw.Draw(f)
        d.rounded_rectangle((90, 1620, 90 + int((W - 180) * tt / total), 1630), 5, fill=YEL + (230,))
        ff.stdin.write(f.convert("RGB").tobytes())
    ff.stdin.close()
    ff.wait()
    print(f"ok {out} {total:.1f}s")


if __name__ == "__main__":
    main()
