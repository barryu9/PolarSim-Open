"""Normal, editable path names with explicit Windows extended-length file I/O."""
import ntpath
import os
from pathlib import Path as StandardPath, PurePath


def plain_windows_path(value):
    if value[:8].lower() == '\\\\?\\unc\\':
        return '\\\\' + value[8:]
    if value.startswith('\\\\?\\') and len(value) > 6 and value[5] == ':':
        return value[4:]
    return value


def extended_windows_path(value):
    """Only absolute, normalized paths may use the Windows extended namespace."""
    value = ntpath.abspath(value)
    if value.startswith('\\\\?\\'):
        return value
    if value.startswith('\\\\'):
        return '\\\\?\\UNC\\' + value[2:]
    return '\\\\?\\' + value


if os.name == 'nt':
    class StoragePath(type(StandardPath())):
        def __init__(self, *segments):
            # Keep lexical paths normal for containment checks, JSON and ZIP names.
            super().__init__(*(plain_windows_path(str(s) if isinstance(s, PurePath) else os.fspath(s)) for s in segments))

        def __fspath__(self):
            value = str(self)
            return extended_windows_path(value) if self.is_absolute() else value

        def iterdir(self):
            with os.scandir(self) as entries:
                names = [entry.name for entry in entries]
            for name in names:
                yield self/name
else:
    StoragePath = StandardPath
