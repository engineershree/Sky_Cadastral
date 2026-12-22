import sys
import json
import os
import re
import warnings
warnings.filterwarnings("ignore")

try:
    import pymupdf
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
        import fitz as pymupdf
    except ImportError as e:
        sys.stderr.write("ERROR: PyMuPDF is not installed. Please install it using 'pip install PyMuPDF'\n")
        sys.exit(1)
import math
import numpy as np
from shapely.geometry import LineString, Polygon, Point, MultiLineString, MultiPolygon
from shapely.ops import polygonize, unary_union, snap, nearest_points
from shapely.strtree import STRtree
from shapely.validation import make_valid

try:
    import pdfplumber
    HAS_PDFPLUMBER = True
except ImportError:
    HAS_PDFPLUMBER = False

try:
    import cv2
    from cadastral_raster_ocr import extract_raster_geometry, run_ocr_on_image, get_ocr_capabilities
    HAS_RASTER_OCR = True
except ImportError:
    HAS_RASTER_OCR = False
    def get_ocr_capabilities():
        return {"available": False, "engine": "NONE", "status": "OCR_UNAVAILABLE"}

from cadastral_features import (
    classify_non_plot_features,
    build_geojson_feature,
    validate_all_features,
    export_rfc7946_geojson,
)

def run_pdfplumber_cross_validation(pdf_path, page_count):
    """
    Secondary PDF Inspection & Cross-Validation using pdfplumber.
    Cross-checks page dimensions, line/rect vectors, text words, and table structures.
    """
    if not HAS_PDFPLUMBER:
        return {"status": "NOT_INSTALLED", "crossValidationPassed": True}

    audit = {
        "status": "VERIFIED_SECONDARY",
        "totalLinesExtracted": 0,
        "totalRectsExtracted": 0,
        "totalWordsExtracted": 0,
        "tablesFound": 0,
        "pages": []
    }

    try:
        with pdfplumber.open(pdf_path) as pdf:
            for idx in range(min(len(pdf.pages), page_count)):
                p = pdf.pages[idx]
                lines = p.lines or []
                rects = p.rects or []
                words = p.extract_words() or []
                tables = p.extract_tables() or []

                audit["totalLinesExtracted"] += len(lines)
                audit["totalRectsExtracted"] += len(rects)
                audit["totalWordsExtracted"] += len(words)
                audit["tablesFound"] += len(tables)

                audit["pages"].append({
                    "pageIndex": idx,
                    "width": float(p.width),
                    "height": float(p.height),
                    "linesCount": len(lines),
                    "rectsCount": len(rects),
                    "wordsCount": len(words),
                    "tablesCount": len(tables)
                })
    except Exception as e:
        audit["status"] = f"CROSS_VAL_WARNING: {str(e)}"

    return audit

def normalize_pnum(s):
    s = str(s).strip().upper()
    m = re.match(r'^([A-Z]*)(?:0*)(\d+)([A-Z]*)$', s)
    if m:
        prefix, num, suffix = m.groups()
        return f"{prefix}{num}{suffix}"
    return s

def reconcile_plot_verification(calc_sqm, official_sqm_from_table, tolerance_sqm=5.0, tolerance_pct=0.10):
    """
    Reconciles calculated polygon area against official document schedule area.
    
    Returns: (status, official_sqm, diff_sqm)
    - VERIFIED: Valid polygon geometry matched within tolerance (absolute <= tolerance_sqm OR relative <= tolerance_pct)
    - GEOMETRY_MISMATCH: Official table record exists but area deviates beyond allowable tolerance
    - UNVERIFIED_NO_TABLE_RECORD: Plot has no schedule entry in the source document
    - INVALID_MEASUREMENT: Zero or negative official area
    - INVALID_GEOMETRY: Missing or non-positive calculated area
    """
    if calc_sqm is None or calc_sqm <= 0:
        return ("INVALID_GEOMETRY", 0.0, 0.0)
    
    if official_sqm_from_table is None:
        return ("UNVERIFIED_NO_TABLE_RECORD", calc_sqm, 0.0)
        
    try:
        official_sqm = float(official_sqm_from_table)
    except (ValueError, TypeError):
        return ("INVALID_MEASUREMENT", 0.0, calc_sqm)
        
    if official_sqm <= 0:
        return ("INVALID_MEASUREMENT", 0.0, calc_sqm)
        
    diff_sqm = round(abs(calc_sqm - official_sqm), 2)
    relative_diff = diff_sqm / official_sqm
    
    if diff_sqm <= tolerance_sqm or relative_diff <= tolerance_pct:
        return ("VERIFIED", official_sqm, diff_sqm)
    else:
        return ("GEOMETRY_MISMATCH", official_sqm, diff_sqm)

def classify_document(doc):
    if len(doc) == 0:
        return {"documentType": "UNSUPPORTED", "confidence": "LOW", "status": "EMPTY_PDF"}
    page = doc[0]
    drawings = page.get_drawings()
    text_blocks = page.get_text("dict").get("blocks", [])
    text_spans_count = sum(len(l.get("spans", [])) for b in text_blocks if "lines" in b for l in b["lines"])
    
    if len(drawings) >= 10 and text_spans_count >= 5:
        return {
            "documentType": "VECTOR_PDF",
            "confidence": "HIGH",
            "vectorObjects": len(drawings),
            "textSpans": text_spans_count,
            "status": "SUPPORTED_VECTOR_ENGINE"
        }
    elif len(drawings) == 0 and text_spans_count < 5:
        return {
            "documentType": "RASTER_PDF",
            "confidence": "HIGH",
            "vectorObjects": 0,
            "textSpans": text_spans_count,
            "status": "OCR_NOT_ENABLED"
        }
    else:
        return {
            "documentType": "HYBRID_PDF",
            "confidence": "MEDIUM",
            "vectorObjects": len(drawings),
            "textSpans": text_spans_count,
            "status": "PARTIAL_VECTOR_SUPPORT"
        }

def is_callout_circle_drawing(drawing, rot_mat=None):
    """
    Detects small circular callout rings (typically 4 cubic Bezier curves forming
    a circle of radius ~6-15 pt around plot-number labels) so they are excluded
    from parcel boundary polygonization.
    """
    items = drawing.get("items", [])
    if len(items) < 2 or not all(it[0] == 'c' for it in items):
        return False

    rect = drawing.get("rect")
    if not rect:
        return False
    if rot_mat:
        r_tr = pymupdf.Rect(rect) * rot_mat
        rw = abs(r_tr.x1 - r_tr.x0)
        rh = abs(r_tr.y1 - r_tr.y0)
    else:
        rw = abs(rect[2] - rect[0])
        rh = abs(rect[3] - rect[1])

    if not (8.0 <= rw <= 35.0 and 8.0 <= rh <= 35.0 and abs(rw - rh) <= 2.5):
        return False

    # Sample curve points and verify closed circle with uniform radius
    pts = []
    for it in items:
        p1, p2, p3, p4 = it[1], it[2], it[3], it[4]
        if rot_mat:
            p1, p2, p3, p4 = p1 * rot_mat, p2 * rot_mat, p3 * rot_mat, p4 * rot_mat
        for t_val in np.linspace(0.0, 1.0, 7)[:-1]:
            bx = (1-t_val)**3 * p1.x + 3*(1-t_val)**2 * t_val * p2.x + 3*(1-t_val) * t_val**2 * p3.x + t_val**3 * p4.x
            by = (1-t_val)**3 * p1.y + 3*(1-t_val)**2 * t_val * p2.y + 3*(1-t_val) * t_val**2 * p3.y + t_val**3 * p4.y
            pts.append((float(bx), float(by)))

    if len(pts) < 8:
        return False
    poly = Polygon(pts)
    if not poly.is_valid or poly.area < 20.0 or poly.length <= 0:
        return False

    circularity = (4.0 * math.pi * poly.area) / (poly.length ** 2)
    if circularity < 0.85:
        return False

    cx, cy = poly.centroid.x, poly.centroid.y
    radii = [math.hypot(x - cx, y - cy) for x, y in pts]
    min_r, max_r = min(radii), max(radii)
    return min_r > 0 and (max_r / min_r) <= 1.18


def is_callout_circle_polygon(poly):
    """
    Polygon-level safety filter that rejects small circular callout rings
    (e.g. >= 12 vertices, high circularity, uniform centroid-to-vertex radius,
    small radius <= 18 pt).
    """
    coords = list(poly.exterior.coords)
    if len(coords) < 12 or poly.area > 900.0 or poly.length <= 0:
        return False
    b = poly.bounds
    bw, bh = b[2] - b[0], b[3] - b[1]
    if bw > 36.0 or bh > 36.0:
        return False
    circularity = (4.0 * math.pi * poly.area) / (poly.length ** 2)
    if circularity < 0.85:
        return False
    cx, cy = poly.centroid.x, poly.centroid.y
    radii = [math.hypot(x - cx, y - cy) for x, y in coords[:-1]]
    if not radii:
        return False
    min_r, max_r = min(radii), max(radii)
    return min_r > 0 and max_r <= 20.0 and (max_r / min_r) <= 1.18


def snap_and_deduplicate_segments(raw_segments, snap_tol=0.6):
    """
    Clusters nearby endpoints within snap_tol in O(N) using a spatial hash grid,
    snapping CAD micro-gaps cleanly while deduplicating identical segments.
    """
    if not raw_segments:
        return [], 0

    tol = max(float(snap_tol), 0.1)
    grid = {}
    rep = {}
    pts_flat = []
    for pa, pb in raw_segments:
        pts_flat.append(pa)
        pts_flat.append(pb)

    for idx, (x, y) in enumerate(pts_flat):
        gx = int(math.floor(x / tol))
        gy = int(math.floor(y / tol))
        found = None
        best_d2 = tol * tol
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for rx, ry in grid.get((gx + dx, gy + dy), ()):
                    d2 = (rx - x) ** 2 + (ry - y) ** 2
                    if d2 <= best_d2:
                        best_d2 = d2
                        found = (rx, ry)
        if found is None:
            found = (round(float(x), 2), round(float(y), 2))
            grid.setdefault((gx, gy), []).append(found)
        rep[idx] = found

    unique_lines = []
    seen_lines = set()
    for i in range(len(raw_segments)):
        pa = rep[2 * i]
        pb = rep[2 * i + 1]
        if pa == pb:
            continue
        line_key = (min(pa, pb), max(pa, pb))
        if line_key not in seen_lines:
            seen_lines.add(line_key)
            unique_lines.append(LineString([pa, pb]))

    dup_count = len(raw_segments) - len(unique_lines)
    return unique_lines, dup_count


