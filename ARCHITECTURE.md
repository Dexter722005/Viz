# Problem Statement 2: High-Level Architecture for Location & Dimension Verification

## Overview

In Problem Statement 1, the CAD render (`FG_00.png`) and stencil mask (`Mask_00_00.bmp`) are pre-aligned to the real image (`BG_00.png`), and we only verify **part presence**.

To verify **correct location** and **correct dimensions** in a production setting—where the real camera may be at an arbitrary viewpoint, distance, or lighting condition—we extend the pipeline into a **5-stage 3D-to-2D CAD-grounded metrology architecture**.

---

## System Architecture

```mermaid
flowchart TD
    A["Inputs: Real Photo + 3D CAD Assembly + Camera Intrinsics (K)"] --> B["Stage 1: 6-DoF Pose Registration"]
    B --> C["Stage 2: Dynamic CAD Render & Z-Buffer Stencil Mask"]
    A --> D["Stage 3: Real-Image Instance Segmentation"]
    C --> D
    C --> E["Stage 4: Geometric Metrology (Location & Dimensions)"]
    D --> E
    E --> F["Stage 5: Tolerance Decision Engine & Visual Report"]
```

---

## Stage-by-Stage Design

### Stage 1: Camera Calibration & 6-DoF Pose Registration
- **Camera Intrinsics:** Calibrate focal length, principal point, and lens distortion (`K, D`) once per camera setup (e.g., checkerboard calibration) so pixel measurements can be converted into physical units (millimeters).
- **6-DoF Pose Estimation:** Estimate the rigid transform `[R | t]` between the 3D CAD assembly and the real camera:
  - *RGB-only:* Keypoint/feature matching (e.g., SuperPoint/LightGlue or CAD edge-template matching) followed by **PnP + RANSAC** on prominent structural corners/holes (like the main box frame).
  - *RGB-D / Stereo (recommended for sub-mm accuracy):* Coarse visual alignment refined with **ICP (Iterative Closest Point)** against the CAD mesh point cloud.

### Stage 2: Dynamic CAD Projection & Occlusion Masking
- Using `[R | t]` and `K`, render the 3D CAD assembly from the exact real-camera viewpoint.
- Output:
  - **Expected CAD Image** (`FG`)
  - **Z-Buffered Stencil Mask** (`Mask`) where each visible part ID has its exact projected 2D silhouette and known 3D depth `Z(x, y)`.
  - **Occlusion List:** Any part with zero projected pixels is automatically flagged `OCCLUDED` (not penalized as missing).

### Stage 3: Independent Real-Image Instance Segmentation
- Unlike Problem Statement 1 (which only inspects inside the CAD mask), verifying **location** and **dimensions** requires segmenting the physical part's *actual* boundary in the real image—even if it is shifted, rotated, or the wrong size.
- **Prompted Segmentation:** Use the projected CAD part bounding boxes/centroids (with an expanded search margin, e.g., ±20% ROI) to prompt an instance segmenter (e.g., **SAM / Grounded-SAM** or a **Mask R-CNN** fine-tuned on domain-randomized synthetic CAD renders).
- **Edge/Primitive Refinement:** Refine fastener boundaries using sub-pixel Canny/Sobel edge fitting (Hough circles for washers/holes; 6-sided polygon/ellipse fitting for hex bolts/nuts).

### Stage 4: Geometric Metrology (Location & Dimensions)
For each visible CAD part $i$ and its matched real-image segment $M_{\text{real}, i}$:

1. **Presence & Identity Check:**
   - Verify structural/gradient support and appearance consistency inside $M_{\text{real}, i}$ (same edge/texture checks as Problem Statement 1). If no valid segment is found in the search ROI, classify as `ABSENT`.

2. **Location Verification:**
   - **2D Centroid Offset:** Compute $(\Delta u, \Delta v) = \mathbf{c}_{\text{real}} - \mathbf{c}_{\text{CAD}}$ in pixels.
   - **Physical Displacement (mm):** Using the part's CAD depth $Z_i$ and focal length $f_x, f_y$:
     $$\Delta X = \frac{\Delta u \cdot Z_i}{f_x}, \quad \Delta Y = \frac{\Delta v \cdot Z_i}{f_y}, \quad \Delta d = \sqrt{\Delta X^2 + \Delta Y^2}$$
   - **Mask Overlap (IoU):** $\text{IoU}(M_{\text{real}, i}, M_{\text{CAD}, i})$. Low IoU with high appearance match indicates a **misplaced/shifted** part.

3. **Dimension Verification:**
   - **Scale / Area Ratio:** $r_A = \frac{\text{Area}(M_{\text{real}, i})}{\text{Area}(M_{\text{CAD}, i})}$.
   - **Physical Bounding Dimensions (mm):** Convert oriented bounding box width/height $(w_{\text{px}}, h_{\text{px}})$ to $(W_{\text{mm}}, H_{\text{mm}})$ via $Z_i / f$.
   - **Primitive Fitting:** Compare fitted washer outer diameter or hex bolt across-flats width against the CAD spec (e.g., catching an **M8** bolt installed where an **M10** bolt is specified).

### Stage 5: Tolerance Decision Engine & Visual Reporting
Each part is assigned a deterministic status based on engineering tolerances (e.g., $\tau_{\text{loc}} = 2.0\text{ mm}$, $\tau_{\text{dim}} = \pm 5\%$):

| Status | Condition | Highlight Color |
| :--- | :--- | :--- |
| `OK` | Present, $\Delta d \le \tau_{\text{loc}}$, dimensions within $\tau_{\text{dim}}$ | Green |
| `ABSENT` | No matching part detected in search ROI | Red |
| `MISPLACED` | Present, but $\Delta d > \tau_{\text{loc}}$ or $\text{IoU} < 0.70$ | Orange (with shift vector arrow) |
| `WRONG_DIMENSION` | Present & aligned, but size error $> \tau_{\text{dim}}$ | Yellow / Magenta (with $\Delta\text{mm}$) |
| `OCCLUDED` | Not visible from current camera pose | Gray (summary only) |

---

## Production Deployment Considerations
- **Multi-View Fusion:** For assemblies with occluded fasteners (like the 3–10 occluded parts in our test cases), capture 2–4 calibrated camera angles and aggregate per-part statuses by `NodeId` / `Name` in a unified 3D assembly state.
- **Fastener Spec Classification:** A lightweight classifier head on the cropped fastener ROI can disambiguate visually similar hardware (e.g., M8 vs. M10 vs. missing thread) before geometric measurement.
- **Audit Trail:** Store annotated overlays alongside a structured JSON report containing per-part pixel/mm metrics for manufacturing QA traceability.
