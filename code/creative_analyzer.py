"""Evidence-based image and video creative analysis engine.

Uses Pillow and OpenCV when installed to measure real visual properties:
- Image metadata (dimensions, format, mode, aspect ratio)
- Mean brightness, Rec. 709 relative luminance, and contrast std
- Video metadata (fps, frames, duration, resolution), opening-scene brightness,
  and grayscale frame-difference scene transition detection
- Video segment retention/drop-off summaries from SQLite metrics
- Optional hand-tagged scene catalog matching

Never invents media details when files or analysis libraries are unavailable.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from .exceptions import CreativeAnalysisError
from .logging_config import get_logger
from .models import AdRecord, CreativeAnalysisResult, VideoSegmentMetric

logger = get_logger(__name__)

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff"})
VIDEO_EXTENSIONS = frozenset({".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"})


def load_scene_catalog(catalog_path: Path | None) -> dict[str, list[dict[str, Any]]]:
    """Load an optional hand-tagged JSON scene catalog keyed by ``ad_id``."""
    if catalog_path is None or not catalog_path.is_file():
        return {}
    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CreativeAnalysisError(
            f"Failed to load scene catalog: {exc}",
            context={"path": str(catalog_path)},
        ) from exc
    if not isinstance(raw, dict):
        raise CreativeAnalysisError(
            "Scene catalog JSON must be an object mapping ad_id -> list of scenes.",
            context={"path": str(catalog_path)},
        )
    return {
        str(k): [s for s in v if isinstance(s, dict)]
        for k, v in raw.items()
        if isinstance(v, list)
    }


def _resolve_media_path(raw_path: str | None, media_dir: Path | None) -> Path | None:
    if not raw_path or not raw_path.strip():
        return None
    candidate = Path(raw_path.strip())
    if candidate.is_file():
        return candidate
    if media_dir is not None:
        joined = media_dir / raw_path.strip()
        if joined.is_file():
            return joined
    return None


def analyze_image_asset(path: Path) -> dict[str, Any]:
    """Extract metadata, brightness, luminance, and contrast from an image file."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError as exc:
        return {
            "analyzed": False,
            "note": f"Image analysis dependency unavailable: {exc.name}.",
        }

    try:
        with Image.open(path) as img:
            width, height = img.size
            meta = {
                "format": img.format,
                "mode": img.mode,
                "width": width,
                "height": height,
                "aspect_ratio": round(width / height, 4) if height else None,
                "file_size_bytes": path.stat().st_size,
            }
            rgb = img.convert("RGB")
            arr = np.asarray(rgb, dtype=np.float32)
            brightness = float(arr.mean())
            # Rec. 709 relative luminance on 0..255 scale.
            luminance = float((0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]).mean())
            contrast = float(arr.std())
            return {
                "analyzed": True,
                "metadata": meta,
                "brightness_mean": round(brightness, 2),
                "luminance_mean": round(luminance, 2),
                "contrast_std": round(contrast, 2),
            }
    except Exception as exc:
        return {
            "analyzed": False,
            "note": f"Failed to analyze image '{path.name}': {exc}",
        }


