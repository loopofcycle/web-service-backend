@echo off
title worker-control (keep this window open)
cd /d "%~dp0.."
powershell.exe -NoExit -ExecutionPolicy Bypass -File "%~dp0watch_worker_control.ps1"
