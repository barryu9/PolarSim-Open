# Signal experiments and batch interfaces · iq_chain_v1

## First signal experiment

With compute access, open Templates → Waveform only · Noiseless loopback → Use template. Choose Inspect bits and Preview I/Q. Each frame contains 125 source bits plus 3 filler bits, making 32 symbols of 16-QAM. Two 16-point OFDM blocks with a two-sample prefix each produce 36 complex samples. Transmitted and received signals share a vertical scale. On the constellation, blue estimates should coincide with the orange transmitted-symbol rings during ideal loopback.

Open New sequence → Custom link. Choose Statistics and the transceiver. Leave coding and decoding off. Enter 125 bits per frame. Choose OFDM, 16-QAM, block size 16 and prefix length 2. Preview Loopback. The estimated and reference constellations should overlap. Switch to I/Q AWGN with Eb/N₀ values 0, 2 and 4 dB. Download a preview or create a sequence. Open the metric plot after the first commit. Check coverage before interpreting a zero.

For coded runs, enable Coding and Decoder. Choose a code in your library, a compatible decoder and the relevant parameters including L. Leaving Decoder off measures errors on transmitted codeword bits. One waveform program handles both TX and RX. Loopback bypasses propagation. For fast direct-LLR simulations use the existing all-zero path without a waveform. Uncoded jobs store a Raw bits frame descriptor without adding a dummy code to the library.

## Selecting the stages

- With no encoder use `config.source_bits` from 2 to 16384. Omit `code_ids` and `decoder` to measure hard decisions. An extension supporting `x_uncoded` can also consume raw frames. Supply its decoder and version. Its input is translated to zero-word coordinates. Algorithms that need the actual constellation, phase, frequency or samples belong in the receiver interface.
- To encode without decoding use `code_ids`, `list_sizes:[1]` and `config.decoder="hard_bits"`. The BER denominator is N. Net payload still defines Eb. For SCL or LDPC choose a matching code and decoder. Program versions and parameters are pinned at creation.
- Omit the waveform for a direct LLR channel or choose `channel.model="llr-input"` for controlled input without propagation. Ordinary LLR channels sample an all-zero word. Controlled input uses `reference_llr_v1`. Set `parameters.source` to `random`, `zeros`, `ones` or `zero_word`. The first three create messages and run the selected encoder. The last skips encoding and uses the code only as a profile. `strength` is the true LLR magnitude between 0.000001 and 10000, default 12. `flips` is a comma-separated string, at most 256 characters, of distinct transmitted bit indices between 0 and N−1. Leave it empty for no flips.
- Use a single point for controlled input. Its coordinate is a label. The LLR is positive for transmitted zero before applying flips. The manager translates to zero-word coordinates and divides by 2R for FEC. Message generation shares the waveform message domain. Batch size, chunk size and point index can change the stream. Keep B·N ≤ 2097152. `channel.source_weight`, `channel.codeword_weight` and `channel.input_ber` report mean message weight, mean transmitted weight and input BER. `channel.time_us` includes messages, optional encoding, observations and LLR preparation. Use this figure for total input work.
- `POST /api/signals/bits` and `POST /api/signals/bits.npz` accept the same request as the waveform preview on all three paths. JSON `source`, `bits`, `llr` and `wrong` show up to 256 bits of frame one and the error indices in that window. `bit_errors` and `bit_total` cover all preview frames. NPZ `source` has shape [B,payload], `bits` and `llr` have shape [B,N] without waveform filler. Positive true LLR favors 0. This is a first-batch preview. Continuous I/Q recording is outside this export.

## Requests

With authentication, submit the following to `POST /api/experiments/preview`. Check `tasks_count`, `examples`, `invalid_metrics` and `plan_hash`. Send the same object plus the returned `plan_hash` at the top level to `POST /api/experiments`. The example leaves jobs paused for review. Set `start=true` before previewing to enqueue immediately. Use decimal strings for large seeds.

```json
{
  "task_type": "statistics",
  "name": "125 bits · 16-QAM · OFDM",
  "config": {
    "source_bits": 125,
    "waveform": {"model":"ofdm","parameters":{"modulation":"qam16","size":16,"prefix":2}},
    "channel": {"model":"iq_awgn"},
    "snrs": [0,2,4],
    "seed": "724",
    "max_frames": 5000,
    "adaptive": false,
    "chunk_size": 1000,
    "batch_size": 100
  },
  "metrics": ["FER","BER","waveform.pre_ber","waveform.ser","waveform.evm_pct","waveform.papr_db"],
  "start": false
}
```

