import io, time

QR_ROTATE_SECS = 19800  # 5.5 hours (5-6 hr rotation across all bots)

_UP = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_LO = "abcdefghijklmnopqrstuvwxyz"
_DG = "0123456789"

def _mk_map(ua, la, dg="", exc=None):
    tbl = {}
    for i, c in enumerate(_UP):
        tbl[ord(c)] = chr(ua + i)
    for i, c in enumerate(_LO):
        tbl[ord(c)] = chr(la + i)
    if dg != "":
        for i, c in enumerate(_DG):
            tbl[ord(c)] = chr(dg + i)
    if exc:
        for k, v in exc.items():
            tbl[ord(k)] = v
    return tbl

_SMALL = str.maketrans(_LO, "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ")
_SMALL_UP = str.maketrans(_UP + _LO, "ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ" * 2)

_BASE_FONTS = [
    ("Normal", lambda s: s),
    ("Bold Sans", lambda s: s.translate(_mk_map(0x1D5D4, 0x1D5EE, 0x1D7EC))),
    ("Italic Sans", lambda s: s.translate(_mk_map(0x1D608, 0x1D622))),
    ("Bold Italic", lambda s: s.translate(_mk_map(0x1D63C, 0x1D656))),
    ("Bold Serif", lambda s: s.translate(_mk_map(0x1D400, 0x1D41A, 0x1D7CE))),
    ("Italic Serif", lambda s: s.translate(_mk_map(0x1D434, 0x1D44E, exc={"h": "\u210E"}))),
    ("Monospace", lambda s: s.translate(_mk_map(0x1D670, 0x1D68A, 0x1D7F6))),
    ("Double Struck", lambda s: s.translate(_mk_map(0x1D538, 0x1D552, 0x1D7D8, {"C": "ℂ", "H": "ℍ", "N": "ℕ", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "Z": "ℤ"}))),
    ("Small Caps", lambda s: s.translate(_SMALL)),
    ("Tiny Caps", lambda s: s.translate(_SMALL_UP)),
    ("Fullwidth", lambda s: s.translate(_mk_map(0xFF21, 0xFF41, 0xFF10))),
    ("Script Bold", lambda s: s.translate(_mk_map(0x1D4D0, 0x1D4EA))),
    ("Fraktur Bold", lambda s: s.translate(_mk_map(0x1D56C, 0x1D586))),
]

def _space_words(s: str) -> str:
    return "  ".join(" ".join(w) for w in s.split(" "))

_DECORATORS = [
    ("Clean", lambda s: s),
    ("Spaced", _space_words),
    ("Bracket", lambda s: f"[ {s} ]"),
    ("Heavy", lambda s: f"【 {s} 】"),
    ("Corner", lambda s: f"『 {s} 』"),
    ("Angle", lambda s: f"《 {s} 》"),
    ("Diamond", lambda s: f"◆ {s} ◆"),
    ("Star", lambda s: f"★ {s} ★"),
    ("Dot", lambda s: f"• {s} •"),
    ("Line", lambda s: f"━ {s} ━"),
]

# 13 x 10 = 130 distinct Telegram-safe font presets (100+)
FONT_STYLES = [
    (f"{bn} {dn}", (lambda t, _bf=bf, _df=df: _df(_bf(t))))
    for bn, bf in _BASE_FONTS
    for dn, df in _DECORATORS
]

def apply_font(text: str, style_id: int = 0, base_only: bool = False) -> str:
    idx = int(style_id or 0) % len(FONT_STYLES)
    if base_only:
        bi = idx // len(_DECORATORS)
        return _BASE_FONTS[bi][1](text)
    return FONT_STYLES[idx][1](text)

def font_name(style_id: int = 1) -> str:
    idx = int(style_id or 0) % len(FONT_STYLES)
    return f"#{idx + 1}/{len(FONT_STYLES)} {FONT_STYLES[idx][0]}"

