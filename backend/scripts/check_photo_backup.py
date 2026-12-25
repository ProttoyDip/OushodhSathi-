"""Is NVIDIA's text reader answering, and what does it find in one photo? Run from the repo root:
backend/.venv/Scripts/python backend/scripts/check_photo_backup.py eval/photos/own_24.jpg"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")
from app import ocr_check  # noqa: E402
from app.agent import _prepare  # noqa: E402
from app.ocr_reader import find_medicines  # noqa: E402

if __name__ == "__main__":
    photo = Path(sys.argv[1]).read_bytes()
    try:
        lines, model = ocr_check.read_lines(_prepare(photo, 1600)[0])
    except ocr_check.OcrUnavailable as e:
        sys.exit(f"FAIL: the backup reader is not answering ({e})")
    found = find_medicines(lines)
    print(f"{'PASS' if found else 'FAIL'}: {model} read {len(lines)} lines")
    for f in found:
        print(f"  {f.brand} {f.strength} (confidence {f.confidence})")
