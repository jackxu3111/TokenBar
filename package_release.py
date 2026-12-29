"""Package a fresh app build without inheriting local timestamps or file metadata."""
from pathlib import Path
import sys
import zipfile


def package(folder):
    if folder.is_symlink() or not folder.is_dir() or folder.name not in ('TokenBar.app', 'TokenBar-win-x64'):
        raise ValueError('Expected a TokenBar build directory')
    archive = folder.with_suffix('.zip')
    with zipfile.ZipFile(archive, 'w') as bundle:
        for path in sorted(folder.rglob('*')):
            if path.is_symlink():
                raise ValueError('Unexpected symlink in build')
            if not path.is_file() or path.name == '.DS_Store' or path.name.startswith('._'):
                continue
            # ZipInfo defaults to the ZIP epoch and has no UID/GID or extra fields.
            info = zipfile.ZipInfo(path.relative_to(folder.parent).as_posix())
            info.create_system = 3
            executable = path == folder / 'Contents/MacOS/TokenBar'
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            bundle.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    return archive


if __name__ == '__main__':
    print(package(Path(sys.argv[1])))
