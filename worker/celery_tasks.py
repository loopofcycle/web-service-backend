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
from service.family_write import (
    build_write_types_dict,
    family_saved_by_later_revit,
    write_parameter_definitions,
)
from service.revit_job import (
    ADSK_READ_PARAMS,
    build_family_parameters_job,
    current_unfinished_family_id,
    family_already_synchronized,
    family_is_missing_on_disk,
    family_status_is_missing,
    jobs_directory,
    new_job_id,
    progress_path,
    read_json_file,
    request_path,
    result_path,
    unfinished_family_ids,
    write_family_parameters_job,
)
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


def _family_api():
    api_base = settings.INTERNAL_API_BASE_URL.rstrip('/')
    return {
        'api_base': api_base,
        'update_url': f'{api_base}{settings.API_V1_STR}/families/update',
        'get_url': f'{api_base}{settings.API_V1_STR}/families/get',
        'headers': _api_headers(),
    }


def _update_family_status(family_id: str, status: str) -> None:
    api = _family_api()
    requests.post(
        url=api['update_url'],
        json={"id": family_id, "status": status},
        headers=api['headers'],
        timeout=5,
    )


def _load_family(family_id: str) -> dict | None:
    api = _family_api()
    get_response = requests.get(
        url=api['get_url'],
        params={"file_id": family_id},
        headers=api['headers'],
        timeout=5,
    )
    if get_response.status_code != 200:
        return None
    return get_response.json().get('data') or None


def _host_family_path(relative_path: str) -> str:
    return os.path.join(settings.SERVER_STORAGE_PATH, relative_path.replace('/', os.sep))


def _write_family_parameters_xml(file_path: str, family_data: dict, mode: str) -> None:
    if "write" in (mode or ""):
        family_id = str(family_data.get("id") or "")
        family_version = str(family_data.get("family_version") or "1.0.0")
        XMLgenerator.generate_from_dict(
            file_path=file_path,
            params_data=write_parameter_definitions(family_id, family_version),
            types_dict=build_write_types_dict(family_data),
            fop_path=settings.SP_FILE_PATH,
        )
        return
    XMLgenerator.generate_from_dict(
        file_path=file_path,
        params_data=ADSK_READ_PARAMS,
        types_dict=family_data.get("types_data") or {},
        fop_path=settings.SP_FILE_PATH,
    )


def _prepare_job_root(job_id: str) -> str:
    project_root = os.path.join(settings.TASKS_FOLDER, job_id)
    os.makedirs(jobs_directory(project_root), exist_ok=True)
    return project_root


async def _run_revit_job(project_root: str, job: dict, family_count: int) -> dict:
    job_id = job['job_id']
    timeout = int(settings.EXPORT_TIMEOUT) * max(1, family_count)
    revit_runner = RevitRunner(
        runner_config={
            "project_root": project_root,
            "request_path": request_path(project_root),
            "result_path": result_path(project_root, job_id),
            "timeout": timeout,
            "rsn_file_path": settings.RSN_INI_PATH,
        },
        revit_config=job,
    )
    return await revit_runner.run_process()


@celery_app.task(name="process_family")
def run_task(family_id, mode):
    log_activity(
        f'Job received ({mode})',
        event='received',
        target_id=family_id,
        task_name='process_family',
    )
    if mode == 'read' or 'write' in (mode or ''):
        return run_family_batch([str(family_id)], mode)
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


@celery_app.task(name="process_family_batch")
def run_family_batch(family_ids, mode='read'):
    family_ids = [str(family_id) for family_id in (family_ids or [])]
    log_activity(
        f'Batch received ({mode}) count={len(family_ids)}',
        event='received',
        target_id=family_ids[0] if family_ids else None,
        task_name='process_family_batch',
    )
    locked_ids = []
    try:
        for family_id in family_ids:
            if _acquire_job_lock('process_family', family_id):
                locked_ids.append(family_id)
            else:
                log_activity(
                    'Skipped: another worker has this family',
                    event='skipped',
                    target_id=family_id,
                    task_name='process_family_batch',
                    level='warning',
                )
        if not locked_ids:
            return True
        result = asyncio.run(family_batch_sync_task(locked_ids, mode))
        log_activity(
            'Batch done' if result else 'Batch failed',
            event='succeeded' if result else 'failed',
            target_id=locked_ids[0],
            task_name='process_family_batch',
            level='info' if result else 'error',
        )
        return result
    except Exception as exc:
        log_activity(
            f'Batch crashed: {exc}',
            event='failed',
            target_id=locked_ids[0] if locked_ids else None,
            task_name='process_family_batch',
            level='error',
        )
        raise
    finally:
        for family_id in locked_ids:
            _release_job_lock('process_family', family_id)


