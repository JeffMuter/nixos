"""Keep the Piper voice loaded so say-clip can start speaking right away."""

import json
import os
import socketserver

from piper import PiperVoice, SynthesisConfig

SOCKET = f"/run/user/{os.getuid()}/say-clip.sock"
voices = {}


def load(name):
    if name not in voices:
        path = f"{os.environ['SAY_CLIP_VOICES']}/{name}.onnx"
        voices[name] = PiperVoice.load(path)
    return voices[name]


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        request = json.loads(self.rfile.read())
        voice = load(request["voice"])
        config = SynthesisConfig(length_scale=1 / request["speed"])
        pause = bytes(int(voice.config.sample_rate * 0.25) * 2)
        try:
            for line in request["text"].split("\n"):
                for chunk in voice.synthesize(line, syn_config=config):
                    self.wfile.write(chunk.audio_int16_bytes + pause)
        except (BrokenPipeError, ConnectionResetError):
            pass  # playback was stopped


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


# the first synthesis is slow, so do it before anyone is waiting
list(load("mike").synthesize("Ready."))
if os.path.exists(SOCKET):
    os.unlink(SOCKET)
os.umask(0o077)  # only this user may connect
with Server(SOCKET, Handler) as server:
    server.serve_forever()
