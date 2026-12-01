import io
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageOps


@dataclass(frozen=True)
class ImageQuality:
    # Mesures utilisées pour décider si l'image est exploitable.
    blur_score: float
    brightness: float
    contrast: float
    readable: bool
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class PreprocessingResult:
    # Résultat complet, avec conservation de la preuve originale.
    original: Image.Image
    processed: Image.Image
    quality: ImageQuality
    document_detected: bool


class ImagePreprocessor:
    """Prepare a document image while retaining the source used for compliance."""

    # Bedrock Converse limite chaque image à 5 Mio. Une marge évite d'atteindre
    # exactement la limite du service.
    MAX_IMAGE_BYTES = 3_800_000
    JPEG_QUALITIES = (90, 85, 80, 75, 70, 65, 60, 55, 50)

    def __init__(
        self,
        *,
        scale: float = 2.0,
        max_dimension: int = 4096,
        blur_threshold: float = 80.0,
        min_brightness: float = 35.0,
        max_brightness: float = 225.0,
        min_contrast: float = 25.0,
    ) -> None:
        if scale <= 0:
            raise ValueError("scale must be greater than zero")
        if max_dimension < 2:
            raise ValueError("max_dimension must be at least 2")

        self.scale = scale
        self.max_dimension = max_dimension
        self.blur_threshold = blur_threshold
        self.min_brightness = min_brightness
        self.max_brightness = max_brightness
        self.min_contrast = min_contrast

    def preprocess(self, image: Image.Image) -> Image.Image:
        """Return the OCR-ready image, preserving the historical public API."""
        # Version simple : retourne uniquement l'image prête pour l'OCR.
        return self.preprocess_with_report(image).processed

    @classmethod
    def to_bounded_jpeg_bytes(cls, image: Image.Image) -> bytes:
        """Encode une image JPEG sous la limite acceptée par Bedrock."""
        prepared = image.convert("RGB")

        while True:
            smallest_content = b""
            for quality in cls.JPEG_QUALITIES:
                buffer = io.BytesIO()
                prepared.save(
                    buffer,
                    format="JPEG",
                    quality=quality,
                    optimize=True,
                )
                content = buffer.getvalue()
                if len(content) <= cls.MAX_IMAGE_BYTES:
                    return content
                smallest_content = content

            # Si la compression seule ne suffit pas, réduit les dimensions en
            # fonction du dépassement constaté, tout en gardant une marge.
            width, height = prepared.size
            if width <= 2 and height <= 2:
                raise ValueError(
                    "Unable to encode image below the Bedrock size limit"
                )

            ratio = (cls.MAX_IMAGE_BYTES / len(smallest_content)) ** 0.5
            scale = min(0.9, ratio * 0.95)
            prepared = prepared.resize(
                (
                    max(2, int(width * scale)),
                    max(2, int(height * scale)),
                ),
                Image.Resampling.LANCZOS,
            )

    def preprocess_with_report(self, image: Image.Image) -> PreprocessingResult:
        """Return the original, OCR-ready image and objective quality indicators."""
        if image.width < 2 or image.height < 2:
            raise ValueError("Image dimensions must be at least 2x2 pixels")

        # Corrige l'orientation donnée par le téléphone ou le scanner.
        original = ImageOps.exif_transpose(image).convert("RGB").copy()
        source = np.asarray(original)

        # Détecte les bords du document et le remet à plat.
        corrected, document_detected = self._correct_perspective(source)

        # Corrige une légère inclinaison restante.
        corrected = self._deskew(corrected)

        # Mesure la qualité avant d'améliorer artificiellement l'image.
        gray = cv2.cvtColor(corrected, cv2.COLOR_RGB2GRAY)
        quality = self._measure_quality(gray)

        # Prépare une version optimisée pour la lecture OCR.
        processed = self._enhance_for_ocr(gray)
        processed_rgb = cv2.cvtColor(processed, cv2.COLOR_GRAY2RGB)

        return PreprocessingResult(
            original=original,
            processed=Image.fromarray(processed_rgb),
            quality=quality,
            document_detected=document_detected,
        )

    def _enhance_for_ocr(self, gray: np.ndarray) -> np.ndarray:
        height, width = gray.shape
        scale = min(
            self.scale,
            self.max_dimension / max(width, height),
        )
        resized = cv2.resize(
            gray,
            None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA,
        )

        # Améliore le contraste local en conservant les éléments pâles.
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        contrasted = clahe.apply(resized)

        # Renforce légèrement les contours des caractères.
        softened = cv2.GaussianBlur(contrasted, (0, 0), sigmaX=1.0)
        return cv2.addWeighted(contrasted, 1.4, softened, -0.4, 0)

    def _measure_quality(self, gray: np.ndarray) -> ImageQuality:
        # Une variance faible du Laplacien indique généralement du flou.
        blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        brightness = float(gray.mean())
        contrast = float(gray.std())

        warnings: list[str] = []
        if blur_score < self.blur_threshold:
            warnings.append("image_blurry")
        if brightness < self.min_brightness:
            warnings.append("image_too_dark")
        elif brightness > self.max_brightness:
            warnings.append("image_too_bright")
        if contrast < self.min_contrast:
            warnings.append("contrast_too_low")

        return ImageQuality(
            blur_score=round(blur_score, 2),
            brightness=round(brightness, 2),
            contrast=round(contrast, 2),
            readable=not warnings,
            warnings=tuple(warnings),
        )

    @staticmethod
    def _correct_perspective(image: np.ndarray) -> tuple[np.ndarray, bool]:
        # Recherche le plus grand contour rectangulaire ressemblant à un document.
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        edges = cv2.Canny(blurred, 50, 150)
        edges = cv2.morphologyEx(
            edges,
            cv2.MORPH_CLOSE,
            np.ones((5, 5), dtype=np.uint8),
        )

        contours, _ = cv2.findContours(
            edges,
            cv2.RETR_LIST,
            cv2.CHAIN_APPROX_SIMPLE,
        )
        image_area = image.shape[0] * image.shape[1]

        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:10]:
            if cv2.contourArea(contour) < image_area * 0.20:
                continue

            perimeter = cv2.arcLength(contour, True)
            polygon = cv2.approxPolyDP(contour, 0.02 * perimeter, True)
            if len(polygon) == 4 and cv2.isContourConvex(polygon):
                return ImagePreprocessor._warp_document(
                    image,
                    polygon.reshape(4, 2).astype(np.float32),
                ), True

        return image.copy(), False

    @staticmethod
    def _warp_document(image: np.ndarray, points: np.ndarray) -> np.ndarray:
        # Range les coins dans l'ordre : haut-gauche jusqu'à bas-gauche.
        ordered = np.zeros((4, 2), dtype=np.float32)
        point_sums = points.sum(axis=1)
        point_differences = np.diff(points, axis=1).reshape(-1)

        ordered[0] = points[np.argmin(point_sums)]
        ordered[2] = points[np.argmax(point_sums)]
        ordered[1] = points[np.argmin(point_differences)]
        ordered[3] = points[np.argmax(point_differences)]

        top_left, top_right, bottom_right, bottom_left = ordered
        width = max(
            np.linalg.norm(bottom_right - bottom_left),
            np.linalg.norm(top_right - top_left),
        )
        height = max(
            np.linalg.norm(top_right - bottom_right),
            np.linalg.norm(top_left - bottom_left),
        )
        target_width = max(2, int(round(width)))
        target_height = max(2, int(round(height)))

        destination = np.array(
            [
                [0, 0],
                [target_width - 1, 0],
                [target_width - 1, target_height - 1],
                [0, target_height - 1],
            ],
            dtype=np.float32,
        )
        transform = cv2.getPerspectiveTransform(ordered, destination)
        return cv2.warpPerspective(
            image,
            transform,
            (target_width, target_height),
            borderMode=cv2.BORDER_REPLICATE,
        )

    @staticmethod
    def _deskew(image: np.ndarray) -> np.ndarray:
        # Estime l'angle dominant à partir des zones sombres, principalement le texte.
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        _, binary = cv2.threshold(
            gray,
            0,
            255,
            cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU,
        )
        coordinates = np.column_stack(np.where(binary > 0))
        if len(coordinates) < 20:
            return image

        angle = cv2.minAreaRect(coordinates[:, ::-1].astype(np.float32))[-1]
        angle = -(90 + angle) if angle < -45 else -angle

        # Ignore les angles trop grands, qui peuvent représenter la mise en page.
        if abs(angle) < 0.1 or abs(angle) > 15:
            return image

        height, width = image.shape[:2]
        rotation = cv2.getRotationMatrix2D(
            (width / 2.0, height / 2.0),
            angle,
            1.0,
        )
        return cv2.warpAffine(
            image,
            rotation,
            (width, height),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
        )

