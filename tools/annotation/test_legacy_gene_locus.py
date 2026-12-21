"""Complete locus recovery from the six-field JSON-backed gene ECC schema."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.result_export.locus import load_gtf
from tools.result_export.gene_locus_store import install, LocusReader, materialize

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = 'edu.sysu.pmglab.sdfa.command.'


class LegacyGeneLocusTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='svlink-json-locus-')
        cls.work = Path(cls.tmp.name)
        cls.cp = str(cls.work) + os.pathsep + str(ROOT / 'backend/libs/*')
        sources = [ROOT / 'tools/annotation/runtime-src' / name for name in
                   ('AnnotateEccProgram.java', 'SpecializedEccProgram.java', 'GeneFeatureEcc.java', 'EccCoordinateIndex.java', 'TypedAttributeJson.java')]
        subprocess.run(['javac', '-source', '8', '-target', '8', '-cp', cls.cp,
                        '-d', str(cls.work), *map(str, sources)], check=True, capture_output=True)
        fixture = cls.work / 'JsonGeneFixture.java'
        fixture.write_text('''package edu.sysu.pmglab.sdfa.command;
import edu.sysu.pmglab.ecc.*;import edu.sysu.pmglab.ecc.record.*;import edu.sysu.pmglab.ecc.type.*;
import java.nio.file.*;import java.util.*;
public class JsonGeneFixture {
 public static void main(String[] a)throws Exception {
  ECCOutputOption o=new ECCOutputOption(a[1]).addMeta("resource.assembly","GRCh38");
  o.addField("contig",FieldType.string).addField("contig_rank",FieldType.int32)
   .addField("start",FieldType.int64).addField("end",FieldType.int64)
   .addField("source_record_id",FieldType.string).addField("attributes",FieldType.string);
  try(ECCWriter w=o.instance()) {BoxRecord r=w.getRecord();
   for(String line:Files.readAllLines(Paths.get(a[0]))) {
    String[] f=line.split("\\t",9);Map<String,Object> attrs=new LinkedHashMap<>(AnnotateEccProgram.parseAttributes(f[8]));
    attrs.put("feature",f[2]);attrs.put("source",f[1]);attrs.put("score",f[5]);attrs.put("strand",f[6]);attrs.put("frame",f[7]);
    if(a.length>2) {String[] corrupt=f.clone();corrupt[3]="101";attrs.put("originalRecord",String.join("\\t",corrupt));}
    else attrs.put("originalRecord",line);
    attrs.put("sourceContig",f[0]);attrs.put("sourceAssembly","GRCh38");
    r.set(0,"chr1");r.set(1,1);r.set(2,Long.parseLong(f[3]));r.set(3,Long.parseLong(f[4]));
    r.set(4,attrs.get("gene_id"));r.set(5,AnnotateEccProgram.json(attrs));w.write(r);
   }
  }
 }
}
''')
        subprocess.run(['javac', '-cp', cls.cp, '-d', str(cls.work), str(fixture)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def java(self, name, *args):
        result = subprocess.run(['java', '-Xmx256m', '-cp', self.cp, PACKAGE + name, *map(str, args)],
                                capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return result

    def test_json_gtf_recovers_complete_gene_for_both_sources(self):
        for rid, label, source_contig in [('gene', 'GENCODE', 'chr1'), ('refseq', 'RefSeq', 'NC_000001.11')]:
            with self.subTest(resource=rid):
                work = self.work / rid
                work.mkdir()
                lines = []
                for feature, start, end in [('gene', 100, 1000), ('transcript', 100, 1000),
                                             ('exon', 100, 200), ('CDS', 120, 200),
                                             ('exon', 900, 1000), ('CDS', 900, 980)]:
                    attr = 'gene_id "G1.2"; ' + ('gene' if rid == 'refseq' else 'gene_name') + ' "TEST";'
                    if feature != 'gene':
                        attr += ' transcript_id "T1.3";'
                    lines.append('\t'.join(map(str, [source_contig, 'fixture', feature, start, end,
                                                      '.', '+', '0' if feature == 'CDS' else '.', attr])))
                source = work / 'source.gtf'
                source.write_text('\n'.join(lines) + '\n')
                ecc = work / 'source.ecc'
                self.java('JsonGeneFixture', source, ecc)
                catalog = work / 'catalog.json'
                catalog.write_text(json.dumps([dict(id=rid, label=label, category='gene', assembly='GRCh38',
                                                    release='fixture', path=str(ecc))]))
                inp = work / 'input.bed'
                inp.write_text('chr1\t149\t155\n')
                output = work / 'task'
                self.java('AnnotateEccProgram', '--input', inp, '--output', output, '--catalog', catalog,
                          '--resource-root', work, '--resources', rid, '--threads', 1)
                run = json.loads((output / 'resource-runs.json').read_text())[0]
                self.assertEqual('SUCCEEDED', run['status'], run)
                self.assertEqual(1, run['matchedGeneCount'])
                self.assertEqual(6, run['locusFeatureCount'], 'Matched gene must include even the nonoverlapping exon')
                locus = (output / run['locusInputFile']).read_text().splitlines()
                expected = ['chr1\t' + line.split('\t', 1)[1] for line in lines]
                self.assertEqual(sorted(expected), sorted(locus))
                model = load_gtf(output / run['locusInputFile'], label)['G1']
                self.assertEqual({'1', '2'}, {s['exonNumber'] for s in model['transcripts'][0]['segments']})
                self.assertEqual('chr1', model['chrom'])
                with gzip.open(output / run['recordsFile'], 'rt') as stream:
                    details = [json.loads(line) for line in stream]
                self.assertTrue(all(record['feature'] for record in details))
                self.assertTrue(all(record['geneSymbol'] == 'TEST' for record in details))

    def test_invalid_original_coordinates_fail_without_publishing(self):
        work = self.work / 'invalid'
        work.mkdir()
        source = work / 'source.gtf'
        source.write_text('chr1\tfixture\tgene\t100\t1000\t.\t+\t.\tgene_id "G1.2";\n')
        ecc = work / 'source.ecc'
        self.java('JsonGeneFixture', source, ecc, 'corrupt')
        catalog = work / 'catalog.json'
        catalog.write_text(json.dumps([dict(id='gene', label='GENCODE', category='gene', assembly='GRCh38',
                                            release='fixture', path=str(ecc))]))
        inp = work / 'input.bed'
        inp.write_text('chr1\t149\t155\n')
        output = work / 'task'
        self.java('AnnotateEccProgram', '--input', inp, '--output', output, '--catalog', catalog,
                  '--resource-root', work, '--resources', 'gene', '--threads', 1)
        run = json.loads((output / 'resource-runs.json').read_text())[0]
        self.assertEqual('FAILED', run['status'])
        self.assertIn('Cannot reconstruct true GTF feature', run['error'])
        self.assertNotIn('locusInputFile', run)
        self.assertFalse((output / 'raw/gene').exists())

    def test_installed_locus_is_reused_by_two_tasks_without_gtf(self):
        work = self.work / 'shared'
        work.mkdir()
        source = work / 'source.gtf'
        source.write_text('\n'.join('chr1\tfixture\t{}\t{}\t{}\t.\t+\t.\tgene_id "G1.2"; transcript_id "T1"; gene_name "TEST";'.format(*r)
                         for r in [('gene',100,1000),('transcript',100,1000),('exon',100,200),('exon',900,1000)])+'\n')
        ecc = work / 'source.ecc'
        self.java('JsonGeneFixture', source, ecc)
        entry = dict(id='gene', label='GENCODE', category='gene', assembly='GRCh38', release='fixture', path=str(ecc))
        command = ['java', '-Xmx256m', '-cp', self.cp, PACKAGE + 'AnnotateEccProgram']
        store = work / 'store'
        folder, ref = install(ecc, entry, store, command)
        stamp = (folder/'loci.sqlite').stat().st_mtime_ns
        reused, same = install(ecc, entry, store, ['nonexistent-command'])
        self.assertEqual((folder,ref),(reused,same))
        entry['locusIndex'] = str(folder)
        catalog = work / 'catalog.json'
        catalog.write_text(json.dumps([entry]))
        inp = work / 'input.bed'
        inp.write_text('chr1\t149\t155\n')
        for i in range(2):
            output = work / ('task'+str(i))
            self.java('AnnotateEccProgram','--input',inp,'--output',output,'--catalog',catalog,
                      '--resource-root',work,'--resources','gene','--threads',1)
            run = json.loads((output/'resource-runs.json').read_text())[0]
            self.assertEqual('SUCCEEDED',run['status'],run)
            self.assertEqual('shared_index_on_demand',run['locusPreparation'])
            self.assertEqual(0,run['locusRecordsScanned'])
            self.assertNotIn('locusInputFile',run)
            self.assertFalse(list(output.rglob('*.gtf')))
            self.assertEqual(ref,run['sharedGeneLocus'])
        with LocusReader(store,ref) as reader:
            model = reader.get('G1.2','1')
            self.assertEqual(model,reader.get('TEST','chr1'))
            self.assertIsNone(reader.get('G1','chr2'))
            self.assertEqual(2,len(model['transcripts'][0]['segments']))
        self.assertEqual(stamp,(folder/'loci.sqlite').stat().st_mtime_ns)
        portable = materialize(store,{'gencode':ref},[{'id':'G1','symbol':'TEST'}])
        self.assertEqual(model,portable['GENCODE']['G1'])


if __name__ == '__main__':
    unittest.main()
