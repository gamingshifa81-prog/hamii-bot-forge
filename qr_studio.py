import io, os, random
from urllib.parse import quote
import qrcode
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

BOLD_PATHS = (
    "/system/fonts/Roboto-Bold.ttf",
    "/system/fonts/RobotoStatic-Bold.ttf",
    "/system/fonts/NotoSans-Bold.ttf",
    "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/system/fonts/Roboto-Medium.ttf",
)
REG_PATHS = (
    "/system/fonts/Roboto-Medium.ttf",
    "/system/fonts/Roboto-Regular.ttf",
    "/system/fonts/RobotoStatic-Regular.ttf",
    "/system/fonts/NotoSans-Regular.ttf",
    "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans.ttf",
)

# Clean modern fintech palettes (Zero muddy yellow/brown)
THEMES = (
    {"bg1": (9, 11, 16),  "bg2": (13, 18, 28), "acc": (16, 185, 129), "qr": (15, 23, 42)},  # Obsidian Emerald
    {"bg1": (9, 10, 20),  "bg2": (16, 17, 36), "acc": (99, 102, 241), "qr": (15, 23, 42)},  # Midnight Indigo
    {"bg1": (7, 13, 22),  "bg2": (12, 24, 40), "acc": (14, 165, 233), "qr": (12, 24, 42)},  # Deep Sky Cyan
    {"bg1": (12, 10, 20), "bg2": (22, 15, 36), "acc": (168, 85, 247), "qr": (18, 16, 36)},  # Obsidian Violet
)

def _font(sz: int, bold: bool = True):
    for p in (BOLD_PATHS if bold else REG_PATHS):
        if os.path.exists(p):
            try: return ImageFont.truetype(p, size=sz)
            except Exception: pass
    try: return ImageFont.load_default(size=sz)
    except TypeError: return ImageFont.load_default()

def _fit_font(d, txt: str, max_w: int, hi: int, lo: int = 18, bold: bool = True):
    for sz in range(hi, lo - 1, -2):
        f = _font(sz, bold)
        bb = d.textbbox((0, 0), txt, font=f)
        if (bb[2] - bb[0]) <= max_w: return f
    return _font(lo, bold)

def _has_rupee(f) -> bool:
    try:
        bb = f.getmask("\u20b9").getbbox()
        return bb is not None and (bb[2] - bb[0]) > 2
    except Exception:
        return False

def _gradient(W: int, H: int, c1, c2) -> Image.Image:
    im = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(im)
    for y in range(H):
        t = y / max(1, H - 1)
        col = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)) + (255,)
        d.line([(0, y), (W, y)], fill=col)
    return im

def _studio_glow(base: Image.Image, cx: int, cy: int, rad: int, rgb, alpha: int = 85) -> Image.Image:
    W, H = base.size
    sw, sh = W // 4, H // 4
    ov = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    sx, sy, sr = cx // 4, cy // 4, rad // 4
    d.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=rgb + (alpha,))
    ov = ov.filter(ImageFilter.GaussianBlur(radius=sr * 0.55))
    return Image.alpha_composite(base, ov.resize((W, H), Image.Resampling.BILINEAR))

def _glass_box(base: Image.Image, box, rad: int, fill_rgba, out_rgba=None, width: int = 1) -> Image.Image:
    ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(ov).rounded_rectangle(box, radius=rad, fill=fill_rgba, outline=out_rgba, width=width)
    return Image.alpha_composite(base, ov)

def _in_finder(r: int, c: int, n: int) -> bool:
    return (r < 7 and c < 7) or (r < 7 and c >= n - 7) or (r >= n - 7 and c < 7)

