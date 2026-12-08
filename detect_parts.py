"""
Part Presence Detection & Visualization (Problem Statement 1)

Compares a Real image against a pre-aligned CAD render, a stencil Mask, and a
JSON part-name mapping to classify every part in the CAD assembly as:
  - PRESENT  (highlighted in green on both Real and CAD images)
  - ABSENT   (highlighted in red on both Real and CAD images)
  - OCCLUDED (0 pixels in the camera-view mask; listed in summary)

Usage:
  python detect_parts.py --real BG_00_TestImage.png --cad FG_00.png --mask Mask_00_00.bmp --json 0000.json --out output_TestImage.png
  python detect_parts.py --all   # runs all 5 test cases in the repo
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def compute_gradient_magnitude(gray: np.ndarray) -> np.ndarray:
    """Compute central-difference gradient magnitude for a 2D float32 image."""
    gx = np.zeros_like(gray, dtype=np.float32)
    gy = np.zeros_like(gray, dtype=np.float32)
    gx[:, 1:-1] = (gray[:, 2:] - gray[:, :-2]) * 0.5
    gy[1:-1, :] = (gray[2:, :] - gray[:-2, :]) * 0.5
    return np.hypot(gx, gy)


def boundary_ring(mask_bool: np.ndarray, radius: int = 3) -> np.ndarray:
    """Return a boolean ring around the silhouette of mask_bool."""
    h, w = mask_bool.shape
    dilated = mask_bool.copy()
    eroded = mask_bool.copy()
    for _ in range(radius):
        d = dilated.copy()
        d[1:, :] |= dilated[:-1, :]
        d[:-1, :] |= dilated[1:, :]
        d[:, 1:] |= dilated[:, :-1]
        d[:, :-1] |= dilated[:, 1:]
        dilated = d

        e = eroded.copy()
        e[1:, :] &= eroded[:-1, :]
        e[:-1, :] &= eroded[1:, :]
        e[:, 1:] &= eroded[:, :-1]
        e[:, :-1] &= eroded[:, 1:]
        eroded = e
    return dilated & (~eroded)


def classify_part(
    sv: int,
    name: str,
    mask: np.ndarray,
    real_gray: np.ndarray,
    real_gm: np.ndarray,
    cad_gm: np.ndarray,
) -> dict:
    """Classify a single part as OCCLUDED, PRESENT, or ABSENT with diagnostics."""
    part_mask = mask == sv
    px_count = int(np.count_nonzero(part_mask))

    if px_count == 0:
        return {
            "stencil_value": sv,
            "name": name,
            "status": "OCCLUDED",
            "pixels": 0,
            "bbox": None,
            "metrics": {},
        }

    ys, xs = np.where(part_mask)
    y0, y1 = int(ys.min()), int(ys.max())
    x0, x1 = int(xs.min()), int(xs.max())

    # Crop to bounding box with small padding for fast morphology
    pad = 5
    cy0, cy1 = max(0, y0 - pad), min(mask.shape[0], y1 + pad + 1)
    cx0, cx1 = max(0, x0 - pad), min(mask.shape[1], x1 + pad + 1)
    sub_mask = part_mask[cy0:cy1, cx0:cx1]
    sub_real = real_gray[cy0:cy1, cx0:cx1]
    sub_rgm = real_gm[cy0:cy1, cx0:cx1]
    sub_cgm = cad_gm[cy0:cy1, cx0:cx1]

    vals = sub_real[sub_mask]
    gvals = sub_rgm[sub_mask]

    std_val = float(vals.std())
    mad_val = float(np.median(np.abs(vals - np.median(vals))))
    dyn_range = float(np.percentile(vals, 95) - np.percentile(vals, 5))
    mean_gm = float(gvals.mean())
    flat_frac = float(np.mean(gvals < 1.0))

    ring = boundary_ring(sub_mask, radius=3)
    ring_gm = float(sub_rgm[ring].mean()) if np.any(ring) else mean_gm
    cad_ring_gm = float(sub_cgm[ring].mean()) if np.any(ring) else float(sub_cgm[sub_mask].mean())

    # Classification logic:
    # 1. Large structural plates (e.g. box, side cover) naturally have smooth interiors,
    #    so verify their presence via boundary silhouette edges + non-zero dynamic range.
    if px_count >= 100_000:
        present = (ring_gm >= 1.0) and (dyn_range >= 15.0)
    else:
        # 2. Fasteners / washers / nuts / small components:
        #    - Painted-over flat regions have near-zero MAD (< 1.5) or near-zero gradient (< 0.3).
        #    - Empty holes / missing fasteners have low dynamic range (< 45) AND low std (< 16).
        #    - Corrupted/scribbled regions over flat paint have high flat_frac (> 0.78) & low MAD (< 1.5).
        is_flat_patch = (mad_val < 1.5) or (mean_gm < 0.3) or (flat_frac > 0.78 and dyn_range < 45.0)
        is_empty_hole = (dyn_range < 45.0) and (std_val < 16.0)
        present = not (is_flat_patch or is_empty_hole)

    return {
        "stencil_value": sv,
        "name": name,
        "status": "PRESENT" if present else "ABSENT",
        "pixels": px_count,
        "bbox": (x0, y0, x1, y1),
        "metrics": {
            "std": round(std_val, 2),
            "mad": round(mad_val, 2),
            "dyn_range": round(dyn_range, 2),
            "mean_gm": round(mean_gm, 2),
            "flat_frac": round(flat_frac, 2),
            "ring_gm": round(ring_gm, 2),
            "cad_ring_gm": round(cad_ring_gm, 2),
        },
    }


def load_font(size: int):
    """Load a readable TrueType font if available, else default."""
    candidates = [
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                pass
    return ImageFont.load_default()


def render_visualization(
    real_img: Image.Image,
    cad_img: Image.Image,
    mask: np.ndarray,
    results: list,
    title: str,
    out_path: str,
) -> None:
    """Create a side-by-side Real vs CAD annotated image highlighting Present/Absent parts."""
    real_rgba = real_img.convert("RGBA")
    cad_rgba = cad_img.convert("RGBA")

    w, h = real_rgba.size
    overlay_real = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    overlay_cad = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    real_ov_arr = np.zeros((h, w, 4), dtype=np.uint8)
    cad_ov_arr = np.zeros((h, w, 4), dtype=np.uint8)

    present_parts = [r for r in results if r["status"] == "PRESENT"]
    absent_parts = [r for r in results if r["status"] == "ABSENT"]
    occluded_parts = [r for r in results if r["status"] == "OCCLUDED"]

    # Fill translucent masks and draw crisp silhouette contours: Green for PRESENT, Red for ABSENT
    # Skip huge structural plates (>100k px) from solid fill so small parts remain crisp;
    # draw their silhouette contour instead.
    for r in present_parts:
        m = mask == r["stencil_value"]
        if r["pixels"] < 100_000:
            real_ov_arr[m] = (0, 220, 90, 80)
            cad_ov_arr[m] = (0, 220, 90, 80)
        ys, xs = np.where(m)
        y0, y1 = max(0, int(ys.min()) - 4), min(h, int(ys.max()) + 5)
        x0, x1 = max(0, int(xs.min()) - 4), min(w, int(xs.max()) + 5)
        ring = boundary_ring(m[y0:y1, x0:x1], radius=2)
        real_ov_arr[y0:y1, x0:x1][ring] = (0, 235, 95, 230)
        cad_ov_arr[y0:y1, x0:x1][ring] = (0, 235, 95, 230)

    for r in absent_parts:
        m = mask == r["stencil_value"]
        real_ov_arr[m] = (255, 40, 40, 125)
        cad_ov_arr[m] = (255, 40, 40, 125)
        ys, xs = np.where(m)
        y0, y1 = max(0, int(ys.min()) - 6), min(h, int(ys.max()) + 7)
        x0, x1 = max(0, int(xs.min()) - 6), min(w, int(xs.max()) + 7)
        ring = boundary_ring(m[y0:y1, x0:x1], radius=4)
        real_ov_arr[y0:y1, x0:x1][ring] = (255, 40, 40, 255)
        cad_ov_arr[y0:y1, x0:x1][ring] = (255, 40, 40, 255)

    overlay_real = Image.fromarray(real_ov_arr, mode="RGBA")
    overlay_cad = Image.fromarray(cad_ov_arr, mode="RGBA")

    real_comp = Image.alpha_composite(real_rgba, overlay_real)
    cad_comp = Image.alpha_composite(cad_rgba, overlay_cad)

    draw_real = ImageDraw.Draw(real_comp)
    draw_cad = ImageDraw.Draw(cad_comp)
    font_label = load_font(max(24, w // 110))

    # Place ABSENT labels cleanly above the median cluster of each absent part
    for idx, r in enumerate(absent_parts):
        m = mask == r["stencil_value"]
        ys, xs = np.where(m)
        if len(xs) == 0:
            continue
        anchor_x = int(np.median(xs))
        near = np.abs(xs - anchor_x) < max(60, w // 40)
        anchor_y = int(ys[near].min()) if np.any(near) else int(ys.min())

        label = f"ABSENT: {r['name']}"
        tx = max(10, min(w - 450, anchor_x - 80))
        ty = max(6, anchor_y - max(38, w // 75) - (idx % 3) * 32)
        for d in (draw_real, draw_cad):
            tb = d.textbbox((tx, ty), label, font=font_label)
            d.rectangle([tb[0] - 5, tb[1] - 3, tb[2] + 5, tb[3] + 3], fill=(200, 20, 20, 230))
            d.text((tx, ty), label, fill=(255, 255, 255, 255), font=font_label)

    # Combine side-by-side with a header banner
    banner_h = max(130, h // 16)
    canvas = Image.new("RGB", (w * 2 + 20, h + banner_h), (24, 26, 32))
    canvas.paste(real_comp.convert("RGB"), (0, banner_h))
    canvas.paste(cad_comp.convert("RGB"), (w + 20, banner_h))

    draw = ImageDraw.Draw(canvas)
    font_title = load_font(max(36, w // 70))
    font_sub = load_font(max(24, w // 105))

    summary = (
        f"{title}   |   Present: {len(present_parts)} (Green)   |   "
        f"Absent: {len(absent_parts)} (Red)   |   Occluded: {len(occluded_parts)}"
    )
    draw.text((30, 18), summary, fill=(245, 247, 250), font=font_title)

    absent_names = ", ".join(r["name"] for r in absent_parts) if absent_parts else "None (All visible parts present)"
    sub_text = f"Left: Real Image   |   Right: CAD Render   |   Missing Parts: {absent_names}"
    sub_color = (255, 110, 110) if absent_parts else (100, 235, 140)
    draw.text((30, 28 + max(42, w // 60)), sub_text, fill=sub_color, font=font_sub)

    # Resize down to ~1920px wide for fast viewing/upload while preserving sharp labels
    target_w = 2400
    if canvas.width > target_w:
        scale = target_w / canvas.width
        canvas = canvas.resize((target_w, int(canvas.height * scale)), Image.Resampling.LANCZOS)

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    canvas.save(out_path, quality=95)


def run_case(real_path: str, cad_path: str, mask_path: str, json_path: str, out_path: str, json_out_path: str | None = None) -> dict:
    with open(json_path, "r", encoding="utf-8") as f:
        mapping_raw = json.load(f)
    part_list = next(iter(mapping_raw.values()))

    real_img = Image.open(real_path)
    cad_img = Image.open(cad_path)
    mask_raw = np.array(Image.open(mask_path))
    mask_arr = mask_raw[:, :, 0] if mask_raw.ndim == 3 else mask_raw

    real_gray = np.array(real_img.convert("L"), dtype=np.float32)
    cad_gray = np.array(cad_img.convert("L"), dtype=np.float32)
    real_gm = compute_gradient_magnitude(real_gray)
    cad_gm = compute_gradient_magnitude(cad_gray)

    results = []
    for item in part_list:
        res = classify_part(
            sv=item["StencilValue"],
            name=item["Name"],
            mask=mask_arr,
            real_gray=real_gray,
            real_gm=real_gm,
            cad_gm=cad_gm,
        )
        results.append(res)

    title = Path(real_path).as_posix()
    render_visualization(real_img, cad_img, mask_arr, results, title, out_path)

    present = [r["name"] for r in results if r["status"] == "PRESENT"]
    absent = [r["name"] for r in results if r["status"] == "ABSENT"]
    occluded = [r["name"] for r in results if r["status"] == "OCCLUDED"]

    report = {
        "real_image": real_path,
        "cad_image": cad_path,
        "mask_image": mask_path,
        "output_image": out_path,
        "counts": {
            "total_in_json": len(results),
            "present": len(present),
            "absent": len(absent),
            "occluded": len(occluded),
        },
        "absent_parts": absent,
        "occluded_parts": occluded,
        "parts": results,
    }

    if json_out_path:
        with open(json_out_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)

    print(f"[{title}] Present={len(present)}, Absent={len(absent)} {absent}, Occluded={len(occluded)} -> {out_path}")
    return report


def main():
    parser = argparse.ArgumentParser(description="Detect present/absent CAD parts in a real image.")
    parser.add_argument("--real", help="Path to Real image")
    parser.add_argument("--cad", help="Path to CAD image")
    parser.add_argument("--mask", help="Path to Mask image")
    parser.add_argument("--json", help="Path to PartNamesToPixelMap JSON")
    parser.add_argument("--out", default="output.png", help="Output visualization image path")
    parser.add_argument("--json-out", default=None, help="Optional output JSON report path")
    parser.add_argument("--all", action="store_true", help="Run all 5 test cases in the workspace")
    args = parser.parse_args()

    if args.all:
        os.makedirs("outputs", exist_ok=True)
        cases = [
            ("BG_00.png", "FG_00.png", "Mask_00_00.bmp", "0000.json", "outputs/result_TC1_BG_00.png", "outputs/result_TC1_BG_00.json"),
            ("BG_00_TestImage.png", "FG_00.png", "Mask_00_00.bmp", "0000.json", "outputs/result_TC1_TestImage.png", "outputs/result_TC1_TestImage.json"),
            ("BG_00_TestImage2.png", "FG_00.png", "Mask_00_00.bmp", "0000.json", "outputs/result_TC1_TestImage2.png", "outputs/result_TC1_TestImage2.json"),
            ("BG_00_TestImage3.png", "FG_00.png", "Mask_00_00.bmp", "0000.json", "outputs/result_TC1_TestImage3.png", "outputs/result_TC1_TestImage3.json"),
            ("TestCase2/BG_00.png", "TestCase2/FG_00.png", "TestCase2/Mask_00_00.bmp", "TestCase2/0000.json", "outputs/result_TC2_BG_00.png", "outputs/result_TC2_BG_00.json"),
        ]
        for real_p, cad_p, mask_p, json_p, out_p, jout_p in cases:
            run_case(real_p, cad_p, mask_p, json_p, out_p, jout_p)
    else:
        if not all([args.real, args.cad, args.mask, args.json]):
            parser.error("Provide --real, --cad, --mask, and --json, or use --all.")
        run_case(args.real, args.cad, args.mask, args.json, args.out, args.json_out)


if __name__ == "__main__":
    main()
