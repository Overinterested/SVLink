import gzip
import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("summary_import", Path(__file__).with_name("import_dbnsfp_summary.py"))


class ImportSummaryTest(unittest.TestCase):
    def test_zero_hits_and_missing_values_stay_null_and_duplicate_keys_fail(self):
        module = importlib.util.module_from_spec(SPEC)
        SPEC.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "summary.tsv.gz"
            header = "variant_key\tordinal\tchrom\tstart\tend\ttype\tregion_kind\tsource_records\tunique_sites\tscored_records\tmissing_records\tfinite_elements\tnan_elements\tinfinite_elements\telement_min\telement_mean\telement_max\n"
            row = "v000000001\t1\t1\t100\t100\tINS\tbreakpoint_point\t0\t0\t0\t0\t0\t0\t0\tNA\tNA\tNA\n"
            with gzip.open(source, "wt") as handle:
                handle.write(header + row)
            module.build(source, root / "dbnsfp.sqlite", "generation-one")
            with sqlite3.connect(root / "dbnsfp.sqlite") as conn:
                self.assertEqual((0, None, None, None), conn.execute(
                    "SELECT source_records,element_min,element_mean,element_max FROM summary").fetchone())
                self.assertEqual("generation-one", conn.execute("SELECT value FROM metadata WHERE key='generation'").fetchone()[0])
            with gzip.open(source, "wt") as handle:
                handle.write(header + row + row)
            with self.assertRaises((ValueError, sqlite3.IntegrityError)):
                module.build(source, root / "invalid.sqlite", "generation-one")
            self.assertFalse((root / "invalid.sqlite").exists())


if __name__ == "__main__":
    unittest.main()
