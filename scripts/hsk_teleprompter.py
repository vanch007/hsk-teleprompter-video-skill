#!/usr/bin/env python3
"""Standalone HSK course teleprompter pipeline."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from teleprompter_renderer import MAX_ALLOWED_CONTENT_WIDTH, RenderConfig, render_lesson


SKILL_ROOT = Path(__file__).resolve().parents[1]
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def read_manifest(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Manifest not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise ValueError("Manifest root must be a JSON object")
    return payload


def validate_manifest(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if payload.get("schema_version") != "1.0":
        errors.append("schema_version must be '1.0'")
    course = payload.get("course")
    if not isinstance(course, dict) or not str(course.get("title", "")).strip():
        errors.append("course.title is required")
    defaults = payload.get("defaults", {})
    if not isinstance(defaults, dict):
        errors.append("defaults must be an object")
        defaults = {}
    width = defaults.get("max_content_width", 680)
    if not isinstance(width, (int, float)) or width <= 0 or width > MAX_ALLOWED_CONTENT_WIDTH:
        errors.append(f"defaults.max_content_width must be in 1..{MAX_ALLOWED_CONTENT_WIDTH}")
    speed = defaults.get("scroll_speed_px_s", 57)
    if not isinstance(speed, (int, float)) or speed <= 0:
        errors.append("defaults.scroll_speed_px_s must be positive")
    lessons = payload.get("lessons")
    if not isinstance(lessons, list) or not lessons:
        errors.append("lessons must be a non-empty array")
        return errors
    ids: set[str] = set()
    for lesson_index, lesson in enumerate(lessons):
        where = f"lessons[{lesson_index}]"
        if not isinstance(lesson, dict):
            errors.append(f"{where} must be an object")
            continue
        lesson_id = str(lesson.get("id", "")).strip()
        if not lesson_id:
            errors.append(f"{where}.id is required")
        elif lesson_id in ids:
            errors.append(f"duplicate lesson id: {lesson_id}")
        ids.add(lesson_id)
        if not str(lesson.get("subtitle", "")).strip():
            errors.append(f"{where}.subtitle is required")
        sentences = lesson.get("sentences")
        if not isinstance(sentences, list) or not sentences:
            errors.append(f"{where}.sentences must be a non-empty array")
            continue
        for sentence_index, sentence in enumerate(sentences):
            prefix = f"{where}.sentences[{sentence_index}]"
            if not isinstance(sentence, dict):
                errors.append(f"{prefix} must be an object")
                continue
            for key in ("zh", "vi"):
                if not str(sentence.get(key, "")).strip():
                    errors.append(f"{prefix}.{key} is required")
    return errors


def config_from_manifest(payload: dict[str, Any]) -> RenderConfig:
    values = payload.get("defaults", {})
    return RenderConfig(
        scroll_speed_px_s=float(values.get("scroll_speed_px_s", 57)),
        start_y=int(values.get("start_y", 920)),
        max_content_width=int(values.get("max_content_width", 680)),
        initial_pause_s=float(values.get("initial_pause_s", 2)),
        final_pause_s=float(values.get("final_pause_s", 3)),
        zoom_end=float(values.get("zoom_end", 1.055)),
        crf=int(values.get("crf", 18)),
    )


def selected_lessons(payload: dict[str, Any], requested: list[str] | None) -> list[dict[str, Any]]:
    lessons = payload["lessons"]
    if not requested:
        return lessons
    wanted = set(requested)
    selected = [lesson for lesson in lessons if str(lesson["id"]) in wanted]
    missing = sorted(wanted - {str(item["id"]) for item in selected})
    if missing:
        raise ValueError(f"Unknown lesson id(s): {', '.join(missing)}")
    return selected


def safe_id(value: Any) -> str:
    clean = "".join(char if char.isalnum() or char in "-_" else "_" for char in str(value).strip())
    return clean or "lesson"


def explicit_background(lesson: dict[str, Any], manifest_path: Path) -> Path | None:
    value = lesson.get("background")
    if not value:
        return None
    path = Path(str(value)).expanduser()
    return path if path.is_absolute() else (manifest_path.parent / path).resolve()


def generated_background(output_dir: Path, lesson: dict[str, Any]) -> Path | None:
    folder = output_dir / "backgrounds"
    prefix = f"lesson_{safe_id(lesson['id'])}_background"
    matches = sorted(
        (path for path in folder.glob(f"{prefix}*") if path.suffix.lower() in IMAGE_SUFFIXES),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return matches[0] if matches else None


def background_prompt(payload: dict[str, Any], lesson: dict[str, Any]) -> str:
    course = payload["course"]
    samples = "；".join(str(item["zh"]) for item in lesson["sentences"][:4])
    theme = str(lesson.get("theme") or lesson["subtitle"])
    extra = str(lesson.get("background_prompt") or "")
    return (
        "Create exactly one finished 9:16 vertical background image for a TikTok Chinese learning teleprompter video. "
        f"Course: {course.get('level', '')}. Lesson theme: {theme}. Representative sentences: {samples}. {extra} "
        "Visual style: cute premium 3D miniature diorama or architectural model on a study desk, warm cinematic soft light, "
        "tasteful pastel colors, subtle tilt-shift macro depth of field, clear lesson-specific objects and setting. "
        "Composition: keep the central 680-pixel-equivalent corridor visually quiet and low contrast for large scrolling text; "
        "place interesting details toward the outer thirds; preserve generous top and side safe areas. "
        "No words, no letters, no numbers, no subtitles, no watermark, no logo, no UI, no close-up face. "
        "The background must support readability and must not compete with text."
    )


def run_banana_generate(payload: dict[str, Any], lesson: dict[str, Any], output_dir: Path, args: argparse.Namespace) -> Path:
    target_dir = output_dir / "backgrounds"
    target_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"lesson_{safe_id(lesson['id'])}_background"
    before = {path.resolve() for path in target_dir.iterdir() if path.is_file()}
    command = [
        sys.executable, str(SKILL_ROOT / "scripts" / "banana_pro.py"), "generate",
        background_prompt(payload, lesson), "--auth-source", args.auth_source,
        "--output-dir", str(target_dir), "--prefix", prefix,
    ]
    if args.auth_source == "cockpit":
        command.extend(["--size", "9:16", "--image-size", args.image_size])
        if args.cockpit_account_email:
            command.extend(["--cockpit-account-email", args.cockpit_account_email])
    elif args.cookies_json:
        command.extend(["--cookies-json", str(Path(args.cookies_json).expanduser())])
    subprocess.run(command, check=True)
    candidates = [
        path for path in target_dir.iterdir()
        if path.is_file() and path.resolve() not in before and path.suffix.lower() in IMAGE_SUFFIXES
    ]
    if not candidates:
        candidate = generated_background(output_dir, lesson)
        if candidate:
            return candidate
        raise RuntimeError(f"Image generator returned no background for lesson {lesson['id']}")
    return max(candidates, key=lambda path: path.stat().st_mtime)


def ensure_backgrounds(payload: dict[str, Any], manifest_path: Path, output_dir: Path, lessons: list[dict[str, Any]], args: argparse.Namespace) -> dict[str, str]:
    results: dict[str, str] = {}
    for lesson in lessons:
        explicit = explicit_background(lesson, manifest_path)
        if explicit:
            if not explicit.exists():
                raise FileNotFoundError(f"Background not found for lesson {lesson['id']}: {explicit}")
            results[str(lesson["id"])] = str(explicit)
            continue
        existing = generated_background(output_dir, lesson)
        if existing and not args.regenerate_backgrounds:
            results[str(lesson["id"])] = str(existing)
            continue
        results[str(lesson["id"])] = str(run_banana_generate(payload, lesson, output_dir, args))
    return results


def resolve_backgrounds(payload: dict[str, Any], manifest_path: Path, output_dir: Path, lessons: list[dict[str, Any]]) -> dict[str, str]:
    results: dict[str, str] = {}
    for lesson in lessons:
        path = explicit_background(lesson, manifest_path) or generated_background(output_dir, lesson)
        if not path or not path.exists():
            raise FileNotFoundError(f"No background for lesson {lesson['id']}; run the backgrounds command first")
        results[str(lesson["id"])] = str(path)
    return results


def merged_phrases(payload: dict[str, Any], lesson: dict[str, Any]) -> dict[str, Any]:
    phrases = dict(payload.get("pinyin_phrases") or {})
    phrases.update(lesson.get("pinyin_phrases") or {})
    return phrases


def render_selected(payload: dict[str, Any], output_dir: Path, lessons: list[dict[str, Any]], backgrounds: dict[str, str], preview_only: bool) -> list[dict[str, Any]]:
    config = config_from_manifest(payload)
    course_title = str(payload["course"]["title"])
    results: list[dict[str, Any]] = []
    for lesson in lessons:
        lesson_id = safe_id(lesson["id"])
        result = render_lesson(
            SKILL_ROOT,
            lesson,
            course_title,
            Path(backgrounds[str(lesson["id"])]),
            output_dir / "videos" / f"lesson_{lesson_id}.mp4",
            output_dir / "previews" / f"lesson_{lesson_id}.jpg",
            config,
            merged_phrases(payload, lesson),
            preview_only=preview_only,
        )
        result["lesson_id"] = str(lesson["id"])
        result["background"] = backgrounds[str(lesson["id"])]
        results.append(result)
        print(f"[{lesson['id']}] {result['status']}: {result.get('video') or result.get('preview')}")
    return results


def write_report(output_dir: Path, command: str, manifest: Path, results: list[dict[str, Any]]) -> Path:
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "command": command,
        "manifest": str(manifest),
        "results": results,
    }
    path = output_dir / "run-report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def add_selection(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--lesson", action="append", help="lesson ID; repeat to select several")


def add_image_auth(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--auth-source", choices=("web", "cockpit"), default="cockpit")
    parser.add_argument("--cookies-json")
    parser.add_argument("--cockpit-account-email")
    parser.add_argument("--image-size", choices=("1K", "2K", "4K"), default="2K")
    parser.add_argument("--regenerate-backgrounds", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build TikTok-safe HSK teleprompter course videos")
    subs = parser.add_subparsers(dest="command", required=True)
    init = subs.add_parser("init", help="write an editable example manifest")
    init.add_argument("path", type=Path)
    validate = subs.add_parser("validate", help="validate one course manifest")
    validate.add_argument("manifest", type=Path)
    backgrounds = subs.add_parser("backgrounds", help="generate missing lesson backgrounds")
    add_selection(backgrounds)
    add_image_auth(backgrounds)
    render = subs.add_parser("render", help="render using existing backgrounds")
    add_selection(render)
    render.add_argument("--preview-only", action="store_true")
    run = subs.add_parser("run", help="generate missing backgrounds and render")
    add_selection(run)
    add_image_auth(run)
    run.add_argument("--preview-only", action="store_true")
    image = subs.add_parser("image", help="forward arguments to the bundled Gemini image CLI")
    image.add_argument("arguments", nargs=argparse.REMAINDER)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "init":
        if args.path.exists():
            raise SystemExit(f"Refusing to overwrite existing file: {args.path}")
        args.path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SKILL_ROOT / "assets" / "example-course.json", args.path)
        print(args.path)
        return 0
    if args.command == "image":
        return subprocess.call([sys.executable, str(SKILL_ROOT / "scripts" / "banana_pro.py"), *args.arguments])

    manifest_path = args.manifest.expanduser().resolve()
    payload = read_manifest(manifest_path)
    errors = validate_manifest(payload)
    if errors:
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2))
        return 2
    if args.command == "validate":
        print(json.dumps({"ok": True, "lessons": len(payload["lessons"]), "sentences": sum(len(item["sentences"]) for item in payload["lessons"])}, ensure_ascii=False, indent=2))
        return 0

    output_dir = args.output_dir.expanduser().resolve()
    lessons = selected_lessons(payload, args.lesson)
    if args.command in {"backgrounds", "run"}:
        backgrounds = ensure_backgrounds(payload, manifest_path, output_dir, lessons, args)
    else:
        backgrounds = resolve_backgrounds(payload, manifest_path, output_dir, lessons)
    if args.command == "backgrounds":
        results = [{"lesson_id": key, "background": value, "status": "ready"} for key, value in backgrounds.items()]
    else:
        results = render_selected(payload, output_dir, lessons, backgrounds, args.preview_only)
    report_path = write_report(output_dir, args.command, manifest_path, results)
    print(f"Report: {report_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, FileNotFoundError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
