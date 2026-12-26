import unittest

from open_e import gif


class GifTest(unittest.TestCase):
    def test_pixel_is_classic_43_byte_gif(self):
        self.assertEqual(len(gif.PIXEL), 43)
        self.assertTrue(gif.PIXEL.startswith(b"GIF89a"))
        self.assertTrue(gif.PIXEL.endswith(b";"))

    def test_padded_has_comment_block(self):
        self.assertTrue(gif.PADDED.startswith(b"GIF89a"))
        self.assertTrue(gif.PADDED.endswith(b";"))
        self.assertIn(b"\x21\xfe", gif.PADDED)
        self.assertEqual(len(gif.PADDED), 43 + 64)

    def test_stream_split_lands_inside_comment(self):
        self.assertGreater(gif.STREAM_SPLIT, len(gif.HEAD))
        self.assertLess(gif.STREAM_SPLIT, len(gif.HEAD) + 64)
