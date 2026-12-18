"""
Pipeline local de geração de vídeo do AnimatedSlidesMaker.
Algoritmo GRID-STAMP whiteboard — portado da base WhiteboardMaker.
Sem Redis, Celery, Firebase ou R2. Processamento 100% local.
"""

import asyncio
import json
import math
import os
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

import cv2
import numpy as np

from config.settings import BASE_DIR, VIDEOS_DIR, APP_VERSION
from utils.ffmpeg_resolver import get_ffmpeg_path, get_ffprobe_path

# ─────────────────────────────────────────────
# Constantes
# ─────────────────────────────────────────────

HAND_PATH      = os.path.join(BASE_DIR, "assets", "hands", "drawing-hand.png")
HAND_MASK_PATH = os.path.join(BASE_DIR, "assets", "hands", "hand-mask.png")
BG_MUSIC_VOLUME = 0.15

# split_len usado na grade (mesmo valor padrão HD do app antigo)
DEFAULT_SPLIT_LEN = 10
DEFAULT_STROKE_WIDTH = 2
MIN_STROKE_WIDTH = 1
MAX_STROKE_WIDTH = 4
DRAW_ORDER_MODE = "object_reading_order"
COLORIZATION_MODE = "per_object_fill"
MAX_VISUAL_OBJECTS = 350
MIN_OBJECT_DRAW_FRAMES = 1
MIN_OBJECT_FILL_FRAMES = 1


@dataclass
class VisualObject:
    label: int
    bbox: tuple[int, int, int, int]
    center: tuple[float, float]
    area: int
    mask: np.ndarray
    external_contours: list[np.ndarray]
    internal_contours: list[np.ndarray]
    grid_indices: list[int]


@dataclass
class ObjectTimeline:
    draw_frames: int
    fill_frames: int
    transition_frames: int = 0


# ─────────────────────────────────────────────
# Funções auxiliares — portadas do app_licensed.py
# ─────────────────────────────────────────────

def _imread_safe(path: str, flags=cv2.IMREAD_COLOR) -> Optional[np.ndarray]:
    """Lê imagem suportando caminhos com caracteres especiais."""
    try:
        stream = np.fromfile(path, np.uint8)
        return cv2.imdecode(stream, flags)
    except Exception:
        return None


def _get_extreme_coordinates(mask: np.ndarray):
    indices = np.where(mask == 255)
    x, y = indices[1], indices[0]
    return (int(np.min(x)), int(np.min(y))), (int(np.max(x)), int(np.max(y)))


def _criar_mascara_inteligente(img: np.ndarray) -> np.ndarray:
    """Gera máscara binária inteligente (portado do app_licensed.py)."""
    altura, largura = img.shape[:2]
    total_pixels = altura * largura
    mascara_binaria = None

    if len(img.shape) == 3 and img.shape[2] == 4:
        alpha = img[:, :, 3]
        if cv2.countNonZero(alpha) < (total_pixels * 0.95):
            _, mascara_binaria = cv2.threshold(alpha, 10, 255, cv2.THRESH_BINARY)

    if mascara_binaria is None:
        img_bgr = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR) if (len(img.shape) == 3 and img.shape[2] == 4) else img.copy()
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        _, mascara_binaria = cv2.threshold(gray, 240, 255, cv2.THRESH_BINARY_INV)

    kernel = np.ones((5, 5), np.uint8)
    mascara_binaria = cv2.dilate(mascara_binaria, kernel, iterations=1)
    return mascara_binaria


def _load_image_and_mask(image_path: str):
    """Carrega imagem BGR + máscara binária (portado de load_bgr_image_and_binary_mask)."""
    img_original = _imread_safe(image_path, cv2.IMREAD_UNCHANGED)
    if img_original is None:
        return None, None

    if len(img_original.shape) == 2:
        img_bgr = cv2.cvtColor(img_original, cv2.COLOR_GRAY2BGR)
    elif img_original.shape[2] == 4:
        img_bgr = cv2.cvtColor(img_original, cv2.COLOR_BGRA2BGR)
    else:
        img_bgr = img_original[:, :, :3]

    mask = _criar_mascara_inteligente(img_original)
    return img_bgr, mask


def _preprocess_hand(hand_path: str, hand_mask_path: str):
    """Processa imagem da mão (portado de preprocess_hand_image)."""
    hand = _imread_safe(hand_path)
    hand_mask = _imread_safe(hand_mask_path, cv2.IMREAD_GRAYSCALE)

    if hand is None or hand_mask is None:
        return None, None, None, 0, 0

    top_left, bottom_right = _get_extreme_coordinates(hand_mask)
    hand      = hand[top_left[1]:bottom_right[1], top_left[0]:bottom_right[0]]
    hand_mask = hand_mask[top_left[1]:bottom_right[1], top_left[0]:bottom_right[0]]

    hand_mask_inv = 255 - hand_mask
    hand_mask     = hand_mask     / 255.0
    hand_mask_inv = hand_mask_inv / 255.0

    hand[np.where(hand_mask == 0)] = [0, 0, 0]
    hand_ht, hand_wd = hand.shape[:2]
    return hand, hand_mask, hand_mask_inv, hand_ht, hand_wd


def _draw_hand_on_img(drawing, hand, x, y, hand_mask_inv, hand_ht, hand_wd, img_ht, img_wd, ox=0, oy=0):
    """Renderiza a mão sobre o frame (portado de draw_hand_on_img)."""
    draw_x = x - ox
    draw_y = y - oy

    start_hand_x = max(0, -draw_x); draw_x = max(0, draw_x)
    start_hand_y = max(0, -draw_y); draw_y = max(0, draw_y)

    crop_ht = min(hand_ht - start_hand_y, img_ht - draw_y)
    crop_wd = min(hand_wd - start_hand_x, img_wd - draw_x)

    if crop_ht <= 0 or crop_wd <= 0:
        return drawing

    h_crop  = hand[start_hand_y:start_hand_y+crop_ht, start_hand_x:start_hand_x+crop_wd]
    mi_crop = hand_mask_inv[start_hand_y:start_hand_y+crop_ht, start_hand_x:start_hand_x+crop_wd]

    for c in range(3):
        drawing[draw_y:draw_y+crop_ht, draw_x:draw_x+crop_wd, c] = (
            drawing[draw_y:draw_y+crop_ht, draw_x:draw_x+crop_wd, c] * mi_crop
        )
    drawing[draw_y:draw_y+crop_ht, draw_x:draw_x+crop_wd] += h_crop
    return drawing


def _apply_art_filter(img: np.ndarray, filter_type: str) -> np.ndarray:
    """Aplica filtros de arte (portado do app_licensed.py)."""
    filter_type = (filter_type or "original").lower()
    if filter_type == "bw":
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        img = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    return img


def _clamp_stroke_width(value) -> int:
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = DEFAULT_STROKE_WIDTH
    return max(MIN_STROKE_WIDTH, min(MAX_STROKE_WIDTH, value))


def _adjust_cell_mask(mask: np.ndarray, stroke_width: int, art_filter: str) -> np.ndarray:
    """Ajusta espessura mantendo stroke_width=2 como comportamento antigo."""
    adjusted = mask.astype(np.uint8) * 255

    if stroke_width <= 1:
        kernel = np.ones((2, 2), np.uint8)
        adjusted = cv2.erode(adjusted, kernel, iterations=1)
    elif stroke_width > DEFAULT_STROKE_WIDTH:
        size = 1 + stroke_width
        kernel = np.ones((size, size), np.uint8)
        adjusted = cv2.dilate(adjusted, kernel, iterations=max(1, stroke_width - DEFAULT_STROKE_WIDTH))

    return adjusted > 0


def _paint_grid_cell(
    grid_thresh: np.ndarray,
    img_cell: np.ndarray,
    paper_color: np.ndarray,
    ink_color: np.ndarray,
    art_filter: str,
    stroke_width: int,
) -> np.ndarray:
    """Renderiza uma celula do algoritmo GRID-STAMP com estilos opcionais."""
    art_filter = (art_filter or "original").lower()
    if art_filter not in {"original", "bw", "colored_pencil"}:
        art_filter = "original"
    temp_drawing = np.full((grid_thresh.shape[0], grid_thresh.shape[1], 3), paper_color, dtype=np.uint8)
    cell_mask = grid_thresh < 10
    cell_mask = _adjust_cell_mask(cell_mask, stroke_width, art_filter)

    # O modo Lapis de Cor tambem desenha contorno preto.
    # O preenchimento colorido entra depois, no frame final.
    temp_drawing[cell_mask] = ink_color

    return temp_drawing


