import os
import sys
import json
import math
import tempfile
import subprocess
import numpy as np
import cv2
from PIL import Image

try:
    import pytesseract
    HAS_PYTESSERACT = True
except ImportError:
    HAS_PYTESSERACT = False


def _detect_tesseract_binary():
    if not HAS_PYTESSERACT:
        return False
    try:
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def get_ocr_capabilities():
    """
    Reports runtime OCR availability across Linux/Render (Tesseract) and Windows (Windows.Media.Ocr).
    """
    has_tess = _detect_tesseract_binary()
    has_win = (sys.platform == "win32")
    if has_tess:
        return {"available": True, "engine": "TESSERACT_OCR", "status": "OCR_READY_TESSERACT"}
    if has_win:
        return {"available": True, "engine": "WINDOWS_MEDIA_OCR", "status": "OCR_READY_WINDOWS"}
    return {"available": False, "engine": "NONE", "status": "OCR_UNAVAILABLE"}


def run_windows_ocr(image_path):
    """
    Runs Windows built-in Windows.Media.Ocr via PowerShell WinRT without external dependencies.
    Returns a list of word dicts: {text, bbox: (x0, y0, x1, y1), confidence}.
    """
    if sys.platform != "win32":
        return None, "NOT_WINDOWS"

    ps_script = r"""
param([string]$ImgPath)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]

function Await($WinRtTask, $ResultType) {
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0].MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImgPath)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $lang = [Windows.Globalization.Language]::new("en-US")
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$stream.Dispose()

$words = @()
foreach ($line in $result.Lines) {
    $lineWords = @()
    foreach ($w in $line.Words) {
        $r = $w.BoundingRect
        $lineWords += @{
            text = $w.Text
            x0 = [math]::Round($r.X, 2)
            y0 = [math]::Round($r.Y, 2)
            x1 = [math]::Round($r.X + $r.Width, 2)
            y1 = [math]::Round($r.Y + $r.Height, 2)
        }
    }
    $words += @{
        lineText = $line.Text
        words = $lineWords
    }
}
$words | ConvertTo-Json -Depth 5 -Compress
"""
    tmp_ps = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".ps1", delete=False, encoding="utf-8") as f:
            f.write(ps_script)
            tmp_ps = f.name

        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", tmp_ps, os.path.abspath(image_path)],
            capture_output=True,
            text=True,
            timeout=25
        )
        if proc.returncode != 0:
            return None, f"WIN_OCR_ERROR: {proc.stderr.strip()}"

        raw = proc.stdout.strip()
        if not raw:
            return [], "WINDOWS_MEDIA_OCR"

        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            parsed = [parsed]

        spans = []
        for line_obj in parsed:
            words = line_obj.get("words") or []
            if isinstance(words, dict):
                words = [words]
            # Emit both full line span (for multi-word labels like "OPEN SPACE", "30 FT ROAD")
            # and individual word spans when a line has multiple separated tokens
            if words:
                lx0 = min(float(w["x0"]) for w in words)
                ly0 = min(float(w["y0"]) for w in words)
                lx1 = max(float(w["x1"]) for w in words)
                ly1 = max(float(w["y1"]) for w in words)
                line_txt = str(line_obj.get("lineText", "")).strip()
                if line_txt:
                    spans.append({
                        "text": line_txt,
                        "bbox": (lx0, ly0, lx1, ly1),
                        "confidence": 0.85,
                        "source": "WINDOWS_MEDIA_OCR"
                    })
                if len(words) > 1:
                    for w in words:
                        wt = str(w.get("text", "")).strip()
                        if wt:
                            spans.append({
                                "text": wt,
                                "bbox": (float(w["x0"]), float(w["y0"]), float(w["x1"]), float(w["y1"])),
                                "confidence": 0.85,
                                "source": "WINDOWS_MEDIA_OCR"
                            })
        return spans, "WINDOWS_MEDIA_OCR"
    except Exception as e:
        return None, f"WIN_OCR_EXCEPTION: {str(e)}"
    finally:
        if tmp_ps and os.path.exists(tmp_ps):
            try:
                os.unlink(tmp_ps)
            except Exception:
                pass


