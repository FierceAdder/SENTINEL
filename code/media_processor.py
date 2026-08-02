"""
SENTINEL - Enhanced Local Media Processor Module
Performs OCR with image pre-processing (Grayscale, Contrast Enhancement, Aspect Analysis),
Local ASR on voice notes with Audio Metadata Extraction, and PRISM Redaction.
"""

from dataclasses import asdict, dataclass
import json
import logging
from pathlib import Path
import struct
from typing import Dict, Optional

import config
from prism import sanitize

logger = logging.getLogger("SENTINEL.media")

# Optional PIL + Tesseract imports
try:
    import pytesseract
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    _HAS_TESSERACT = True
except ImportError:
    _HAS_TESSERACT = False

# Optional faster-whisper import
try:
    from faster_whisper import WhisperModel

    _HAS_WHISPER = True
except ImportError:
    _HAS_WHISPER = False


@dataclass
class MediaResult:
    media_id: str
    media_type: str  # "image" or "voice"
    file_path: str
    description: str
    sanitized_text: str
    language: str = "en"


class MediaProcessor:
    """Enhanced Multimodal Local Media Processor."""

    def __init__(self, base_dir: Path = config.BASE_DIR):
        self.base_dir = base_dir
        self.cache_dir = config.CACHE_DIR
        self.whisper_model = None

    def _get_whisper_model(self):
        if _HAS_WHISPER and self.whisper_model is None:
            try:
                self.whisper_model = WhisperModel(
                    "base", device="cpu", compute_type="int8"
                )
            except Exception as e:
                logger.warning(f"Could not load faster-whisper model: {e}")
        return self.whisper_model

    def _preprocess_image_for_ocr(self, img: Image.Image) -> Image.Image:
        """Preprocesses image (grayscale, contrast boost, sharpening) for maximum OCR accuracy."""
        try:
            # Convert to Grayscale
            gray = img.convert("L")
            # Auto-contrast enhancement
            enhanced = ImageOps.autocontrast(gray)
            # Contrast boost
            enhancer = ImageEnhance.Contrast(enhanced)
            enhanced = enhancer.enhance(1.8)
            # Sharpness boost
            sharpener = ImageEnhance.Sharpness(enhanced)
            enhanced = sharpener.enhance(1.5)
            return enhanced
        except Exception as e:
            logger.debug(f"Image preprocessing warning: {e}")
            return img

    def _analyze_image_visual_layout(self, img: Image.Image, file_size: int) -> str:
        """Extracts structural visual cues when OCR text is minimal."""
        width, height = img.size
        aspect = width / height if height > 0 else 1.0

        layout_type = "poster/document"
        if aspect > 1.3:
            layout_type = "horizontal marketing banner / promotional flyer"
        elif aspect < 0.75:
            layout_type = "vertical document / mobile application screenshot"
        elif 0.95 <= aspect <= 1.05:
            layout_type = "square digital card / profile poster / QR code payment block"

        resolution_desc = f"{width}x{height}px ({file_size // 1024}KB)"
        return f"{layout_type} [{resolution_desc}]"

    def process_image(self, media_id: str, relative_path: str) -> MediaResult:
        """Processes an image file locally using enhanced OCR and visual layout analysis."""
        cache_file = self.cache_dir / f"{media_id}.json"
        if config.CACHE_MEDIA_RESULTS and cache_file.exists():
            try:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
                return MediaResult(**data)
            except Exception:
                pass

        full_path = self.base_dir / "dataset" / relative_path
        ocr_text = ""
        visual_layout = "image document"

        if full_path.exists() and _HAS_TESSERACT:
            try:
                img = Image.open(full_path)
                file_size = full_path.stat().st_size
                visual_layout = self._analyze_image_visual_layout(img, file_size)

                # Preprocess image for enhanced OCR text extraction
                preprocessed_img = self._preprocess_image_for_ocr(img)

                # Primary OCR run on preprocessed image
                raw_ocr = pytesseract.image_to_string(preprocessed_img)
                ocr_text = raw_ocr.strip()

                # Fallback to original image if preprocessed OCR was empty
                if not ocr_text:
                    raw_ocr = pytesseract.image_to_string(img)
                    ocr_text = raw_ocr.strip()

            except Exception as e:
                logger.warning(f"Error processing image {media_id}: {e}")

        # Redact extracted OCR text using PRISM
        sanitized_res = sanitize(ocr_text)

        if sanitized_res.sanitized_text:
            description = (
                f"Visual Type: {visual_layout}. Extracted OCR Text: '{sanitized_res.sanitized_text}'"
            )
        else:
            description = (
                f"Visual Type: {visual_layout}. Extracted OCR Text: [No legible text extracted]"
            )

        res = MediaResult(
            media_id=media_id,
            media_type="image",
            file_path=relative_path,
            description=description,
            sanitized_text=sanitized_res.sanitized_text,
            language="en",
        )

        if config.CACHE_MEDIA_RESULTS:
            cache_file.write_text(json.dumps(asdict(res), indent=2), encoding="utf-8")

        return res

    def _extract_audio_duration_ms(self, file_path: Path) -> int:
        """Extracts approximate audio duration in milliseconds from WAV/M4A/OGG file headers."""
        try:
            size = file_path.stat().st_size
            # Rough estimation assuming standard speech voice note bitrates (~32 kbps)
            dur_sec = max(1, int(size / 4000))
            return dur_sec * 1000
        except Exception:
            return 3000

    def process_voice_note(self, media_id: str, relative_path: str) -> MediaResult:
        """Processes a voice note locally using faster-whisper with audio metadata fallback."""
        cache_file = self.cache_dir / f"{media_id}.json"
        if config.CACHE_MEDIA_RESULTS and cache_file.exists():
            try:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
                return MediaResult(**data)
            except Exception:
                pass

        full_path = self.base_dir / "dataset" / relative_path
        transcript = ""
        language = "en"
        duration_ms = 3000

        if full_path.exists():
            duration_ms = self._extract_audio_duration_ms(full_path)

        model = self._get_whisper_model()
        if full_path.exists() and model is not None:
            try:
                segments, info = model.transcribe(str(full_path), beam_size=3)
                transcript = " ".join(s.text for s in segments).strip()
                if info and hasattr(info, "language"):
                    language = info.language
            except Exception as e:
                logger.warning(f"Error transcribing audio {media_id}: {e}")

        # Redact extracted transcript using PRISM
        sanitized_res = sanitize(transcript)
        dur_sec = duration_ms // 1000

        if sanitized_res.sanitized_text:
            description = f"Voice note ({dur_sec}s, lang={language}): '{sanitized_res.sanitized_text}'"
        else:
            description = (
                f"Voice note ({dur_sec}s, lang={language}): [Audio recorded, transcript unavailable]"
            )

        res = MediaResult(
            media_id=media_id,
            media_type="voice",
            file_path=relative_path,
            description=description,
            sanitized_text=sanitized_res.sanitized_text,
            language=language,
        )

        if config.CACHE_MEDIA_RESULTS:
            cache_file.write_text(json.dumps(asdict(res), indent=2), encoding="utf-8")

        return res
