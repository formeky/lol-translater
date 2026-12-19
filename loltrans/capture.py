'''Screen capture helpers (ROI only).'''
from __future__ import annotations

import base64
import ctypes
import io
import sys
from pathlib import Path

from PIL import Image, ImageGrab


def set_dpi_awareness() -> None:
    '''Must run before Tk or ImageGrab so coordinates are physical pixels.'''
    if sys.platform != 'win32':
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def grab(region) -> Image.Image:
    '''Grab [x1, y1, x2, y2] screen pixels. Returns an RGB PIL image.'''
    if len(region) != 4:
        raise ValueError('region must be [x1, y1, x2, y2]')
    x1, y1, x2, y2 = (int(v) for v in region)
    if x2 <= x1 or y2 <= y1:
        raise ValueError(f'invalid region: {region}')
    img = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)
    return img.convert('RGB')


def png_bytes(image: Image.Image) -> bytes:
    '''Encode a PIL image to PNG bytes.'''
    buf = io.BytesIO()
    image.save(buf, format='PNG', optimize=False)
    return buf.getvalue()


def png_data_url(image: Image.Image) -> str:
    '''Return a data:image/png;base64,... URL for the image.'''
    return 'data:image/png;base64,' + base64.b64encode(png_bytes(image)).decode('ascii')


def screen_size() -> tuple[int, int]:
    '''Primary screen size in physical pixels (call after set_dpi_awareness).'''
    if sys.platform == 'win32':
        return int(ctypes.windll.user32.GetSystemMetrics(0)), int(ctypes.windll.user32.GetSystemMetrics(1))
    import tkinter as tk
    r = tk.Tk()
    r.withdraw()
    size = (r.winfo_screenwidth(), r.winfo_screenheight())
    r.destroy()
    return size


def save_image(image: Image.Image, path: str | Path) -> Path:
    '''Save the image as PNG, create parent directories, and return the final path.'''
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    image.save(p, format='PNG')
    return p

