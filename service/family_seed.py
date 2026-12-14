import os
from collections import defaultdict

from service.file_utils import FileUtils

_DELETED = 'deleted'
_MISSING = 'missing'
_PENDING = 'pending'
_SYNCHRONIZED = 'synchronized'
_FAILED = 'failed'
_UPDATED = 'updated'
_IN_PROGRESS = 'in_progress'
_MARK_UPDATED = {_SYNCHRONIZED, _FAILED, _UPDATED}


def normalize_storage_path(path: str) -> str:
    return (path or '').replace('\\', '/').strip()


def iter_rfa_files(root_dir: str) -> list[dict]:
    """Scan storage for catalog families: title, relative path, size. Skips Revit backups."""
    found = []
    if not os.path.isdir(root_dir):
        return found

    for root, _dirs, files in os.walk(root_dir):
        relative_dir = os.path.relpath(root, root_dir)
        for file_name in files:
            lower = file_name.lower()
            if not lower.endswith('.rfa'):
                continue
            if FileUtils.is_revit_backup(file_name):
                continue

            full_path = os.path.join(root, file_name)
            relative_path = file_name if relative_dir in ('.', '') else os.path.join(relative_dir, file_name)
            found.append({
                'title': file_name[:-4],
                'path': normalize_storage_path(relative_path),
                'size': os.stat(full_path).st_size,
            })
    return found


def plan_family_catalog_sync(scanned: list[dict], existing: list[dict]) -> dict:
    """Diff storage .rfa files against catalog rows (new / updated / missing / restored)."""
    by_path = {}
    for row in existing:
        path = normalize_storage_path(row['path'])
        by_path[path] = {
            'path': path,
            'title': row.get('title') or '',
            'size': int(row.get('size') or 0),
            'status': row.get('status') or _PENDING,
        }

    scanned_by_path = {}
    for item in scanned:
        path = normalize_storage_path(item['path'])
        scanned_by_path[path] = {
            'path': path,
            'title': item.get('title') or '',
            'size': int(item.get('size') or 0),
        }

    creates: list[dict] = []
    updates: list[dict] = []
    restores: list[dict] = []
    unmatched: list[dict] = []
    skipped = 0

    for path, item in scanned_by_path.items():
        current = by_path.get(path)
        if current is None:
            unmatched.append(item)
            continue
        if current['status'] == _DELETED:
            skipped += 1
            continue
        if current['status'] == _MISSING:
            restores.append({
                'path': path,
                'title': item['title'],
                'size': item['size'],
                'status': _PENDING,
            })
            continue

        mark_updated = (
            current['size'] != item['size']
            and current['status'] in _MARK_UPDATED
        )
        changed = (
            current['title'] != item['title']
            or current['size'] != item['size']
            or mark_updated
        )
        if not changed:
            skipped += 1
            continue
        next_status = _UPDATED if mark_updated else current['status']
        if current['status'] == _IN_PROGRESS:
            next_status = _IN_PROGRESS
        updates.append({
            'path': path,
            'title': item['title'],
            'size': item['size'],
            'status': next_status,
            'size_changed': current['size'] != item['size'],
        })

    seen = set(scanned_by_path)
    missing_rows = [
        row for path, row in by_path.items()
        if path not in seen and row['status'] not in {_DELETED, _MISSING}
    ]

    missing_by_title = defaultdict(list)
    for row in missing_rows:
        missing_by_title[row['title']].append(row)

    claimed_missing = set()
    for item in unmatched:
        candidates = [
            row for row in missing_by_title.get(item['title'], [])
            if row['path'] not in claimed_missing
        ]
        if len(candidates) == 1:
            old = candidates[0]
            claimed_missing.add(old['path'])
            if item['size'] != old['size'] and old['status'] in _MARK_UPDATED:
                next_status = _UPDATED
            else:
                next_status = old['status']
            restores.append({
                'path': old['path'],
                'new_path': item['path'],
                'title': item['title'],
                'size': item['size'],
                'status': next_status,
            })
        else:
            creates.append({
                'title': item['title'],
                'path': item['path'],
                'size': item['size'],
                'status': _PENDING,
            })

    missing = [
        {'path': row['path']}
        for row in missing_rows
        if row['path'] not in claimed_missing
    ]

    return {
        'creates': creates,
        'updates': updates,
        'restores': restores,
        'missing': missing,
        'skipped': skipped,
    }
