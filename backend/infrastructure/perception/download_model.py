"""Download a pinned Apache-2.0 official YOLOX release artifact."""
from __future__ import annotations

import hashlib
import argparse
from pathlib import Path
import urllib.request

if __package__:
    from .model_profiles import get_model_profile
else:
    from model_profiles import get_model_profile

MODEL_URL = get_model_profile('yolox_nano').url
LICENSE_URL = 'https://raw.githubusercontent.com/Megvii-BaseDetection/YOLOX/main/LICENSE'


def download(destination=None, *, model_profile='yolox_nano'):
    profile = get_model_profile(model_profile)
    destination = Path(destination if destination is not None else profile.path)
    if destination.is_file() and hashlib.sha256(destination.read_bytes()).hexdigest() == profile.sha256:
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix('.download')
    try:
        with urllib.request.urlopen(profile.url, timeout=60) as response, temporary.open('wb') as output:
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > profile.size_bytes:
                    raise ValueError('Downloaded model exceeds pinned size')
                output.write(chunk)
        if temporary.stat().st_size != profile.size_bytes or hashlib.sha256(temporary.read_bytes()).hexdigest() != profile.sha256:
            raise ValueError('Downloaded YOLOX model SHA-256 mismatch')
        temporary.replace(destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', choices=('yolox_nano', 'yolox_s'), default='yolox_nano')
    args = parser.parse_args()
    print(download(model_profile=args.model))