# 25 palettes x 6 frames x 4 module shapes = 600 scannable QR designs
_PALETTES = [
    ("#09040F", "#1A0B2E", "#A855F7", "#111111"), ("#050505", "#1F1400", "#F59E0B", "#141414"),
    ("#040B14", "#0C2340", "#38BDF8", "#0F172A"), ("#0B0414", "#2E1065", "#C084FC", "#1E1B4B"),
    ("#04120E", "#064E3B", "#34D399", "#052E16"), ("#14040A", "#3F0D1D", "#FB7185", "#1F0A10"),
    ("#0A0A0F", "#1E1B4B", "#818CF8", "#111827"), ("#0F0804", "#3B1D0A", "#FB923C", "#1C1917"),
    ("#030F12", "#0D3B44", "#2DD4BF", "#042F2E"), ("#0D0514", "#3B0764", "#E879F9", "#1A0526"),
    ("#0A0A0A", "#262626", "#EAB308", "#0F0F0F"), ("#050914", "#172554", "#60A5FA", "#0B1120"),
    ("#120505", "#450A0A", "#F87171", "#1F0606"), ("#061206", "#14532D", "#4ADE80", "#052E16"),
    ("#0F0A19", "#24133D", "#F472B6", "#1E1033"), ("#07070D", "#1B1B3A", "#FBBF24", "#111126"),
    ("#031018", "#0A3652", "#22D3EE", "#082F49"), ("#140B03", "#422006", "#FCD34D", "#1C1408"),
    ("#0C0612", "#26143D", "#A78BFA", "#180B2B"), ("#090D12", "#1C2A39", "#93C5FD", "#0F172A"),
    ("#110411", "#3B0A3B", "#F0ABFC", "#1C081C"), ("#051010", "#114040", "#5EEAD4", "#062828"),
    ("#100A0A", "#361C1C", "#FCA5A5", "#1F1010"), ("#080B04", "#24330C", "#A3E635", "#131C06"),
    ("#05050A", "#1C1427", "#D946EF", "#140D20"),
]
_FRAMES = ("single", "double", "corners", "topbar", "pillars", "glow")
_SHAPES = ("square", "rounded", "dots", "bars")

QR_DESIGNS = [
    (p, f, s) for p in _PALETTES for f in _FRAMES for s in _SHAPES
]  # 600 unique designs

