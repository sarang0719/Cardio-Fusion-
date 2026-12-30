"""Read text from scanned PDFs and images with the tesseract OCR engine (optional system package)."""
import io, shutil

MAX_OCR_PAGES = 30
NOT_INSTALLED = 'OCR is not installed on this server (tesseract is missing). Type the key results into the results box.'

def available():
    return shutil.which('tesseract') is not None

def _ocr_png_or_image(data):
    import pytesseract
    from PIL import Image
    with Image.open(io.BytesIO(data)) as img:
        return pytesseract.image_to_string(img.convert('L'), lang='eng')

def extract(content, mime):
    """Return (text, note). note explains why no text was produced, or is '' on success."""
    if not available():
        return '', NOT_INSTALLED
    try:
        if mime == 'application/pdf':
            import pymupdf
            pages = []
            with pymupdf.open(stream=content, filetype='pdf') as doc:
                for page in list(doc)[:MAX_OCR_PAGES]:
                    pages.append(_ocr_png_or_image(page.get_pixmap(dpi=200).tobytes('png')))
            text = '\n'.join(pages)
        else:
            text = _ocr_png_or_image(content)
    except Exception:
        return '', 'The file could not be read as an image or scan. Type the key results into the results box.'
    if not text.strip():
        return '', 'No text was recognised in the file. Check the scan quality or type the key results.'
    return text, ''
