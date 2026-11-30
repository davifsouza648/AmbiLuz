"""Som de um app (o Spotify), capturado pelo ScreenCaptureKit.

Só o som desse app: um vídeo ou uma notificação tocando junto não atrapalha. Não precisa
de driver de áudio nem de microfone: usa a mesma permissão de Gravação de Tela que o app
já pede para ler o vídeo. Funciona no macOS 13 ou mais novo."""
from __future__ import annotations

import threading
import time

import numpy as np

RATE = 48000
KEEP = 8192   # amostras guardadas (~170 ms)


class AudioError(Exception):
    pass


class AppNotRunning(AudioError):
    pass


class NoPermission(AudioError):
    pass


def _err(e):
    return str(e.localizedDescription()) if e is not None and hasattr(e, "localizedDescription") else str(e)


def _load():
    try:
        import CoreMedia
        import ScreenCaptureKit
    except ImportError as e:
        raise AudioError("Seguir o Spotify precisa do macOS 13 (Ventura) ou mais novo.") from e
    return CoreMedia, ScreenCaptureKit


class AppAudio:
    def __init__(self, bundle_id: str):
        self.bundle_id = bundle_id
        self.buf = np.zeros(KEEP, np.float32)
        self.lock = threading.Lock()
        self.stream = None
        self.output = None
        self.started = 0.0
        self.last_t = 0.0

    def start(self, timeout=8.0):
        cm, sck = _load()
        import Quartz as Q
        if not Q.CGPreflightScreenCaptureAccess():  # o macOS só aplica a permissão nova ao reabrir o app
            raise NoPermission("sem permissão de Gravação de Tela e Áudio do Sistema")
        got = {}
        done = threading.Event()

        def content(c, err):
            got["content"], got["error"] = c, err
            done.set()
        sck.SCShareableContent.getShareableContentWithCompletionHandler_(content)
        if not done.wait(timeout):
            raise AudioError("o macOS não respondeu")
        if got.get("content") is None or not got["content"].displays():
            raise AudioError(f"o macOS não listou as telas: {_err(got.get('error'))}")
        display = got["content"].displays()[0]
        app = next((a for a in got["content"].applications() if a.bundleIdentifier() == self.bundle_id), None)
        if app is None:
            raise AppNotRunning(self.bundle_id)
        filt = sck.SCContentFilter.alloc().initWithDisplay_includingApplications_exceptingWindows_(display, [app], [])
        conf = sck.SCStreamConfiguration.alloc().init()
        conf.setCapturesAudio_(True)
        conf.setExcludesCurrentProcessAudio_(True)
        conf.setSampleRate_(RATE)
        conf.setChannelCount_(1)
        # o vídeo não interessa: o menor possível, uma vez por segundo
        conf.setWidth_(2)
        conf.setHeight_(2)
        conf.setMinimumFrameInterval_(cm.CMTimeMake(1, 1))
        conf.setQueueDepth_(3)

        self.output = _output_class().make(self._samples, cm)
        self.stream = sck.SCStream.alloc().initWithFilter_configuration_delegate_(filt, conf, None)
        for kind in (sck.SCStreamOutputTypeScreen, sck.SCStreamOutputTypeAudio):
            ok, err = self.stream.addStreamOutput_type_sampleHandlerQueue_error_(self.output, kind, None, None)
            if not ok:
                raise AudioError(f"não consegui capturar o som: {_err(err)}")
        started = threading.Event()
        res = {}

        def on_start(err):
            res["error"] = err
            started.set()
        self.stream.startCaptureWithCompletionHandler_(on_start)
        if not started.wait(timeout) or res.get("error") is not None:
            self.stream = None
            raise AudioError(f"não consegui capturar o som: {_err(res.get('error')) if res else 'o macOS não respondeu'}")
        self.started = time.monotonic()

    def stop(self):
        s, self.stream = self.stream, None
        if s is not None:
            done = threading.Event()
            s.stopCaptureWithCompletionHandler_(lambda err: done.set())
            done.wait(3)

    def _samples(self, x: np.ndarray):
        n = min(len(x), KEEP)
        with self.lock:
            self.buf = np.roll(self.buf, -n)
            self.buf[-n:] = x[-n:]
            self.last_t = time.monotonic()

    def latest(self, n: int) -> tuple[np.ndarray, float]:
        """As últimas n amostras e quando chegaram (monotonic)."""
        with self.lock:
            return self.buf[-n:].copy(), self.last_t


def _make_output_class():
    import objc
    from Foundation import NSObject
    _, sck = _load()
    proto = objc.protocolNamed("SCStreamOutput")

    class _AudioOutput(NSObject, protocols=[proto]):
        @classmethod
        @objc.python_method
        def make(cls, on_samples, cm):
            o = cls.alloc().init()
            o.on_samples = on_samples
            o.cm = cm
            o.audio_type = sck.SCStreamOutputTypeAudio
            return o

        def stream_didOutputSampleBuffer_ofType_(self, stream, sbuf, kind):
            if kind != self.audio_type:
                return
            try:
                cm = self.cm
                block = cm.CMSampleBufferGetDataBuffer(sbuf)
                if block is None:
                    return
                size = cm.CMBlockBufferGetDataLength(block)
                err, data = cm.CMBlockBufferCopyDataBytes(block, 0, size, None)
                if err == 0 and data:
                    self.on_samples(np.frombuffer(bytes(data), np.float32))
            except Exception as e:
                print(f"[AmbiLuz] áudio: {e!r}", flush=True)
    return _AudioOutput


_OUTPUT = []


def _output_class():
    """A classe Objective-C só é criada quando o som é usado."""
    if not _OUTPUT:
        _OUTPUT.append(_make_output_class())
    return _OUTPUT[0]