125 bits plus three filler bits produce 32 symbols. Two prefixes bring the total to 36 samples. For coding, omit `config.source_bits` and provide top-level `code_ids` and `list_sizes` plus `config.decoder` and `config.decoder_parameters`. For encoding only set `decoder="hard_bits"` and L=1. Program objects accept `model`, `version`, `parameters` and optional `sha256`. Use `GET /api/programs` for current choices and input constraints.

The comparison below uses the same source bits and noise streams. The defaults use QPSK with four blocks of 16 symbols and two prefix samples each, totaling 72 samples. The `baseline` index starts at zero. When the geometry or channel prevents matching, adjust the layout or choose `fairness="seed"` and report that only the seed is shared. Record the seed, batch and chunk sizes, settings and program versions to reproduce the streams.

```json
{
  "task_type":"comparison",
  "axis":"waveform",
  "common":{
    "source_bits":128, "snrs":[0,2,4], "seed":"724",
    "max_frames":10000, "chunk_size":1000, "batch_size":100,
    "channel":{"model":"iq_echo","parameters":{"delay":1,"echo":0.4,"offset":0.01}}
  },
  "variants":[
    {"label":"OFDM","waveform":{"model":"ofdm"}},
    {"label":"OTFS","waveform":{"model":"otfs"}},
    {"label":"AFDM","waveform":{"model":"afdm"}}
  ],
  "fairness":"paired", "baseline":0, "start":false,
  "metrics":["BER","waveform.evm_pct","waveform.papr_db","channel.noise_power"]
}
```

Send `{"task_id":"…","frames":4}` to `POST /api/signals/trace` or replace `task_id` with `experiment` containing a statistics or comparison request. You can also forward `sample_request` from a template preview. Statistics use the first batch of the first job. For comparisons choose a zero-based `variant` at the top level. The preview uses the first SNR of the selected arm, defaulting to the baseline. Choose 1–64 frames, capped by batch size and frame budget. `samples.tx/rx` show the first 1024 samples of frame one as [I,Q] pairs. Built-ins also show up to 2048 reference and estimated symbols. `POST /api/signals/trace.npz` takes the same object and returns that batch's full `source,bits,tx,rx,llr,noise_variance,ebn0_db,seed` and, where available, `reference,estimated`. Use `numpy.load(path,allow_pickle=False)`. The preview is recomputed with pinned versions. Archive reconstruction restores frame records. Long runs retain statistics and frame errors without persisting all I/Q samples.

## Built-in models and energy

