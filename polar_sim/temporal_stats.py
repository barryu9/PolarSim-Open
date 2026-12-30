"""FER confidence sequence for independent, internally correlated episodes."""
import math
import numpy as np

CI_FIELDS = ['confidence_basis','independent_episodes','confidence_frames','incomplete_episode_frames']


def episode_size(config):
    c = config.get('channel') or {}
    return c.get('episode_frames', 1) if c.get('fading') == 'doppler' else 1


def consume(state, flags, start_frame, size):
    s = dict(state or dict(episode_frames=size, completed=0, sum_errors=0, sum_squared_errors=0, partial_frames=0, partial_errors=0))
    if s['episode_frames'] != size or s['completed'] * size + s['partial_frames'] != start_frame:
        raise ValueError('时变信道独立片段统计与帧位置不一致')
    values = np.asarray(flags, dtype=np.uint8); offset = 0
    if s['partial_frames']:
        take = min(size - s['partial_frames'], len(values)); s['partial_frames'] += take
        s['partial_errors'] += int(values[:take].sum()); offset += take
        if s['partial_frames'] == size:
            e = s['partial_errors']; s['completed'] += 1
            s['sum_errors'] += e; s['sum_squared_errors'] += e * e
            s['partial_frames'] = s['partial_errors'] = 0
    whole = (len(values) - offset) // size
    if whole:
        counts = values[offset:offset + whole * size].reshape(whole, size).sum(axis=1, dtype=np.int64)
        s['completed'] += whole; s['sum_errors'] += int(counts.sum()); s['sum_squared_errors'] += int((counts * counts).sum())
        offset += whole * size
    if offset < len(values):
        s['partial_frames'] = len(values) - offset; s['partial_errors'] = int(values[offset:].sum())
    return s


def validate_state(state, frames, errors, size):
    keys = {'episode_frames','completed','sum_errors','sum_squared_errors','partial_frames','partial_errors'}
    if not isinstance(state,dict) or set(state) != keys or any(type(v) is not int or v < 0 for v in state.values()):
        raise ValueError('时变片段统计字段无效')
    if state['episode_frames'] != size or state['partial_frames'] >= size or state['partial_errors'] > state['partial_frames'] or state['completed'] * size + state['partial_frames'] != frames or state['sum_errors'] + state['partial_errors'] != errors:
        raise ValueError('时变片段统计与累计 FER 不一致')
    if state['sum_errors'] > state['completed'] * size or not state['sum_errors'] <= state['sum_squared_errors'] <= size * state['sum_errors'] or state['completed'] * state['sum_squared_errors'] < state['sum_errors'] ** 2:
        raise ValueError('时变片段二阶统计无效')


def confidence(state, errors, frames, alpha):
    """Maurer/Pontil (2009), Thm 4; union alpha/[n(n+1)] over n and two tails.

    One observation is a complete episode's FER in [0,1]. Partial episodes do
    not enter the confidence calculation. Widening to the displayed all-frame
    estimate retains coverage; adaptive convergence requires an episode boundary.
    """
    n = state.get('completed', 0) if state else 0
    estimate = errors / frames if frames else 0.
    if n < 2:return [0., 1.], None
    size = state['episode_frames']; mean = state['sum_errors'] / (size * n)
    # Integer moments avoid subtracting nearly equal large floating-point terms.
    variance = max(0., (n * state['sum_squared_errors'] - state['sum_errors'] ** 2) / (size ** 2 * n * (n - 1)))
    logterm = math.log(4 * n * (n + 1) / alpha)
    radius = math.sqrt(2 * variance * logterm / n) + 7 * logterm / (3 * (n - 1))
    interval = [max(0., min(mean - radius, estimate)), min(1., max(mean + radius, estimate))]
    relative = max(estimate - interval[0], interval[1] - estimate) / estimate if errors else None
    return interval, relative
