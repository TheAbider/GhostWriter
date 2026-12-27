"""Turns the files that strangers sent into plain JPEGs, in a worker of its own (worker.py)."""
import io

from . import paths, worker

SOCKET = paths.MEDIA
BACK_MOST = 2_000_000                   # most bytes of a finished image
PIXELS = 80_000_000                     # most pixels of an image that comes in
SECONDS = 45                            # per file
MEMORY = 3 << 30                        # address space of the process that opens it
SORRY = 'it could not be turned into an image'


# the server's side

async def ask(op, blobs, **options):
    """The JPEG made from these files: op "image" (one file), "first" or "frames" (one video), "sheet" (several, labeled)."""
    _, picture = await worker.ask(SOCKET, {'op': op, **options}, blobs, SECONDS + 15, BACK_MOST, SORRY)
    if not picture.startswith(b'\xff\xd8\xff'):
        raise worker.Failed(f'{SORRY} (not a JPEG)')
    return picture


# the worker's side

async def serve():
    await worker.serve(SOCKET, lambda line, files, gone: worker.child('open-one', line + files, SECONDS), 'media', 3, SECONDS + 10, SORRY)


# the process that opens one file

def open_one():
    worker.limited(MEMORY, SECONDS * 4)
    head, blobs = worker.taken_in()
    side, budget = min(int(head.get('side', 1024)), 1600), min(int(head.get('budget', 90_000)), 400_000)
    make = {'image': lambda: still(blobs[0]), 'first': lambda: frames(blobs[0], 1),
            'frames': lambda: frames(blobs[0], min(int(head.get('count', 6)), 12)),
            'sheet': lambda: sheet(blobs, head.get('labels') or [])}[head['op']]
    worker.give_back({}, jpeg(make(), side, budget))


def flat(picture):
    """On plain gray: stickers have no background, and black or white ones would disappear on the wrong color."""
    from PIL import Image
    picture = picture.convert('RGBA')
    ground = Image.new('RGBA', picture.size, (128, 128, 128, 255))
    return Image.alpha_composite(ground, picture).convert('RGB')


def still(blob):
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = PIXELS
    picture = Image.open(io.BytesIO(blob))
    if picture.width * picture.height > PIXELS:                 # Pillow itself only refuses twice as many
        raise ValueError('too many pixels')
    picture.draft('RGB', (2048, 2048))                          # a large JPEG is loaded at a smaller size right away
    return flat(ImageOps.exif_transpose(picture))


def frames(blob, count):
    """`count` frames spread over a video, side by side, each with its time."""
    import av
    with av.open(io.BytesIO(blob)) as video:
        stream = video.streams.video[0]
        length = float(stream.duration * stream.time_base) if stream.duration else float((video.duration or 0) / 1e6)
        out = []
        for n in range(count):
            at = length * (n + 0.5) / count if count > 1 else 0
            if at:
                video.seek(int(at / stream.time_base) + (stream.start_time or 0), stream=stream)
            frame = None
            for frame in video.decode(stream):
                if frame.time is None or frame.time >= at - 0.05:
                    break
            if frame is not None:
                out.append((flat(frame.to_image()), f'{int(at) // 60}:{int(at) % 60:02d}'))
    if not out:
        raise ValueError('no image in it')
    return out[0][0] if count == 1 else grid(out)


def sheet(blobs, labels):
    cells = []
    for n, blob in enumerate(blobs):
        label = str(labels[n]) if n < len(labels) else str(n + 1)
        try:
            picture = still(blob) if blob[:4] != b'\x1aE\xdf\xa3' and blob[4:8] != b'ftyp' else frames(blob, 1)
        except Exception:                                       # a file that can't be opened leaves an empty cell
            picture = None
        cells.append((picture, label))
    return grid(cells, cell=150)


def grid(cells, cell=420):
    from PIL import Image, ImageDraw, ImageFont
    font, bar = ImageFont.load_default(size=max(14, cell // 18)), max(18, cell // 14)
    first = next(p for p, _ in cells if p is not None)
    tall = cell if cell < 300 else max(1, round(cell * min(1.6, first.height / first.width)))
    across = max(1, round((len(cells) * (tall + bar) / cell) ** 0.5 + 0.2))
    down = -(-len(cells) // across)
    out = Image.new('RGB', (across * cell, down * (tall + bar)), (128, 128, 128))
    draw = ImageDraw.Draw(out)
    for n, (picture, label) in enumerate(cells):
        x, y = n % across * cell, n // across * (tall + bar)
        if picture is not None:
            picture.thumbnail((cell - 6, tall - 2))
            out.paste(picture, (x + (cell - picture.width) // 2, y + bar + (tall - picture.height) // 2))
        draw.rectangle((x, y, x + cell, y + bar), fill=(40, 40, 40))
        draw.text((x + 4, y + 1), label, fill=(255, 255, 255), font=font)
    return out


def jpeg(picture, side, budget):
    """At most `side` pixels on the longer side and `budget` bytes: first lower the quality, then the size."""
    picture.thumbnail((side, side))
    while True:
        for quality in (85, 75, 62, 50):
            file = io.BytesIO()
            picture.save(file, 'JPEG', quality=quality, optimize=True)
            if file.tell() <= budget:
                return file.getvalue()
        if max(picture.size) < 200:
            return file.getvalue()
        picture = picture.resize((max(1, picture.width * 3 // 4), max(1, picture.height * 3 // 4)))