|Model|Parameters and restrictions|
|---|---|
|`single_carrier`|One complex sample per mapped symbol.|
|`ofdm`|Orthonormal IFFT, cyclic prefix per block.|
|`otfs`|Rectangular pulses. Serialize columns of a delay × Doppler grid. An orthonormal IFFT along the Doppler axis implements the ISFFT followed by OFDM synthesis. A cyclic prefix is added per time slot. `slots` ranges from 2 to 256 and defaults to 4. See [OTFS equations (1)–(2)](https://arxiv.org/pdf/2005.02192#page=2).|
|`afdm`|IDAFT with positive quadratic phases in time and affine domains. `c1,c2` range from −1 to 1 and default to 0.03125 and 0.0037. The prefix includes the negative-time chirp correction in [AFDM equations (18)–(19)](https://arxiv.org/pdf/2204.12798#page=8).|
|`iq_loopback`|Identity and zero variance. Eb/N₀ is a label only.|
|`iq_awgn`|Independent complex Gaussian noise.|
|`iq_flat`|Independent flat fading per frame. `law` is rayleigh or rician, the latter with `k_db` from −60 to 60 dB.|
|`iq_echo`|Direct path plus rotating echo, scaled by 1/√(1+echo²). `delay` is 1–256 samples and cannot exceed the prefix. `echo` is 0–0.95. Built-in block waveforms only, width ≤256 and blocks × width² ≤262144.|

`modulation` takes `bpsk,qpsk,qam16,qam64,qam256`, default qpsk. Square QAM uses Gray labels on each axis, I first and most significant bit first. Zero selects the positive half-axis. Soft metrics use max-log with positive LLR for zero. Block `size` ranges from 2 to 4096 and defaults to 16. `prefix` ranges from 0 to size and defaults to 2. For flat fading or the delayed path, `offset` is in [−0.5,0.5] cycles/sample and rotates samples by exp(+j2π·offset·t). Frames are independent with ideal timing and known CSI. Echo reception uses time-domain zero forcing and post-transform marginal noise variances. Synchronization search, channel estimation and analog RF electronics are outside the built-in models.

Average energy over a uniform built-in constellation is one. Random filler completes symbols, blocks or grids. For S samples, K net source bits and declared frame energy E (built-ins use E=S), complex variance N₀=E/(K·10^(EbN₀_dB/10)). Each real component has variance N₀/2. Per-frame measured power does not set the noise. The `sample` axis is nominal TX sample SNR in dB, EbN₀_dB+10log₁₀(K/S), including prefix and filler. This is `sample_snr_db` in CSV. The existing `es` and `es_qpsk` axes are theoretical BPSK and QPSK conversions.

`waveform.papr_db` averages per-frame sampled PAPR in dB including the prefix. `waveform.evm_pct` uses unit average reference energy and RMS percentage. `waveform.ser` includes filler symbols. `waveform.pre_ber` and direct-decision BER exclude filler. With FEC, FER and BER use net payload. Linear decoding translates received metrics into error coordinates by signing with the transmitted bits and rescaling for the decoder. `waveform.tx_samples` counts samples including prefixes. `channel.noise_power,channel.rx_power` report powers per complex sample. Timers separate TX/RX, channel and decoding. The waveform timer includes built-in signal metrics and excludes propagation and encoding. Use identical batch sizes and isolated rotation for speed comparisons.

## Third-party integration

Follow the [program integration guide](PROGRAMS.en.md) for authorization, package files, parameters, output statistics, visualization and immutable versions. Working examples are `examples/programs/waveform/bpsk_iq_demo/1.0.0` and `examples/programs/channel/iq_noise_demo/1.0.0`. Set `kind="waveform"` or set `kind="channel"` with `interface="iq-v1"` in `manifest.json`. Both require `api=1` and `batch="numpy-v1"`. Review code before installation as it runs with server privileges.

```python
# waveform
def layout(n, params): ...
def transmit(bits, ctx, params): ...
def receive(samples, side, ctx, params): ...

# channel
def propagate(samples, ctx, params): ...
```

- B is the actual batch size, N is the TX bit count and S is the sample count. `layout` returns only `{"samples":S,"energy":E}` with 1 ≤ S ≤ min(65536,16N+512), 1e-9 ≤ E ≤ 1e9. B·max(N,S) ≤ 2097152. For uncoded data N is 2–16384.
- `transmit` takes uint8[B,N] bits and returns complex128[B,S]. `propagate` takes this batch and returns (complex128[B,S], side, outputs). `side` contains a nonnegative scalar `noise_variance` and optional complex128[B,1] `gain` with magnitude at least 1e-12. Built-in flat fading also passes a per-sample complex `rotation` to RX.
- `receive` takes received samples and side information and returns (float64[B,N] bit LLRs, outputs). Use log(P(0)/P(1)) in the transmitted-bit domain. The manager handles sign changes. Return a length-B array for each declared output or {} for none. Use finite values and leave inputs unchanged.
- `ctx` contains N, payload, ebn0_db, noise_variance, count, snr_index, frame_start and samples. The channel also gets seed, chunk and offset. RX should use the actual variance in side. The built-in source, filler, noise and fading use separate SeedSequence streams keyed by seed, SNR domain, absolute batch start, 0x50534951 and stream number 0–3. Preserve order and avoid state across batches.
- Admission uses default parameters with 128 random bits and 256 frames. Replay prefixes of 1, 3 and 255 frames must match exactly. Waveforms must pass noiseless recovery with nonzero LLRs and mean energy within 20% of the declaration. Throughput must reach at least 8% of the corresponding built-in QPSK chain on the same host. Minimum floors for waveforms and channels are 10000/(32+N) and 200000/(32+N) frames/s respectively. Benchmark other parameter sets separately.
- Custom designs used with waveforms must implement batched encode and have payload=K. Declare `linear=true` and satisfy linearity when using FEC decoding. Built-in systematic polar mapping requires K ≤2048.