def run_ocr_on_image(img_bgr, scale_to_doc=1.0, y_offset=0.0, page_idx=0):
    """
    Extracts text spans from a BGR numpy image using available OCR engine
    (Tesseract if installed, else Windows.Media.Ocr on Windows).
    Coordinates are scaled by scale_to_doc and shifted by y_offset.
    """
    if img_bgr is None or img_bgr.size == 0:
        return [], "EMPTY_IMAGE"

    h, w = img_bgr.shape[:2]
    # Upscale small images for better OCR accuracy
    upscale = 1.0
    if max(w, h) < 1200:
        upscale = 2.0
        ocr_img = cv2.resize(img_bgr, (int(w * upscale), int(h * upscale)), interpolation=cv2.INTER_CUBIC)
    else:
        ocr_img = img_bgr

    raw_spans = []
    caps = get_ocr_capabilities()
    if not caps["available"]:
        return [], "OCR_UNAVAILABLE"

    engine_used = "NO_TEXT_DETECTED"
    had_error = False

    if _detect_tesseract_binary():
        try:
            rgb = cv2.cvtColor(ocr_img, cv2.COLOR_BGR2RGB)
            data = pytesseract.image_to_data(rgb, output_type=pytesseract.Output.DICT)
            n = len(data.get("text", []))
            low_conf_count = 0
            for i in range(n):
                txt = str(data["text"][i]).strip()
                conf_raw = float(data["conf"][i]) if str(data["conf"][i]).lstrip("-").isdigit() else -1.0
                if txt and conf_raw >= 25.0:
                    conf_norm = round(min(1.0, max(0.0, conf_raw / 100.0)), 3)
                    if conf_norm < 0.65:
                        low_conf_count += 1
                    x0 = float(data["left"][i]) / upscale
                    y0 = float(data["top"][i]) / upscale
                    x1 = x0 + float(data["width"][i]) / upscale
                    y1 = y0 + float(data["height"][i]) / upscale
                    raw_spans.append({
                        "text": txt,
                        "bbox": (x0, y0, x1, y1),
                        "confidence": conf_norm,
                        "source": "TESSERACT_OCR"
                    })
            if not raw_spans:
                engine_used = "NO_TEXT_DETECTED"
            elif low_conf_count > 0:
                engine_used = "TESSERACT_OCR:OCR_PARTIAL"
            else:
                engine_used = "TESSERACT_OCR:OCR_SUCCESS"
        except Exception:
            raw_spans = []
            had_error = True
            engine_used = "OCR_PARTIAL"

    if not raw_spans and sys.platform == "win32" and not had_error and not _detect_tesseract_binary():
        tmp_img = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                tmp_img = f.name
            cv2.imwrite(tmp_img, ocr_img)
            win_spans, win_status = run_windows_ocr(tmp_img)
            if win_spans is not None:
                for ws in win_spans:
                    bx0, by0, bx1, by1 = ws["bbox"]
                    raw_spans.append({
                        "text": ws["text"],
                        "bbox": (bx0 / upscale, by0 / upscale, bx1 / upscale, by1 / upscale),
                        "confidence": ws["confidence"],
                        "source": "WINDOWS_MEDIA_OCR"
                    })
                engine_used = "WINDOWS_MEDIA_OCR:OCR_SUCCESS" if raw_spans else "NO_TEXT_DETECTED"
            else:
                engine_used = "OCR_PARTIAL"
        finally:
            if tmp_img and os.path.exists(tmp_img):
                try:
                    os.unlink(tmp_img)
                except Exception:
                    pass

    formatted = []
    for sp in raw_spans:
        x0, y0, x1, y1 = sp["bbox"]
        sx0 = x0 * scale_to_doc
        sy0 = y0 * scale_to_doc + y_offset
        sx1 = x1 * scale_to_doc
        sy1 = y1 * scale_to_doc + y_offset
        est_size = max(6.0, abs(sy1 - sy0) * 0.85)
        formatted.append({
            "text": sp["text"],
            "bbox": (sx0, sy0, sx1, sy1),
            "x0": sx0,
            "y0": sy0,
            "x1": sx1,
            "y1": sy1,
            "cx": (sx0 + sx1) / 2.0,
            "cy": (sy0 + sy1) / 2.0,
            "size": est_size,
            "font": sp["source"],
            "page_idx": page_idx,
            "ocrConfidence": sp["confidence"],
            "extractionMethod": "RASTER_OCR"
        })

    return formatted, engine_used