def _extract_object_contours(mask: np.ndarray) -> tuple[list[np.ndarray], list[np.ndarray]]:
    mask_u8 = (mask.astype(np.uint8) * 255)
    contours, hierarchy = cv2.findContours(mask_u8, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return [], []

    external: list[np.ndarray] = []
    internal: list[np.ndarray] = []
    for idx, contour in enumerate(contours):
        parent = hierarchy[0][idx][3]
        if parent < 0:
            external.append(contour)
        else:
            internal.append(contour)
    return external, internal


def _build_visual_objects(
    paint_mask: Optional[np.ndarray],
    line_mask: np.ndarray,
    split_len: int,
) -> tuple[list[VisualObject], np.ndarray]:
    """Groups nearby foreground pixels into drawable visual objects."""
    if paint_mask is not None:
        base_mask = paint_mask > 0
    else:
        base_mask = line_mask > 0

    h, w = base_mask.shape[:2]
    base_u8 = (base_mask.astype(np.uint8) * 255)
    kernel_size = max(3, int(round(min(h, w) / 140)))
    if kernel_size % 2 == 0:
        kernel_size += 1
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_size, kernel_size))
    grouped = cv2.morphologyEx(base_u8, cv2.MORPH_CLOSE, kernel, iterations=1)
    grouped = cv2.dilate(grouped, kernel, iterations=1)

    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(
        (grouped > 0).astype(np.uint8),
        8,
    )

    min_area = max(40, split_len * split_len // 2)
    objects: list[VisualObject] = []
    for label in range(1, num_labels):
        area = int(stats[label, cv2.CC_STAT_AREA])
        if area < min_area:
            continue

        x = int(stats[label, cv2.CC_STAT_LEFT])
        y = int(stats[label, cv2.CC_STAT_TOP])
        bw = int(stats[label, cv2.CC_STAT_WIDTH])
        bh = int(stats[label, cv2.CC_STAT_HEIGHT])
        cx, cy = centroids[label]
        object_mask = labels == label
        external, internal = _extract_object_contours(object_mask)
        objects.append(VisualObject(
            label=label,
            bbox=(x, y, bw, bh),
            center=(float(cx), float(cy)),
            area=area,
            mask=object_mask,
            external_contours=external,
            internal_contours=internal,
            grid_indices=[],
        ))

    objects.sort(key=lambda obj: obj.area, reverse=True)
    if len(objects) > MAX_VISUAL_OBJECTS:
        keep = {obj.label for obj in objects[:MAX_VISUAL_OBJECTS]}
        labels = np.where(np.isin(labels, list(keep)), labels, 0)
        objects = objects[:MAX_VISUAL_OBJECTS]

    return objects, labels


def _assign_grid_indices_to_objects(
    objects: list[VisualObject],
    labels: np.ndarray,
    cut_black_indices: np.ndarray,
    split_len: int,
) -> list[VisualObject]:
    object_by_label = {obj.label: obj for obj in objects}
    if not object_by_label:
        return []

    assigned: set[int] = set()
    for global_idx, grid_idx in enumerate(cut_black_indices):
        y0 = int(grid_idx[0] * split_len)
        x0 = int(grid_idx[1] * split_len)
        region = labels[y0:y0 + split_len, x0:x0 + split_len]
        region_labels, counts = np.unique(region[region > 0], return_counts=True)
        if len(region_labels) == 0:
            continue
        label = int(region_labels[int(np.argmax(counts))])
        obj = object_by_label.get(label)
        if obj is not None:
            obj.grid_indices.append(int(global_idx))
            assigned.add(int(global_idx))

    if len(assigned) < len(cut_black_indices) and objects:
        centers = np.array([obj.center for obj in objects], dtype=np.float32)
        for global_idx, grid_idx in enumerate(cut_black_indices):
            if int(global_idx) in assigned:
                continue
            cell_center = np.array([
                grid_idx[1] * split_len + split_len / 2.0,
                grid_idx[0] * split_len + split_len / 2.0,
            ], dtype=np.float32)
            diffs = centers - cell_center
            dists = diffs[:, 0] ** 2 + diffs[:, 1] ** 2
            objects[int(np.argmin(dists))].grid_indices.append(int(global_idx))

    return [obj for obj in objects if obj.grid_indices]


def _bbox_from_mask(mask: np.ndarray) -> tuple[int, int, int, int]:
    coords = np.argwhere(mask)
    if coords.size == 0:
        return (0, 0, 0, 0)
    y_min, x_min = coords.min(axis=0)
    y_max, x_max = coords.max(axis=0)
    return (int(x_min), int(y_min), int(x_max - x_min + 1), int(y_max - y_min + 1))


def _bbox_intersects(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def _expand_bbox(
    bbox: tuple[int, int, int, int],
    padding: int,
    width: int,
    height: int,
) -> tuple[int, int, int, int]:
    x, y, bw, bh = bbox
    x0 = max(0, x - padding)
    y0 = max(0, y - padding)
    x1 = min(width, x + bw + padding)
    y1 = min(height, y + bh + padding)
    return (x0, y0, max(0, x1 - x0), max(0, y1 - y0))


def _refresh_visual_object(obj: VisualObject) -> None:
    obj.bbox = _bbox_from_mask(obj.mask)
    obj.area = int(np.count_nonzero(obj.mask))
    coords = np.argwhere(obj.mask)
    if coords.size:
        obj.center = (float(np.mean(coords[:, 1])), float(np.mean(coords[:, 0])))
    obj.external_contours, obj.internal_contours = _extract_object_contours(obj.mask)


def _merge_nearby_visual_objects(
    objects: list[VisualObject],
    split_len: int,
    width: int,
    height: int,
) -> list[VisualObject]:
    """Merges small islands/details into nearby larger visual objects."""
    if len(objects) <= 1:
        return objects

    objects = sorted(objects, key=lambda obj: obj.area, reverse=True)
    median_area = float(np.median([obj.area for obj in objects])) if objects else 0.0
    small_area_limit = max(split_len * split_len * 3, int(median_area * 0.45))
    merge_padding = max(split_len * 3, int(min(width, height) * 0.025))

    removed: set[int] = set()
    for idx in range(len(objects) - 1, -1, -1):
        if idx in removed:
            continue
        obj = objects[idx]
        if obj.area > small_area_limit:
            continue

        best_idx = None
        best_dist = float("inf")
        for target_idx, target in enumerate(objects):
            if target_idx == idx or target_idx in removed or target.area < obj.area:
                continue
            expanded = _expand_bbox(target.bbox, merge_padding, width, height)
            if not _bbox_intersects(expanded, obj.bbox):
                continue
            dx = target.center[0] - obj.center[0]
            dy = target.center[1] - obj.center[1]
            dist = dx * dx + dy * dy
            if dist < best_dist:
                best_dist = dist
                best_idx = target_idx

        if best_idx is not None:
            target = objects[best_idx]
            target.mask = target.mask | obj.mask
            target.grid_indices.extend(obj.grid_indices)
            _refresh_visual_object(target)
            removed.add(idx)

    return [obj for idx, obj in enumerate(objects) if idx not in removed and obj.grid_indices]


def _order_visual_objects_reading_order(objects: list[VisualObject], split_len: int) -> list[VisualObject]:
    if len(objects) <= 1:
        return objects

    heights = [max(1, obj.bbox[3]) for obj in objects]
    median_h = float(np.median(heights)) if heights else split_len
    y_tolerance = max(split_len * 3, min(120.0, median_h * 0.55))

    ordered_by_y = sorted(objects, key=lambda obj: (obj.center[1], obj.bbox[1], obj.bbox[0]))
    rows: list[list[VisualObject]] = []
    row_centers: list[float] = []

    for obj in ordered_by_y:
        cy = obj.center[1]
        placed = False
        for idx, row_y in enumerate(row_centers):
            if abs(cy - row_y) <= y_tolerance:
                rows[idx].append(obj)
                row_centers[idx] = float(np.mean([item.center[1] for item in rows[idx]]))
                placed = True
                break
        if not placed:
            rows.append([obj])
            row_centers.append(cy)

    ordered: list[VisualObject] = []
    for row in rows:
        ordered.extend(sorted(row, key=lambda obj: (obj.bbox[0], obj.center[0])))
    return ordered


def _order_grid_indices_nearest(
    grid_indices: list[int],
    all_centers: np.ndarray,
    start_pos: np.ndarray,
) -> list[int]:
    if len(grid_indices) <= 1:
        return grid_indices

    remaining = list(grid_indices)
    current = start_pos.astype(float).copy()
    ordered: list[int] = []

    while remaining:
        rem_arr = np.array(remaining, dtype=np.int32)
        diffs = all_centers[rem_arr] - current
        dists = diffs[:, 0] ** 2 + diffs[:, 1] ** 2
        best_local = int(np.argmin(dists))
        best_global = int(rem_arr[best_local])
        ordered.append(best_global)
        current = all_centers[best_global]
        remaining.pop(best_local)

    return ordered


def _allocate_frames(weights: list[float], total_frames: int) -> list[int]:
    if not weights:
        return []
    total_frames = max(0, int(total_frames))
    if total_frames == 0:
        return [0 for _ in weights]

    clean_weights = [max(0.0, float(weight)) for weight in weights]
    total_weight = sum(clean_weights)
    if total_weight <= 0:
        clean_weights = [1.0 for _ in weights]
        total_weight = float(len(weights))

    raw = [weight / total_weight * total_frames for weight in clean_weights]
    frames = [int(math.floor(value)) for value in raw]
    for idx, value in enumerate(raw):
        if value > 0 and frames[idx] == 0 and total_frames >= len(weights):
            frames[idx] = 1

    diff = total_frames - sum(frames)
    order = sorted(range(len(weights)), key=lambda idx: raw[idx] - math.floor(raw[idx]), reverse=True)
    while diff > 0 and order:
        for idx in order:
            if diff <= 0:
                break
            frames[idx] += 1
            diff -= 1

    while diff < 0:
        candidates = sorted(range(len(frames)), key=lambda idx: frames[idx], reverse=True)
        reduced = False
        for idx in candidates:
            if frames[idx] > 0:
                frames[idx] -= 1
                diff += 1
                reduced = True
                break
        if not reduced:
            break

    return frames


def _allocate_frames_with_min(
    weights: list[float],
    total_frames: int,
    min_frames: int,
) -> list[int]:
    if not weights:
        return []

    total_frames = max(0, int(total_frames))
    min_frames = max(0, int(min_frames))
    active = [idx for idx, weight in enumerate(weights) if weight > 0]
    frames = [0 for _ in weights]

    if not active or total_frames <= 0:
        return frames

    guaranteed = min_frames
    required = guaranteed * len(active)
    if required > total_frames:
        guaranteed = max(0, total_frames // len(active))
        required = guaranteed * len(active)

    for idx in active:
        frames[idx] = guaranteed

    remaining_total = total_frames - required
    if remaining_total <= 0:
        for idx in active[:total_frames - sum(frames)]:
            frames[idx] += 1
        return frames

    extras = _allocate_frames([weights[idx] for idx in active], remaining_total)
    for local_idx, idx in enumerate(active):
        frames[idx] += extras[local_idx]

    return frames


def _build_reveal_mask(img: np.ndarray, paint_mask: Optional[np.ndarray]) -> np.ndarray:
    if paint_mask is not None:
        reveal_mask = paint_mask > 0
    else:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        reveal_mask = gray < 250

    reveal_u8 = reveal_mask.astype(np.uint8) * 255
    kernel = np.ones((3, 3), np.uint8)
    reveal_u8 = cv2.morphologyEx(reveal_u8, cv2.MORPH_CLOSE, kernel, iterations=1)
    return reveal_u8 > 0


def _build_object_reveal_mask(
    obj: VisualObject,
    reveal_mask: np.ndarray,
    line_mask: np.ndarray,
) -> np.ndarray:
    object_mask_u8 = obj.mask.astype(np.uint8) * 255
    kernel = np.ones((3, 3), np.uint8)
    object_mask_u8 = cv2.morphologyEx(object_mask_u8, cv2.MORPH_CLOSE, kernel, iterations=1)
    object_mask = object_mask_u8 > 0

    mask = object_mask & reveal_mask
    if not np.any(mask):
        mask = object_mask & line_mask
    return mask


def _build_object_timelines(
    objects: list[VisualObject],
    fill_masks: list[np.ndarray],
    total_object_frames: int,
    colorize_mode: bool,
    frame_rate: int,
) -> list[ObjectTimeline]:
    if not objects:
        return []

    draw_weights = [max(1, len(obj.grid_indices)) for obj in objects]

    if not colorize_mode:
        draw_frames = _allocate_frames_with_min(
            draw_weights,
            total_object_frames,
            MIN_OBJECT_DRAW_FRAMES,
        )
        return [ObjectTimeline(draw_frames=draw_frames[idx], fill_frames=0) for idx in range(len(objects))]

    fill_weights = [int(np.count_nonzero(mask)) for mask in fill_masks]
    colorable_count = sum(1 for weight in fill_weights if weight > 0)
    min_fill_preferred = max(MIN_OBJECT_FILL_FRAMES, min(4, int(round(frame_rate * 0.12))))
    min_draw_total = sum(1 for weight in draw_weights if weight > 0) * MIN_OBJECT_DRAW_FRAMES
    min_fill_total = colorable_count * MIN_OBJECT_FILL_FRAMES

    if total_object_frames <= min_draw_total + min_fill_total:
        fill_budget = max(0, total_object_frames - min_draw_total)
    else:
        preferred_fill_budget = colorable_count * min_fill_preferred
        proportional_fill_budget = int(round(total_object_frames * 0.42))
        fill_budget = max(preferred_fill_budget, proportional_fill_budget)
        fill_budget = min(fill_budget, total_object_frames - min_draw_total)
        fill_budget = max(fill_budget, min_fill_total)

    draw_budget = max(min_draw_total, total_object_frames - fill_budget)
    fill_budget = max(0, total_object_frames - draw_budget)

    draw_frames = _allocate_frames_with_min(draw_weights, draw_budget, MIN_OBJECT_DRAW_FRAMES)
    fill_min = min_fill_preferred if fill_budget >= colorable_count * min_fill_preferred else MIN_OBJECT_FILL_FRAMES
    fill_frames = _allocate_frames_with_min(fill_weights, fill_budget, fill_min)

    return [
        ObjectTimeline(
            draw_frames=draw_frames[idx],
            fill_frames=fill_frames[idx],
            transition_frames=0,
        )
        for idx in range(len(objects))
    ]


def _write_frame_with_hand(
    vwriter,
    drawn_frame: np.ndarray,
    hand,
    hand_mask_inv,
    hand_ht: int,
    hand_wd: int,
    target_ht: int,
    target_wd: int,
    hand_x: int,
    hand_y: int,
    hand_ox: int,
    hand_oy: int,
    transform: Optional[Callable[[np.ndarray, int], np.ndarray]] = None,
    frame_offset: int = 0,
) -> None:
    if hand is not None:
        frame_out = _draw_hand_on_img(
            drawn_frame.copy(),
            hand.copy(),
            hand_x,
            hand_y,
            hand_mask_inv,
            hand_ht,
            hand_wd,
            target_ht,
            target_wd,
            ox=hand_ox,
            oy=hand_oy,
        )
    else:
        frame_out = drawn_frame.copy()

    if transform is not None:
        frame_out = transform(frame_out, frame_offset)
    vwriter.write(frame_out)


def _compose_original_on_paper(
    img: np.ndarray,
    paper_color: np.ndarray,
    paint_mask: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Compoe a imagem original sobre papel branco respeitando transparencias/mascara."""
    final_frame = np.full(img.shape, paper_color, dtype=np.uint8)

    if paint_mask is not None:
        visible = paint_mask > 0
    else:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        visible = gray < 250

    final_frame[visible] = img[visible]
    return final_frame


def _overlay_outline(frame: np.ndarray, outline_frame: np.ndarray) -> np.ndarray:
    """Reaplica o contorno preto desenhado por cima da pintura."""
    outline_mask = cv2.cvtColor(outline_frame, cv2.COLOR_BGR2GRAY) < 170
    frame[outline_mask] = outline_frame[outline_mask]
    return frame


def _build_colorization_mask(
    img: np.ndarray,
    paint_mask: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Cria mascara das areas que podem receber pintura colorida.

    A colorizacao deve pintar regioes de preenchimento, nao as linhas pretas
    de contorno. Por isso a mascara privilegia pixels coloridos/sombreados e
    descarta linhas pretas finas, que ja foram desenhadas na fase de sketch.
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    saturation = hsv[:, :, 1]
    value = hsv[:, :, 2]

    non_white = gray < 248
    colored_fill = (saturation > 18) & (value < 248)
    dark_colored_fill = (saturation > 8) & (value > 20) & (gray < 150)
    neutral_fill = (saturation <= 18) & (gray > 45) & (gray < 242)

    mask = non_white & (colored_fill | dark_colored_fill | neutral_fill)
    if paint_mask is not None:
        mask &= paint_mask > 0

    mask_u8 = mask.astype(np.uint8) * 255
    kernel = np.ones((3, 3), np.uint8)
    mask_u8 = cv2.morphologyEx(mask_u8, cv2.MORPH_OPEN, kernel, iterations=1)
    mask_u8 = cv2.morphologyEx(mask_u8, cv2.MORPH_CLOSE, kernel, iterations=1)
    return mask_u8 > 0


def _separate_colorization_regions(
    color_mask: np.ndarray,
    outline_frame: np.ndarray,
) -> np.ndarray:
    """Usa o contorno ja desenhado como barreira para separar regioes de pintura.

    A abordagem anterior conectava areas visualmente diferentes quando as cores
    ficavam proximas. Aqui as linhas pretas do sketch viram uma barreira fisica,
    aproximando a pintura de regioes reais do desenho.
    """
    outline_gray = cv2.cvtColor(outline_frame, cv2.COLOR_BGR2GRAY)
    line_barrier = outline_gray < 180
    barrier_kernel = np.ones((3, 3), np.uint8)
    line_barrier = cv2.dilate(line_barrier.astype(np.uint8), barrier_kernel, iterations=1) > 0

    separated = color_mask & ~line_barrier
    clean_kernel = np.ones((2, 2), np.uint8)
    separated_u8 = separated.astype(np.uint8) * 255
    separated_u8 = cv2.morphologyEx(separated_u8, cv2.MORPH_OPEN, clean_kernel, iterations=1)
    return separated_u8 > 0


def _generate_paint_path(
    mask: np.ndarray,
    brush_size: int = 20,
    start_pos: Optional[tuple[int, int]] = None,
) -> list[tuple[int, int]]:
    """Gera caminho organico de pintura usando vizinho mais proximo."""
    coords = np.argwhere(mask)
    if coords.size == 0:
        return []

    y_min, x_min = coords.min(axis=0)
    y_max, x_max = coords.max(axis=0)
    # Passos mais densos evitam frestas entre uma pincelada e outra.
    step = max(4, int(brush_size * 0.55))
    candidates: list[tuple[int, int]] = []
    for y in range(int(y_min), int(y_max) + 1, step):
        for x in range(int(x_min), int(x_max) + 1, step):
            y0 = max(0, y - brush_size)
            y1 = min(mask.shape[0], y + brush_size + 1)
            x0 = max(0, x - brush_size)
            x1 = min(mask.shape[1], x + brush_size + 1)
            if np.any(mask[y0:y1, x0:x1]):
                candidates.append((x, y))

    if not candidates:
        return []

    remaining = np.array(candidates, dtype=np.int32)
    if start_pos is not None:
        start = np.array(start_pos, dtype=np.float32)
        diffs = remaining.astype(np.float32) - start
        start_idx = int(np.argmin(diffs[:, 0] ** 2 + diffs[:, 1] ** 2))
    else:
        start_idx = int(np.argmin(remaining[:, 1] + remaining[:, 0] * 0.15))
    current = remaining[start_idx].astype(np.float32)
    path: list[tuple[int, int]] = [tuple(map(int, remaining[start_idx]))]
    remaining = np.delete(remaining, start_idx, axis=0)

    max_jump_sq = float((brush_size * 5) ** 2)
    while len(remaining):
        diffs = remaining.astype(np.float32) - current
        dists = diffs[:, 0] ** 2 + diffs[:, 1] ** 2
        best_idx = int(np.argmin(dists))

        # Se houver ilhas muito distantes, reinicia pelo ponto mais acima/esquerda restante
        # para evitar uma diagonal longa atravessando a cena inteira.
        if dists[best_idx] > max_jump_sq:
            best_idx = int(np.argmin(remaining[:, 1] + remaining[:, 0] * 0.15))

        current = remaining[best_idx].astype(np.float32)
        path.append(tuple(map(int, remaining[best_idx])))
        remaining = np.delete(remaining, best_idx, axis=0)

    return path


def _extract_paint_components(mask: np.ndarray, min_area: int = 80) -> list[dict]:
    """Divide a mascara de cor em regioes independentes para pintar por elemento."""
    mask_u8 = mask.astype(np.uint8)
    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(mask_u8, 8)

    components: list[dict] = []
    for label in range(1, num_labels):
        area = int(stats[label, cv2.CC_STAT_AREA])
        if area < min_area:
            continue

        component_mask = labels == label
        cx, cy = centroids[label]
        components.append({
            "mask": component_mask,
            "centroid": (float(cx), float(cy)),
            "area": area,
        })

    return components


def _order_components_by_proximity(
    components: list[dict],
    start_pos: tuple[int, int],
) -> list[int]:
    """Ordena regioes pela distancia da posicao atual da mao."""
    if not components:
        return []

    remaining = list(range(len(components)))
    current = np.array(start_pos, dtype=np.float32)
    ordered: list[int] = []

    while remaining:
        centroids = np.array([components[i]["centroid"] for i in remaining], dtype=np.float32)
        diffs = centroids - current
        dists = diffs[:, 0] ** 2 + diffs[:, 1] ** 2
        local_idx = int(np.argmin(dists))
        component_idx = remaining.pop(local_idx)
        ordered.append(component_idx)
        current = np.array(components[component_idx]["centroid"], dtype=np.float32)

    return ordered


def _generate_component_paint_plan(
    mask: np.ndarray,
    start_pos: tuple[int, int],
    brush_size: int = 20,
) -> tuple[list[np.ndarray], list[tuple[int, int, int]]]:
    """Cria um plano de pintura por regioes para evitar varredura horizontal."""
    components = _extract_paint_components(mask)

    if not components:
        fallback_path = _generate_paint_path(mask, brush_size=brush_size, start_pos=start_pos)
        return [mask], [(0, x, y) for x, y in fallback_path]

    ordered = _order_components_by_proximity(components, start_pos)
    component_masks = [component["mask"] for component in components]
    steps: list[tuple[int, int, int]] = []
    current_pos = start_pos

    for component_idx in ordered:
        component_mask = component_masks[component_idx]
        path = _generate_paint_path(component_mask, brush_size=brush_size, start_pos=current_pos)
        if not path:
            continue

        steps.extend((component_idx, x, y) for x, y in path)
        current_pos = path[-1]

    return component_masks, steps


def _paint_color_patch(
    canvas: np.ndarray,
    img: np.ndarray,
    mask: np.ndarray,
    center_x: int,
    center_y: int,
    brush_size: int = 20,
) -> None:
    """Revela cor original em um patch circular dentro da mascara."""
    h, w = mask.shape[:2]
    x0 = max(0, center_x - brush_size)
    x1 = min(w, center_x + brush_size + 1)
    y0 = max(0, center_y - brush_size)
    y1 = min(h, center_y + brush_size + 1)
    if x1 <= x0 or y1 <= y0:
        return

    local_h = y1 - y0
    local_w = x1 - x0
    circle = np.zeros((local_h, local_w), dtype=np.uint8)
    core = np.zeros((local_h, local_w), dtype=np.uint8)
    local_center = (center_x - x0, center_y - y0)
    core_radius = max(1, int(brush_size * 0.72))
    cv2.circle(circle, local_center, brush_size, 255, -1)
    cv2.circle(core, local_center, core_radius, 255, -1)

    soft_circle = cv2.GaussianBlur(circle.astype(np.float32) / 255.0, (0, 0), max(1.0, brush_size / 5.0))
    alpha = np.maximum(soft_circle, core.astype(np.float32) / 255.0)
    alpha = np.clip(alpha * 1.15, 0.0, 1.0) * mask[y0:y1, x0:x1].astype(np.float32)
    if np.any(alpha > 0):
        alpha_3 = alpha[:, :, None]
        src = img[y0:y1, x0:x1].astype(np.float32)
        dst = canvas[y0:y1, x0:x1].astype(np.float32)
        canvas[y0:y1, x0:x1] = np.clip(src * alpha_3 + dst * (1.0 - alpha_3), 0, 255).astype(np.uint8)


def _apply_object_coloring(
    vwriter,
    img: np.ndarray,
    drawn_frame: np.ndarray,
    color_mask: np.ndarray,
    line_mask: np.ndarray,
    hand,
    hand_mask_inv,
    hand_ht: int,
    hand_wd: int,
    target_ht: int,
    target_wd: int,
    frame_count: int,
    start_pos: tuple[int, int],
    hand_ox: int = 0,
    hand_oy: int = 0,
    transform: Optional[Callable[[np.ndarray, int], np.ndarray]] = None,
) -> tuple[tuple[int, int], int]:
    """Paints one visual object immediately after its outline is complete."""
    if not np.any(color_mask):
        return start_pos, 0

    frame_count = max(1, int(frame_count))
    brush_size = 20
    component_masks, steps = _generate_component_paint_plan(
        color_mask,
        start_pos=start_pos,
        brush_size=brush_size,
    )

    if not steps:
        drawn_frame[color_mask] = img[color_mask]
        drawn_frame[line_mask] = np.array([0, 0, 0], dtype=np.uint8)
        _write_frame_with_hand(
            vwriter,
            drawn_frame,
            hand,
            hand_mask_inv,
            hand_ht,
            hand_wd,
            target_ht,
            target_wd,
            start_pos[0],
            start_pos[1],
            hand_ox,
            hand_oy,
            transform=transform,
            frame_offset=0,
        )
        return start_pos, 1

    pts_per_frame = len(steps) / max(1, frame_count)
    processed = 0
    hand_x, hand_y = start_pos
    written = 0

    for frame_idx in range(frame_count):
        target_idx = min(len(steps), int((frame_idx + 1) * pts_per_frame))
        if target_idx <= processed:
            target_idx = min(len(steps), processed + 1)

        for component_idx, bx, by in steps[processed:target_idx]:
            if 0 <= component_idx < len(component_masks):
                _paint_color_patch(
                    drawn_frame,
                    img,
                    component_masks[component_idx],
                    bx,
                    by,
                    brush_size=brush_size,
                )
                hand_x, hand_y = int(bx), int(by)

        processed = target_idx
        if frame_idx == frame_count - 1:
            drawn_frame[color_mask] = img[color_mask]
        drawn_frame[line_mask] = np.array([0, 0, 0], dtype=np.uint8)
        _write_frame_with_hand(
            vwriter,
            drawn_frame,
            hand,
            hand_mask_inv,
            hand_ht,
            hand_wd,
            target_ht,
            target_wd,
            hand_x,
            hand_y,
            hand_ox,
            hand_oy,
            transform=transform,
            frame_offset=written,
        )
        written += 1

    drawn_frame[color_mask] = img[color_mask]
    drawn_frame[line_mask] = np.array([0, 0, 0], dtype=np.uint8)
    return (hand_x, hand_y), written


def _generate_segmentation_paint_path(mask: np.ndarray, brush_size: int = 20) -> list[tuple[int, int]]:
    """Porta fiel do caminho de pintura usado no app web antigo."""
    height, width = mask.shape[:2]
    valid_points: list[tuple[int, int]] = []

    for y in range(0, height, brush_size):
        for x in range(0, width, brush_size):
            if mask[y, x] > 200:
                valid_points.append((x, y))

    if not valid_points:
        return []

    remaining = np.array(valid_points, dtype=np.float32)
    ordered: list[tuple[int, int]] = [(int(remaining[0][0]), int(remaining[0][1]))]
    remaining = np.delete(remaining, 0, axis=0)

    while len(remaining) > 0:
        current = np.array(ordered[-1], dtype=np.float32)
        diffs = remaining - current
        dists = np.sum(diffs * diffs, axis=1)
        best_idx = int(np.argmin(dists))
        next_point = remaining[best_idx]
        ordered.append((int(next_point[0]), int(next_point[1])))
        remaining = np.delete(remaining, best_idx, axis=0)

    return ordered


def _apply_segmentation_coloring(
    vwriter,
    img: np.ndarray,
    drawn_frame: np.ndarray,
    paint_mask: Optional[np.ndarray],
    paper_color: np.ndarray,
    hand,
    hand_mask_inv,
    hand_ht: int,
    hand_wd: int,
    target_ht: int,
    target_wd: int,
    paint_frames: int,
    fade_frames: int,
    hand_ox: int = 0,
    hand_oy: int = 0,
) -> np.ndarray:
    """Fase de colorizacao segmentada baseada na logica que ja funcionava no app web."""
    if paint_mask is None:
        fg_mask = np.ones((target_ht, target_wd), dtype=np.uint8) * 255
    else:
        fg_mask = paint_mask.copy()
        if fg_mask.shape[:2] != (target_ht, target_wd):
            fg_mask = cv2.resize(fg_mask, (target_wd, target_ht), interpolation=cv2.INTER_NEAREST)
        fg_mask = np.where(fg_mask > 0, 255, 0).astype(np.uint8)

    brush_size = 20
    half_brush = max(1, brush_size // 2)
    paint_path = _generate_segmentation_paint_path(fg_mask, brush_size=brush_size)

    if paint_path:
        pts_per_frame = len(paint_path) / max(1, paint_frames)
        processed = 0
        bx, by = paint_path[0]

        for frame_idx in range(max(1, paint_frames)):
            target_idx = min(len(paint_path), int((frame_idx + 1) * pts_per_frame))
            if target_idx <= processed:
                target_idx = min(len(paint_path), processed + 1)

            for bx, by in paint_path[processed:target_idx]:
                x1 = max(0, bx - half_brush)
                y1 = max(0, by - half_brush)
                x2 = min(target_wd, bx + half_brush + 1)
                y2 = min(target_ht, by + half_brush + 1)

                local_mask = fg_mask[y1:y2, x1:x2]
                patch_color = img[y1:y2, x1:x2]
                patch_frame = drawn_frame[y1:y2, x1:x2]
                patch_frame[local_mask > 0] = patch_color[local_mask > 0]
                drawn_frame[y1:y2, x1:x2] = patch_frame

            processed = target_idx
            hx = int(min(max(bx, 0), target_wd - 1))
            hy = int(min(max(by, 0), target_ht - 1))

            if hand is not None:
                frame_out = _draw_hand_on_img(
                    drawn_frame.copy(),
                    hand.copy(),
                    hx,
                    hy,
                    hand_mask_inv,
                    hand_ht,
                    hand_wd,
                    target_ht,
                    target_wd,
                    ox=hand_ox,
                    oy=hand_oy,
                )
            else:
                frame_out = drawn_frame.copy()
            vwriter.write(frame_out)
    else:
        visible = fg_mask > 0
        drawn_frame[visible] = img[visible]

    full_color = _compose_original_on_paper(img, paper_color, fg_mask)
    bg_region = fg_mask == 0
    fade_frames = max(1, fade_frames)
    for fi in range(fade_frames):
        if fi == fade_frames - 1:
            # Safety pass: the final fade frame must be fully colored, even if
            # sparse mask points left tiny unpainted gaps during the brush phase.
            frame_fade = full_color.copy()
        else:
            alpha_bg = (fi + 1) / fade_frames
            frame_fade = drawn_frame.copy()
            blended = cv2.addWeighted(full_color, alpha_bg, drawn_frame, 1.0 - alpha_bg, 0)
            frame_fade[bg_region] = blended[bg_region]
        vwriter.write(frame_fade)

    drawn_frame[:, :, :] = full_color
    return drawn_frame


# ─────────────────────────────────────────────
# Função principal — algoritmo GRID-STAMP
# ─────────────────────────────────────────────

def generate_sketch_video(
    image_path: str,
    frame_rate: int = 30,
    sketch_duration_sec: float = 12.0,
    fill_duration_sec: float = 6.0,
    draw_mode: str = "Apenas Contornos",
    hand_path: Optional[str] = None,
    hand_mask_path: Optional[str] = None,
    hand_ox: int = 0,
    hand_oy: int = 0,
    art_filter: str = "original",
    narration_text: Optional[str] = None,
    narration_voice: str = "pt-BR-FranciscaNeural",
    tts_override_path: Optional[str] = None,
    bg_music: str = "none",
    camera_effect: str = "estatica",
    quality_mode: str = "auto",
    stroke_width: int = DEFAULT_STROKE_WIDTH,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> Tuple[Optional[str], str]:
    """
    Gera vídeo whiteboard usando o algoritmo grid-stamp do app original.
    Qualidade visual idêntica ao app_licensed.py.
    """
    def _progress(pct: int):
        if progress_callback:
            progress_callback(max(0, min(100, pct)))

    split_len = DEFAULT_SPLIT_LEN
    stroke_width = _clamp_stroke_width(stroke_width)
    art_filter = (art_filter or "original").lower()

    _progress(5)

    # ── 1. Carregar imagem ─────────────────────────
    img, paint_mask = _load_image_and_mask(image_path)
    if img is None:
        return None, "Erro ao carregar imagem."

    _progress(8)

    # ── 2. Redimensionar para HD ───────────────────
    img_ht, img_wd = img.shape[:2]
    aspect = img_wd / img_ht
    MAX_H, MAX_W = 1080, 1920

    if img_wd > MAX_W or img_ht > MAX_H:
        if img_wd / MAX_W > img_ht / MAX_H:
            target_wd = MAX_W
            target_ht = int(target_wd / aspect)
        else:
            target_ht = MAX_H
            target_wd = int(target_ht * aspect)
    else:
        target_ht, target_wd = img_ht, img_wd

    # Garantir divisível por split_len e par
    target_wd = max((target_wd // split_len) * split_len, split_len * 2)
    target_ht = max((target_ht // split_len) * split_len, split_len * 2)
    target_wd = target_wd if target_wd % 2 == 0 else target_wd - 1
    target_ht = target_ht if target_ht % 2 == 0 else target_ht - 1

    img = cv2.resize(img, (target_wd, target_ht))
    if paint_mask is not None:
        paint_mask = cv2.resize(paint_mask, (target_wd, target_ht), interpolation=cv2.INTER_NEAREST)

    _progress(10)

    # ── 3. Filtro de arte ─────────────────────────
    if art_filter and art_filter != "original":
        img = _apply_art_filter(img, art_filter)

    # ── 4. Definir cores papel/tinta ──────────────
    paper_color = np.array([255, 255, 255], dtype=np.uint8)
    ink_color   = np.array([0, 0, 0],       dtype=np.uint8)

    # ── 5. Gerar TTS ──────────────────────────────
    _progress(12)
    audio_path: Optional[str] = tts_override_path
    if not audio_path and narration_text and narration_text.strip():
        audio_path = _generate_tts(narration_text, narration_voice, VIDEOS_DIR)
        
        # Proteção Comercial: se o TTS falhar e o usuário pediu narração, não gera vídeo mudo
        if not audio_path or not os.path.exists(audio_path):
            print(f"[Pipeline] ERRO CRÍTICO: TTS falhou para o texto: {narration_text[:50]}...")
            return None, "Falha ao gerar a narração com a voz selecionada. Por favor, tente outra voz ou verifique sua conexão."

    if audio_path and os.path.exists(audio_path):
        from engine.audio import get_audio_duration
        try:
            audio_dur = get_audio_duration(audio_path)
            # Sincronia Garantida:
            # No modo colorido, seguimos a lógica estável do app web antigo:
            # 40% contorno + 60% pintura/fade. No modo clássico, mantemos 90/10.
            if art_filter == "colored_pencil":
                sketch_duration_sec = audio_dur * 0.40
                fill_duration_sec = max(1.0, (audio_dur * 0.60) + 0.5)
            else:
                sketch_duration_sec = audio_dur * 0.90
                fill_duration_sec = max(2.0, (audio_dur - sketch_duration_sec) + 1.0)
            
            print(f"[Pipeline] Sincronia de Áudio: dur={audio_dur:.2f}s | sketch={sketch_duration_sec:.2f}s | fill={fill_duration_sec:.2f}s")
        except Exception as e:
            print(f"[Pipeline] Erro ao calcular duração do áudio: {e}")
            pass

    _progress(18)

    # ── 6. Preparar threshold (parâmetros EXATOS do app antigo) ──
    img_gray   = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    img_thresh = cv2.adaptiveThreshold(
        img_gray, 255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        15, 10          # blockSize=15, C=10 — igual ao app_licensed.py
    )

    _progress(20)

    # ── 7. Carregar mão ───────────────────────────
    h_path  = hand_path      if (hand_path      and os.path.exists(hand_path))      else HAND_PATH
    hm_path = hand_mask_path if (hand_mask_path and os.path.exists(hand_mask_path)) else HAND_MASK_PATH
    hand, hand_mask, hand_mask_inv, hand_ht, hand_wd = _preprocess_hand(h_path, hm_path)

    # ── 8. Criar vídeo com cv2.VideoWriter ────────
    _progress(22)
    video_filename = f"wbm_{uuid.uuid4().hex[:10]}.mp4"
    raw_path   = os.path.join(VIDEOS_DIR, video_filename.replace(".mp4", "_raw.mp4"))
    video_path = os.path.join(VIDEOS_DIR, video_filename)

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    vwriter = cv2.VideoWriter(raw_path, fourcc, frame_rate, (target_wd, target_ht))

    # Canvas branco (papel)
    drawn_frame = np.full(img.shape, paper_color, dtype=np.uint8)

    # ── 9. Construir grade ────────────────────────
    _progress(25)
    n_cuts_v = int(math.ceil(target_ht / split_len))
    n_cuts_h = int(math.ceil(target_wd / split_len))

    grid_of_cuts = np.array(np.split(img_thresh, n_cuts_h, axis=-1))
    grid_of_cuts = np.array(np.split(grid_of_cuts, n_cuts_v, axis=-2))

    # Grids que têm pixels pretos (linhas da imagem)
    cut_having_black = (grid_of_cuts < 10).astype(np.int32)
    cut_having_black = np.sum(np.sum(cut_having_black, axis=-1), axis=-1)
    cut_black_indices = np.array(np.where(cut_having_black > 0)).T

    total_cuts = len(cut_black_indices)
    if total_cuts == 0:
        vwriter.release()
        _safe_remove(raw_path)
        return None, "Nenhuma linha encontrada na imagem. Verifique se tem conteúdo visível."

    # ── 10. Algoritmo greedy nearest-neighbor (EXATO do app antigo) ──
    base_sketch_frames = max(1, int(sketch_duration_sec * frame_rate))
    base_end_frames = max(0, int(round(frame_rate * fill_duration_sec))) if fill_duration_sec > 0 else int(frame_rate * 2)
    colorize_mode = art_filter == "colored_pencil"

    if colorize_mode:
        total_sketch_frames = base_sketch_frames
        final_hold_frames = min(max(1, int(round(frame_rate * 0.75))), max(1, base_end_frames // 3))
        available_fill_frames = max(1, base_end_frames - final_hold_frames)
        fade_frames = min(max(1, int(round(frame_rate * 0.5))), available_fill_frames)
        paint_frames = max(1, base_end_frames - fade_frames - final_hold_frames)
        end_frames = final_hold_frames
    else:
        total_sketch_frames = base_sketch_frames
        paint_frames = 0
        fade_frames = 0
        end_frames = base_end_frames

    tot_frames_video = total_sketch_frames + paint_frames + fade_frames + end_frames

    def _apply_zoom(frm, frm_idx, tot_f, max_zoom=1.2):
        z = 1.0 + ((max_zoom - 1.0) * (frm_idx / tot_f))
        if z <= 1.001: return frm
        h_frm, w_frm = frm.shape[:2]
        nw = int(w_frm / z)
        nh = int(h_frm / z)
        x1 = (w_frm - nw) // 2
        y1 = (h_frm - nh) // 2
        crop = frm[y1:y1+nh, x1:x1+nw]
        return cv2.resize(crop, (w_frm, h_frm), interpolation=cv2.INTER_LINEAR)

    line_mask = img_thresh < 10

    # Pré-calcula centros dos grids em pixels
    all_centers = cut_black_indices.astype(float).copy()
    all_centers[:, 0] = cut_black_indices[:, 0] * split_len + split_len / 2.0  # pixel-Y
    all_centers[:, 1] = cut_black_indices[:, 1] * split_len + split_len / 2.0  # pixel-X
    current_pos = all_centers[0].copy()

    visual_objects, object_labels = _build_visual_objects(paint_mask, line_mask, split_len)
    visual_objects = _assign_grid_indices_to_objects(
        visual_objects,
        object_labels,
        cut_black_indices,
        split_len,
    )
    visual_objects = _merge_nearby_visual_objects(
        visual_objects,
        split_len,
        target_wd,
        target_ht,
    )
    if visual_objects:
        visual_objects = _order_visual_objects_reading_order(visual_objects, split_len)
    else:
        visual_objects = [VisualObject(
            label=1,
            bbox=(0, 0, target_wd, target_ht),
            center=(target_wd / 2.0, target_ht / 2.0),
            area=target_wd * target_ht,
            mask=np.ones(line_mask.shape, dtype=bool),
            external_contours=[],
            internal_contours=[],
            grid_indices=[int(idx) for idx in range(total_cuts)],
        )]

    object_reveal_masks: list[np.ndarray] = [
        np.zeros(line_mask.shape, dtype=bool) for _ in visual_objects
    ]
    total_object_frames = total_sketch_frames
    if colorize_mode:
        scene_reveal_mask = _build_reveal_mask(img, paint_mask)
        object_reveal_masks = [
            _build_object_reveal_mask(obj, scene_reveal_mask, line_mask)
            for obj in visual_objects
        ]
        total_object_frames += paint_frames + fade_frames

    object_timelines = _build_object_timelines(
        visual_objects,
        object_reveal_masks,
        total_object_frames,
        colorize_mode,
        frame_rate,
    )

    hand_coord_x, hand_coord_y = 0, 0
    global_frame = 0
    object_phase_total = max(
        1,
        sum(t.draw_frames + t.fill_frames + t.transition_frames for t in object_timelines),
    )
    object_phase_written = 0

    _progress(30)

    for object_idx, obj in enumerate(visual_objects):
        timeline = object_timelines[object_idx] if object_idx < len(object_timelines) else ObjectTimeline(1, 0)
        ordered_grid_indices = _order_grid_indices_nearest(
            obj.grid_indices,
            all_centers,
            current_pos,
        )
        sketch_frames_for_object = timeline.draw_frames
        if sketch_frames_for_object <= 0:
            sketch_frames_for_object = 1 if ordered_grid_indices else 0

        processed = 0
        for frame_idx in range(sketch_frames_for_object):
            target_idx = min(
                len(ordered_grid_indices),
                int((frame_idx + 1) * len(ordered_grid_indices) / max(1, sketch_frames_for_object)),
            )
            if target_idx <= processed:
                target_idx = min(len(ordered_grid_indices), processed + 1)

            for best_global in ordered_grid_indices[processed:target_idx]:
                grid_idx = cut_black_indices[best_global]
                rvs = int(grid_idx[0] * split_len)
                rhs = int(grid_idx[1] * split_len)

                grid_thresh = grid_of_cuts[grid_idx[0]][grid_idx[1]]
                img_cell = img[rvs:rvs+split_len, rhs:rhs+split_len]
                temp_drawing = _paint_grid_cell(
                    grid_thresh,
                    img_cell,
                    paper_color,
                    ink_color,
                    art_filter,
                    stroke_width,
                )
                drawn_frame[rvs:rvs+split_len, rhs:rhs+split_len] = temp_drawing

                hand_coord_x = rhs + split_len // 2
                hand_coord_y = rvs + split_len // 2
                current_pos = all_centers[best_global]

            processed = target_idx
            transform = (lambda frm, off: _apply_zoom(frm, global_frame + off, tot_frames_video)) if camera_effect == "zoom" else None
            _write_frame_with_hand(
                vwriter,
                drawn_frame,
                hand,
                hand_mask_inv,
                hand_ht,
                hand_wd,
                target_ht,
                target_wd,
                hand_coord_x,
                hand_coord_y,
                hand_ox,
                hand_oy,
                transform=transform,
            )
            global_frame += 1
            object_phase_written += 1

        if colorize_mode and object_idx < len(object_reveal_masks):
            object_color_mask = object_reveal_masks[object_idx]
            object_line_mask = line_mask & obj.mask
            paint_frames_for_object = timeline.fill_frames
            transform = (lambda frm, off: _apply_zoom(frm, global_frame + off, tot_frames_video)) if camera_effect == "zoom" else None
            (hand_coord_x, hand_coord_y), written = _apply_object_coloring(
                vwriter,
                img,
                drawn_frame,
                object_color_mask,
                object_line_mask,
                hand,
                hand_mask_inv,
                hand_ht,
                hand_wd,
                target_ht,
                target_wd,
                paint_frames_for_object,
                (hand_coord_x, hand_coord_y),
                hand_ox=hand_ox,
                hand_oy=hand_oy,
                transform=transform,
            )
            global_frame += written
            object_phase_written += written

        pct_span = 55 if colorize_mode else 60
        _progress(min(88, 30 + int(pct_span * object_phase_written / object_phase_total)))

    # ── 11. Frame final = imagem original respeitando transparência ─────────
    # Alguns PNGs com alpha guardam RGB "oculto" (ex.: verde) em pixels transparentes.
    # Se copiarmos o BGR direto, esse fundo pode vazar no frame final.
    # Aqui compomos a imagem final sobre o papel usando a máscara binária.
    if colorize_mode:
        final_frame = drawn_frame.copy()
    elif paint_mask is not None:
        final_frame = np.full(img.shape, paper_color, dtype=np.uint8)
        visible = paint_mask > 0
        final_frame[visible] = img[visible]
    else:
        final_frame = img.copy()

    drawn_frame[:, :, :] = final_frame
    for _ in range(end_frames):
        frame_out = drawn_frame.copy()
        if camera_effect == "zoom":
            frame_out = _apply_zoom(frame_out, global_frame, tot_frames_video)
        vwriter.write(frame_out)
        global_frame += 1

    vwriter.release()
    _progress(90)

    # ── 12. Converter raw mp4v → H.264 via FFmpeg ─
    ok_conv = _convert_to_h264(raw_path, video_path)
    _safe_remove(raw_path)
    if not ok_conv:
        # fallback: usa o raw diretamente
        if os.path.exists(raw_path):
            os.rename(raw_path, video_path)
        else:
            return None, "Falha ao converter vídeo para H.264."

    _progress(93)

    # ── 13. Mixar áudio ───────────────────────────
    if audio_path and os.path.exists(audio_path):
        muxed = video_path.replace(".mp4", "_voice.mp4")
        ok = _mux_audio(video_path, audio_path, muxed)
        if ok and os.path.exists(muxed):
            _safe_remove(video_path)
            os.rename(muxed, video_path)

    _progress(96)

    # ── 14. Trilha de fundo ───────────────────────
    if bg_music and bg_music != "none":
        bg_path = os.path.join(BASE_DIR, "static", "audio", f"{bg_music}.mp3")
        if os.path.exists(bg_path):
            mixed = _mix_background_music(video_path, bg_path)
            if mixed:
                _safe_remove(video_path)
                os.rename(mixed, video_path)

    _progress(100)
    return video_path, "Vídeo gerado com sucesso."


# ─────────────────────────────────────────────
# Helpers internos
# ─────────────────────────────────────────────

def _generate_tts(text: str, voice: str, output_dir: str) -> Optional[str]:
    """Gera TTS via engine/audio — suporta Edge TTS."""
    try:
        from engine.audio import generate_tts_audio
        output_path = os.path.join(output_dir, f"tts_{uuid.uuid4().hex[:8]}.mp3")

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(generate_tts_audio(text, voice, output_path))
        finally:
            loop.close()

        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            return output_path
    except Exception as e:
        print(f"[Pipeline] TTS falhou: {e}")
    return None


def _convert_to_h264(input_path: str, output_path: str) -> bool:
    """Converte vídeo mp4v para H.264 via FFmpeg."""
    ffmpeg_exe = get_ffmpeg_path()
    try:
        cmd = [
            ffmpeg_exe, "-y", "-i", input_path,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            output_path,
        ]
        # Oculta janela de console no Windows (UX)
        creation_flags = 0
        if os.name == "nt":
            creation_flags = 0x08000000 # subprocess.CREATE_NO_WINDOW

        proc = subprocess.run(cmd, capture_output=True, timeout=600, creationflags=creation_flags)
        if proc.returncode != 0:
            err = proc.stderr.decode('utf-8', errors='replace')
            print(f"[Pipeline Error] _convert_to_h264 falhou.\nComando: {' '.join(cmd)}\nErro: {err}")
        return proc.returncode == 0 and os.path.exists(output_path)
    except Exception as e:
        print(f"[Pipeline Exception] _convert_to_h264: {e}")
        return False


def _mux_audio(video_path: str, audio_path: str, output_path: str) -> bool:
    """Combina vídeo (sem áudio) + áudio com FFmpeg."""
    ffmpeg_exe = get_ffmpeg_path()
    try:
        cmd = [
            ffmpeg_exe, "-y",
            "-i", video_path,
            "-i", audio_path,
            "-c:v", "copy",
            "-c:a", "aac",
            "-movflags", "+faststart",
            output_path,
        ]
        # Oculta janela de console no Windows (UX)
        creation_flags = 0
        if os.name == "nt":
            creation_flags = 0x08000000 # subprocess.CREATE_NO_WINDOW

        proc = subprocess.run(cmd, capture_output=True, timeout=300, creationflags=creation_flags)
        if proc.returncode != 0:
            err = proc.stderr.decode('utf-8', errors='replace')
            print(f"[Pipeline Error] _mux_audio falhou.\nComando: {' '.join(cmd)}\nErro: {err}")
        return proc.returncode == 0
    except Exception as e:
        print(f"[Pipeline Exception] _mux_audio: {e}")
        return False


def _video_has_audio(video_path: str) -> bool:
    """Verifica se o vídeo contém stream de áudio via ffprobe."""
    try:
        probe_exe = _get_ffprobe_path()
        creation_flags = 0
        if os.name == "nt":
            creation_flags = 0x08000000  # subprocess.CREATE_NO_WINDOW
        cmd = [
            probe_exe,
            "-v", "error",
            "-select_streams", "a",
            "-show_entries", "stream=codec_type",
            "-of", "json",
            video_path,
        ]
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            creationflags=creation_flags,
        )
        if proc.returncode != 0:
            return False
        payload = json.loads(proc.stdout.decode("utf-8", errors="replace") or "{}")
        return any(s.get("codec_type") == "audio" for s in payload.get("streams", []))
    except Exception:
        return False


def _get_ffprobe_path() -> str:
    """Delega ao resolver central (autoridade única ffmpeg/ffprobe)."""
    return get_ffprobe_path()


def _probe_media_signature(video_path: str) -> Optional[dict]:
    """Coleta assinatura de streams para decidir concat com copy sem drift."""
    try:
        probe_exe = _get_ffprobe_path()
        creation_flags = 0
        if os.name == "nt":
            creation_flags = 0x08000000  # subprocess.CREATE_NO_WINDOW

        cmd = [
            probe_exe,
            "-v",
            "error",
            "-show_streams",
            "-of",
            "json",
            video_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=30, creationflags=creation_flags)
        if proc.returncode != 0:
            return None
        payload = json.loads(proc.stdout.decode("utf-8", errors="replace"))
        streams = payload.get("streams", [])
        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if not video_stream:
            return None
        return {
            "v_codec": video_stream.get("codec_name"),
            "v_pix_fmt": video_stream.get("pix_fmt"),
            "width": video_stream.get("width"),
            "height": video_stream.get("height"),
            "r_frame_rate": video_stream.get("r_frame_rate"),
            "a_codec": audio_stream.get("codec_name") if audio_stream else None,
            "a_sample_rate": audio_stream.get("sample_rate") if audio_stream else None,
            "a_channels": audio_stream.get("channels") if audio_stream else None,
        }
    except Exception:
        return None


def _parse_fps(raw_rate: Optional[str], default: str = "30") -> str:
    """Converte fração de fps (ex.: 30000/1001) para string decimal."""
    if not raw_rate:
        return default
    try:
        if "/" in raw_rate:
            num, den = raw_rate.split("/", 1)
            den_f = float(den)
            if den_f == 0:
                return default
            value = float(num) / den_f
            if value <= 0:
                return default
            return f"{value:.6f}".rstrip("0").rstrip(".")
        value = float(raw_rate)
        if value <= 0:
            return default
        return f"{value:.6f}".rstrip("0").rstrip(".")
    except Exception:
        return default


def _can_concat_copy(video_paths: list) -> Tuple[bool, str, Optional[dict]]:
    """Valida compatibilidade total de streams para concat demuxer com -c copy."""
    if not video_paths:
        return False, "lista vazia", None

    base = _probe_media_signature(video_paths[0])
    if not base:
        return False, "ffprobe indisponível ou stream inválida no primeiro arquivo", None

    for vp in video_paths[1:]:
        current = _probe_media_signature(vp)
        if not current:
            return False, f"ffprobe falhou em {os.path.basename(vp)}", base
        if current != base:
            return False, f"incompatibilidade de stream em {os.path.basename(vp)}", base

    return True, "", base


def _mix_background_music(video_path: str, bg_path: str) -> Optional[str]:
    """Adiciona trilha de fundo ao vídeo via FFmpeg.
    Se o vídeo não tiver stream de áudio, usa apenas a trilha de fundo.
    """
    ffmpeg_exe = get_ffmpeg_path()
    mixed = video_path.replace(".mp4", "_bg.mp4")
    try:
        has_audio = _video_has_audio(video_path)
        if has_audio:
            # Mistura áudio existente + trilha de fundo
            cmd = [
                ffmpeg_exe, "-y",
                "-i", video_path,
                "-stream_loop", "-1",
                "-i", bg_path,
                "-filter_complex",
                (
                    f"[0:a]aresample=async=1:first_pts=0[main];"
                    f"[1:a]volume={BG_MUSIC_VOLUME},aresample=async=1:first_pts=0[bg];"
                    "[main][bg]amix=inputs=2:duration=first:dropout_transition=2,"
                    "aresample=async=1:first_pts=0[aout]"
                ),
                "-map", "0:v:0",
                "-map", "[aout]",
                "-c:v", "copy",
                "-c:a", "aac",
                "-ar", "48000",
                "-ac", "2",
                "-movflags", "+faststart",
                "-shortest",
                mixed,
            ]
        else:
            # Vídeo sem áudio: adiciona apenas a trilha de fundo
            cmd = [
                ffmpeg_exe, "-y",
                "-i", video_path,
                "-stream_loop", "-1",
                "-i", bg_path,
                "-filter_complex",
                f"[1:a]volume={BG_MUSIC_VOLUME},aresample=async=1:first_pts=0[aout]",
                "-map", "0:v:0",
                "-map", "[aout]",
                "-c:v", "copy",
                "-c:a", "aac",
                "-ar", "48000",
                "-ac", "2",
                "-movflags", "+faststart",
                "-shortest",
                mixed,
            ]
        # Oculta janela de console no Windows (UX)
        creation_flags = 0
        if os.name == "nt":
            creation_flags = 0x08000000 # subprocess.CREATE_NO_WINDOW

        proc = subprocess.run(cmd, capture_output=True, timeout=300, creationflags=creation_flags)
        if proc.returncode == 0 and os.path.exists(mixed):
            return mixed
        else:
            err = proc.stderr.decode('utf-8', errors='replace')
            print(f"[Pipeline Error] _mix_background_music falhou.\nComando: {' '.join(cmd)}\nErro: {err}")
    except Exception as e:
        print(f"[Pipeline Exception] _mix_background_music: {e}")
    return None


def _merge_videos(video_paths: list, output_path: str) -> bool:
    """Concatena múltiplos vídeos com FFmpeg."""
    ffmpeg_exe = get_ffmpeg_path()
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        list_path = f.name
        for vp in video_paths:
            f.write(f"file '{os.path.abspath(vp)}'\n")
    try:
        creation_flags = 0
        if os.name == "nt":
            creation_flags = 0x08000000  # subprocess.CREATE_NO_WINDOW

        can_copy, reason, base_sig = _can_concat_copy(video_paths)
        target_fps = _parse_fps((base_sig or {}).get("r_frame_rate"), default="30")
        has_audio = bool((base_sig or {}).get("a_codec")) or _video_has_audio(video_paths[0])

        if can_copy and has_audio:
            # Evita drift acumulado de AAC entre múltiplos segmentos:
            # mantém vídeo em copy e normaliza/reencoda somente o áudio no merge final.
            copy_video_reencode_audio_cmd = [
                ffmpeg_exe, "-y",
                "-f", "concat",
                "-safe", "0",
                "-fflags", "+genpts",
                "-avoid_negative_ts", "make_zero",
                "-i", list_path,
                "-map", "0:v:0",
                "-map", "0:a:0",
                "-c:v", "copy",
                "-af", "aresample=async=1:first_pts=0",
                "-c:a", "aac",
                "-ar", "48000",
                "-ac", "2",
                "-movflags", "+faststart",
                output_path,
            ]
            hybrid_proc = subprocess.run(
                copy_video_reencode_audio_cmd,
                capture_output=True,
                timeout=600,
                creationflags=creation_flags,
            )
            if hybrid_proc.returncode == 0 and os.path.exists(output_path):
                return True

            hybrid_err = hybrid_proc.stderr.decode("utf-8", errors="replace")
            print(
                "[Pipeline Warning] concat (video copy + audio normalize) falhou; usando fallback reencode total.\n"
                f"Comando: {' '.join(copy_video_reencode_audio_cmd)}\nErro: {hybrid_err}"
            )
            _safe_remove(output_path)
        elif can_copy:
            copy_cmd = [
                ffmpeg_exe, "-y",
                "-f", "concat",
                "-safe", "0",
                "-fflags", "+genpts",
                "-i", list_path,
                "-c", "copy",
                "-movflags", "+faststart",
                output_path,
            ]
            copy_proc = subprocess.run(copy_cmd, capture_output=True, timeout=600, creationflags=creation_flags)
            if copy_proc.returncode == 0 and os.path.exists(output_path):
                return True

            copy_err = copy_proc.stderr.decode("utf-8", errors="replace")
            print(
                "[Pipeline Warning] concat -c copy falhou; usando fallback com normalizacao.\n"
                f"Comando: {' '.join(copy_cmd)}\nErro: {copy_err}"
            )
            _safe_remove(output_path)
        else:
            print(f"[Pipeline] concat -c copy desativado: {reason}")

        fallback_cmd = [
            ffmpeg_exe, "-y",
            "-f", "concat",
            "-safe", "0",
            "-fflags", "+genpts",
            "-avoid_negative_ts", "make_zero",
            "-i", list_path,
            "-map", "0:v:0",
            "-vf", "format=yuv420p",
            "-r", target_fps,
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
        ]
        if has_audio:
            fallback_cmd += [
                "-map", "0:a:0",
                "-af", "aresample=async=1:first_pts=0",
                "-c:a", "aac",
                "-ar", "48000",
                "-ac", "2",
            ]
        fallback_cmd += ["-movflags", "+faststart", output_path]

        proc = subprocess.run(fallback_cmd, capture_output=True, timeout=600, creationflags=creation_flags)
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="replace")
            print(f"[Pipeline Error] _merge_videos falhou.\nComando: {' '.join(fallback_cmd)}\nErro: {err}")
        return proc.returncode == 0 and os.path.exists(output_path)
    except Exception as e:
        print(f"[Pipeline Exception] _merge_videos: {e}")
        return False
    finally:
        _safe_remove(list_path)


def merge_videos_local(video_paths: list, bg_music: str = "none") -> Tuple[Optional[str], str]:
    """
    Merge local de múltiplos vídeos. Salva em VIDEOS_DIR.
    Returns: (output_path, message)
    """
    if not video_paths:
        return None, "Nenhum vídeo para mesclar."

    output_path = os.path.join(VIDEOS_DIR, f"merged_{uuid.uuid4().hex[:8]}.mp4")
    ok = _merge_videos(video_paths, output_path)
    if not ok:
        return None, "Falha ao mesclar vídeos."

    if bg_music and bg_music != "none":
        bg_path = os.path.join(BASE_DIR, "static", "audio", f"{bg_music}.mp3")
        if os.path.exists(bg_path):
            mixed = _mix_background_music(output_path, bg_path)
            if mixed:
                _safe_remove(output_path)
                os.rename(mixed, output_path)

    return output_path, "Vídeos mesclados com sucesso."


def _get_stroke_color(art_filter: str):
    if art_filter == "neon_blue":
        return (255, 100, 0)
    return (0, 0, 0)


def _apply_bw(frame):
    import cv2
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def _apply_sepia(frame):
    import numpy as np
    import cv2
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    sepia = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR).astype(float)
    sepia[:, :, 2] *= 1.0
    sepia[:, :, 1] *= 0.8
    sepia[:, :, 0] *= 0.6
    return sepia.clip(0, 255).astype("uint8")


def _safe_remove(path: str):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except Exception:
        pass
