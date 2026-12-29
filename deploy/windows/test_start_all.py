"""Root BAT behavior tests. Stops are mocked; full startup/check never runs."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BAT = ROOT / 'start_all.bat'
PS = (
    Path(os.environ.get('SystemRoot', 'C:/Windows'))
    / 'System32/WindowsPowerShell/v1.0/powershell.exe'
)
WIN = os.name == 'nt' and PS.is_file()
PORTS = (5173, 8010, 8000, 8001, 18101, 18102, 18107, 18106)


def source():
    return BAT.read_text(encoding='utf-8-sig')


def block(n):
    """Extract the current embedded primitive instead of copying its behavior."""
    h = re.findall(
        '(?ms)^#<' + re.escape(n) + '>\\r?\\n(.*?)^#</' + re.escape(n) + '>',
        source(),
    )
    if len(h) != 1:
        raise AssertionError('missing/duplicate BAT block ' + n)
    return h[0]


def label(n):
    h = re.search(
        '(?ms)^:' + re.escape(n) + '\\r?\\n(.*?)(?=^:[A-Za-z_]|^#<|\\Z)',
        source(),
    )
    if not h:
        raise AssertionError('missing label ' + n)
    return ':' + n + '\n' + h[1]


# Every process/listener operation in stop tests resolves to these fake objects.
MOCK = r'''
function Assert-True($v, [string]$m) {
    if (-not $v) { throw $m }
}
$script:ls = @()
$script:ps = @{}
$script:events = New-Object 'System.Collections.Generic.List[string]'
$script:hook = $null
$script:exit = $true
$script:stopHook = $null

function Add-L([int]$p, [int]$id) {
    $script:ls += ,[pscustomobject]@{ LocalPort = $p; OwningProcess = $id }
}
function Add-P([int]$id, [long]$ticks) {
    $x = [pscustomobject]@{
        Id = $id
        StartTime = (New-Object DateTime($ticks, [DateTimeKind]::Utc))
        Handle = [IntPtr]123
        HasExited = $false
    }
    $x | Add-Member ScriptMethod Dispose { $script:events.Add("dispose:$($this.Id)") }
    $x | Add-Member ScriptMethod WaitForExit { param($ms) return $script:exit }
    $script:ps[$id] = $x
}
function Get-NetTCPConnection {
    param($State, $ErrorAction)
    if ($null -ne $script:hook) { & $script:hook }
    return $script:ls
}
function Get-Process {
    param([int]$Id, $ErrorAction)
    $script:events.Add("open:$Id")
    if ($script:ps.ContainsKey($Id)) { return $script:ps[$Id] }
    if ($ErrorAction -ne 'SilentlyContinue') { throw 'process unavailable' }
    return $null
}
function Stop-Process {
    param($InputObject, [switch]$Force, $ErrorAction)
    $script:events.Add("stop:$($InputObject.Id)")
    $InputObject.HasExited = $true
    $script:ls = @($script:ls | Where-Object { $_.OwningProcess -ne $InputObject.Id })
    if ($script:stopHook) { & $script:stopHook }
}
function Write-R($rows) {
    $x = @{ captured = @($rows); services = @(); status = 'captured'; productionAccepted = $false }
    [IO.File]::WriteAllText(
        (Join-Path $env:START_STATE 'last-service-restart.json'),
        ($x | ConvertTo-Json -Depth 12))
}
function Read-R {
    return [IO.File]::ReadAllText(
        (Join-Path $env:START_STATE 'last-service-restart.json')) | ConvertFrom-Json
}
function Fail([scriptblock]$a, [string]$p) {
    try { & $a | Out-Null }
    catch {
        Assert-True ($_.Exception.Message -match $p) $_.Exception.Message
        return
    }
    throw 'expected failure'
}
'''
ENGINE_MOCK = r'''
Add-L 2000 26184
Add-P 26184 700000000000000000
$env:START_ENGINE_SWITCH = '1'
$script:reservation = 'version-switch/8b7310d0-e0d1-45be-9c96-0fa97c26b652'
$script:plan = @{
    requiresSwitch = $true
    reservationOwner = $script:reservation
    engine = @{
        pid = 26184
        created = [string]$script:ps[26184].StartTime.ToUniversalTime().ToFileTimeUtc()
    }
}
$script:drain = @{
    status = 'idle'
    cleanupClaimed = $false
    reservation = @{ status = 'reserved'; ownerId = $script:reservation }
    productionAccepted = $false
}
function Write-EnginePlan {
    [IO.File]::WriteAllText(
        (Join-Path $env:START_STATE 'carla-switch-plan.json'),
        ($script:plan | ConvertTo-Json -Depth 12))
    [IO.File]::WriteAllText(
        (Join-Path $env:START_STATE 'last-gateway-drain.json'),
        ($script:drain | ConvertTo-Json -Depth 12))
}
'''


@unittest.skipUnless(WIN, 'Windows cmd/PowerShell required')
class BatchBatTests(unittest.TestCase):
    def ps(self, body, env=None, code=0):
        """Run one extracted primitive with isolated temporary state and mocks."""
        with tempfile.TemporaryDirectory(prefix='aw-bat-') as d:
            w = Path(d)
            s = w / 'state'
            s.mkdir()
            f = w / 'h.ps1'
            f.write_text(
                "$ErrorActionPreference='Stop'\ntry{\n" + body
                + "\n}catch{Write-Output ('SAFE_ERROR:'+ $_.Exception.Message);exit 1}\n",
                encoding='utf-8-sig',
            )
            e = {
                **os.environ,
                'START_STATE': str(s),
                'START_ROOT': str(ROOT),
                'START_ENTRY': str(BAT),
                'START_LOCK_PID': '999999',
                'STOP_PORT': '18101',
                **(env or {}),
            }
            r = subprocess.run(
                [str(PS), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(f)],
                capture_output=True,
                text=True,
                encoding='utf8',
                errors='replace',
                timeout=20,
                env=e,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            self.assertEqual(r.returncode, code, r.stdout + r.stderr)
            return r

    def parser(self, args):
        """Stop before interpreter discovery so parser tests cannot restart services."""
        pre = source().split('set "START_PYTHON=', 1)[0]
        with tempfile.TemporaryDirectory(prefix='aw-parser-') as d:
            f = Path(d) / 'entry.bat'
            f.write_text(
                pre + '\nexit /b 97\n' + label('bad_arguments') + label('help'),
                encoding='utf8',
            )
            r = subprocess.run(
                ['cmd.exe', '/d', '/c', 'call', str(f), *args],
                cwd=d,
                capture_output=True,
                text=True,
                encoding='utf8',
                errors='replace',
                timeout=10,
                env={**os.environ, 'CARLA_VERSION': '', 'CARLA_RENDER_PROFILE': ''},
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            self.assertEqual(list(Path(d).iterdir()), [f])
            return r

    def test_help_other_cwd_and_invalid_combinations_do_not_reach_service_ops(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run(
                ['cmd.exe', '/d', '/c', 'call', str(BAT), '--help'],
                cwd=d,
                capture_output=True,
                text=True,
                encoding='utf8',
                errors='replace',
                timeout=10,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('--no-browser', r.stdout)
            self.assertIn('Open / with ego restoration.', r.stdout)
            self.assertNotIn('/sim-workstation', r.stdout)
            self.assertEqual(list(Path(d).iterdir()), [])
        for a in (
            ('--unknown',),
            ('--carla-version',),
            ('--carla-version', '9.9'),
            ('--render', 'bad'),
            ('--check', '--restore-ego'),
            ('carla-only', '--spectator'),
            ('--spectator', '--restore-ego'),
        ):
            with self.subTest(a=a):
                r = self.parser(a)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn('Invalid startup arguments', r.stdout)

    def test_workstation_and_exam_browser_destinations_use_current_routes(self):
        fragment = 'set "START_URL=' + source().split('set "START_URL=', 1)[1].split('echo Ready:', 1)[0]
        with tempfile.TemporaryDirectory(prefix='aw-url-') as directory:
            entry = Path(directory) / 'browser-url.bat'
            for mode, expected in (('1', '/ai-exam'), ('0', '/')):
                entry.write_text('@echo off\nset "START_EXAM=' + mode + '"\n' + fragment
                                 + '\necho selected=%START_URL%\n', encoding='utf8')
                result = subprocess.run(['cmd.exe', '/d', '/c', 'call', str(entry)], cwd=directory,
                                        capture_output=True, text=True, timeout=10,
                                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout.strip(), 'selected=http://127.0.0.1:5173' + expected)

    def test_embedded_blocks_parse_and_order_is_explicit(self):
        t = source()
        names = re.findall('(?m)^#<([^/>]+)>\\r?$', t)
        self.assertEqual(len(names), len(set(names)))
        self.assertNotIn('start_all.py', t)
        self.assertNotIn('restart_services.ps1', t)
        self.assertEqual(
            [t.index('call :stop_port ' + str(p)) for p in PORTS],
            sorted(t.index('call :stop_port ' + str(p)) for p in PORTS),
        )
        self.assertLess(t.index('call :stop_port 8000'), t.index('call :drain_gateway'))
        self.assertLess(t.index('call :drain_gateway'), t.index('call :stop_port 8001'))
        self.assertNotIn('taskkill', t.lower())
        for n in names:
            self.ps(
                "$t=$null;$e=$null;[Management.Automation.Language.Parser]::ParseInput('"
                + block(n).replace("'", "''")
                + "',[ref]$t,[ref]$e)|Out-Null;if($e.Count){throw 'parse'}"
            )

    def test_valid_check_and_carla_only_parser_flags_reach_safe_boundary(self):
        for args in (
            ('--check',),
            ('carla-only', '--check'),
            ('carla-only', '--carla-version', '0.9.16'),
            ('--no-browser', '--carla-version', '1'),
        ):
            with self.subTest(args=args):
                self.assertEqual(self.parser(args).returncode, 97)

    def test_switch_version_parser_requires_selected_version_and_rejects_readonly_modes(self):
        for args in (
            ('--switch-version',),
            ('--switch-version', '--check', '--carla-version', '1.0'),
            ('carla-only', '--switch-version', '--carla-version', '0.9.16'),
        ):
            with self.subTest(args=args):
                result = self.parser(args)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn('Invalid startup arguments', result.stdout)
        for version in ('1.0', '0.9.16', '2'):
            with self.subTest(version=version):
                self.assertEqual(
                    self.parser(('--switch-version', '--carla-version', version, '--no-browser')).returncode,
                    97,
                )

    def test_stop_engine_rejects_missing_or_unconfirmed_reservation_identity_and_ownership_changes(self):
        cases = (
            ("$script:plan.Remove('reservationOwner')", 'reservation'),
            ("$script:drain.Remove('reservation')", 'reservation'),
            ("$script:drain.status='forced-unconfirmed'", 'reservation'),
            ("$script:drain.reservation.ownerId='version-switch/other'", 'reservation'),
            (
                '$script:ps[26184].StartTime=$script:ps[26184].StartTime.AddTicks(1)',
                'PID identity changed',
            ),
            ('Add-L 8001 999', 'ownership changed'),
            ('Add-L 6379 26184', 'ownership changed'),
        )
        for setup, pattern in cases:
            with self.subTest(setup=setup):
                self.ps(
                    MOCK + ENGINE_MOCK + setup + ';Write-EnginePlan;Fail {&{\n'
                    + block('stop-engine') + "\n}} '" + pattern
                    + "';Assert-True (-not @($script:events|?{$_-like 'stop:*'}).Count) "
                    "'Engine stopped despite failed gate'"
                )

    def test_stop_engine_valid_filetime_identity_exits_and_never_stops_rebound_successor(self):
        self.ps(
            MOCK + ENGINE_MOCK + 'Write-EnginePlan;&{\n' + block('stop-engine')
            + "\n};Assert-True (@($script:events|?{$_-eq 'stop:26184'}).Count-eq 1 "
            "-and $script:events.Contains('dispose:26184')) 'Verified engine stop not confirmed'"
        )
        self.ps(
            MOCK + ENGINE_MOCK
            + 'Write-EnginePlan;$script:stopHook={Add-L 2000 999};Fail {&{\n'
            + block('stop-engine')
            + "\n}} 'rebound';Assert-True (-not $script:events.Contains('stop:999')) "
            "'Engine successor stopped'"
        )

    def test_snapshot_captures_all_ports_without_stopping_and_rejects_protected_owner(self):
        self.ps(
            MOCK + 'Add-L 5173 101;Add-P 101 700000000000000000;'
            'Add-L 18106 108;Add-P 108 700000000000000008;&{\n' + block('snapshot')
            + "\n};$r=Read-R;Assert-True ($r.captured.Count-eq 2 -and $r.status-eq 'captured' "
            "-and -not $r.productionAccepted) 'snapshot';"
            "Assert-True (-not @($script:events|?{$_-like 'stop:*'}).Count) 'snapshot stopped process'"
        )
        self.ps(
            MOCK + 'Add-L 18101 101;Add-P 101 700000000000000000;Add-L 2000 101;Fail {&{\n'
            + block('snapshot')
            + "\n}} 'protected';Assert-True (-not (Test-Path "
            "(Join-Path $env:START_STATE 'last-service-restart.json'))) 'failed snapshot was published'"
        )

    def test_stop_port_last_moment_race_unauthorized_and_inspection_failure(self):
        self.ps(
            MOCK + 'Add-L 18101 101;Add-P 101 700000000000000000;'
            "Write-R @(@{port=18101;pid=101;created='700000000000000000'});"
            '$script:reads=0;$script:hook={$script:reads++;'
            'if($script:reads-eq 2){Add-L 18101 999}};Fail {&{\n' + block('stop-port')
            + "\n}} 'before termination';"
            "Assert-True (-not @($script:events|?{$_-like 'stop:*'}).Count) 'race successor stopped'"
        )
        for setup, pattern in (
            ("$env:STOP_PORT='2000'", 'Unauthorized'),
            ("$script:hook={throw 'injected inspection failure'}", 'inspection failure'),
        ):
            with self.subTest(pattern=pattern):
                r = self.ps(
                    MOCK + 'Write-R @();' + setup + ';&{\n' + block('stop-port') + '\n}',
                    code=1,
                )
                self.assertIn(pattern, r.stdout)

    def test_stop_port_stops_only_captured_identity_and_records_release(self):
        self.ps(
            MOCK + 'Add-L 18101 101;Add-P 101 700000000000000000;'
            "Write-R @(@{port=18101;pid=101;created='700000000000000000'});&{\n"
            + block('stop-port')
            + '\n};$r=Read-R;Assert-True ($r.services[0].released '
            "-and $r.services[0].stopped[0]-eq 101 -and $script:events.Contains('dispose:101')) 'receipt'"
        )

    def test_stop_port_refuses_pid_drift_new_listener_protected_listener_and_race(self):
        cases = (
            ('$script:ps[101].StartTime=$script:ps[101].StartTime.AddTicks(1)', 'creation changed'),
            ('Add-L 18101 999', 'new listener'),
            ('Add-L 2000 101', 'protected'),
            ('Add-L 6379 101', 'protected'),
            ('$script:hook={Add-L 18101 999}', 'new listener'),
        )
        for setup, pat in cases:
            with self.subTest(pat=pat):
                self.ps(
                    MOCK + 'Add-L 18101 101;Add-P 101 700000000000000000;'
                    "Write-R @(@{port=18101;pid=101;created='700000000000000000'});"
                    + setup + ';Fail {&{\n' + block('stop-port') + "\n}} '" + pat
                    + "';Assert-True (-not @($script:events|?{$_-like 'stop:*'}).Count) 'unsafe stop'"
                )

    def test_empty_port_natural_exit_rebound_and_timeout(self):
        self.ps(
            MOCK + 'Write-R @();&{\n' + block('stop-port')
            + "\n};Assert-True ((Read-R).services[0].released) 'empty'"
        )
        self.ps(
            MOCK + "Write-R @(@{port=18101;pid=101;created='700000000000000000'});&{\n"
            + block('stop-port')
            + "\n};Assert-True ((Read-R).services[0].exited[0]-eq 101) 'natural exit'"
        )
        self.ps(
            MOCK + 'Add-L 18101 101;Add-P 101 700000000000000000;'
            "Write-R @(@{port=18101;pid=101;created='700000000000000000'});"
            '$script:stopHook={Add-L 18101 999};Fail {&{\n' + block('stop-port')
            + "\n}} 'rebound';Assert-True (-not $script:events.Contains('stop:999')) 'successor stopped'"
        )
        r = self.ps(
            MOCK + 'Add-L 18101 101;Add-P 101 700000000000000000;'
            "Write-R @(@{port=18101;pid=101;created='700000000000000000'});"
            '$script:exit=$false;&{\n' + block('stop-port') + '\n}',
            code=1,
        )
        self.assertIn('exit not confirmed', r.stdout)

    def test_launch_long_key_empty_policy_child_only(self):
        with tempfile.TemporaryDirectory(prefix='aw-child-') as d:
            w = Path(d)
            state = w / 'state'
            (state / 'logs').mkdir(parents=True)
            out = w / 'out.json'
            child = w / 'child.py'
            # The only real child is a temporary script that reports hashes and
            # environment presence. It does not import or start application code.
            child.write_text(
                "import os,json,sys,hashlib\n"
                "k=os.environ.get('AW_HIL_CARLA_EXECUTION_KEY','');"
                "json.dump({'length':len(k),'sha':hashlib.sha256(k.encode()).hexdigest(),"
                "'policy':os.environ.get('AW_HIL_RUN_IDENTITIES'),"
                "'memoryPath':os.environ.get('AW_HIL_MEMORY_DSN_FILE'),"
                "'leaks':[x for x in ('AW_HIL_UNRELATED_SECRET','AW_CLOUD_TEST_KEY',"
                "'AW_HIL_MEMORY_DSN',"
                "'START_STATE','SERVICE_NAME','PYTHONPATH','PYTHONHOME') if x in os.environ]},"
                "open(sys.argv[1],'w'))",
                encoding='utf8',
            )
            key = 'a' * 4096
            kp = w / 'key'
            kp.write_text(key + '\r\n', encoding='ascii')
            desc = w / 'd.json'
            memory_path = str(w / 'private config' / 'agent-memory.dsn')
            desc.write_text(
                json.dumps({
                    'environment': {'AW_HIL_RUN_IDENTITIES': '', 'AW_HIL_MEMORY_DSN_FILE': memory_path},
                    'secretEnvironmentFiles': {'AW_HIL_CARLA_EXECUTION_KEY': str(kp)},
                }),
                encoding='utf8',
            )
            r = self.ps(
                block('launch')
                + ";if(Test-Path Env:AW_HIL_CARLA_EXECUTION_KEY){throw 'parent leak'}",
                {
                    'SERVICE_NAME': 'safe-child',
                    'SERVICE_EXE': sys.executable,
                    'SERVICE_ARGS': '-u "' + str(child) + '" "' + str(out) + '"',
                    'SERVICE_CWD': str(w),
                    'SERVICE_DESCRIPTOR': str(desc),
                    'AW_HIL_UNRELATED_SECRET': 'private',
                    'AW_HIL_MEMORY_DSN': 'must-not-export',
                    'AW_HIL_MEMORY_DSN_FILE': 'inherited-path-must-be-replaced',
                    'AW_CLOUD_TEST_KEY': 'private',
                    'START_STATE': str(state),
                },
                0,
            )
            deadline = time.monotonic() + 10
            while not out.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(out.exists())
            v = json.loads(out.read_text())
            self.assertEqual(v['length'], 4096)
            self.assertEqual(v['sha'], hashlib.sha256(key.encode()).hexdigest())
            self.assertEqual(v['policy'], '')
            self.assertEqual(v['memoryPath'], memory_path)
            self.assertFalse(Path(memory_path).exists())
            self.assertEqual(v['leaks'], [])
            self.assertNotIn(key, r.stdout + r.stderr)
            self.assertEqual((state / 'logs/safe-child.log').read_bytes(), b'')


if __name__ == '__main__':
    unittest.main()
