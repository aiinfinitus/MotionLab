
import cv2
import numpy as np
from dataclasses import dataclass
from typing import List, Tuple, Optional
import math

@dataclass
class Path:
    points: List[Tuple[int, int]]
    is_closed: bool = False
    area: float = 0.0


class TraceEngine:
    """
    Converte imagens raster em paths vetoriais para animação whiteboard.

    Pipeline de qualidade profissional:
      1. Redimensiona para resolução de trabalho (~960px no maior lado)
      2. Bilateral filter  → suaviza preservando bordas reais
      3. Gaussian blur     → reduz textura e ruído de alta frequência
      4. Canny             → detecta apenas bordas estruturais (não binariza tudo)
      5. Morfologia CLOSE  → fecha lacunas nos contornos
      6. Morfologia DILATE → engrossa ligeiramente para contornos mais sólidos
      7. findContours RETR_EXTERNAL  → ignora buracos internos (evita ruído topológico)
      8. Filtragem por área mínima   → remove microcontornos/ruído
      9. approxPolyDP com epsilon alto → simplificação agressiva de pontos
     10. Ordenação espacial nearest-neighbor
    """

    # ── Presets de qualidade por tipo de imagem ──────────────────────────
    #
    # "photo"   → imagens fotográficas (pessoas, multidão, paisagens)
    #             Filtro bilateral mais forte, Canny mais conservador,
    #             área mínima maior — evita textura de pele/roupa/fundo
    #
    # "drawing" → desenhos, diagramas, slides, capturas de tela
    #             Menos blur, Canny mais sensível, área mínima menor
    #
    # "auto"    → padrão: usa "photo" (mais seguro para conteúdo desconhecido)
    #
    QUALITY_PRESETS = {
        "photo": dict(
            WORK_SIZE=800,
            BILATERAL_D=11,   # janela maior → suaviza mais textura
            BILATERAL_SC=90,
            BILATERAL_SS=90,
            BLUR_KSIZE=5,     # blur mais forte pré-Canny
            CANNY_LO=40,      # limiar mais alto → ignora bordas fracas (textura)
            CANNY_HI=130,
            MORPH_CLOSE_K=4,
            MORPH_DILATE_K=2,
            MIN_AREA=200,     # área mínima maior → remove microdetalhes de textura
            MIN_PERIM=40,
            EPSILON_RATIO=0.018,  # simplificação mais agressiva
            MAX_PATHS=400,
        ),
        "drawing": dict(
            WORK_SIZE=960,
            BILATERAL_D=7,
            BILATERAL_SC=60,
            BILATERAL_SS=60,
            BLUR_KSIZE=3,
            CANNY_LO=25,
            CANNY_HI=80,
            MORPH_CLOSE_K=3,
            MORPH_DILATE_K=2,
            MIN_AREA=60,
            MIN_PERIM=15,
            EPSILON_RATIO=0.010,
            MAX_PATHS=700,
        ),
        "auto": None,  # resolve para "photo" em runtime
    }

    # Parâmetros padrão (modo "photo" — mais seguro para imagens desconhecidas)
    WORK_SIZE       = 800
    BILATERAL_D     = 11
    BILATERAL_SC    = 90
    BILATERAL_SS    = 90
    BLUR_KSIZE      = 5
    CANNY_LO        = 40
    CANNY_HI        = 130
    MORPH_CLOSE_K   = 4
    MORPH_DILATE_K  = 2
    MIN_AREA        = 200
    MIN_PERIM       = 40
    EPSILON_RATIO   = 0.018
    MAX_PATHS       = 400

    def __init__(self, high_contrast_threshold: int = 200, min_path_len: int = 20,
                 quality_mode: str = "auto"):
        self.threshold = high_contrast_threshold
        self.min_path_len = min_path_len
        # Aplica preset se solicitado
        preset_key = quality_mode if quality_mode in ("photo", "drawing") else "photo"
        preset = self.QUALITY_PRESETS[preset_key]
        if preset:
            for k, v in preset.items():
                setattr(self, k, v)

    # ──────────────────────────────────────────────
    # Pré-processamento — núcleo do pipeline
    # ──────────────────────────────────────────────

    def _preprocess(self, img: np.ndarray) -> np.ndarray:
        """
        Recebe imagem BGR e retorna mapa binário de bordas limpas (uint8, 0/255).
        Resultado: apenas bordas estruturais relevantes, sem microruído.
        """
        if len(img.shape) == 3:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        else:
            gray = img.copy()

        # 1. Bilateral filter: preserva bordas, suprime textura/ruído de superfície
        gray = cv2.bilateralFilter(gray, self.BILATERAL_D, self.BILATERAL_SC, self.BILATERAL_SS)

        # 2. Gaussian blur leve: reduz frequências altas residuais antes do Canny
        gray = cv2.GaussianBlur(gray, (self.BLUR_KSIZE, self.BLUR_KSIZE), 0)

        # 3. Canny: detecta bordas reais (não binariza toda a textura como adaptiveThreshold)
        edges = cv2.Canny(gray, self.CANNY_LO, self.CANNY_HI)

        # 4. CLOSE: fecha pequenos buracos nos contornos para traços contínuos
        k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (self.MORPH_CLOSE_K, self.MORPH_CLOSE_K))
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, k_close)

        # 5. DILATE leve: engrossa ligeiramente o traço — reduz fragmentação
        k_dilate = cv2.getStructuringElement(cv2.MORPH_RECT, (self.MORPH_DILATE_K, self.MORPH_DILATE_K))
        edges = cv2.dilate(edges, k_dilate, iterations=1)

        return edges

    # ──────────────────────────────────────────────
    # Ordenação espacial dos paths
    # ──────────────────────────────────────────────

    def _path_start_end(self, path: Path) -> Tuple[Tuple[int, int], Tuple[int, int]]:
        if not path.points:
            return (0, 0), (0, 0)
        return path.points[0], path.points[-1]

    def _order_paths_nearest_neighbor(self, paths: List[Path]) -> List[Path]:
        if len(paths) <= 1:
            return paths

        remaining = paths.copy()

        def bbox_key(path: Path):
            xs = [p[0] for p in path.points]
            ys = [p[1] for p in path.points]
            return (min(ys), min(xs))

        remaining.sort(key=bbox_key)
        ordered = [remaining.pop(0)]

        def dist(p1: Tuple[int, int], p2: Tuple[int, int]) -> float:
            return math.hypot(p1[0] - p2[0], p1[1] - p2[1])

        while remaining:
            last_end = self._path_start_end(ordered[-1])[1]
            best_idx = 0
            best_d = float('inf')
            for i, candidate in enumerate(remaining):
                start, _ = self._path_start_end(candidate)
                d = dist(last_end, start)
                if d < best_d:
                    best_d = d
                    best_idx = i
            ordered.append(remaining.pop(best_idx))

        return ordered

    def _cluster_paths_by_row(self, paths: List[Path]) -> List[List[Path]]:
        if len(paths) <= 1:
            return [paths]

        def bbox(path: Path) -> Tuple[int, int, int, int]:
            xs = [p[0] for p in path.points]
            ys = [p[1] for p in path.points]
            return (min(xs), min(ys), max(xs), max(ys))

        bboxes = [bbox(p) for p in paths]
        heights = [by - ty for (_, ty, _, by) in bboxes]

        if not heights:
            return [paths]

        median_h = np.median(heights)
        gap_threshold = max(40, median_h * 1.0)

        ordered = sorted(zip(paths, bboxes), key=lambda item: (item[1][1], item[1][0]))

        clusters: List[List[Path]] = []
        current_cluster: List[Path] = []
        last_top = None

        for path, (lx, ty, rx, by) in ordered:
            if last_top is None or (ty - last_top) <= gap_threshold:
                current_cluster.append(path)
            else:
                clusters.append(current_cluster)
                current_cluster = [path]
            last_top = ty

        if current_cluster:
            clusters.append(current_cluster)

        return clusters

    def _order_paths_spatial(self, paths: List[Path]) -> List[Path]:
        if len(paths) <= 1:
            return paths

        clusters = self._cluster_paths_by_row(paths)

        ordered: List[Path] = []
        for cluster in clusters:
            cluster_sorted = sorted(cluster, key=lambda p: min(pt[0] for pt in p.points))
            ordered.extend(self._order_paths_nearest_neighbor(cluster_sorted))

        return ordered

    # ──────────────────────────────────────────────
    # Ponto de entrada principal
    # ──────────────────────────────────────────────

    def process_image(self, image_path: str, max_dimension: int = 1920) -> List[Path]:
        """
        Carrega a imagem, aplica o pipeline de qualidade e retorna paths ordenados.
        Os paths já estão em coordenadas da imagem original (scale aplicado de volta).
        """
        img = cv2.imread(image_path)
        if img is None:
            stream = open(image_path, "rb")
            bytes_data = bytearray(stream.read())
            numpy_array = np.asarray(bytes_data, dtype=np.uint8)
            img = cv2.imdecode(numpy_array, cv2.IMREAD_UNCHANGED)
            stream.close()

        if img is None:
            raise ValueError(f"Could not load image: {image_path}")

        # Remove canal alpha se presente
        if len(img.shape) == 3 and img.shape[2] == 4:
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

        orig_h, orig_w = img.shape[:2]

        # Redimensiona para resolução de trabalho (mais rápido, menos ruído)
        work_scale = 1.0
        work_max = min(self.WORK_SIZE, max_dimension)
        if orig_h > work_max or orig_w > work_max:
            work_scale = work_max / max(orig_h, orig_w)
            work_img = cv2.resize(img, (int(orig_w * work_scale), int(orig_h * work_scale)))
        else:
            work_img = img.copy()

        # Pipeline de pré-processamento de qualidade
        edges = self._preprocess(work_img)

        # Encontra contornos externos apenas (RETR_EXTERNAL ignora buracos internos ruidosos)
        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        # Fator de escala de volta para coordenadas originais (ou resolução de render)
        # O render vai lidar com o resize; aqui mantemos na escala de trabalho
        # e repassamos os paths — o pipeline.py já redimensiona a imagem para render

        paths: List[Path] = []

        if contours:
            for cnt in contours:
                area = cv2.contourArea(cnt)

                # Filtro por área mínima — remove microcontornos e ruído pontual
                if area < self.MIN_AREA:
                    continue

                perim = cv2.arcLength(cnt, True)
                if perim < self.MIN_PERIM:
                    continue

                # Simplificação agressiva: epsilon = 1.2% do perímetro
                # Resulta em traços limpos e fluidos, sem microoscilações
                epsilon = self.EPSILON_RATIO * perim
                approx = cv2.approxPolyDP(cnt, epsilon, True)

                # Filtra resultado ainda curto após simplificação
                if len(approx) < 2:
                    continue

                # Escala de volta para coordenadas da imagem original
                if work_scale != 1.0:
                    inv = 1.0 / work_scale
                    points = [(int(pt[0][0] * inv), int(pt[0][1] * inv)) for pt in approx]
                else:
                    points = [(int(pt[0][0]), int(pt[0][1])) for pt in approx]

                paths.append(Path(
                    points=points,
                    is_closed=True,
                    area=area / (work_scale ** 2),
                ))

        # Ordena do maior para o menor (formas principais primeiro, detalhes depois)
        # Isso faz a animação começar pelas estruturas principais da imagem
        paths.sort(key=lambda p: p.area, reverse=True)

        # Limita ao máximo de paths para evitar animações lentas demais em imagens complexas
        # Os menores (microdetalhes residuais) são descartados
        if len(paths) > self.MAX_PATHS:
            paths = paths[:self.MAX_PATHS]

        # Reordena espacialmente dentro do conjunto filtrado
        paths = self._order_paths_spatial(paths)

        return paths