def _prepare_family_work_item(family_id: str, project_root: str, mode: str) -> dict | None:
    log_activity('Loading family', event='fetch', target_id=family_id, task_name='process_family')
    family_data = _load_family(family_id)
    if not family_data:
        log_activity(
            'Could not load family from API',
            event='failed',
            target_id=family_id,
            task_name='process_family',
            level='error',
        )
        return None

    relative_path = family_data['path']
    title = family_data.get('title') or family_id
    file_path = _host_family_path(relative_path)

    if mode == 'read' and family_already_synchronized(family_data):
        log_activity(
            f'{title}: already synchronized with a category',
            event='skipped',
            target_id=family_id,
            task_name='process_family',
        )
        return {'skip': True, 'family_id': family_id, 'title': title}

    if family_status_is_missing(family_data) or family_is_missing_on_disk(file_path):
        log_activity(
            f'{title}: file missing in storage',
            event='missing',
            target_id=family_id,
            task_name='process_family',
            level='error',
            details={'path': relative_path},
        )
        _update_family_status(family_id, FamilyFileStatus.FAILED.value)
        return {'skip': True, 'failed': True, 'family_id': family_id, 'title': title}

    if 'write' in (mode or '') and family_saved_by_later_revit(file_path):
        log_activity(
            f'{title}: saved by a later Revit version, skipped',
            event='skipped',
            target_id=family_id,
            task_name='process_family',
            details={'path': relative_path},
        )
        return {
            'skip': True,
            'later_version': True,
            'family_id': family_id,
            'title': title,
        }

    xml_path = os.path.join(project_root, f'params_{family_id}.xml')
    _write_family_parameters_xml(xml_path, family_data, mode)
    return {
        'skip': False,
        'family_id': family_id,
        'title': title,
        'file_id': family_id,
        'family_path': file_path,
        'parameters_config': xml_path,
        'relative_path': relative_path,
    }


