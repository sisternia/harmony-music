"""AI Song Composer — Qwen3.5 structured lyricist prompts, exact line enforcement,
and instant playable two-hand Piano Guide MIDI synthesis for ACE-Step 1.5 songs.

100% open-weights & commercial-safe compatible (Qwen3.5 Apache 2.0 + ACE-Step 1.5 MIT).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Presets & Constants
# ---------------------------------------------------------------------------

COMPOSE_LANGUAGES: tuple[dict[str, str], ...] = (
    {"id": "vi", "label": "Tiếng Việt", "native": "Tiếng Việt"},
    {"id": "en", "label": "Tiếng Anh", "native": "English"},
    {"id": "ja", "label": "Tiếng Nhật", "native": "日本語"},
    {"id": "ko", "label": "Tiếng Hàn", "native": "한국어"},
    {"id": "zh", "label": "Tiếng Trung", "native": "中文"},
    {"id": "fr", "label": "Tiếng Pháp", "native": "Français"},
    {"id": "es", "label": "Tiếng Tây Ban Nha", "native": "Español"},
    {"id": "de", "label": "Tiếng Đức", "native": "Deutsch"},
)

COMPOSE_LANGUAGE_BY_ID: dict[str, dict[str, str]] = {item["id"]: item for item in COMPOSE_LANGUAGES}

COMPOSE_GENRES: tuple[dict[str, Any], ...] = (
    {
        "id": "ballad",
        "label": "Ballad Piano",
        "bpm": 76,
        "tags": "emotional piano ballad, warm grand piano, soft strings, delicate acoustic accompaniment",
        "key": "C major",
        "chords": ["C", "G", "Am", "F"],
    },
    {
        "id": "pop",
        "label": "Pop Hiện đại",
        "bpm": 108,
        "tags": "modern melodic pop, bright piano chords, crisp drums, catchy chorus, clean studio mix",
        "key": "G major",
        "chords": ["G", "D", "Em", "C"],
    },
    {
        "id": "acoustic",
        "label": "Acoustic / Indie",
        "bpm": 92,
        "tags": "indie acoustic folk, fingerpicked guitar, warm upright piano, intimate room ambiance",
        "key": "D major",
        "chords": ["D", "A", "Bm", "G"],
    },
    {
        "id": "lofi",
        "label": "Lo-fi / Chill",
        "bpm": 80,
        "tags": "chill lofi hip hop, warm Rhodes electric piano, mellow jazzy chords, soft vinyl warmth",
        "key": "F major",
        "chords": ["Fmaj7", "Em7", "Dm7", "Cmaj7"],
    },
    {
        "id": "anime",
        "label": "Anime / J-Pop",
        "bpm": 134,
        "tags": "energetic anime j-pop, sparkling piano arpeggios, driving rock drums, soaring chorus",
        "key": "A minor",
        "chords": ["F", "G", "Em", "Am"],
    },
    {
        "id": "rnb",
        "label": "R&B / Soul",
        "bpm": 88,
        "tags": "smooth modern r&b soul, lush electric piano, warm bass groove, silky vocal harmonies",
        "key": "Eb major",
        "chords": ["Eb", "Cm", "Ab", "Bb"],
    },
    {
        "id": "edm",
        "label": "EDM / Synthpop",
        "bpm": 124,
        "tags": "melodic synthpop edm, shimmering arpeggiated synths, punchy four-on-the-floor beat, euphoric drop",
        "key": "E minor",
        "chords": ["Em", "C", "G", "D"],
    },
    {
        "id": "classical",
        "label": "Cổ điển / Neoclassical",
        "bpm": 72,
        "tags": "neoclassical solo piano and strings, expressive rubato phrasing, concert hall reverb",
        "key": "D minor",
        "chords": ["Dm", "Bb", "F", "C"],
    },
)

COMPOSE_GENRE_BY_ID: dict[str, dict[str, Any]] = {item["id"]: item for item in COMPOSE_GENRES}

COMPOSE_MOODS: tuple[dict[str, str], ...] = (
    {"id": "emotional", "label": "Sâu lắng & Cảm xúc", "tags": "emotional, heartfelt, expressive"},
    {"id": "romantic", "label": "Lãng mạn & Ngọt ngào", "tags": "romantic, tender, dreamy, warm"},
    {"id": "uplifting", "label": "Tươi sáng & Tích cực", "tags": "uplifting, hopeful, bright, joyful"},
    {"id": "nostalgic", "label": "Hoài niệm & Dịu nhẹ", "tags": "nostalgic, bittersweet, reflective"},
    {"id": "epic", "label": "Hào hùng & Bùng nổ", "tags": "cinematic, soaring, dramatic, inspiring"},
    {"id": "chill", "label": "Thư giãn & Êm dịu", "tags": "relaxing, cozy, calm, late-night vibe"},
)

COMPOSE_MOOD_BY_ID: dict[str, dict[str, str]] = {item["id"]: item for item in COMPOSE_MOODS}

COMPOSE_VOCAL_STYLES: tuple[dict[str, str], ...] = (
    {"id": "female_warm", "label": "Giọng nữ ấm áp", "tags": "clear warm female vocal"},
    {"id": "female_airy", "label": "Giọng nữ trong trẻo", "tags": "airy expressive female soprano vocal"},
    {"id": "male_warm", "label": "Giọng nam trầm ấm", "tags": "warm emotional male baritone vocal"},
    {"id": "male_bright", "label": "Giọng nam trẻ trung", "tags": "clear youthful male tenor vocal"},
    {"id": "duet", "label": "Song ca Nam & Nữ", "tags": "male and female vocal duet with rich harmonies"},
    {"id": "instrumental", "label": "Không lời (Instrumental)", "tags": "instrumental only, no vocals, expressive lead melody"},
)

COMPOSE_VOCAL_BY_ID: dict[str, dict[str, str]] = {item["id"]: item for item in COMPOSE_VOCAL_STYLES}

COMPOSE_KEYS: tuple[str, ...] = (
    "C major",
    "G major",
    "D major",
    "A major",
    "F major",
    "Bb major",
    "Eb major",
    "A minor",
    "E minor",
    "D minor",
    "B minor",
    "G minor",
    "C minor",
)

COMPOSE_TOPIC_IDEAS: tuple[dict[str, Any], ...] = (
    {
        "title": "Mưa chiều Đà Lạt",
        "topic": "Một buổi chiều mưa nhẹ ở Đà Lạt, hai người ngồi bên quán cà phê nhỏ nghe tiếng piano và nhớ về kỷ niệm đầu tiên",
        "language": "vi",
        "genre": "ballad",
        "mood": "nostalgic",
        "line_count": 12,
        "duration_sec": 90,
    },
    {
        "title": "Hành trình tuổi trẻ",
        "topic": "Khát vọng bước ra thế giới, vượt qua những ngày hoài nghi để tỏa sáng cùng bạn bè dưới bầu trời bình minh",
        "language": "vi",
        "genre": "pop",
        "mood": "uplifting",
        "line_count": 16,
        "duration_sec": 120,
    },
    {
        "title": "Midnight Tokyo Glow",
        "topic": "Walking alone through glowing Tokyo neon rain at midnight, finding quiet hope in city lights",
        "language": "en",
        "genre": "lofi",
        "mood": "chill",
        "line_count": 12,
        "duration_sec": 90,
    },
    {
        "title": "Sakura Promise",
        "topic": "Cherry blossoms drifting past a school window on graduation day, promising to meet again under spring skies",
        "language": "ja",
        "genre": "anime",
        "mood": "emotional",
        "line_count": 16,
        "duration_sec": 120,
    },
)

_SECTION_HEADER_RE = re.compile(r"^\s*\[[^\]]{1,48}\]\s*$")
_KEY_NORMALIZE_RE = re.compile(r"^\s*([A-Ga-g])([#b♯♭]?)\s*(major|minor|maj|min|m)?\s*$", re.IGNORECASE)

_PITCH_CLASS: dict[str, int] = {
    "C": 0,
    "C#": 1,
    "DB": 1,
    "D": 2,
    "D#": 3,
    "EB": 3,
    "E": 4,
    "F": 5,
    "F#": 6,
    "GB": 6,
    "G": 7,
    "G#": 8,
    "AB": 8,
    "A": 9,
    "A#": 10,
    "BB": 10,
    "B": 11,
}


def get_compose_presets() -> dict[str, Any]:
    return {
        "languages": list(COMPOSE_LANGUAGES),
        "genres": list(COMPOSE_GENRES),
        "moods": list(COMPOSE_MOODS),
        "vocal_styles": list(COMPOSE_VOCAL_STYLES),
        "keys": list(COMPOSE_KEYS),
        "topic_ideas": list(COMPOSE_TOPIC_IDEAS),
        "limits": {
            "min_lines": 4,
            "max_lines": 48,
            "min_duration_sec": 15,
            "max_duration_sec": 300,
            "min_bpm": 50,
            "max_bpm": 200,
        },
        "models": {
            "lyrics_model": "Qwen/Qwen3-8B",
            "lyrics_license": "Apache 2.0",
            "music_model": "ACE-Step 1.5 (acestep-v15-turbo)",
            "music_license": "MIT",
        },
    }


def normalize_key_label(raw: str | None, fallback: str = "C major") -> str:
    text = (raw or "").strip().replace("♯", "#").replace("♭", "b")
    m = _KEY_NORMALIZE_RE.match(text)
    if not m:
        return fallback
    root = m.group(1).upper()
    acc = m.group(2) or ""
    mode_raw = (m.group(3) or "").lower()
    mode = "minor" if mode_raw in ("m", "min", "minor") else "major"
    return f"{root}{acc} {mode}"


def count_lyric_lines(lyrics_text: str) -> int:
    """Count non-empty sung lyric lines (excluding `[Verse]`/`[Chorus]`/`[Instrumental]` headers)."""
    total = 0
    for raw in (lyrics_text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if _SECTION_HEADER_RE.match(line):
            continue
        total += 1
    return total


def parse_lyrics_to_sections(lyrics_text: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current_tag = "[Verse 1]"
    current_lines: list[str] = []
    for raw in (lyrics_text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if _SECTION_HEADER_RE.match(line):
            if current_lines:
                sections.append({"tag": current_tag, "lines": current_lines})
                current_lines = []
            current_tag = line
            continue
        current_lines.append(line)
    if current_lines:
        sections.append({"tag": current_tag, "lines": current_lines})
    return sections


def format_sections_to_lyrics(sections: list[dict[str, Any]], *, instrumental: bool = False) -> str:
    if instrumental or not sections:
        return "[Instrumental]"
    blocks: list[str] = []
    for sec in sections:
        tag = str(sec.get("tag") or "[Verse]").strip()
        if not (tag.startswith("[") and tag.endswith("]")):
            tag = f"[{tag.strip('[] ')}]"
        lines = [str(x).strip() for x in (sec.get("lines") or []) if str(x).strip()]
        if not lines:
            continue
        blocks.append(tag + "\n" + "\n".join(lines))
    return "\n\n".join(blocks) if blocks else "[Instrumental]"


def _plan_section_layout(total_lines: int, section_tags: list[str] | None = None) -> list[tuple[str, int]]:
    """Distribute exact `total_lines` across musical sections naturally."""
    n = max(4, min(48, int(total_lines)))
    if section_tags:
        if len(section_tags) > n:
            raise ValueError("Mỗi đoạn cần ít nhất một câu lời.")
        per_section, extra = divmod(n, len(section_tags))
        return [(tag, per_section + int(i < extra)) for i, tag in enumerate(section_tags)]
    if n <= 6:
        v = n // 2
        return [("[Verse 1]", v), ("[Chorus]", n - v)]
    if n <= 10:
        v = n // 2
        return [("[Verse 1]", v), ("[Chorus]", n - v)]
    if n <= 16:
        c = max(4, round(n * 0.34))
        v1 = (n - c) // 2
        v2 = n - c - v1
        return [("[Verse 1]", v1), ("[Chorus]", c), ("[Verse 2]", v2)]
    if n <= 24:
        v1 = round(n * 0.25)
        c1 = round(n * 0.25)
        v2 = round(n * 0.25)
        br = max(2, round(n * 0.12))
        c2 = n - (v1 + c1 + v2 + br)
        if c2 < 2:
            br = max(2, br - (2 - c2))
            c2 = n - (v1 + c1 + v2 + br)
        return [("[Verse 1]", v1), ("[Chorus]", c1), ("[Verse 2]", v2), ("[Bridge]", br), ("[Chorus]", c2)]
    v1 = round(n * 0.22)
    c1 = round(n * 0.22)
    v2 = round(n * 0.22)
    br = round(n * 0.12)
    c2 = round(n * 0.14)
    out = n - (v1 + c1 + v2 + br + c2)
    if out < 2:
        c2 += out
        return [("[Verse 1]", v1), ("[Chorus]", c1), ("[Verse 2]", v2), ("[Bridge]", br), ("[Chorus]", c2)]
    return [("[Verse 1]", v1), ("[Chorus]", c1), ("[Verse 2]", v2), ("[Bridge]", br), ("[Chorus]", c2), ("[Outro]", out)]


def build_lyricist_messages(
    *,
    topic: str,
    language: str = "vi",
    line_count: int = 12,
    genre: str = "ballad",
    mood: str = "emotional",
    vocal_style: str = "female_warm",
    instrumental: bool = False,
    duration_sec: int = 90,
    section_tags: list[str] | None = None,
) -> list[dict[str, str]]:
    """Build chat messages for Qwen3.5 to return structured JSON lyrics & musical plan."""
    lang_info = COMPOSE_LANGUAGE_BY_ID.get(language, COMPOSE_LANGUAGE_BY_ID["vi"])
    genre_info = COMPOSE_GENRE_BY_ID.get(genre, COMPOSE_GENRE_BY_ID["ballad"])
    mood_info = COMPOSE_MOOD_BY_ID.get(mood, COMPOSE_MOOD_BY_ID["emotional"])
    vocal_info = COMPOSE_VOCAL_BY_ID.get(
        "instrumental" if instrumental else vocal_style,
        COMPOSE_VOCAL_BY_ID["female_warm"],
    )

    layout = _plan_section_layout(line_count, section_tags if not instrumental else None)
    layout_desc = ", ".join(f"{tag}: {cnt} lines" for tag, cnt in layout)

    system_msg = (
        "You are an acclaimed professional songwriter, poet, and music producer. "
        "You write singable, rhythmic, emotionally vivid song lyrics with natural rhyme and phrasing, "
        "plus clean production metadata for ACE-Step 1.5 music synthesis. "
        "You MUST return strictly valid JSON with NO extra text, NO markdown fences, and NO explanations."
    )

    if instrumental:
        user_msg = (
            f"Design an instrumental musical composition concept based on:\n"
            f"- Topic / Inspiration: {topic.strip()}\n"
            f"- Title language: {lang_info['native']} ({lang_info['id']})\n"
            f"- Genre: {genre_info['label']} ({genre_info['tags']})\n"
            f"- Mood: {mood_info['label']} ({mood_info['tags']})\n"
            f"- Target duration: {int(duration_sec)} seconds\n\n"
            "Return ONLY a JSON object with this exact schema:\n"
            "{\n"
            '  "title": "poetic song title in the requested language",\n'
            '  "style_tags": "concise English musical prompt (< 320 chars) describing instruments, lead melody, arrangement, mix, instrumental only, no vocals",\n'
            f'  "bpm": {genre_info["bpm"]},\n'
            f'  "key_label": "{genre_info["key"]}",\n'
            '  "chords": ["C", "G", "Am", "F"],\n'
            '  "sections": []\n'
            "}"
        )
    else:
        if section_tags:
            breakdown = (
                f"Required sections in this exact order: {layout_desc}. "
                "Keep every occurrence, including repeated tags. Write lyrics suited to each section. "
                "Do not add, omit, rename, merge, or reorder sections."
            )
            example = [{"tag": tag, "lines": [f"line {i + 1}" for i in range(cnt)]} for tag, cnt in layout]
        else:
            breakdown = f"Recommended section breakdown: {layout_desc}"
            example = [
                {"tag": "[Verse 1]", "lines": ["line 1", "line 2"]},
                {"tag": "[Chorus]", "lines": ["line 3", "line 4"]},
            ]
        user_msg = (
            f"Write original song lyrics and musical arrangement metadata based on:\n"
            f"- Topic / Story: {topic.strip() or 'Choose an original theme suited to the genre and mood.'}\n"
            f"- Lyrics language: {lang_info['native']} (ISO code: {lang_info['id']}) — write ALL lyric lines naturally in this exact language.\n"
            f"- Genre: {genre_info['label']} ({genre_info['tags']})\n"
            f"- Mood: {mood_info['label']} ({mood_info['tags']})\n"
            f"- Vocal style: {vocal_info['tags']}\n"
            f"- Target duration: {int(duration_sec)} seconds\n"
            f"- EXACT TOTAL LYRIC LINES REQUIRED: {int(line_count)} lines total across all sections.\n"
            f"- {breakdown}\n\n"
            "Strict rules:\n"
            f"1. Count every lyric line carefully: sum(len(section['lines'])) MUST equal EXACTLY {int(line_count)}.\n"
            "2. Do NOT put section headers inside `lines` arrays, and do NOT number lines (no '1.', '2.').\n"
            "3. Keep each line singable (6-14 syllables), lyrical, rhythmic, and faithful to the topic.\n"
            "4. `style_tags` MUST be concise English tags (< 320 chars) suitable for ACE-Step 1.5 audio generation.\n"
            "5. `key_label` MUST use format like 'C major' or 'A minor'; `chords` MUST contain 4 to 8 standard chord symbols.\n\n"
            "Return ONLY a JSON object with this exact schema:\n"
            "{\n"
            '  "title": "poetic song title",\n'
            '  "style_tags": "English tags describing genre, instruments, mood, vocal timbre, production",\n'
            f'  "bpm": {genre_info["bpm"]},\n'
            f'  "key_label": "{genre_info["key"]}",\n'
            '  "chords": ["C", "G", "Am", "F"],\n'
            f'  "sections": {json.dumps(example, ensure_ascii=False)}\n'
            "}"
        )
    return [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": user_msg},
    ]


def _clean_lyric_line(raw: str) -> str:
    text = str(raw or "").strip()
    text = re.sub(r"^\d+[\.\)\-:]\s*", "", text).strip()
    if _SECTION_HEADER_RE.match(text):
        return ""
    return text


def normalize_lyrics_payload(
    payload: dict[str, Any],
    *,
    topic: str,
    language: str,
    target_lines: int,
    genre: str,
    mood: str,
    vocal_style: str,
    instrumental: bool,
    section_tags: list[str] | None = None,
) -> dict[str, Any]:
    """Sanitize LLM output and enforce exact target line count when requested."""
    genre_info = COMPOSE_GENRE_BY_ID.get(genre, COMPOSE_GENRE_BY_ID["ballad"])
    mood_info = COMPOSE_MOOD_BY_ID.get(mood, COMPOSE_MOOD_BY_ID["emotional"])
    vocal_info = COMPOSE_VOCAL_BY_ID.get(
        "instrumental" if instrumental else vocal_style,
        COMPOSE_VOCAL_BY_ID["female_warm"],
    )

    title = str(payload.get("title") or "").strip()[:120]
    if not title:
        title = (topic.strip()[:48] or "Sáng tác mới").rstrip(".,;:")

    default_tags = f"{genre_info['tags']}, {mood_info['tags']}, {vocal_info['tags']}"
    style_tags = str(payload.get("style_tags") or "").strip()[:480] or default_tags
    if instrumental and "instrumental" not in style_tags.lower():
        style_tags = f"{style_tags}, instrumental only, no vocals"[:480]

    try:
        bpm = max(50, min(200, int(round(float(payload.get("bpm") or genre_info["bpm"])))))
    except (TypeError, ValueError):
        bpm = int(genre_info["bpm"])

    key_label = normalize_key_label(str(payload.get("key_label") or ""), fallback=str(genre_info["key"]))

    raw_chords = payload.get("chords")
    chords: list[str] = []
    if isinstance(raw_chords, list):
        for c in raw_chords[:12]:
            clean_c = str(c or "").strip()
            if clean_c and re.match(r"^[A-G][#b]?(?:m|maj7|m7|7|sus2|sus4|dim|aug|add9)?(?:/[A-G][#b]?)?$", clean_c):
                chords.append(clean_c)
    if len(chords) < 2:
        chords = list(genre_info["chords"])

    if instrumental or target_lines <= 0:
        return {
            "title": title,
            "style_tags": style_tags,
            "bpm": bpm,
            "key_label": key_label,
            "chords": chords,
            "sections": [],
            "lyrics_text": "[Instrumental]",
            "line_count": 0,
        }

    sections: list[dict[str, Any]] = []
    raw_sections = payload.get("sections")
    if isinstance(raw_sections, list):
        for sec in raw_sections:
            if not isinstance(sec, dict):
                continue
            tag = str(sec.get("tag") or "[Verse]").strip()
            if not (tag.startswith("[") and tag.endswith("]")):
                tag = f"[{tag.strip('[] ') or 'Verse'}]"
            raw_lines = sec.get("lines") or []
            if isinstance(raw_lines, str):
                raw_lines = [raw_lines]
            lines = [_clean_lyric_line(line) for x in raw_lines for line in str(x or "").splitlines()]
            lines = [x for x in lines if x]
            if lines:
                sections.append({"tag": tag, "lines": lines})

    if not sections and isinstance(payload.get("lyrics_text"), str):
        sections = parse_lyrics_to_sections(payload["lyrics_text"])

    # Never trim away a requested closing section. Keep lyrics with their original
    # tag when the writer supplied all sections but returned them out of order.
    flat_total = sum(len(s["lines"]) for s in sections)
    if section_tags and flat_total >= target_lines:
        layout = _plan_section_layout(target_lines, section_tags)
        available = list(sections)
        ordered = []
        for tag, size in layout:
            match = next((s for s in available if s["tag"] == tag), None)
            if match is None or len(match["lines"]) < size:
                break
            available.remove(match)
            ordered.append({"tag": tag, "lines": match["lines"][:size]})
        if len(ordered) == len(layout):
            sections = ordered
        else:
            # Some responses omit headers or collapse repeated choruses.
            lines = iter(line for section in sections for line in section["lines"])
            sections = [{"tag": tag, "lines": [next(lines) for _ in range(size)]} for tag, size in layout]
    elif flat_total > target_lines:
        trimmed: list[dict[str, Any]] = []
        remaining = target_lines
        for sec in sections:
            if remaining <= 0:
                break
            take = sec["lines"][:remaining]
            if take:
                trimmed.append({"tag": sec["tag"], "lines": take})
                remaining -= len(take)
        sections = trimmed

    lyrics_text = format_sections_to_lyrics(sections, instrumental=False)
    actual_lines = count_lyric_lines(lyrics_text)
    return {
        "title": title,
        "style_tags": style_tags,
        "bpm": bpm,
        "key_label": key_label,
        "chords": chords,
        "sections": sections,
        "lyrics_text": lyrics_text,
        "line_count": actual_lines,
    }


def generate_offline_draft_lyrics(
    *,
    topic: str,
    language: str = "vi",
    line_count: int = 12,
    genre: str = "ballad",
    mood: str = "emotional",
    vocal_style: str = "female_warm",
    instrumental: bool = False,
    section_tags: list[str] | None = None,
) -> dict[str, Any]:
    """Deterministic local/test lyric planner (used only in tests or explicit mock mode)."""
    genre_info = COMPOSE_GENRE_BY_ID.get(genre, COMPOSE_GENRE_BY_ID["ballad"])
    mood_info = COMPOSE_MOOD_BY_ID.get(mood, COMPOSE_MOOD_BY_ID["emotional"])
    vocal_info = COMPOSE_VOCAL_BY_ID.get(
        "instrumental" if instrumental else vocal_style,
        COMPOSE_VOCAL_BY_ID["female_warm"],
    )
    short_topic = (topic.strip() or "Giai điệu bình yên")[:60]
    if instrumental:
        return normalize_lyrics_payload(
            {
                "title": short_topic,
                "style_tags": f"{genre_info['tags']}, {mood_info['tags']}, instrumental only, no vocals",
                "bpm": genre_info["bpm"],
                "key_label": genre_info["key"],
                "chords": list(genre_info["chords"]),
                "sections": [],
            },
            topic=short_topic,
            language=language,
            target_lines=0,
            genre=genre,
            mood=mood,
            vocal_style=vocal_style,
            instrumental=True,
        )

    templates_by_lang: dict[str, list[str]] = {
        "vi": [
            f"Giữa khung trời dịu êm mang bóng dáng {short_topic}",
            "Từng phím đàn khẽ ngân vang theo nhịp tim bồi hồi",
            "Gió chiều nay mang theo bao nhiêu lời chưa nói",
            "Ánh đèn vàng lặng lẽ soi con đường ta đi qua",
            "Và giai điệu này sẽ giữ lại khoảnh khắc thanh xuân",
            "Dẫu thời gian có trôi qua bao mùa hoa nở",
            "Nghe trong tim còn nguyên vẹn những âm thanh ngọt ngào",
            "Cầm tay nhau bước qua cơn mưa nhẹ cuối ngày",
        ],
        "en": [
            f"Under quiet skies recalling {short_topic}",
            "Soft piano chords are floating through the evening air",
            "Every gentle note carries what we left unsaid",
            "Golden city lights are shimmering along our road",
            "Hold this melody before the moment fades away",
            "Through the turning seasons our refrain will stay",
            "Let the rhythm guide our hearts into the dawn",
            "Singing softly till the quiet night is gone",
        ],
        "ja": [
            f"{short_topic}の記憶が静かに揺れている",
            "ピアノの旋律が夜風に溶けてゆく",
            "言えなかった想いを音符に乗せて",
            "街の灯りが二人の影を照らす",
            "このメロディがいつまでも響くように",
            "季節が巡っても忘れない約束",
            "胸の奥でそっと光る小さな希望",
            "新しい朝へ歩き出す歌声を",
        ],
    }
    pool = templates_by_lang.get(language, templates_by_lang["en"])
    layout = _plan_section_layout(line_count, section_tags)
    sections: list[dict[str, Any]] = []
    idx = 0
    for tag, cnt in layout:
        sec_lines: list[str] = []
        for _ in range(cnt):
            sec_lines.append(pool[idx % len(pool)])
            idx += 1
        sections.append({"tag": tag, "lines": sec_lines})

    result = normalize_lyrics_payload(
        {
            "title": short_topic,
            "style_tags": f"{genre_info['tags']}, {mood_info['tags']}, {vocal_info['tags']}",
            "bpm": genre_info["bpm"],
            "key_label": genre_info["key"],
            "chords": list(genre_info["chords"]),
            "sections": sections,
        },
        topic=short_topic,
        language=language,
        target_lines=line_count,
        genre=genre,
        mood=mood,
        vocal_style=vocal_style,
        instrumental=False,
    )
    result["model_id"] = "local-template-mock"
    return result


# ---------------------------------------------------------------------------
# Instant Playable Two-Hand Piano Guide MIDI Generator (for Piano & Studio)
# ---------------------------------------------------------------------------

def _chord_pitches(chord_symbol: str) -> tuple[int, list[int]]:
    """Parse a chord symbol into (bass_midi_C2_B3, triad_or_tetrad_midi_C4_B4)."""
    clean = (chord_symbol or "C").strip().replace("♯", "#").replace("♭", "b")
    m = re.match(r"^([A-G])([#b]?)(.*)$", clean)
    if not m:
        return 48, [60, 64, 67]
    root_name = (m.group(1) + m.group(2)).upper()
    qual = m.group(3).split("/")[0].lower()
    pc = _PITCH_CLASS.get(root_name, 0)

    bass = 36 + pc
    if bass < 38:
        bass += 12  # keep bass comfortably inside D2-C3

    if qual.startswith("dim"):
        intervals = [0, 3, 6]
    elif qual.startswith("aug"):
        intervals = [0, 4, 8]
    elif qual.startswith("sus2"):
        intervals = [0, 2, 7]
    elif qual.startswith("sus4"):
        intervals = [0, 5, 7]
    elif qual.startswith("m7") and not qual.startswith("maj"):
        intervals = [0, 3, 7, 10]
    elif qual.startswith("maj7"):
        intervals = [0, 4, 7, 11]
    elif qual.startswith("m") and not qual.startswith("maj"):
        intervals = [0, 3, 7]
    elif qual.startswith("7"):
        intervals = [0, 4, 7, 10]
    else:
        intervals = [0, 4, 7]

    root_mid = 60 + pc
    if root_mid > 67:
        root_mid -= 12
    voicing = [root_mid + iv for iv in intervals]
    return bass, voicing


def _scale_notes_for_key(key_label: str) -> list[int]:
    norm = normalize_key_label(key_label, "C major")
    parts = norm.split()
    pc = _PITCH_CLASS.get(parts[0].upper(), 0)
    is_minor = len(parts) > 1 and parts[1].lower() == "minor"
    # Pentatonic-rich diatonic melody palette in C4-A5 range
    intervals = [0, 2, 3, 5, 7, 8, 10, 12, 14, 15, 17, 19] if is_minor else [0, 2, 4, 5, 7, 9, 11, 12, 14, 16, 17, 19]
    base = 60 + pc
    if base > 66:
        base -= 12
    return [base + iv for iv in intervals if 58 <= base + iv <= 84]


def build_composition_piano_midi(
    out_midi_path: Path,
    *,
    bpm: int,
    key_label: str,
    chords: list[str],
    duration_sec: float,
    genre: str = "ballad",
    seed_text: str = "",
) -> dict[str, Any]:
    """Synthesize an expressive, playable two-hand Piano Guide MIDI matching the song's
    exact BPM, key, chord progression, and duration so users can practice immediately on Piano."""
    from symusic import Note, Pedal, Score, Tempo, TimeSignature, Track

    eff_bpm = max(50, min(200, int(bpm or 90)))
    beat = 60.0 / float(eff_bpm)
    bar_sec = beat * 4.0
    eff_dur = max(12.0, min(360.0, float(duration_sec or 60.0)))
    total_bars = max(4, int(math.ceil(eff_dur / bar_sec)))

    chord_list = [c for c in (chords or []) if str(c).strip()] or ["C", "G", "Am", "F"]
    scale = _scale_notes_for_key(key_label)
    digest = hashlib.sha256((seed_text or key_label or "harmony").encode("utf-8")).digest()

    score = Score(ttype="second")
    score.tempos.append(Tempo(0.0, float(eff_bpm), ttype="second"))
    score.time_signatures.append(TimeSignature(0.0, 4, 4, ttype="second"))
    track = Track(name="Grand Piano", program=0, ttype="second")
    score.tracks.append(track)

    def add_note(onset: float, dur: float, pitch: int, vel: int) -> None:
        if onset >= eff_dur or dur <= 0.04:
            return
        clipped_dur = min(dur, max(0.06, eff_dur - onset))
        p = max(28, min(96, int(pitch)))
        track.notes.append(Note(round(onset, 4), round(clipped_dur, 4), p, max(32, min(112, int(vel))), "second"))

    chords_timeline: list[tuple[float, str]] = []
    beats: list[float] = []
    downbeats: list[float] = []

    is_energetic = genre in ("pop", "anime", "edm")
    is_lofi = genre in ("lofi", "rnb")

    for bar in range(total_bars):
        bar_t = bar * bar_sec
        if bar_t >= eff_dur - 0.15:
            break
        downbeats.append(round(bar_t, 4))
        for b in range(4):
            bt = bar_t + b * beat
            if bt <= eff_dur + 0.05:
                beats.append(round(bt, 4))

        chord_lbl = chord_list[bar % len(chord_list)]
        chords_timeline.append((round(bar_t, 3), chord_lbl))
        bass, triad = _chord_pitches(chord_lbl)
        fifth = bass + 7
        octave = bass + 12

        # Sustain pedal per bar
        if bar_t + bar_sec * 0.94 <= eff_dur:
            track.pedals.append(Pedal(round(bar_t, 4), round(bar_sec * 0.92, 4), "second"))

        # Left hand accompaniment pattern tailored to genre
        if is_energetic:
            for step in range(4):
                t = bar_t + step * beat
                if step % 2 == 0:
                    add_note(t, beat * 0.88, bass, 74 if step == 0 else 64)
                    add_note(t, beat * 0.85, fifth, 62)
                else:
                    add_note(t, beat * 0.82, octave, 66)
                    add_note(t, beat * 0.82, triad[1] - 12, 58)
        elif is_lofi:
            add_note(bar_t, beat * 1.9, bass, 66)
            for idx, p in enumerate(triad):
                add_note(bar_t + beat * 0.5 + idx * 0.025, beat * 1.6, p - 12, 56)
            add_note(bar_t + beat * 2.5, beat * 1.3, fifth, 58)
        else:
            # Flowing ballad/classical broken arpeggio
            arp = [bass, fifth, octave, fifth, triad[1] - 12, octave, fifth, bass + 12]
            for idx, p in enumerate(arp):
                t = bar_t + idx * (beat * 0.5)
                add_note(t, beat * 0.72, p, 68 if idx == 0 else 56)

        # Right hand lyrical melody + harmonic anchor aligned to chord tones
        top_chord_tone = triad[-1] + (12 if triad[-1] < 67 else 0)
        # Pick deterministic musical contour per 4-bar phrase
        phrase_pos = bar % 4
        seed_byte = digest[(bar * 3) % len(digest)]
        if phrase_pos == 3:
            # Cadence / breath bar (longer resolving note)
            add_note(bar_t, beat * 2.0, triad[0] + 12, 78)
            add_note(bar_t, beat * 1.9, triad[1], 62)
            add_note(bar_t + beat * 2.0, beat * 1.8, triad[2], 72)
        else:
            # Melodic 4-beat motif anchored on chord & scale tones
            motif_beats = (0.0, 1.0, 2.0, 2.5, 3.0) if is_energetic else (0.0, 1.5, 2.0, 3.0)
            for m_idx, mb in enumerate(motif_beats):
                t = bar_t + mb * beat
                next_mb = motif_beats[m_idx + 1] if m_idx + 1 < len(motif_beats) else 4.0
                dur = max(0.25, (next_mb - mb) * beat * 0.92)
                if m_idx == 0:
                    pitch = top_chord_tone
                    vel = 84
                    # Add gentle harmony third underneath on beat 1
                    add_note(t, min(dur * 1.2, beat * 1.5), triad[0], 60)
                else:
                    scale_idx = (seed_byte + bar * 2 + m_idx * 3) % len(scale)
                    pitch = scale[scale_idx]
                    if pitch < 62:
                        pitch += 12
                    vel = 76 if m_idx == 2 else 70
                add_note(t, dur, pitch, vel)

    out_midi_path.parent.mkdir(parents=True, exist_ok=True)
    score.dump_midi(str(out_midi_path))
    return {
        "bpm": eff_bpm,
        "duration_sec": round(eff_dur, 2),
        "note_count": len(track.notes),
        "beats": beats,
        "downbeats": downbeats,
        "chords": [[t, lbl] for t, lbl in chords_timeline],
    }

