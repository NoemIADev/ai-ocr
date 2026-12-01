import io
import unittest

import numpy as np
from PIL import Image

from app.services.image_preprocessor import ImagePreprocessor


class BoundedJpegBytesTests(unittest.TestCase):
    def test_limits_processed_image_dimensions(self) -> None:
        image = Image.new("RGB", (4000, 3000), "white")

        result = ImagePreprocessor().preprocess_with_report(image)

        self.assertEqual(result.processed.size, (4096, 3072))

    def test_uses_configured_scale_for_small_images(self) -> None:
        image = Image.new("RGB", (640, 480), "white")

        result = ImagePreprocessor().preprocess_with_report(image)

        self.assertEqual(result.processed.size, (1280, 960))

    def test_keeps_encoded_image_below_bedrock_limit(self) -> None:
        random_pixels = np.random.default_rng(42).integers(
            0,
            256,
            size=(3000, 3000, 3),
            dtype=np.uint8,
        )
        image = Image.fromarray(random_pixels, mode="RGB")

        content = ImagePreprocessor.to_bounded_jpeg_bytes(image)

        self.assertLessEqual(len(content), ImagePreprocessor.MAX_IMAGE_BYTES)
        with Image.open(io.BytesIO(content)) as encoded:
            self.assertEqual(encoded.format, "JPEG")

    def test_preserves_dimensions_when_image_already_fits(self) -> None:
        image = Image.new("RGB", (640, 480), "white")

        content = ImagePreprocessor.to_bounded_jpeg_bytes(image)

        with Image.open(io.BytesIO(content)) as encoded:
            self.assertEqual(encoded.size, image.size)


class PdfPreprocessingTests(unittest.TestCase):
    @staticmethod
    def pdf_bytes(colors=("red", "blue"), size=(120, 80)):
        pages = [Image.new("RGB", size, color) for color in colors]
        buffer = io.BytesIO()
        pages[0].save(buffer, format="PDF", save_all=True, append_images=pages[1:])
        return buffer.getvalue()

    def test_renders_every_page_in_order_and_retains_full_page(self):
        from unittest.mock import patch
        processor = ImagePreprocessor(pdf_dpi=72, scale=1)
        with patch.object(processor, "_correct_perspective", side_effect=AssertionError("PDF must not be cropped")):
            reports = processor.preprocess_document(self.pdf_bytes())
        self.assertEqual(len(reports), 2)
        for report in reports:
            self.assertEqual(report.original.size, (120, 80))
            self.assertEqual(report.processed.size, (120, 80))
            self.assertEqual(report.original.mode, "RGB")
        self.assertGreater(reports[0].original.getpixel((30, 30))[0], 240)
        self.assertGreater(reports[1].original.getpixel((30, 30))[2], 240)

    def test_bounds_render_dimensions_before_preprocessing(self):
        processor = ImagePreprocessor(pdf_dpi=300, max_dimension=200)
        report = processor.preprocess_document(self.pdf_bytes(colors=("white",), size=(600, 400)))[0]
        self.assertLessEqual(max(report.original.size), 200)
        self.assertLessEqual(max(report.processed.size), 200)

    def test_rejects_excess_pages_without_silently_truncating(self):
        with self.assertRaisesRegex(ValueError, "1 to 1 pages"):
            ImagePreprocessor(max_pdf_pages=1).preprocess_document(self.pdf_bytes())

    def test_rejects_empty_and_broken_pdf(self):
        for content in (b"", b"%PDF-1.7\nbroken"):
            with self.subTest(content=content), self.assertRaises(ValueError):
                ImagePreprocessor().preprocess_document(content)

    def test_accepts_image_bytes_as_one_page(self):
        buffer = io.BytesIO()
        Image.new("RGB", (100, 80), "white").save(buffer, format="PNG")
        reports = ImagePreprocessor(scale=1).preprocess_document(buffer.getvalue())
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0].original.size, (100, 80))


if __name__ == "__main__":
    unittest.main()
