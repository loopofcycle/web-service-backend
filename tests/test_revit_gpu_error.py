from service.revit_gpu import (
    GPU_CONTEXT_LOST_MARKER,
    is_gpu_context_lost,
    scan_worker_output,
)

SAMPLE = '[0912/133515.365:ERROR:gpu_process_transport_factory.cc(1029)] Lost UI shared context.'


WORKER_OUTPUT_WITH_GPU_ERROR = [
    'starting cmd=Revit.exe, pid=100',
    'waiting for app: [pid=100]',
    'DevTools listening on ws://127.0.0.1:8088/devtools/browser/abc',
    SAMPLE,
    '[opening]',
]

WORKER_OUTPUT_HEALTHY = [
    'starting cmd=Revit.exe, pid=101',
    'waiting for app: [pid=101]',
    'backend login succeeded as igor',
    '[app_finished];',
]


def test_detects_gpu_context_lost_from_worker_output():
    assert is_gpu_context_lost(SAMPLE)
    assert is_gpu_context_lost(f'INFO {SAMPLE}')
    assert GPU_CONTEXT_LOST_MARKER in SAMPLE


def test_monitor_flags_gpu_error_in_worker_stream():
    assert scan_worker_output(WORKER_OUTPUT_WITH_GPU_ERROR)
    assert not scan_worker_output(WORKER_OUTPUT_HEALTHY)
    assert not scan_worker_output([])


def test_ignores_unrelated_revit_lines():
    assert not is_gpu_context_lost('')
    assert not is_gpu_context_lost(None)
    assert not is_gpu_context_lost('backend login succeeded as igor')
    assert not is_gpu_context_lost('[app_finished];')
    assert not is_gpu_context_lost('Lost UI shared context.')