def extract_raster_geometry(img_bgr, scale_to_doc=1.0, y_offset=0.0, page_idx=0):
    """
    Extracts closed polygon contours, line segments, and color-coded region hints
    from a raster image (scanned PDF page or PNG/JPG drawing).
    Returns dict with:
      - segments: list of ((x1, y1), (x2, y2)) in document coordinates
      - polygons: list of {coords, areaPx, colorHint, confidence}
      - lines: list of {start, end, lengthPx, isDashedHint}
      - colorRegions: list of {coords, regionClass, colorHint}
    """
    if img_bgr is None or img_bgr.size == 0:
        return {"segments": [], "polygons": [], "lines": [], "colorRegions": []}

    h, w = img_bgr.shape[:2]
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    # Adaptive threshold for crisp dark lines on light background
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    thresh = cv2.adaptiveThreshold(
        blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 15, 6
    )

    # Clean tiny noise specks
    kernel_small = np.ones((2, 2), np.uint8)
    cleaned = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, kernel_small)
    # Close tiny 1-2px gaps in scanned lines
    kernel_close = np.ones((3, 3), np.uint8)
    closed_bin = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, kernel_close)

    # 1. Contour extraction for closed regions (plots, buildings, open spaces, symbols)
    contours, hierarchy = cv2.findContours(closed_bin, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    segments = []
    polygons = []
    page_area_px = float(w * h)

    for idx, cnt in enumerate(contours):
        area_px = cv2.contourArea(cnt)
        if area_px < 150.0 or area_px > page_area_px * 0.90:
            continue

        peri = cv2.arcLength(cnt, True)
        if peri <= 0:
            continue
        approx = cv2.approxPolyDP(cnt, 0.012 * peri, True)
        if len(approx) < 3:
            continue

        pts_doc = [
            (float(pt[0][0]) * scale_to_doc, float(pt[0][1]) * scale_to_doc + y_offset)
            for pt in approx
        ]
        if pts_doc[0] != pts_doc[-1]:
            pts_doc.append(pts_doc[0])

        # Sample interior color to hint semantic class (green -> open space, blue -> water, etc.)
        mask = np.zeros((h, w), dtype=np.uint8)
        cv2.drawContours(mask, [cnt], -1, 255, -1)
        mean_bgr = cv2.mean(img_bgr, mask=mask)[:3]
        b_val, g_val, r_val = mean_bgr
        color_hint = "NEUTRAL"
        if g_val > r_val + 18 and g_val > b_val + 12 and g_val > 80:
            color_hint = "GREEN"
        elif b_val > r_val + 18 and b_val > g_val + 8 and b_val > 80:
            color_hint = "BLUE"
        elif r_val > g_val + 25 and r_val > b_val + 25 and r_val > 100:
            color_hint = "RED_ORANGE"

        polygons.append({
            "coords": pts_doc,
            "areaPx": float(area_px),
            "colorHint": color_hint,
            "confidence": 0.78 if len(approx) <= 12 else 0.70,
            "page_idx": page_idx
        })

        for i in range(len(pts_doc) - 1):
            pa, pb = pts_doc[i], pts_doc[i + 1]
            if math.hypot(pb[0] - pa[0], pb[1] - pa[1]) >= 1.0:
                segments.append((pa, pb))

    # 2. Hough Line detection for roads, boundaries, utility corridors
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)
    hough_lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=np.pi / 180.0,
        threshold=60,
        minLineLength=max(25, int(min(w, h) * 0.04)),
        maxLineGap=12
    )
    lines = []
    if hough_lines is not None:
        for l in hough_lines:
            vals = np.asarray(l).reshape(-1)
            if len(vals) < 4:
                continue
            x1, y1, x2, y2 = vals[0], vals[1], vals[2], vals[3]
            p1 = (float(x1) * scale_to_doc, float(y1) * scale_to_doc + y_offset)
            p2 = (float(x2) * scale_to_doc, float(y2) * scale_to_doc + y_offset)
            length_px = math.hypot(x2 - x1, y2 - y1)
            if length_px >= 20.0:
                lines.append({
                    "start": p1,
                    "end": p2,
                    "lengthPx": round(length_px, 2),
                    "page_idx": page_idx
                })
                segments.append((p1, p2))

    # 3. Color-based segmentation for filled green/blue/yellow zones even if border is faint
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    color_specs = [
        ("GREEN", np.array([35, 35, 40]), np.array([90, 255, 255]), "OPEN_SPACE"),
        ("BLUE", np.array([90, 40, 40]), np.array([135, 255, 255]), "WATER_BODY"),
    ]
    color_regions = []
    for c_name, low, high, r_class in color_specs:
        c_mask = cv2.inRange(hsv, low, high)
        c_mask = cv2.morphologyEx(c_mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        c_cnts, _ = cv2.findContours(c_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in c_cnts:
            area_px = cv2.contourArea(cnt)
            if area_px < 400.0 or area_px > page_area_px * 0.85:
                continue
            peri = cv2.arcLength(cnt, True)
            approx = cv2.approxPolyDP(cnt, 0.015 * peri, True)
            if len(approx) < 3:
                continue
            pts_doc = [
                (float(pt[0][0]) * scale_to_doc, float(pt[0][1]) * scale_to_doc + y_offset)
                for pt in approx
            ]
            if pts_doc[0] != pts_doc[-1]:
                pts_doc.append(pts_doc[0])
            color_regions.append({
                "coords": pts_doc,
                "regionClass": r_class,
                "colorHint": c_name,
                "areaPx": float(area_px),
                "confidence": 0.75,
                "page_idx": page_idx
            })

    return {
        "segments": segments,
        "polygons": polygons,
        "lines": lines,
        "colorRegions": color_regions
    }