def analyze_video_asset(
    path: Path,
    *,
    sample_every_n_frames: int = 5,
    scene_diff_threshold: float = 28.0,
) -> dict[str, Any]:
    """Extract video metadata, opening brightness, and scene transition timestamps."""
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        return {
            "analyzed": False,
            "note": f"Video analysis dependency unavailable: {exc.name}.",
        }

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return {
            "analyzed": False,
            "note": f"OpenCV could not open video file '{path.name}'.",
        }

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        duration_sec = round(frame_count / fps, 3) if fps > 0 and frame_count > 0 else None

        meta = {
            "width": width,
            "height": height,
            "fps": round(fps, 3) if fps > 0 else None,
            "frame_count": frame_count,
            "duration_sec": duration_sec,
            "file_size_bytes": path.stat().st_size,
        }

        brightness_samples: list[float] = []
        luminance_samples: list[float] = []
        contrast_samples: list[float] = []
        transitions_sec: list[float] = []
        opening_brightness: float | None = None
        prev_gray: Any = None
        frame_idx = 0

        step = max(1, sample_every_n_frames)
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if frame_idx % step == 0:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                b_val = float(gray.mean())
                c_val = float(gray.std())
                # BGR order in OpenCV -> Rec. 709 luminance.
                lum = float(
                    (
                        0.0722 * frame[:, :, 0]
                        + 0.7152 * frame[:, :, 1]
                        + 0.2126 * frame[:, :, 2]
                    ).mean()
                )
                brightness_samples.append(b_val)
                luminance_samples.append(lum)
                contrast_samples.append(c_val)
                if opening_brightness is None:
                    opening_brightness = b_val
                if prev_gray is not None:
                    diff = float(np.mean(cv2.absdiff(gray, prev_gray)))
                    if diff >= scene_diff_threshold and fps > 0:
                        transitions_sec.append(round(frame_idx / fps, 2))
                prev_gray = gray
            frame_idx += 1

        if not brightness_samples:
            return {
                "analyzed": False,
                "metadata": meta,
                "note": f"Video '{path.name}' contained zero readable frames.",
            }

        return {
            "analyzed": True,
            "metadata": meta,
            "brightness_mean": round(sum(brightness_samples) / len(brightness_samples), 2),
            "luminance_mean": round(sum(luminance_samples) / len(luminance_samples), 2),
            "contrast_std": round(sum(contrast_samples) / len(contrast_samples), 2),
            "opening_scene_brightness": (
                round(opening_brightness, 2) if opening_brightness is not None else None
            ),
            "scene_transitions_sec": transitions_sec,
            "scene_count": len(transitions_sec) + 1,
        }
    except Exception as exc:
        return {
            "analyzed": False,
            "note": f"Failed to analyze video '{path.name}': {exc}",
        }
    finally:
        cap.release()


def summarize_video_segments(segments: list[VideoSegmentMetric]) -> dict[str, Any]:
    """Summarize structured retention and drop-off metrics for a video ad."""
    if not segments:
        return {}
    retention_vals = [s.retention_rate for s in segments if s.retention_rate is not None]
    drop_vals = [s.drop_off_rate for s in segments if s.drop_off_rate is not None]
    worst_drop = max(
        (s for s in segments if s.drop_off_rate is not None),
        key=lambda s: s.drop_off_rate or 0.0,
        default=None,
    )
    summary: dict[str, Any] = {
        "segment_count": len(segments),
        "avg_retention_rate": (
            round(sum(retention_vals) / len(retention_vals), 4) if retention_vals else None
        ),
        "avg_drop_off_rate": (
            round(sum(drop_vals) / len(drop_vals), 4) if drop_vals else None
        ),
    }
    if worst_drop is not None:
        summary["highest_drop_off_segment"] = {
            "segment_id": worst_drop.segment_id,
            "start_sec": worst_drop.start_sec,
            "end_sec": worst_drop.end_sec,
            "drop_off_rate": worst_drop.drop_off_rate,
            "scene_label": worst_drop.scene_label,
        }
    return summary


def _build_recommendations(result: CreativeAnalysisResult) -> list[str]:
    """Generate evidence-grounded recommendations solely from measured attributes."""
    recs: list[str] = []
    if result.analyzed and result.brightness_mean is not None:
        if result.brightness_mean < 60.0:
            recs.append(
                f"Low measured brightness ({result.brightness_mean:.1f}/255); test a brighter creative variant."
            )
        elif result.brightness_mean > 220.0:
            recs.append(
                f"Very high measured brightness ({result.brightness_mean:.1f}/255); verify subject contrast."
            )
    if result.analyzed and result.contrast_std is not None and result.contrast_std < 25.0:
        recs.append(
            f"Low measured visual contrast (std={result.contrast_std:.1f}); test stronger foreground-background separation."
        )
    if result.media_type == "video" and result.analyzed:
        if result.opening_scene_brightness is not None and result.opening_scene_brightness < 55.0:
            recs.append(
                f"Dark opening scene ({result.opening_scene_brightness:.1f}/255); consider testing a brighter hook frame."
            )
        if result.scene_count == 1 and (result.metadata.get("duration_sec") or 0) >= 8:
            recs.append(
                "Single static scene detected across video >=8s; consider testing an earlier scene cut."
            )
    worst = result.video_segment_summary.get("highest_drop_off_segment")
    if isinstance(worst, dict) and worst.get("drop_off_rate") is not None:
        drop_pct = float(worst["drop_off_rate"]) * 100.0
        if drop_pct >= 30.0:
            label = worst.get("scene_label") or worst.get("segment_id") or "segment"
            recs.append(
                f"High measured drop-off ({drop_pct:.1f}%) at '{label}' "
                f"({worst.get('start_sec')}s-{worst.get('end_sec')}s); prioritize creative revision there."
            )
    if not result.analyzed and not recs:
        recs.append(
            "No local media file analyzed; supply verified creative assets before making visual changes."
        )
    return recs


