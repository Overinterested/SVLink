"""LiftOver wrappers from bounded server samples must expose selectable source fields."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = json.loads((ROOT/'tools/result_export/fixtures/reference_attribute_wrappers.json').read_text())


class JavaReferenceAttributesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix='svlink-attribute-wrapper-')
        cls.root=Path(cls.tmp.name)
        cls.cp=str(cls.root)+':'+str(ROOT/'backend/libs/*')
        source=cls.root/'AttributeProbe.java'
        source.write_text('''package edu.sysu.pmglab.sdfa.command;
import java.nio.file.*;import java.nio.charset.StandardCharsets;
public class AttributeProbe {
 public static void main(String[] args)throws Exception {
  String raw=new String(Files.readAllBytes(Paths.get(args[0])),StandardCharsets.UTF_8);
  Object result=args.length>1?AnnotateEccProgram.sourceAttributeValues(AnnotateEccProgram.attributeObject(raw)):AnnotateEccProgram.parseAttributes(raw);
  System.out.println(AnnotateEccProgram.json(result));
 }
}''')
        sources=[ROOT/'tools/annotation/runtime-src'/name for name in ('AnnotateEccProgram.java','SpecializedEccProgram.java','GeneFeatureEcc.java','EccCoordinateIndex.java','TypedAttributeJson.java')]
        subprocess.run(['javac','-source','8','-target','8','-cp',cls.cp,'-d',str(cls.root),*map(str,sources),str(source)],check=True,capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def parse(self, value, typed=False):
        path=self.root/'attributes.json'
        path.write_text(json.dumps(value))
        output=subprocess.check_output(['java','-Xmx256m','-XX:ActiveProcessorCount=1','-cp',self.cp,'edu.sysu.pmglab.sdfa.command.AttributeProbe',str(path)]+(['typed'] if typed else []),text=True)
        return json.loads(output)

    def test_real_liftover_source_fields_and_provenance(self):
        for name in ('lifted1000g','liftedHgsvc','liftedCcre'):
            with self.subTest(name=name):
                values=self.parse(FIXTURES[name])
                for key,value in FIXTURES[name]['sourceAttributes'].items():
                    self.assertEqual(str(value).lower() if isinstance(value,bool) else str(value),values[key])
                self.assertEqual('GRCh37',values['liftover.targetAssembly'])
                self.assertNotIn('sourceAttributes',values)
                self.assertNotIn('liftover',values)

    def test_serialized_wrapper_and_top_priority_preserve_unknown_objects(self):
        values=self.parse(dict(sourceAttributes=json.dumps(dict(AF='0.1',SVTYPE='DEL',custom={'nested':'kept'})),
                               AF='0.2',SVTYPE='DUP',liftover=json.dumps(dict(sourceStart=10))))
        self.assertEqual('0.2',values['AF'])
        self.assertEqual('DUP',values['SVTYPE'])
        self.assertEqual({'nested':'kept'},json.loads(values['custom']))
        self.assertEqual('10',values['liftover.sourceStart'])

    def test_reference_payload_preserves_provenance_types(self):
        values=self.parse(FIXTURES['lifted1000g'],typed=True)
        self.assertIs(False,values['liftover.variantSemanticsValidated'])
        self.assertEqual(1,values['liftover.sourceRow'])
        self.assertEqual('0.241208',values['AF'])


if __name__=='__main__':unittest.main()
