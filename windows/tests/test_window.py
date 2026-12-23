"""The Windows half on its own: what can be checked without a Windows desktop."""

import unittest

from assistant import host  # noqa: F401  (makes nova_windows importable)


class OverlayPlacement(unittest.TestCase):
    def test_topmost_goes_to_windows_as_a_pointer_sized_handle(self):
        # A plain -1 went as 32 bits, SetWindowPos refused it, and the overlay stayed
        # at pywebview's DPI-doubled size.
        import ctypes

        from nova_windows import window as shell

        self.assertEqual(ctypes.sizeof(shell._HWND_TOPMOST), ctypes.sizeof(ctypes.c_void_p))
        self.assertEqual(shell._HWND_TOPMOST.value, ctypes.c_void_p(-1).value)   # all bits set, 64 of them


if __name__ == "__main__":
    unittest.main()
