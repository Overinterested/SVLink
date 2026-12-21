"""Report regression checks for the CN405 preview."""
import gzip
import tempfile
import unittest
from pathlib import Path
from svlink_report_export.build_report import parse_vcf, normalized_annotation_rows

class PreviewTest(unittest.TestCase):
    def test_sample_genotypes_svlen_and_duplicate_coordinate(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "input.vcf.gz"
            with gzip.open(file, "wt") as stream:
                stream.write("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tA\tB\n")
                stream.write("1\t100\tINS1\tN\t<INS>\t.\tPASS\tEND=101;SVTYPE=INS;SVLEN=3242\tDP:GT\t22:0/1\t40:0/0\n")
                stream.write("1\t100\tINS2\tN\t<INS>\t.\tPASS\tEND=101;SVTYPE=INS;SVLEN=50\tGT\t0/0\t0/3\n")
            variants, samples = parse_vcf(file)
        self.assertEqual(samples, ["A", "B"])
        self.assertEqual([v["length"] for v in variants], [3242, 50])
        self.assertEqual([v["carrierCount"] for v in variants], [1, 1])
        normalized_annotation_rows(variants, [{
            "columns": ["#FileIndex","CHROM","START","END","SVTYPE","INFO","resource","source_record_id"],
            "fields": ["1","1","100","101","INS",".","gnomAD","record1"]
        }])
        self.assertEqual(len(variants[0]["annotations"]), 1)
        self.assertEqual(len(variants[1]["annotations"]), 0)

if __name__ == "__main__":
    unittest.main()
