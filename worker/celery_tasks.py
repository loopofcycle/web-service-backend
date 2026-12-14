import os
import asyncio
import threading
import time
import subprocess
from pathlib import Path
import requests
from celery.app import Celery
from celery.signals import worker_ready, worker_shutdown

from app.core.config import settings
from app.api.schemas import FamilyFileStatus, ViewerFileStatus

from service.base import ProcessStatus
from service.revit_runner import RevitRunner
from service.ifc_export import host_ifc_path, relative_ifc_path, run_revit_ifc_export

from service.xml_generator import XMLgenerator
from worker.activity_log import log_activity


celery_app = Celery(
    settings.CELERY_WORKER_NAME,
    broker=settings.BROKER_URL,
    backend=settings.BROKER_URL
)
celery_app.conf.update(
    worker_prefetch_multiplier=1,
    worker_concurrency=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
)


def _broker_redis():
    import redis

    return redis.Redis.from_url(settings.BROKER_URL, decode_responses=True)


def _acquire_job_lock(kind: str, target_id: str) -> bool:
    ttl = int(settings.EXPORT_TIMEOUT) + 120
    return bool(
        _broker_redis().set(f'lock:{kind}:{target_id}', '1', nx=True, ex=ttl)
    )


def _release_job_lock(kind: str, target_id: str) -> None:
    try:
        _broker_redis().delete(f'lock:{kind}:{target_id}')
    except Exception:
        pass


def _scripts_dir() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / 'scripts'
        if (candidate / 'run_worker_1.ps1').is_file():
            return candidate
    return here.parents[1] / 'scripts'


_restart_poller_started = False


def _apply_restart_flags() -> None:
    scripts = _scripts_dir()
    control = scripts / '.control'
    restart_ps1 = scripts / 'restart_interactive_worker.ps1'
    control.mkdir(parents=True, exist_ok=True)
    while True:
        for number in (1, 2, 3):
            flag = control / f'restart_{number}'
            try:
                flag.unlink()
            except FileNotFoundError:
                continue
            except OSError:
                continue
            try:
                subprocess.Popen(
                    [
                        'powershell.exe',
                        '-ExecutionPolicy', 'Bypass',
                        '-File', str(restart_ps1),
                        '-Number', str(number),
                    ],
                    cwd=str(scripts.parent),
                )
            except Exception as exc:
                log_activity(
                    f'Could not restart worker_{number}: {exc}',
                    event='restart_failed',
                    level='warning',
                )
        time.sleep(1)


def _ensure_restart_poller() -> None:
    global _restart_poller_started
    if _restart_poller_started:
        return
    _restart_poller_started = True
    threading.Thread(target=_apply_restart_flags, name='restart-flags', daemon=True).start()


@worker_ready.connect
def _on_worker_ready(sender=None, **kwargs):
    hostname = getattr(sender, 'hostname', None) if sender is not None else None
    _ensure_restart_poller()
    log_activity('Worker ready', event='ready', worker_name=hostname)


def _api_headers() -> dict:
    token = settings.API_SERVICE_TOKEN
    if not token:
        raise RuntimeError("API_SERVICE_TOKEN is not set; worker cannot call protected API routes")
    return {
        "Authorization": f"Bearer {token}",
        "X-API-Key": token,
    }


@worker_shutdown.connect
def _on_worker_shutdown(sender=None, **kwargs):
    hostname = getattr(sender, 'hostname', None) if sender is not None else None
    log_activity('Worker stopping', event='shutdown', worker_name=hostname, level='warning')


@celery_app.task(name="process_family")
def run_task(family_id, mode):
    log_activity(
        f'Job received ({mode})',
        event='received',
        target_id=family_id,
        task_name='process_family',
    )
    if not _acquire_job_lock('process_family', family_id):
        log_activity(
            'Skipped: another worker has this family',
            event='skipped',
            target_id=family_id,
            task_name='process_family',
            level='warning',
        )
        return True
    try:
        result = asyncio.run(family_sync_data_task(family_id, mode))
        log_activity(
            'Family done' if result else 'Family failed',
            event='succeeded' if result else 'failed',
            target_id=family_id,
            task_name='process_family',
            level='info' if result else 'error',
        )
        return result
    except Exception as exc:
        log_activity(
            f'Family crashed: {exc}',
            event='failed',
            target_id=family_id,
            task_name='process_family',
            level='error',
        )
        raise
    finally:
        _release_job_lock('process_family', family_id)


