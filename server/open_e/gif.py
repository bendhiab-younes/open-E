"""A 1x1 transparent GIF, plus a padded copy that can be streamed slowly.

The padded copy inserts a comment extension between the color table and the
graphic-control block. Decoders ignore comments, so the image renders the
same, but the extra bytes let the server keep the connection open long
enough to estimate read time (the "attention meter").
"""

HEAD = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff"  # 19 bytes
BODY = (
    b"\x21\xf9\x04\x01\x00\x00\x00\x00"          # graphic control, transparent
    b"\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00"  # image descriptor 1x1
    b"\x02\x02\x44\x01\x00"                      # LZW image data
    b"\x3b"                                      # trailer
)


def _comment(n):
    return b"\x21\xfe" + bytes([n]) + b"." * n + b"\x00"


PIXEL = HEAD + BODY
PADDED = HEAD + _comment(60) + BODY
STREAM_SPLIT = len(HEAD) + 3  # send header + comment intro at once
