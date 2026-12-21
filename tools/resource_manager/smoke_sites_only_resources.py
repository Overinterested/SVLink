#!/usr/bin/env python3
"""Query captured real records against a new derived ECC batch, without activation."""
import argparse
import csv
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PREFIXES = {'1000g_sv': '0001', 'hgsvc3_insdel': '0004', 'hgsvc3_inv': '0005', 'encode': '0006'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path('/srv/svlink/resources'))
    p.add_argument('--derived', type=Path, required=True)
    p.add_argument('--samples', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--java', default=os.environ.get('JAVA_BIN', 'java17'))
    p.add_argument('--heap', default='2g')
    a = p.parse_args()
    root, derived, out = a.root.resolve(), a.derived.resolve(), a.output.resolve()
    if out.exists():p.error('Use a new output directory')
    catalog = json.loads((derived/'test-catalog.json').read_text())
    selected = {r['id'] for r in catalog}
    if selected != set(PREFIXES):p.error('Expected all four successfully derived resources')
    expected = []
    for rid, prefix in PREFIXES.items():
        files = list(a.samples.glob(prefix+'*.samples.jsonl'))
        if len(files) != 1:p.error('Expected one captured sample file for '+rid)
        for line in files[0].read_text().splitlines():
            row = json.loads(line)
            fields = row.get('fields', row)
            if isinstance(fields, list):fields = {f['field']: f['value'] for f in fields}
            expected.append(dict(resource=rid, chrom=str(fields['contig']), start=int(fields['start']),
                                 end=int(fields['end']), record=str(fields['source_record_id'])))
    out.mkdir(parents=True)
    bed = out/'queries.bed'
    bed.write_text(''.join('{}\t{}\t{}\tprobe-{}\n'.format(r['chrom'],r['start']-1,r['end'],i)
                           for i,r in enumerate(expected))+'missing-contig\t0\t1\tnegative\n')
    cp = os.pathsep.join(map(str,[derived/'classes',root/'runtime/SDFA5.0.jar',root/'runtime/ecc-alpha-5.1.jar']))
    result = out/'annotation'
    command = [a.java,'-Xmx'+a.heap,'-cp',cp,'edu.sysu.pmglab.sdfa.command.AnnotateEccProgram',
               '--input',str(bed),'--output',str(result),'--resource-root',str(derived),
               '--catalog',str(derived/'test-catalog.json'),'--resources',','.join(PREFIXES),
               '--assembly','GRCh38','--threads','1']
    subprocess.run([sys.executable,str(HERE/'record_operation.py'),'--record-dir',str(out/'operations'),
                    '--resource-id','sites_only_smoke','--assembly','GRCh38','--kind','verify',
                    '--java',a.java,'--heap',a.heap,'--input',str(bed),'--',*command],check=True)
    matches = {}
    for rid in PREFIXES:
        with gzip.open(result/'raw'/rid/'records.jsonl.gz','rt') as stream:
            records = {r['recordKey']:r for r in map(json.loads,stream)}
        with gzip.open(result/'raw'/rid/'hits.tsv.gz','rt') as stream:
            for hit in csv.DictReader(stream, delimiter='\t'):
                record = records[hit['record_key']]
                matches.setdefault((rid,hit['variant_key']),[]).append(record)
    for i, row in enumerate(expected):
        found = [r for r in matches.get((row['resource'],'v{:09d}'.format(i+1)),[]) if r['recordId']==row['record']]
        if not found:raise ValueError('Expected real source record was not returned: '+str(row))
        for record in found:
            attrs = record.get('parsedAttributes',{})
            if not attrs:raise ValueError('Empty source attributes: '+row['record'])
            if row['resource']=='encode' and not attrs.get('cCREClass'):raise ValueError('Missing cCREClass')
            raw = record.get('rawAttributes','')
            if row['resource']!='encode' and len(raw.split())!=12:raise ValueError('Unexpected FORMAT/sample tail')
    if any(key[1]=='v{:09d}'.format(len(expected)+1) for key in matches):raise ValueError('Missing-contig query should not match')
    report = dict(status='PASSED',positiveQueries=len(expected),negativeQueries=1,
                  genotypeColumnsIncluded=False,activeCatalogChanged=False)
    (out/'validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print('[PASSED] '+str(out/'validation.json'))


if __name__=='__main__':main()
