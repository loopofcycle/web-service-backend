from enum import Enum
from pydantic import BaseModel


class CategoryRequest(BaseModel):
    name: str
    number: str | None = None
    label: str | None = None


class FamilyFileStatus(Enum):
    PENDING = 'pending'
    MISSING = 'missing'
    UPDATED = 'updated'
    SYNCHRONIZED = 'synchronized'
    DELETED = 'deleted'
    IN_PROGRESS = 'in_progress'
    FAILED = 'failed'


class FamilyFileRequest(BaseModel):
    id: str | None = None
    title: str | None = None
    status: str | None = None
    category: str | None = None
    path: str | None = None
    updated_at: str | None = None
    size: int | None = None
    revit_version: str | None = None
    family_version: str | None = None


class FamilyWriteRequest(BaseModel):
    id: str | None = None
    ids: list[str] | None = None
    types: dict[str, dict[str, str | None]] | None = None


class FamilyRenameRequest(BaseModel):
    id: str
    title: str


class Response(BaseModel):
    message: str
    data: list | dict

    def as_dict(self):
        return {'message': self.message, 'data': self.data}


class ViewerFileStatus(Enum):
    PENDING = 'pending'
    IN_PROGRESS = 'in_progress'
    READY = 'ready'
    FAILED = 'failed'


class ProjectRequest(BaseModel):
    id: str | None = None
    name: str | None = None
    company: str | None = None
    address: str | None = None


class FileRequest(BaseModel):
    id: str | None = None
    title: str | None = None
    size: int | None = None
    url: str | None = None
    author: str | None = None
    project_id: str | None = None
    status: str | None = None
    source_path: str | None = None


class UserRequest(BaseModel):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password: str | None = None
    role: str | None = None
    project_ids: list[str] | None = None
    include_api_key: bool | None = None


class IfcExportRequest(BaseModel):
    file_id: str


class WorkerLogRequest(BaseModel):
    worker_name: str | None = None
    task_name: str | None = None
    task_id: str | None = None
    target_id: str | None = None
    level: str | None = None
    event: str | None = None
    message: str
    details: str | None = None