def current_qr_design_id(now_ts=None) -> int:
    t = int(now_ts if now_ts is not None else time.time())
    return (t // QR_ROTATE_SECS) % len(QR_DESIGNS)

def _hex_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

def render_qr_bytes(data: str, title: str = "SCAN & PAY", subtitle: str = "Pay with any UPI App", amount=None, design_id=None) -> bytes:
    import qrcode
    from PIL import Image, ImageDraw, ImageFont

    did = current_qr_design_id() if design_id is None else (int(design_id) % len(QR_DESIGNS))
    (c1, c2, acc, qfg), frame, shape = QR_DESIGNS[did]
    top_rgb, bot_rgb, acc_rgb, qfg_rgb = map(_hex_rgb, (c1, c2, acc, qfg))

    W, H = 720, 920
    img = Image.new("RGB", (W, H), top_rgb)
    dr = ImageDraw.Draw(img)
    for y in range(H):
        t = y / max(1, H - 1)
        col = tuple(int(top_rgb[i] + (bot_rgb[i] - top_rgb[i]) * t) for i in range(3))
        dr.line([(0, y), (W, y)], fill=col)

    def _rrect(box, r, fill=None, outline=None, width=1):
        try: dr.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)
        except Exception: dr.rectangle(box, fill=fill, outline=outline, width=width)

    # Frame variants
    if frame == "single":
        _rrect([26, 26, W - 26, H - 26], 34, outline=acc_rgb, width=4)
    elif frame == "double":
        _rrect([22, 22, W - 22, H - 22], 36, outline=acc_rgb, width=3)
        _rrect([38, 38, W - 38, H - 38], 26, outline=acc_rgb, width=2)
    elif frame == "corners":
        L = 70
        for (x0, y0, dx, dy) in ((32, 32, 1, 1), (W - 32, 32, -1, 1), (32, H - 32, 1, -1), (W - 32, H - 32, -1, -1)):
            dr.line([(x0, y0), (x0 + dx * L, y0)], fill=acc_rgb, width=6)
            dr.line([(x0, y0), (x0, y0 + dy * L)], fill=acc_rgb, width=6)
    elif frame == "topbar":
        dr.rectangle([0, 0, W, 18], fill=acc_rgb)
        dr.rectangle([0, H - 18, W, H], fill=acc_rgb)
    elif frame == "pillars":
        dr.rectangle([24, 90, 36, H - 90], fill=acc_rgb)
        dr.rectangle([W - 36, 90, W - 24, H - 90], fill=acc_rgb)
    elif frame == "glow":
        _rrect([24, 24, W - 24, H - 24], 40, outline=acc_rgb, width=5)
        dr.rectangle([160, 22, W - 160, 32], fill=(255, 255, 255))

    # Header & amount badge
    f_lg = ImageFont.load_default()
    try:
        f_lg = ImageFont.truetype("/system/fonts/Roboto-Bold.ttf", 38)
        f_md = ImageFont.truetype("/system/fonts/Roboto-Medium.ttf", 24)
        f_sm = ImageFont.truetype("/system/fonts/Roboto-Regular.ttf", 20)
    except Exception:
        f_md = f_sm = f_lg

    dr.text((W // 2, 92), title.upper(), fill=(255, 255, 255), anchor="mm", font=f_lg)
    if amount is not None:
        _rrect([W // 2 - 110, 126, W // 2 + 110, 174], 24, fill=acc_rgb)
        dr.text((W // 2, 150), f"PAY Rs {amount}", fill=(10, 10, 10), anchor="mm", font=f_md)
    else:
        dr.line([(W // 2 - 90, 134), (W // 2 + 90, 134)], fill=acc_rgb, width=3)

    # White high-contrast QR plate
    plate = 520
    px, py = (W - plate) // 2, 206
    _rrect([px - 10, py - 10, px + plate + 10, py + plate + 10], 30, outline=acc_rgb, width=4)
    _rrect([px, py, px + plate, py + plate], 24, fill=(255, 255, 255))

    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_H, box_size=1, border=2)
    qr.add_data(data)
    qr.make(fit=True)
    mat = qr.get_matrix()
    n = len(mat)
    cell = (plate - 40) / n
    ox, oy = px + 20, py + 20

    def _in_finder(r, c):
        b = 2
        return ((b <= r < b + 7 and b <= c < b + 7) or
                (b <= r < b + 7 and n - b - 7 <= c < n - b) or
                (n - b - 7 <= r < n - b and b <= c < b + 7))

    for r in range(n):
        for c in range(n):
            if not mat[r][c] or _in_finder(r, c):
                continue
            x0, y0 = ox + c * cell, oy + r * cell
            x1, y1 = x0 + cell, y0 + cell
            if shape == "dots":
                dr.ellipse([x0 + cell * 0.08, y0 + cell * 0.08, x1 - cell * 0.08, y1 - cell * 0.08], fill=qfg_rgb)
            elif shape == "rounded":
                _rrect([x0 + 0.4, y0 + 0.4, x1 - 0.4, y1 - 0.4], max(1, int(cell * 0.3)), fill=qfg_rgb)
            elif shape == "bars":
                dr.rectangle([x0, y0 + cell * 0.14, x1, y1 - cell * 0.14], fill=qfg_rgb)
            else:
                dr.rectangle([x0, y0, x1 + 0.5, y1 + 0.5], fill=qfg_rgb)

    # Crisp finder eyes for fast UPI scanning
    for (fr, fc) in ((2, 2), (2, n - 9), (n - 9, 2)):
        ex, ey = ox + fc * cell, oy + fr * cell
        s7, s5, s3 = 7 * cell, 5 * cell, 3 * cell
        _rrect([ex, ey, ex + s7, ey + s7], max(4, int(cell)), fill=qfg_rgb)
        _rrect([ex + cell, ey + cell, ex + cell + s5, ey + cell + s5], max(3, int(cell * 0.7)), fill=(255, 255, 255))
        _rrect([ex + 2 * cell, ey + 2 * cell, ex + 2 * cell + s3, ey + 2 * cell + s3], max(2, int(cell * 0.5)), fill=acc_rgb)

    # Footer
    dr.text((W // 2, 782), subtitle, fill=(226, 232, 240), anchor="mm", font=f_md)
    dr.text((W // 2, 834), f"GPay  •  PhonePe  •  Paytm  •  BHIM  •  Design #{did + 1}/{len(QR_DESIGNS)}", fill=acc_rgb, anchor="mm", font=f_sm)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


FONT_ROTATE_SECS = 12600  # 3.5 hours auto-rotation (2-5 hr range)
_AESTHETIC_IDS = (0, 80, 20, 60, 50, 90)  # Clean, readable Telegram-safe styles

def current_font_id(now_ts=None) -> int:
    t = int(now_ts if now_ts is not None else time.time())
    return _AESTHETIC_IDS[(t // FONT_ROTATE_SECS) % len(_AESTHETIC_IDS)]

def auto_font(text: str, base_only: bool = True) -> str:
    return apply_font(text, current_font_id(), base_only=base_only)
