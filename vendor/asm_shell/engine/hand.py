
import cv2
import numpy as np
from dataclasses import dataclass
from typing import Tuple, Optional
import os

@dataclass
class HandConfig:
    name: str
    image_path: str
    mask_path: str
    tip_offset: Tuple[int, int] = (0, 0)

class HandAsset:
    """
    Manages loading, preprocessing, and overlaying of hand assets.
    """
    def __init__(self, config: HandConfig):
        self.config = config
        self.image = None
        self.mask = None
        self.mask_inv = None
        self.height = 0
        self.width = 0
        self._loaded = False
        self.load()

    def load(self):
        """Loads and preprocesses the hand image and mask."""
        if not os.path.exists(self.config.image_path):
            print(f"Warning: Hand image not found at {self.config.image_path}")
            return

        stream = open(self.config.image_path, "rb")
        bytes_data = bytearray(stream.read())
        numpy_array = np.asarray(bytes_data, dtype=np.uint8)
        self.image = cv2.imdecode(numpy_array, cv2.IMREAD_UNCHANGED)
        stream.close()
        
        if self.image is None:
            return

        if self.image.shape[2] == 4:
            self.image = self.image[:, :, :3]

        if os.path.exists(self.config.mask_path):
            stream = open(self.config.mask_path, "rb")
            bytes_data = bytearray(stream.read())
            numpy_array = np.asarray(bytes_data, dtype=np.uint8)
            mask_orig = cv2.imdecode(numpy_array, cv2.IMREAD_GRAYSCALE)
            stream.close()
        else:
            mask_orig = np.ones((self.image.shape[0], self.image.shape[1]), dtype=np.uint8) * 255

        coords = cv2.findNonZero(mask_orig)
        if coords is not None:
            x, y, w, h = cv2.boundingRect(coords)
            self.image = self.image[y:y+h, x:x+w]
            mask_orig = mask_orig[y:y+h, x:x+w]
        
        self.mask = mask_orig.astype(float) / 255.0
        self.mask_inv = 1.0 - self.mask
        
        for c in range(3):
            self.image[:, :, c] = self.image[:, :, c] * (self.mask > 0)
            
        self.height, self.width = self.image.shape[:2]
        self._loaded = True

    def overlay(self, canvas: np.ndarray, target_x: int, target_y: int) -> np.ndarray:
        """
        Overlays the hand onto the canvas such that the pen tip
        is at (target_x, target_y).
        """
        if not self._loaded:
            return canvas
            
        tl_x = target_x - self.config.tip_offset[0]
        tl_y = target_y - self.config.tip_offset[1]
        
        h_canvas, w_canvas = canvas.shape[:2]
        
        x_start = max(0, tl_x)
        y_start = max(0, tl_y)
        x_end = min(w_canvas, tl_x + self.width)
        y_end = min(h_canvas, tl_y + self.height)
        
        if x_start >= x_end or y_start >= y_end:
            return canvas
            
        local_x_start = max(0, -tl_x)
        local_y_start = max(0, -tl_y)
        local_x_end = local_x_start + (x_end - x_start)
        local_y_end = local_y_start + (y_end - y_start)
        
        hand_slice = self.image[local_y_start:local_y_end, local_x_start:local_x_end]
        mask_inv_slice = self.mask_inv[local_y_start:local_y_end, local_x_start:local_x_end]
        
        roi = canvas[y_start:y_end, x_start:x_end].astype(float)
        
        if len(mask_inv_slice.shape) == 2 and len(roi.shape) == 3:
             mask_inv_slice = np.stack([mask_inv_slice]*3, axis=-1)
             
        blended = roi * mask_inv_slice + hand_slice
        canvas[y_start:y_end, x_start:x_end] = blended.astype(np.uint8)
        
        return canvas