def analyze_ad_creative(
    ad: AdRecord,
    *,
    media_dir: Path | None = None,
    video_segments: list[VideoSegmentMetric] | None = None,
    scene_catalog: dict[str, list[dict[str, Any]]] | None = None,
    vision_analyzer: Callable[[Path, AdRecord], list[str]] | None = None,
) -> CreativeAnalysisResult:
    """Analyze creative media and segment metrics for a single advertisement."""
    notes: list[str] = []
    evidence_refs: list[str] = []
    if ad.evidence_ref:
        evidence_refs.append(ad.evidence_ref)

    segs = video_segments or []
    for s in segs:
        if s.evidence_ref:
            evidence_refs.append(s.evidence_ref)
    seg_summary = summarize_video_segments(segs)
    catalog_matches = (scene_catalog or {}).get(ad.ad_id, [])

    resolved_path = _resolve_media_path(ad.media_path, media_dir)
    media_type = "missing"
    analysis: dict[str, Any] = {"analyzed": False}

    if resolved_path is None:
        if ad.media_path:
            notes.append(f"Media file not found at '{ad.media_path}'.")
        else:
            notes.append("No media_path provided for this advertisement.")
    else:
        ext = resolved_path.suffix.lower()
        if ext in IMAGE_EXTENSIONS:
            media_type = "image"
            analysis = analyze_image_asset(resolved_path)
        elif ext in VIDEO_EXTENSIONS:
            media_type = "video"
            analysis = analyze_video_asset(resolved_path)
        else:
            media_type = "unsupported"
            notes.append(f"Unsupported media extension '{ext}' for '{resolved_path.name}'.")

    if "note" in analysis:
        notes.append(str(analysis["note"]))

    result = CreativeAnalysisResult(
        ad_id=ad.ad_id,
        media_path=str(resolved_path) if resolved_path else ad.media_path,
        media_type=media_type,
        analyzed=bool(analysis.get("analyzed", False)),
        metadata=analysis.get("metadata", {}),
        brightness_mean=analysis.get("brightness_mean"),
        luminance_mean=analysis.get("luminance_mean"),
        contrast_std=analysis.get("contrast_std"),
        scene_count=analysis.get("scene_count"),
        scene_transitions_sec=analysis.get("scene_transitions_sec", []),
        opening_scene_brightness=analysis.get("opening_scene_brightness"),
        language=ad.language,
        script_present=bool(ad.script_text and ad.script_text.strip()),
        scene_catalog_matches=catalog_matches,
        video_segment_summary=seg_summary,
        evidence_refs=sorted(set(evidence_refs)),
        notes=notes,
    )

    recs = _build_recommendations(result)
    if vision_analyzer is not None and resolved_path is not None and result.analyzed:
        try:
            vision_recs = vision_analyzer(resolved_path, ad)
            recs.extend(r for r in vision_recs if r and r.strip())
        except Exception as exc:
            logger.warning("Optional vision analyzer failed for ad %s: %s", ad.ad_id, exc)
            result.notes.append(f"Optional vision analysis skipped: {exc}")

    return result.model_copy(update={"recommendations": recs})