async def family_sync_data_task(family_id: str, mode: str):
    api_base = settings.INTERNAL_API_BASE_URL.rstrip('/')
    update_url = f'{api_base}{settings.API_V1_STR}/families/update'
    get_url = f'{api_base}{settings.API_V1_STR}/families/get'
    headers = _api_headers()

    log_activity('Loading family', event='fetch', target_id=family_id, task_name='process_family')
    get_response = requests.get(
        url=get_url,
        params={"file_id": family_id},
        headers=headers,
        timeout=5,
    )
    if get_response.status_code != 200:
        log_activity(
            'Could not load family from API',
            event='failed',
            target_id=family_id,
            task_name='process_family',
            level='error',
        )
        return False

    family_data = get_response.json()['data']
    relative_path = family_data['path']
    title = family_data.get('title') or family_id
    file_path = os.path.join(settings.SERVER_STORAGE_PATH, relative_path.replace('/', os.sep))
    if not os.path.exists(file_path):
        log_activity(
            f'{title}: file missing in storage',
            event='missing',
            target_id=family_id,
            task_name='process_family',
            level='error',
            details={'path': relative_path},
        )
        update_response = requests.post(
            url=update_url,
            json={"id": family_id, "status": FamilyFileStatus.FAILED.value},
            headers=headers,
            timeout=5,
        )
        return False

    log_activity(
        f'{title}: starting Revit ({mode})',
        event='revit_start',
        target_id=family_id,
        task_name='process_family',
        details={'path': relative_path, 'mode': mode},
    )
    update_response = requests.post(
        url=update_url,
        json={"id": family_id, "status": FamilyFileStatus.IN_PROGRESS.value},
        headers=headers,
        timeout=5,
    )

    params_data = [
        ("ADSK_Наименование", None),
        ("ADSK_Количество", "1"),
        ("ADSK_Марка", None),
        ("ADSK_Код изделия", None),
        ("ADSK_Завод-изготовитель", None),
        ("ADSK_Техническая характеристика", None),
        ("ADSK_Единица измерения", "шт."),
        ("ADSK_Масса", None),
    ]
    XMLgenerator.generate_from_dict(
        file_path=settings.PARAMETERS_CONFIG_PATH,
        params_data=params_data,
        types_dict=family_data.get('types_data') or {},
        fop_path=settings.SP_FILE_PATH
    )

    os.makedirs(settings.TASKS_FOLDER, exist_ok=True)
    revit_runner = RevitRunner(
        runner_config={
            "revit_config_path": os.path.join(settings.TASKS_FOLDER, f'task_{family_id}.json'),
            "timeout": settings.EXPORT_TIMEOUT,
            "rsn_file_path": settings.RSN_INI_PATH,
        },
        revit_config={
            "StartupApp": "add_shared_parameters",
            "ParametersConfig": settings.PARAMETERS_CONFIG_PATH,
            "TargetFilePath": file_path,
            "FileID": family_id,
            "AccessMode": mode,
            "ApiKey": settings.API_SERVICE_TOKEN,
            "ApiBaseUrl": settings.INTERNAL_API_BASE_URL.rstrip('/'),
        },
    )
    report = await revit_runner.run_process()

    if report['process_result'] == ProcessStatus.FINISHED.value:
        file_status = FamilyFileStatus.SYNCHRONIZED.value
        log_activity(
            f'{title}: Revit finished',
            event='revit_finished',
            target_id=family_id,
            task_name='process_family',
        )
    else:
        file_status = FamilyFileStatus.FAILED.value
        reason = report.get('revit_result') or report.get('process_result') or 'unknown error'
        log_activity(
            f'{title}: Revit failed — {reason}',
            event='revit_failed',
            target_id=family_id,
            task_name='process_family',
            level='error',
        )
    final_response = requests.post(
        url=update_url,
        json={"id": family_id, "status": file_status},
        headers=headers,
        timeout=5,
    )
    return True


