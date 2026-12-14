$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot\..
$python = "C:\Users\loopo\AppData\Local\Python\pythoncore-3.14-64\python.exe"
& $python -m celery --app=worker.celery_tasks.celery_app worker --loglevel=INFO --pool=solo --concurrency=1 -E -n worker_2@host
