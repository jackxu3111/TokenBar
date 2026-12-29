from pathlib import Path
import tempfile
import unittest
import zipfile

from package_release import package


class PackageTest(unittest.TestCase):
    def test_metadata_and_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, binary, mode in [('TokenBar.app', 'Contents/MacOS/TokenBar', 0o755),
                                       ('TokenBar-win-x64', 'TokenBar.exe', 0o644)]:
                folder = Path(tmp)/name
                target = folder/binary
                target.parent.mkdir(parents=True)
                target.write_bytes(b'demo')
                (folder/'.DS_Store').touch()
                (folder/'._file').touch()
                with zipfile.ZipFile(package(folder)) as archive:
                    self.assertEqual(archive.namelist(), [name+'/'+binary])
                    info = archive.infolist()[0]
                    self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertEqual(info.extra, b'')
                    self.assertEqual((info.external_attr >> 16) & 0o777, mode)
                    self.assertEqual(archive.read(info), b'demo')

    def test_reject_unrelated_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                package(Path(tmp))
