import os
import re
import sys
import json
import time
import shutil
import subprocess
import requests
from pathlib import Path
from config import (
    PAGE_ID,
    PAGE_ACCESS_TOKEN,
    QUEUE_FILE,
    HISTORY_FILE,
    SCHOLARS_FILE,
    ANALYTICS_CACHE_FILE,
    STAGE_1_SLOTS,
    STAGE_2_SLOTS,
    STAGE_3_SLOTS,
    MIN_REEL_DURATION_SEC,
    MAX_REEL_DURATION_SEC,
    now_wat,
    safe_read_json_list,
    atomic_write_json,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

GRAPH_API_VERSION = "v21.0"
BASE_GRAPH_URL = f"https://graph.facebook.com/{GRAPH_API_VERSION}"

# =====================================================================
# 1. NATURAL HUMAN HAUSA CAPTION ENGINE (ZERO ROBOTIC / AI PHRASING)
# =====================================================================

LIVING_SCHOLAR_DUAS = [
    "Allah ya saka da alkhairi, ya kara lafiya.",
    "Allah ya kara wa Malam lafiya da nisan kwana mai albarka.",
    "Allah ya sa mu dace, ya amfane mu da abin da muka saurara.",
    "Allah ya saka wa Malam da alkhairi, ya sa mu amfana.",
    "Allah ya ba mu ikon aiki da abin da muka ji.",
    "Allah ya kara mana ilimi mai amfani da ikhlasi.",
]

DECEASED_SCHOLAR_DUAS = [
    "Allah ya jikan sa da rahama, ya gafarta masa.",
    "Allah ya kai haske kabarinsa, ya saka masa da Aljannah.",
    "Allah ya jikan Malam da rahama, ya sa mu amfana da iliminsa.",
    "Allah ya gafarta masa, ya hada mu a Aljannatul Firdaus.",
]

SCHOLAR_STRIP_PATTERNS = [
    r"\b(?:marigayi|sheikh|shaikh|prof\.?|professor|dr\.?|malam|mal\.?|ustaz|alhaji)\b",
    r"\brahimahullah(?:u)?\b",
    r"\bhafizahullah(?:u)?\b",
]


def _find_ffmpeg_exe() -> str | None:
    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        return sys_ffmpeg
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def topic_fingerprint(text: str) -> str:
    """
    Produces a normalized fingerprint of a video's core Hausa topic (stripping scholar names,
    hashtags, punctuation, and boilerplate words) to detect duplicate clips across channels.
    """
    if not text:
        return ""
    first_chunk = text.strip().split("\n\n")[0]
    lowered = re.sub(r"https?://\S+|#\S+", " ", first_chunk.lower())
    lowered = re.sub(r"\[\[.*?\]\]|\[.*?\]", " ", lowered)
    noise_words = {
        "sheikh", "shaikh", "prof", "professor", "dr", "malam", "mal", "marigayi",
        "rahimahullah", "rahimahullahu", "jaafar", "jafar", "mahmud", "adam", "kano",
        "albani", "albaniy", "zaria", "zariya", "auwal", "muhammad", "sani", "umar",
        "rijiyar", "lemo", "aminu", "ibrahim", "daurawa", "ahmad", "tijjani", "guruntum",
        "isa", "ali", "pantami", "mansur", "yelwa", "abdallah", "abdullahi", "usman",
        "gadon", "kaya", "abu", "haitham", "haisam", "khamis", "sadis", "jamil", "jameel",
        "shorts", "short", "waazi", "nasiha", "karatu", "darasi", "bayani", "maudui",
        "tare", "daga", "bakin", "kan", "tunatarwa", "mai", "amfani", "allah", "dace",
        "amfane", "abin", "abinda", "muka", "saurara", "kara", "mana", "imani", "ikhlasi",
        "saka", "alkhairi", "musaurari", "wannan", "saurara", "kaji", "ratsa", "zuciya",
        "kowane", "musulmi", "matukar", "rayuwarmu", "yau", "kullum", "kalmomi", "masu",
        "duniya", "lahira", "ikon", "aiki", "shiga", "rai", "fadakarwa", "shirye", "bisa",
        "tafarkin", "sunnah", "muhimmanci", "iyali", "alumma", "ilmantarwa", "rayuwar",
        "tsoronsa", "gyaran", "muamala", "rabauta", "daraja", "neman", "tsira", "cika",
    }
    tokens = [t for t in re.findall(r"[a-z0-9']+", lowered) if len(t) > 2 and t not in noise_words]
    return " ".join(tokens[:8])


def _smart_sentence_case(text: str) -> str:
    """
    Converts ALL-CAPS YouTube titles into natural human sentence casing
    while keeping normal mixed-case titles intact.
    """
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return text
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    if upper_ratio > 0.65:
        lowered = text.lower()
        return lowered[:1].upper() + lowered[1:]
    return text


def clean_raw_title(raw_title: str, scholar: dict | None = None) -> str:
    """
    Cleans raw YouTube/social titles so they read like a real human wrote them:
    - Removes [[brackets]], || channel suffixes, URLs, #hashtags, em-dashes, and file codes
    - Removes duplicate mentions of the scholar's name so it never repeats twice
    - Fixes ALL-CAPS shouting into natural Hausa casing
    """
    if not raw_title:
        raw_title = ""

    first_line = raw_title.strip().split("\n")[0].strip()

    # Strip URLs, hashtags, @handles, [[...]], [...], and social noise tokens
    cleaned = re.sub(r"https?://\S+", "", first_line)
    cleaned = re.sub(r"#\S+", "", cleaned)
    cleaned = re.sub(r"@\S+(?:\s+azumi)?", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\[\[.*?\]\]", " ", cleaned)
    cleaned = re.sub(r"\[.*?\]", " ", cleaned)
    cleaned = re.sub(r"[—–]+", " - ", cleaned)
    cleaned = re.sub(
        r"\b(shorts|short|tiktok|reels|reel|video|mp4|official|channel|tv|IMG_\d+|VID_\d+)\b",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )

    # Split on pipe or double-slash separators (||, |, //) and keep the segment with the actual topic
    if "|" in cleaned or "//" in cleaned:
        parts = [p.strip(" -_:,.") for p in re.split(r"\|+|//+", cleaned) if p.strip(" -_:,.")]
        if parts:
            scholar_kws = [k.lower() for k in (scholar or {}).get("keywords", [])]
            non_name_parts = [
                p for p in parts
                if not any(kw in p.lower() for kw in scholar_kws) or len(p.split()) > 5
            ]
            cleaned = non_name_parts[0] if non_name_parts else max(parts, key=len)

    # Strip leading or trailing scholar name prefixes/suffixes (e.g. "Sheikh Pantami: ..." or "... tare da Malam X")
    if scholar:
        kws = sorted(scholar.get("keywords", []), key=len, reverse=True)
        for name_variant in [scholar.get("name", ""), scholar.get("short_name", ""), *kws]:
            nv = name_variant.strip()
            if not nv:
                continue
            esc = re.escape(nv)
            cleaned = re.sub(rf"^(?:[\w.\s']*?{esc})\s*[:\-–—]+\s*", "", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(rf"\s+(?:tare\s+da\s+|daga\s+)?(?:(?:sheikh|shaikh|prof\.?|dr\.?|malam|mal\.?|marigayi)\s+)*{esc}[\s()a-z]*$", "", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(rf"\s*[:\-–—]+\s*(?:[\w.\s']*?{esc})[\s()a-z]*$", "", cleaned, flags=re.IGNORECASE)

    # Strip any dangling honorifics left at the very end (e.g. "Hukuncin maita Dr.")
    cleaned = re.sub(
        r"\s+(?:tare\s+da|daga|by)?\s*(?:marigayi|sheikh|shaikh|prof\.?|professor|dr\.?|malam|mal\.?|ustaz|hafizahullah|rahimahullah)\.?\s*$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )

    for pat in SCHOLAR_STRIP_PATTERNS:
        cleaned = re.sub(rf"^\s*{pat}\s*[:\-–—]*\s*$", "", cleaned, flags=re.IGNORECASE)

    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -_|:,.")
    cleaned = _smart_sentence_case(cleaned)

    low = cleaned.lower()
    scholar_name = (scholar or {}).get("name", "").lower()
    short_name = (scholar or {}).get("short_name", "").lower()
    scholar_kws = [k.lower() for k in (scholar or {}).get("keywords", [])]

    if (
        len(cleaned) < 10
        or low in {scholar_name, short_name, *scholar_kws}
    ):
        specialty = (scholar or {}).get("specialty", "Tunatarwa da Nasiha").split(",")[0].strip()
        return f"Tunatarwa mai amfani kan {specialty.lower()}"

    return cleaned


def _dedupe_hashtags(tags: list[str], max_tags: int = 4) -> str:
    seen = set()
    out = []
    for raw in tags:
        for tok in raw.split():
            if not tok.startswith("#"):
                continue
            key = tok.lower()
            if key not in seen:
                seen.add(key)
                out.append(tok)
            if len(out) >= max_tags:
                return " ".join(out)
    return " ".join(out)


def build_viral_caption(
    raw_title: str,
    scholar: dict | None = None,
    is_shared_link: bool = False,
    archetype_index: int | None = None,
) -> str:
    """
    Builds a warm, natural, 100% human-sounding Hausa caption:
    - Preserves original captions on user-shared links/videos verbatim.
    - No robotic labels ('Maudu'i:', 'Kan Maudu'in:', 'Daga bakin:'), no em-dashes,
      no translated clickbait, no duplicate scholar names, and max 3-4 clean hashtags.
    """
    scholar = scholar or {
        "id": "general_sunnah",
        "name": "Maluman Sunnah",
        "short_name": "Maluman Sunnah",
        "specialty": "Sunnah",
        "hashtags": ["#PrincessOfJannah", "#MalumanSunnah", "#Sunnah"],
    }

    scholar_hashtags = scholar.get("hashtags", [])
    clean_tags = _dedupe_hashtags(
        ["#PrincessOfJannah", *scholar_hashtags, "#MalumanSunnah"],
        max_tags=4,
    )

    # 1. Strictly preserve original human caption on shared links/videos
    if is_shared_link and raw_title and len(raw_title.strip()) > 5:
        clean_shared = raw_title.strip()
        if "#" not in clean_shared:
            return f"{clean_shared}\n\n{clean_tags}"
        return clean_shared

    # 2. Pick a style index that never repeats recent history/queue posts
    recent_count = 0
    try:
        if HISTORY_FILE.exists():
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                recent_count += len(json.load(f))
        if QUEUE_FILE.exists():
            with open(QUEUE_FILE, "r", encoding="utf-8") as f:
                recent_count += len(json.load(f))
    except Exception:
        recent_count = int(time.time() // 60)

    style_seed = archetype_index if archetype_index is not None else recent_count
    style_idx = style_seed % 6

    topic = clean_raw_title(raw_title, scholar)
    if topic and topic[-1] not in ".?!":
        topic_sentence = f"{topic}."
    else:
        topic_sentence = topic

    raw_name = scholar.get("name", "Maluman Sunnah")
    is_deceased = "rahimahullah" in raw_name.lower()
    display_name = re.sub(r"\s*\(rahimahullah\)\s*", "", raw_name, flags=re.IGNORECASE).strip()

    dua_seed = style_seed * 3 + sum(ord(c) for c in topic[:20])
    if is_deceased:
        dua = DECEASED_SCHOLAR_DUAS[dua_seed % len(DECEASED_SCHOLAR_DUAS)]
        scholar_ref = f"Marigayi {display_name}"
    else:
        dua = LIVING_SCHOLAR_DUAS[dua_seed % len(LIVING_SCHOLAR_DUAS)]
        scholar_ref = display_name

    if style_idx == 0:
        body = f"{topic_sentence}\n\n{scholar_ref}. {dua}"
    elif style_idx == 1:
        body = f"{topic_sentence}\n\nTare da {scholar_ref}. {dua}"
    elif style_idx == 2:
        body = f"{topic} - {scholar_ref}.\n\n{dua}"
    elif style_idx == 3:
        body = f"{topic_sentence}\n\nDaga karatun {scholar_ref}. {dua}"
    elif style_idx == 4:
        body = f"{topic_sentence}\n\n{scholar_ref}.\n{dua}"
    else:
        body = f"{topic} ({scholar.get('short_name') or scholar_ref}).\n\n{dua}"

    return f"{body}\n\n{clean_tags}"


# =====================================================================
# 2. FFMPEG 0.0s HOOK & VOICE CLARITY MASTERING
# =====================================================================

def is_facebook_source_url(url: str) -> bool:
    """
    Returns True if a URL originates from Facebook (facebook.com, fb.watch, fb.gg),
    triggering full Studio Canvas Frame + Halal Vocal Remaster to defeat Meta TMK+PDQF duplicate throttling.
    """
    low = (url or "").lower()
    return any(domain in low for domain in ("facebook.com", "fb.watch", "fb.gg"))


def _probe_video_info(ffmpeg_exe: str, video_path: Path) -> tuple[int, int, bool, float]:
    """
    Probes (width, height, has_audio, duration_sec) of the video file via FFmpeg stderr.
    """
    w, h = 720, 1280
    has_audio = False
    dur_sec = 0.0
    try:
        probe = subprocess.run(
            [ffmpeg_exe, "-i", str(video_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        stderr = probe.stderr or ""
        has_audio = "Audio:" in stderr
        dm = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
        if dm:
            dur_sec = int(dm.group(1)) * 3600 + int(dm.group(2)) * 60 + float(dm.group(3))
        for line in stderr.splitlines():
            if "Video:" in line:
                m = re.search(r"\b(\d{2,5})x(\d{2,5})\b", line)
                if m:
                    w, h = int(m.group(1)), int(m.group(2))
                    break
    except Exception:
        pass
    return w, h, has_audio, dur_sec


def _probe_video_dimensions(ffmpeg_exe: str, video_path: Path) -> tuple[int, int]:
    w, h, _, _ = _probe_video_info(ffmpeg_exe, video_path)
    return w, h


def _load_studio_font(size: int, bold: bool = True):
    from PIL import ImageFont

    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _extract_banner_headline(caption_text: str, scholar_name: str = "") -> str:
    """
    Extracts a clean, emoji-free Hausa headline (supporting full Hausa Latin ɓ, ɗ, ƙ, ƴ)
    for the top Studio Frame banner so TrueType fonts never render missing-glyph boxes.
    """
    raw = ""
    for line in (caption_text or "").splitlines():
        s = re.sub(r"https?://\S+|#\S+", "", line).strip()
        # Strip emojis / pictographs while preserving ASCII + Latin Extended (Hausa hooked letters) + smart quotes
        s = "".join(
            ch for ch in s
            if ord(ch) < 0x0250 or ch in "ɓƁɗƊƙƘƴƳ’‘“”—–-"
        )
        s = re.sub(r"\s+", " ", s).strip(" -_|:,.*•")
        if sum(1 for c in s if c.isalpha()) >= 8:
            raw = s
            break

    if not raw:
        clean_sch = re.sub(r"\s*\(rahimahullah\)\s*", "", scholar_name or "", flags=re.IGNORECASE).strip()
        if clean_sch and clean_sch not in ("Authentic Islamic Scholar", "Maluman Sunnah"):
            raw = f"Tunatarwa daga {clean_sch}"
        else:
            raw = "Tunatarwa Mai Ratsa Zuciya"

    # Trim cleanly at ~68 chars max across 2 lines
    if len(raw) > 68:
        cut = raw[:66].rsplit(" ", 1)[0]
        raw = f"{cut}..."
    return raw


def _wrap_text_lines(draw, text: str, font, max_width: int, max_lines: int = 2) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        bbox = draw.textbbox((0, 0), test, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            cur = test
        else:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines - 1:
                break
    remaining_idx = sum(len(l.split()) for l in lines) + len(cur.split())
    if remaining_idx < len(words):
        rest = " ".join([cur, *words[remaining_idx:]])
        full_bbox = draw.textbbox((0, 0), rest, font=font)
        if (full_bbox[2] - full_bbox[0]) <= max_width:
            cur = rest
        else:
            while len(rest) > 10:
                bbox = draw.textbbox((0, 0), rest + "...", font=font)
                if (bbox[2] - bbox[0]) <= max_width:
                    cur = rest + "..."
                    break
                rest = rest.rsplit(" ", 1)[0]
    lines.append(cur)
    return lines[:max_lines]


def _render_studio_overlay_png(
    out_png: Path,
    vx: int,
    vy: int,
    vw: int,
    vh: int,
    headline: str,
) -> bool:
    """
    Renders a crisp 720x1280 RGBA transparent broadcast Studio Frame PNG:
    - Top obsidian-emerald gradient header with gold 'PRINCESS OF JANNAH' pill + bold Hausa headline
    - Warm gold hairline frame around the central HD video viewport (vx, vy, vw, vh)
    - Bottom studio follow bar ('Ku biyo shafin Princess of Jannah don karin tunatarwa')
    """
    try:
        from PIL import Image, ImageDraw

        W, H = 720, 1280
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Top & bottom smooth studio vignette bands outside the video viewport
        top_end = max(190, vy)
        for y in range(top_end):
            alpha = int(215 - (95 * (y / max(1, top_end))))
            draw.line([(0, y), (W, y)], fill=(8, 22, 18, max(90, alpha)))

        bot_start = min(1150, vy + vh)
        for y in range(bot_start, H):
            prog = (y - bot_start) / max(1, H - bot_start)
            alpha = int(110 + 115 * prog)
            draw.line([(0, y), (W, y)], fill=(8, 22, 18, min(230, alpha)))

        # Gold pill badge at top: PRINCESS OF JANNAH
        badge_font = _load_studio_font(20, bold=True)
        badge_text = "PRINCESS OF JANNAH"
        bb = draw.textbbox((0, 0), badge_text, font=badge_font)
        bw, bh = bb[2] - bb[0], bb[3] - bb[1]
        px1 = (W - bw) // 2 - 22
        px2 = (W + bw) // 2 + 22
        py1, py2 = 28, 70
        draw.rounded_rectangle([px1, py1, px2, py2], radius=21, fill=(12, 36, 29, 238), outline=(212, 175, 55, 245), width=2)
        draw.text(((W - bw) // 2, py1 + (py2 - py1 - bh) // 2 - bb[1]), badge_text, font=badge_font, fill=(238, 204, 92, 255))

        # Bold Hausa Topic Headline (1-2 lines centered below badge)
        title_font = _load_studio_font(28, bold=True)
        lines = _wrap_text_lines(draw, headline, title_font, max_width=648, max_lines=2)
        line_h = 36
        total_th = len(lines) * line_h
        start_ty = 82 + max(0, (vy - 92 - total_th) // 2)
        for i, ln in enumerate(lines):
            lb = draw.textbbox((0, 0), ln, font=title_font)
            lw = lb[2] - lb[0]
            tx = (W - lw) // 2
            ty = start_ty + i * line_h
            draw.text((tx + 2, ty + 2), ln, font=title_font, fill=(0, 0, 0, 210))
            draw.text((tx, ty), ln, font=title_font, fill=(250, 252, 255, 255))

        # Gold Studio Border around the video viewport
        draw.rectangle([vx - 3, vy - 3, vx + vw + 2, vy + vh + 2], outline=(0, 0, 0, 170), width=5)
        draw.rectangle([vx - 2, vy - 2, vx + vw + 1, vy + vh + 1], outline=(212, 175, 55, 230), width=3)

        # Bottom Follow Reminder Pill
        foot_font = _load_studio_font(19, bold=True)
        foot_text = "Ku biyo shafin Princess of Jannah don karin tunatarwa"
        fb = draw.textbbox((0, 0), foot_text, font=foot_font)
        fw, fh = fb[2] - fb[0], fb[3] - fb[1]
        fy1 = max(vy + vh + 24, 1178)
        fy2 = min(H - 22, fy1 + 44)
        fx1 = (W - fw) // 2 - 20
        fx2 = (W + fw) // 2 + 20
        draw.rounded_rectangle([fx1, fy1, fx2, fy2], radius=22, fill=(10, 30, 24, 225), outline=(212, 175, 55, 165), width=2)
        draw.text(((W - fw) // 2, fy1 + (fy2 - fy1 - fh) // 2 - fb[1]), foot_text, font=foot_font, fill=(242, 245, 248, 250))

        img.save(out_png, format="PNG")
        return out_png.exists()
    except Exception as e:
        print(f"[!] Studio overlay PNG render warning: {e}")
        return False


def master_video_for_retention(
    video_path: str | Path,
    is_shared_link: bool = False,
    source_url: str = "",
    caption_text: str = "",
    scholar_name: str = "",
) -> bool:
    """
    Runs automated FFmpeg mastering (preserving full video duration!):
    - If `source_url` is a copied Facebook link (`facebook.com` / `fb.watch`):
      Applies the full 4-Layer 'Princess of Jannah Studio Remaster':
        1. 720x1280 Studio Canvas (blurred emerald-dark motion background + 6% top/bottom watermark trim
           + centered HD viewport + crisp Pillow 'PRINCESS OF JANNAH' & Hausa headline frame)
           — never mirror-flips so right-hand Sunnah gestures & Arabic text remain accurate!
        2. 100% Halal Studio Vocal Remaster (+3% vocal presence pitch/rate lift + +2% cadence +
           18ms studio booth acoustic warmth + 3kHz speech EQ + loudness leveling, zero music)
        3. Full MP4 metadata/chapter wipe + fresh 48-frame GOP keyframe structure.
    - For off-Facebook clips (YouTube, TikTok, Instagram, direct uploads):
      Applies crisp 720p-1080p HD scaling, metadata strip, 0.0s silence trim, and broadcast voice EQ.
    """
    target = Path(video_path)
    if not target.exists() or not target.is_file():
        return False

    ffmpeg_exe = _find_ffmpeg_exe()
    if not ffmpeg_exe:
        print("[!] FFmpeg binary not found; skipping audio/retention mastering.")
        return False

    import tempfile

    orig_w, orig_h, has_audio, dur_sec = _probe_video_info(ffmpeg_exe, target)
    use_fb_studio = is_facebook_source_url(source_url)
    tmp_dir = Path(tempfile.gettempdir())
    temp_out = tmp_dir / f"poj_{target.stem}_{os.getpid()}.mastered.mp4"
    overlay_png = tmp_dir / f"poj_{target.stem}_{os.getpid()}.studio_overlay.png"

    # Fast-path for very long 10+ minute lectures (>600s): strip metadata instantaneously via stream copy
    # so 30-90 minute Muhadara videos never trigger 20-minute boxblur CPU/OOM spikes!
    if dur_sec > 600:
        try:
            print(f"[*] Long lecture ({int(dur_sec)}s > 600s); stripping metadata via fast stream-copy...")
            fast_cmd = [
                ffmpeg_exe, "-y", "-i", str(target),
                "-map_metadata", "-1", "-map_chapters", "-1",
                "-c", "copy", "-movflags", "+faststart", str(temp_out),
            ]
            r_fast = subprocess.run(fast_cmd, capture_output=True, text=True, timeout=120)
            if r_fast.returncode == 0 and temp_out.exists() and temp_out.stat().st_size > 50_000:
                shutil.move(str(temp_out), str(target))
                return True
        except Exception:
            pass
        finally:
            if temp_out.exists():
                temp_out.unlink(missing_ok=True)
        return False

    try:
        if use_fb_studio:
            # Compute viewport inside 720x1280 Studio Canvas (header 0..212, footer 1152..1280)
            aspect = orig_h / max(1, orig_w)
            if aspect > 1.18:
                vw, vh = 664, 924
                vx, vy = 28, 214
                fg_scale = f"scale={vw}:{vh}:force_original_aspect_ratio=increase:flags=lanczos,crop={vw}:{vh}"
            elif aspect >= 0.82:
                vw, vh = 664, 664
                vx, vy = 28, 344
                fg_scale = f"scale={vw}:{vh}:force_original_aspect_ratio=increase:flags=lanczos,crop={vw}:{vh}"
            else:
                vw = 676
                eff_aspect = (orig_h * 0.88) / max(1, orig_w * 0.94)
                vh = max(380, min(640, (round(vw * eff_aspect) // 2) * 2))
                vx = (720 - vw) // 2
                vy = 214 + (924 - vh) // 2
                fg_scale = f"scale={vw}:{vh}:flags=lanczos"

            headline = _extract_banner_headline(caption_text, scholar_name)
            has_overlay = _render_studio_overlay_png(overlay_png, vx, vy, vw, vh, headline)

            fg_chain = (
                f"crop=trunc(iw*0.94/2)*2:trunc(ih*0.88/2)*2:(iw-trunc(iw*0.94/2)*2)/2:(ih-trunc(ih*0.88/2)*2)/2,"
                f"{fg_scale},"
                f"colorbalance=rs=0.03:gs=0.01:bs=-0.02,"
                f"eq=contrast=1.04:saturation=1.06,"
                f"unsharp=3:3:0.3:3:3:0.0"
            )
            bg_chain = (
                "scale=720:1280:force_original_aspect_ratio=increase:flags=fast_bilinear,"
                "crop=720:1280,"
                "boxblur=24:4,"
                "colorbalance=rs=-0.05:gs=0.04:bs=-0.02,"
                "eq=brightness=-0.34:saturation=0.80"
            )

            if has_overlay:
                filter_complex = (
                    f"[0:v]{bg_chain}[bg];"
                    f"[0:v]{fg_chain}[fg];"
                    f"[bg][fg]overlay={vx}:{vy}:shortest=1[ comp ];"
                    f"[ comp ][1:v]overlay=0:0:format=auto,format=yuv420p[vout]"
                ).replace("[ comp ]", "[comp]")
                inputs = ["-i", str(target), "-i", str(overlay_png)]
            else:
                filter_complex = (
                    f"[0:v]{bg_chain}[bg];"
                    f"[0:v]{fg_chain}[fg];"
                    f"[bg][fg]overlay={vx}:{vy},format=yuv420p[vout]"
                )
                inputs = ["-i", str(target)]

            audio_args = []
            if has_audio:
                fb_af = (
                    "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-42dB,"
                    "highpass=f=85,"
                    "aresample=44100,"
                    "asetrate=44100*1.03,"
                    "aresample=44100,"
                    "atempo=1.02,"
                    "aecho=0.8:0.88:18:0.10,"
                    "equalizer=f=3000:width_type=h:width=1000:g=2,"
                    "dynaudnorm=f=150:g=15"
                )
                audio_args = ["-map", "0:a:0", "-af", fb_af, "-c:a", "aac", "-b:a", "192k"]

            cmd = [
                ffmpeg_exe,
                "-y",
                *inputs,
                "-map_metadata", "-1",
                "-map_chapters", "-1",
                "-filter_complex", filter_complex,
                "-map", "[vout]",
                *audio_args,
                "-c:v", "libx264",
                "-threads", "2",
                "-preset", "veryfast",
                "-crf", "22",
                "-g", "48",
                "-keyint_min", "48",
                "-movflags", "+faststart",
                str(temp_out),
            ]
            print(f"[*] Applying Princess of Jannah Studio Frame + Halal Vocal Remaster ({orig_w}x{orig_h} -> 720x1280) for: {target.name} ...")
        else:
            if orig_w <= orig_h:
                target_w = min(1080, max(720, (orig_w // 2) * 2))
            else:
                target_w = min(1920, max(1280, (orig_w // 2) * 2))
            target_h = max(2, (round(target_w * orig_h / max(1, orig_w)) // 2) * 2)

            if is_shared_link:
                video_filter = (
                    f"crop=trunc(iw*0.96/2)*2:trunc(ih*0.96/2)*2:(iw-trunc(iw*0.96/2)*2)/2:(ih-trunc(ih*0.96/2)*2)/2,"
                    f"scale={target_w}:{target_h}:flags=lanczos,"
                    f"unsharp=3:3:0.3:3:3:0.0,"
                    f"eq=contrast=1.03:saturation=1.05:brightness=0.005,"
                    f"format=yuv420p"
                )
            else:
                video_filter = (
                    f"scale={target_w}:{target_h}:flags=lanczos,"
                    f"eq=contrast=1.02:saturation=1.03,"
                    f"format=yuv420p"
                )

            audio_args = []
            if has_audio:
                std_af = (
                    "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-42dB,"
                    "highpass=f=85,"
                    "equalizer=f=3000:width_type=h:width=1000:g=2,"
                    "dynaudnorm=f=150:g=15"
                )
                audio_args = ["-af", std_af, "-c:a", "aac", "-b:a", "192k"]

            cmd = [
                ffmpeg_exe,
                "-y",
                "-i", str(target),
                "-map_metadata", "-1",
                "-map_chapters", "-1",
                "-vf", video_filter,
                *audio_args,
                "-c:v", "libx264",
                "-threads", "2",
                "-preset", "veryfast",
                "-crf", "22",
                "-movflags", "+faststart",
                str(temp_out),
            ]
            print(f"[*] Mastering HD video ({orig_w}x{orig_h} -> {target_w}x{target_h}) & retention audio for: {target.name} ...")

        res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if res.returncode == 0 and temp_out.exists() and temp_out.stat().st_size > 50_000:
            shutil.move(str(temp_out), str(target))
            print(f"[+] Mastering complete: {target.name} ({target.stat().st_size / (1024*1024):.2f} MB)")
            return True
        else:
            if temp_out.exists():
                temp_out.unlink(missing_ok=True)
            print(f"[!] FFmpeg mastering returned non-zero ({res.returncode}): {(res.stderr or '')[-300:]}")
            return False
    except Exception as e:
        if temp_out.exists():
            temp_out.unlink(missing_ok=True)
        print(f"[!] FFmpeg mastering exception ({e}), keeping original video.")
        return False
    finally:
        if overlay_png.exists():
            overlay_png.unlink(missing_ok=True)


# =====================================================================
# 3. ADAPTIVE PAGE-STAGE VELOCITY ENGINE
# =====================================================================

def _slot_24h_to_12h(slot_24h: str) -> str:
    try:
        h, m = map(int, slot_24h.split(":"))
        suffix = "AM" if h < 12 else "PM"
        h12 = h % 12
        if h12 == 0:
            h12 = 12
        return f"{h12:02d}:{m:02d} {suffix}"
    except Exception:
        return slot_24h


def get_adaptive_wat_schedule(force_refresh: bool = False) -> dict:
    """
    Determines the page's current growth stage based on live Facebook Page follower count
    and returns the optimal daily WAT posting schedule:
    - Stage 1 (0 - 499 followers): 4 prime WAT slots/day (Incubation & Trust Building)
    - Stage 2 (500 - 4,999 followers): 5 WAT slots/day (Momentum & Expansion)
    - Stage 3 (5,000+ followers): 7 WAT slots/day (24-Hour Viral Authority)
    """
    now_ts = time.time()
    cached = {}

    if ANALYTICS_CACHE_FILE.exists() and not force_refresh:
        try:
            with open(ANALYTICS_CACHE_FILE, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if now_ts - cached.get("timestamp", 0) < 1200 and "schedule_info" in cached:
                return cached["schedule_info"]
        except Exception:
            pass

    followers = cached.get("followers_count", 0)
    page_name = cached.get("page_name", "Princess Of Jannah")

    if PAGE_ID and PAGE_ACCESS_TOKEN and PAGE_ID != "your_page_id_here":
        try:
            r = requests.get(
                f"{BASE_GRAPH_URL}/{PAGE_ID}",
                params={"fields": "id,name,followers_count,fan_count", "access_token": PAGE_ACCESS_TOKEN},
                timeout=12,
            )
            if r.status_code == 200:
                data = r.json()
                followers = int(data.get("followers_count") or data.get("fan_count") or 0)
                page_name = data.get("name", page_name).strip()
        except Exception:
            pass

    if followers < 500:
        stage_num = 1
        stage_name = "Stage 1: Incubation & Trust Building (0–499 Followers)"
        slots = STAGE_1_SLOTS
        rationale = "4 prime WAT slots/day spaced 4–6h apart to maximize completion rate & avoid new-page spam filters."
    elif followers < 5000:
        stage_num = 2
        stage_name = "Stage 2: Momentum & Expansion (500–4,999 Followers)"
        slots = STAGE_2_SLOTS
        rationale = "5 high-velocity WAT slots/day capturing Fajr, morning commute, post-Dhuhr, Asr, and night peak."
    else:
        stage_num = 3
        stage_name = "Stage 3: Viral Authority (5,000+ Followers)"
        slots = STAGE_3_SLOTS
        rationale = "7 daily WAT slots across the full 24-hour cycle including Tahajjud & global diaspora windows."

    schedule_info = {
        "page_name": page_name,
        "page_id": PAGE_ID,
        "followers_count": followers,
        "stage_num": stage_num,
        "stage_name": stage_name,
        "slots": slots,
        "slots_12h": [_slot_24h_to_12h(s) for s in slots],
        "posts_per_day": len(slots),
        "rationale": rationale,
        "updated_at_wat": now_wat().strftime("%Y-%m-%d %I:%M:%S %p WAT"),
    }

    try:
        cached["timestamp"] = now_ts
        cached["followers_count"] = followers
        cached["page_name"] = page_name
        cached["schedule_info"] = schedule_info
        with open(ANALYTICS_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cached, f, indent=2)
    except Exception:
        pass

    return schedule_info


# =====================================================================
# 4. LIVE META GRAPH API ANALYTICS & QUEUE OPTIMIZER
# =====================================================================

def fetch_page_analytics() -> dict:
    """
    Queries live Facebook Graph API for Page metrics and published Reel engagement
    (plays/views, likes, comments, shares, status).
    """
    sched = get_adaptive_wat_schedule(force_refresh=True)

    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            history = json.load(f)
    except Exception:
        history = []

    try:
        with open(QUEUE_FILE, "r", encoding="utf-8") as f:
            queue = json.load(f)
        pending_count = len([q for q in queue if q.get("status") == "pending"])
    except Exception:
        pending_count = 0

    reel_metrics = []
    total_likes = 0
    total_comments = 0
    total_shares = 0
    total_views = 0

    # Check up to last 10 published reels in history
    for item in reversed(history[-10:]):
        vid_id = item.get("fb_video_id") or item.get("facebook_result", {}).get("video_id")
        if not vid_id:
            continue

        views = 0
        likes = 0
        comments = 0
        shares = 0
        v_status = "published"
        permalink = f"https://www.facebook.com/reel/{vid_id}/"

        if PAGE_ID and PAGE_ACCESS_TOKEN:
            try:
                r = requests.get(
                    f"{BASE_GRAPH_URL}/{vid_id}",
                    params={
                        "fields": "id,views,permalink_url,status,likes.summary(true),comments.summary(true)",
                        "access_token": PAGE_ACCESS_TOKEN,
                    },
                    timeout=12,
                )
                if r.status_code == 200:
                    vdata = r.json()
                    views = int(vdata.get("views") or 0)
                    likes = int(vdata.get("likes", {}).get("summary", {}).get("total_count", 0))
                    comments = int(vdata.get("comments", {}).get("summary", {}).get("total_count", 0))
                    v_status = vdata.get("status", {}).get("video_status", "ready")
                    if vdata.get("permalink_url"):
                        permalink = f"https://www.facebook.com{vdata['permalink_url']}"
            except Exception:
                pass

        total_views += views
        total_likes += likes
        total_comments += comments
        total_shares += shares

        reel_metrics.append({
            "video_id": vid_id,
            "scholar": item.get("scholar", "Maluman Sunnah"),
            "duration": item.get("duration", 0),
            "published_at": item.get("published_at", ""),
            "views": views,
            "likes": likes,
            "comments": comments,
            "shares": shares,
            "status": v_status,
            "permalink": permalink,
        })

    return {
        "schedule": sched,
        "total_published": len(history),
        "pending_in_queue": pending_count,
        "totals": {
            "views": total_views,
            "likes": total_likes,
            "comments": total_comments,
            "shares": total_shares,
        },
        "reels": reel_metrics,
    }


def format_whatsapp_analytics_card() -> str:
    """
    Formats a clean Hausa/English Social Media Growth Report card for WhatsApp and CLI.
    """
    data = fetch_page_analytics()
    sched = data["schedule"]
    totals = data["totals"]
    slots_str = ", ".join(sched["slots_12h"])

    lines = [
        "*PRINCESS OF JANNAH — SOCIAL MEDIA GROWTH REPORT*",
        "",
        f"• *Shafi (Page):* {sched['page_name']} (`{sched['page_id']}`)",
        f"• *Mabiya (Followers):* {sched['followers_count']}",
        f"• *Matakin Girma (Growth Stage):* {sched['stage_name']}",
        f"• *Tsarin Wallafawa (Daily Velocity):* Posts {sched['posts_per_day']} a rana ({slots_str} WAT)",
        f"• *Bidiyoyin da aka wallafa:* {data['total_published']} | *A Queue:* {data['pending_in_queue']}",
        f"• *Jimillar Kallo (Views):* {totals['views']} | *Likes:* {totals['likes']} | *Comments:* {totals['comments']}",
        "",
        "*REELS NA KARSHE A FACEBOOK:*",
    ]

    if not data["reels"]:
        lines.append("• Babu bidiyon da aka wallafa tukuna.")
    else:
        for idx, r in enumerate(data["reels"][:5], 1):
            lines.append(
                f"{idx}. *{r['scholar']}* ({r['duration']}s)\n"
                f"   Status: `{r['status'].upper()}` | Views: {r['views']} | Likes: {r['likes']} | Comments: {r['comments']}\n"
                f"   🔗 {r['permalink']}"
            )

    return "\n".join(lines)


def optimize_existing_queue() -> int:
    """
    Upgrades all pending items in data/queue.json with:
    1. Rotating Hausa Viral Caption Archetypes (preserving user-shared captions).
    2. FFmpeg 0.0s hook & voice clarity audio mastering.
    """
    if not QUEUE_FILE.exists():
        return 0

    queue = safe_read_json_list(QUEUE_FILE)

    with open(SCHOLARS_FILE, "r", encoding="utf-8") as f:
        raw_scholars = json.load(f)
    scholar_list = raw_scholars if isinstance(raw_scholars, list) else raw_scholars.get("scholars", [])
    scholars = {s["id"]: s for s in scholar_list if isinstance(s, dict) and "id" in s}

    upgraded = 0
    for idx, item in enumerate(queue):
        if item.get("status") == "failed" and item.get("source_url") and not item.get("retried_after_disk_fix"):
            item["status"] = "pending"
            item["retried_after_disk_fix"] = True
            item.pop("error", None)
            atomic_write_json(QUEUE_FILE, queue)
        if item.get("status") != "pending":
            continue

        scholar_id = item.get("scholar_id", "")
        scholar = scholars.get(scholar_id, {"name": item.get("scholar", "Maluman Sunnah"), "hashtags": []})
        is_shared = bool(item.get("is_shared_link", False))

        # 1. Sanitize shared captions (strip competitor promos / enrich emoji-only) or upgrade fallback captions
        old_caption = item.get("caption", "")
        if is_shared:
            from downloader import clean_caption
            scholar_arg = scholar if scholar_id and scholar_id != "unknown" else None
            new_cap = clean_caption(
                old_caption,
                old_caption,
                scholar_arg,
                is_shared_link=True,
                seed_key=item.get("source_video_id") or item.get("id", ""),
            )
            if new_cap != old_caption:
                item["caption"] = new_cap
                print(f"[+] Sanitized/enriched shared caption for [{item['id']}]")
        elif "@followers" not in old_caption:
            raw_topic = old_caption.split("\n")[0].strip()
            item["caption"] = build_viral_caption(
                raw_title=raw_topic,
                scholar=scholar,
                is_shared_link=False,
                archetype_index=idx % 4,
            )
            item["viral_archetype"] = idx % 4
            print(f"[+] Upgraded caption for [{item['id']}] ({scholar.get('name')}) -> Archetype #{idx % 4}")

        # 2. Run FFmpeg Studio Frame / HD retention mastering if not yet mastered at latest version
        vpath = item.get("video_path", "")
        src_url = item.get("source_url", "")
        is_fb_src = is_facebook_source_url(src_url)
        master_key = "studio_v3_mastered" if is_fb_src else ("hd_v2_mastered" if is_shared else "audio_mastered")

        if vpath and not item.get(master_key):
            local_v = Path(vpath)
            if not local_v.exists():
                from config import MEDIA_DIR
                local_v = MEDIA_DIR / Path(vpath).name
            # Fetch clean HD stream into spacious /tmp media_vault if missing or upgrading from v2 -> Studio Frame v3
            if (not local_v.exists() or (is_fb_src and item.get("hd_v2_mastered"))) and src_url.startswith("http"):
                from downloader import download_media_to_path
                download_media_to_path(src_url, local_v)

            if local_v.exists():
                if master_video_for_retention(
                    local_v,
                    is_shared_link=is_shared,
                    source_url=src_url,
                    caption_text=item.get("caption", ""),
                    scholar_name=item.get("scholar", ""),
                ):
                    item["audio_mastered"] = True
                    item["hd_v2_mastered"] = True
                    if is_fb_src:
                        item["studio_v3_mastered"] = True
                    atomic_write_json(QUEUE_FILE, queue)

        upgraded += 1

    atomic_write_json(QUEUE_FILE, queue)
    return upgraded


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Princess of Jannah — Viral Social Media Growth Engine")
    parser.add_argument("--report", action="store_true", help="Print live Facebook Page growth & analytics report")
    parser.add_argument("--optimize-queue", action="store_true", help="Upgrade queued videos with viral captions & FFmpeg mastering")
    args = parser.parse_args()

    if args.optimize_queue:
        count = optimize_existing_queue()
        print(f"[OK] Optimized {count} queued video(s).")
    else:
        print(format_whatsapp_analytics_card())
