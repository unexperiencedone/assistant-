"""A downloaded Windows copy must clear the internet mark from its .NET DLLs (windows/unblock.py)."""

import tempfile
import unittest
from pathlib import Path

from assistant import host  # noqa: F401  (makes this system's package importable)
from nova_windows.unblock import MARK, unblock_dotnet


class Unblock(unittest.TestCase):
    """On Linux the mark is an ordinary file called "x.dll:Zone.Identifier", on NTFS a
    stream of x.dll; the same path reaches both."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def dll(self, name: str, marked: bool = True) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"MZ")
        if marked:
            Path(f"{path}{MARK}").write_text("[ZoneTransfer]\nZoneId=3\n")
        return path

    def test_clears_every_dotnet_folder_and_keeps_the_dlls(self):
        dlls = [self.dll("pythonnet/runtime/Python.Runtime.dll"),
                self.dll("clr_loader/ffi/dlls/amd64/ClrLoader.dll"),
                self.dll("webview/lib/Microsoft.Web.WebView2.Core.dll")]
        self.assertEqual(unblock_dotnet(self.root), 3)
        for path in dlls:
            self.assertTrue(path.exists())
            self.assertFalse(Path(f"{path}{MARK}").exists())
        self.assertEqual(unblock_dotnet(self.root), 0)   # the second start has nothing to do

    def test_leaves_other_files_alone(self):
        other = self.dll("somewhere/else.dll")
        self.dll("webview/lib/plain.dll", marked=False)
        self.assertEqual(unblock_dotnet(self.root), 0)
        self.assertTrue(Path(f"{other}{MARK}").exists())

    def test_missing_folders_are_fine(self):
        self.assertEqual(unblock_dotnet(self.root / "nothing"), 0)


if __name__ == "__main__":
    unittest.main()
