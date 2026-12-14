from app.core.config import settings
from app.db.models import File, Project, User, WorkerLog


def _as_id(value) -> str | None:
    return str(value) if value is not None else None


def _as_dt(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return str(value)


def _as_dt_utc(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, 'isoformat'):
        if getattr(value, 'tzinfo', None) is None:
            return value.isoformat() + 'Z'
        return value.isoformat()
    return str(value)


def file_download_link(file_id) -> str:
    base = settings.PUBLIC_API_BASE_URL.rstrip('/')
    return f'{base}{settings.API_V1_STR}/files/download?file_id={file_id}'


def file_public_dict(item: File) -> dict:
    return {
        'id': _as_id(item.id),
        'title': item.title,
        'size': item.size,
        'url': item.url,
        'author': item.author,
        'status': item.status,
        'source_path': item.source_path,
        'project_id': _as_id(item.project_id),
        'file_link': file_download_link(item.id) if item.url else None,
        'created_at': _as_dt(item.created_at),
        'updated_at': _as_dt(item.updated_at),
    }


def project_public_dict(project: Project, files: list[File] | None = None) -> dict:
    return {
        'id': _as_id(project.id),
        'name': project.name,
        'company': project.company,
        'address': project.address,
        'files': [file_public_dict(item) for item in (files or [])],
        'created_at': _as_dt(project.created_at),
        'updated_at': _as_dt(project.updated_at),
    }


ADMIN_ROLE = 'admin'


def is_admin(user: User) -> bool:
    return user.role == ADMIN_ROLE


def worker_log_public_dict(item: WorkerLog) -> dict:
    return {
        'id': _as_id(item.id),
        'worker_name': item.worker_name,
        'task_name': item.task_name,
        'task_id': item.task_id,
        'target_id': item.target_id,
        'level': item.level,
        'event': item.event,
        'message': item.message,
        'details': item.details,
        'created_at': _as_dt_utc(item.created_at),
        'updated_at': _as_dt_utc(item.updated_at),
    }


def user_public_dict(user: User, project_ids: list | None = None) -> dict:
    return {
        'id': _as_id(user.id),
        'email': user.email,
        'name': user.name,
        'role': user.role,
        'access': 'all' if is_admin(user) else 'assigned',
        'project_ids': [_as_id(pid) for pid in (project_ids or [])],
        'created_at': _as_dt(user.created_at),
        'updated_at': _as_dt(user.updated_at),
    }
