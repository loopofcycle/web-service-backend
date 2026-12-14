import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from celery import current_task

from app.core.config import settings
from worker.log_format import clean_text

_MSK = timezone(timedelta(hours=3))


class _MoscowTimeFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        dt = datetime.fromtimestamp(record.created, tz=_MSK)
        return dt.strftime(datefmt or '%H:%M:%S')


logger = logging.getLogger('worker.activity')
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(_MoscowTimeFormatter('%(asctime)s  %(message)s', datefmt='%H:%M:%S'))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def log_activity(
    message: str,
    *,
    level: str = 'info',
    event: str | None = None,
    target_id: str | None = None,
    task_name: str | None = None,
    worker_name: str | None = None,
    details: Any = None,
) -> None:
    text = clean_text(message) or 'worker event'

    log_fn = getattr(logger, level if level in ('debug', 'info', 'warning', 'error') else 'info')
    log_fn(text)

    token = settings.API_SERVICE_TOKEN
    if not token:
        return

    payload = {
        'worker_name': worker_name,
        'task_name': task_name,
        'task_id': None,
        'target_id': str(target_id) if target_id else None,
        'level': level,
        'event': event,
        'message': text,
        'details': _stringify_details(details),
    }
    try:
        request = current_task.request
        payload['worker_name'] = payload['worker_name'] or getattr(request, 'hostname', None)
        payload['task_id'] = getattr(request, 'id', None)
        payload['task_name'] = payload['task_name'] or getattr(request, 'task', None)
    except Exception:
        pass

    try:
        api_base = settings.INTERNAL_API_BASE_URL.rstrip('/')
        response = requests.post(
            f'{api_base}{settings.API_V1_STR}/worker-logs',
            json=payload,
            headers={
                'Authorization': f'Bearer {token}',
                'X-API-Key': token,
            },
            timeout=3,
        )
        if response.status_code >= 400:
            logger.warning('API rejected worker log: %s', response.status_code)
    except Exception as exc:
        logger.warning('failed to send worker log to API: %s', exc)


def _stringify_details(details: Any) -> str | None:
    if details is None:
        return None
    if isinstance(details, str):
        return details
    try:
        return json.dumps(details, default=str)
    except TypeError:
        return str(details)
