
import cv2
import numpy as np
from typing import List, Tuple, Generator, Optional
from .vectorize import Path
from .path_sampler import PathSampler
from .hand import HandAsset


class SketchRenderer:
    """
    Renderiza animações whiteboard a partir de paths vetoriais.

    Melhorias de qualidade vs versão original:
    - step_size menor (1.5px) para traço mais fluido
    - last_draw_pos resetado corretamente ao entrar em travel
    - stroke_width padrão aumentado para 2 (mais legível)
    - Ponto inicial de cada stroke desenhado com cv2.circle de raio correto
    """

    def __init__(self, width: int, height: int, fps: int = 30):
        self.width = width
        self.height = height
        self.fps = fps
        self.canvas = np.ones((height, width, 3), dtype=np.uint8) * 255

    def render(
        self,
        paths: List[Path],
        hand_asset: Optional[HandAsset],
        duration_sec: float,
        stroke_width: int = 2,
        stroke_color: Tuple[int, int, int] = (0, 0, 0),
    ) -> Generator[np.ndarray, None, None]:
        """Gera frames da animação whiteboard."""
        if not paths:
            return

        # ── Montagem da sequência de movimentos ──────────────────────────
        all_movements: List[Tuple[Tuple[int, int], bool]] = []
        last_pos = None

        for path in paths:
            # step_size 1.5px → traço mais suave e contínuo
            sampled = PathSampler.sample_path(path.points, step_size=1.5)
            if not sampled:
                continue

            start_pos = sampled[0]

            if last_pos is not None:
                # Movimento de travel entre paths (não desenha)
                travel_steps = int(
                    np.linalg.norm(np.array(start_pos) - np.array(last_pos)) / 10.0
                )
                if travel_steps > 0:
                    travel_pts = np.linspace(
                        last_pos, start_pos, travel_steps, endpoint=False
                    ).astype(int)
                    for tp in travel_pts:
                        all_movements.append((tuple(tp), False))

            for p in sampled:
                all_movements.append((p, True))

            last_pos = sampled[-1]

        total_steps = len(all_movements)
        if total_steps == 0:
            return

        # ── Cálculo de tempo ─────────────────────────────────────────────
        total_frames = max(1, int(duration_sec * self.fps))
        steps_per_frame = total_steps / total_frames

        # ── Render frame a frame ─────────────────────────────────────────
        current_step_idx = 0
        steps_accumulator = 0.0
        self.canvas.fill(255)
        last_draw_pos: Optional[Tuple[int, int]] = None
        prev_was_drawing = False
        current_hand_pos = all_movements[0][0] if all_movements else (0, 0)

        for _ in range(total_frames):
            steps_accumulator += steps_per_frame
            steps_to_do = int(steps_accumulator)
            steps_accumulator -= steps_to_do

            for _ in range(steps_to_do):
                if current_step_idx >= total_steps:
                    break

                pt, is_drawing = all_movements[current_step_idx]
                current_hand_pos = pt

                if is_drawing:
                    if last_draw_pos is not None and prev_was_drawing:
                        # Continua traço: linha do ponto anterior ao atual
                        cv2.line(
                            self.canvas,
                            last_draw_pos,
                            pt,
                            stroke_color,
                            stroke_width,
                            cv2.LINE_AA,
                        )
                    else:
                        # Início de novo stroke: ponto isolado
                        cv2.circle(
                            self.canvas,
                            pt,
                            max(1, stroke_width // 2),
                            stroke_color,
                            -1,
                            cv2.LINE_AA,
                        )
                    last_draw_pos = pt
                    prev_was_drawing = True
                else:
                    # Travel: reseta last_draw_pos para não conectar paths separados
                    last_draw_pos = None
                    prev_was_drawing = False

                current_step_idx += 1

            frame = self.canvas.copy()

            if hand_asset:
                frame = hand_asset.overlay(
                    frame, current_hand_pos[0], current_hand_pos[1]
                )

            yield frame
