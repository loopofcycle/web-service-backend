"""Helpers for Revit 2022 family_parameters jobs written by the worker."""
from __future__ import annotations

import json
import os
import uuid
from typing import Iterable, Sequence

REVIT_2022_DIR = r"C:\Program Files\Autodesk\Revit 2022"
REVIT_2022_EXE = r"C:\Program Files\Autodesk\Revit 2022\Revit.exe"
FAMILY_PARAMETERS_PROJECT_ROOT_ENV = "FAMILY_PARAMETERS_PROJECT_ROOT"
FAMILY_PARAMETERS_JOB_TYPE = "family_parameters"
FAMILY_PARAMETERS_REQUEST_NAME = "family_parameters.request.json"
FAMILY_PARAMETERS_RESULT_SUFFIX = ".family_parameters.result.json"
FAMILY_PARAMETERS_PROGRESS_SUFFIX = ".family_parameters.progress.json"
READ_BATCH_WORKER_COUNT = 1
COMPLETION_MARKERS = (
    "[app_stopped]",
    "[app_stoped]",
    "[app_finished]",
)
FAMILY_PARAMETERS_DONE_MARKER = "family_parameters is done"

ADSK_READ_PARAMS = [
    ("ADSK_Наименование", None),
    ("ADSK_Количество", None),
    ("ADSK_Марка", None),
    ("ADSK_Код изделия", None),
    ("ADSK_Завод-изготовитель", None),
    ("ADSK_Техническая характеристика", None),
    ("ADSK_Единица измерения", None),
    ("ADSK_Масса", None),
    ("ADSK_Примечание", None),
    ("EI_UUID", None),
    ("ADSK_Версия семейства", None),
]


def revit_2022_executable() -> str:
    return REVIT_2022_EXE


def revit_2022_launch_args() -> list[str]:
    return [REVIT_2022_EXE, "/language", "RUS"]


def jobs_directory(project_root: str) -> str:
    return os.path.join(project_root, ".agent", "jobs")


def request_path(project_root: str) -> str:
    return os.path.join(jobs_directory(project_root), FAMILY_PARAMETERS_REQUEST_NAME)


def result_path(project_root: str, job_id: str) -> str:
    safe_id = _safe_job_id(job_id)
    return os.path.join(jobs_directory(project_root), safe_id + FAMILY_PARAMETERS_RESULT_SUFFIX)


def progress_path(project_root: str, job_id: str) -> str:
    safe_id = _safe_job_id(job_id)
    return os.path.join(jobs_directory(project_root), safe_id + FAMILY_PARAMETERS_PROGRESS_SUFFIX)


def _safe_job_id(job_id: str) -> str:
    invalid = '<>:"/\\|?*'
    value = job_id or "unknown"
    for character in invalid:
        value = value.replace(character, "_")
    return value


def family_is_missing_on_disk(file_path: str) -> bool:
    return not os.path.isfile(file_path)


def family_already_synchronized(family_data: dict) -> bool:
    status = str(family_data.get("status") or "")
    category_id = family_data.get("category_id")
    return status == "synchronized" and category_id not in (None, "", "None")


def family_status_is_missing(family_data: dict) -> bool:
    return str(family_data.get("status") or "") == "missing"


def requested_family_ids(request_info) -> list[str]:
    ids: list[str] = []
    if request_info:
        request_id = getattr(request_info, "id", None)
        if request_id:
            ids.append(str(request_id))
        for family_id in getattr(request_info, "ids", None) or []:
            if family_id:
                ids.append(str(family_id))
    return list(dict.fromkeys(ids))


def should_queue_family_for_read(family) -> bool:
    status = getattr(family, "status", None) or ""
    category_id = getattr(family, "category_id", None)
    if status == "missing":
        return False
    if status == "synchronized" and category_id is not None:
        return False
    return True


def split_family_batches(
    family_ids: Sequence[str],
    worker_count: int = READ_BATCH_WORKER_COUNT,
) -> list[list[str]]:
    ids = [str(family_id) for family_id in family_ids if family_id]
    if not ids:
        return []
    count = max(1, min(int(worker_count), len(ids)))
    batches: list[list[str]] = [[] for _ in range(count)]
    for index, family_id in enumerate(ids):
        batches[index % count].append(family_id)
    return [batch for batch in batches if batch]


def new_job_id(prefix: str = "family") -> str:
    return f"{prefix}_{uuid.uuid4()}"


def build_family_parameters_job(
    *,
    job_id: str,
    families: Sequence[dict],
    access_mode: str,
    api_base_url: str,
    api_key: str,
    project_root: str,
    shared_parameter_file_path: str,
) -> dict:
    if not families:
        raise ValueError("families is required")

    first = families[0]
    actions = _actions_for_mode(access_mode)
    family_entries = []
    for item in families:
        family_entries.append(
            {
                "file_id": str(item["file_id"]),
                "family_path": item["family_path"],
                "parameters_config": item.get("parameters_config") or "",
            }
        )

    return {
        "job_type": FAMILY_PARAMETERS_JOB_TYPE,
        "job_id": job_id,
        "params": {
            "project_root": project_root,
            "family_path": first["family_path"],
            "parameters_config": first.get("parameters_config") or "",
            "shared_parameter_file_path": shared_parameter_file_path,
            "access_mode": access_mode,
            "actions": actions,
            "file_id": str(first["file_id"]),
            "api_base_url": api_base_url.rstrip("/"),
            "api_key": api_key,
            "families": family_entries,
        },
        "unattended": {
            "model_path": first["family_path"],
            "exit_revit_after": True,
        },
    }


def _actions_for_mode(access_mode: str) -> list[str]:
    mode = access_mode or ""
    actions: list[str] = []
    if "add" in mode:
        actions.append("add_parameters")
    if "write" in mode:
        actions.append("write_parameters")
    if "read" in mode:
        actions.append("preview")
        actions.append("read_parameters")
    if not actions:
        actions.append("read_parameters")
    return actions


def write_family_parameters_job(project_root: str, job: dict) -> str:
    directory = jobs_directory(project_root)
    os.makedirs(directory, exist_ok=True)
    path = request_path(project_root)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(job, handle, ensure_ascii=False, indent=2)
    return path


def read_json_file(path: str) -> dict | None:
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def completed_family_map(progress: dict | None) -> dict[str, str]:
    mapping: dict[str, str] = {}
    if not progress:
        return mapping
    for item in progress.get("completed") or []:
        if not isinstance(item, dict):
            continue
        file_id = str(item.get("file_id") or "")
        if not file_id:
            continue
        mapping[file_id] = str(item.get("status") or "failed")
    return mapping


def unfinished_family_ids(
    family_ids: Iterable[str],
    progress: dict | None,
) -> list[str]:
    done = completed_family_map(progress)
    remaining = []
    for family_id in family_ids:
        if str(family_id) not in done:
            remaining.append(str(family_id))
    return remaining


def current_unfinished_family_id(progress: dict | None, remaining: Sequence[str]) -> str | None:
    current = None
    if progress:
        current = progress.get("current_file_id")
    if current and str(current) in {str(item) for item in remaining}:
        return str(current)
    if remaining:
        return str(remaining[0])
    return None
