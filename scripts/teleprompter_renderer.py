#!/usr/bin/env python3
"""Deterministic 9:16 HSK teleprompter renderer."""

from __future__ import annotations

SCRIPT_INTERFACE = "internal-module"
SCRIPT_INTERFACE_REASON = "Imported by hsk_teleprompter.py for deterministic preview and MP4 rendering."

import math
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import jieba
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pypinyin import Style, lazy_pinyin, load_phrases_dict


WIDTH, HEIGHT, FPS = 1080, 1920, 30
DEFAULT_SCROLL_SPEED = 57.0
DEFAULT_START_Y = 920
DEFAULT_CONTENT_WIDTH = 680
MAX_ALLOWED_CONTENT_WIDTH = 720
TOP_FADE_START, TOP_FADE_END = 330, 430
BOTTOM_FADE_START, BOTTOM_FADE_END = 1630, 1750


@dataclass(frozen=True)
class RenderConfig:
    scroll_speed_px_s: float = DEFAULT_SCROLL_SPEED
    start_y: int = DEFAULT_START_Y
    max_content_width: int = DEFAULT_CONTENT_WIDTH
    initial_pause_s: float = 2.0
    final_pause_s: float = 3.0
    zoom_end: float = 1.055
    crf: int = 18


class TextEngine:
    def __init__(self, root: Path, config: RenderConfig, phrase_overrides: dict[str, Any] | None = None):
        font_dir = root / "assets" / "fonts"
        self.config = config
        self.font_zh = ImageFont.truetype(str(font_dir / "ZCOOLKuaiLe-Regular.ttf"), 74)
        self.font_py = ImageFont.truetype(str(font_dir / "Nunito-Bold.ttf"), 46)
        self.font_vi = ImageFont.truetype(str(font_dir / "Nunito-Bold.ttf"), 44)
        self.font_title = ImageFont.truetype(str(font_dir / "Baloo2-Bold.ttf"), 58)
        self.font_sub = ImageFont.truetype(str(font_dir / "Nunito-Bold.ttf"), 30)
        self._measure_draw = ImageDraw.Draw(Image.new("RGB", (16, 16)))
        if phrase_overrides:
            converted: dict[str, list[list[str]]] = {}
            for phrase, syllables in phrase_overrides.items():
                if isinstance(phrase, str) and isinstance(syllables, list):
                    converted[phrase] = [[str(s)] for s in syllables]
            if converted:
                load_phrases_dict(converted)

    def width(self, text: str, font: ImageFont.FreeTypeFont) -> int:
        box = self._measure_draw.textbbox((0, 0), text, font=font, stroke_width=0)
        return box[2] - box[0]

    def height(self, text: str, font: ImageFont.FreeTypeFont) -> int:
        box = self._measure_draw.textbbox((0, 0), text or "Ag", font=font, stroke_width=0)
        return box[3] - box[1]

    def pinyin(self, text: str) -> str:
        normalized = text.translate(str.maketrans({"，": ",", "。": ".", "？": "?", "！": "!", "：": ":", "；": ";", "、": ","}))
        syllables = lazy_pinyin(normalized, style=Style.TONE, errors=lambda chars: list(chars))
        result = " ".join(syllables)
        for mark in "，,。！？?!：:；;、":
            result = result.replace(f" {mark}", mark)
        result = " ".join(result.split())
        return result[:1].upper() + result[1:] if result else result

    def _split_token(self, token: str, font: ImageFont.FreeTypeFont) -> list[str]:
        pieces: list[str] = []
        current = ""
        for char in token:
            test = current + char
            if current and self.width(test, font) > self.config.max_content_width:
                pieces.append(current)
                current = char
            else:
                current = test
        if current:
            pieces.append(current)
        return pieces

    def wrap_tokens(self, tokens: list[str], font: ImageFont.FreeTypeFont, separator: str = "") -> list[str]:
        lines: list[str] = []
        current = ""
        for raw in tokens:
            if not raw:
                continue
            candidates = self._split_token(raw, font) if self.width(raw, font) > self.config.max_content_width else [raw]
            for token in candidates:
                test = f"{current}{separator if current else ''}{token}"
                if current and self.width(test, font) > self.config.max_content_width:
                    lines.append(current)
                    current = token
                else:
                    current = test
        if current:
            lines.append(current)
        return lines or [""]

    def wrap_chinese(self, text: str) -> list[str]:
        clean = " ".join(str(text).replace("\n", " ").split())
        tokens = [token for token in jieba.cut(clean) if token]
        lines = self.wrap_tokens(tokens, self.font_zh)
        punctuation = set("，,。！？?!：:；;、")
        fixed: list[str] = []
        for line in lines:
            if line in punctuation and fixed:
                fixed[-1] += line
            else:
                fixed.append(line)
        return fixed

    def wrap_words(self, text: str, font: ImageFont.FreeTypeFont) -> list[str]:
        return self.wrap_tokens(str(text).replace("\n", " ").split(), font, separator=" ")

    def prepare_sentence(self, item: dict[str, Any]) -> dict[str, list[str]]:
        zh_lines = self.wrap_chinese(item["zh"])
        if item.get("pinyin"):
            py_lines = self.wrap_words(str(item["pinyin"]), self.font_py)
        else:
            py_lines = []
            for line in zh_lines:
                py_lines.extend(self.wrap_words(self.pinyin(line), self.font_py))
        vi_lines = self.wrap_words(str(item["vi"]), self.font_vi)
        return {"pinyin": py_lines, "zh": zh_lines, "vi": vi_lines}


