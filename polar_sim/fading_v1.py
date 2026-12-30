"""Frozen v1 sampler: coherent flat BPSK, independent frames, unit mean power.

Keep this module unchanged when introducing future sampler versions. It is also
shipped as a data file in the frozen release so task snapshots bind its SHA-256.
Only magnitudes are needed: perfect CSI removes phase, and rotated Gaussian
noise has the same distribution. This is equivalent to complex-baseband BPSK.
"""
import hashlib
from pathlib import Path
import numpy as np

SAMPLER = 'flat_coherent_bpsk_v1'
SAMPLER_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class FadingStream:
    def __init__(self, seed, snr_index, chunk):
        # Separate domains prevent batch boundaries or gamma rejection sampling
        # from changing either AWGN noise or the diffuse Gaussian components.
        streams = np.random.SeedSequence([int(seed), snr_index, chunk, 0x504F4C43]).spawn(3)
        self.noise, self.scatter, self.power = [np.random.Generator(np.random.PCG64(s)) for s in streams]

    def magnitudes(self, channel, frames, n):
        mode = channel['fading']
        size = 1 if mode == 'symbol' else n if mode == 'frame' else channel['block_symbols']
        blocks = 1 if mode == 'frame' else (n+size-1)//size
        shape = (frames, blocks)
        model = channel['model']
        if model == 'nakagami':
            gain = np.sqrt(self.power.gamma(channel['m'], 1/channel['m'], size=shape))
        else:
            xy = self.scatter.standard_normal(size=(*shape, 2))
            if model == 'rayleigh':
                gain = np.hypot(xy[..., 0], xy[..., 1])/np.sqrt(2.)
            else:
                k = 10**(channel['K_dB']/10)
                omega = k/(k+1)
                los = np.sqrt(omega) if model == 'rician' else np.sqrt(self.power.gamma(channel['m'], omega/channel['m'], size=shape))
                scale = 1/np.sqrt(2*(k+1))
                gain = np.hypot(los+xy[..., 0]*scale, xy[..., 1]*scale)
        if mode == 'frame':
            return gain  # Broadcast without allocating a repeated N-column array.
        if mode == 'block':
            return np.repeat(gain, size, axis=1)[:, :n]
        return gain

    def llr(self, channel, frames, n, rate, rho):
        gain = self.magnitudes(channel, frames, n)
        z = self.noise.standard_normal(size=(frames, n))
        # Preserve the decoder's established 1/(2R) LLR scaling. Multiplying
        # this by 2R gives physical log[p(y|0,h)/p(y|1,h)]. No equalizer divides
        # by a tiny fading coefficient; deep fades naturally give small LLRs.
        return 2*rho*gain*gain+np.sqrt(2*rho/rate)*gain*z
