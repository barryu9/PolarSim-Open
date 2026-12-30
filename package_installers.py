"""Publish Windows scripts with native line endings and unambiguous encodings."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent


def copy_installers(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for source in (ROOT / 'install').iterdir():
        if not source.is_file():
            continue
        target = destination / source.name
        if source.suffix.lower() in ('.cmd', '.ps1'):
            text = source.read_text(encoding='utf-8-sig')
            # CMD must use CRLF; keep localized messages in BOM-marked PowerShell.
            encoding = 'ascii' if source.suffix.lower() == '.cmd' else 'utf-8-sig'
            target.write_bytes(text.replace('\n', '\r\n').encode(encoding))
        else:
            shutil.copy2(source, target)
