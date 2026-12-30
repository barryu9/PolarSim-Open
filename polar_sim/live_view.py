"""Read projections of committed rows. Readers reuse the previous snapshot during I/O."""
from collections import Counter, defaultdict, deque
from time import monotonic
from threading import Lock

from .channels import channel_key, channel_label
from .model import point_summary
from .programs import decoder_key, decoder_label


def _task(row):
    doc = row['document']
    config = dict(doc['config'], **row['budget'])
    code = doc['codes'][0]
    cap = config['extended_max_frames' if row['stage'] == 'extended' else 'max_frames']
    points = []
    for raw in row['points']:
        p = dict(raw)
        p.update(point_summary(p['errors'], p['frames'], config, cap, p.get('temporal')))
        p.update(task_id=row['id'], name=code['name'], profile_hash=code['profile_hash'],
                 support_hash=code['support_hash'], EbN0_dB=config['snrs'][p['snr_index']],
                 BER=p['bit_errors']/p['bit_total'] if p.get('bit_total') else None,
                 ber_complete=p['frames'] > 0 and p['frames'] == p.get('ber_frames'),
                 scl_complete=p['frames'] > 0 and p['frames'] == p.get('scl_frames'))
        points.append(p)
    out = {k:v for k,v in row.items() if k not in ('document','points')}
    out.setdefault('task_type','statistics')
    fields = ('name','N','K','payload','code_hash','family','crc','profile_hash','support_hash','description')
    return dict(out, config=config, cap=cap, points=points, codes=[dict({k:code.get(k) for k in fields},note=code.get('metadata',{}).get('note',''))],
                decoder_id=decoder_key(config), decoder_label=decoder_label(config),
                channel_id=channel_key(config.get('channel')), channel_label=channel_label(config.get('channel')),
                total_frames=sum(p['frames'] for p in points), total_errors=sum(p['errors'] for p in points),
                converged_points=sum(p['precision_met'] for p in points))


from .access import visible


class LiveView:
    def __init__(self, store, engine):
        self.store, self.engine = store, engine
        self.lock = Lock()
        self.tasks = {}
        self.seqs = {}
        self.by_sequence = {}
        self.journal = deque(maxlen=32)
        self.revision = 0
        self.last = 0
        self.refresh(force=True)

    def refresh(self, force=False, requested=None):
        with self.lock:
            # A POST can publish a new sequence within the list cache interval.
            # Membership is only a freshness hint. Read all data under the store
            # lock below and perform the same per-user visibility check in read().
            published = requested is not None and requested not in self.seqs and requested in self.store._seqs
            if not force and not published and monotonic() - self.last < .35:
                return
            # A fast worker can hold the write lock at every polling instant.
            # Allow a bounded handoff instead of indefinitely serving an old revision.
            if not self.store.lock.acquire(timeout=.06 if self.revision and not published else -1):
                return
            try:
                rows = self.store._rows.copy()
                sequences = self.store._seqs.copy()
            finally:
                self.store.lock.release()
            updated = {}
            changes = set(self.tasks) - rows.keys()
            removed = {key:self.tasks[key][1]['sequence_id'] for key in changes}
            grouped = defaultdict(list)
            progress = self.engine.task_progress
            for key, row in rows.items():
                # Valid across periodic file reloads. Editable config participates in the key.
                sig = (row['updated'], row['document']['sampling_hash'], row['status'], row['stage'],
                       row['budget'], row['points'], row['name'], row.get('note'), row['priority'], row['error'],
                       row.get('scheduled'),row.get('chunks_deleted'),row.get('budget_revision'),progress.get(key))
                prev = self.tasks.get(key)
                if prev and prev[0] == sig:
                    updated[key] = prev
                else:
                    updated[key] = sig, dict(_task(row), schedule_progress=progress.get(key))
                    changes.add(key)
                grouped[row['sequence_id']].append(updated[key][1])
            self.tasks = updated
            self.by_sequence = grouped
            self.seqs = sequences
            if changes or not self.revision:
                self.revision += 1
                self.journal.append((self.revision, changes, removed))
            self.last = monotonic()

    def sequence(self, seq, tasks):
        states = Counter(t['status'] for t in tasks)
        status = next((s for s in ('pausing','running','queued','failed','paused','initial_done') if states[s]),
                      'completed' if tasks else 'empty')
        remaining = sum(max(0, t['config']['extended_max_frames' if t['config']['auto_extend'] else 'max_frames'] - p['frames'])
                        for t in tasks if t['status'] != 'completed' for p in t['points']
                        if not t['config']['adaptive'] or not p['precision_met'])
        rates = getattr(self.engine,'published_rates',{}).get(seq['id'], {})
        speed = rates.get('current_frames_per_second') if status in ('running','pausing') else 0
        avg = rates.get('average_frames_per_second')
        blocked = bool(states['paused'] or states['failed'])
        estimate = speed or (avg if status in ('running','pausing') else None)
        eta = remaining/estimate if estimate and not blocked else None
        metrics = dict(current_frames_per_second=speed,average_frames_per_second=avg,
                       active_seconds=rates.get('active_seconds',seq['active_seconds']),
                       remaining_budget_frames=remaining,budget_eta_seconds=0 if status=='completed' else eta,
                       eta_basis='按剩余帧数预算估计', eta_status='completed' if status=='completed' else
                       'paused_or_failed' if blocked else 'available' if eta is not None else 'estimating')
        return dict(seq, task_type=seq.get('task_type','statistics'), status=status, tasks_count=len(tasks), metrics=metrics,
                    selected_metrics=seq.get('metrics') if isinstance(seq.get('metrics'),list) else None,
                    extension_blockers=self.engine.extension_blockers.get(seq['id'],[]),
                    completed_tasks=states['completed'], total_frames=sum(t['total_frames'] for t in tasks),
                    converged_tasks=sum(t['converged_points']==len(t['points']) for t in tasks))

    def read(self, identity=None, since=-1, force=False):
        self.refresh(force, requested=identity)
        with self.lock:
            if not identity:
                return sorted((self.sequence(s, self.by_sequence.get(s['id'], [])) for s in self.seqs.values() if visible(s)),
                              key=lambda s:s['created'], reverse=True)
            if identity not in self.seqs or not visible(self.seqs[identity]):
                raise KeyError('序列不存在')
            jobs = self.by_sequence.get(identity, [])
            full = not self.journal or since < self.journal[0][0]-1 or since > self.revision
            changed = set.union(set(), *(ids for rev,ids,_ in self.journal if rev > since)) if not full else set()
            selected = sorted((t for t in jobs if full or t['id'] in changed),
                              key=lambda t:(-t['priority'],t['created'],t['id']))
            return dict(sequence=self.sequence(self.seqs[identity], jobs), tasks=selected,
                        removed=sorted({i for rev,_,items in self.journal if rev>since and not full
                                        for i,sid in items.items() if sid==identity and i not in self.tasks}), revision=self.revision, full=full)
