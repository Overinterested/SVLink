import gzip
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from collection_pipeline import entries,fetch,probe,resource_dir,resolved_source,save,seed_download_partial
from collection_normalize import normalize
from resource_inventory import hashes


class Response(io.BytesIO):
    def __init__(self,data,status=200,headers=None):
        super().__init__(data);self.status=status;self.headers=headers or {};self.url='https://example.org/source'


class CollectionTests(unittest.TestCase):
    def test_repeat_tracks_require_official_chrominfo_for_both_assemblies(self):
        from collection_pipeline import dependency_requirements
        for rid in ('repeatmasker','simple_repeat'):
            for row in entries(Path(__file__).with_name('collection-manifest.json')):
                if row['id']==rid:
                    requirement=dependency_requirements(row)
                    self.assertIn('chromInfo.txt.gz',requirement)
                    self.assertIn('/'+('hg19' if row['assembly']=='GRCh37' else 'hg38')+'/',requirement['chromInfo.txt.gz'][0])

    def test_enhancerdb_quoted_header_rows_keep_tissue_occurrences(self):
        metrics,rows=self.adapt('enhancerdb','"chrom"\t"start"\t"end"\t"eid"\t"tissue"\n"chr1"\t"10"\t"20"\t"enh1"\t"K562"\n"chr1"\t"10"\t"20"\t"enh1"\t"Large Intestine"\n')
        self.assertEqual(metrics['records'],2)
        self.assertEqual([r[4] for r in rows],['enh1','enh1'])
        self.assertEqual(rows[0][1:4],['chr1','11','20'])
        self.assertEqual(json.loads(rows[1][5])['tissue'],'Large Intestine')

    def test_downloaded_only_plan_does_not_write_or_include_unresolved_sources(self):
        script=Path(__file__).with_name('collection_pipeline.py')
        for rid in ('encode_blacklist','dgv'):
            row=next(r for r in entries(Path(__file__).with_name('collection-manifest.json')) if r['id']==rid and r['assembly']=='GRCh37')
            directory=resource_dir(self.root,row);directory.mkdir(parents=True)
            save(directory/'latest-download.json',dict(manifest='plan-does-not-read-this'))
        proc=subprocess.run([sys.executable,str(script),'convert','--root',str(self.root),'--profiles','all','--assemblies','GRCh37','--downloaded-only','--plan'],capture_output=True,text=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertIn('ready=1 ',proc.stdout)
        self.assertIn('dgv@GRCh37@main COORDINATES_UNRESOLVED',proc.stdout)
        self.assertIn('[PLAN] encode_blacklist@GRCh37@main',proc.stdout)
        self.assertFalse((self.root/'management').exists())

    def test_downloaded_batch_reuses_success_and_records_bad_source_separately(self):
        rows=[r for r in entries(Path(__file__).with_name('collection-manifest.json')) if r['id']=='encode_blacklist']
        for row in rows:
            directory=resource_dir(self.root,row);directory.mkdir(parents=True)
            source=directory/'source';source.write_text('source');digest=hashes(source,{},'all')
            save(directory/'source.json',dict(resourceId=row['id'],assembly=row['assembly'],release=row['release'],source=dict(path=str(source),sha256=digest['sha256']),dependencies={}))
            save(directory/'latest-download.json',dict(manifest=str(directory/'source.json')))
            output=directory/'old.ecc';output.write_text('old output');out_digest=hashes(output,{},'all')
            save(directory/'build.json',dict(source=dict(sha256=digest['sha256']),files={'old.ecc':dict(path=str(output),sha256=out_digest['sha256'])}))
            save(directory/'latest-build.json',dict(manifest=str(directory/'build.json')))
            if row['assembly']=='GRCh38':source.write_text('changed')
        script=Path(__file__).with_name('collection_pipeline.py')
        proc=subprocess.run([sys.executable,str(script),'convert','--root',str(self.root),'--only','encode_blacklist','--downloaded-only','--run'],capture_output=True,text=True)
        self.assertEqual(proc.returncode,1)
        summaries=list((self.root/'management/conversion-batches').glob('*.json'))
        self.assertEqual(len(summaries),1)
        state=json.loads(summaries[0].read_text())
        self.assertEqual(state['status'],'COMPLETED_WITH_ERRORS')
        self.assertEqual(sorted(r['status'] for r in state['results']),['FAILED','SKIPPED_EXISTING'])
        self.assertIn('[BATCH_FINISHED]',proc.stdout)
        self.assertFalse(list(self.root.rglob('operations')))

    def test_offline_asset_tamper_is_rejected_before_copy(self):
        from collection_pipeline import local_asset
        asset=self.root/'assets';asset.mkdir()
        source=asset/'file.gz';source.write_bytes(b'original');digest=hashes(source,{},'all')
        save(asset/'assets.json',dict(files={'GRCh38/file.gz':dict(file='file.gz',bytes=8,md5=digest['md5'],sha256=digest['sha256'],sourceUrl='https://example.org/file.gz')}))
        source.write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError,'checksum mismatch'):
            local_asset(asset,dict(assembly='GRCh38'),'file.gz',self.root/'copy.gz')
        self.assertFalse((self.root/'copy.gz').exists())

    def test_dependency_overlay_is_bound_to_unchanged_source(self):
        row=dict(id='fixture',assembly='GRCh37',release='v1',key='fixture@GRCh37@main')
        source=self.root/'source';source.write_text('source');digest=hashes(source,{},'all')
        save(self.root/'source.json',dict(resourceId='fixture',assembly='GRCh37',release='v1',source=dict(path=str(source),sha256=digest['sha256']),dependencies={}))
        save(self.root/'latest-download.json',dict(manifest=str(self.root/'source.json')))
        supplement=self.root/'extra.json';save(supplement,dict(sourceSha256='wrong',dependencies={'chromInfo.txt.gz':{'path':'wrong'}}))
        save(self.root/'latest-dependencies.json',dict(manifest=str(supplement)))
        self.assertEqual(resolved_source(row,self.root)[1]['dependencies'],{})
        save(supplement,dict(sourceSha256=digest['sha256'],dependencies={'chromInfo.txt.gz':{'path':'bound'}}))
        self.assertEqual(resolved_source(row,self.root)[1]['dependencies']['chromInfo.txt.gz']['path'],'bound')

    def test_conversion_missing_patch_dependency_never_opens_network(self):
        from collection_pipeline import convert_worker
        row=next(r for r in entries(Path(__file__).with_name('collection-manifest.json')) if r['id']=='gap' and r['assembly']=='GRCh37')
        directory=self.root/'gap';directory.mkdir()
        source=directory/'gap.txt';source.write_text('0\tchr1\t0\t10\n')
        digest=hashes(source,{},'all')
        save(directory/'source.json',dict(resourceId=row['id'],assembly=row['assembly'],release=row['release'],source=dict(path=str(source),sha256=digest['sha256']),dependencies={}))
        save(directory/'latest-download.json',dict(manifest=str(directory/'source.json')))
        stage=self.root/'offline-stage';stage.mkdir()
        with patch('collection_pipeline.fetch',side_effect=AssertionError('Conversion must never download')),patch('collection_pipeline.compile_runtime',return_value='fixture'):
            with self.assertRaisesRegex(ValueError,'prepare-dependencies'):
                convert_worker(row,directory,stage)

    def test_ncbi_absolute_checksum_path_accepts_exact_basename_only(self):
        from collection_pipeline import checksum_md5
        value='63790950888a6239cfe165c7a98a09e3  /netmnt/private/vcf_GRCh37/clinvar_20261004.vcf.gz\n'
        self.assertEqual(checksum_md5(value,'clinvar_20261004.vcf.gz'),'63790950888a6239cfe165c7a98a09e3')
        with self.assertRaises(ValueError):checksum_md5(value,'other.vcf.gz')
        with self.assertRaises(ValueError):checksum_md5(value+'0'*32+'  clinvar_20261004.vcf.gz\n','clinvar_20261004.vcf.gz')

    def test_download_429_honors_retry_after_and_keeps_evidence(self):
        error=HTTPError('https://example.org/data',429,'limit',{'Retry-After':'75'},None)
        with patch('collection_pipeline.request',side_effect=[error,Response(b'ok\n',200,{'Content-Length':'3'})]),patch('collection_pipeline.time.sleep') as sleep:
            result=fetch('https://example.org/data',self.root/'data.tsv')
        sleep.assert_called_once_with(75)
        self.assertEqual(result['http']['attemptHistory'][0]['httpStatus'],429)
        self.assertEqual(result['http']['attemptHistory'][0]['retryAfterSeconds'],75)

    def test_probe_retries_transient_timeout_in_each_round(self):
        from urllib.error import URLError
        calls=[Response(b'',200),URLError('timed out'),Response(b'abc',200),Response(b'',200),Response(b'abc',200)]
        with patch('collection_pipeline.request',side_effect=calls),patch('collection_pipeline.time.sleep'):
            result=probe('https://example.org/data','text',2)
        self.assertEqual(result['status'],'PASSED')
        self.assertEqual(len(result['rounds'][0]['retryEvidence']),1)

    def test_official_chrominfo_supplements_patch_dictionary_without_inventing_names(self):
        supplement=self.root/'chromInfo.txt.gz'
        with gzip.open(supplement,'wt') as f:f.write('chr10_jh591181_fix\t2281126\t/gbdb/hg19.2bit\n')
        stage=self.root/'supplement-test';stage.mkdir()
        source=stage/'gap.tsv';source.write_text('0\tchr10_jh591181_fix\t0\t10\n')
        row=dict(adapter='ucsc_gap',assembly='GRCh37',coordinates='0-based-half-open')
        metrics=normalize(row,source,stage,self.dictionary,chrom_info=supplement)
        self.assertEqual(metrics['records'],1)
        self.assertIn('chr10_jh591181_fix',(stage/'normalized.tsv').read_text())

    def test_missing_download_records_prerequisite_skip_without_starting_worker(self):
        script=Path(__file__).with_name('collection_pipeline.py')
        proc=subprocess.run([sys.executable,str(script),'convert','--root',str(self.root),'--only','clinvar_sv','--assemblies','GRCh37','--run'],capture_output=True,text=True)
        self.assertEqual(proc.returncode,1)
        self.assertIn('[SKIPPED_MISSING_DOWNLOAD]',proc.stdout)
        self.assertNotIn('No such file or directory',proc.stderr)
        states=list(self.root.rglob('prerequisites/*.json'))
        self.assertEqual(len(states),1)
        self.assertEqual(json.loads(states[0].read_text())['status'],'SKIPPED_MISSING_DOWNLOAD')

    def test_reference_case_aliases_preserve_source_and_exact_patch_version(self):
        self.dictionary.write_text('chrX\t100000\nchr10_JH591181_fix\t100000\n')
        metrics,rows=self.adapt('bed','chrx\t0\t10\tx\nchr10_jh591181_fix\t20\t30\tpatch\n')
        self.assertEqual([r[1] for r in rows],['chrX','chr10_JH591181_fix'])
        self.assertEqual(json.loads(rows[0][5])['sourceContig'],'chrx')
        self.assertEqual(metrics['contigAliasRecords'],2)
        self.assertEqual(len(metrics['contigAliases']),2)
        with self.assertRaises(ValueError):self.adapt('bed','chr10_JH591181v2_fix\t0\t10\tx\n')

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve()
        self.dictionary=self.root/'chrom.sizes';self.dictionary.write_text('chr1\t100000\nchr2\t100000\nchrX\t100000\n')
    def tearDown(self):self.tmp.cleanup()
    def adapt(self,adapter,data,**options):
        stage=self.root/('stage-'+str(len(list(self.root.iterdir()))));stage.mkdir()
        source=stage/'source.tsv';source.write_text(data)
        row=dict(adapter=adapter,assembly='GRCh37',coordinates='0-based-half-open',**options)
        metrics=normalize(row,source,stage,self.dictionary)
        return metrics,[line.split('\t') for line in (stage/'normalized.tsv').read_text().splitlines()]

    def test_plan_has_two_assemblies_native_distinctions_and_blocked_pgg(self):
        rows=entries(Path(__file__).with_name('collection-manifest.json'))
        self.assertEqual(len(rows),len({r['key'] for r in rows}))
        self.assertTrue(any(r['id']=='pgg_sv' and r.get('blockedReason') for r in rows))
        self.assertTrue(any(r['assembly']=='GRCh37' and 'v44lift37' in r['release'] for r in rows))
        self.assertFalse(any('hg19.bed' in r['url'] and 'recurrent' in r['url'] for r in rows))
        self.assertTrue(all(r['id'] not in ('dbsnp','dbnsfp') for r in rows))

    def test_bed_zero_conversion_preserves_all_source_columns(self):
        metrics,rows=self.adapt('bed','chr2\t0\t10\trefA\t0\nchr1\t10\t20\trefA\t0\n')
        self.assertEqual(rows[0][2:5],['1','10','refA'])
        self.assertEqual(metrics['records'],2)
        self.assertEqual(json.loads(rows[0][5])['sourceColumns'][-1],'0')

    def test_ucsc_bin_and_repeat_columns_are_not_misinterpreted(self):
        metrics,rows=self.adapt('ucsc_rmsk','0\t1\t2\t3\t4\tchr1\t0\t20\t0\t+\tAlu\tSINE\tAlu\n')
        self.assertEqual(rows[0][1:5],['chr1','1','20','Alu'])
        self.assertEqual(json.loads(rows[0][5])['repeatFamily'],'Alu')

    def test_vcf_anchor_multiallelic_af_text_and_missing_are_preserved(self):
        metrics,rows=self.adapt('vcf_sv','#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n1\t10\tx\tN\t<INS>,<DEL>\t.\tPASS\tSVTYPE=INS,DEL;END=10,40;SVLEN=50,-31;AF=0,0.1\n1\t12\tsnp\tA\tG\t.\tPASS\t.\n')
        self.assertEqual(metrics['records'],2);self.assertEqual(metrics['droppedRecords'],1)
        self.assertEqual(rows[0][2:4],['10','10'])
        self.assertEqual(rows[1][2:4],['10','40'])
        self.assertEqual(json.loads(rows[1][5])['AF'],'0,0.1')
        self.assertNotIn('AN',json.loads(rows[1][5]))

    def test_clingen_and_gtf_and_pgg_exact_attributes(self):
        metrics,rows=self.adapt('clingen','#GRCh37\n#Gene Symbol\tGene ID\tGenomic Location\tHaploinsufficiency Score\nABC\t1\tchr1:5-10\t30\n')
        self.assertEqual(json.loads(rows[0][5])['Haploinsufficiency Score'],'30')
        metrics,rows=self.adapt('gtf','chr1\tsource\texon\t1\t10\t.\t-\t0\tgene_id "G"; transcript_id "T"; tag "one"; tag "two";\n')
        self.assertEqual(json.loads(rows[0][5])['tag'],['one','two'])
        self.assertEqual(json.loads(rows[0][5])['frame'],'0')
        metrics,rows=self.adapt('pgg_tsv','svId\tchr\tstart\tend\tsvType\tfreq_Han\nPGG1\tchr1\t5\t8\tINS\t0\n')
        self.assertEqual(rows[0][2:4],['6','6'])
        self.assertEqual(json.loads(rows[0][5])['reportedSourceEnd'],8)
        self.assertEqual(json.loads(rows[0][5])['freq_Han'],'0')

    def test_lookup_tables_have_no_fabricated_locus(self):
        metrics,rows=self.adapt('lookup_tsv','hgnc_id\tsymbol\nHGNC:1\tABC\n',keyColumns=['hgnc_id'])
        self.assertEqual(len(rows[0]),3)
        self.assertEqual(json.loads(rows[0][0]),['HGNC:1'])
        self.assertEqual(metrics['maxAttributesPerRecord'],2)

    def test_gencc_quoted_tabs_and_multiline_notes_keep_one_submission(self):
        metrics,rows=self.adapt('lookup_tsv','sgc_id\tversion_number\tnote\nSGC-1\t1\t"first\tpart\nsecond part"\nSGC-2\t2\tplain\n',keyColumns=['sgc_id','version_number'])
        self.assertEqual(metrics['records'],2)
        self.assertEqual(json.loads(rows[0][2])['note'],'first\tpart\nsecond part')

    def test_invalid_contig_boundary_or_row_width_prevents_publication(self):
        for data in ('unknown\t0\t10\tx\n','chr1\t0\t100001\tx\n','chr1\t9\t8\tx\n'):
            with self.assertRaises(ValueError):self.adapt('bed',data)
        with self.assertRaises(ValueError):self.adapt('lookup_tsv','id\tvalue\nx\n',keyColumns=['id'])

    def test_exact_coordinate_quarantine_preserves_original_and_rejects_changed_record(self):
        rule={'bad':dict(contig='chr1',start=99991,end=100010,reason='confirmed source overflow')}
        metrics,rows=self.adapt('bed_header','chrom\tstart\tend\tname\nchr1\t0\t10\tok\nchr1\t99990\t100010\tbad\n',
                                coordinateExclusions=rule)
        self.assertEqual(metrics['records'],1)
        self.assertEqual(metrics['droppedRecords'],1)
        self.assertEqual(metrics['excludedReasons']['explicit-source-coordinate-exclusion'],1)
        self.assertEqual(rows[0][4],'ok')
        with self.assertRaisesRegex(ValueError,'exclusion differs'):
            self.adapt('bed_header','chrom\tstart\tend\tname\nchr1\t99989\t100010\tbad\n',coordinateExclusions=rule)

    def test_explicit_obsolete_contig_exclusions_are_accounted_without_hiding_unknowns(self):
        metrics,rows=self.adapt('bed','chr1\t0\t10\tx\nold_patch\t0\t100\ty\n',excludedContigs={'old_patch':'absent from fixed target assembly report'})
        self.assertEqual(metrics['inputRecords'],2);self.assertEqual(metrics['records'],1);self.assertEqual(metrics['droppedRecords'],1)
        self.assertEqual(metrics['excludedReasons']['explicit-excluded-contig'],1)

    def test_probe_rejects_html_even_with_http_200(self):
        with patch('collection_pipeline.request',side_effect=lambda *a,**kw:Response(b'<!doctype html><html>login</html>',200)),patch('collection_pipeline.time.sleep'):
            result=probe('https://example.org/file.gz','gzip',2)
        self.assertEqual(result['status'],'FAILED')
        self.assertTrue(all('web/error' in c['error'] for c in result['rounds']))

    def test_fetch_http200_restarts_partial_instead_of_appending(self):
        target=self.root/'x.tsv';target.with_name('x.tsv.part').write_bytes(b'old data')
        save(target.with_name('x.tsv.transfer.json'),dict(url='https://example.org/x.tsv',validator='"v1"'))
        with patch('collection_pipeline.request',return_value=Response(b'new\n',200,{'Content-Length':'4','ETag':'"v2"'})):
            result=fetch('https://example.org/x.tsv',target)
        self.assertEqual(target.read_bytes(),b'new\n');self.assertEqual(result['bytes'],4)

    def test_short_response_resumes_instead_of_discarding_bytes(self):
        responses=[Response(b'abc',200,{'Content-Length':'6','ETag':'"v1"'}),
                   Response(b'def',206,{'Content-Range':'bytes 3-5/6','Content-Length':'3','ETag':'"v1"'})]
        with patch('collection_pipeline.request',side_effect=responses) as request,patch('collection_pipeline.time.sleep'):
            fetch('https://example.org/file',self.root/'file')
        self.assertEqual((self.root/'file').read_bytes(),b'abcdef')
        self.assertEqual(request.call_args_list[1].kwargs['headers'],{'Range':'bytes=3-','If-Range':'"v1"'})

    def test_resume_failed_generation_copies_partial_without_modifying_history(self):
        row=dict(key='x@GRCh37@main',url='https://example.org/file',filename='file')
        directory=self.root/'resource'
        old=directory/'downloads/0001';old.mkdir(parents=True)
        save(old/'plan.json',row)
        (old/'file.part').write_bytes(b'abc')
        save(old/'file.transfer.json',dict(url=row['url'],validator='"v1"',contentLength=6))
        stage=directory/'downloads/0002';stage.mkdir()
        seed_download_partial(row,directory,stage)
        self.assertEqual((stage/'file.part').read_bytes(),b'abc')
        (stage/'file.part').write_bytes(b'abcdef')
        self.assertEqual((old/'file.part').read_bytes(),b'abc')
        self.assertTrue((stage/'resumed-from.json').is_file())

    def test_bad_expected_checksum_never_publishes(self):
        with patch('collection_pipeline.request',side_effect=lambda *a,**kw:Response(b'data',200,{'Content-Length':'4'})),patch('collection_pipeline.time.sleep'):
            with self.assertRaises(ValueError):fetch('https://example.org/x.tsv',self.root/'x.tsv',expected={'md5':'0'*32})
        self.assertFalse((self.root/'x.tsv').exists());self.assertTrue((self.root/'x.tsv.part').exists())

    def test_source_hash_binding_catches_change(self):
        row=dict(id='fixture',assembly='GRCh37',release='v1');directory=self.root/'resource';directory.mkdir()
        source=self.root/'source.txt';source.write_text('first')
        digest=hashes(source,{},'all')
        save(directory/'manifest.json',dict(resourceId='fixture',assembly='GRCh37',release='v1',source=dict(path=str(source),sha256=digest['sha256'])))
        save(directory/'latest-download.json',dict(manifest=str(directory/'manifest.json')))
        resolved_source(row,directory);source.write_text('changed')
        with self.assertRaises(ValueError):resolved_source(row,directory)


if __name__=='__main__':unittest.main()
