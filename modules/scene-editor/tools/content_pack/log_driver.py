"""Trusted subprocess leaf: persistent bounded logs, inherited owner process tree."""
import argparse
import json
from pathlib import Path
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', type=Path, required=True)
    args = parser.parse_args()
    phase = json.loads(args.phase.read_text(encoding='utf-8'))
    root = args.phase.resolve().parent
    command = phase['argv']
    if (type(command) is not list or not command or any(type(arg) is not str or '\x00' in arg for arg in command)
            or not Path(command[0]).is_absolute()):
        raise ValueError('invalid-command')
    out, err = root/'stdout.log', root/'stderr.log'
    with out.open('xb') as stdout, err.open('xb') as stderr:
        child = subprocess.Popen(command, cwd=phase['cwd'], env=phase['env'], shell=False,
            stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, close_fds=True)
        while child.poll() is None:
            if sum(p.stat().st_size for p in (out, err)) > 64 * 1024**2:
                # The outer existing owner sees this descendant still alive and
                # terminates its complete tree before confirming cleanup.
                raise RuntimeError('build-log-limit-exceeded')
            time.sleep(.05)
        return child.returncode


if __name__ == '__main__':
    raise SystemExit(main())
