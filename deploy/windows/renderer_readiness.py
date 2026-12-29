"""Read-only admission for reusing a recognized CARLA process with rendering enabled."""
import json
import os
from pathlib import Path
import subprocess

try:
    from . import launcher_runtime as runtime
except ImportError:
    import launcher_runtime as runtime


def _installation_identity(pid, package, family):
    try:
        from .carla_version_switch import _engine_identity
    except ImportError:
        from carla_version_switch import _engine_identity
    observed_family, identity = _engine_identity(pid, {family: package})
    if observed_family != family: raise RuntimeError('CARLA installation family changed')
    return runtime.ProcessIdentity(identity.pid, identity.created)


def _process_metadata(pid):
    if type(pid) is not int or pid <= 0: raise RuntimeError('Invalid CARLA listener PID')
    script = ("$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"
              "$p=Get-CimInstance Win32_Process -Filter 'ProcessId=" + str(pid) + "';"
              "if(!$p){throw 'CARLA process unavailable'};"
              "$p|Select-Object ProcessId,ExecutablePath,CommandLine,"
              "@{n='born';e={$_.CreationDate.ToFileTimeUtc()}}|ConvertTo-Json -Compress")
    powershell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    result = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', script],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=12, check=True,
        creationflags=subprocess.CREATE_NO_WINDOW)
    if len(result.stdout) > 65536: raise RuntimeError('CARLA process metadata exceeds its limit')
    return json.loads(result.stdout.decode('utf-8'))


def _arguments(row, identity, package, family):
    if (type(row) is not dict or type(row.get('ProcessId')) is not int or row['ProcessId'] != identity.pid
            or type(row.get('born')) is not int or row['born'] != identity.created
            or type(row.get('ExecutablePath')) is not str or not row['ExecutablePath']
            or type(row.get('CommandLine')) is not str or not 0 < len(row['CommandLine']) <= 32768):
        raise RuntimeError('CARLA renderer process metadata is missing or changed; no process was stopped')
    name = 'CarlaUnreal' if family == '1.0' else 'CarlaUE4'
    image = Path(row['ExecutablePath']).resolve()
    allowed = {package / (name + '.exe'), package / name / 'Binaries/Win64' / (name + '-Win64-Shipping.exe')}
    args = runtime._windows_argv(row['CommandLine'])
    if image not in allowed or not args or Path(args[0]).resolve() != image:
        raise RuntimeError('CARLA renderer executable does not match the selected installation; no process was stopped')
    return args[1:]


def verify_renderer(selected_root, family):
    """Admit process reuse, never claim GPU output or infer it from RPC/settings."""
    package = Path(selected_root).resolve()
    if family not in ('1.0', '0.9'): raise RuntimeError('Unknown selected CARLA installation family')
    before = runtime.port_owners(2000)
    result = {'contractVersion': 'aw-hil.windows-carla-renderer/1', 'rendererVerified': False,
              'productionAccepted': False}
    if not before:
        if runtime.port_owners(2000): raise RuntimeError('CARLA listener changed during renderer inspection')
        return {**result, 'status': 'no-engine-listener'}
    if len(before) != 1: raise RuntimeError('CARLA listener ownership is ambiguous; no process was stopped')
    pid = next(iter(before))
    try:
        identity = _installation_identity(pid, package, family)
        args = _arguments(_process_metadata(pid), identity, package, family)
        confirmed = _installation_identity(pid, package, family)
        if identity != confirmed or runtime.port_owners(2000) != before:
            raise RuntimeError('CARLA process or listener changed during renderer inspection')
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise RuntimeError('CARLA renderer metadata could not be verified; no process was stopped') from error
    if any(arg.casefold() == '-nullrhi' for arg in args):
        raise RuntimeError('Existing CARLA uses -NullRHI: camera rendering is disabled. '
                           'Restore the intended rendering launch explicitly; no process was stopped')
    return {**result, 'status': 'renderer-reuse-admitted', 'pid': identity.pid,
            'created': str(identity.created), 'installationMatched': True}
