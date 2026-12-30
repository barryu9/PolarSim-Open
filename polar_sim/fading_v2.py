"""Frozen coherent BPSK/QPSK sampler with random-access independent episodes.

Gaussian sum of sinusoids has exact Gaussian one-time marginals and a finite
angular quadrature approximation to Jakes covariance. It is not a 3GPP channel
profile. Nakagami uses a Gaussian copula for its envelope, not a complex Jakes
covariance. Time restarts at each independent episode; workers can seek frames.
"""
from functools import lru_cache
import hashlib
from pathlib import Path
import numpy as np
from scipy.special import ndtr, gammaincinv

SAMPLER = 'flat_coherent_iq_v2'
SAMPLER_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def frequencies(channel):
    m = channel['sinusoids']
    return channel['max_doppler_hz'] * np.cos(np.pi * (np.arange(m) + .5) / m)


@lru_cache(maxsize=2)
def basis(symbols, rate, doppler, sinusoids):
    frequency = doppler * np.cos(np.pi * (np.arange(sinusoids) + .5) / sinusoids)
    return np.exp(2j * np.pi * frequency[:, None] * np.arange(symbols)[None, :] / rate)


def modulate(bits, modulation):
    bits = np.asarray(bits)
    signs = 1. - 2. * bits
    if modulation == 'qpsk':
        pairs = signs.reshape(*signs.shape[:-1], -1, 2)
        return (pairs[..., 0] + 1j * pairs[..., 1]) / np.sqrt(2.)
    return signs.astype(np.complex128)


def coherent_llr(received, gain, n0, modulation):
    projected = np.conj(gain) * received
    if modulation == 'qpsk':
        result = np.stack((projected.real, projected.imag), axis=-1)
        return (2 * np.sqrt(2.) / n0 * result).reshape(*projected.shape[:-1], -1)
    return 4. * projected.real / n0


class ChannelStream:
    def __init__(self, seed, snr_index, start_frame=0):
        self.seed, self.snr_index, self.position = int(seed), int(snr_index), int(start_frame)
        self.cached_episode = None

    def rng(self, index, domain):
        return np.random.Generator(np.random.PCG64(np.random.SeedSequence(
            [self.seed, self.snr_index, int(index), 0x504F4C32, domain])))

    def _independent_gain(self, channel, frame, symbols):
        mode = channel.get('fading', 'frame')
        width = 1 if mode == 'frame' else symbols if mode == 'symbol' else (symbols + channel['block_symbols'] - 1) // channel['block_symbols']
        rng = self.rng(frame, 1)
        model = channel['model']
        if model == 'nakagami':
            h = np.sqrt(rng.gamma(channel['m'], 1 / channel['m'], width)) * np.exp(2j * np.pi * rng.random(width))
        else:
            scatter = (rng.normal(size=width) + 1j * rng.normal(size=width)) / np.sqrt(2.)
            if model == 'rayleigh':h = scatter
            else:
                k = 10 ** (channel['K_dB'] / 10); omega = k / (k + 1)
                power = rng.gamma(channel['m'], omega / channel['m'], width) if model == 'shadowed_rician' else omega
                h = scatter / np.sqrt(k + 1) + np.sqrt(power) * np.exp(2j * np.pi * rng.random(width))
        if mode == 'block':return np.repeat(h, channel['block_symbols'])[:symbols]
        return np.broadcast_to(h, (symbols,))

    def _temporal_gain(self, channel, frame, symbols):
        episode, offset = divmod(frame, channel['episode_frames'])
        if self.cached_episode is None or self.cached_episode[0] != episode:
            rng = self.rng(episode, 1); m = channel['sinusoids']
            coefficients = (rng.normal(size=m) + 1j * rng.normal(size=m)) / np.sqrt(2. * m)
            los_phase = rng.uniform(0, 2 * np.pi)
            k = 10 ** (channel.get('K_dB', 0.) / 10); omega = k / (k + 1)
            los_power = rng.gamma(channel['m'], omega / channel['m']) if channel['model'] == 'shadowed_rician' else omega
            self.cached_episode = episode, coefficients, los_phase, los_power
        _, coefficients, phase, power = self.cached_episode
        fs = channel['symbol_rate_hz']; fd = channel['max_doppler_hz']; m = channel['sinusoids']
        rotated = coefficients * np.exp(2j * np.pi * frequencies(channel) * (offset * symbols / fs))
        scatter = (rotated[:, None] * basis(symbols, fs, fd, m)).sum(axis=0)
        model = channel['model']
        if model == 'rayleigh':return scatter
        if model == 'nakagami':
            probability = np.clip(ndtr(np.sqrt(2.) * scatter.real), 1e-15, 1 - 1e-15)
            amplitude = np.sqrt(gammaincinv(channel['m'], probability) / channel['m'])
            return amplitude * np.exp(1j * phase)
        t = (offset * symbols + np.arange(symbols)) / fs
        los = np.sqrt(power) * np.exp(1j * (phase + 2 * np.pi * channel['los_doppler_hz'] * t))
        return scatter / np.sqrt(1 + 10 ** (channel['K_dB'] / 10)) + los

    def gains(self, channel, frames, n, start_frame=None):
        symbols = n // (2 if channel['modulation'] == 'qpsk' else 1)
        first = self.position if start_frame is None else start_frame
        if channel['model'] == 'awgn':return np.ones((frames, symbols), dtype=np.complex128)
        generator = self._temporal_gain if channel['fading'] == 'doppler' else self._independent_gain
        return np.array([generator(channel, first + i, symbols) for i in range(frames)])

    def llr(self, channel, frames, n, rate, rho):
        modulation = channel['modulation']; b = 2 if modulation == 'qpsk' else 1
        n0 = 1. / (rate * b * rho)
        result = np.empty((frames, n), dtype=np.float64)
        symbols = modulate(np.zeros(n, dtype=np.uint8), modulation)
        # Frame-addressed noise makes partial chunks and resume independent of batching.
        for i in range(frames):
            frame = self.position + i
            gain = self.gains(channel, 1, n, frame)[0]
            z = self.rng(frame, 2).normal(size=n)
            if b == 2:
                pairs = z.reshape(-1, 2); noise = pairs[:, 0] + 1j * pairs[:, 1]
            else:noise = z + 1j * self.rng(frame, 3).normal(size=n)
            received = gain * symbols + np.sqrt(n0 / 2.) * noise
            result[i] = coherent_llr(received, gain, n0, modulation) / (2 * rate)
        self.position += frames
        return result
