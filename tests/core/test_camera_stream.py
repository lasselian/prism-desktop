import pytest

from core.camera_stream import MjpegError, MjpegParser


def jpeg(tag: bytes, size: int = 200) -> bytes:
    """A fake JPEG: SOI, filler with a tag, EOI."""
    body = (tag * size)[:size]
    return b"\xff\xd8\xff\xe0" + body + b"\xff\xd9"


def ha_part(img: bytes) -> bytes:
    # Exactly what HA's async_get_still_stream writes.
    return (
        b"--frameboundary\r\nContent-Type: image/jpeg\r\nContent-Length: "
        + str(len(img)).encode()
        + b"\r\n\r\n"
        + img
        + b"\r\n"
    )


def feed_all(parser, data, step=None):
    out = []
    if step is None:
        out += parser.feed(data)
    else:
        for i in range(0, len(data), step):
            out += parser.feed(data[i : i + step])
    return out


FRAMES = [jpeg(b"a"), jpeg(b"b", 333), jpeg(b"c", 1)]


def test_home_assistant_still_stream():
    stream = b"".join(ha_part(f) for f in FRAMES)
    assert feed_all(MjpegParser(), stream) == FRAMES


def test_every_split_point_gives_the_same_frames():
    stream = b"".join(ha_part(f) for f in FRAMES)
    for cut in range(1, len(stream)):
        p = MjpegParser()
        assert p.feed(stream[:cut]) + p.feed(stream[cut:]) == FRAMES, cut


@pytest.mark.parametrize("step", [1, 7, 64])
def test_byte_at_a_time(step):
    stream = b"".join(ha_part(f) for f in FRAMES)
    assert feed_all(MjpegParser(), stream, step) == FRAMES


def test_parts_without_content_length_cut_at_the_next_delimiter():
    stream = b"".join(b"--myboundary\r\nContent-Type: image/jpeg\r\n\r\n" + f + b"\r\n" for f in FRAMES)
    p = MjpegParser()
    # The last frame only completes once the next delimiter shows up.
    assert feed_all(p, stream, 5) == FRAMES[:2]
    assert p.feed(b"--myboundary\r\n") == FRAMES[2:]


def test_lf_only_headers_and_a_preamble():
    stream = b"preamble text\n--b\nContent-Length: %d\n\n" % len(FRAMES[0]) + FRAMES[0] + b"\n"
    stream += b"--b\ncontent-length: %d\n\n" % len(FRAMES[1]) + FRAMES[1]
    assert feed_all(MjpegParser(), stream, 3) == FRAMES[:2]


def test_bare_jpegs_without_any_part_headers():
    stream = b"".join(FRAMES)
    assert feed_all(MjpegParser(), stream, 11) == FRAMES


def test_wrong_content_length_resyncs_at_the_next_delimiter():
    bad = b"--frameboundary\r\nContent-Length: 10\r\n\r\n" + FRAMES[0] + b"\r\n"
    stream = bad + ha_part(FRAMES[1]) + ha_part(FRAMES[2])
    frames = feed_all(MjpegParser(), stream, 9)
    assert frames[-2:] == FRAMES[1:]


def test_oversized_content_length_is_refused():
    p = MjpegParser(max_frame=1000)
    with pytest.raises(MjpegError):
        p.feed(b"--x\r\nContent-Length: 5000\r\n\r\n")


def test_endless_body_without_delimiter_is_refused():
    p = MjpegParser(max_frame=1000)
    p.feed(b"--x\r\nContent-Type: image/jpeg\r\n\r\n")
    with pytest.raises(MjpegError):
        for _ in range(20):
            p.feed(b"\x00" * 100)


def test_endless_headers_are_refused():
    p = MjpegParser(max_header=256)
    with pytest.raises(MjpegError):
        for _ in range(10):
            p.feed(b"X-Junk: " + b"a" * 60 + b"\r\n")


def test_bad_content_length_is_refused():
    with pytest.raises(MjpegError):
        MjpegParser().feed(b"--x\r\nContent-Length: 12abc\r\n\r\n")


def test_closing_delimiter_ends_quietly():
    stream = ha_part(FRAMES[0]) + b"--frameboundary--\r\n"
    assert feed_all(MjpegParser(), stream) == [FRAMES[0]]


def test_zero_length_part_is_skipped():
    stream = b"--f\r\nContent-Length: 0\r\n\r\n\r\n" + ha_part(FRAMES[0]).replace(b"--frameboundary", b"--f")
    assert feed_all(MjpegParser(), stream) == [FRAMES[0]]
