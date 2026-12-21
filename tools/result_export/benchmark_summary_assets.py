#!/usr/bin/env python3
"""Measure compact offline assets over an existing immutable task SQLite."""
import argparse
import importlib.util
import json
from pathlib import Path
import resource
import sqlite3
import sys
import time


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--database',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--baseline-source',type=Path)
    a=p.parse_args()
    if a.output.exists():p.error('Use a new output directory')
    if a.output.parent.resolve()!=a.database.parent.resolve():
        p.error('Output must be a sibling of results.sqlite so original task objects resolve')
    if a.baseline_source:
        spec=importlib.util.spec_from_file_location('summary_baseline',a.baseline_source)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    else:
        from . import build_full_report as module
    started=time.monotonic()
    with sqlite3.connect(a.database.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.execute('PRAGMA cache_size=-4096');db.execute('PRAGMA temp_store=FILE')
        variants=db.execute('SELECT count(*) FROM variants').fetchone()[0]
        hits=db.execute('SELECT count(*) FROM hits WHERE retained=1').fetchone()[0]
        module.offline_summary_assets(db,a.output)
    result=dict(schema='svlink-summary-asset-benchmark/v1',seconds=round(time.monotonic()-started,3),
        peakRssBytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin' else 1024),
        variantCount=variants,retainedHits=hits,source=str(a.baseline_source or Path(module.__file__)),
        outputBytes=sum(f.stat().st_size for f in a.output.rglob('*') if f.is_file()),
        scope='compact offline summary assets only; existing read-only SQLite, original task objects; observed filesystem cache')
    (a.output/'benchmark.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result),flush=True)


if __name__=='__main__':main()
