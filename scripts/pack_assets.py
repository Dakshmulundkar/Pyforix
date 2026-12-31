"""Pack the locally bundled viewer after Vite. The public demo remains standalone."""

import lzma
from pathlib import Path

assets = Path(__file__).resolve().parents[1] / "src/pyforix/api/static/assets"
for source in assets.iterdir():
    if source.suffix not in {".js", ".css"} or source.is_symlink():
        raise ValueError("Unexpected viewer asset")
    original = source.read_bytes()
    packed = lzma.compress(original, preset=6)
    if lzma.decompress(packed) != original:
        raise ValueError("Asset verification failed")
    source.with_suffix(source.suffix + ".xz").write_bytes(packed)
    source.unlink()
