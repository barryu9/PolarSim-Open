"""Create actual loose v1.4 records in disposable test stores."""


def legacy_files(store, task_id):
    task = store.get_task(task_id)
    folder = store.task_dir(task_id) / 'chunks'
    for index in range(task['points'][0]['next_chunk']):
        record = store.chunk_record(task_id, index)
        if record.start < 0:
            continue
        marker = folder / f'{task_id}_{index:08d}.json'
        marker.with_suffix('.npz').write_bytes(record.archive_bytes())
        marker.write_bytes(record.metadata_bytes())
    for path in folder.glob(task_id + '_*.psg'):
        path.unlink()
    store._segments.pop(task_id, None)
