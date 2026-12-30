"""Apply the first qualifying complete-episode stop to an ordered worker result."""
import numpy as np

from .scl_diagnostics import truncate
from .temporal_stats import confidence, consume, episode_size


def truncate_at_stop(result, point, config, cap, payload):
    size = episode_size(config)
    if (size == 1 or not config.get('adaptive', True)
            or config.get('episode_stopping') != 'complete_episode_v1'):
        return result
    start = point['frames']
    first = size - start % size
    first += max(0, (config['min_frames'] - start - first + size - 1) // size) * size
    if first > result['frames']:
        return result
    flags = np.unpackbits(result['packed'], bitorder='little')[:result['frames']]
    state = consume(point.get('temporal'), flags[:first], start, size)
    # Accumulate per-episode moments in bulk; scan bounds in chronological order.
    ends = range(first, len(flags) + 1, size)
    whole = (len(flags) - first) // size
    counts = flags[first:first + whole * size].reshape(whole, size).sum(axis=1)
    for index, end in enumerate(ends):
        if index:
            errors = int(counts[index - 1])
            state['completed'] += 1
            state['sum_errors'] += errors
            state['sum_squared_errors'] += errors * errors
        interval, relative = confidence(state, state['sum_errors'], start + end, config['alpha'])
        met = (interval[1] < config['fer_target'] if config.get('stop_rule') == 'fer_upper'
               else relative is not None and relative <= config['relative_halfwidth'])
        if not met:
            continue
        if end == len(flags):
            break
        kept = dict(result, frames=end, errors=int(flags[:end].sum()),
                    packed=np.packbits(flags[:end], bitorder='little'))
        if 'packed_bit_errors' in kept:
            bits = kept['packed_bit_errors'][:end]
            kept.update(packed_bit_errors=bits, bit_errors=int(bits.sum()),
                        ber_frames=end, bit_total=end * payload)
        truncate(kept, end)
        return kept
    return result