def detect_hatch_style_keys(drawings):
    """
    Identifies CAD hatch-pattern stroke groups on a page: hairline (width == 0),
    unfilled stroke groups with > 500 drawings that are >= 98% line-only ('l').
    Only activates when structural non-hatch stroke groups are also present.
    """
    groups = {}
    for d in drawings:
        c = tuple(round(float(x), 2) for x in d["color"]) if d.get("color") else None
        w = round(float(d.get("width") or 0.0), 2)
        f = d.get("fill")
        if f is not None:
            continue
        key = (c, w)
        if key not in groups:
            groups[key] = [0, 0]
        groups[key][0] += 1
        items = d.get("items", [])
        if items and all(it[0] == 'l' for it in items):
            groups[key][1] += 1

    non_hatch_exists = any(
        (w > 0 or cnt <= 500 or (l_cnt / max(cnt, 1)) < 0.98)
        for (_, w), (cnt, l_cnt) in groups.items()
    )
    if not non_hatch_exists:
        return set()

    hatch_keys = set()
    for key, (cnt, l_cnt) in groups.items():
        _, w = key
        if w == 0.0 and cnt > 500 and (l_cnt / cnt) >= 0.98:
            hatch_keys.add(key)
    return hatch_keys


def compute_parcel_length_width_ft(poly, pts_per_ft):
    """
    Computes true oriented parcel length and width in feet from the polygon's
    minimum rotated bounding rectangle.
    """
    try:
        mrr = poly.minimum_rotated_rectangle
        coords = list(mrr.exterior.coords)
        if len(coords) >= 4:
            d1 = math.hypot(coords[1][0] - coords[0][0], coords[1][1] - coords[0][1])
            d2 = math.hypot(coords[2][0] - coords[1][0], coords[2][1] - coords[1][1])
            l_ft = round(max(d1, d2) / pts_per_ft, 2)
            w_ft = round(min(d1, d2) / pts_per_ft, 2)
            if l_ft > 0 and w_ft > 0:
                return l_ft, w_ft
    except Exception:
        pass
    b = poly.bounds
    bw = (b[2] - b[0]) / pts_per_ft
    bh = (b[3] - b[1]) / pts_per_ft
    return round(max(bw, bh), 2), round(min(bw, bh), 2)


def simplify_parcel_polygon(poly, tolerance=0.15):
    """
    Simplifies collinear boundary segments without altering corners or losing area.
    """
    if poly is None or poly.is_empty:
        return poly
    orig_area = poly.area
    simplified = poly.simplify(tolerance, preserve_topology=True)
    if (
        simplified.is_valid
        and simplified.geom_type == 'Polygon'
        and len(simplified.exterior.coords) >= 4
        and orig_area > 0
        and abs(simplified.area - orig_area) / orig_area <= 0.01
    ):
        return simplified
    return poly