async def family_batch_sync_task(family_ids: list[str], mode: str):
    remaining = list(family_ids)
    any_failed = False
    while remaining:
        job_id = new_job_id('batch')
        project_root = _prepare_job_root(job_id)
        work_items = []
        for family_id in remaining:
            item = _prepare_family_work_item(family_id, project_root, mode)
            if item is None:
                any_failed = True
                continue
            if item.get('skip'):
                if item.get('failed'):
                    any_failed = True
                continue
            work_items.append(item)

        if not work_items:
            break

        for item in work_items:
            log_activity(
                f"{item['title']}: starting Revit 2022 ({mode})",
                event='revit_start',
                target_id=item['family_id'],
                task_name='process_family_batch',
                details={'path': item['relative_path'], 'mode': mode},
            )
            _update_family_status(item['family_id'], FamilyFileStatus.IN_PROGRESS.value)

        job = build_family_parameters_job(
            job_id=job_id,
            families=work_items,
            access_mode=mode,
            api_base_url=settings.INTERNAL_API_BASE_URL,
            api_key=settings.API_SERVICE_TOKEN,
            project_root=project_root,
            shared_parameter_file_path=settings.SP_FILE_PATH,
        )
        write_family_parameters_job(project_root, job)
        report = await _run_revit_job(project_root, job, len(work_items))
        progress = read_json_file(progress_path(project_root, job_id))
        result = read_json_file(result_path(project_root, job_id))
        work_ids = [item['family_id'] for item in work_items]
        unfinished = unfinished_family_ids(work_ids, progress)

        completed = {}
        if progress:
            for row in progress.get('completed') or []:
                if isinstance(row, dict) and row.get('file_id'):
                    completed[str(row['file_id'])] = str(row.get('status') or 'failed')

        for item in work_items:
            family_id = item['family_id']
            title = item['title']
            status = completed.get(family_id)
            if status == 'ok':
                _update_family_status(family_id, FamilyFileStatus.SYNCHRONIZED.value)
                log_activity(
                    f'{title}: Revit finished',
                    event='revit_finished',
                    target_id=family_id,
                    task_name='process_family_batch',
                )
            elif status == 'failed':
                any_failed = True
                _update_family_status(family_id, FamilyFileStatus.FAILED.value)
                log_activity(
                    f'{title}: Revit failed',
                    event='revit_failed',
                    target_id=family_id,
                    task_name='process_family_batch',
                    level='error',
                )

        process_finished = report.get('process_result') == ProcessStatus.FINISHED.value
        if unfinished and not process_finished:
            crashed_id = current_unfinished_family_id(progress, unfinished)
            if crashed_id:
                any_failed = True
                _update_family_status(crashed_id, FamilyFileStatus.FAILED.value)
                log_activity(
                    'Revit 2022 stopped before this family finished',
                    event='revit_failed',
                    target_id=crashed_id,
                    task_name='process_family_batch',
                    level='error',
                    details={
                        'reason': report.get('revit_result') or report.get('process_result'),
                    },
                )
                remaining = [family_id for family_id in unfinished if family_id != crashed_id]
            else:
                remaining = unfinished
            continue

        if unfinished and process_finished:
            for family_id in unfinished:
                any_failed = True
                _update_family_status(family_id, FamilyFileStatus.FAILED.value)
            if result and result.get('status') != 'ok':
                log_activity(
                    f"family_parameters job failed: {result.get('message')}",
                    event='revit_failed',
                    target_id=unfinished[0],
                    task_name='process_family_batch',
                    level='error',
                )
        remaining = []

    return not any_failed


async def family_sync_data_task(family_id: str, mode: str):
    job_id = new_job_id(f'family_{family_id}')
    project_root = _prepare_job_root(job_id)
    item = _prepare_family_work_item(family_id, project_root, mode)
    if item is None:
        return False
    if item.get('skip'):
        return not item.get('failed')

    log_activity(
        f"{item['title']}: starting Revit 2022 ({mode})",
        event='revit_start',
        target_id=family_id,
        task_name='process_family',
        details={'path': item['relative_path'], 'mode': mode},
    )
    _update_family_status(family_id, FamilyFileStatus.IN_PROGRESS.value)
    job = build_family_parameters_job(
        job_id=job_id,
        families=[item],
        access_mode=mode,
        api_base_url=settings.INTERNAL_API_BASE_URL,
        api_key=settings.API_SERVICE_TOKEN,
        project_root=project_root,
        shared_parameter_file_path=settings.SP_FILE_PATH,
    )
    write_family_parameters_job(project_root, job)
    report = await _run_revit_job(project_root, job, 1)
    progress = read_json_file(progress_path(project_root, job_id))
    status = None
    if progress:
        for row in progress.get('completed') or []:
            if isinstance(row, dict) and str(row.get('file_id')) == str(family_id):
                status = str(row.get('status') or '')
    if status == 'ok' and report.get('process_result') == ProcessStatus.FINISHED.value:
        file_status = FamilyFileStatus.SYNCHRONIZED.value
        log_activity(
            f"{item['title']}: Revit finished",
            event='revit_finished',
            target_id=family_id,
            task_name='process_family',
        )
        ok = True
    else:
        file_status = FamilyFileStatus.FAILED.value
        reason = report.get('revit_result') or report.get('process_result') or 'unknown error'
        log_activity(
            f"{item['title']}: Revit failed — {reason}",
            event='revit_failed',
            target_id=family_id,
            task_name='process_family',
            level='error',
        )
        ok = False
    _update_family_status(family_id, file_status)
    return ok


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
