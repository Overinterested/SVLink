import csv
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from svlink_local.common import canonical, atomic_json, sha256
from svlink_local.engine import annotate
from svlink_local.registry import Registry
from svlink_local.replay import export_replay, import_replay, portable, table_export
from svlink_local.signing import keygen, sign
from test_registry import schema


class ReplayContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.reg=Registry(self.root/'repo');self.private=self.root/'private.pem';self.public=self.root/'public.pem'
        keygen(self.private,self.public)
        source=self.root/'x.bed';source.write_text('chr1\t0\t100\tduplicate\nchr1\t0\t100\tduplicate\n')
        self.ref=self.reg.import_resource(source,schema())
        self.input=self.root/'sites.vcf';self.input.write_text('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nchr1\t10\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=20\nchr1\t900\tzero\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=901\n')
        self.task=self.root/'task';annotate(self.reg,self.input,self.task,[self.ref],owner='original')
        self.archive=self.root/'result.zip';export_replay(self.reg,self.task,self.archive,self.private,'test')

    def tearDown(self):self.tmp.cleanup()

    def test_web_attribute_export_resolves_shared_details_and_checks_detail_policy(self):
        import gzip
        from svlink_report_export.export_results import export_table
        source=self.root/'scores.tsv'
        source.write_text('chrom\tstart\tend\tname\tAF\nchr1\t1\t100\ta\t0.1\nchr1\t1\t100\tb\t0.3\n')
        cfg=schema(resource='scores',fmt='tsv')
        cfg.update(coordinateSystem='1-based-inclusive',columns={'chrom':'chrom','start':'start','end':'end','id':'name'})
        ref=self.reg.import_resource(source,cfg)
        task=self.root/'scores-task';annotate(self.reg,self.input,task,[ref],owner='scores-task')
        request={'columns':['id'],'annotationColumns':[{'resourceId':'scores','attribute':'ID'},{'resourceId':'scores','attribute':'AF'}]}
        path=export_table(task/'results.sqlite',self.root/'table','tsv.gz',request,self.reg.root)
        with gzip.open(path,'rt') as stream:rows=list(csv.reader(stream,delimiter='\t'))
        self.assertEqual(rows[0],['SV ID','scores@ID','scores@AF'])
        self.assertEqual(set(zip(rows[1][1].split(','),rows[1][2].split(','))),{('a','0.1'),('b','0.3')})
        self.assertEqual(rows[2][1:],['.','.'])
        cfg=schema(resource='restrictedScores',fmt='tsv');cfg.update(coordinateSystem='1-based-inclusive',columns={'chrom':'chrom','start':'start','end':'end','id':'name'})
        cfg['license']={'redistribution':'allowed','scopes':{'summary':True,'detail':False}}
        denied=self.reg.import_resource(source,cfg)
        task=self.root/'denied-task';annotate(self.reg,self.input,task,[denied],owner='denied-task')
        request['annotationColumns']=[{'resourceId':'restrictedScores','attribute':'AF'}]
        with self.assertRaisesRegex(ValueError,'forbids detail'):
            export_table(task/'results.sqlite',self.root/'denied','tsv.gz',request,self.reg.root)

    def rewrite(self,name,mutate,signed=True):
        with zipfile.ZipFile(self.archive) as arc:members={n:arc.read(n) for n in arc.namelist()}
        members[name]=mutate(members[name])
        if signed:
            env=json.loads(members['signature.json']);payload=env['payload']
            import hashlib
            payload['files']={n:dict(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()) for n,raw in members.items() if n!='signature.json'}
            members['signature.json']=canonical(sign(payload,self.private,'test'))
        target=self.root/('modified-'+name.replace('.','-')+'.zip')
        with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED) as arc:
            for n,raw in members.items():arc.writestr(n,raw)
        return target

    def rejected(self,archive,public=None,key='test'):
        target=self.root/'rejected'
        with self.assertRaises((ValueError,KeyError)):
            import_replay(self.reg,archive,public or self.public,key,target,owner='rejected')
        self.assertFalse(target.exists())
        with self.reg.db() as db:self.assertEqual(0,db.execute("SELECT count(*) FROM pins WHERE owner LIKE 'work-%' OR owner='rejected'").fetchone()[0])

    def test_roundtrip_multiset_zero_hits_and_version_not_latest(self):
        new=self.root/'v2.bed';new.write_text('chr1\t800\t950\tv2\n')
        v2=self.reg.import_resource(new,schema(version='2'));self.reg.activate(v2)
        out=self.root/'restored';result=import_replay(self.reg,self.archive,self.public,'test',out,'restored')
        self.assertEqual(2,result['candidateRelations']);self.assertEqual(2,result['inputRecords'])
        with sqlite3.connect(self.task/'results.sqlite') as a,sqlite3.connect(out/'results.sqlite') as b:
            for table in ('hits','variants','reference_records','genes'):
                self.assertEqual(a.execute('SELECT * FROM '+table+' ORDER BY 1').fetchall(),b.execute('SELECT * FROM '+table+' ORDER BY 1').fetchall())
            original=[json.loads(r[0]) for r in a.execute('SELECT json FROM resources ORDER BY 1')]
            restored=[json.loads(r[0]) for r in b.execute('SELECT json FROM resources ORDER BY 1')]
            for r in original:r.pop('path',None)
            self.assertEqual(original,restored)
        manifest=json.loads((out/'export/data/manifest.json').read_text())
        self.assertEqual('relation_exact',manifest['relationRecovery']);self.assertEqual('render_rebuilt',manifest['renderRecovery'])
        self.assertEqual(self.ref,manifest['analysisLock']['resources'][0]['packageDigest'])

    def test_tamper_wrong_key_and_key_id(self):
        self.rejected(self.rewrite('hits.tsv',lambda b:b+b'\n',False))
        self.rejected(self.archive,key='wrong')
        otherprivate=self.root/'otherprivate';otherpublic=self.root/'otherpublic';keygen(otherprivate,otherpublic)
        self.rejected(self.archive,public=otherpublic)

    def test_signed_invalid_versions_and_lock_identity(self):
        for field,value in [('parserVersion',999),('renderSchemaVersion',999),('resultSchemaVersion',999),('engineDigest','bad')]:
            def change(raw):
                m=json.loads(raw);m['analysisLock'][field]=value;return canonical(m)
            self.rejected(self.rewrite('manifest.json',change))
        def changed(raw):
            m=json.loads(raw);m['analysisLock']['resources'][0]['dataDigest']='a'*64;return canonical(m)
        self.rejected(self.rewrite('manifest.json',changed))

    def test_signed_invalid_metrics_and_sub_event(self):
        for field,value in [('input_fraction','nan'),('reference_fraction','1.5'),('overlap','unused'),('bp','0'),('sub_event','999'),('type_match','1'),('retained','0')]:
            if field=='overlap':continue
            def change(raw):
                rows=list(csv.DictReader(io.StringIO(raw.decode()),delimiter='\t'));fields=list(rows[0]);rows[0][field]=value
                out=io.StringIO();writer=csv.DictWriter(out,fields,delimiter='\t',lineterminator='\n');writer.writeheader();writer.writerows(rows);return out.getvalue().encode()
            self.rejected(self.rewrite('hits.tsv',change))

    def test_signed_counter_zero_hit_dictionary_and_reason_forgery(self):
        def counter(raw):
            v=json.loads(raw);v['resourceRuns'][0]['rawHitCount']=999;return canonical(v)
        self.rejected(self.rewrite('manifest.json',counter))
        for field,value in [('chrom','chrDoesNotExist'),('end',1000001),('type','BND')]:
            def change(raw):
                rows=[json.loads(line) for line in raw.decode().splitlines()];rows[1]['subEvents'][0][field]=value
                return b''.join(canonical(v)+b'\n' for v in rows)
            self.rejected(self.rewrite('variants.jsonl',change))
        def reason(raw):
            rows=list(csv.DictReader(io.StringIO(raw.decode()),delimiter='\t'));fields=list(rows[0]);rows[0]['retained']='0';rows[0]['filter_reasons']='invented_reason'
            out=io.StringIO();w=csv.DictWriter(out,fields,delimiter='\t',lineterminator='\n');w.writeheader();w.writerows(rows);return out.getvalue().encode()
        self.rejected(self.rewrite('hits.tsv',reason))

    def test_complete_locus_roundtrip_missing_and_modified_models(self):
        source=self.root/'gene.gtf';source.write_text('chr1\tx\tgene\t1\t100\t.\t-\t.\tgene_id "g.1"; gene_name "G";\nchr1\tx\ttranscript\t1\t100\t.\t-\t.\tgene_id "g.1"; transcript_id "t.1";\nchr1\tx\texon\t1\t20\t.\t-\t.\tgene_id "g.1"; transcript_id "t.1";\nchr1\tx\texon\t80\t100\t.\t-\t.\tgene_id "g.1"; transcript_id "t.1";\n')
        cfg=schema('gene_feature','gtf','gene');cfg['label']='GENCODE';ref=self.reg.import_resource(source,cfg)
        task=self.root/'gene-task';annotate(self.reg,self.input,task,[ref],owner='gene-source')
        self.archive=self.root/'gene.zip';export_replay(self.reg,task,self.archive,self.private,'test')
        imported=self.root/'gene-import';import_replay(self.reg,self.archive,self.public,'test',imported,'gene-import')
        self.assertEqual(json.loads((task/'export/data/loci/gencode/g.json').read_text()),json.loads((imported/'export/data/loci/gencode/g.json').read_text()))
        self.rejected(self.rewrite('loci.jsonl',lambda b:b''))
        def modified(raw):
            rows=[json.loads(line) for line in raw.decode().splitlines()];rows[0]['model']['transcripts'][0]['segments'][0]['end']-=1
            return b''.join(canonical(v)+b'\n' for v in rows)
        self.rejected(self.rewrite('loci.jsonl',modified))

    def test_actual_web_export_script_uses_installed_license(self):
        import subprocess,sys
        from svlink_local import replay
        for policy in ('allowed','local-only','recipe-only'):
            cfg=schema(resource='web'+policy.replace('-',''));cfg['license']={'redistribution':policy}
            p=self.root/(policy+'.bed');p.write_text('chr2\t0\t5\tzero\n');ref=self.reg.import_resource(p,cfg)
            task=self.root/('web-'+policy);annotate(self.reg,self.input,task,[ref])
            for fmt in ('tsv','html'):
                out=self.root/('web-export-'+policy+fmt)
                cmd=[sys.executable,'-m','svlink_report_export.export_results','--database',str(task/'results.sqlite'),'--output',str(out),'--format',fmt,'--request-json','{}','--repository',str(self.reg.root)]
                result=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                self.assertEqual(policy=='allowed',result.returncode==0,result.stderr.decode()[-500:])
                if policy!='allowed':self.assertFalse(out.exists())

    def test_shared_reference_cannot_downgrade_export_manifest(self):
        import sys
        from svlink_report_export.export_results import license_preflight
        for mode in ('missing','downgrade','missing_table'):
            target=self.root/(mode+'.sqlite')
            import shutil
            shutil.copyfile(self.task/'results.sqlite',target)
            with sqlite3.connect(target) as db:
                if mode=='missing':db.execute("DELETE FROM metadata WHERE key='manifest'")
                elif mode=='missing_table':db.execute('DROP TABLE metadata')
                else:db.execute("UPDATE metadata SET json='{}' WHERE key='manifest'")
            with self.assertRaises(ValueError):license_preflight(target,'summary',self.reg.root)

    def test_missing_and_corrupt_pinned_version(self):
        _,folder,_=self.reg.resolve(self.ref)
        (folder/'details.bin').write_bytes(b'corrupt');self.rejected(self.archive)
        with self.reg.db() as db:db.execute('DELETE FROM pins');db.execute('DELETE FROM packages WHERE digest=?',(self.ref,))
        self.rejected(self.archive)

    def test_licenses_apply_even_to_zero_hit_resources(self):
        for policy in ('local-only','recipe-only'):
            cfg=schema(resource='restricted'+policy.replace('-',''));cfg['license']={'redistribution':policy}
            p=self.root/(policy+'.bed');p.write_text('chr2\t0\t5\tnohits\n');ref=self.reg.import_resource(p,cfg)
            task=self.root/policy;annotate(self.reg,self.input,task,[ref])
            for action in (lambda:export_replay(self.reg,task,self.root/'blocked.zip',self.private,'test'),
                           lambda:portable(self.reg,task,self.root/'blocked.html'),
                           lambda:table_export(task/'results.sqlite',self.root/'blocked.tsv.gz','evidence',registry=self.reg)):
                with self.assertRaises(ValueError):action()


if __name__=='__main__':unittest.main()
