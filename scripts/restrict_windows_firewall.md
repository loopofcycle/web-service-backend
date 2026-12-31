# Windows firewall lockdown

This script is **not** applied by CI or by merging the pull request. Run it later on the Windows host, from an elevated PowerShell, after you have a local or LAN/NetBird console.

Docker Desktop currently allows inbound traffic to `com.docker.backend.exe` on every port. The script narrows those inbound allow rules to TCP 80 and 443, adds public allow rules for 80 and 443, disables public allow rules for 5000, 5432, and 6379, keeps those three ports reachable on loopback, and limits RDP (3389) to the local subnet plus the NetBird adapter (`wt0`).

Review the plan first:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\restrict_windows_firewall.ps1
```

Apply later:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\restrict_windows_firewall.ps1 -Apply
```

If NetBird is disconnected, `-Apply` stops unless you also pass `-AllowMissingNetbird`. Docker Desktop can recreate its allow-all inbound rule on start; re-run the script after that happens.

Compose already binds 5000, 5432, and 6379 to `127.0.0.1`. Recreate those containers separately; this script only changes firewall rules.
