"""REALTY FLOW 고급 앱 아이콘(1024x1024) 자동 생성, PWA 메타 태그 삽입 및 QR코드 생성 모듈."""

from __future__ import annotations

import base64
import io
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DEFAULT_DEPLOYED_APP_URL = "https://contract-maker-frdumzxfhvhy4cztxjqtyk.streamlit.app/"


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Windows / Linux(Streamlit Cloud) 환경 모두에서 선명한 굵은 영문 폰트를 로드한다."""
    candidates = [
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\malgunbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    ]
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def generate_realty_flow_icon(icon_path: Path, size: int = 1024) -> Path:
    """딥 네이비~로열블루 그라데이션 배경 + 골드 빌딩 스카이라인 & 만년필 촉 엠블럼 + 'REALTY FLOW' 아이콘 생성."""
    img = Image.new("RGBA", (size, size), (11, 25, 44, 255))
    draw = ImageDraw.Draw(img)

    # 1) 딥 네이비 (#081426) -> 로열블루 (#1E3A8A) 대각선 고급 그라데이션 배경
    top_rgb = (8, 20, 38)
    mid_rgb = (15, 35, 74)
    bot_rgb = (30, 58, 138)
    for y in range(size):
        t = y / (size - 1)
        if t < 0.55:
            k = t / 0.55
            r = int(top_rgb[0] + (mid_rgb[0] - top_rgb[0]) * k)
            g = int(top_rgb[1] + (mid_rgb[1] - top_rgb[1]) * k)
            b = int(top_rgb[2] + (mid_rgb[2] - top_rgb[2]) * k)
        else:
            k = (t - 0.55) / 0.45
            r = int(mid_rgb[0] + (bot_rgb[0] - mid_rgb[0]) * k)
            g = int(mid_rgb[1] + (bot_rgb[1] - mid_rgb[1]) * k)
            b = int(mid_rgb[2] + (bot_rgb[2] - mid_rgb[2]) * k)
        draw.line([(0, y), (size, y)], fill=(r, g, b, 255))

    # 중앙 은은한 로열블루 광채 오버레이
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(glow)
    cx, cy = size // 2, int(size * 0.42)
    for rad in range(380, 40, -14):
        alpha = int(26 * (1 - rad / 380))
        g_draw.ellipse(
            [cx - rad, cy - rad, cx + rad, cy + rad],
            fill=(59, 130, 246, alpha),
        )
    img = Image.alpha_composite(img, glow)
    draw = ImageDraw.Draw(img)

    # 2) 외곽 럭셔리 골드 라운드 프레임
    gold_main = (212, 175, 55, 255)
    gold_light = (245, 217, 136, 255)
    gold_dark = (168, 132, 42, 255)
    navy_deep = (10, 24, 48, 255)

    pad = int(size * 0.055)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=int(size * 0.14),
        outline=gold_main,
        width=8,
    )
    pad2 = int(size * 0.073)
    draw.rounded_rectangle(
        [pad2, pad2, size - pad2, size - pad2],
        radius=int(size * 0.125),
        outline=(212, 175, 55, 110),
        width=2,
    )

    # 3) 중앙 엠블럼 원형 골드 링
    ring_r = int(size * 0.285)
    ring_cy = int(size * 0.415)
    draw.ellipse(
        [cx - ring_r, ring_cy - ring_r, cx + ring_r, ring_cy + ring_r],
        fill=(11, 25, 48, 210),
        outline=gold_main,
        width=7,
    )
    inner_r = ring_r - 16
    draw.ellipse(
        [cx - inner_r, ring_cy - inner_r, cx + inner_r, ring_cy + inner_r],
        outline=(245, 217, 136, 135),
        width=2,
    )

    # 4) 골드 빌딩 스카이라인 (좌·중·우 3개 건축 타워)
    base_y = ring_cy + int(ring_r * 0.56)
    # 좌측 빌딩
    lb_x1, lb_x2, lb_top = cx - 178, cx - 84, ring_cy - 48
    draw.rectangle([lb_x1, lb_top, lb_x2, base_y], fill=gold_dark, outline=gold_light, width=3)
    for wy in range(lb_top + 22, base_y - 18, 28):
        for wx in range(lb_x1 + 14, lb_x2 - 14, 24):
            draw.rectangle([wx, wy, wx + 13, wy + 14], fill=navy_deep)

    # 우측 빌딩
    rb_x1, rb_x2, rb_top = cx + 84, cx + 178, ring_cy - 22
    draw.rectangle([rb_x1, rb_top, rb_x2, base_y], fill=gold_dark, outline=gold_light, width=3)
    for wy in range(rb_top + 22, base_y - 18, 28):
        for wx in range(rb_x1 + 14, rb_x2 - 14, 24):
            draw.rectangle([wx, wy, wx + 13, wy + 14], fill=navy_deep)

    # 중앙 메인 하이타워 (경사 지붕)
    cb_x1, cb_x2, cb_top = cx - 72, cx + 72, ring_cy - 150
    draw.polygon(
        [(cb_x1, base_y), (cb_x1, cb_top + 28), (cx, cb_top - 18), (cb_x2, cb_top + 28), (cb_x2, base_y)],
        fill=gold_main,
        outline=gold_light,
    )
    for wy in range(cb_top + 48, base_y - 18, 30):
        for wx in range(cb_x1 + 18, cb_x2 - 18, 28):
            draw.rectangle([wx, wy, wx + 15, wy + 16], fill=navy_deep)

    # 5) 중앙 전면 골드 만년필 촉(Fountain Pen Nib) 엠블럼 — 정밀 계약서 상징
    nib_top_y = ring_cy - 182
    nib_mid_y = ring_cy + 14
    nib_bot_y = base_y + 18
    nib_poly = [
        (cx, nib_top_y),
        (cx + 62, nib_mid_y),
        (cx + 38, nib_bot_y),
        (cx - 38, nib_bot_y),
        (cx - 62, nib_mid_y),
    ]
    draw.polygon(nib_poly, fill=gold_light, outline=navy_deep)
    # 촉 우측 입체 음영
    draw.polygon(
        [(cx, nib_top_y), (cx + 62, nib_mid_y), (cx + 38, nib_bot_y), (cx, nib_bot_y)],
        fill=gold_main,
    )
    # 촉 테두리 라인
    draw.line(nib_poly + [nib_poly[0]], fill=navy_deep, width=5)
    # 만년필 촉 슬릿(중앙 절개선) + 브리더 홀
    hole_y = ring_cy - 28
    draw.line([(cx, nib_top_y + 8), (cx, hole_y)], fill=navy_deep, width=7)
    draw.ellipse([cx - 14, hole_y - 14, cx + 14, hole_y + 14], fill=navy_deep, outline=gold_light, width=3)
    # 촉 하단 칼라(밴드)
    draw.rounded_rectangle(
        [cx - 48, nib_bot_y - 22, cx + 48, nib_bot_y + 10],
        radius=8,
        fill=navy_deep,
        outline=gold_light,
        width=4,
    )

    # 스카이라인 하단 골드 기준선
    draw.line([(cx - 210, base_y + 10), (cx + 210, base_y + 10)], fill=gold_light, width=6)

    # 6) 하단 흰색 굵은 영문 타이틀 'REALTY FLOW' + 골드 디바이더
    div_y = int(size * 0.742)
    draw.line([(cx - 130, div_y), (cx + 130, div_y)], fill=gold_main, width=5)

    title_text = "REALTY FLOW"
    font_title = _load_bold_font(int(size * 0.088))
    bbox = draw.textbbox((0, 0), title_text, font=font_title)
    tw = bbox[2] - bbox[0]
    tx = (size - tw) // 2
    ty = int(size * 0.772)
    # 미세 그림자
    draw.text((tx + 3, ty + 4), title_text, font=font_title, fill=(5, 12, 26, 190))
    draw.text((tx, ty), title_text, font=font_title, fill=(255, 255, 255, 255))

    sub_text = "CONTRACT  ·  DISCLOSURE"
    font_sub = _load_bold_font(int(size * 0.028))
    sbbox = draw.textbbox((0, 0), sub_text, font=font_sub)
    sw = sbbox[2] - sbbox[0]
    draw.text(((size - sw) // 2, int(size * 0.882)), sub_text, font=font_sub, fill=gold_light)

    icon_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(icon_path, format="PNG", optimize=True)
    return icon_path


def ensure_app_icon(icon_path: Path) -> Path:
    """realty_flow_icon.png(1024x1024)가 없으면 자동 생성하고 경로를 반환한다."""
    try:
        if icon_path.exists() and icon_path.stat().st_size > 2048:
            with Image.open(icon_path) as im:
                if im.size == (1024, 1024):
                    return icon_path
    except Exception:
        pass
    return generate_realty_flow_icon(icon_path, size=1024)


def get_icon_data_uri(icon_path: Path, thumb_size: int = 180) -> str:
    """PWA apple-touch-icon / favicon용 최적화된 base64 data URI를 생성한다."""
    ensure_app_icon(icon_path)
    with Image.open(icon_path) as im:
        thumb = im.convert("RGB").resize((thumb_size, thumb_size), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        thumb.save(buf, format="PNG", optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"


def inject_pwa_head_meta(icon_path: Path) -> None:
    """스마트폰 홈 화면 추가 및 PC 바로가기용 apple-touch-icon·theme-color·viewport 메타 태그를 <head>에 삽입한다."""
    import streamlit.components.v1 as components

    data_uri = get_icon_data_uri(icon_path, thumb_size=180)
    script_html = f"""
    <script>
      (function() {{
        try {{
          var doc = window.parent && window.parent.document ? window.parent.document : document;
          var head = doc.head || doc.getElementsByTagName('head')[0];
          if (!head) return;

          function upsertLink(rel, href, sizes, typeAttr) {{
            var sel = 'link[rel="' + rel + '"]';
            var el = head.querySelector(sel);
            if (!el) {{
              el = doc.createElement('link');
              el.rel = rel;
              head.appendChild(el);
            }}
            el.href = href;
            if (sizes) el.setAttribute('sizes', sizes);
            if (typeAttr) el.setAttribute('type', typeAttr);
          }}

          function upsertMeta(name, content) {{
            var el = head.querySelector('meta[name="' + name + '"]');
            if (!el) {{
              el = doc.createElement('meta');
              el.name = name;
              head.appendChild(el);
            }}
            el.content = content;
          }}

          var iconUri = "{data_uri}";
          upsertLink('apple-touch-icon', iconUri, '180x180', 'image/png');
          upsertLink('icon', iconUri, '180x180', 'image/png');
          upsertLink('shortcut icon', iconUri, '', 'image/png');
          upsertMeta('apple-mobile-web-app-capable', 'yes');
          upsertMeta('mobile-web-app-capable', 'yes');
          upsertMeta('apple-mobile-web-app-status-bar-style', 'black-translucent');
          upsertMeta('apple-mobile-web-app-title', 'REALTY FLOW');
          upsertMeta('theme-color', '#0B192C');
          upsertMeta('viewport', 'width=device-width, initial-scale=1.0, maximum-scale=5.0, user-scalable=yes');
        }} catch (e) {{}}
      }})();
    </script>
    """
    components.html(script_html, height=0, width=0)


def generate_qr_code_png(url: str, box_size: int = 10) -> bytes:
    """스마트폰 카메라로 즉시 스캔 가능한 고대비 네이비/화이트 QR코드 PNG 바이트를 생성한다."""
    import qrcode

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=3,
    )
    qr.add_data(str(url or DEFAULT_DEPLOYED_APP_URL).strip())
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="#0B192C", back_color="#FFFFFF").convert("RGB")
    buf = io.BytesIO()
    qr_img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
