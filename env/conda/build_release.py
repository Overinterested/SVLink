#!/usr/bin/env python3
"""Build the CLI package with isolated release channels, preserving user config."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bootstrap-prefix', type=Path,
                        help='Use cached packages from a verified toolchain environment')
    parser.add_argument('--croot', type=Path,
                        default=Path(tempfile.gettempdir()) / 'svlink-conda-build-1.0.4',
                        help='Short ASCII build prefix for Conda binary relocation')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    from conda.base.context import reset_context, context
    reset_context(search_path=(str(root / 'env/conda/condarc.yml'),))
    channels = ['https://conda.anaconda.org/conda-forge']
    if args.bootstrap_prefix:
        channel = root / 'data/releases/conda-build-channel'
        for path in (args.bootstrap_prefix / 'conda-meta').glob('*.json'):
            record = json.loads(path.read_text())
            name = record.get('fn') or record['url'].rsplit('/', 1)[-1]
            source = next((Path(cache) / name for cache in context.pkgs_dirs
                           if (Path(cache) / name).is_file()), None)
            if source is None:
                raise FileNotFoundError('Cached toolchain artifact missing: ' + name)
            destination = channel / record['subdir'] / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.exists():
                os.link(source, destination)
        (channel / 'noarch').mkdir(exist_ok=True)
        from conda_index.api import update_index
        update_index(str(channel), threads=2)
        channels = [channel.as_uri()]
    os.environ['CONDA_CHANNELS'] = ','.join(channels)
    os.environ['CONDA_DEFAULT_CHANNELS'] = ','.join(channels)
    isolated_config = root / 'data/releases/conda-build.yml'
    isolated_config.parent.mkdir(parents=True, exist_ok=True)
    channel_lines = ''.join('  - ' + url + '\n' for url in channels)
    isolated_config.write_text('channels: #!final\n' + channel_lines
                               + 'default_channels: #!final\n' + channel_lines
                               + 'ssl_verify: true\noffline: true\n')
    os.environ['CONDARC'] = str(isolated_config)
    command = [sys.executable, '-m', 'conda', 'build',
               str(root / 'env/conda/recipe'), '--python', '3.11',
               '--croot', str(args.croot),
               '--config-file', str(isolated_config), '--override-channels',
               '--no-anaconda-upload',
               '--output-folder', str(root / 'data/releases/conda-1.0.4')]
    for channel in channels:
        command.extend(['-c', channel])
    subprocess.run(command, check=True)


if __name__ == '__main__':
    main()
