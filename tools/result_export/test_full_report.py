import gzip
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from svlink_report_export.build_full_report import schema, scan_normalized_input, import_resource, finish_indexes, offline_assets


def saved_sites(root, count=1):
    path=root/'input-variants.jsonl.gz'
    with gzip.open(path,'wt') as stream:
        for n in range(1,count+1):
            stream.write(json.dumps(dict(variantKey=f'v{n:09d}',ordinal=n,id=f'sv{n}',assembly='GRCh38',
                chrom='1',start=n,end=n+1,type='DEL',length=2,filter='PASS',
                subEvents=[dict(subEvent='1',chrom='1',start=n,end=n+1,type='DEL')]))+'\n')
    return path


class FullReportTest(unittest.TestCase):
    def test_shared_gene_server_report_does_not_materialize_transcripts(self):
        self.check_shared_gene_report('gene', 'GENCODE', 'gencode')

    def test_private_gene_server_report_uses_resource_id_not_display_label(self):
        self.check_shared_gene_report('private_gene', 'Synthetic gene', 'private_gene')

    def check_shared_gene_report(self, resource_id, label, source_key):
        import argparse,sys
        from unittest.mock import patch
        from svlink_report_export.build_full_report import build
        from svlink_report_export.gene_locus_store import install
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);vcf=root/'input.vcf';vcf.write_text('input checksum fixture')
            saved_sites(root)
            source=root/'source.ecc';source.write_bytes(b'fixture')
            gtf='G\tchr1\tchr1\ts\texon\t1\t100\t.\t+\t.\tgene_id "G"; transcript_id "T";'
            folder,ref=install(source,dict(label=label,assembly='GRCh38',release='fixture'),root/'store',
                               [sys.executable,'-c','print('+repr(gtf)+')'])
            entry=dict(id=resource_id,label=label,category='gene',assembly='GRCh38',release='fixture',path=str(source),locusIndex=str(folder))
            (root/'catalog.json').write_text(json.dumps([entry]))
            (root/'resource-runs.json').write_text(json.dumps([dict(id=resource_id,status='SUCCEEDED',sharedGeneLocus=ref,locusPreparation='shared_index_on_demand')]))
            raw=root/'raw'/resource_id;raw.mkdir(parents=True)
            record=dict(recordKey='r1',recordId='G',resource=label,resourceId=resource_id,geneId='G',geneSymbol='G',referenceCoordinates=dict(chrom='1',start=1,end=100))
            with gzip.open(raw/'records.jsonl.gz','wt') as stream:stream.write(json.dumps(record)+'\n')
            with gzip.open(raw/'hits.tsv.gz','wt') as stream:
                stream.write('variant_key\trecord_key\tsub_event\toverlap_bp\tinput_fraction\treference_fraction\treciprocal_overlap\tmetric_status\ttype_match\tretained\tfilter_reasons\n')
                stream.write('v000000001\tr1\t1\t2\t1\t0.02\t0.02\tcalculated\t1\t1\t\n')
            args=argparse.Namespace(task_id='shared-gene',vcf=vcf,annotation_dir=root,output=root/'export',assembly='GRCh38',resource_root=root,catalog=root/'catalog.json',gencode_gtf=source if resource_id == 'gene' else None,refseq_gtf=None,reference_context_only=False,profile='server')
            with patch.dict('os.environ',{'SVLINK_GENE_LOCUS_ROOT':str(root/'store')}), \
                 patch('svlink_report_export.gene_locus_store.materialize',side_effect=AssertionError('Must be click/export only')), \
                 patch('svlink_report_export.plot_report.build_figures',return_value={}):
                build(args)
            manifest=json.loads((root/'export/data/manifest.json').read_text())
            self.assertEqual({source_key: ref},manifest['sharedGeneLoci'])
            self.assertEqual({},manifest['locusInputs'])
            self.assertEqual('ON_DEMAND',manifest['locusCoverage'][label]['status'])
            self.assertFalse(list((root/'export/data/loci').rglob('*.json')))
            with sqlite3.connect(root/'results.sqlite') as db:
                pinned=json.loads(db.execute("SELECT json FROM metadata WHERE key='manifest'").fetchone()[0])
                self.assertEqual({source_key: ref},pinned['sharedGeneLoci'])

    def test_ordinary_ecc_report_consumes_java_snapshot_without_parsing_source_vcf(self):
        import argparse
        from unittest.mock import patch
        from svlink_report_export.build_full_report import build
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);vcf=root/'input.vcf'
            # Deliberately unreadable as VCF: the report may hash it, never parse it.
            vcf.write_text('original input is only used for its checksum')
            variant=dict(variantKey='v000000001',ordinal=1,id='SV1',assembly='GRCh38',chrom='1',
                         start=100,end=100,type='INS',length=900,quality='42',filter='PASS',af=0,
                         format=None,genotypes=None,subEvents=[dict(subEvent='1',chrom='1',start=100,end=100,type='INS')])
            with gzip.open(root/'input-variants.jsonl.gz','wt') as stream:stream.write(json.dumps(variant)+'\n')
            (root/'catalog.json').write_text(json.dumps([dict(id='known',label='Known',path='unused.ecc',release='r1',assembly='GRCh38',category='known_sv')]))
            (root/'resource-runs.json').write_text(json.dumps([dict(id='known',status='SUCCEEDED_ZERO_HITS')]))
            (root/'dbnsfp.json').write_text(json.dumps(dict(status='FAILED',assembly='GRCh38',error='/internal/path')))
            raw=root/'raw/known';raw.mkdir(parents=True)
            with gzip.open(raw/'records.jsonl.gz','wt'):pass
            with gzip.open(raw/'hits.tsv.gz','wt') as stream:stream.write('variant_key\trecord_key\n')
            args=argparse.Namespace(task_id='ordinary',vcf=vcf,annotation_dir=root,output=root/'export',assembly='GRCh38',resource_root=root,catalog=root/'catalog.json',gencode_gtf=None,refseq_gtf=None,reference_context_only=False,profile='server')
            with patch('svlink_report_export.plot_report.build_figures',return_value={}):build(args)
            with sqlite3.connect(root/'results.sqlite') as db:
                self.assertEqual((100,100,'INS',900,0),db.execute('SELECT start,end,type,length,af FROM variants').fetchone())
                self.assertEqual(variant,json.loads(db.execute('SELECT json FROM variants').fetchone()[0]))
            manifest=json.loads((root/'export/data/manifest.json').read_text())
            self.assertEqual('Java normalized parent/sub-event model',manifest['parser'])
            self.assertFalse(manifest['genotypesIncluded'])
            self.assertEqual('partial', manifest['status'])
            self.assertEqual({'status': 'FAILED', 'assembly': 'GRCh38'}, manifest['referenceContext'])
            self.assertEqual('SUCCEEDED_ZERO_HITS', manifest['resourceRuns'][0]['status'])

    def test_server_profile_defers_only_duplicate_assets(self):
        import argparse
        from unittest.mock import patch
        from svlink_report_export.build_full_report import build
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);vcf=root/'input.vcf'
            vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n1\t100\tSV1\tN\t<DEL>\t.\tPASS\tEND=200;SVTYPE=DEL\n')
            (root/'dbnsfp.json').write_text(json.dumps(dict(status='READY',generation='a'*64)))
            saved_sites(root)
            args=argparse.Namespace(task_id='server',vcf=vcf,annotation_dir=root,output=root/'export',assembly='GRCh38',resource_root=root,catalog=root/'absent',gencode_gtf=None,refseq_gtf=None,reference_context_only=True,profile='server')
            with patch('svlink_report_export.plot_report.build_figures',return_value={}):build(args)
            manifest=json.loads((root/'export/data/manifest.json').read_text())
            self.assertEqual('server_only',manifest['offlineScope'])
            self.assertFalse(manifest['offlineVariantIndexAvailable'])
            self.assertFalse((root/'export/assets/variant-index.js').exists())
            self.assertFalse((root/'text').exists())
            self.assertTrue((root/'results.sqlite').is_file())
            self.assertTrue((root/'export/data/loci-index.json').is_file())
            self.assertNotIn('../text/annotation-hits.tsv.gz',(root/'export/index.html').read_text())

    def test_shared_server_publishes_integer_relations_with_legacy_sql_views(self):
        import argparse,hashlib
        from unittest.mock import patch
        from svlink_report_export.build_full_report import build
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);vcf=root/'input.vcf';vcf.write_text('input checksum fixture')
            variant=dict(variantKey='v1',assembly='GRCh38',ordinal=1,row=1,id='SV1',chrom='1',start=10,end=20,type='DEL',length=11,subEvents=[dict(subEvent='01',chrom='1',start=10,end=20,type='DEL')])
            with gzip.open(root/'input-variants.jsonl.gz','wt') as stream:stream.write(json.dumps(variant)+'\n')
            entry=dict(id='known',label='Known',release='r1',assembly='GRCh38',category='known_sv',packageDigest='a'*64,dataDigest='b'*64,schemaDigest='c'*64,indexDigest='d'*64)
            lock=dict(resultSchemaVersion=4,renderSchemaVersion=2,engine='sdfa-local-java/2',engineProfile='web_public_grch38',inputSha256=hashlib.sha256(vcf.read_bytes()).hexdigest(),normalizedInputSha256=hashlib.sha256((root/'input-variants.jsonl.gz').read_bytes()).hexdigest(),inputRecordCount=1,resources=[entry],filters={})
            (root/'analysis.lock').write_text(json.dumps(lock));(root/'engine-manifest.json').write_text(json.dumps(dict(analysisLock=lock)));(root/'local-resources.json').write_text(json.dumps([entry]))
            run=dict(id='known',status='SUCCEEDED',rawHitCount=2,retainedHitCount=2,matchedRecordCount=1,overlappingVariantCount=1,retainedVariantCount=1)
            (root/'resource-runs.json').write_text(json.dumps([run]));raw=root/'raw/known';raw.mkdir(parents=True)
            record=dict(recordKey='r1',recordId='ID',resourceId='known',resource='Known',sharedRef=dict(packageDigest='a'*64,recordKey='r1'))
            with gzip.open(raw/'records.jsonl.gz','wt') as stream:stream.write(json.dumps(record)+'\n')
            with gzip.open(raw/'hits.tsv.gz','wt') as stream:
                stream.write('variant_key\trecord_key\tsub_event\toverlap_bp\tinput_fraction\treference_fraction\treciprocal_overlap\tmetric_status\ttype_match\tretained\tfilter_reasons\n')
                stream.write('v1\tr1\t01\t11\t1\t1\t1\tcalculated\t1\t1\t\n'*2)
            args=argparse.Namespace(task_id='shared',vcf=vcf,annotation_dir=root,output=root/'export',assembly='GRCh38',resource_root=root,catalog=root/'unused',gencode_gtf=None,refseq_gtf=None,reference_context_only=False,profile='server')
            with patch('svlink_report_export.plot_report.build_figures',return_value={}):build(args)
            with sqlite3.connect(root/'results.sqlite') as db:
                self.assertEqual(2,db.execute('SELECT count(*) FROM hits').fetchone()[0]);self.assertEqual('01',db.execute('SELECT sub_event FROM hits LIMIT 1').fetchone()[0])
                self.assertEqual('view',db.execute("SELECT type FROM sqlite_master WHERE name='hits'").fetchone()[0])
            self.assertEqual('svevi-integer-relations/v2',json.loads((root/'export/data/manifest.json').read_text())['indexSchema'])
            self.assertFalse((root/'objects').exists());self.assertFalse((root/'raw').exists())
            self.assertEqual(2,len(json.loads((root/'export/data/manifest.json').read_text())['intermediateFiles']))

    def test_shared_server_keeps_building_database_and_raw_on_publish_validation_failure(self):
        import argparse,hashlib
        from unittest.mock import patch
        from svlink_report_export.build_full_report import build
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);vcf=root/'input.vcf';vcf.write_text('input checksum fixture')
            variant=dict(variantKey='v1',assembly='GRCh38',ordinal=1,row=1,id='SV1',chrom='1',start=10,end=20,type='DEL',length=11,subEvents=[dict(subEvent='01',chrom='1',start=10,end=20,type='DEL')])
            with gzip.open(root/'input-variants.jsonl.gz','wt') as stream:stream.write(json.dumps(variant)+'\n')
            entry=dict(id='known',label='Known',release='r1',assembly='GRCh38',category='known_sv',packageDigest='a'*64,dataDigest='b'*64,schemaDigest='c'*64,indexDigest='d'*64)
            lock=dict(resultSchemaVersion=4,renderSchemaVersion=2,engine='sdfa-local-java/2',engineProfile='web_public_grch38',inputSha256=hashlib.sha256(vcf.read_bytes()).hexdigest(),normalizedInputSha256=hashlib.sha256((root/'input-variants.jsonl.gz').read_bytes()).hexdigest(),inputRecordCount=1,resources=[entry],filters={})
            (root/'analysis.lock').write_text(json.dumps(lock));(root/'engine-manifest.json').write_text(json.dumps(dict(analysisLock=lock)));(root/'local-resources.json').write_text(json.dumps([entry]))
            (root/'resource-runs.json').write_text(json.dumps([dict(id='known',status='SUCCEEDED',rawHitCount=1,retainedHitCount=1,matchedRecordCount=1,overlappingVariantCount=1,retainedVariantCount=1)]))
            raw=root/'raw/known';raw.mkdir(parents=True)
            record=dict(recordKey='r1',recordId='ID',resourceId='known',resource='Known',sharedRef=dict(packageDigest='a'*64,recordKey='r1'))
            with gzip.open(raw/'records.jsonl.gz','wt') as stream:stream.write(json.dumps(record)+'\n')
            with gzip.open(raw/'hits.tsv.gz','wt') as stream:
                stream.write('variant_key\trecord_key\tsub_event\toverlap_bp\tinput_fraction\treference_fraction\treciprocal_overlap\tmetric_status\ttype_match\tretained\tfilter_reasons\n')
                stream.write('v1\tr1\t01\t11\t1\t1\t1\tcalculated\t1\t1\t\n')
            args=argparse.Namespace(task_id='shared-failing',vcf=vcf,annotation_dir=root,output=root/'export',assembly='GRCh38',resource_root=root,catalog=root/'unused',gencode_gtf=None,refseq_gtf=None,reference_context_only=False,profile='server')
            with patch('svlink_report_export.plot_report.build_figures',return_value={}), patch('svlink_report_export.build_full_report.validate_published_index',side_effect=ValueError('integrity check failed')):
                with self.assertRaisesRegex(ValueError,'integrity'):
                    build(args)
            self.assertFalse((root/'results.sqlite').exists())
            self.assertTrue((root/'results.v3.sqlite.building').exists())
            self.assertTrue((root/'raw').exists())

    def test_reference_context_only_builds_indexed_50k_without_annotation_resources(self):
        import argparse
        from unittest.mock import patch
        from svlink_report_export.build_full_report import build
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            vcf=root/'input.vcf'
            with vcf.open('w') as stream:
                stream.write('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n')
                for n in range(50000): stream.write(f'1\t{n+1}\tsv{n+1}\tN\t<DEL>\t.\tPASS\tEND={n+2};SVTYPE=DEL\n')
            (root/'dbnsfp.json').write_text(json.dumps({'status':'READY','generation':'a'*64}))
            (root/'input-filtering.json').write_text(json.dumps(dict(originalRecords=60000,consideredRecords=50000,
                annotatedRecords=50000,limit=50000,removedByLength=0,skippedByRecordLimit=10000,
                maxSvLengthBp=1000000,lastIncludedSvId='sv50000',order='first_n_then_length_filter')))
            saved_sites(root,50000)
            args=argparse.Namespace(task_id='context',vcf=vcf,annotation_dir=root,output=root/'export',assembly='GRCh38',resource_root=root,catalog=root/'absent.json',gencode_gtf=None,refseq_gtf=None,reference_context_only=True)
            with patch('svlink_report_export.plot_report.build_figures',return_value={}): build(args)
            with sqlite3.connect(root/'results.sqlite') as db:
                self.assertEqual(50000,db.execute('SELECT count(*) FROM variants').fetchone()[0])
                self.assertEqual('sv171',db.execute("SELECT id FROM variants WHERE variant_key='v000000171'").fetchone()[0])
                self.assertEqual(0,db.execute('SELECT count(*) FROM resources').fetchone()[0])
            self.assertTrue((root/'export/index.html').is_file())
            manifest=json.loads((root/'export/data/manifest.json').read_text())
            self.assertEqual('a'*64,manifest['referenceContext']['generation'])
            self.assertEqual('filtered_input',manifest['analysisScope']['status'])
            self.assertEqual(60000,manifest['inputFiltering']['originalRecords'])
            self.assertIn('50,000',manifest['analysisScope']['description'])

    def test_reference_context_uses_normalized_bed_custom_type_and_insertion_point(self):
        import argparse
        from unittest.mock import patch
        from svlink_report_export.build_full_report import build
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);bed=root/'custom.bed'
            bed.write_text('chr1\t99\t180\tsame\tcustom\tINS\nchr1\t199\t300\tsame\tcustom\tDEL\n')
            normalized=[dict(variantKey='v000000001',ordinal=1,id='same',assembly='GRCh38',chrom='chr1',start=100,end=180,type='INS',length=81,subEvents=[dict(subEvent='1',chrom='chr1',start=100,end=100,type='INS')]),dict(variantKey='v000000002',ordinal=2,id='same',assembly='GRCh38',chrom='chr1',start=200,end=300,type='DEL',length=101,subEvents=[dict(subEvent='1',chrom='chr1',start=200,end=300,type='DEL')])]
            with gzip.open(root/'input-variants.jsonl.gz','wt') as stream:
                for value in normalized: stream.write(json.dumps(value)+'\n')
            (root/'dbnsfp.json').write_text(json.dumps({'status':'READY','generation':'a'*64}))
            args=argparse.Namespace(task_id='bed',vcf=bed,annotation_dir=root,output=root/'export',assembly='GRCh38',resource_root=root,catalog=root/'absent',gencode_gtf=None,refseq_gtf=None,reference_context_only=True)
            with patch('svlink_report_export.plot_report.build_figures',return_value={}): build(args)
            with sqlite3.connect(root/'results.sqlite') as db:
                self.assertEqual([('v000000001',100,180,'INS'),('v000000002',200,300,'DEL')],db.execute('SELECT variant_key,start,end,type FROM variants ORDER BY ordinal').fetchall())
                self.assertEqual(normalized[0]['subEvents'],json.loads(db.execute("SELECT json FROM variants WHERE ordinal=1").fetchone()[0])['subEvents'])
            manifest=json.loads((root/'export/data/manifest.json').read_text())
            self.assertEqual('Java normalized parent/sub-event model',manifest['parser'])
            self.assertIn('normalizedInputSha256',manifest)
            self.assertNotIn('analysisLock',manifest)
            self.assertFalse((root/'analysis.lock').exists())

    def test_empty_ordinary_resources_and_unready_reference_context_still_fail(self):
        import argparse
        from svlink_report_export.build_full_report import build
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'catalog.json').write_text('[]');(root/'resource-runs.json').write_text('[]')
            args=argparse.Namespace(task_id='task',vcf=root/'input.vcf',annotation_dir=root,output=root/'export',assembly='GRCh38',resource_root=root,catalog=root/'catalog.json',gencode_gtf=None,refseq_gtf=None,reference_context_only=False)
            with self.assertRaisesRegex(RuntimeError,'No annotation resource'): build(args)
            (root/'dbnsfp.json').write_text('{"status":"RUNNING"}');args.reference_context_only=True
            with self.assertRaisesRegex(ValueError,'READY'): build(args)

    def test_normalized_saved_af_is_reported_in_java_and_replay_summary(self):
        from svlink_report_export.build_full_report import scan_normalized_input,normalized_overview
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'normalized.jsonl.gz'
            with gzip.open(path,'wt') as stream:
                for n,af in enumerate((None,.2),1):
                    stream.write(json.dumps(dict(variantKey='v'+str(n),id='same',ordinal=n,assembly='GRCh38',chrom='chr1',start=10,end=20,type='DEL',length=11,af=af,subEvents=[dict(subEvent='1',chrom='chr1',start=10,end=20,type='DEL')]))+'\n')
            db=sqlite3.connect(':memory:');schema(db)
            overview=scan_normalized_input(db,path,'task','GRCh38')
            self.assertEqual({'Missing':1,'5-50%':1},overview['alleleFrequencyBins'])
            self.assertEqual({'missing':1,'reported':1},overview['alleleFrequencyStatusCounts'])
            self.assertEqual(11,overview['meanLength'])
            self.assertEqual(22,overview['totalLength'])
            self.assertEqual(0,overview['passCount'])
            self.assertEqual(2,overview['unassessedFilterCount'])
            self.assertEqual(overview,normalized_overview(db,'task','GRCh38'))
    def test_zero_count_svg_summary_is_renderable(self):
        from svlink_report_export.plot_report import _fallback_bar
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'zero.svg'
            _fallback_bar({'Unavailable':0},'No sample genotype data',path)
            self.assertIn('<svg',path.read_text())
    def test_duplicate_input_ids_missing_gt_reference_identity_and_offline_chunks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            vcf = root / 'input.vcf'
            vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tA\tB\n1\t100\tsame\tN\t<DEL>\t.\tPASS\tEND=200;SVTYPE=DEL;SVLEN=-100;AF=0\tGT\t0/1\t./.\n1\t130\tsame\tN\t<INS>\t.\tPASS\tEND=131;SVTYPE=INS;SVLEN=900\tGT\t./.\t./.\n')
            db = sqlite3.connect(':memory:')
            schema(db)
            normalized=[dict(variantKey=f'v{n:09d}',ordinal=n,id='same',assembly='GRCh38',chrom='1',
                start=start,end=end,type=kind,length=length,af=af,filter='PASS',
                subEvents=[dict(subEvent='1',chrom='1',start=start,end=end,type=kind)])
                for n,start,end,kind,length,af in [(1,100,200,'DEL',100,0),(2,130,130,'INS',900,None)]]
            path=root/'input-variants.jsonl.gz'
            with gzip.open(path,'wt') as stream:
                for item in normalized:stream.write(json.dumps(item)+'\n')
            overview = scan_normalized_input(db, path, 'task', 'GRCh38')
            self.assertEqual(overview['variantCount'], 2)
            self.assertEqual(overview['totalLength'], 1000)
            self.assertEqual(overview['meanLength'], 500)
            self.assertEqual(overview['passCount'], 2)
            self.assertEqual(overview['sampleCount'], 0)
            self.assertEqual(overview['carrierBins'], {'Not calculable': 2})
            self.assertEqual(db.execute('SELECT length FROM variants WHERE ordinal=2').fetchone()[0], 900)
            self.assertEqual(db.execute('SELECT COUNT(DISTINCT variant_key) FROM variants').fetchone()[0], 2)
            raw = root / 'raw/gene'
            raw.mkdir(parents=True)
            record = {'recordKey': 'gene/aa1234', 'resourceId': 'gene', 'resource': 'GENCODE', 'recordId': 'G.1', 'rawAttributes': 'gene_id "G.1"; gene_name "GENE";', 'referenceCoordinates': {'chrom': 'chr1', 'start': 90, 'end': 220}, 'referenceType': None, 'fields': [{'field': 'feature_type', 'value': 'exon'}]}
            with gzip.open(raw / 'records.jsonl.gz', 'wt') as stream:
                stream.write(json.dumps(record) + '\n')
            with gzip.open(raw / 'hits.tsv.gz', 'wt') as stream:
                stream.write('variant_key\trecord_key\tsub_event\toverlap_bp\tinput_fraction\treference_fraction\treciprocal_overlap\tmetric_status\ttype_match\tretained\tfilter_reasons\n')
                stream.write('v000000001\tgene/aa1234\t0\t101\t1\t0.7\t0.7\tcalculated\t\t1\t\n')
            resource = {'id': 'gene', 'label': 'GENCODE', 'category': 'gene'}
            import_resource(db, root, {'status': 'SUCCEEDED'}, resource)
            genes = finish_indexes(db, overview, [resource])
            self.assertEqual(overview['annotatedVariantCount'], 1)
            self.assertEqual(overview['annotationHitCount'], 1)
            self.assertEqual(genes[0]['symbol'], 'GENE')
            export = root / 'export'
            offline_assets(db, export, genes, [resource])
            self.assertTrue((export / 'assets/variant-index.js').is_file())
            self.assertTrue((export / 'assets/variants/000000.js').is_file())
            self.assertTrue((export / 'assets/annotation-details/gene/aa.js').is_file())
            self.assertNotIn('gene_name', (export / 'assets/variants/000000.js').read_text())
            self.assertIn('GENE', (export / 'assets/annotation-details/gene/aa.js').read_text())


if __name__ == '__main__':
    unittest.main()