@celery_app.task(name="export_ifc")
def run_ifc_export(file_id):
    log_activity(
        'Job received (IFC export)',
        event='received',
        target_id=file_id,
        task_name='export_ifc',
    )
    if not _acquire_job_lock('export_ifc', file_id):
        log_activity(
            'Skipped: another worker has this IFC export',
            event='skipped',
            target_id=file_id,
            task_name='export_ifc',
            level='warning',
        )
        return True
    try:
        result = ifc_export_task(file_id)
        log_activity(
            'IFC export done' if result else 'IFC export failed',
            event='succeeded' if result else 'failed',
            target_id=file_id,
            task_name='export_ifc',
            level='info' if result else 'error',
        )
        return result
    except Exception as exc:
        log_activity(
            f'IFC export crashed: {exc}',
            event='failed',
            target_id=file_id,
            task_name='export_ifc',
            level='error',
        )
        raise
    finally:
        _release_job_lock('export_ifc', file_id)


def ifc_export_task(file_id: str) -> bool:
    api_base = settings.INTERNAL_API_BASE_URL.rstrip('/')
    update_url = f'{api_base}{settings.API_V1_STR}/files/update'
    get_url = f'{api_base}{settings.API_V1_STR}/files/get'
    headers = _api_headers()

    get_response = requests.get(
        url=get_url,
        params={"file_id": file_id},
        headers=headers,
        timeout=5,
    )
    if get_response.status_code != 200:
        log_activity(
            'Could not load file from API',
            event='failed',
            target_id=file_id,
            task_name='export_ifc',
            level='error',
        )
        return False

    file_data = get_response.json()['data']
    source_path = file_data.get('source_path')
    title = file_data.get('title') or file_id
    project_id = file_data.get('project_id')

    def mark_failed() -> None:
        requests.post(
            url=update_url,
            json={"id": file_id, "status": ViewerFileStatus.FAILED.value},
            headers=headers,
            timeout=5,
        )

    if not source_path or not project_id:
        log_activity(
            'Missing source file or project',
            event='failed',
            target_id=file_id,
            task_name='export_ifc',
            level='error',
        )
        mark_failed()
        return False

    input_rvt = os.path.join(settings.SERVER_STORAGE_PATH, source_path.replace('/', os.sep))
    if not os.path.isfile(input_rvt):
        log_activity(
            f'{title}: RVT missing in storage',
            event='missing',
            target_id=file_id,
            task_name='export_ifc',
            level='error',
        )
        mark_failed()
        return False

    log_activity(
        f'{title}: starting IFC export',
        event='revit_start',
        target_id=file_id,
        task_name='export_ifc',
        details={'source_path': source_path},
    )
    requests.post(
        url=update_url,
        json={"id": file_id, "status": ViewerFileStatus.IN_PROGRESS.value},
        headers=headers,
        timeout=5,
    )

    relative_url = relative_ifc_path(project_id, title)
    output_ifc = host_ifc_path(relative_url)
    success, log = run_revit_ifc_export(input_rvt, output_ifc)

    if not success:
        log_activity(
            f'{title}: IFC export failed',
            event='revit_failed',
            target_id=file_id,
            task_name='export_ifc',
            level='error',
            details=log,
        )
        mark_failed()
        return False

    requests.post(
        url=update_url,
        json={
            "id": file_id,
            "status": ViewerFileStatus.READY.value,
            "url": relative_url.replace('\\', '/'),
            "size": os.path.getsize(output_ifc),
        },
        headers=headers,
        timeout=5,
    )
    log_activity(
        f'{title}: IFC export finished',
        event='revit_finished',
        target_id=file_id,
        task_name='export_ifc',
        details={'url': relative_url},
    )
    return True
