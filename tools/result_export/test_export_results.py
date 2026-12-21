import csv
import gzip
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from svlink_report_export.build_full_report import schema


class ExportTest(unittest.TestCase):
    def test_html_subset_summary_uses_saved_filter_quality_and_frequency(self):
        import zipfile
        from svlink_report_export.build_full_report import normalized_overview
        from svlink_report_export.export_results import export_html
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);database=root/'results.sqlite'
            with sqlite3.connect(database) as db:
                schema(db)
                for n,state in enumerate(('PASS','.', 'q10;LowQual'),1):
                    value=dict(variantKey=f'v{n}',id=f'sv{n}',chrom='1',start=100,end=200,
                               type='DEL',length=101,filter=state,quality='60' if n==1 else None,af=0 if n==1 else None)
                    db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               (f'v{n}',n,n,f'sv{n}','1',100,200,'DEL',101,value['af'],None,json.dumps(value)))
                expected=normalized_overview(db,'export','Not configured')
                db.execute('INSERT INTO metadata VALUES(?,?)', ('manifest', json.dumps({
                    'status': 'partial', 'referenceContext': {'status': 'FAILED', 'assembly': 'GRCh38'}
                })))
            archive=export_html(database,root/'output',dict(filters={}))
            with zipfile.ZipFile(archive) as package:
                actual=json.loads(package.read('data/overview.json'))
                manifest = json.loads(package.read('data/manifest.json'))
                self.assertEqual('partial', manifest['status'])
                self.assertEqual('FAILED', manifest['referenceContext']['status'])
                for field in ('variantCount','totalLength','meanLength','passCount','filteredCount',
                              'unassessedFilterCount','qualityCounts','alleleFrequencyBins','carrierBins','filterCounts'):
                    self.assertEqual(expected[field],actual[field],field)

    def test_shared_gene_models_are_materialized_only_for_portable_download(self):
        import sys,zipfile
        from unittest.mock import patch
        from svlink_report_export.gene_locus_store import install
        from svlink_report_export.export_results import export_html
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source.ecc';source.write_bytes(b'fixture')
            lines=[]
            for gid in ('G','OTHER'):
                for start,end in ((90,120),(200,220)):
                    gtf=f'chr1\ts\texon\t{start}\t{end}\t.\t+\t.\tgene_id "{gid}"; transcript_id "T{gid}"; gene_name "{gid}";'
                    lines.append(f'{gid}\tchr1\t{gtf}')
            lines.append('G\tchr2\tchr2\ts\texon\t500\t600\t.\t+\t.\tgene_id "G"; transcript_id "T2";')
            command=[sys.executable,'-c','print('+repr('\n'.join(lines))+')']
            store=root/'store'
            folder,ref=install(source,dict(label='GENCODE',assembly='GRCh38',release='fixture'),store,command)
            database=root/'results.sqlite'
            with sqlite3.connect(database) as db:
                schema(db)
                v=dict(variantKey='v1',id='SV1',chrom='1',start=100,end=110,type='DEL',length=11)
                db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('v1',1,1,'SV1','1',100,110,'DEL',11,None,None,json.dumps(v)))
                db.execute('INSERT INTO resources VALUES(?,?)',('gene',json.dumps(dict(id='gene',label='GENCODE',category='gene'))))
                r=dict(recordKey='r1',recordId='G',resource='GENCODE',resourceId='gene',geneId='G',geneSymbol='G',referenceCoordinates=dict(chrom='1',start=90,end=220))
                db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',('r1','gene','GENCODE','G',json.dumps(r)))
                db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',('v1','r1','0',11,1,1,1,'calculated',None,1,''))
                db.execute('INSERT INTO metadata VALUES(?,?)',('manifest',json.dumps({'sharedGeneLoci':{'gencode':ref}})))
            stamp=(folder/'loci.sqlite').stat().st_mtime_ns
            self.assertFalse((root/'export/data/loci/gencode/G.json').exists())
            with patch.dict('os.environ',{'SVLINK_GENE_LOCUS_ROOT':str(store)}):
                archive=export_html(database,root/'requested',dict(filters={}))
            with zipfile.ZipFile(archive) as package:
                wrapper=package.read('assets/loci/gencode/G.js').decode()
                self.assertIn('"start":200',wrapper)
                self.assertNotIn('"chrom":"chr2"',wrapper)
                self.assertFalse(any('/OTHER.' in name for name in package.namelist()))
                manifest=json.loads(package.read('data/manifest.json'))
                self.assertEqual(1,manifest['locusSources']['GENCODE'])
            self.assertEqual(stamp,(folder/'loci.sqlite').stat().st_mtime_ns)

    def test_read_connections_close_on_success_and_error(self):
        from svlink_report_export.export_results import connect
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'results.sqlite'
            sqlite3.connect(path).close()
            with connect(path) as db:
                self.assertEqual(1,db.execute('SELECT 1').fetchone()[0])
            with self.assertRaises(sqlite3.ProgrammingError):db.execute('SELECT 1')
            with self.assertRaisesRegex(RuntimeError,'failed'):
                with connect(path) as db:raise RuntimeError('failed')
            with self.assertRaises(sqlite3.ProgrammingError):db.execute('SELECT 1')

    def test_server_locus_json_materializes_in_requested_html_export(self):
        from svlink_report_export.export_results import export_html
        from svlink_report_export.build_report import write_locus_assets
        from svlink_report_export.locus import load_gtf
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);database=root/'results.sqlite'
            with sqlite3.connect(database) as db:
                schema(db)
                v=dict(variantKey='v1',id='SV1',chrom='1',start=100,end=200,type='DEL',length=101)
                db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('v1',1,1,'SV1','1',100,200,'DEL',101,None,None,json.dumps(v)))
                db.execute('INSERT INTO resources VALUES(?,?)',('gene',json.dumps(dict(id='gene',label='GENCODE',category='gene'))))
                r=dict(recordKey='r1',recordId='G',resource='GENCODE',resourceId='gene',geneId='G',geneSymbol='GENE',referenceCoordinates=dict(chrom='1',start=90,end=220))
                db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',('r1','gene','GENCODE','G',json.dumps(r)))
                db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',('v1','r1','0',101,1,1,1,'calculated',None,1,''))
                db.execute("INSERT INTO variants(variant_key,ordinal,chrom,type,length,json) VALUES('v2',2,'2','DEL',10,'{\"variantKey\":\"v2\",\"chrom\":\"2\",\"type\":\"DEL\",\"length\":10}')")
            export=root/'export';(export/'data').mkdir(parents=True);(export/'assets').mkdir()
            gtf=root/'source.gtf';gtf.write_text('1\ts\texon\t90\t220\t.\t+\t.\tgene_id "G"; transcript_id "T"; gene_name "GENE";\n')
            write_locus_assets(dict(genes=[dict(id='G',symbol='GENE')],manifest={}),export,{'GENCODE':load_gtf(gtf)},portable_assets=False)
            self.assertFalse((export/'assets/loci/gencode/G.js').exists())
            expected=json.loads((export/'data/loci/gencode/G.json').read_text())
            archive=export_html(database,root/'requested',dict(filters={},variantKeys=['v1']))
            with zipfile.ZipFile(archive) as package:
                names=package.namelist()
                overview=json.loads(package.read(next(name for name in names if name.endswith('data/overview.json'))))
                self.assertEqual(1,overview['variantCount'])
                model=next(name for name in names if name.endswith('assets/loci/gencode/G.js'))
                wrapper=package.read(model).decode()
                self.assertIn(json.dumps(expected,separators=(',',':')),wrapper)
                self.assertIn('GENCODE|G',package.read(next(name for name in names if name.endswith('assets/loci-index.js'))).decode())

    def test_gzip_attributes_keep_source_order_duplicate_values_missing_and_all_hits(self):
        from svlink_report_export.export_results import export_table
        from object_store import ObjectWriter, compact_record
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / 'results.sqlite'
            with sqlite3.connect(database) as db, ObjectWriter(root) as objects:
                schema(db)
                db.execute('INSERT INTO resources VALUES(?,?)', ('gnomad_sv', json.dumps({'label': 'gnomAD'})))
                for i in range(1, 4):
                    v = dict(variantKey='v'+str(i), id='duplicate', chrom=str(i), start=10, end=20, type='DEL', length=11)
                    db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               (v['variantKey'], i, i, v['id'], str(i), 10, 20, 'DEL', 11, None, None, json.dumps(v)))
                for i, af in reversed(list(enumerate(['0.1', '0.3', '0.3', None, 0, '0.1,0.2', 'a|b\\c\tq\nr'], 1))):
                    record = dict(recordKey='r'+str(i), sourceEccRow=i, recordId='ref'+str(i), resourceId='gnomad_sv',
                                  parsedAttributes={'AF': af}, referenceCoordinates=dict(chrom='1', start=i, end=i+1))
                    compact = compact_record(record, objects.put(record))
                    db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)', (record['recordKey'], 'gnomad_sv', 'gnomAD', record['recordId'], json.dumps(compact)))
                    for sub in ('0', '1'):
                        db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)', ('v1', record['recordKey'], sub, 1, 1, 1, 1, 'calculated', 1, int(i != 7), ''))
                db.commit()
            request = {'columns': ['variantKey', 'id'], 'filters': {'chrom': '1'}, 'annotationColumns': [
                {'resourceId': 'gnomad_sv', 'attribute': 'ID'}, {'resourceId': 'gnomad_sv', 'attribute': 'AF'}]}
            path = export_table(database, root/'out', 'tsv.gz', request)
            self.assertEqual(path.name, 'variants.tsv.gz')
            with gzip.open(path, 'rt') as stream:
                rows = list(csv.reader(stream, delimiter='\t'))
            self.assertEqual(rows[0], ['Input record key', 'SV ID', 'gnomAD@ID', 'gnomAD@AF'])
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1][2], 'ref1,ref2,ref3,ref4,ref5,ref6')
            self.assertEqual(rows[1][3], '0.1,0.3,0.3,.,0,0.1\\,0.2')
            request.update(separator='|', filters={})
            path = export_table(database, root/'custom', 'tsv.gz', request)
            with gzip.open(path, 'rt') as stream:
                rows = list(csv.reader(stream, delimiter='\t'))
            self.assertEqual(rows[1][3], '0.1|0.3|0.3|.|0|0.1,0.2')
            self.assertEqual(rows[2][2:], ['.', '.'])
            self.assertEqual(rows[3][2:], ['.', '.'])
            self.assertFalse((root/'out'/'tsv.gz.partial').exists())

    def test_attribute_validation_and_list_escaping(self):
        from svlink_report_export.annotation_export import list_token, separator_value
        for value in ('', '\t', '\n', '\\', '123456789'):
            with self.assertRaises(ValueError):
                separator_value({'separator': value})
        self.assertEqual(list_token('a|b\\c\tq\nr', '|'), 'a\\|b\\\\c\\tq\\nr')
        self.assertEqual(list_token(0, ','), '0')
        self.assertEqual(list_token(False, ','), 'false')

    def test_filtered_stream_keeps_all_rows_and_selected_columns(self):
        from svlink_report_export.export_results import export_table
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / 'results.sqlite'
            db = sqlite3.connect(database)
            schema(db)
            for i in range(1, 1101):
                value = {'variantKey': 'v%09d' % i, 'id': 'duplicate', 'chrom': '1', 'start': i,
                         'end': i + 10, 'type': 'DEL', 'length': 11, 'af': None if i % 2 else 0}
                db.execute('INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                           (value['variantKey'], i, i, 'duplicate', '1', i, i+10, 'DEL', 11,
                            value['af'], None, json.dumps(value)))
            db.commit()
            db.close()
            path = export_table(database, root / 'out', 'tsv', {'filters': {'afMissing': True}, 'columns': ['variantKey', 'id', 'af']})
            with path.open() as stream:
                rows = list(csv.reader(stream, delimiter='\t'))
            self.assertEqual(rows[0], ['Input record key', 'SV ID', 'Input AF'])
            self.assertEqual(len(rows), 551)
            self.assertEqual(rows[-1][0], 'v000001099')

    def test_export_threshold_override_uses_candidate_links_like_web_queries(self):
        from svlink_report_export.export_results import filter_sql
        with sqlite3.connect(':memory:') as db:
            schema(db);db.execute("INSERT INTO variants(variant_key,json) VALUES('v1','{}')")
            db.execute("INSERT INTO resources VALUES('known','{\"category\":\"known_sv\"}')")
            db.execute("INSERT INTO reference_records VALUES('r','known','Known','id','{}')")
            db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',('v1','r','1',50,.5,.5,.5,'calculated',1,0,'old_threshold'))
            for filters,expected in [({'resource':'known'},0),({'resource':'KNOWN','minOverlapBp':25},1),({'minOverlapBp':100},0),({'requireTypeMatch':False},1)]:
                condition,values=filter_sql(filters);self.assertEqual(expected,db.execute('SELECT count(*) FROM variants v'+condition,values).fetchone()[0])
            for annotated,expected in [(False,1),(True,0)]:
                condition,values=filter_sql({'annotatedOnly':annotated})
                self.assertEqual(expected,db.execute('SELECT count(*) FROM variants v'+condition,values).fetchone()[0])

    def test_association_export_preserves_duplicate_occurrences_and_filtered_links(self):
        from svlink_report_export.export_results import export_table
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);database=root/'results.sqlite'
            with sqlite3.connect(database) as db:
                schema(db);db.execute("INSERT INTO variants(variant_key,ordinal,json) VALUES('v1',1,'{}')")
                db.execute("INSERT INTO reference_records VALUES('r','g','GWAS','rs1',?)",(json.dumps(dict(recordKey='r',recordId='rs1',resourceId='g',parsedAttributes={'study':'S'})),))
                for retained in (1,1,0):db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',('v1','r','01',1,.5,1,.5,'calculated',None,retained,'' if retained else 'excluded'))
            path=export_table(database,root/'all','tsv.gz',dict(mode='associations',includeFiltered=True,includeAttributes=True))
            with gzip.open(path,'rt') as stream:rows=list(csv.DictReader(stream,delimiter='\t'))
            self.assertEqual(3,len(rows));self.assertEqual(['01']*3,[r['subEvent'] for r in rows]);self.assertEqual('S',json.loads(rows[0]['referenceAttributes'])['parsedAttributes']['study'])
            path=export_table(database,root/'retained','jsonl',dict(mode='associations'))
            self.assertEqual(2,len(path.read_text().splitlines()))
            with sqlite3.connect(database) as db:
                db.execute("INSERT INTO variants(variant_key,ordinal,json) VALUES('v2',2,'{}')")
                db.execute("INSERT INTO hits VALUES('v2','r','0',1,1,1,1,'calculated',1,1,'')")
            path=export_table(database,root/'selected','jsonl',dict(mode='associations',variantKeys=['v2','v2']))
            selected=[json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(['v2'],[row['variantKey'] for row in selected])
            path=export_table(database,root/'empty','jsonl',dict(mode='associations',variantKeys=[]))
            self.assertEqual('',path.read_text())
            with self.assertRaisesRegex(ValueError,'do not belong'):
                export_table(database,root/'unknown','jsonl',dict(mode='associations',variantKeys=['unknown']))
            with self.assertRaisesRegex(ValueError,'at most 50000'):
                export_table(database,root/'invalid','jsonl',dict(mode='associations',variantKeys='v1'))

    def test_current_hit_filters_match_associations_attributes_and_html(self):
        from svlink_report_export.export_results import export_table, export_html
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);database=root/'results.sqlite'
            with sqlite3.connect(database) as db:
                schema(db)
                variant=dict(variantKey='v1',id='SV1',chrom='1',start=1,end=200,type='DEL',length=200)
                db.execute('INSERT INTO variants(variant_key,ordinal,chrom,type,length,json) VALUES(?,?,?,?,?,?)',('v1',1,'1','DEL',200,json.dumps(variant)))
                for rid,category in [('known','known_sv'),('interval','interval')]:
                    db.execute('INSERT INTO resources VALUES(?,?)',(rid,json.dumps(dict(id=rid,label=rid,category=category))))
                for i,(key,rid,bp,match,retained) in enumerate([
                        ('low','known',50,1,0),('high','known',150,1,1),
                        ('mismatch','known',150,0,1),('missing','known',None,None,0),
                        ('interval','interval',1,None,1)],1):
                    record=dict(recordKey=key,recordId=key,resourceId=rid,resource=rid,sourceEccRow=i,
                                referenceCoordinates=dict(chrom='1',start=1,end=200))
                    db.execute('INSERT INTO reference_records VALUES(?,?,?,?,?)',(key,rid,rid,key,json.dumps(record)))
                    # Duplicate occurrences and sub-event identity must survive the predicate.
                    for sub in ('01','2'):
                        db.execute('INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)',('v1',key,sub,bp,None,.5,.5,'calculated',match,retained,'' if retained else 'old_threshold'))
            cases=[
                ({'resource':'KNOWN','minOverlapBp':25},['low','high','mismatch']),
                ({'resource':'known','minOverlapBp':100,'requireTypeMatch':True},['high']),
                ({'resource':'known','requireTypeMatch':False},['low','high','mismatch','missing']),
                ({'minOverlapBp':100},['high','mismatch','interval']),
                ({'resource':'known','resourceQuery':'low','minInputFraction':.1},['low']),
            ]
            for index,(filters,expected) in enumerate(cases):
                with self.subTest(filters=filters):
                    request=dict(filters=filters,variantKeys=['v1','v1'])
                    path=export_table(database,root/str(index)/'relations','jsonl',dict(request,mode='associations'))
                    rows=[json.loads(line) for line in path.read_text().splitlines()]
                    self.assertEqual(sorted(expected*2),sorted(row['recordKey'] for row in rows))
                    self.assertEqual({'01','2'},{row['subEvent'] for row in rows})
                    if 'low' in expected:self.assertFalse(next(row for row in rows if row['recordKey']=='low')['retained'])
                    path=export_table(database,root/str(index)/'attributes','jsonl',dict(request,columns=['variantKey','resource:known'],annotationColumns=[dict(resourceId='known',attribute='ID')]))
                    row=json.loads(path.read_text())
                    known=[key for key in expected if key!='interval']
                    self.assertEqual(','.join(known) or '.',row['known@ID'])
                    self.assertEqual('; '.join(sorted(known)),row['resource:known'])
                    archive=export_html(database,root/str(index)/'html',request)
                    with zipfile.ZipFile(archive) as package:
                        overview=json.loads(package.read('data/overview.json'))
                        self.assertEqual(len(expected)*2,overview['annotationHitCount'])
                        chunk=package.read('assets/variants/000000.js').decode()
                        payload=json.JSONDecoder().raw_decode(chunk.split(']=',1)[1])[0]
                        self.assertEqual(sorted(expected*2),sorted(hit['recordId'] for hit in payload['v1']['annotations']))
                        self.assertEqual({'01','2'},{hit['subEvent'] for hit in payload['v1']['annotations']})
                        if 'low' in expected:
                            self.assertFalse(next(hit for hit in payload['v1']['annotations'] if hit['recordId']=='low')['retained'])
                            self.assertEqual('old_threshold',next(hit for hit in payload['v1']['annotations'] if hit['recordId']=='low')['filterReasons'])
            path=export_table(database,root/'all','jsonl',dict(mode='associations',filters=cases[0][0],includeFiltered=True))
            self.assertEqual(10,len(path.read_text().splitlines()))
            with sqlite3.connect(database) as db:
                self.assertEqual([(0,),(0,)],db.execute("SELECT retained FROM hits WHERE record_key='low'").fetchall())
                from svlink_report_export.compact_storage import compact_index
                compact_index(db)
            request=dict(filters=cases[1][0],variantKeys=['v1'])
            path=export_table(database,root/'compact','jsonl',dict(request,mode='associations'))
            self.assertEqual(['high','high'],[json.loads(line)['recordKey'] for line in path.read_text().splitlines()])
            archive=export_html(database,root/'compact-html',request)
            with zipfile.ZipFile(archive) as package:
                self.assertEqual(2,json.loads(package.read('data/overview.json'))['annotationHitCount'])

    def test_invalid_filter_and_column_are_rejected(self):
        from svlink_report_export.export_results import filter_sql, validate_columns
        with self.assertRaises(ValueError):
            filter_sql({'minAf': 1.1})
        with self.assertRaises(ValueError):
            filter_sql({'minLength': 20, 'maxLength': 10})
        with self.assertRaises(ValueError):
            filter_sql({'arbitrary_sql': '1=1'})
        with self.assertRaises(ValueError):
            validate_columns(['unsupported-field'])


if __name__ == '__main__':
    unittest.main()
