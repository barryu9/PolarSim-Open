"""Authenticated sequence maintenance routes; all disk work stays off the web loop."""
from .compact_jobs import CompactJobs


def attach(app, store, engine, exports):
    jobs = CompactJobs(store,engine,exports)
    app.state.compact_jobs = jobs

    @app.post('/api/compactions/jobs',status_code=202)
    def submit_compaction(body:dict):
        return jobs.submit(body.get('sequence_ids'))

    @app.get('/api/compactions/jobs')
    def list_compactions():
        return jobs.list()

    @app.get('/api/compactions/jobs/{key}')
    def compaction_status(key:str):
        return jobs.get(key)

    @app.post('/api/compactions/jobs/{key}/keep-originals')
    def keep_originals(key:str):
        return jobs.keep(key)

    @app.post('/api/compactions/jobs/{key}/delete-originals',status_code=202)
    def confirm_compaction_cleanup(key:str,body:dict):
        return jobs.confirm(key,body.get('confirmation_token'),body.get('sequence_ids'))

    @app.post('/api/compactions/jobs/{key}/cancel',status_code=202)
    def cancel_compaction(key:str):
        return jobs.cancel(key)
