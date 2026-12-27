"""Transcribes voice messages and videos with a speech model on this server.

That way nobody finds out: when Telegram transcribes a voice message itself, it counts as played, and the sender can see that.
Fetching the file leaves no trace. The work is done by a worker (worker.py) that has the model and nothing else. Inside it a
separate process opens each file and returns plain audio, and only that reaches the model.

The model is NVIDIA's Parakeet TDT 0.6B v3 (CC BY 4.0, 25 European languages), the int8 files from
https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx (get_model). It needs no GPU: on eight threads of a server
processor from 2016 it transcribes a minute of audio in seven seconds. Without this worker everything else still works.
"""
import asyncio
import hashlib
import http.client
import io
import itertools
import json
import os
import sys
import urllib.request

from . import paths, worker

SOCKET, MODEL = paths.SPEECH, paths.MODEL
RATE = 16_000                           # samples per second, as the model expects
LONGEST = 15 * 60                       # most seconds to transcribe of one file
PART = 60                               # seconds to transcribe at a time
SECONDS = 150                           # per file
OPENING = 45                            # of those, for the process that opens it
MEMORY = 2 << 30                        # address space of that process
TEXT_MOST = 200_000                     # most bytes of a transcript
SORRY = 'it could not be transcribed'
SOURCE = 'https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx/resolve/14bad591109f9512ad41f964d38c55b3c5d4a67e'
FILES = {                               # with their SHA-256
    'encoder-model.int8.onnx': '9aae7296cc0207f48dab8f983a8a359ec21cf7bdc224d0e70af1a817681cc441',
    'decoder_joint-model.int8.onnx': '4a4a463225c6fb65618ce2d26b4a38e825a372a170b7dcbc1cd23a3e6d6dc5b0',
    'nemo128.onnx': '52a876971ab68a567d3654ae5790234601146ca2808381204e00fdc5b99a3c07',
    'vocab.txt': 'd58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d',
}


# the server's side

def here():
    return os.path.exists(SOCKET)


def must_be_here():
    """Checked first, so no file is fetched for nothing."""
    if not here():
        raise worker.Failed('no transcript: the speech worker is not running')


async def ask(file):
    """What is said in this audio or video file; '' if there are no words in it."""
    head, text = await worker.ask(SOCKET, {}, [file], SECONDS + 15, TEXT_MOST, SORRY)
    return text.decode('utf-8', 'replace') + ' (it goes on, too long to transcribe completely)' * bool(head.get('more'))


# the worker's side

class Model:
    """Three networks: the first turns audio into a spectrogram (100 steps a second), the second turns that into features (12 a
    second), and the third goes through those and says the next piece of a word, or none, and how many steps to move on."""
    def __init__(self, folder):
        os.environ['ORT_DISABLE_TELEMETRY'] = '1'               # or it would report to Microsoft (if it had a network)
        import onnxruntime
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads, options.log_severity_level = min(8, os.process_cpu_count() or 1), 3
        self.pitches, self.meaning, self.next = (
            onnxruntime.InferenceSession(f'{folder}/{name}.onnx', options, providers=['CPUExecutionProvider'])
            for name in ('nemo128', 'encoder-model.int8', 'decoder_joint-model.int8'))
        with open(f'{folder}/vocab.txt', encoding='utf-8') as file:
            self.pieces = [line.rsplit(' ', 1)[0] for line in file]             # "piece number", in the order of the numbers
        self.none = self.pieces.index('<blk>')

    def text(self, sound):
        """What is said in this audio, an array of numbers between -1 and 1."""
        import numpy as np
        sound = np.pad(sound, (0, max(0, RATE - len(sound))))   # less than a second is too short for the first network
        found, long = self.pitches.run(['features', 'features_lens'], {
            'waveforms': sound[None], 'waveforms_lens': np.array([len(sound)], np.int64)})
        found, long = self.meaning.run(['outputs', 'encoded_lengths'], {'audio_signal': found, 'length': long})
        one = two = np.zeros((2, 1, 640), np.float32)           # what the third network remembers of the words so far
        said, at, here = [], 0, 0
        while at < min(long[0], found.shape[2]):
            likely, new_one, new_two = self.next.run(['outputs', 'output_states_1', 'output_states_2'], {
                'encoder_outputs': found[:, :, at:at + 1], 'input_states_1': one, 'input_states_2': two,
                'targets': np.array([[said[-1] if said else self.none]], np.int32), 'target_length': np.array([1], np.int32)})
            likely = likely.reshape(-1)
            piece, step = int(likely[:self.none + 1].argmax()), int(likely[self.none + 1:].argmax())
            if piece != self.none:
                said.append(piece)
                one, two, here = new_one, new_two, here + 1
            if step or piece == self.none or here == 10:        # at most ten pieces at one step
                at, here = at + max(step, 1), 0
        words = ''.join(p for p in map(self.pieces.__getitem__, said) if not p.startswith('<'))
        return words.replace('\u2581', ' ').strip()


