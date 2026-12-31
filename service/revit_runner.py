# -*- coding: utf-8 -*-
import os
import queue
import signal
import subprocess
import asyncio
import threading
import io
import locale

from service.base import NameSpaceConfig, ProcessStatus
from service.revit_job import (
    FAMILY_PARAMETERS_DONE_MARKER,
    FAMILY_PARAMETERS_PROJECT_ROOT_ENV,
    REVIT_2022_DIR,
    revit_2022_executable,
    revit_2022_launch_args,
)
from worker.log_format import format_revit_line


class RevitRunner(NameSpaceConfig):
    """Class for running Revit.exe application

    Args:
        runner_config (dict): configuration for runner
        revit_config (dict): family_parameters job written for the add-in
    """

    def __init__(self, runner_config: dict, revit_config: dict):

        self.setup_config_from_dict(runner_config)
        self.revit_config = revit_config
        self.command = " ".join(revit_2022_launch_args())
        self.process = None
        self.proc_status = ProcessStatus.ONGOING
        self.return_code = None
        self.log("initiated")

    def log(self, msg):
        NameSpaceConfig.log(self, msg)
        text = format_revit_line(str(msg))
        if not text:
            return
        try:
            from worker.activity_log import log_activity

            file_id = None
            if isinstance(getattr(self, 'revit_config', None), dict):
                params = self.revit_config.get('params') or {}
                file_id = params.get('file_id') or self.revit_config.get('FileID')
            log_activity(
                text,
                event='revit_output',
                target_id=file_id,
                task_name='process_family',
            )
        except Exception:
            pass

    async def run_process(self) -> dict:
        families = []
        if isinstance(self.revit_config, dict):
            families = (self.revit_config.get('params') or {}).get('families') or []
        first_path = None
        if families:
            first_path = families[0].get('family_path')
        if not first_path:
            first_path = (self.revit_config.get('params') or {}).get('family_path')
        if first_path:
            _, file_name = os.path.split(first_path)
            self.log(f'running export with "{file_name}"')
            if not os.path.isfile(first_path) and len(families) <= 1:
                return {
                    "revit_result": None,
                    "process_result": "file not found",
                    "revit_app": "family_parameters",
                }

        project_root = self.config.project_root
        request_file = self.config.request_path
        self.log(f"set family_parameters job {request_file}")

        args = revit_2022_launch_args()
        if args[0] != revit_2022_executable():
            raise RuntimeError("family jobs must launch Revit 2022")
        self.command = subprocess.list2cmdline(args)
        env = os.environ.copy()
        env[FAMILY_PARAMETERS_PROJECT_ROOT_ENV] = project_root
        startupinfo = None
        if os.name == 'nt':
            # Hidden/new-session spawn cannot talk to Autodesk CLM
            # («Диспетчер лицензий не работает...»). Launch on the desktop.
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 1
        self.process = subprocess.Popen(
            args,
            cwd=REVIT_2022_DIR,
            stdout=subprocess.PIPE,
            startupinfo=startupinfo,
            env=env,
        )
        self.log(f"starting cmd={self.command!r}, pid={self.process.pid}")

        await self.wait_for_process()

        return {
            "revit_result": self.log_message,
            "process_result": self.proc_status.value,
            "revit_app": "family_parameters",
        }

    async def wait_for_process(self) -> str:
        result_file = getattr(self.config, 'result_path', None)

        async def coro_read_stdout() -> str:
            self.log(f"waiting for app: [pid={self.process.pid}]")

            preferred_encoding = locale.getpreferredencoding(False)
            lines: queue.Queue = queue.Queue()

            def _pump_stdout():
                stdout = self.process.stdout
                if stdout is None:
                    lines.put(None)
                    return
                try:
                    for raw in io.TextIOWrapper(stdout, encoding=preferred_encoding):
                        lines.put(raw)
                finally:
                    lines.put(None)

            threading.Thread(target=_pump_stdout, name='revit-stdout', daemon=True).start()
            stdout_closed = False

            while True:
                if result_file and os.path.isfile(result_file):
                    self.proc_status = ProcessStatus.FINISHED
                    self.log_message = f"result file written: {result_file}"
                    break

                try:
                    line = lines.get(timeout=0.5)
                except queue.Empty:
                    line = ''

                if line is None:
                    stdout_closed = True
                    line = ''
                elif line:
                    output = line.strip()
                    self.log(f"[pid={self.process.pid}]: {output}")
                    if (
                        FAMILY_PARAMETERS_DONE_MARKER in output
                        or '[app_stopped]' in output
                        or '[app_stoped]' in output
                    ):
                        self.log_message = output
                        self.proc_status = ProcessStatus.FINISHED
                        break
                    if '[unexpected_dialogue]' in output:
                        self.log_message = output
                        self.proc_status = ProcessStatus.FAILED
                        break

                self.return_code = self.process.poll()
                if self.return_code is not None and stdout_closed:
                    break

            if self.proc_status == ProcessStatus.ONGOING:
                self.return_code = self.process.poll()
                if result_file and os.path.isfile(result_file):
                    self.proc_status = ProcessStatus.FINISHED
                    self.log_message = f"result file written: {result_file}"
                elif self.return_code is not None:
                    self.proc_status = ProcessStatus.FAILED
                    self.log_message = (
                        f"process was shut down, returncode {hex(self.return_code)}"
                    )

            self.log("waiting 10 sec to finish")
            await asyncio.sleep(10)
            self.return_code = self.process.poll()
            self.log(
                f"msg: {self.log_message}, result: {self.proc_status}, code{self.return_code}"
            )
            return self.log_message

        try:
            await asyncio.wait_for(coro_read_stdout(), timeout=self.config.timeout)

            if self.process.poll() is None:
                self.log(f"[pid={self.process.pid}] terminating ...")
                os.kill(self.process.pid, signal.SIGTERM)
                self.log(f"[pid={self.process.pid}] terminated: {self.log_message}")

        except asyncio.TimeoutError:
            self.log_message = f"exterminated due to timeout"

            if self.return_code is None and self.process is not None:
                os.kill(self.process.pid, signal.SIGTERM)

            self.proc_status = ProcessStatus.FAILED
            self.log(f"process pid={self.process.pid} was terminated due to timeout")

        await asyncio.sleep(5)
        return self.log_message
