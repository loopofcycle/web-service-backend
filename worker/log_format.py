import re

_SKIP = (
    'gpu_process',
    'Lost UI shared context',
    'DevTools listening',
    'AdSSO',
    'received config from dict',
    'received config from json',
    'initiated',
    'celery task executed',
    'set revit config',
    'witing 10 sec',
    'waiting 10 sec',
    'waiting 10 sec to finish',
    'parameter=',
)

_PID_PREFIX = re.compile(r'^\[pid=\d+\]:\s*')
_STARTING_CMD = re.compile(r'starting cmd=.*pid=(\d+)')
_WAITING_APP = re.compile(r'waiting for app:\s*\[pid=(\d+)\]')
_EXPORT = re.compile(r'running export with "(.+)"')
_STATUS_ENUM = re.compile(r'ProcessStatus\.(\w+)')


def clean_text(message: str | None) -> str:
    text = ' '.join(str(message or '').replace('\r', ' ').split())
    text = _STATUS_ENUM.sub(lambda match: match.group(1).lower(), text)
    if len(text) > 240:
        text = text[:237] + '...'
    return text


def format_revit_line(message: str | None) -> str | None:
    text = clean_text(message)
    if not text:
        return None
    if any(skip in text for skip in _SKIP):
        return None

    text = _PID_PREFIX.sub('', text)

    match = _STARTING_CMD.search(text)
    if match:
        return f'Revit started (pid {match.group(1)})'

    match = _WAITING_APP.search(text)
    if match:
        return f'Waiting for plugin (pid {match.group(1)})'

    match = _EXPORT.search(text)
    if match:
        return f'Processing {match.group(1)}'

    replacements = (
        ('[opening]', 'Opening family'),
        ('[file_opened]', 'Family opened'),
        ('[app_finished]', 'Revit finished'),
        ('[app_stoped]', 'Revit stopped'),
        ('[unexpected_dialogue]', 'Unexpected Revit dialog'),
        ('[failed_to_open_file]', 'Could not open family'),
        ('[failed_to_load_LIB_file]', 'Could not load LIB file'),
        ('[LIB_file_not_found]', 'LIB file not found'),
        ('backend login succeeded', 'Signed in to API'),
        ('backend login', 'Signing in to API'),
        ('Successfully sent', 'Sent family data'),
        ('terminating', 'Closing Revit'),
        ('terminated', 'Revit closed'),
        ('file not found', 'Family file not found'),
        ('process was shut down', 'Revit exited unexpectedly'),
        ('exterminated due to timeout', 'Stopped: timeout'),
        ('was terminated due to timeout', 'Stopped: timeout'),
    )
    for marker, label in replacements:
        if marker in text:
            return label

    if text.startswith('title='):
        return f'Title: {text.split("=", 1)[1].strip()}'
    if text.startswith('status='):
        return f'Status: {text.split("=", 1)[1].strip()}'
    if text.startswith('category='):
        return f'Category: {text.split("=", 1)[1].strip()}'
    if text.startswith('type='):
        return f'Type: {text.split("=", 1)[1].strip()}'

    if text.startswith('msg:') or 'result:' in text:
        return None
    return text
