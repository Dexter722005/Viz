# Viz Assignment — CAD vs. Real Part Inspection

## Contents
- [detect_parts.py](file:///c:/Users/shres/Desktop/Projects/Viz/detect_parts.py): Working Python solution for **Problem Statement 1** (part presence/absence detection and side-by-side visualization).
- [ARCHITECTURE.md](file:///c:/Users/shres/Desktop/Projects/Viz/ARCHITECTURE.md): High-level 5-stage metrology architecture for **Problem Statement 2** (location & dimension verification).
- `outputs/`: Generated side-by-side output screenshots (`result_*.png`) and per-part diagnostic JSON reports (`result_*.json`).

---

## Quick Start

Requires Python 3 with `numpy` and `Pillow`:

```bash
# Run all 5 test cases in the workspace
python detect_parts.py --all

# Or run a single custom case
python detect_parts.py \
  --real BG_00_TestImage.png \
  --cad FG_00.png \
  --mask Mask_00_00.bmp \
  --json 0000.json \
  --out outputs/custom_result.png
```

---

## Results Summary (All 5 Test Cases)

| Test Case | Real Image | Present (Green) | Absent (Red) | Occluded | Output Screenshot |
| :--- | :--- | :---: | :---: | :---: | :--- |
| TC1 Baseline | `BG_00.png` | 29 | 0 | 3 | `outputs/result_TC1_BG_00.png` |
| TC1 Missing Top-Right | `BG_00_TestImage.png` | 24 | 5 (`large_washer_1`, `hex nut ...1.021`, + 3 adjacent edge fragments) | 3 | `outputs/result_TC1_TestImage.png` |
| TC1 Restored Top-Right | `BG_00_TestImage2.png` | 29 | 0 | 3 | `outputs/result_TC1_TestImage2.png` |
| TC1 Corrupted Top-Left | `BG_00_TestImage3.png` | 28 | 1 (`hex nut ...1.017`) | 3 | `outputs/result_TC1_TestImage3.png` |
| TC2 Missing Top Bolts | `TestCase2/BG_00.png` | 19 | 3 (`Bolts_M8_1`, `Bolts_M8_2`, `Nuts_M8_3`) | 10 | `outputs/result_TC2_BG_00.png` |
