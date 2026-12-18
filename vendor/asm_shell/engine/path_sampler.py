
import numpy as np
from typing import List, Tuple

class PathSampler:
    """
    Handles sampling of paths into equidistant points for smooth rendering.
    """
    
    @staticmethod
    def sample_path(points: List[Tuple[int, int]], step_size: float = 2.0) -> List[Tuple[int, int]]:
        """
        Resamples a list of points (polyline) so that the distance between
        consecutive points is approximately step_size.
        """
        if len(points) < 2:
            return points
            
        sampled_points = [points[0]]
        current_idx = 0
        
        pts = np.array(points, dtype=np.float32)
        
        n_points = len(pts)
        if n_points < 2:
            return points

        dists = np.sqrt(np.sum(np.diff(pts, axis=0)**2, axis=1))
        cum_dists = np.insert(np.cumsum(dists), 0, 0)
        total_len = cum_dists[-1]
        
        num_steps = int(total_len / step_size)
        if num_steps <= 1:
             return points

        new_dists = np.linspace(0, total_len, num_steps)
        
        new_xs = np.interp(new_dists, cum_dists, pts[:, 0])
        new_ys = np.interp(new_dists, cum_dists, pts[:, 1])
        
        resampled = np.column_stack((new_xs, new_ys)).astype(int)
        
        return [tuple(p) for p in resampled]
