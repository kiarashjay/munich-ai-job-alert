"""Private saved evidence and permanent export reservations; no job-history writes."""
from datetime import datetime, timezone
import hashlib
import json
import os
from urllib.parse import quote
import requests

BUCKET = 'maryam-job-reports'
MAX_BYTES = 1024 * 1024
_ready = False


def api(method, path, *, allowed=(200, 201, 204), **kwargs):
    url = os.getenv('SUPABASE_URL', '').strip().rstrip('/')
    key = os.getenv('SUPABASE_SECRET_KEY', '').strip()
    if not url or not key:
        raise RuntimeError('Persistent report storage configuration missing')
    headers = {'apikey': key}
    if not key.startswith('sb_secret_'):
        headers['Authorization'] = 'Bearer ' + key
    headers.update(kwargs.pop('headers', {}))
    response = requests.request(method, url + path, headers=headers, timeout=15, **kwargs)
    if response.status_code not in allowed:
        raise RuntimeError('Report storage HTTP ' + str(response.status_code))
    return response


def ensure_bucket():
    global _ready
    if _ready:
        return
    api('POST', '/storage/v1/bucket', allowed=(200, 201, 400, 409), json={
        'id': BUCKET, 'name': BUCKET, 'public': False,
        'file_size_limit': MAX_BYTES, 'allowed_mime_types': ['application/json']})
    response = api('GET', '/storage/v1/bucket/' + BUCKET)
    if response.json().get('public') is not False:
        raise RuntimeError('Report storage must be private')
    _ready = True


def object_path(name):
    return '/storage/v1/object/' + quote(BUCKET + '/' + name, safe='/')


def evidence_name(job_id):
    return 'evidence/' + hashlib.sha256(str(job_id).encode()).hexdigest() + '.json'


def save_evidence(job):
    if not str(job.get('description') or '').strip():
        return False
    ensure_bucket()
    fields = ('company', 'title', 'location', 'url', 'source', 'description', 'posted_at', 'type')
    saved = {field: job.get(field, '') for field in fields}
    saved.update(job_id=str(job['id']), saved_at=datetime.now(timezone.utc).isoformat())
    data = json.dumps(saved, ensure_ascii=False).encode()
    if len(data) > MAX_BYTES:
        raise RuntimeError('Description exceeds storage guard; no text truncated')
    response = api('POST', object_path(evidence_name(job['id'])), allowed=(200, 201, 400, 409),
                   headers={'Content-Type': 'application/json', 'x-upsert': 'false'}, data=data)
    if response.status_code in (400, 409) and response.json().get('error') != 'Duplicate':
        raise RuntimeError('Could not persist original description')
    return True


def load_evidence(job_id):
    response = api('GET', object_path(evidence_name(job_id)), allowed=(200, 400, 404))
    if response.status_code != 200:
        if str(response.json().get('statusCode')) != '404' and response.status_code != 404:
            raise RuntimeError('Could not read saved description')
        return None
    saved = response.json()
    if saved.get('job_id') != str(job_id):
        raise RuntimeError('Saved description identity mismatch')
    return saved


def period_name(end):
    return 'deliveries/' + hashlib.sha256(end.encode()).hexdigest() + '.json'


def claim_period(end, token, count):
    data = {'period_end': end, 'token': token, 'job_count': count, 'outcome': 'claimed',
            'claimed_at': datetime.now(timezone.utc).isoformat()}
    response = api('POST', object_path(period_name(end)), allowed=(200, 201, 400, 409),
                   headers={'Content-Type': 'application/json', 'x-upsert': 'false'},
                   data=json.dumps(data).encode())
    if response.status_code in (200, 201):
        return True
    if response.json().get('error') == 'Duplicate':
        return False
    raise RuntimeError('Could not reserve export; no Telegram send attempted')


def finish_period(end, token, delivered):
    path = object_path(period_name(end))
    data = api('GET', path).json()
    if data.get('token') != token or data.get('outcome') != 'claimed':
        raise RuntimeError('Export reservation ownership mismatch')
    data.update(outcome='delivered' if delivered else 'uncertain',
                finished_at=datetime.now(timezone.utc).isoformat())
    api('PUT', path, headers={'Content-Type': 'application/json'}, data=json.dumps(data).encode())


def verify_storage():
    """Check real write/read/duplicate/update access using a disposable probe only."""
    import uuid
    ensure_bucket()
    name = 'probes/' + str(uuid.uuid4()) + '.json'
    path = object_path(name)
    headers = {'Content-Type': 'application/json', 'x-upsert': 'false'}
    try:
        api('POST', path, headers=headers, data=b'{"probe":true}')
        duplicate = api('POST', path, headers=headers, data=b'{"probe":false}', allowed=(400,409))
        if duplicate.json().get('error') != 'Duplicate':
            raise RuntimeError('Atomic duplicate protection unavailable')
        if api('GET', path).json() != {'probe': True}:
            raise RuntimeError('Stored evidence changed unexpectedly')
        api('PUT', path, headers={'Content-Type':'application/json'}, data=b'{"finished":true}')
        if api('GET', path).json() != {'finished': True}:
            raise RuntimeError('Report outcome writes unavailable')
    finally:
        api('DELETE', '/storage/v1/object/' + BUCKET, json={'prefixes':[name]})
    print('Private report storage and atomic duplicate protection verified')
