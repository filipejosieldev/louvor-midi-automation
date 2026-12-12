"""Substitutos mínimos para librosa/mir_eval/resampy.

O Basic Pitch importa essas bibliotecas, mas no caminho que usamos
(modelo ONNX, áudio já decodificado para WAV mono pelo ffmpeg) só algumas
funções simples são chamadas. Instalar o librosa completo arrasta uma
cadeia pesada de dependências; estes substitutos cobrem exatamente o que
é usado e só entram em ação se as bibliotecas reais não estiverem
instaladas. Se estiverem, elas são usadas normalmente.
"""
from __future__ import annotations

import importlib
import sys
import types
from math import gcd

import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly


def _librosa_stub() -> types.ModuleType:
    module = types.ModuleType("librosa")

    class _Core:
        @staticmethod
        def cqt_frequencies(n_bins, fmin=32.7, bins_per_octave=12, **_kw):
            return fmin * 2 ** (np.arange(n_bins) / bins_per_octave)

        @staticmethod
        def frames_to_time(frames, sr=22050, hop_length=512, **_kw):
            return np.asarray(frames, dtype=float) * hop_length / sr

    def load(path, sr=22050, mono=True, **_kw):
        rate, data = wavfile.read(path)
        if data.ndim > 1:
            data = data.mean(axis=1)
        if data.dtype == np.int16:
            data = data.astype(np.float32) / 32768
        elif data.dtype == np.int32:
            data = data.astype(np.float32) / 2147483648
        else:
            data = data.astype(np.float32)
        if rate != sr:
            divisor = gcd(int(rate), int(sr))
            data = resample_poly(data, sr // divisor, rate // divisor).astype(np.float32)
        return data, sr

    module.core = _Core()
    module.load = load
    module.midi_to_hz = lambda m: 440 * 2 ** ((np.asarray(m, dtype=float) - 69) / 12)
    module.hz_to_midi = lambda f: 69 + 12 * np.log2(np.asarray(f, dtype=float) / 440)
    return module


def _mir_eval_stub() -> types.ModuleType:
    module = types.ModuleType("mir_eval")

    class _Sonify:
        @staticmethod
        def time_frequency(*_args, **_kw):
            raise NotImplementedError(
                "sonificação não suportada sem o mir_eval real "
                "(não é usada neste pipeline)"
            )

    module.sonify = _Sonify()
    return module


def _resampy_stub() -> types.ModuleType:
    module = types.ModuleType("resampy")

    def resample(x, orig_sr, target_sr, **_kw):
        divisor = gcd(int(orig_sr), int(target_sr))
        return resample_poly(x, int(target_sr) // divisor, int(orig_sr) // divisor)

    module.resample = resample
    return module


_BUILDERS = {
    "librosa": _librosa_stub,
    "mir_eval": _mir_eval_stub,
    "resampy": _resampy_stub,
}


def install_missing_stubs() -> list[str]:
    """Registra substitutos apenas para as bibliotecas ausentes."""
    installed = []
    for name, builder in _BUILDERS.items():
        if name in sys.modules:
            continue
        try:
            importlib.import_module(name)
        except ImportError:
            sys.modules[name] = builder()
            installed.append(name)
    return installed