def _make_hd_qr(uri: str, out_px: int, qr_rgb, acc_rgb) -> Image.Image:
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_Q, box_size=1, border=0)
    qr.add_data(uri); qr.make(fit=True)
    mat = qr.get_matrix(); n = len(mat)

    # Render at 2x resolution for silky-smooth anti-aliased dots & finder eyes
    S = out_px * 2
    im = Image.new("RGBA", (S, S), (255, 255, 255, 255))
    d = ImageDraw.Draw(im)
    cell = S / n
    c0, c1 = int(n * 0.41), int(n * 0.59)
    ins = cell * 0.08
    rad = max(3, int(cell * 0.40))

    for r in range(n):
        for c in range(n):
            if not mat[r][c] or _in_finder(r, c, n) or (c0 <= r <= c1 and c0 <= c <= c1):
                continue
            x0, y0 = c * cell + ins, r * cell + ins
            x1, y1 = (c + 1) * cell - ins, (r + 1) * cell - ins
            d.rounded_rectangle([x0, y0, x1, y1], radius=rad, fill=qr_rgb + (255,))

    # Crisp modern squircle finder eyes
    for fr, fc in ((0, 0), (0, n - 7), (n - 7, 0)):
        x0, y0, s = fc * cell, fr * cell, 7 * cell
        d.rounded_rectangle([x0, y0, x0 + s, y0 + s], radius=int(cell * 1.9), fill=qr_rgb + (255,))
        m1, m2 = cell, 2 * cell
        d.rounded_rectangle([x0 + m1, y0 + m1, x0 + s - m1, y0 + s - m1], radius=int(cell * 1.25), fill=(255, 255, 255, 255))
        d.rounded_rectangle([x0 + m2, y0 + m2, x0 + s - m2, y0 + s - m2], radius=int(cell * 0.95), fill=acc_rgb + (255,))

    # Minimal centered badge (uses qr_logo.png if present, else clean circular UPI mark)
    bsz = int(S * 0.175)
    bx0, by0 = (S - bsz) // 2, (S - bsz) // 2
    ring = 14
    d.ellipse([bx0 - ring, by0 - ring, bx0 + bsz + ring, by0 + bsz + ring], fill=(255, 255, 255, 255))
    lp = next((p for p in ("qr_logo.png", "qr_logo.jpg", "qr_logo.jpeg") if os.path.exists(p)), None)
    if lp:
        try:
            lim = ImageOps.fit(Image.open(lp).convert("RGBA"), (bsz, bsz), method=Image.Resampling.LANCZOS)
            mask = Image.new("L", (bsz, bsz), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, bsz - 1, bsz - 1], fill=255)
            im.paste(lim, (bx0, by0), mask)
            d.ellipse([bx0, by0, bx0 + bsz, by0 + bsz], outline=acc_rgb + (255,), width=6)
        except Exception:
            lp = None
    if not lp:
        d.ellipse([bx0, by0, bx0 + bsz, by0 + bsz], fill=qr_rgb + (255,))
        d.ellipse([bx0 + 4, by0 + 4, bx0 + bsz - 4, by0 + bsz - 4], outline=acc_rgb + (220,), width=5)
        d.text((S // 2, S // 2), "UPI", fill=(255, 255, 255, 255), anchor="mm", font=_font(int(bsz * 0.34), True))

    return im.resize((out_px, out_px), Image.Resampling.LANCZOS)

def _draw_brackets(d, box, arm: int, col, w: int = 6):
    x0, y0, x1, y1 = box
    # Top-left
    d.line([(x0, y0 + arm), (x0, y0), (x0 + arm, y0)], fill=col, width=w, joint="curve")
    # Top-right
    d.line([(x1 - arm, y0), (x1, y0), (x1, y0 + arm)], fill=col, width=w, joint="curve")
    # Bottom-left
    d.line([(x0, y1 - arm), (x0, y1), (x0 + arm, y1)], fill=col, width=w, joint="curve")
    # Bottom-right
    d.line([(x1 - arm, y1), (x1, y1), (x1, y1 - arm)], fill=col, width=w, joint="curve")

def _orig_generate_luxury_qr(
    upi_id: str,
    amount: float = 0,
    title: str = "INSTANT PAYMENT",
    brand: str = "Hamii_cloner_bot",
    subtitle: str = "VERIFIED UPI CHECKOUT",
) -> io.BytesIO:
    upi_clean = (upi_id or "").strip()
    amt = float(amount or 0)
    pn = (title or "PAYMENT").strip()[:24]
    uri = (
        f"upi://pay?pa={quote(upi_clean)}&pn={quote(pn)}&am={amt:.2f}&cu=INR"
        if amt > 0 else
        f"upi://pay?pa={quote(upi_clean)}&pn={quote(pn)}&cu=INR"
    )

    W, H = 1000, 1240
    th = random.choice(THEMES)
    acc = th["acc"]

    # Clean matte fintech canvas + soft top ambient glow (no clunky borders)
    img = _gradient(W, H, th["bg1"], th["bg2"])
    img = _studio_glow(img, W // 2, 110, 440, acc, 78)
    img = _studio_glow(img, W // 2, H - 60, 360, acc, 36)

    d = ImageDraw.Draw(img)

    # 1. Sleek Top Badge Pill (auto-fitted, no thick harsh outline)
    sub_txt = (subtitle or "VERIFIED UPI CHECKOUT").strip()[:28].upper()
    f_sub = _font(20, True)
    sbb = d.textbbox((0, 0), sub_txt, font=f_sub)
    sw = (sbb[2] - sbb[0]) + 68
    sx0 = (W - sw) // 2
    img = _glass_box(img, [sx0, 62, sx0 + sw, 108], 23, acc + (34,), acc + (115,), 2)
    d = ImageDraw.Draw(img)
    d.ellipse([sx0 + 22, 80, sx0 + 32, 90], fill=acc + (255,))
    d.text((sx0 + 44, 85), sub_txt, fill=(241, 245, 249, 255), anchor="lm", font=f_sub)

    # 2. Clean Item / Merchant Label
    t_txt = (title or "").strip()[:30]
    if t_txt and t_txt.upper() not in ("UPI", "PAYMENT", sub_txt):
        d.text((W // 2, 146), t_txt, fill=(186, 198, 218, 255), anchor="mm", font=_fit_font(d, t_txt, 800, 30, 20, True))
        amt_y = 222
    else:
        amt_y = 196

    # 3. Bold Hero Amount (Apple Pay / CRED typography — zero outline box)
    f_amt = _font(74, True)
    sym = "\u20b9" if _has_rupee(f_amt) else "Rs."
    if amt > 0:
        a_num = f"{int(amt)}" if amt.is_integer() else f"{amt:.2f}"
        a_txt = f"{sym}{a_num}"
    else:
        a_txt = "SCAN & PAY"
        f_amt = _font(54, True)
    f_amt = _fit_font(d, a_txt, 760, 74 if amt > 0 else 54, 34, True)
    d.text((W // 2, amt_y), a_txt, fill=(255, 255, 255, 255), anchor="mm", font=f_amt)

    # 4. Elevated Pure-White QR Card with Soft Blurred Shadow
    cw, ch = 660, 660
    cx0, cy0 = (W - cw) // 2, 298
    cx1, cy1 = cx0 + cw, cy0 + ch

    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([cx0 + 6, cy0 + 18, cx1 - 6, cy1 + 26], radius=44, fill=(0, 0, 0, 145))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=22))
    img = Image.alpha_composite(img, sh)

    img = _glass_box(img, [cx0, cy0, cx1, cy1], 44, (255, 255, 255, 255), (255, 255, 255, 255), 1)
    d = ImageDraw.Draw(img)
    _draw_brackets(d, [cx0 + 28, cy0 + 28, cx1 - 28, cy1 - 28], 38, acc + (215,), 6)

    qpx = 532
    qim = _make_hd_qr(uri, qpx, th["qr"], acc)
    img.paste(qim, (cx0 + (cw - qpx) // 2, cy0 + (ch - qpx) // 2), qim)

    # 5. Clean Dark-Zinc UPI ID Bento Strip
    img = _glass_box(img, [92, 994, W - 92, 1076], 22, (255, 255, 255, 14), (255, 255, 255, 34), 2)
    d = ImageDraw.Draw(img)
    d.text((W // 2, 1016), "VERIFIED UPI ID", fill=acc + (235,), anchor="mm", font=_font(16, True))
    u_show = upi_clean if upi_clean else "VERIFIED MERCHANT UPI"
    d.text((W // 2, 1049), u_show, fill=(248, 250, 252, 255), anchor="mm", font=_fit_font(d, u_show, 760, 27, 17, True))

    # 6. Minimal Single-Line UPI Apps Row (Clean colored dots, NO ugly outline boxes)
    apps = (("GPay", (66, 133, 244)), ("PhonePe", (139, 92, 246)), ("Paytm", (14, 165, 233)), ("FamPay", (245, 158, 11)), ("BHIM", (16, 185, 129)))
    f_app = _font(22, True)
    gap = 42
    widths = [18 + (d.textbbox((0, 0), nm, font=f_app)[2] - d.textbbox((0, 0), nm, font=f_app)[0]) for nm, _ in apps]
    tot_w = sum(widths) + gap * (len(apps) - 1)
    cur_x = (W - tot_w) // 2
    ay = 1122
    for (nm, dc), item_w in zip(apps, widths):
        d.ellipse([cur_x, ay - 6, cur_x + 12, ay + 6], fill=dc + (255,))
        d.text((cur_x + 18, ay), nm, fill=(203, 213, 225, 255), anchor="lm", font=f_app)
        cur_x += item_w + gap

    # 7. Crisp Minimal Footer
    d.line([(200, 1164), (W - 200, 1164)], fill=(255, 255, 255, 26), width=1)
    b_handle = "@" + (brand or "Hamii_cloner_bot").strip().lstrip("@")
    d.text((W // 2, 1196), f"Scan & Pay with any UPI App  •  {b_handle}", fill=(148, 163, 184, 255), anchor="mm", font=_font(21, False))

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", optimize=True)
    out.seek(0)
    return out


_QR_RET_BYTES = False

def generate_luxury_qr(upi_id, amount=None, pay_name="Payment", bot_uname="", badge="SCAN & PAY", *args, **kwargs):
    try:
        import io
        from urllib.parse import quote
        import hamii_fx

        pa = str(upi_id or "").strip()
        pn = str(pay_name or "HAMII").strip()[:40]
        parts = [f"pa={quote(pa, safe='@._-')}", f"pn={quote(pn)}", "cu=INR"]
        amt_str = None
        if amount is not None and str(amount).strip() != "":
            try:
                raw_amt = str(amount).replace("₹", "").replace(",", "").lower().replace("rs", "").strip()
                av = float(raw_amt)
                if av > 0:
                    amt_str = str(int(av)) if av.is_integer() else f"{av:.2f}"
                    parts.append(f"am={amt_str}")
            except Exception:
                pass
        upi_uri = "upi://pay?" + "&".join(parts)

        bu = str(bot_uname or "").strip().lstrip("@")
        bdg = str(badge or "SCAN & PAY").strip()[:28]
        sub = f"@{bu} • Scan with any UPI App" if bu else "Scan with any UPI App"

        png_bytes = hamii_fx.render_qr_bytes(
            data=upi_uri,
            title=bdg,
            subtitle=sub[:44],
            amount=amt_str,
        )
        if _QR_RET_BYTES:
            return png_bytes
        buf = io.BytesIO(png_bytes)
        buf.name = "qr.png"
        buf.seek(0)
        return buf
    except Exception as _e:
        print(f"[QR_600 FALLBACK] {_e}", flush=True)
        return _orig_generate_luxury_qr(upi_id, amount, pay_name, bot_uname, badge, *args, **kwargs)