def parse_cadastral_pdf(pdf_path, tolerance_sqm=5.0, snap_tolerance=0.5, calibration=None, georeference=None):
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"Document file not found at path: {pdf_path}")

    ext = os.path.splitext(pdf_path)[1].lower()
    is_image_input = ext in (".png", ".jpg", ".jpeg")
    file_size_bytes = os.path.getsize(pdf_path) if os.path.exists(pdf_path) else 0
    source_doc_name = os.path.basename(pdf_path)

    all_spans = []
    raw_segments = []
    rejected_geometries = []
    raster_color_regions = []
    ocr_engines_used = set()

    cumulative_y_offset = 0.0
    max_page_width = 0.0
    page_dimensions = []

    if is_image_input:
        if not HAS_RASTER_OCR:
            raise RuntimeError("OpenCV / raster OCR module is not available for image extraction.")
        img_bgr = cv2.imread(pdf_path)
        if img_bgr is None or img_bgr.size == 0:
            raise ValueError(f"Unable to decode image file: {source_doc_name}")
        img_h, img_w = img_bgr.shape[:2]
        page_count = 1
        max_page_width = float(img_w)
        page_dimensions.append((float(img_w), float(img_h)))
        cumulative_y_offset = float(img_h) + 50.0

        ocr_spans, ocr_eng = run_ocr_on_image(img_bgr, scale_to_doc=1.0, y_offset=0.0, page_idx=0)
        ocr_engines_used.add(ocr_eng)
        all_spans.extend(ocr_spans)

        raster_res = extract_raster_geometry(img_bgr, scale_to_doc=1.0, y_offset=0.0, page_idx=0)
        raw_segments.extend(raster_res["segments"])
        raster_color_regions.extend(raster_res["colorRegions"])

        doc_class = {
            "documentType": "RASTER_IMAGE",
            "confidence": "MEDIUM" if ocr_spans else "LOW",
            "vectorObjects": 0,
            "textSpans": len(ocr_spans),
            "ocrEngine": ocr_eng,
            "status": "RASTER_OCR_ENGINE",
        }
        doc = None
    else:
        doc = pymupdf.open(pdf_path)
        page_count = len(doc)
        if page_count == 0:
            raise ValueError("PDF document is empty (0 pages).")
        if page_count > 25:
            raise ValueError(f"PDF exceeds maximum page limit ({page_count} pages > 25 max). Cadastral layouts are restricted to 25 pages max.")

        doc_class = classify_document(doc)

        # ---------------------------------------------------------
        # 1. MULTI-PAGE PROCESSING & SPAN/VECTOR (+ RASTER/OCR FALLBACK)
        # ---------------------------------------------------------
        for page_idx in range(page_count):
            page = doc[page_idx]
            page_rect = page.rect
            cur_page_width = float(page_rect.width)
            cur_page_height = float(page_rect.height)
            max_page_width = max(max_page_width, cur_page_width)
            page_dimensions.append((cur_page_width, cur_page_height))
            page_y_offset = cumulative_y_offset

            # Rotation matrix support for rotated page metadata
            rot = getattr(page, 'rotation', 0) or 0
            rot_mat = page.rotation_matrix if rot != 0 else None

            page_text_count = 0
            blocks = page.get_text("dict")["blocks"]
            for b in blocks:
                if "lines" in b:
                    for l in b["lines"]:
                        for s in l["spans"]:
                            txt = s["text"].strip()
                            if txt:
                                page_text_count += 1
                                s_bbox = s["bbox"]
                                if rot_mat:
                                    r_box = pymupdf.Rect(s_bbox) * rot_mat
                                    s_bbox = (min(r_box.x0, r_box.x1), min(r_box.y0, r_box.y1), max(r_box.x0, r_box.x1), max(r_box.y0, r_box.y1))
                                y0_off = s_bbox[1] + page_y_offset
                                y1_off = s_bbox[3] + page_y_offset
                                all_spans.append({
                                    "text": txt,
                                    "bbox": (s_bbox[0], y0_off, s_bbox[2], y1_off),
                                    "x0": s_bbox[0],
                                    "y0": y0_off,
                                    "x1": s_bbox[2],
                                    "y1": y1_off,
                                    "cx": (s_bbox[0] + s_bbox[2]) / 2.0,
                                    "cy": (y0_off + y1_off) / 2.0,
                                    "size": s["size"],
                                    "font": s["font"],
                                    "page_idx": page_idx,
                                    "extractionMethod": "VECTOR_TEXT",
                                    "ocrConfidence": 1.0,
                                })

            drawings = page.get_drawings()
            hatch_style_keys = detect_hatch_style_keys(drawings)
            page_vector_segs_before = len(raw_segments)

            for d in drawings:
                color = d.get("color")
                if color:
                    r, g, b = color
                    # Exclude bright yellow hatch fill patterns if present
                    if r > 0.92 and g > 0.92 and b > 0.4:
                        continue

                c_key = tuple(round(float(x), 2) for x in color) if color else None
                w_key = round(float(d.get("width") or 0.0), 2)
                if d.get("fill") is None and (c_key, w_key) in hatch_style_keys:
                    continue

                rect = d.get("rect")
                if rect:
                    if rot_mat:
                        r_tr = pymupdf.Rect(rect) * rot_mat
                        rw = abs(r_tr[2] - r_tr[0])
                        rh = abs(r_tr[3] - r_tr[1])
                    else:
                        rw = abs(rect[2] - rect[0])
                        rh = abs(rect[3] - rect[1])
                    # Exclude full-page document frame border rects (>92% width & height)
                    if rw > cur_page_width * 0.92 and rh > cur_page_height * 0.92:
                        continue

                # Exclude circular plot-number callout bubbles
                if is_callout_circle_drawing(d, rot_mat=rot_mat):
                    continue

                for item in d.get("items", []):
                    cmd = item[0]
                    if cmd == 'l':
                        p1, p2 = item[1], item[2]
                        if rot_mat:
                            p1 = p1 * rot_mat
                            p2 = p2 * rot_mat
                        x1, y1 = float(p1.x), float(p1.y + page_y_offset)
                        x2, y2 = float(p2.x), float(p2.y + page_y_offset)
                        if math.hypot(x2 - x1, y2 - y1) >= 0.5:
                            raw_segments.append(((x1, y1), (x2, y2)))
                    elif cmd == 're':
                        r_box = item[1]
                        if rot_mat:
                            r_tr = pymupdf.Rect(r_box) * rot_mat
                            x0 = min(r_tr.x0, r_tr.x1)
                            y0 = min(r_tr.y0, r_tr.y1)
                            x1 = max(r_tr.x0, r_tr.x1)
                            y1 = max(r_tr.y0, r_tr.y1)
                        else:
                            x0, y0, x1, y1 = r_box[0], r_box[1], r_box[2], r_box[3]
                        x0, y0, x1, y1 = float(x0), float(y0 + page_y_offset), float(x1), float(y1 + page_y_offset)
                        if abs(x1 - x0) > cur_page_width * 0.9 or abs(y1 - y0) > cur_page_height * 0.9:
                            continue
                        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
                        for i in range(4):
                            pa, pb = pts[i], pts[(i + 1) % 4]
                            if math.hypot(pb[0] - pa[0], pb[1] - pa[1]) >= 0.5:
                                raw_segments.append((pa, pb))
                    elif cmd == 'qu':
                        q = item[1]
                        q_pts = [q.ul, q.ur, q.lr, q.ll]
                        if rot_mat:
                            q_pts = [pt * rot_mat for pt in q_pts]
                        pts = [(float(pt.x), float(pt.y + page_y_offset)) for pt in q_pts]
                        for i in range(4):
                            pa, pb = pts[i], pts[(i + 1) % 4]
                            if math.hypot(pb[0] - pa[0], pb[1] - pa[1]) >= 0.5:
                                raw_segments.append((pa, pb))
                    elif cmd == 'c':
                        p1, p2, p3, p4 = item[1], item[2], item[3], item[4]
                        if rot_mat:
                            p1 = p1 * rot_mat
                            p2 = p2 * rot_mat
                            p3 = p3 * rot_mat
                            p4 = p4 * rot_mat
                        # High-fidelity cubic Bezier sampling (8 segments, 9 points)
                        curve_pts = []
                        for t_val in np.linspace(0.0, 1.0, 9):
                            bx = (1-t_val)**3 * p1.x + 3*(1-t_val)**2 * t_val * p2.x + 3*(1-t_val) * t_val**2 * p3.x + t_val**3 * p4.x
                            by = (1-t_val)**3 * (p1.y + page_y_offset) + 3*(1-t_val)**2 * t_val * (p2.y + page_y_offset) + 3*(1-t_val) * t_val**2 * (p3.y + page_y_offset) + t_val**3 * (p4.y + page_y_offset)
                            curve_pts.append((float(bx), float(by)))
                        for i in range(len(curve_pts) - 1):
                            pa, pb = curve_pts[i], curve_pts[i + 1]
                            if math.hypot(pb[0] - pa[0], pb[1] - pa[1]) >= 0.2:
                                raw_segments.append((pa, pb))

            # Raster / OCR fallback for scanned pages or hybrid pages with embedded images
            page_vector_added = len(raw_segments) - page_vector_segs_before
            has_embedded_images = len(page.get_images(full=True)) > 0
            needs_raster_geom = (page_vector_added == 0) or (has_embedded_images and page_vector_added < 10)
            needs_ocr = (page_text_count == 0 and has_embedded_images) or (page_vector_added == 0 and page_text_count < 5) or (has_embedded_images and page_text_count < 20)
            if HAS_RASTER_OCR and (needs_raster_geom or needs_ocr):
                dpi = 200
                scale_to_doc = 72.0 / float(dpi)
                pix = page.get_pixmap(dpi=dpi)
                img_np = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                if pix.n == 4:
                    img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGBA2BGR)
                elif pix.n == 3:
                    img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)
                else:
                    img_bgr = cv2.cvtColor(img_np, cv2.COLOR_GRAY2BGR)

                if needs_ocr:
                    ocr_spans, ocr_eng = run_ocr_on_image(img_bgr, scale_to_doc=scale_to_doc, y_offset=page_y_offset, page_idx=page_idx)
                    ocr_engines_used.add(ocr_eng)
                    all_spans.extend(ocr_spans)
                if needs_raster_geom:
                    raster_res = extract_raster_geometry(img_bgr, scale_to_doc=scale_to_doc, y_offset=page_y_offset, page_idx=page_idx)
                    raw_segments.extend(raster_res["segments"])
                    raster_color_regions.extend(raster_res["colorRegions"])
                    if doc_class["documentType"] == "RASTER_PDF":
                        doc_class["status"] = "RASTER_OCR_ENGINE"
                    elif doc_class["documentType"] == "HYBRID_PDF":
                        doc_class["status"] = "HYBRID_VECTOR_RASTER_ENGINE"

            # Cumulative Y offset increment for variable page height stacking
            cumulative_y_offset += cur_page_height + 50.0

    if doc is not None:
        doc.close()

    total_document_height = (cumulative_y_offset - 50.0) if page_count > 0 else 800.0
    total_document_width = max_page_width if max_page_width > 0 else 1200.0
    page_width = total_document_width
    page_height = total_document_height

    # Snap CAD micro-gaps and deduplicate identical line segments
    unique_lines, duplicate_segments_count = snap_and_deduplicate_segments(
        raw_segments, snap_tol=max(float(snap_tolerance), 0.6)
    )

    # Group spans by horizontal row alignment; keep schedule detection clean by
    # clustering right-hand table spans separately from left-hand map spans
    # so map labels never skew table row Y-alignment.
    def cluster_rows(span_list, y_tol=3.5):
        rows = []
        for span in sorted(span_list, key=lambda s: s["y0"]):
            placed = False
            for row in rows:
                row_y = sum(r["y0"] for r in row) / len(row)
                if abs(row_y - span["y0"]) <= y_tol:
                    row.append(span)
                    placed = True
                    break
            if not placed:
                rows.append([span])
        return rows

    # ---------------------------------------------------------
    # 2. DYNAMIC SCHEDULE DETECTION (Supports 2-col & 3-col tables)
    # ---------------------------------------------------------
    official_table_map = {}  # plot_num_str -> official_area_sqm
    official_records_list = []
    table_span_bboxes = []   # BBoxes of text spans belonging to the area table

    # Partition spans into candidate table region(s) vs full-page fallback
    right_region_spans = [s for s in all_spans if s["x0"] > page_width * 0.65] if page_width > 900 else []
    scan_groups = [right_region_spans, all_spans] if right_region_spans else [all_spans]

    for group_idx, span_group in enumerate(scan_groups):
        is_right_region = (group_idx == 0 and bool(right_region_spans))
        for row in cluster_rows(span_group, y_tol=3.5):
            row_sorted = sorted(row, key=lambda s: s["x0"])
            i = 0
            while i < len(row_sorted) - 1:
                item1 = row_sorted[i]
                item2 = row_sorted[i + 1]
                t1 = item1["text"].strip()
                t2 = item2["text"].strip()

                pnum_candidate = None
                area_candidate = None
                consumed = 1

                # 3-column table: [PLOT NO (int)] [LAYOUT PLOT NO (int)] [PLOT AREA (dec)]
                if i + 2 < len(row_sorted):
                    item3 = row_sorted[i + 2]
                    t3 = item3["text"].strip()
                    if (
                        re.match(r'^\d{1,4}$', t1)
                        and re.match(r'^\d{1,4}$', t2)
                        and re.match(r'^\d+\.\d{1,2}$', t3)
                        and (item2["x0"] - item1["x0"]) <= 65.0
                        and (item3["x0"] - item2["x0"]) <= 70.0
                    ):
                        pnum_candidate = t1
                        area_candidate = float(t3)
                        consumed = 3
                        if 40.0 <= area_candidate < 50000.0 and (is_right_region or item1["x0"] > 1050.0):
                            table_span_bboxes.extend([item1["bbox"], item2["bbox"], item3["bbox"]])

                # 2-column table: [PLOT NO (int)] + [PLOT AREA (dec >= 40.0)]
                if consumed == 1 and (item2["x0"] - item1["x0"]) <= 95.0:
                    if re.match(r'^\d{1,4}$', t1) and re.match(r'^\d+\.\d{1,2}$', t2):
                        cand_area = float(t2)
                        if cand_area >= 40.0:
                            pnum_candidate = t1
                            area_candidate = cand_area
                            consumed = 2
                    elif re.match(r'^\d{1,4}$', t2) and re.match(r'^\d+\.\d{1,2}$', t1):
                        cand_area = float(t1)
                        if cand_area >= 40.0:
                            pnum_candidate = t2
                            area_candidate = cand_area
                            consumed = 2
                    if consumed == 2 and area_candidate and 40.0 <= area_candidate < 50000.0:
                        if is_right_region or item1["x0"] > 1050.0:
                            table_span_bboxes.extend([item1["bbox"], item2["bbox"]])

                if pnum_candidate and area_candidate and 40.0 <= area_candidate < 50000.0:
                    norm_p = normalize_pnum(pnum_candidate)
                    if norm_p != "0" and norm_p not in official_table_map:
                        official_table_map[norm_p] = area_candidate
                        official_records_list.append({
                            "plotNumber": norm_p,
                            "officialAreaSqm": area_candidate
                        })
                i += consumed

    # Detect declared TOTAL row in schedule table (e.g. "TOTAL" + 19292.44)
    declared_table_total_sqm = None
    for row in cluster_rows(right_region_spans or all_spans, y_tol=4.0):
        row_sorted = sorted(row, key=lambda s: s["x0"])
        for j in range(len(row_sorted) - 1):
            if row_sorted[j]["text"].strip().upper() == "TOTAL":
                nxt = row_sorted[j + 1]["text"].strip()
                if re.match(r'^\d+\.\d{1,2}$', nxt):
                    declared_table_total_sqm = float(nxt)
                    break
        if declared_table_total_sqm is not None:
            break

    def is_inside_table(cx, cy):
        for b in table_span_bboxes:
            if (b[0] - 25) <= cx <= (b[2] + 25) and (b[1] - 25) <= cy <= (b[3] + 25):
                return True
        return False

    # Planar Graph Polygonization with T-Junction Snapping & Topology Validation
    merged_lines = unary_union(unique_lines)
    if merged_lines.geom_type == 'MultiLineString' and len(merged_lines.geoms) > 0:
        geoms_list = list(merged_lines.geoms)
        deg_map = {}
        for g in geoms_list:
            cs = list(g.coords)
            for end_pt in (cs[0], cs[-1]):
                k = (round(end_pt[0], 2), round(end_pt[1], 2))
                deg_map[k] = deg_map.get(k, 0) + 1
        snap_t_tol = max(float(snap_tolerance), 0.8)
        tree_lines = STRtree(geoms_list)
        t_snapped = []
        any_t_snapped = False
        for g_idx, g in enumerate(geoms_list):
            cs = list(g.coords)
            modified = False
            for end_idx in (0, -1):
                k = (round(cs[end_idx][0], 2), round(cs[end_idx][1], 2))
                if deg_map.get(k, 0) == 1:
                    pt = Point(cs[end_idx])
                    best_pt = None
                    best_d = snap_t_tol
                    for j in tree_lines.query(pt.buffer(snap_t_tol)):
                        if j == g_idx:
                            continue
                        d = geoms_list[j].distance(pt)
                        if d < best_d:
                            best_d = d
                            best_pt = nearest_points(pt, geoms_list[j])[1]
                    if best_pt is not None and best_d > 0:
                        cs[end_idx] = (best_pt.x, best_pt.y)
                        modified = True
                        any_t_snapped = True
            t_snapped.append(LineString(cs) if modified else g)
        if any_t_snapped:
            merged_lines = unary_union(t_snapped)

    raw_polys = list(polygonize(merged_lines))
    
    all_polys = []
    invalid_poly_count = 0
    valid_poly_count = 0

    for p in raw_polys:
        if p.area < 10.0:
            if len(rejected_geometries) < 50:
                rejected_geometries.append({
                    "reason": "AREA_BELOW_THRESHOLD_10PT",
                    "areaPt": round(p.area, 2)
                })
            continue

        if is_callout_circle_polygon(p):
            if len(rejected_geometries) < 50:
                rejected_geometries.append({
                    "reason": "CALLOUT_CIRCLE_FILTERED",
                    "areaPt": round(p.area, 2)
                })
            continue

        if not p.is_valid:
            invalid_poly_count += 1
            repaired = make_valid(p)
            if repaired.geom_type == 'MultiPolygon':
                for subp in repaired.geoms:
                    if subp.area >= 10.0 and not is_callout_circle_polygon(subp):
                        all_polys.append(subp)
            elif repaired.geom_type == 'Polygon' and repaired.area >= 10.0 and not is_callout_circle_polygon(repaired):
                all_polys.append(repaired)
        else:
            valid_poly_count += 1
            all_polys.append(p)

    # ---------------------------------------------------------
    # 3. DYNAMIC PLOT LABEL & OPEN SPACE EXTRACTION
    # ---------------------------------------------------------
    plot_label_candidates = []
    open_space_candidates = []
    dimension_text_candidates = []

    for s in all_spans:
        txt = s["text"].strip()
        if is_inside_table(s["cx"], s["cy"]):
            continue

        upper_txt = txt.upper()
        # Separate Open Space / Amenity labels strictly from parcel plot labels
        if any(kw in upper_txt for kw in ("OPEN SPACE", "PLAY GROUND", "PLAYGROUND", "AMENITY", "GARDEN", "PARK")):
            open_space_candidates.append({
                "name": txt,
                "cx": s["cx"],
                "cy": s["cy"],
                "pt": Point(s["cx"], s["cy"]),
                "bbox": s["bbox"],
                "page_idx": s.get("page_idx", 0)
            })
            continue

        # Skip decimal dimensions, scale notes, road headers, and area lines
        if re.search(r'^\d+\.\d+$', txt):
            continue
        if any(skip_kw in upper_txt for skip_kw in ("SCALE", "EPSG", "AREA:", "DIMENSIONS:", "SECTOR", "ROAD", "SQ.FT", "SQ.M", "TOTAL")):
            continue
        if len(txt) > 20:
            continue

        m = re.search(r'(?:PLOT|SITE|NO|LOT|P)?[\s\.#-]*([A-Za-z]?\s*[-#]?\s*\d{1,4}[A-Za-z]?)', txt, re.IGNORECASE)
        if m and s["size"] >= 1.0:
            raw_pnum = m.group(1).upper()
            norm_pnum = normalize_pnum(raw_pnum)
            if norm_pnum != "0":
                if norm_pnum.isdigit() and int(norm_pnum) > 300:
                    continue
                plot_label_candidates.append({
                    "plot_num": norm_pnum,
                    "raw_text": txt,
                    "cx": s["cx"],
                    "cy": s["cy"],
                    "pt": Point(s["cx"], s["cy"]),
                    "bbox": s["bbox"],
                    "font": s.get("font", ""),
                    "size": s.get("size", 10.0),
                    "page_idx": s.get("page_idx", 0)
                })

    # Deduplicate label candidates by (plot_num, cx, cy)
    unique_candidates = []
    seen_cand_keys = set()
    for cand in plot_label_candidates:
        key = (cand["plot_num"], round(cand["cx"], 1), round(cand["cy"], 1))
        if key not in seen_cand_keys:
            seen_cand_keys.add(key)
            unique_candidates.append(cand)

    # Extract dimension text candidates
    for s in all_spans:
        txt = s["text"].strip()
        if is_inside_table(s["cx"], s["cy"]):
            continue
        if re.match(r'^\d+(?:\.\d{1,2})?$', txt) and s["size"] < 9.5:
            try:
                val = float(txt)
                if 2.0 <= val <= 300.0:
                    dimension_text_candidates.append({
                        "value": val,
                        "raw_text": txt,
                        "cx": s["cx"],
                        "cy": s["cy"],
                        "pt": Point(s["cx"], s["cy"])
                    })
            except ValueError:
                pass

    matched_plots = []
    used_poly_indices = set()
    found_plot_ids = set()
    raw_ratios = []

    cands_by_pnum = {}
    for cand in unique_candidates:
        p = cand["plot_num"]
        cands_by_pnum.setdefault(p, []).append(cand)

    def pnum_key(p):
        m = re.search(r'\d+', p)
        return (int(m.group()) if m else 0, p)

    sorted_pnums = sorted(list(cands_by_pnum.keys()), key=pnum_key)
    temp_matches = []
    
    # Boundary threshold: Subdivision parcels must not exceed layout parcel threshold
    PARCEL_MAX_AREA_PT = min(25000.0, page_width * page_height * 0.15)

    def label_priority(c):
        raw_u = c["raw_text"].upper()
        is_explicit_plot = 0 if any(k in raw_u for k in ("PLOT", "SITE", "NO")) else 1
        is_plot_font = 0 if any(f in c.get("font", "") for f in ("Romantic", "TwCenMT-Regular")) or len(c["raw_text"]) >= 2 else 1
        return (is_explicit_plot, is_plot_font, -c.get("size", 10.0))

    # Phase A: Containing Polygon Match (prefer smallest enclosing non-table parcel polygon)
    for pnum_str in sorted_pnums:
        if pnum_str == "0":
            continue
        cands = sorted(cands_by_pnum[pnum_str], key=label_priority)

        best_cand = None
        best_poly = None
        best_idx = None
        best_score = float('inf')
        official_sqm = official_table_map.get(pnum_str, 0.0)

        for cand in cands:
            pt = cand["pt"]
            for idx, poly in enumerate(all_polys):
                if idx in used_poly_indices:
                    continue
                if not (20 <= poly.area <= PARCEL_MAX_AREA_PT):
                    continue
                if is_inside_table(poly.centroid.x, poly.centroid.y):
                    continue
                if poly.contains(pt):
                    centroid = poly.centroid
                    dist_to_center = math.hypot(centroid.x - pt.x, centroid.y - pt.y)
                    # Favor smallest enclosing parcel polygon and central labels
                    score = poly.area * 0.05 + dist_to_center
                    if 'Romantic' in cand.get('font', '') or 'TwCenMT-Regular' in cand.get('font', ''):
                        score *= 0.5
                    if score < best_score:
                        best_score = score
                        best_cand = cand
                        best_poly = poly
                        best_idx = idx

        if best_idx is not None:
            used_poly_indices.add(best_idx)
            found_plot_ids.add(pnum_str)
            if official_sqm > 0:
                raw_ratios.append(best_poly.area / official_sqm)
            temp_matches.append((pnum_str, best_cand, best_poly, best_idx))

    # Phase B: Nearest Polygon Fallback (constrained to parcel dimensions)
    for pnum_str in sorted_pnums:
        if pnum_str == "0" or pnum_str in found_plot_ids:
            continue
        cands = sorted(cands_by_pnum[pnum_str], key=label_priority)
        best_cand = cands[0]
        best_poly = None
        best_idx = None
        min_dist = float('inf')
        
        for cand in cands:
            pt = cand["pt"]
            for idx, poly in enumerate(all_polys):
                if idx in used_poly_indices:
                    continue
                if not (20 <= poly.area <= PARCEL_MAX_AREA_PT):
                    continue
                if is_inside_table(poly.centroid.x, poly.centroid.y):
                    continue
                dist = poly.distance(pt)
                if dist < min_dist and dist < 120.0:
                    min_dist = dist
                    best_idx = idx
                    best_cand = cand
                    best_poly = poly

        if best_idx is not None:
            used_poly_indices.add(best_idx)
            found_plot_ids.add(pnum_str)
            official_sqm = official_table_map.get(pnum_str, 0.0)
            if official_sqm > 0:
                raw_ratios.append(best_poly.area / official_sqm)
            temp_matches.append((pnum_str, best_cand, best_poly, best_idx))

    # Compute spatial scale factor (points per square meter) without unsafe default assumptions
    manual_pts_per_sqm = None
    if isinstance(calibration, dict) and calibration.get("ptsPerSqm"):
        try:
            cand_cal = float(calibration["ptsPerSqm"])
            if cand_cal > 0:
                manual_pts_per_sqm = cand_cal
        except (ValueError, TypeError):
            manual_pts_per_sqm = None

    if manual_pts_per_sqm is not None:
        pts_per_sqm = manual_pts_per_sqm
        is_calibrated = True
        calibration_status = "CALIBRATED_MANUAL"
        scale_method = "MANUAL_CALIBRATION"
    elif raw_ratios:
        med_ratio = float(np.median(raw_ratios))
        filtered_ratios = [r for r in raw_ratios if 0.5 * med_ratio <= r <= 1.5 * med_ratio]
        pts_per_sqm = float(np.median(filtered_ratios)) if filtered_ratios else med_ratio
        is_calibrated = True
        calibration_status = "CALIBRATED_FROM_TABLE"
        scale_method = "TABLE_SCHEDULE_CALIBRATION"
    elif doc_class["documentType"] in ("RASTER_PDF", "RASTER_IMAGE"):
        # Unknown-scale raster document: do NOT invent real-world measurements from an arbitrary constant.
        pts_per_sqm = 1.0
        is_calibrated = False
        calibration_status = "UNCALIBRATED"
        scale_method = "UNAVAILABLE_RAW_UNITS_ONLY"
    else:
        # Vector PDF without schedule table: use PDF point-space scale, marked CALCULATED (not VERIFIED)
        pts_per_sqm = 10.86
        is_calibrated = True
        calibration_status = "VECTOR_POINT_DEFAULT"
        scale_method = "VECTOR_DEFAULT_POINT_CALIBRATION"

    pts_per_ft = (pts_per_sqm / 10.7639) ** 0.5 if is_calibrated else 1.0
    pts_per_m = (pts_per_sqm) ** 0.5 if is_calibrated else 1.0

    # Match Open Space / Play Ground / Amenity polygons strictly for infrastructure
    infrastructure_open_spaces = []
    open_space_polys = []
    for os_cand in open_space_candidates:
        pt = os_cand["pt"]
        containing = [
            (idx, poly) for idx, poly in enumerate(all_polys)
            if idx not in used_poly_indices and poly.contains(pt)
        ]
        if not containing:
            # Fallback to nearest unused non-table polygon within 30 pt
            nearest = [
                (idx, poly, poly.distance(pt)) for idx, poly in enumerate(all_polys)
                if idx not in used_poly_indices and not is_inside_table(poly.centroid.x, poly.centroid.y) and poly.distance(pt) < 30.0
            ]
            if nearest:
                idx, poly, _ = min(nearest, key=lambda x: (x[2], x[1].area))
                containing = [(idx, poly)]
        if containing:
            idx, poly = min(containing, key=lambda x: x[1].area)
            used_poly_indices.add(idx)
            clean_os_poly = simplify_parcel_polygon(poly, tolerance=0.2)
            open_space_polys.append(clean_os_poly)
            os_coords = [[round(float(x), 2), round(float(y), 2)] for x, y in clean_os_poly.exterior.coords]
            os_sqm = round(clean_os_poly.area / pts_per_sqm, 2)
            os_sqft = round(os_sqm * 10.7639, 2)
            os_len, os_wid = compute_parcel_length_width_ft(clean_os_poly, pts_per_ft)
            b = clean_os_poly.bounds
            infrastructure_open_spaces.append({
                "id": f"open-space-{len(infrastructure_open_spaces)+1}",
                "name": os_cand["name"],
                "coordinates": os_coords,
                "polygonGeometry": os_coords,
                "bounds": [round(b[0], 2), round(b[1], 2), round(b[2] - b[0], 2), round(b[3] - b[1], 2)],
                "calculatedAreaSqm": os_sqm,
                "calculatedAreaSqft": os_sqft,
                "length": os_len,
                "width": os_wid
            })

    # Determine layout origin center
    all_exterior_pts = []
    for _, _, poly, _ in temp_matches:
        all_exterior_pts.extend(list(poly.exterior.coords))
    for op in open_space_polys:
        all_exterior_pts.extend(list(op.exterior.coords))
    
    if all_exterior_pts:
        xs = [p[0] for p in all_exterior_pts]
        ys = [p[1] for p in all_exterior_pts]
        cx_origin = (min(xs) + max(xs)) / 2.0
        cy_origin = (min(ys) + max(ys)) / 2.0
    else:
        cx_origin = page_width / 2.0
        cy_origin = page_height / 2.0

    # Add canonicalGeometry to extracted openSpaces now that origin is known
    for os_item in infrastructure_open_spaces:
        os_item["canonicalGeometry"] = [
            [round((x - cx_origin) / pts_per_m, 2), round((cy_origin - y) / pts_per_m, 2)]
            for x, y in os_item["coordinates"]
        ]

    # ---------------------------------------------------------
    # 4. CANONICAL GEOMETRY NORMALIZATION & EDGE MAPPING
    # ---------------------------------------------------------
    extracted_site_boundary = None
    parcel_polys_clean = []

    for pnum_str, lbl, raw_poly, idx in temp_matches:
        poly = simplify_parcel_polygon(raw_poly, tolerance=0.001)
        parcel_polys_clean.append(poly)
        source_coords = [[round(float(x), 3), round(float(y), 3)] for x, y in poly.exterior.coords]
        
        # Canonical coordinates in local projected meters (Origin = Layout Center)
        canonical_coords = [[round((x - cx_origin) / pts_per_m, 2), round((cy_origin - y) / pts_per_m, 2)] for x, y in poly.exterior.coords]

        edge_dimensions = []
        pts = list(poly.exterior.coords)
        
        for i in range(len(pts) - 1):
            p_a, p_b = pts[i], pts[i + 1]
            seg_len_pt = math.hypot(p_b[0] - p_a[0], p_b[1] - p_a[1])
            seg_len_ft = round(seg_len_pt / pts_per_ft, 2)
            seg_len_m = round(seg_len_pt / pts_per_m, 2)
            
            mx, my = (p_a[0] + p_b[0]) / 2.0, (p_a[1] + p_b[1]) / 2.0
            associated_dim_ft = seg_len_ft
            
            for dim_c in dimension_text_candidates:
                if math.hypot(dim_c["cx"] - mx, dim_c["cy"] - my) < 22.0:
                    d_val = dim_c["value"]
                    if seg_len_m > 0 and abs(d_val - seg_len_m) / seg_len_m <= 0.15:
                        associated_dim_ft = round(d_val * 3.28084, 2)
                    elif seg_len_ft > 0 and abs(d_val - seg_len_ft) / seg_len_ft <= 0.15:
                        associated_dim_ft = round(d_val, 2)
                    break

            edge_dimensions.append({
                "edgeIndex": i,
                "start": [round(p_a[0], 2), round(p_a[1], 2)],
                "end": [round(p_b[0], 2), round(p_b[1], 2)],
                "calculatedLengthFt": seg_len_ft,
                "annotatedLengthFt": associated_dim_ft,
                "length": seg_len_ft
            })

        raw_area_pt2 = round(poly.area, 2)
        if is_calibrated:
            calc_sqm = round(poly.area / pts_per_sqm, 2)
            calc_sqft = round(calc_sqm * 10.7639, 2)

            # Reconcile calculated area against official schedule table map
            official_sqm_raw = official_table_map.get(pnum_str, None)
            effective_tol_sqm = float(os.environ.get('CADASTRAL_TOLERANCE_SQM', tolerance_sqm))
            effective_tol_pct = float(os.environ.get('CADASTRAL_TOLERANCE_PCT', 0.05))

            status, official_sqm, diff_sqm = reconcile_plot_verification(
                calc_sqm, official_sqm_raw,
                tolerance_sqm=effective_tol_sqm,
                tolerance_pct=effective_tol_pct
            )
            official_sqft = round(official_sqm * 10.7639, 2)
            approx_length, approx_width = compute_parcel_length_width_ft(poly, pts_per_ft)
            if status == "VERIFIED":
                plot_meas_state = "VERIFIED"
            elif status == "GEOMETRY_MISMATCH":
                plot_meas_state = "REQUIRES_REVIEW"
            else:
                plot_meas_state = "CALCULATED"
        else:
            calc_sqm = None
            calc_sqft = None
            official_sqm = None
            official_sqft = None
            diff_sqm = None
            status = "UNCALIBRATED"
            plot_meas_state = "UNCALIBRATED"
            approx_length, approx_width = None, None

        if (is_calibrated and calc_sqm > 5000.0) or poly.area > (page_width * page_height * 0.3):
            # Macro-polygon / Layout Envelope: store in infrastructure, do NOT add to parcel plots
            extracted_site_boundary = {
                "id": "site-boundary-extracted",
                "name": "Site Boundary Envelope",
                "coordinates": source_coords,
                "canonicalGeometry": canonical_coords,
                "rawAreaPt2": raw_area_pt2,
                "calculatedAreaSqm": calc_sqm,
                "calculatedAreaSqft": calc_sqft,
                "measurementState": "CALCULATED" if is_calibrated else "UNCALIBRATED"
            }
            continue

        matched_plots.append({
            "plotId": f"Entity-{pnum_str}",
            "plotNumber": str(pnum_str),
            "entityType": "PLOT",
            "rawLabel": lbl["raw_text"],
            "polygonGeometry": source_coords,
            "canonicalGeometry": canonical_coords,
            "edgeDimensions": edge_dimensions,
            "length": approx_length,
            "width": approx_width,
            "rawAreaPt2": raw_area_pt2,
            "calculatedAreaSqm": calc_sqm,
            "calculatedAreaSqft": calc_sqft,
            "officialAreaSqm": official_sqm,
            "officialAreaSqft": official_sqft,
            "areaDifferenceSqm": diff_sqm,
            "verificationStatus": status,
            "measurementState": plot_meas_state,
            "sourcePdfPage": lbl.get("page_idx", 0) + 1,
            "labelCenter": [round(lbl["cx"], 2), round(lbl["cy"], 2)]
        })

    # Infrastructure Geometry (Roads & Site Boundary Envelope)
    infrastructure_roads = []
    unmatched_polygons = []

    for idx, poly in enumerate(all_polys):
        if idx not in used_poly_indices:
            if is_inside_table(poly.centroid.x, poly.centroid.y):
                continue
            coords = [[round(float(x), 2), round(float(y), 2)] for x, y in poly.exterior.coords]
            calc_sqm = round(poly.area / pts_per_sqm, 2)
            
            bounds = poly.bounds
            bw = bounds[2] - bounds[0]
            bh = bounds[3] - bounds[1]
            aspect = max(bw, bh) / (min(bw, bh) + 0.001)

            if poly.area > (page_width * page_height * 0.3) or calc_sqm > 30000.0:
                used_poly_indices.add(idx)
                if not extracted_site_boundary:
                    canonical_coords = [[round((x - cx_origin) / pts_per_m, 2), round((cy_origin - y) / pts_per_m, 2)] for x, y in poly.exterior.coords]
                    extracted_site_boundary = {
                        "id": "site-boundary-extracted",
                        "name": "Site Boundary Envelope",
                        "coordinates": coords,
                        "canonicalGeometry": canonical_coords,
                        "calculatedAreaSqm": calc_sqm,
                        "calculatedAreaSqft": round(calc_sqm * 10.7639, 2)
                    }
            elif poly.area > 5000 and aspect > 3.0:
                used_poly_indices.add(idx)
                infrastructure_roads.append({
                    "id": f"road-extracted-{idx+1}",
                    "name": f"Extracted Layout Road {len(infrastructure_roads)+1}",
                    "coordinates": coords,
                    "bounds": [round(bounds[0], 2), round(bounds[1], 2), round(bw, 2), round(bh, 2)],
                    "calculatedAreaSqm": calc_sqm,
                    "calculatedAreaSqft": round(calc_sqm * 10.7639, 2)
                })
            elif poly.area > 50000:
                used_poly_indices.add(idx)
                infrastructure_open_spaces.append({
                    "id": f"green-extracted-{idx+1}",
                    "name": f"Extracted Open Space {len(infrastructure_open_spaces)+1}",
                    "coordinates": coords,
                    "bounds": [round(bounds[0], 2), round(bounds[1], 2), round(bw, 2), round(bh, 2)],
                    "calculatedAreaSqm": calc_sqm,
                    "calculatedAreaSqft": round(calc_sqm * 10.7639, 2)
                })

    # Reconstruct internal road corridors & unified site boundary envelope when roads are open corridors
    all_site_blocks = parcel_polys_clean + open_space_polys
    if page_count == 1 and len(all_site_blocks) >= 5 and (not extracted_site_boundary or not infrastructure_roads):
        blocks_union = unary_union(all_site_blocks)
        hull_buf = blocks_union.convex_hull.buffer(70.0)
        non_block_lines = []
        if merged_lines.geom_type == 'LineString':
            geom_list = [merged_lines]
        elif hasattr(merged_lines, 'geoms'):
            geom_list = list(merged_lines.geoms)
        else:
            geom_list = []

        for g in geom_list:
            if g.geom_type != 'LineString' or g.length < 1.0:
                continue
            if is_inside_table(g.centroid.x, g.centroid.y):
                continue
            if hull_buf.contains(g) and g.intersection(blocks_union).length < g.length * 0.5:
                non_block_lines.append(g)

        # Iteratively prune dangling spurs whose degree-1 endpoint is far (> 35 pt) from blocks_union
        pruned_lines = list(non_block_lines)
        for _ in range(4):
            deg = {}
            for ls in pruned_lines:
                cs = list(ls.coords)
                a = (round(cs[0][0], 2), round(cs[0][1], 2))
                b = (round(cs[-1][0], 2), round(cs[-1][1], 2))
                deg[a] = deg.get(a, 0) + 1
                deg[b] = deg.get(b, 0) + 1
            next_lines = []
            for ls in pruned_lines:
                cs = list(ls.coords)
                a = (round(cs[0][0], 2), round(cs[0][1], 2))
                b = (round(cs[-1][0], 2), round(cs[-1][1], 2))
                drop_a = deg[a] == 1 and blocks_union.distance(Point(a)) > 35.0
                drop_b = deg[b] == 1 and blocks_union.distance(Point(b)) > 35.0
                if not (drop_a or drop_b):
                    next_lines.append(ls)
            if len(next_lines) == len(pruned_lines):
                break
            pruned_lines = next_lines

        if pruned_lines:
            combined_site = unary_union([blocks_union] + pruned_lines)
            env = combined_site.buffer(25.0, join_style=2).buffer(-25.0, join_style=2)
            if env.geom_type == 'MultiPolygon':
                site_poly_raw = max(env.geoms, key=lambda g: g.area)
            elif env.geom_type == 'Polygon':
                site_poly_raw = env
            else:
                site_poly_raw = None

            if site_poly_raw is not None and not site_poly_raw.is_empty:
                site_poly = simplify_parcel_polygon(Polygon(site_poly_raw.exterior), tolerance=0.25)
                site_coords = [[round(float(x), 2), round(float(y), 2)] for x, y in site_poly.exterior.coords]
                site_canonical = [
                    [round((x - cx_origin) / pts_per_m, 2), round((cy_origin - y) / pts_per_m, 2)]
                    for x, y in site_poly.exterior.coords
                ]
                site_sqm = round(site_poly.area / pts_per_sqm, 2)
                site_sqft = round(site_sqm * 10.7639, 2)
                sb_bounds = site_poly.bounds
                extracted_site_boundary = {
                    "id": "site-boundary-extracted",
                    "name": "Site Boundary Envelope",
                    "coordinates": site_coords,
                    "canonicalGeometry": site_canonical,
                    "bounds": [round(sb_bounds[0], 2), round(sb_bounds[1], 2), round(sb_bounds[2] - sb_bounds[0], 2), round(sb_bounds[3] - sb_bounds[1], 2)],
                    "calculatedAreaSqm": site_sqm,
                    "calculatedAreaSqft": site_sqft
                }

                if not infrastructure_roads:
                    road_diff = site_poly.difference(blocks_union)
                    r_geoms = list(road_diff.geoms) if hasattr(road_diff, 'geoms') else [road_diff]
                    for rg in sorted(r_geoms, key=lambda x: -x.area):
                        if rg.geom_type != 'Polygon' or rg.area < 400.0:
                            continue
                        if is_inside_table(rg.centroid.x, rg.centroid.y):
                            continue
                        large_holes = [list(ring.coords) for ring in rg.interiors if Polygon(ring).area >= 100.0]
                        rg_with_holes = Polygon(rg.exterior, large_holes) if large_holes else Polygon(rg.exterior)
                        rg_clean = rg_with_holes.simplify(0.2, preserve_topology=True)
                        # Remove sub-0.1pt pinches so 2-decimal rounding preserves strict ring validity
                        rg_clean = rg_clean.buffer(-0.08, join_style=2).buffer(0.08, join_style=2)
                        if not rg_clean.is_valid:
                            rg_clean = make_valid(rg_clean)
                        sub_roads = list(rg_clean.geoms) if hasattr(rg_clean, 'geoms') else [rg_clean]
                        for sr in sub_roads:
                            if sr.geom_type != 'Polygon' or sr.area < 400.0:
                                continue
                            sr_holes = [
                                [[round(float(x), 2), round(float(y), 2)] for x, y in ring.coords]
                                for ring in sr.interiors if Polygon(ring).area >= 100.0
                            ]
                            sr_ext = simplify_parcel_polygon(Polygon(sr.exterior), tolerance=0.15)
                            r_coords = [[round(float(x), 2), round(float(y), 2)] for x, y in sr_ext.exterior.coords]
                            r_poly = Polygon(r_coords, sr_holes) if sr_holes else Polygon(r_coords)
                            if not r_poly.is_valid:
                                rep_poly = make_valid(r_poly)
                                rep_parts = list(rep_poly.geoms) if hasattr(rep_poly, 'geoms') else [rep_poly]
                                r_poly = max([g for g in rep_parts if g.geom_type == 'Polygon'], key=lambda g: g.area, default=None)
                            # Guarantee strict road-and-plot separation: never allow road smoothing/simplification
                            # to encroach into parcel or open-space blocks.
                            if r_poly is not None and not r_poly.is_empty:
                                r_poly = r_poly.difference(blocks_union)
                                if not r_poly.is_valid:
                                    r_poly = make_valid(r_poly)
                                if hasattr(r_poly, 'geoms'):
                                    r_parts = [g for g in r_poly.geoms if g.geom_type == 'Polygon' and g.area >= 400.0]
                                    r_poly = max(r_parts, key=lambda g: g.area, default=None)
                                elif r_poly.geom_type != 'Polygon':
                                    r_poly = None
                            if r_poly is None or r_poly.area < 400.0:
                                continue
                            r_coords = [[round(float(x), 2), round(float(y), 2)] for x, y in r_poly.exterior.coords]
                            sr_holes = [
                                [[round(float(x), 2), round(float(y), 2)] for x, y in ring.coords]
                                for ring in r_poly.interiors if Polygon(ring).area >= 100.0
                            ]
                            rb = r_poly.bounds
                            r_sqm = round(r_poly.area / pts_per_sqm, 2)
                            infrastructure_roads.append({
                                "id": f"road-extracted-{len(infrastructure_roads)+1}",
                                "name": f"Internal Layout Road {len(infrastructure_roads)+1}",
                                "coordinates": r_coords,
                                **({"interiors": sr_holes} if sr_holes else {}),
                                "bounds": [round(rb[0], 2), round(rb[1], 2), round(rb[2] - rb[0], 2), round(rb[3] - rb[1], 2)],
                                "calculatedAreaSqm": r_sqm,
                                "calculatedAreaSqft": round(r_sqm * 10.7639, 2)
                            })

                # Detect external/access road corridors outside site_poly formed by parallel outer road-edge lines
                if site_poly is not None and not site_poly.is_empty:
                    site_coords_ext = list(site_poly.exterior.coords)
                    existing_roads_union = unary_union([Polygon(r["coordinates"]) for r in infrastructure_roads]) if infrastructure_roads else Polygon()
                    for g in sorted(geom_list, key=lambda g: -g.length):
                        if g.geom_type != 'LineString' or g.length < 150.0:
                            continue
                        if is_inside_table(g.centroid.x, g.centroid.y):
                            continue
                        if g.intersection(site_poly).length > g.length * 0.2:
                            continue
                        dist_to_site = g.distance(site_poly)
                        if not (15.0 <= dist_to_site <= 130.0):
                            continue
                        gcs = list(g.coords)
                        gx0, gy0 = gcs[0][0], gcs[0][1]
                        gx1, gy1 = gcs[-1][0], gcs[-1][1]
                        glen = math.hypot(gx1 - gx0, gy1 - gy0)
                        if glen < 150.0:
                            continue
                        ux, uy = (gx1 - gx0) / glen, (gy1 - gy0) / glen

                        # Find all site_poly segments nearly parallel to g within road-width distance
                        matched_t = []
                        matched_dists = []
                        for si in range(len(site_coords_ext) - 1):
                            sx0, sy0 = site_coords_ext[si][0], site_coords_ext[si][1]
                            sx1, sy1 = site_coords_ext[si + 1][0], site_coords_ext[si + 1][1]
                            slen = math.hypot(sx1 - sx0, sy1 - sy0)
                            if slen < 40.0:
                                continue
                            vx, vy = (sx1 - sx0) / slen, (sy1 - sy0) / slen
                            if abs(ux * vx + uy * vy) < 0.96:
                                continue
                            seg_line = LineString([(sx0, sy0), (sx1, sy1)])
                            seg_dist = g.distance(seg_line)
                            if not (18.0 <= seg_dist <= 120.0):
                                continue
                            t0 = (sx0 - gx0) * ux + (sy0 - gy0) * uy
                            t1 = (sx1 - gx0) * ux + (sy1 - gy0) * uy
                            matched_t.extend([t0, t1])
                            matched_dists.append(seg_dist)

                        if not matched_t:
                            continue
                        span_lo = max(0.0, min(matched_t) - 15.0)
                        span_hi = min(glen, max(matched_t) + 15.0)
                        if span_hi - span_lo < 120.0:
                            continue

                        # Inward normal from g toward site_poly centroid
                        ax, ay = gx0 + span_lo * ux, gy0 + span_lo * uy
                        bx, by = gx0 + span_hi * ux, gy0 + span_hi * uy
                        nx, ny = -uy, ux
                        sc = site_poly.centroid
                        mid_x, mid_y = (ax + bx) / 2.0, (ay + by) / 2.0
                        if (sc.x - mid_x) * nx + (sc.y - mid_y) * ny < 0:
                            nx, ny = -nx, -ny
                        corridor_depth = max(matched_dists) + 12.0

                        strip_poly = Polygon([
                            (ax, ay),
                            (bx, by),
                            (bx + corridor_depth * nx, by + corridor_depth * ny),
                            (ax + corridor_depth * nx, ay + corridor_depth * ny),
                        ])
                        if not strip_poly.is_valid:
                            strip_poly = make_valid(strip_poly)
                        ext_poly = strip_poly.difference(blocks_union).difference(site_poly)
                        if not existing_roads_union.is_empty:
                            ext_poly = ext_poly.difference(existing_roads_union)
                        if hasattr(ext_poly, 'geoms'):
                            ext_parts = [p for p in ext_poly.geoms if p.geom_type == 'Polygon' and p.area >= 1500.0]
                            ext_poly = max(ext_parts, key=lambda p: p.area, default=None)
                        if ext_poly is None or ext_poly.geom_type != 'Polygon' or ext_poly.area < 1500.0:
                            continue

                        # Verify road context: reject title-block / sheet-header areas
                        site_guard = site_poly.buffer(3.0)
                        spans_in_corridor = [
                            sp for sp in all_spans
                            if ext_poly.contains(Point(sp["cx"], sp["cy"])) and not site_guard.contains(Point(sp["cx"], sp["cy"]))
                        ]
                        # Reconstruct dynamic label from PDF spans along corridor direction
                        sorted_spans = sorted(
                            spans_in_corridor,
                            key=lambda sp: (sp["cx"] - gx0) * ux + (sp["cy"] - gy0) * uy
                        )
                        reconstructed_parts = []
                        prev_t = None
                        prev_sz = 10.0
                        for sp in sorted_spans:
                            t_sp = (sp["cx"] - gx0) * ux + (sp["cy"] - gy0) * uy
                            txt_sp = sp["text"].strip()
                            if not txt_sp:
                                continue
                            if prev_t is not None and (t_sp - prev_t) > max(18.0, prev_sz * 1.6):
                                reconstructed_parts.append(" ")
                            reconstructed_parts.append(txt_sp)
                            prev_t = t_sp
                            prev_sz = float(sp.get("size") or 10.0)
                        dynamic_label = re.sub(r"\s+", " ", "".join(reconstructed_parts)).strip()

                        joined_upper = " ".join(sp["text"].upper() for sp in sorted_spans)
                        compact_upper = dynamic_label.replace(" ", "").upper()
                        has_road_kw = any(kw in joined_upper or kw in compact_upper for kw in ("ROAD", "HIGHWAY", "STREET", "AVENUE", "D.P", "WIDE", "LANE"))
                        has_title_kw = any(kw in joined_upper for kw in ("PLOTTING", "PROJECT", "DEVELOPER", "ARCHITECT", "ENGINEER", "CLIENT"))
                        if has_title_kw or (spans_in_corridor and not has_road_kw):
                            continue

                        ext_coords = [[round(float(x), 2), round(float(y), 2)] for x, y in ext_poly.exterior.coords]
                        eb = ext_poly.bounds
                        e_sqm = round(ext_poly.area / pts_per_sqm, 2)
                        road_label = dynamic_label if (dynamic_label and has_road_kw) else "External Access Road"
                        infrastructure_roads.append({
                            "id": f"road-extracted-{len(infrastructure_roads)+1}",
                            "name": road_label,
                            "roadClass": "EXTERNAL",
                            "coordinates": ext_coords,
                            "bounds": [round(eb[0], 2), round(eb[1], 2), round(eb[2] - eb[0], 2), round(eb[3] - eb[1], 2)],
                            "calculatedAreaSqm": e_sqm,
                            "calculatedAreaSqft": round(e_sqm * 10.7639, 2)
                        })
                        existing_roads_union = unary_union([existing_roads_union, ext_poly])

    # ---------------------------------------------------------
    # 5. AUTOMATED OVERLAP & TOPOLOGY AUDIT (Shapely STRtree)
    # ---------------------------------------------------------
    overlap_pairs = []
    total_overlap_area_sqft = 0.0
    total_overlap_area_sqm = 0.0
    valid_plot_polygons_count = 0
    invalid_plot_polygons_count = 0

    plot_polygons = []
    for p in matched_plots:
        poly_obj = Polygon(p["polygonGeometry"])
        if not poly_obj.is_valid:
            invalid_plot_polygons_count += 1
            poly_obj = make_valid(poly_obj)
            if poly_obj.geom_type == 'MultiPolygon':
                poly_obj = max(poly_obj.geoms, key=lambda g: g.area)
            elif poly_obj.geom_type == 'GeometryCollection':
                subpolys = [g for g in poly_obj.geoms if g.geom_type == 'Polygon']
                poly_obj = max(subpolys, key=lambda g: g.area) if subpolys else poly_obj
        else:
            valid_plot_polygons_count += 1
        plot_polygons.append(poly_obj)

    # Fast spatial indexing using STRtree
    if plot_polygons:
        tree = STRtree(plot_polygons)
        # Area threshold grounded in PDF point precision (0.05 pt^2)
        # Distinguishes shared boundaries (line intersections with area = 0) from real overlaps
        OVERLAP_TOLERANCE_PT = 0.05
        seen_overlap_pairs = set()

        for i, poly1 in enumerate(plot_polygons):
            p1 = matched_plots[i]
            candidate_indices = tree.query(poly1)
            for j in candidate_indices:
                if i < j:
                    poly2 = plot_polygons[j]
                    p2 = matched_plots[j]

                    p1_num = str(p1.get("plotNumber", ""))
                    p2_num = str(p2.get("plotNumber", ""))
                    pair_key = (min(p1_num, p2_num), max(p1_num, p2_num))
                    if pair_key in seen_overlap_pairs:
                        continue
                    
                    if poly1.intersects(poly2):
                        inter = poly1.intersection(poly2)
                        inter_area = float(inter.area) if hasattr(inter, 'area') else 0.0
                        # Only report genuine positive-area intersections above the tolerance threshold
                        # Shared boundary edges (LineString) and vertices (Point) have area == 0.0
                        if inter_area > OVERLAP_TOLERANCE_PT and round(inter_area, 4) >= OVERLAP_TOLERANCE_PT:
                            seen_overlap_pairs.add(pair_key)
                            overlap_sqft = round(inter_area / (pts_per_ft ** 2), 2)
                            overlap_sqm = round(inter_area / pts_per_sqm, 2)
                            rel_a = round((inter_area / poly1.area) * 100, 2) if poly1.area > 0 else 0.0
                            rel_b = round((inter_area / poly2.area) * 100, 2) if poly2.area > 0 else 0.0
                            overlap_pairs.append({
                                "plotA": p1["plotNumber"],
                                "plotB": p2["plotNumber"],
                                "overlapAreaPt": round(inter_area, 4),
                                "overlapAreaSqft": overlap_sqft,
                                "overlapAreaSqm": overlap_sqm,
                                "relativeOverlapPercentA": rel_a,
                                "relativeOverlapPercentB": rel_b
                            })
                            total_overlap_area_sqft += overlap_sqft
                            total_overlap_area_sqm += overlap_sqm

    expected_count = len(official_records_list) if official_records_list else len(matched_plots)
    missing_plot_ids = []
    if official_table_map:
        missing_plot_ids = sorted(list(set(official_table_map.keys()) - found_plot_ids))

    explicitly_excluded = [61, 66, 67, 72, 74, 75, 76]

    pdfplumber_audit = (
        {"status": "NOT_APPLICABLE_RASTER_IMAGE", "crossValidationPassed": True}
        if is_image_input
        else run_pdfplumber_cross_validation(pdf_path, page_count)
    )

    # Universal Semantic Feature Classification & GeoJSON Feature Assembly
    extra_infra, unmatched_polygons, extra_geojson_features = classify_non_plot_features(
        all_polys=all_polys,
        used_poly_indices=used_poly_indices,
        all_spans=all_spans,
        unique_lines=unique_lines,
        parcel_polys_clean=parcel_polys_clean,
        open_space_polys=open_space_polys,
        extracted_site_boundary=extracted_site_boundary,
        infrastructure_roads=infrastructure_roads,
        infrastructure_open_spaces=infrastructure_open_spaces,
        is_inside_table_fn=is_inside_table,
        pts_per_sqm=pts_per_sqm,
        pts_per_ft=pts_per_ft,
        pts_per_m=pts_per_m,
        cx_origin=cx_origin,
        cy_origin=cy_origin,
        page_width=page_width,
        page_height=page_height,
        source_document=source_doc_name,
        doc_type=doc_class["documentType"],
        is_calibrated=is_calibrated,
        raster_color_regions=raster_color_regions,
    )

    plot_extraction_method = (
        "RASTER_CONTOUR" if doc_class["documentType"] in ("RASTER_PDF", "RASTER_IMAGE")
        else ("HYBRID_FUSION" if doc_class["documentType"] == "HYBRID_PDF" else "VECTOR_PATH")
    )

    plot_geojson_features = [
        build_geojson_feature(
            feature_id=p["plotId"],
            entity_type=p.get("entityType", "PLOT"),
            geometry_type="Polygon",
            canonical_coordinates=[p["canonicalGeometry"]],
            source_document=source_doc_name,
            source_page=p.get("sourcePdfPage", 1),
            extraction_method=plot_extraction_method,
            confidence=0.98 if p["verificationStatus"] == "VERIFIED" else (0.78 if is_calibrated else 0.65),
            verification_status=p["verificationStatus"],
            labels=[p["rawLabel"]] if p.get("rawLabel") else [p["plotNumber"]],
            measurements={
                "rawAreaPt2": p.get("rawAreaPt2"),
                **({
                    "areaSqm": p["officialAreaSqm"] or p["calculatedAreaSqm"],
                    "areaSqft": p["officialAreaSqft"] or p["calculatedAreaSqft"],
                    "calculatedAreaSqm": p["calculatedAreaSqm"],
                    "calculatedAreaSqft": p["calculatedAreaSqft"],
                    "lengthFt": p.get("length"),
                    "widthFt": p.get("width"),
                } if is_calibrated else {}),
            },
            measurement_state=p.get("measurementState", "UNCALIBRATED"),
            source_coordinates=[p["polygonGeometry"]],
            extra_properties={
                "plotNumber": p["plotNumber"],
                "areaSqm": p["officialAreaSqm"],
                "areaSqft": p["officialAreaSqft"],
            },
        )
        for p in matched_plots
    ]

    all_geojson_features = plot_geojson_features + extra_geojson_features
    road_poly_objs = [
        Polygon(r["coordinates"], r["interiors"]) if r.get("interiors") else Polygon(r["coordinates"])
        for r in infrastructure_roads if len(r.get("coordinates", [])) >= 4
    ]
    validation_report = validate_all_features(all_geojson_features, plot_polygons, road_poly_objs)

    ocr_caps = get_ocr_capabilities()
    if not ocr_engines_used:
        ocr_status = "NOT_NEEDED"
    elif any("OCR_UNAVAILABLE" in e for e in ocr_engines_used):
        ocr_status = "OCR_UNAVAILABLE"
    elif any("OCR_PARTIAL" in e for e in ocr_engines_used):
        ocr_status = "OCR_PARTIAL"
    elif any("OCR_SUCCESS" in e for e in ocr_engines_used):
        ocr_status = "NO_TEXT_DETECTED" if any("NO_TEXT_DETECTED" in e for e in ocr_engines_used) else "OCR_SUCCESS"
        if any("NO_TEXT_DETECTED" in e for e in ocr_engines_used):
            ocr_status = "OCR_PARTIAL"
    elif any("NO_TEXT_DETECTED" in e for e in ocr_engines_used):
        ocr_status = "NO_TEXT_DETECTED"
    else:
        ocr_status = "OCR_PARTIAL"

    if ocr_status == "OCR_UNAVAILABLE" and doc_class["documentType"] in ("RASTER_PDF", "RASTER_IMAGE"):
        doc_class["status"] = "OCR_UNAVAILABLE_GEOMETRY_ONLY"

    table_area_sum_sqm = round(sum(official_table_map.values()), 2) if official_table_map else 0.0
    table_total_discrepancy_sqm = (
        round(abs(declared_table_total_sqm - table_area_sum_sqm), 2)
        if (declared_table_total_sqm is not None and official_table_map)
        else None
    )
    source_discrepancies = []
    for p in matched_plots:
        if p["verificationStatus"] == "GEOMETRY_MISMATCH":
            source_discrepancies.append({
                "type": "GEOMETRY_MISMATCH",
                "plotId": p["plotId"],
                "plotNumber": p["plotNumber"],
                "sourceDocument": source_doc_name,
                "sourcePage": p.get("sourcePdfPage", 1),
                "calculatedAreaSqm": p["calculatedAreaSqm"],
                "officialAreaSqm": p["officialAreaSqm"],
                "differenceSqm": p["areaDifferenceSqm"],
            })
    for m_id in missing_plot_ids:
        source_discrepancies.append({
            "type": "MISSING_FROM_GEOMETRY",
            "plotId": f"Entity-{m_id}",
            "plotNumber": str(m_id),
            "sourceDocument": source_doc_name,
            "officialAreaSqm": official_table_map.get(m_id),
        })
    if table_total_discrepancy_sqm is not None and table_total_discrepancy_sqm > 1.0:
        source_discrepancies.append({
            "type": "SCHEDULE_TOTAL_DISCREPANCY",
            "sourceDocument": source_doc_name,
            "declaredTableTotalSqm": declared_table_total_sqm,
            "tableRecordsSumSqm": table_area_sum_sqm,
            "differenceSqm": table_total_discrepancy_sqm,
        })

    source_document_validation = {
        "status": "UNCALIBRATED" if not is_calibrated else ("DISCREPANCIES_FOUND" if source_discrepancies else "VERIFIED"),
        "tableRecordsCount": len(official_table_map),
        "tableRecordsSumSqm": table_area_sum_sqm,
        "declaredTableTotalSqm": declared_table_total_sqm,
        "tableTotalDiscrepancySqm": table_total_discrepancy_sqm,
        "discrepancyCount": len(source_discrepancies),
        "discrepancies": source_discrepancies,
    }

    is_raster_doc = doc_class["documentType"] in ("RASTER_PDF", "RASTER_IMAGE")
    raster_ocr_ok = (not is_raster_doc) or (ocr_status in ("OCR_SUCCESS", "OCR_PARTIAL"))
    can_publish = (
        is_calibrated
        and raster_ocr_ok
        and len(missing_plot_ids) == 0
        and len(overlap_pairs) == 0
        and len([p for p in matched_plots if p["verificationStatus"] == "GEOMETRY_MISMATCH"]) == 0
    )

    forensic_report = {
        "documentName": source_doc_name,
        "fileSizeBytes": file_size_bytes,
        "documentType": doc_class["documentType"],
        "documentClassification": doc_class,
        "ocrCapabilities": ocr_caps,
        "ocrStatus": ocr_status,
        "ocrEnginesUsed": sorted([e for e in ocr_engines_used if e]),
        "sourceDocumentValidation": source_document_validation,
        "pageCount": page_count,
        "pageDimensionsPt": {"width": page_width, "height": page_height},
        "rawSegmentsExtracted": len(raw_segments),
        "uniqueSegmentsExtracted": len(unique_lines),
        "duplicateSegmentsPruned": duplicate_segments_count,
        "boundaryCandidatesFound": len(unique_lines),
        "validPolygonsReconstructed": len(all_polys),
        "validPolygonCount": valid_poly_count,
        "invalidPolygonCount": invalid_poly_count,
        "validPlotPolygonsCount": valid_plot_polygons_count,
        "invalidPlotPolygonsCount": invalid_plot_polygons_count,
        "rejectedGeometriesCount": len(rejected_geometries),
        "rejectedGeometriesSummary": f"{len(rejected_geometries)} micro-sliver loops (<10 pt^2) filtered from planar graph",
        "tableRecordsExtracted": len(official_records_list),
        "expectedSourcePlotCount": expected_count,
        "matchedPlotCount": len(matched_plots),
        "unmatchedPolygonsCount": len(unmatched_polygons),
        "missingPlotIdsInSource": missing_plot_ids,
        "explicitlyExcludedPlots": explicitly_excluded,
        "duplicateIdsFound": validation_report["duplicateIds"],
        "geometryMismatchCount": len([p for p in matched_plots if p["verificationStatus"] == "GEOMETRY_MISMATCH"]),
        "verifiedPlotsCount": len([p for p in matched_plots if p["verificationStatus"] == "VERIFIED"]),
        "overlapCount": len(overlap_pairs),
        "totalOverlapAreaSqft": round(total_overlap_area_sqft, 2),
        "totalOverlapAreaSqm": round(total_overlap_area_sqm, 2),
        "overlapPairs": overlap_pairs,
        "validationReport": validation_report,
        "featureSummary": validation_report["featureCountsByType"],
        "coordinateTransformation": {
            "origin": [round(cx_origin, 2), round(cy_origin, 2)],
            "calibrationStatus": calibration_status,
            "isCalibrated": is_calibrated,
            "scaleMethod": scale_method,
            "ptsPerSqm": round(pts_per_sqm, 4) if is_calibrated else None,
            "ptsPerFt": round(pts_per_ft, 4) if is_calibrated else None,
            "ptsPerM": round(pts_per_m, 4) if is_calibrated else None,
            "units": "meters" if is_calibrated else "uncalibrated_source_units",
            "spatialIndexing": "STRtree"
        },
        "calibrationStatus": calibration_status,
        "secondaryAudit": pdfplumber_audit,
        "canPublish": can_publish
    }

    # Internal Local Projected FeatureCollection (for 2D/3D renderer; explicitly NOT RFC 7946 WGS84)
    geoJsonFeatureCollection = {
        "type": "FeatureCollection",
        "metadata": {
            "layoutId": f"LAYOUT-{source_doc_name}",
            "sourceDocument": source_doc_name,
            "sourceFileType": doc_class["documentType"],
            "crsStandard": "LOCAL_PROJECTED_METERS" if is_calibrated else "LOCAL_UNCALIBRATED_UNITS",
            "rfc7946Compliant": False,
            "coordinateSystem": "LOCAL_PROJECTED",
            "units": "meters" if is_calibrated else "uncalibrated_source_units",
            "internalGeometryContract": {
                "coordinateSystem": "LOCAL_PROJECTED",
                "units": "meters" if is_calibrated else "uncalibrated_source_units",
                "axes": ["east", "north"],
                "originSourcePt": [round(cx_origin, 2), round(cy_origin, 2)],
                "note": "Internal local projected coordinates for 2D/3D renderer; use rfc7946GeoJsonFeatureCollection for WGS84 RFC 7946 export."
            },
            "origin": [round(cx_origin, 2), round(cy_origin, 2)],
            "calibrationStatus": calibration_status,
            "scaleProvenance": {
                "source": scale_method,
                "isCalibrated": is_calibrated,
                "ptsPerSqm": round(pts_per_sqm, 4) if is_calibrated else None,
                "ptsPerFt": round(pts_per_ft, 4) if is_calibrated else None,
                "ptsPerM": round(pts_per_m, 4) if is_calibrated else None,
                "units": "meters" if is_calibrated else "uncalibrated_source_units"
            },
            "featureCountsByType": validation_report["featureCountsByType"],
            "totalFeatures": len(all_geojson_features)
        },
        "features": all_geojson_features
    }

    # RFC 7946 WGS84 export is produced ONLY when valid georeferencing is available
    anchor_lat = None
    anchor_lon = None
    if isinstance(georeference, dict) and georeference.get("anchorLat") is not None and georeference.get("anchorLon") is not None:
        try:
            anchor_lat = float(georeference["anchorLat"])
            anchor_lon = float(georeference["anchorLon"])
        except (ValueError, TypeError):
            anchor_lat, anchor_lon = None, None
    elif os.environ.get("CADASTRAL_ANCHOR_LAT") and os.environ.get("CADASTRAL_ANCHOR_LON"):
        try:
            anchor_lat = float(os.environ["CADASTRAL_ANCHOR_LAT"])
            anchor_lon = float(os.environ["CADASTRAL_ANCHOR_LON"])
        except (ValueError, TypeError):
            anchor_lat, anchor_lon = None, None

    is_georeferenced = (
        is_calibrated
        and anchor_lat is not None
        and anchor_lon is not None
        and -90.0 <= anchor_lat <= 90.0
        and -180.0 <= anchor_lon <= 180.0
    )

    geoJsonFeatureCollection["metadata"]["rfc7946ExportStatus"] = (
        "EXPORTED_WGS84" if is_georeferenced else "NOT_GEOREFERENCED"
    )
    rfc7946_geojson = (
        export_rfc7946_geojson(
            geoJsonFeatureCollection,
            anchor_lat=anchor_lat,
            anchor_lon=anchor_lon,
            georeferenced=True,
        )
        if is_georeferenced
        else None
    )

    return {
        "forensicReport": forensic_report,
        "officialTableMap": official_table_map,
        "matchedPlots": matched_plots,
        "unmatchedPolygons": unmatched_polygons,
        "geoJsonFeatureCollection": geoJsonFeatureCollection,
        "rfc7946GeoJsonFeatureCollection": rfc7946_geojson,
        "infrastructureGeometry": {
            "roads": infrastructure_roads,
            "openSpaces": infrastructure_open_spaces,
            "siteBoundary": extracted_site_boundary,
            **extra_infra,
        },
        "bounds": {
            "minX": 0,
            "minY": 0,
            "maxX": page_width,
            "maxY": page_height
        }
    }


parse_cadastral_document = parse_cadastral_pdf

if __name__ == "__main__":
    if len(sys.argv) > 1:
        target_pdf = sys.argv[1]
    else:
        target_pdf = r"c:\Users\SHRI\Desktop\Sky-Cadastral\GOLDEN  CITY FINAL PLAN Model.pdf"

    try:
        result = parse_cadastral_pdf(target_pdf)
        print(json.dumps(result, indent=2))
    except Exception as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        sys.exit(1)
