"""Download listing photos and deal with portal watermarks.

Watermark finding: a portal stamps the same logo at the same spot on every
photo of a listing. We compare the edge maps of all photos: real scene edges
change from photo to photo, the logo's edges do not. Where edges persist
across most photos, that is the watermark.

Watermark handling (no AI erasing / inpainting):
* near an edge or corner  -> crop the photo so the mark falls outside the frame
* in the middle           -> cover it with a soft frosted patch
"""
from __future__ import annotations

import io
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .scrape import UA

MAX_SIDE = 1800


def download(urls: list[str], folder: str, referer: str = "", limit: int = 24) -> list[str]:
    os.makedirs(folder, exist_ok=True)

    def get(arg):
        i, u = arg
        try:
            r = requests.get(u, headers={"User-Agent": UA, "Referer": referer}, timeout=25)
            r.raise_for_status()
            im = Image.open(io.BytesIO(r.content))
            im = ImageOps.exif_transpose(im).convert("RGB")
            if min(im.size) < 300:  # icons, thumbnails, logos
                return None
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            p = os.path.join(folder, f"src_{i:02d}.jpg")
            im.save(p, quality=90)
            return p
        except Exception:
            return None

    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(get, enumerate(urls[: limit + 10])))
    out, seen = [], set()
    for p in res:
        if not p:
            continue
        h = _ahash(p)
        if h in seen:
            continue
        seen.add(h)
        out.append(p)
    return out[:limit]


def _ahash(path: str) -> str:
    im = Image.open(path).convert("L").resize((12, 12))
    a = np.asarray(im, dtype=np.float32)
    return "".join("1" if v else "0" for v in (a > a.mean()).flatten())


# ------------------------------------------------------------ detection
GRID = (240, 160)  # analysis size (w, h)


def _edges(path: str, size=GRID) -> np.ndarray:
    im = Image.open(path).convert("L").resize(size, Image.BILINEAR)
    a = np.asarray(im, dtype=np.float32) / 255.0
    gx = np.abs(np.diff(a, axis=1, prepend=a[:, :1]))
    gy = np.abs(np.diff(a, axis=0, prepend=a[:1, :]))
    e = gx + gy
    return e / (e.mean() + 1e-6)


