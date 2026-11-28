import os
import sys
import pymupdf
from PIL import Image, ImageDraw, ImageFont

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import cadastral_extractor

OUTPUT_DIR = os.path.join(PROJECT_ROOT, "test_output", "overlays")
os.makedirs(OUTPUT_DIR, exist_ok=True)


def generate_overlay(pdf_path, output_prefix):
    print(f"Generating visual overlays for: {os.path.basename(pdf_path)}...")
    doc = pymupdf.open(pdf_path)
    res = cadastral_extractor.parse_cadastral_pdf(pdf_path)
    plots = res.get("matchedPlots", [])
    rep = res.get("forensicReport", {})
    overlaps = rep.get("overlapPairs", [])

    scale_dpi = 150.0
    scale_factor = scale_dpi / 72.0  # PDF points are 72 per inch

    for page_idx in range(len(doc)):
        page = doc[page_idx]
        pix = page.get_pixmap(dpi=int(scale_dpi))
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples).convert("RGBA")
        
        # Transparent overlay layer
        overlay = Image.new("RGBA", img.size, (255, 255, 255, 0))
        draw = ImageDraw.Draw(overlay)

        page_height = float(page.rect.height)
        # Note: in multi-page extraction, plot polygon coords had page_y_offset added.
        # To project back to the local page image, compute offset for this page:
        # In our stacking: page_y_offset for page_idx
        # Let's compute local page offset:
        page_y_offset = 0.0
        for i in range(page_idx):
            page_y_offset += float(doc[i].rect.height) + 50.0

        page_plots = [p for p in plots if p.get("sourcePdfPage", 1) == page_idx + 1]

        for p in page_plots:
            coords = p.get("polygonGeometry", [])
            if len(coords) < 3:
                continue

            # Scale to pixmap coordinates:
            # coords[x, y] in document pts -> convert y to page-local by subtracting page_y_offset
            pts = [(x * scale_factor, (y - page_y_offset) * scale_factor) for x, y in coords]

            status = p.get("verificationStatus", "VERIFIED")
            entity_type = p.get("entityType", "PLOT")

            if entity_type == "OPEN_SPACE":
                fill_color = (41, 121, 255, 45)      # Soft Blue
                outline_color = (41, 121, 255, 230)
            elif status == "VERIFIED":
                fill_color = (0, 200, 83, 40)        # Soft Green
                outline_color = (0, 200, 83, 230)
            else:
                fill_color = (255, 145, 0, 45)       # Amber Mismatch
                outline_color = (255, 145, 0, 230)

            draw.polygon(pts, fill=fill_color, outline=outline_color, width=2)

            # Draw Label
            lc = p.get("labelCenter", [0, 0])
            lx = lc[0] * scale_factor
            ly = (lc[1] - page_y_offset) * scale_factor

            pnum = str(p.get("plotNumber", ""))
            # Draw label badge
            badge_r = 10 * scale_factor
            draw.ellipse(
                [(lx - badge_r, ly - badge_r), (lx + badge_r, ly + badge_r)],
                fill=(255, 255, 255, 210),
                outline=outline_color,
                width=1
            )
            draw.text((lx - 5, ly - 5), pnum, fill=(0, 0, 0, 255))

        # Merge base image with overlay
        final_img = Image.alpha_composite(img, overlay).convert("RGB")
        out_filename = f"{output_prefix}_page_{page_idx + 1}_overlay.png"
        out_path = os.path.join(OUTPUT_DIR, out_filename)
        final_img.save(out_path, format="PNG")
        print(f"  Saved visual overlay: {out_path} ({final_img.width}x{final_img.height})")


if __name__ == "__main__":
    targets = [
        ("reference_77_plots.pdf", "golden_city"),
        ("sample_cadastral_layout.pdf", "sample_layout"),
        ("master_cadastral_layout_30plots.pdf", "master_30plots")
    ]

    for pdf_name, prefix in targets:
        full_path = os.path.join(PROJECT_ROOT, pdf_name)
        if os.path.exists(full_path):
            generate_overlay(full_path, prefix)