def parts(sound):
    """The audio in parts of at most a minute, each cut at the quietest moment of its second half."""
    import numpy as np
    most, beat = PART * RATE, RATE // 10
    while len(sound) > most:
        loud = np.abs(sound[most // 2:most]).reshape(-1, beat).mean(1)
        loud = np.convolve(loud, np.ones(3), 'valid')           # over 0.3 seconds, so a gap inside a word doesn't count
        cut = most // 2 + int(loud.argmin()) * beat + beat * 3 // 2
        yield sound[:cut]
        sound = sound[cut:]
    yield sound


async def transcribe(model, line, file, gone):
    import numpy as np
    back = await worker.child('sound-of', line + file, OPENING)
    line, _, sound = back.partition(b'\n')
    sound, said = np.frombuffer(sound, np.int16).astype(np.float32) / 32768, []
    for part in parts(sound) if len(sound) else ():
        if gone():
            raise worker.Failed('nobody is waiting for it anymore')
        said.append(await asyncio.to_thread(model.text, part))
    return worker.packed({'more': bool(json.loads(line)['more'])}, ' '.join(filter(None, said)).encode())


async def serve():
    model = Model(MODEL)
    await worker.serve(SOCKET, lambda *request: transcribe(model, *request), 'speech', 1, SECONDS, SORRY)


def get_model():
    """Downloads the model, 660 MB, and only keeps files with the right checksum. Files that are already there are skipped."""
    for name, want in FILES.items():
        path = f'{MODEL}/{name}'
        if os.path.exists(path):
            with open(path, 'rb') as file:
                if hashlib.file_digest(file, 'sha256').hexdigest() == want:
                    print(f'{name}: already here', flush=True)
                    continue
        print(f'{name}: downloading', flush=True)
        have = hashlib.sha256()
        try:
            with urllib.request.urlopen(f'{SOURCE}/{name}', timeout=60) as found, open(f'{path}.new', 'wb') as file:
                while some := found.read(1 << 20):
                    have.update(some)
                    file.write(some)
        except (OSError, http.client.HTTPException) as e:
            sys.exit(f'{name} could not be downloaded ({e}). Run the same command again.')
        if have.hexdigest() != want:
            os.unlink(f'{path}.new')
            sys.exit(f'{name} has the wrong checksum, so it was not kept. Run the same command again.')
        os.replace(f'{path}.new', path)
    print('the model is complete')


# the process that opens one file

def sound_of():
    """Returns the file's first audio track as 16-bit mono samples; nothing if it has none."""
    worker.limited(MEMORY, OPENING * 4)
    _, (file,) = worker.taken_in()
    import av
    out, most = bytearray(), LONGEST * RATE * 2
    with av.open(io.BytesIO(file)) as opened:
        if opened.streams.audio:
            plain = av.AudioResampler('s16', 'mono', RATE)
            for frame in itertools.chain(opened.decode(audio=0), [None]):       # None: flush what the resampler still holds
                for piece in plain.resample(frame):
                    out += bytes(piece.planes[0])[:piece.samples * 2]
                if len(out) > most:
                    break
    worker.give_back({'more': len(out) > most}, bytes(out[:most]))
