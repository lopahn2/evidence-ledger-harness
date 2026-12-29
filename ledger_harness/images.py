"""Showing a drawing to the model: a picture file, or a PDF page as a picture.

Engineering sets carry much of their content as drawings: plans, sections,
schedules printed on a sheet. A sheet shown whole is too coarse to read
dimensions from, so a view can be a region of the sheet, and it can carry
rulers in the sheet's own pixels so that positions read from one view can be
found again in another and measured.

The picture is prepared here, in the harness, and handed to the model as an
image; nothing is installed in the task's container.
"""

from __future__ import annotations

import base64
import dataclasses
import io

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff")
MAX_SIDE = 1568          # longer sides are scaled down before the model sees them anyway
MAX_PIXELS = 60_000_000  # refuse to decode absurd sheets
PDF_RENDER_SIDE = 3400   # a PDF page is drawn this large, then cropped


class ImageError(ValueError):
    """The file cannot be shown as a picture."""


@dataclasses.dataclass
class View:
    data: str            # base64
    mime: str
    sheet: tuple[int, int]             # the whole sheet, in pixels
    box: tuple[int, int, int, int]     # the part shown, in sheet pixels
    scale: float                       # shown pixels per sheet pixel

    def describe(self, path: str, page: int | None) -> str:
        where = f"{path}" + (f" p.{page}" if page else "")
        left, top, right, bottom = self.box
        whole = (left, top, right, bottom) == (0, 0, *self.sheet)
        part = "the whole sheet" if whole else f"x {left}-{right}, y {top}-{bottom}"
        return (f"{where}: sheet {self.sheet[0]} x {self.sheet[1]} px; showing {part}"
                f" at {self.scale:.2f}x. Give `region` in sheet pixels or as fractions"
                " (0-1) to look closer.")


def is_image(path: str) -> bool:
    return path.lower().endswith(IMAGE_EXTENSIONS)


def _open(data: bytes, path: str, page: int | None):
    try:
        from PIL import Image  # pylint: disable=import-outside-toplevel
    except ImportError:
        raise ImageError("pictures cannot be shown here (Pillow is not installed)") from None
    if path.lower().endswith(".pdf") or data[:5] == b"%PDF-":
        try:
            import pypdfium2  # pylint: disable=import-outside-toplevel
        except ImportError:
            raise ImageError("PDF pages cannot be drawn here (pypdfium2 is not"
                             " installed)") from None
        document = pypdfium2.PdfDocument(data)
        number = page or 1
        if not 1 <= number <= len(document):
            raise ImageError(f"{path} has pages 1..{len(document)}, not {number}")
        sheet = document[number - 1]
        width, height = sheet.get_size()
        scale = PDF_RENDER_SIDE / max(width, height, 1)
        return sheet.render(scale=scale).to_pil().convert("RGB")
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        image = Image.open(io.BytesIO(data))
        if getattr(image, "n_frames", 1) > 1 and page:
            image.seek(min(page, image.n_frames) - 1)
        image.load()
    except Exception as exc:  # pylint: disable=broad-exception-caught
        raise ImageError(f"{path} is not a picture this tool can open:"
                         f" {type(exc).__name__}") from None
    if image.mode not in ("RGB", "L"):
        background = Image.new("RGB", image.size, "white")
        rgba = image.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        image = background
    return image


def _box(region, size: tuple[int, int]) -> tuple[int, int, int, int]:
    width, height = size
    if not region:
        return 0, 0, width, height
    try:
        left, top, right, bottom = (float(v) for v in region)
    except (TypeError, ValueError):
        raise ImageError("region must be [left, top, right, bottom]") from None
    if max(left, top, right, bottom) <= 1.0:      # fractions of the sheet
        left, right = left * width, right * width
        top, bottom = top * height, bottom * height
    left, right = sorted((max(0, min(width, left)), max(0, min(width, right))))
    top, bottom = sorted((max(0, min(height, top)), max(0, min(height, bottom))))
    if right - left < 8 or bottom - top < 8:
        raise ImageError("region is empty: give [left, top, right, bottom] inside the"
                         f" sheet ({width} x {height} px)")
    return int(left), int(top), int(right), int(bottom)


def _step(span: int) -> int:
    """A round ruler step that gives roughly eight ticks across the view."""
    for step in (10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000):
        if span / step <= 10:
            return step
    return 10000


def _rulers(image, box: tuple[int, int, int, int], scale: float):
    """Draws rulers in sheet pixels on the top and left edges, with faint grid lines."""
    from PIL import Image, ImageDraw  # pylint: disable=import-outside-toplevel
    margin = 34
    left, top, right, bottom = box
    canvas = Image.new("RGB", (image.width + margin, image.height + margin), "white")
    canvas.paste(image.convert("RGB"), (margin, margin))
    draw = ImageDraw.Draw(canvas, "RGBA")
    step_x, step_y = _step(right - left), _step(bottom - top)
    x = (left // step_x + 1) * step_x if left % step_x else left
    while x <= right:
        at = margin + int(round((x - left) * scale))
        draw.line([(at, margin - 7), (at, margin)], fill=(200, 0, 0, 255), width=1)
        draw.line([(at, margin), (at, canvas.height)], fill=(200, 0, 0, 46), width=1)
        draw.text((at + 2, 2), str(x), fill=(170, 0, 0, 255))
        x += step_x
    y = (top // step_y + 1) * step_y if top % step_y else top
    while y <= bottom:
        at = margin + int(round((y - top) * scale))
        draw.line([(margin - 7, at), (margin, at)], fill=(200, 0, 0, 255), width=1)
        draw.line([(margin, at), (canvas.width, at)], fill=(200, 0, 0, 46), width=1)
        draw.text((1, at + 1), str(y), fill=(170, 0, 0, 255))
        y += step_y
    return canvas


def view(data: bytes, path: str, page: int | None = None, region=None,
         grid: bool = False) -> View:
    """Prepares one view of a sheet: whole or a region, scaled for reading."""
    from PIL import Image  # pylint: disable=import-outside-toplevel
    sheet = _open(data, path, page)
    box = _box(region, sheet.size)
    part = sheet.crop(box)
    longest = max(part.size)
    limit = MAX_SIDE - (34 if grid else 0)
    # a small region is enlarged so that fine print is drawn with more pixels
    scale = min(limit / longest, 3.0) if longest < limit else limit / longest
    if abs(scale - 1.0) > 0.01:
        part = part.resize((max(1, round(part.width * scale)),
                            max(1, round(part.height * scale))), Image.LANCZOS)
    else:
        scale = 1.0
    if grid:
        part = _rulers(part, box, scale)
    out = io.BytesIO()
    part.convert("RGB").save(out, "PNG", optimize=True)
    mime = "image/png"
    if out.tell() > 3_500_000:        # a photograph: PNG would be too heavy
        out = io.BytesIO()
        part.convert("RGB").save(out, "JPEG", quality=88)
        mime = "image/jpeg"
    return View(base64.b64encode(out.getvalue()).decode(), mime, sheet.size, box, scale)
