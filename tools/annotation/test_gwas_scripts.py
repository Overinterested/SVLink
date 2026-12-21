#!/usr/bin/env python3
"""Real curl/ZIP/ECC integration with a small local HTTP fixture; no remote download."""
import functools
import base64
import gzip
import hashlib
import http.server
import json
import os
from pathlib import Path
import subprocess
import sqlite3
import sys
import tempfile
import threading
import unittest
import zipfile

HERE = Path(__file__).resolve().parent


class GwasScriptsTest(unittest.TestCase):
    def test_download_convert_reuse_and_tamper(self):
        download = HERE / 'download_gwas_catalog.sh'
        convert = HERE / 'convert_gwas_catalog_ecc.sh'
        self.assertTrue(download.exists(), 'download entry point is missing')
        self.assertTrue(convert.exists(), 'conversion entry point is missing')
        with tempfile.TemporaryDirectory(prefix='svlink-gwas-') as tmp:
            tmp = Path(tmp)
            web = tmp / 'web' / '2026/10/22'
            web.mkdir(parents=True)
            headers = ['CHR_ID', 'CHR_POS', 'SNPS', 'P-VALUE', 'DISEASE/TRAIT',
                       'MAPPED_TRAIT_URI', 'STUDY ACCESSION', 'OR or BETA',
                       'PUBMEDID', 'INTERGENIC', 'PVALUE_MLOG', 'MERGED']
            rows = [
                ['2', '30', 'rs1', '1E-400', 'A "quoted" trait', 'http://efo/1', 'GCST1', '-0.4'],
                ['1', '10', 'rs2', '0', 'trait2', '', 'GCST2', ''],
                ['1', '10', 'rs2', '2E-8', 'trait3', '', 'GCST3', ''],
                ['1; X', '20; 40', 'rs3; rs4', '4E-9', 'haplotype', '', 'GCST4', ''],
                ['', '', 'rs5', '', 'unmapped', '', 'GCST5', ''],
                ['1; 2', '10; 20; 30', 'rs6', '', 'ambiguous', '', 'GCST6', ''],
                ['1', '0', 'rs7', '', 'invalid', '', 'GCST7', ''],
                ['Y', '999999999', 'rs8', '', 'out of bounds', '', 'GCST8', ''],
                ['10', '2', 'rs9', '0.01', 'chr10', '', 'GCST9', '1.5'],
            ]
            for n,row in enumerate(rows):
                row.extend(['29198719', str(n%2), '400' if n==0 else ('2.5' if n==8 else ''),
                            '0' if n!=8 else 'not a binary flag'])
            rows[1][headers.index('INTERGENIC')] = ''
            rows[2][headers.index('PUBMEDID')] = 'NR'
            payload = '\t'.join(headers)+'\r\n'+''.join('\t'.join(r)+'\r\n' for r in rows)
            archive = web / 'gwas-catalog-associations_ontology-annotated-full.zip'
            with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
                z.writestr('gwas-catalog-download-associations-alt-full.tsv', payload)
            class RangeHandler(http.server.SimpleHTTPRequestHandler):
                resumed = False

                def do_GET(self):
                    if self.headers.get('Range'):
                        start = int(self.headers['Range'].split('=')[1].split('-')[0])
                        data = Path(self.translate_path(self.path)).read_bytes()
                        self.send_response(206)
                        self.send_header('Content-Range', f'bytes {start}-{len(data)-1}/{len(data)}')
                        self.send_header('Content-Length', str(len(data)-start))
                        self.end_headers()
                        self.wfile.write(data[start:])
                        RangeHandler.resumed = True
                    else:
                        super().do_GET()

            handler = functools.partial(RangeHandler, directory=str(tmp/'web'))
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            env = dict(os.environ, RESOURCE_ROOT=str(tmp/'resources'), GWAS_RELEASE='2026-10-22',
                       GWAS_BASE_URL=f'http://127.0.0.1:{server.server_port}',
                       ECC_JAR=str(HERE.parents[1]/'backend/libs/ecc-alpha-5.1.jar'))
            # Emulate the server's NFS flock requirement on the local test FS:
            # a shared lock needs a readable fd (write-only append yields EBADF).
            wrapper = tmp/'python-nfs-lock-check'
            wrapper.write_text('#!'+sys.executable+'\n'+'''import errno, fcntl, os, sys
real_flock = fcntl.flock
def nfs_flock(file, operation):
    fd = file if isinstance(file, int) else file.fileno()
    if operation & fcntl.LOCK_SH and fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_WRONLY:
        raise OSError(errno.EBADF, 'Bad file descriptor')
    return real_flock(file, operation)
fcntl.flock = nfs_flock
exec(compile(sys.stdin.read(), '<stdin>', 'exec'), {'__name__': '__main__'})
''')
            wrapper.chmod(0o755)
            env['PYTHON_BIN'] = str(wrapper)
            def run(script, success=True):
                p = subprocess.run(['bash', str(script)], env=env, text=True, capture_output=True, timeout=120)
                self.assertEqual(p.returncode == 0, success, p.stdout+'\n'+p.stderr)
                return p
            try:
                raw = tmp/'resources/releases/2026-10-22/GRCh38/raw/gwas_catalog'
                raw.mkdir(parents=True)
                # Real HTTP range resume from a retained .part file.
                (raw/(archive.name+'.part')).write_bytes(archive.read_bytes()[:100])
                (raw/'download-source.json').write_text(json.dumps(dict(
                    release='2026-10-22', sourceUrl=env['GWAS_BASE_URL']+'/2026/10/22/'+archive.name)))
                run(download)
                self.assertTrue(RangeHandler.resumed)
                manifest = json.loads((raw/'manifest.json').read_text())
                self.assertEqual(manifest['sourceRows'], 9)
                self.assertEqual(manifest['sha256'], hashlib.sha256(archive.read_bytes()).hexdigest())
                run(download)  # verifies existing bytes, does not silently rebaseline
                first = run(convert)
                output = tmp/'resources/releases/2026-10-22/GRCh38/ecc/GWAS_Catalog'
                report = json.loads((output/'provenance.json').read_text())
                self.assertEqual(report['sourceRows'], 9)
                self.assertEqual(report['indexedAssociations'], 5)
                self.assertEqual(report['indexedLoci'], 6)
                self.assertEqual(report['excludedAssociations'], 4)
                self.assertIn('[ECC_VERIFIED] records=6', first.stdout)
                self.assertIn('fieldSchema', report, 'Native ECC column schema is missing')
                specs = {x['sourceColumn']:x for x in report['fieldSchema']}
                self.assertEqual(specs['PUBMEDID']['type'], 'int64')
                self.assertEqual(specs['INTERGENIC']['type'], 'int8')
                self.assertEqual(specs['PVALUE_MLOG']['type'], 'float64')
                self.assertEqual(specs['OR or BETA']['type'], 'float64')
                self.assertEqual(specs['P-VALUE']['type'], 'string')
                self.assertEqual(specs['MERGED']['type'], 'string')  # whole-column safe downgrade
                with gzip.open(output/'excluded-associations.jsonl.gz', 'rt') as f:
                    excluded = [json.loads(line) for line in f]
                self.assertEqual(len(excluded), 4)
                self.assertEqual(excluded[0]['fields']['SNPS'], 'rs5')
                # Check actual ECC attribute values, duplicate source records and paired loci.
                java = tmp/'InspectGwas.java'
                java.write_text('''import edu.sysu.pmglab.ecc.*;import edu.sysu.pmglab.ecc.record.*;
import edu.sysu.pmglab.ecc.field.*;import java.nio.file.*;import java.util.*;import java.nio.charset.*;
public class InspectGwas { public static void main(String[] a)throws Exception{
ECCTable t=new ECCTable(a[0]);Map<String,String> ranges=t.getOptionValue("RESOURCE_RECORD_RANGES");
for(Map.Entry<String,String> e:ranges.entrySet())System.out.println("RANGE\\t"+e.getKey()+"\\t"+e.getValue());
for(FieldMeta m:t.getFields())System.out.println("FIELD\\t"+m.groupName()+"\\t"+m.simpleName()+"\\t"+m.type().getName());
List<String> schema=Files.readAllLines(Paths.get(a[1]));
try(ECCReader r=new ECCReader(t)){BoxRecord b=r.getRecord();while(r.read(b)){
StringBuilder s=new StringBuilder("ROW\\t"+b.<Object>get("Index","contig")+"\\t"+b.<Object>get("Index","start")+"\\t"+b.<Object>get("Identity","association_id"));
for(String l:schema){String[] f=l.split("\\t",-1);Object v=b.get(f[1],f[2]);
System.out.println("VALUE\\t"+b.<Object>get("Identity","association_id")+"\\t"+f[0]+"\\t"+v);
if(!f[4].isEmpty())v=b.get("SourceText",f[4]);
s.append("\\t").append(Base64.getEncoder().encodeToString(String.valueOf(v).getBytes(StandardCharsets.UTF_8)));}
System.out.println(s);}}}}''')
                cp = env['ECC_JAR']
                subprocess.run(['javac', '-cp', cp, str(java)], check=True, capture_output=True)
                p = subprocess.run(['java', '-cp', str(tmp)+os.pathsep+cp, 'InspectGwas', str(output/'GWAS_Catalog.ecc'),str(output/'schema.tsv')],
                                   check=True, text=True, capture_output=True)
                lines = [x.split('\t') for x in p.stdout.splitlines() if x.startswith('ROW\t')]
                self.assertEqual([(x[1],x[2]) for x in lines], [('1','10'),('1','10'),('1','20'),('2','30'),('10','2'),('X','40')])
                rawfields = [dict(zip(headers,[base64.b64decode(v).decode() for v in x[4:]])) for x in lines]
                self.assertEqual(rawfields[3]['P-VALUE'], '1E-400')
                self.assertEqual(rawfields[3]['DISEASE/TRAIT'], 'A "quoted" trait')
                self.assertEqual(rawfields[3]['OR or BETA'], '-0.4')
                self.assertEqual(rawfields[0]['OR or BETA'], '')
                self.assertEqual(lines[2][3], lines[5][3])
                self.assertNotEqual(lines[0][3], lines[1][3])
                self.assertEqual([x for x in p.stdout.splitlines() if x.startswith('RANGE\t')],
                                 ['RANGE\t1\t0-2','RANGE\t2\t3-3','RANGE\t10\t4-4','RANGE\tX\t5-5'])
                self.assertIn('FIELD\tIndex\tstart\tint32',p.stdout)
                self.assertIn('FIELD\tIndex\tcontig_rank\tint8',p.stdout)
                self.assertIn('VALUE\tGWAS_Catalog:2026-10-22:1\tOR or BETA\t-0.4\n',p.stdout)
                self.assertIn('VALUE\tGWAS_Catalog:2026-10-22:2\tOR or BETA\tNaN\n',p.stdout)
                self.assertIn('VALUE\tGWAS_Catalog:2026-10-22:1\tPVALUE_MLOG\t400.0\n',p.stdout)
                self.assertIn('VALUE\tGWAS_Catalog:2026-10-22:1\tPUBMEDID\t29198719\n',p.stdout)
                self.assertIn('VALUE\tGWAS_Catalog:2026-10-22:2\tINTERGENIC\t-128\n',p.stdout)
                self.assertIn('VALUE\tGWAS_Catalog:2026-10-22:3\tPUBMEDID\t-9223372036854775808\n',p.stdout)
                for spec in specs.values():
                    self.assertIn('FIELD\t'+spec['group']+'\t'+spec['field']+'\t'+spec['type'], p.stdout)
                # Real SVLink annotation runtime must consume grouped native ECC
                # columns and preserve source text without an attributes JSON column.
                runtime=tmp/'runtime'
                subprocess.run(['bash',str(HERE/'build_svlink_annotation_runtime.sh'),str(runtime)],check=True,capture_output=True)
                vcf=tmp/'input.vcf'
                vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n'
                               '1\t9\ta\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=20;SVLEN=-11\n'
                               '2\t30\tb\tN\t<INS>\t.\tPASS\tSVTYPE=INS;SVLEN=60\n'
                               '10\t2\tc\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=3;SVLEN=-1\n'
                               '1\t10\td\tN\tN[2:30[\t.\tPASS\tSVTYPE=BND\n'
                               '1\t10\te\tN\tN[1:10[\t.\tPASS\tSVTYPE=BND\n')
                catalog=tmp/'catalog.json'
                catalog.write_text(json.dumps([dict(id='gwas_catalog',label='GWAS Catalog',path='GWAS_Catalog/GWAS_Catalog.ecc',
                    release='2026-10-22',assembly='GRCh38',category='gwas',available=True)]))
                hit_sets=[]
                for plan in ('scan','contig'):
                    dest=tmp/('annotation-'+plan)
                    p=subprocess.run(['java','-Xmx256m','-cp',str(runtime/'annotate-ecc-svlink.jar')+os.pathsep+str(runtime/'*'),
                        'edu.sysu.pmglab.sdfa.command.AnnotateEccProgram','--input',str(vcf),'--output',str(dest),
                        '--resource-root',str(output.parent),'--catalog',str(catalog),'--resources','gwas_catalog',
                        '--assembly','GRCh38','--threads','1','--query-plan',plan],capture_output=True,text=True,check=True)
                    runs=json.loads((dest/'resource-runs.json').read_text())
                    self.assertEqual(runs[0]['status'],'SUCCEEDED',runs)
                    with gzip.open(dest/'raw/gwas_catalog/records.jsonl.gz','rt') as f:
                        records=[json.loads(l) for l in f]
                    self.assertEqual(len(records),5)
                    record=next(r for r in records if r['referenceCoordinates']['chrom']=='2')
                    self.assertEqual(record['parsedAttributes']['P-VALUE'],'1E-400')
                    self.assertEqual(record['parsedAttributes']['OR or BETA'],'-0.4')
                    with gzip.open(dest/'raw/gwas_catalog/hits.tsv.gz','rt') as f:
                        hit_sets.append(sorted(f.read().splitlines()[1:]))
                    self.assertEqual(len(hit_sets[-1]),12)
                self.assertEqual(hit_sets[0],hit_sets[1])
                # Consume the real engine snapshot, including nonzero relationships,
                # through the same report builder used by the web worker.
                import argparse
                from unittest.mock import patch
                from svlink_report_export.build_full_report import build
                from svlink_report_export.export_results import export_associations
                report=argparse.Namespace(task_id='gwas-contract',vcf=vcf,annotation_dir=dest,output=dest/'export',
                    assembly='GRCh38',resource_root=output.parent,catalog=catalog,gencode_gtf=None,refseq_gtf=None,
                    reference_context_only=False,profile='server')
                with patch('svlink_report_export.plot_report.build_figures',return_value={}):build(report)
                with sqlite3.connect(dest/'results.sqlite') as db:
                    self.assertEqual(12,db.execute('SELECT count(*) FROM hits').fetchone()[0])
                    self.assertEqual(5,db.execute('SELECT count(*) FROM variants').fetchone()[0])
                    self.assertEqual(12,db.execute('SELECT count(*) FROM hits h JOIN variants v ON v.variant_key=h.variant_key JOIN reference_records r ON r.record_key=h.record_key').fetchone()[0])
                    self.assertEqual((30,30,60),db.execute("SELECT start,end,length FROM variants WHERE type='INS'").fetchone())
                    bnd_counts = db.execute(
                        'SELECT v.id,h.sub_event,count(*) FROM hits h JOIN variants v USING(variant_key) '
                        "WHERE v.type='BND' GROUP BY v.id,h.sub_event ORDER BY 1,2").fetchall()
                    self.assertEqual([('d','local',2),('d','remote',1),('e','local',2),('e','remote',2)], bnd_counts)
                tsv = export_associations(dest/'results.sqlite', dest/'tsv', 'tsv.gz', {})
                with gzip.open(tsv, 'rt') as stream:
                    rows = [line.split('\t') for line in stream.read().splitlines()]
                self.assertEqual('subEvent', rows[0][4])
                self.assertEqual(['local', 'local', 'remote', 'remote'],
                                 sorted(row[4] for row in rows[1:] if row[0]=='v000000005'))
                before = (output/'provenance.json').read_bytes()
                run(convert)  # reverify existing ECC, do not overwrite
                self.assertEqual(before, (output/'provenance.json').read_bytes())
                ecc = output/'GWAS_Catalog.ecc'
                original_ecc = ecc.read_bytes()
                with ecc.open('ab') as f:
                    f.write(b'tampered')
                run(convert, False)
                ecc.write_bytes(original_ecc)
                localzip = raw/archive.name
                with localzip.open('ab') as f:
                    f.write(b'tampered')
                run(download, False)
                run(convert, False)
                self.assertEqual(before, (output/'provenance.json').read_bytes())
                # A successful HTTP response containing HTML is never published as a valid resource.
                badweb = tmp/'web/2026/10/21'
                badweb.mkdir(parents=True)
                (badweb/archive.name).write_text('<html>upstream error</html>')
                env['GWAS_RELEASE'] = '2026-10-21'
                run(download, False)
                badraw = tmp/'resources/releases/2026-10-21/GRCh38/raw/gwas_catalog'
                self.assertFalse((badraw/'manifest.json').exists())
                self.assertFalse((badraw/archive.name).exists())
            finally:
                server.shutdown()
                server.server_close()


if __name__ == '__main__':
    unittest.main()
