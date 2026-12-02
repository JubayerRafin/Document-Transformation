"""A picture placed with no visible size is left out of the figure stage instead of failing the job
(MuPDF "Invalid bandwriter header dimensions", 2026-12-03)."""
import unittest

import pymupdf

from extraction.figures import visible


def page_with_sliver():
    doc = pymupdf.open()
    page = doc.new_page(width=792, height=612)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
    pix.clear_with(200)
    page.insert_image(pymupdf.Rect(37, 37, 754.5598, 439), pixmap=pix)
    page.insert_image(pymupdf.Rect(754.5598, 37, 754.5599, 439), pixmap=pix, keep_proportion=False)
    return doc, page


class VisibleFigureTest(unittest.TestCase):
    def test_sliver_and_off_page_boxes_are_not_visible(self):
        doc, page = page_with_sliver()
        boxes = [info['bbox'] for info in page.get_image_info()]
        self.assertEqual([visible(page, b) for b in boxes], [True, False])
        self.assertFalse(visible(page, (900, 0, 950, 50)))       # outside the page
        self.assertFalse(visible(page, (0, 0, 0, 0)))
        self.assertFalse(visible(page, None))
        self.assertTrue(visible(page, (780, 10, 900, 40)))       # partly outside, still visible
        # Every box the check lets through can be cropped and saved.
        for b in boxes + [(780, 10, 900, 40)]:
            if visible(page, b):
                page.get_pixmap(matrix=pymupdf.Matrix(150 / 72, 150 / 72), clip=pymupdf.Rect(b), alpha=False).tobytes('png')
        # Cropping the sliver itself fails with PyMuPDF 1.27 (the GPU server's version); others draw nothing.
        doc.close()


if __name__ == '__main__':
    unittest.main()
