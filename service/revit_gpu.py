GPU_CONTEXT_LOST_MARKER = 'Lost UI shared context.'
GPU_PROCESS_FACTORY_MARKER = 'gpu_process_transport_factory'

# Chromium prints this even with --disable-gpu. Do not treat it as a
# job failure once GPU is already off; killing Revit mid-start breaks CLM.
ACTION_CONTINUE = 'continue'
ACTION_LOG_ONLY = 'log_only'
ACTION_RELAUNCH = 'relaunch'


def is_gpu_context_lost(line: str | None) -> bool:
    text = line or ''
    return GPU_CONTEXT_LOST_MARKER in text and GPU_PROCESS_FACTORY_MARKER in text


def scan_worker_output(lines) -> bool:
    """True if worker/Revit stdout contained the Chromium GPU context-lost line."""
    return any(is_gpu_context_lost(line) for line in (lines or []))


def gpu_error_action(line: str | None, gpu_already_disabled: bool) -> str:
    if not is_gpu_context_lost(line):
        return ACTION_CONTINUE
    if gpu_already_disabled:
        return ACTION_LOG_ONLY
    return ACTION_RELAUNCH


def revit_gpu_disabled_env(base: dict | None = None) -> dict:
    env = dict(base or os_environ())
    env['REVIT_DISABLE_GPU'] = '1'
    flags = (
        '--disable-gpu --disable-gpu-compositing --disable-gpu-sandbox '
        '--in-process-gpu --disable-software-rasterizer'
    )
    env['CHROMIUM_FLAGS'] = flags
    env['CHROME_FLAGS'] = flags
    env['QTWEBENGINE_CHROMIUM_FLAGS'] = flags
    env['CEF_COMMAND_LINE'] = flags
    env['LIBGL_ALWAYS_SOFTWARE'] = '1'
    return env


def revit_gpu_disabled_args() -> list[str]:
    return [
        '--disable-gpu',
        '--disable-gpu-compositing',
        '--disable-gpu-sandbox',
        '--in-process-gpu',
        '--disable-software-rasterizer',
    ]


def os_environ() -> dict:
    import os

    return os.environ.copy()
