import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent))
from locus import load_gtf, locus_payload


class LocusParserTest(unittest.TestCase):
    def test_negative_numbering_dedup_and_cds_inferred_utrs(self):
        rows = ['chr1\ts\t%s\t%d\t%d\t.\t-\t.\tgene_id "G"; transcript_id "T";' % row for row in [('exon', 100, 150), ('exon', 100, 150), ('exon', 200, 300), ('CDS', 120, 150), ('CDS', 200, 270)]]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'negative.gtf'
            path.write_text('\n'.join(rows))
            transcript = load_gtf(path)['G']['transcripts'][0]
        segments = transcript['segments']
        self.assertEqual(sum(s['length'] for s in segments), 152)
        self.assertIn(('UTR5', 271, 300, '1'), [(s['kind'], s['start'], s['end'], s['exonNumber']) for s in segments])
        self.assertIn(('UTR3', 100, 119, '2'), [(s['kind'], s['start'], s['end'], s['exonNumber']) for s in segments])

    def test_no_cds_does_not_guess_utr_polarity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'noncoding.gtf'
            path.write_text('chr1\ts\texon\t1\t30\t.\t+\t.\tgene_id "G"; transcript_id "T";\nchr1\ts\tUTR\t1\t30\t.\t+\t.\tgene_id "G"; transcript_id "T";\n')
            self.assertEqual(load_gtf(path)['G']['transcripts'][0]['segments'][0]['kind'], 'EXON')

    def test_transcripts_segments_and_strand_aware_utr(self):
        content = "\n".join([
            '##gtf-version 2.2',
            'chr1\ts\tgene\t100\t300\t.\t+\t.\tgene_id "G1"; gene_name "Gene1";',
            'chr1\ts\ttranscript\t100\t300\t.\t+\t.\tgene_id "G1"; transcript_id "T1"; transcript_name "Tx1";',
            'chr1\ts\texon\t100\t180\t.\t+\t.\tgene_id "G1"; transcript_id "T1"; exon_number "1";',
            'chr1\ts\tUTR\t100\t119\t.\t+\t.\tgene_id "G1"; transcript_id "T1";',
            'chr1\ts\tCDS\t120\t180\t.\t+\t0\tgene_id "G1"; transcript_id "T1";',
            'chr1\ts\texon\t220\t300\t.\t+\t.\tgene_id "G1"; transcript_id "T1"; exon_number "2";',
            'chr1\ts\tUTR\t250\t300\t.\t+\t.\tgene_id "G1"; transcript_id "T1";',
            'chr2\ts\tgene\t500\t700\t.\t-\t.\tgene_id "G2"; gene_name "Gene2";',
            'chr2\ts\ttranscript\t500\t700\t.\t-\t.\tgene_id "G2"; transcript_id "T2";',
            'chr2\ts\texon\t500\t700\t.\t-\t.\tgene_id "G2"; transcript_id "T2"; exon_number "1";',
            'chr2\ts\tCDS\t550\t650\t.\t-\t0\tgene_id "G2"; transcript_id "T2";',
            'chr2\ts\tUTR\t500\t549\t.\t-\t.\tgene_id "G2"; transcript_id "T2";',
        ]) + "\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.gtf"
            path.write_text(content, encoding="utf-8")
            genes = load_gtf(path)
        self.assertEqual(genes["G1"]["transcripts"][0]["transcriptId"], "T1")
        kinds = {segment["kind"] for segment in genes["G1"]["transcripts"][0]["segments"]}
        self.assertIn("UTR5", kinds)
        self.assertIn("UTR3", kinds)
        self.assertIn("UTR3", {segment["kind"] for segment in genes["G2"]["transcripts"][0]["segments"]})

    def test_locus_payload_includes_sv_region(self):
        genes = {"GENCODE": {"G1": {
            "geneId": "G1", "symbol": "Gene1", "chrom": "chr1",
            "start": 100, "end": 300, "strand": "+", "source": "GENCODE",
            "transcripts": []
        }}}
        payload = locus_payload(genes, "G1", "GENCODE", {
            "id": "sv1", "chrom": "chr1", "start": 150, "end": 180,
            "type": "DEL", "length": 31
        })
        self.assertEqual(payload["selectedSv"]["type"], "DEL")
        self.assertLessEqual(payload["region"]["start"], 100)
        self.assertGreaterEqual(payload["region"]["end"], 300)


if __name__ == "__main__":
    unittest.main()
