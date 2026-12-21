#!/usr/bin/env python3
"""Install complete gene models once and write a new, inactive ECC catalog."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.result_export.gene_locus_store import install


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--catalog', required=True, type=Path)
    p.add_argument('--resource-root', required=True, type=Path)
    p.add_argument('--store', required=True, type=Path)
    p.add_argument('--output-catalog', required=True, type=Path)
    p.add_argument('--runtime', required=True, type=Path)
    p.add_argument('--java', default='java')
    p.add_argument('--heap', default='2g')
    p.add_argument('--only', help='Optional comma-separated resource IDs')
    a = p.parse_args()
    if a.output_catalog.exists():
        p.error('Refusing to overwrite an existing catalog; choose a new output path')
    runtime = a.runtime.resolve()
    command = [a.java, '-Xmx' + a.heap, '-XX:ActiveProcessorCount=2', '-cp',
               str(runtime / 'annotate-ecc-svlink.jar') + ':' + str(runtime / '*'),
               'edu.sysu.pmglab.sdfa.command.AnnotateEccProgram']
    catalog = json.loads(a.catalog.read_text())
    if not isinstance(catalog, list):
        p.error('Expected a catalog array')
    selected = set(a.only.split(',')) if a.only else None
    installed = []
    for entry in catalog:
        if entry.get('category') != 'gene' or entry.get('available') is False or selected and entry['id'] not in selected:
            continue
        source = a.resource_root.resolve() / entry['path']
        folder, ref = install(source, entry, a.store, command)
        entry['locusIndex'] = str(folder)
        installed.append(entry['id'])
        print('[INSTALLED] {} models={} path={}'.format(entry['id'], ref['models'], folder), flush=True)
    if not installed or selected and selected != set(installed):
        p.error('Selected gene resources are unavailable or missing')
    a.output_catalog.parent.mkdir(parents=True, exist_ok=True)
    with a.output_catalog.open('x') as out:
        json.dump(catalog, out, indent=2)
        out.write('\n')
    print('[CATALOG_NOT_ACTIVATED] ' + str(a.output_catalog))


if __name__ == '__main__':
    main()