def _stroke_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, ...],
    stroke: tuple[int, ...],
    stroke_width: int,
) -> None:
    x, y = xy
    draw.text((x + 3, y + 4), text, font=font, fill=(0, 0, 0, 220), stroke_width=stroke_width, stroke_fill=(0, 0, 0, 220))
    draw.text((x, y), text, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke)


def _cover_crop(image: Image.Image, width: int, height: int) -> Image.Image:
    ratio = max(width / image.width, height / image.height)
    size = (math.ceil(image.width * ratio), math.ceil(image.height * ratio))
    resized = image.resize(size, Image.Resampling.LANCZOS)
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


def load_background(path: Path) -> Image.Image:
    bg = _cover_crop(Image.open(path).convert("RGB"), WIDTH, HEIGHT).filter(ImageFilter.GaussianBlur(radius=2.0))
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for y in range(HEIGHT):
        center_distance = abs(y - HEIGHT / 2) / (HEIGHT / 2)
        alpha = int(74 + (1.0 - center_distance) * 38)
        draw.line((0, y, WIDTH, y), fill=(10, 14, 20, alpha))
    return Image.alpha_composite(bg.convert("RGBA"), overlay).convert("RGB")


def render_header(engine: TextEngine, title: str, subtitle: str) -> Image.Image:
    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    title_lines = engine.wrap_tokens(title.split(), engine.font_title, separator=" ")
    title_y = 115
    for line in title_lines[:2]:
        x = (WIDTH - engine.width(line, engine.font_title)) // 2
        _stroke_text(draw, (x, title_y), line, engine.font_title, (255, 212, 0), (120, 28, 0), 6)
        title_y += engine.height(line, engine.font_title) + 6

    subtitle_lines = engine.wrap_words(subtitle, engine.font_sub)
    line_h = engine.height("Ag", engine.font_sub) + 5
    pill_y = title_y + 12
    pill_h = line_h * len(subtitle_lines) + 20
    draw.rounded_rectangle((170, pill_y, WIDTH - 170, pill_y + pill_h), radius=20, fill=(15, 20, 28, 218), outline=(255, 200, 50, 230), width=2)
    y = pill_y + 8
    for line in subtitle_lines:
        x = (WIDTH - engine.width(line, engine.font_sub)) // 2
        draw.text((x, y), line, font=engine.font_sub, fill=(255, 255, 255, 255))
        y += line_h
    return layer


