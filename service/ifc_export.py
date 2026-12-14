import os
import subprocess
from pathlib import Path

from app.core.config import settings


def relative_ifc_path(project_id, title: str) -> str:
    safe_title = str(title).replace('\\', '_').replace('/', '_').replace(':', '_')
    if not safe_title.lower().endswith('.ifc'):
        safe_title = f'{safe_title}.ifc'
    return f'{project_id}/{safe_title}'


def host_ifc_path(relative_url: str) -> str:
    return os.path.join(settings.SERVER_IFC_STORAGE_PATH, relative_url.replace('/', os.sep))


def run_revit_ifc_export(input_rvt: str, output_ifc: str) -> tuple[bool, str]:
    script = settings.REVIT_IFC_EXPORT_SCRIPT
    if not os.path.isfile(script):
        return False, f'export script not found: {script}'

    Path(output_ifc).parent.mkdir(parents=True, exist_ok=True)

    timeout_minutes = max(1, settings.EXPORT_TIMEOUT // 60)
    cmd = [
        'powershell.exe',
        '-NoProfile',
        '-ExecutionPolicy', 'Bypass',
        '-File', script,
        '-InputRvt', input_rvt,
        '-OutputIfc', output_ifc,
        '-TimeoutMinutes', str(timeout_minutes),
    ]
    config = settings.IFC_EXPORT_CONFIG_PATH
    if config and os.path.isfile(config):
        cmd.extend(['-Config', config])

    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=settings.EXPORT_TIMEOUT + 120,
        )
    except subprocess.TimeoutExpired:
        return False, 'export timed out'
    except FileNotFoundError:
        return False, 'powershell.exe not found'

    log = ((completed.stdout or '') + (completed.stderr or '')).strip()
    if completed.returncode != 0:
        return False, log or f'export failed with code {completed.returncode}'
    if not os.path.isfile(output_ifc):
        return False, log or 'IFC was not created'
    return True, log
