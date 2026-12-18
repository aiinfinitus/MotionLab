"""Release readiness R3C-1A: PyMuPDF -> pypdfium2 remediation tests.

Proves /api/extract_pdf keeps its contract after removing the AGPL
PyMuPDF dependency in favor of pypdfium2 (Apache-2.0/BSD-3-Clause).
"""
import base64
import importlib
import io
import json
import os
import re
import sys
import unittest

from PIL import Image, ImageDraw

from app_desktop import app


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_APP = os.path.dirname(BASE_DIR)


def _make_pdf(pages):
    """Build an in-memory PDF from a list of PIL images (72dpi -> pt=px)."""
    buf = io.BytesIO()
    first, rest = pages[0], pages[1:]
    first.save(buf, format="PDF", save_all=True, append_images=rest)
    return buf.getvalue()


def _solid_page(w, h, color, mark=None):
    img = Image.new("RGB", (w, h), color)
    if mark:
        d = ImageDraw.Draw(img)
        d.rectangle(mark[0], fill=mark[1])
    return img


def _post_pdf(client, pdf_bytes, clean=""):
    return client.post(
        "/api/extract_pdf",
        data={"pdf": (io.BytesIO(pdf_bytes), "doc.pdf"), "clean_pdf_margins": clean},
        content_type="multipart/form-data",
    )


def _decode(data_uri):
    assert data_uri.startswith("data:image/jpeg;base64,")
    raw = base64.b64decode(data_uri.split(",", 1)[1])
    return Image.open(io.BytesIO(raw))


class TestDependencyBoundary(unittest.TestCase):
    def test_requirements_boundary(self):
        reqs = open(os.path.join(REPO_APP, "requirements.txt"), encoding="utf-8").read()
        self.assertIn("pypdfium2", reqs)
        self.assertNotRegex(reqs, r"(?i)pymupdf")

    def test_runtime_source_has_no_fitz(self):
        src = open(os.path.join(REPO_APP, "app_desktop.py"), encoding="utf-8").read()
        self.assertNotRegex(src, r"(?m)^\s*(import|from)\s+(fitz|pymupdf)\b")
        self.assertIn("pypdfium2", src)


class TestExtractPdfEndpoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()

    def test_single_page_jpeg_rgb(self):
        pdf = _make_pdf([_solid_page(200, 100, (10, 120, 200))])
        resp = _post_pdf(self.client, pdf)
        data = json.loads(resp.get_data(as_text=True))
        self.assertTrue(data["ok"], data)
        self.assertEqual(len(data["images"]), 1)
        img = _decode(data["images"][0])
        self.assertEqual(img.format, "JPEG")
        self.assertEqual(img.mode, "RGB")
        self.assertGreater(img.width, 0)
        self.assertGreater(img.height, 0)

    def test_scale_2x_dimensions(self):
        pdf = _make_pdf([_solid_page(200, 100, (0, 0, 0))])
        data = json.loads(_post_pdf(self.client, pdf).get_data(as_text=True))
        img = _decode(data["images"][0])
        self.assertEqual((img.width, img.height), (400, 200))

    def test_multipage_order(self):
        colors = [(200, 0, 0), (0, 200, 0), (0, 0, 200)]
        pdf = _make_pdf([_solid_page(60, 40, c) for c in colors])
        data = json.loads(_post_pdf(self.client, pdf).get_data(as_text=True))
        self.assertEqual(len(data["images"]), 3)
        # deterministic order check: each decoded page matches its source color
        for uri, (r, g, b) in zip(data["images"], colors):
            px = _decode(uri).convert("RGB").getpixel((5, 5))
            self.assertAlmostEqual(px[0] / 255, r / 255, delta=0.35)
            self.assertAlmostEqual(px[1] / 255, g / 255, delta=0.35)
            self.assertAlmostEqual(px[2] / 255, b / 255, delta=0.35)

    def test_page_cap_15(self):
        pdf = _make_pdf([_solid_page(30, 30, (i % 256, 0, 0)) for i in range(16)])
        data = json.loads(_post_pdf(self.client, pdf).get_data(as_text=True))
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["images"]), 15)

    def test_clean_margins(self):
        # page with a dark block in the bottom-right corner (inside clean zone)
        img = _solid_page(200, 200, (255, 255, 255), mark=([(190, 195), (199, 199)], (0, 0, 0)))
        pdf = _make_pdf([img])

        dirty = json.loads(_post_pdf(self.client, pdf, clean="false").get_data(as_text=True))
        clean = json.loads(_post_pdf(self.client, pdf, clean="true").get_data(as_text=True))

        img_dirty = _decode(dirty["images"][0]).convert("RGB")
        img_clean = _decode(clean["images"][0]).convert("RGB")

        w, h = img_dirty.width, img_dirty.height
        probe = (w - 20, h - 10)  # inside the clean rectangle region

        px_dirty = img_dirty.getpixel(probe)
        px_clean = img_clean.getpixel(probe)
        self.assertLess(sum(px_dirty), 3 * 200, "marker should survive without cleaning")
        self.assertGreater(min(px_clean), 240, "cleaned region must be white")

    def test_invalid_pdf(self):
        resp = _post_pdf(self.client, b"not a pdf at all \x00\x01")
        data = json.loads(resp.get_data(as_text=True))
        self.assertFalse(data["ok"])
        self.assertIn("error", data)

    def test_missing_file(self):
        resp = self.client.post("/api/extract_pdf", data={}, content_type="multipart/form-data")
        data = json.loads(resp.get_data(as_text=True))
        self.assertFalse(data["ok"])

    def test_works_with_fitz_blocked(self):
        """Endpoint must not secretly fall back to PyMuPDF."""
        real_import = __builtins__["__import__"] if isinstance(__builtins__, dict) else __builtins__.__import__

        def guarded_import(name, *args, **kwargs):
            if name.split(".")[0] in ("fitz", "pymupdf"):
                raise ImportError("fitz blocked by test")
            return real_import(name, *args, **kwargs)

        import builtins
        old = builtins.__import__
        builtins.__import__ = guarded_import
        try:
            pdf = _make_pdf([_solid_page(50, 50, (1, 2, 3))])
            data = json.loads(_post_pdf(self.client, pdf).get_data(as_text=True))
            self.assertTrue(data["ok"], data)
            self.assertEqual(len(data["images"]), 1)
        finally:
            builtins.__import__ = old


if __name__ == "__main__":
    unittest.main()