def render_text_canvas(engine: TextEngine, sentences: list[dict[str, Any]]) -> tuple[Image.Image, int]:
    prepared = [engine.prepare_sentence(item) for item in sentences]
    gap, line_gap = 100, 10
    rows: list[tuple[dict[str, list[str]], int]] = []
    total_h = 40
    for item in prepared:
        py_h = sum(engine.height(line, engine.font_py) for line in item["pinyin"]) + line_gap * max(0, len(item["pinyin"]) - 1)
        zh_h = sum(engine.height(line, engine.font_zh) for line in item["zh"]) + line_gap * max(0, len(item["zh"]) - 1)
        vi_h = sum(engine.height(line, engine.font_vi) for line in item["vi"]) + line_gap * max(0, len(item["vi"]) - 1)
        block_h = py_h + 10 + zh_h + 12 + vi_h
        rows.append((item, block_h))
        total_h += block_h + gap
    total_h += 300
    canvas = Image.new("RGBA", (WIDTH, total_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    y = 40
    last_top = 40
    for item, block_h in rows:
        last_top = y
        for key, font, fill, stroke_width in (
            ("pinyin", engine.font_py, (255, 222, 89, 255), 5),
            ("zh", engine.font_zh, (255, 255, 255, 255), 6),
            ("vi", engine.font_vi, (237, 245, 255, 255), 5),
        ):
            for line in item[key]:
                x = (WIDTH - engine.width(line, font)) // 2
                _stroke_text(draw, (x, y), line, font, fill, (10, 12, 18, 255), stroke_width)
                y += engine.height(line, font) + line_gap
            y -= line_gap
            y += 10 if key == "pinyin" else 12 if key == "zh" else 0
        y = last_top + block_h + gap
    return canvas, last_top


def _fade_mask(initial_reveal: float = 1.0) -> np.ndarray:
    mask = np.ones((HEIGHT, WIDTH, 1), dtype=np.float32)
    mask[:TOP_FADE_START] = 0
    for y in range(TOP_FADE_START, TOP_FADE_END):
        mask[y] = (y - TOP_FADE_START) / (TOP_FADE_END - TOP_FADE_START)
    for y in range(BOTTOM_FADE_START, BOTTOM_FADE_END):
        mask[y] = 1 - (y - BOTTOM_FADE_START) / (BOTTOM_FADE_END - BOTTOM_FADE_START)
    mask[BOTTOM_FADE_END:] = 0
    if initial_reveal < 1.0:
        reveal_end = int(1250 + 500 * max(0.0, initial_reveal))
        reveal_fade_start = reveal_end - 100
        for y in range(reveal_fade_start, min(reveal_end, HEIGHT)):
            mask[y] *= 1 - (y - reveal_fade_start) / 100
        mask[reveal_end:] = 0
    return mask


def _compose_frame(
    base_bg: np.ndarray,
    header: np.ndarray,
    canvas: Image.Image,
    config: RenderConfig,
    t: float,
    total_duration: float,
    end_scroll: float,
) -> np.ndarray:
    progress = min(1.0, max(0.0, t / max(total_duration, 0.001)))
    scale = 1.0 + (config.zoom_end - 1.0) * progress
    scaled = cv2.resize(base_bg, (int(WIDTH * scale), int(HEIGHT * scale)), interpolation=cv2.INTER_LINEAR)
    x0, y0 = (scaled.shape[1] - WIDTH) // 2, (scaled.shape[0] - HEIGHT) // 2
    bg = scaled[y0:y0 + HEIGHT, x0:x0 + WIDTH].astype(np.float32)

    scroll_t = max(0.0, t - config.initial_pause_s)
    current_scroll = min(end_scroll, scroll_t * config.scroll_speed_px_s)
    text_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    text_layer.paste(canvas, (0, int(config.start_y - current_scroll)))
    text = np.asarray(text_layer).astype(np.float32)
    initial_reveal = min(1.0, max(0.0, (t - config.initial_pause_s) / 1.5))
    alpha = text[:, :, 3:4] / 255.0 * _fade_mask(initial_reveal)
    frame = bg * (1 - alpha) + text[:, :, :3] * alpha

    header_alpha = header[:, :, 3:4] / 255.0
    frame = frame * (1 - header_alpha) + header[:, :, :3] * header_alpha
    return np.clip(frame, 0, 255).astype(np.uint8)


def render_lesson(
    skill_root: Path,
    lesson: dict[str, Any],
    course_title: str,
    background: Path,
    output_video: Path,
    preview_path: Path,
    config: RenderConfig,
    phrase_overrides: dict[str, Any] | None = None,
    preview_only: bool = False,
) -> dict[str, Any]:
    if not shutil.which("ffmpeg") and not preview_only:
        raise RuntimeError("ffmpeg is required on PATH for MP4 rendering")
    engine = TextEngine(skill_root, config, phrase_overrides)
    canvas, last_top = render_text_canvas(engine, lesson["sentences"])
    header_img = render_header(engine, course_title, lesson["subtitle"])
    base = np.asarray(load_background(background))
    header = np.asarray(header_img).astype(np.float32)
    end_scroll = max(0.0, last_top + (config.start_y - 850))
    scroll_duration = end_scroll / config.scroll_speed_px_s
    total_duration = config.initial_pause_s + scroll_duration + config.final_pause_s

    preview_path.parent.mkdir(parents=True, exist_ok=True)
    preview_t = min(total_duration - 0.1, config.initial_pause_s + min(8.0, scroll_duration / 2))
    preview = _compose_frame(base, header, canvas, config, preview_t, total_duration, end_scroll)
    Image.fromarray(preview).save(preview_path, quality=94)
    if preview_only:
        return {"status": "preview", "preview": str(preview_path), "duration_s": round(total_duration, 2)}

    output_video.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hsk_teleprompter_") as temp_dir:
        raw_path = Path(temp_dir) / "raw.mp4"
        writer = cv2.VideoWriter(str(raw_path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (WIDTH, HEIGHT))
        if not writer.isOpened():
            raise RuntimeError("OpenCV could not create the temporary video")
        total_frames = max(1, math.ceil(total_duration * FPS))
        for frame_index in range(total_frames):
            frame = _compose_frame(base, header, canvas, config, frame_index / FPS, total_duration, end_scroll)
            writer.write(cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
        writer.release()
        command = [
            "ffmpeg", "-y", "-loglevel", "error", "-i", str(raw_path),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-c:v", "libx264", "-preset", "fast", "-crf", str(config.crf),
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-shortest", str(output_video),
        ]
        subprocess.run(command, check=True)
    return {
        "status": "rendered",
        "video": str(output_video),
        "preview": str(preview_path),
        "duration_s": round(total_duration, 2),
        "resolution": f"{WIDTH}x{HEIGHT}",
        "fps": FPS,
    }