def detect_watermark(paths: list[str]) -> tuple[float, float, float, float] | None:
    """Return the watermark box as fractions (x0, y0, x1, y1), or None."""
    land = [p for p in paths if (lambda s: s[0] >= s[1])(Image.open(p).size)]
    group = land if len(land) >= 3 else paths
    if len(group) < 3:
        return None
    stack = np.stack([_edges(p) for p in group[:16]])
    # persistent edges: high in (almost) every photo
    q = np.quantile(stack, 0.25, axis=0)
    bg = np.median(q)
    mask = q > max(2.0, bg * 7)
    # ignore the outermost pixel ring (frame artefacts)
    mask[:2, :] = mask[-2:, :] = False
    mask[:, :2] = mask[:, -2:] = False
    if mask.sum() < 12:
        return None
    # dilate to join letters into one blob
    m = Image.fromarray((mask * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(9))
    mm = np.asarray(m) > 0
    # largest connected blob (simple flood fill)
    blob = _largest_blob(mm)
    if blob is None:
        return None
    tight = blob & mask
    ys, xs = np.where(tight if tight.sum() >= 6 else blob)
    h, w = mm.shape
    x0, x1 = xs.min() / w, (xs.max() + 1) / w
    y0, y1 = ys.min() / h, (ys.max() + 1) / h
    area = (x1 - x0) * (y1 - y0)
    if area > 0.35 or area < 0.002:
        return None
    pad = 0.01
    return tuple(float(v) for v in (max(0, x0 - pad), max(0, y0 - pad), min(1, x1 + pad), min(1, y1 + pad)))


def _largest_blob(mm: np.ndarray):
    h, w = mm.shape
    seen = np.zeros_like(mm, dtype=bool)
    best, best_n = None, 0
    for y in range(h):
        for x in range(w):
            if mm[y, x] and not seen[y, x]:
                stack = [(y, x)]
                seen[y, x] = True
                pts = []
                while stack:
                    cy, cx = stack.pop()
                    pts.append((cy, cx))
                    for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                        if 0 <= ny < h and 0 <= nx < w and mm[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
                if len(pts) > best_n:
                    best_n, best = len(pts), pts
    if not best:
        return None
    out = np.zeros_like(mm, dtype=bool)
    for y, x in best:
        out[y, x] = True
    return out


# ------------------------------------------------------------ cleaning
def plan_for(box) -> str:
    """'crop-top' | 'crop-bottom' | 'crop-left' | 'crop-right' | 'cover' | 'none'"""
    if not box:
        return "none"
    x0, y0, x1, y1 = box
    # how much we would lose cropping from each side
    loss = {"crop-bottom": 1 - y0, "crop-top": y1, "crop-right": 1 - x0, "crop-left": x1}
    side, lost = min(loss.items(), key=lambda kv: kv[1])
    return side if lost <= 0.30 else "cover"


def clean_photo(src: str, dst: str, box, mode: str = "auto") -> str:
    """Write a cleaned copy. mode: auto | keep | crop-* | cover."""
    im = Image.open(src).convert("RGB")
    if mode == "keep" or not box:
        im.save(dst, quality=88)
        return dst
    action = plan_for(box) if mode == "auto" else mode
    W, H = im.size
    x0, y0, x1, y1 = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    if action == "crop-bottom":
        im = im.crop((0, 0, W, int(y0)))
    elif action == "crop-top":
        im = im.crop((0, int(y1), W, H))
    elif action == "crop-right":
        im = im.crop((0, 0, int(x0), H))
    elif action == "crop-left":
        im = im.crop((int(x1), 0, W, H))
    elif action == "cover":
        im = _frost(im, (x0, y0, x1, y1))
    im.save(dst, quality=88)
    return dst


def _frost(im: Image.Image, box) -> Image.Image:
    """Cover the mark with a soft, feathered frosted-glass patch."""
    x0, y0, x1, y1 = (int(v) for v in box)
    bw, bh = x1 - x0, y1 - y0
    f = max(6, int(min(bw, bh) * 0.18))           # feather width
    x0, y0 = max(0, x0 - f), max(0, y0 - f)
    x1, y1 = min(im.width, x1 + f), min(im.height, y1 + f)
    region = im.crop((x0, y0, x1, y1))
    blurred = region.filter(ImageFilter.GaussianBlur(max(14, bh // 2)))
    blurred = Image.blend(blurred, region.filter(ImageFilter.GaussianBlur(max(28, bh))), 0.5)
    mask = Image.new("L", region.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((f // 2, f // 2, region.width - f // 2, region.height - f // 2), f, fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(f / 2.5))
    im.paste(blurred, (x0, y0), mask)
    return im


def process(paths: list[str], folder: str, remove_watermarks: bool = True) -> dict:
    box = detect_watermark(paths) if remove_watermarks else None
    out = []
    for i, p in enumerate(paths):
        dst = os.path.join(folder, f"photo_{i:02d}.jpg")
        w, h = Image.open(p).size
        b = box if (box and (w >= h) == _is_land_group(paths)) else None
        clean_photo(p, dst, b, "auto" if remove_watermarks else "keep")
        out.append({"src": os.path.basename(p), "file": os.path.basename(dst),
                    "action": plan_for(b) if remove_watermarks else "keep",
                    "mode": "auto" if remove_watermarks else "keep",
                    "landscape": w >= h, "use": True})
    return {"box": box, "photos": out}


def _is_land_group(paths):
    land = [p for p in paths if (lambda s: s[0] >= s[1])(Image.open(p).size)]
    return len(land) >= 3 or len(land) * 2 >= len(paths)
