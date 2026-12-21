package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.sql.*;
import java.util.*;
import java.util.zip.GZIPOutputStream;

import static org.junit.jupiter.api.Assertions.*;

class TaskResultWriterTest {
    @TempDir Path root;
    final ObjectMapper mapper = new ObjectMapper();

    @Test void longReferenceSurvivesIndexingDetailsAndScopedTsvExport() throws Exception {
        Path dir = fixture(false);
        // Two copies of this field exceed the former 64 MiB object budget.
        String longValue = "x".repeat(32 * 1024 * 1024);
        var longRecord = mapper.createObjectNode().put("recordKey", "gene:aa01").put("recordId", "ENSG1.2")
                .put("resourceId", "gene").put("rawAttributes", longValue);
        longRecord.putObject("parsedAttributes").put("LongSourceValue", longValue)
                .put("gene_id", "ENSG1.2").put("gene_name", "A");
        String json = mapper.writeValueAsString(longRecord);
        assertThrows(com.fasterxml.jackson.core.exc.StreamConstraintsException.class, () -> mapper.readTree(json));
        gzip(dir.resolve("raw/gene/records.jsonl.gz"), json + "\n"
                + "{\"recordKey\":\"gene:bb02\",\"recordId\":\"other\",\"resourceId\":\"gene\"}\n");

        render(dir, prepare(dir, false), "server", false);
        Path database = dir.resolve("results.sqlite");
        var reader = new SqliteResultReader(mapper);
        JsonNode detail = reader.annotation(database, "v1", "gene", "gene:aa01");
        assertEquals(longValue, detail.path("parsedAttributes").path("LongSourceValue").asText());

        var export = new TaskStreamExportService();
        org.springframework.test.util.ReflectionTestUtils.setField(export, "resultReader", reader);
        var output = new java.io.ByteArrayOutputStream();
        export.stream(database, "references", Map.of("resource", "gene", "variantKey", "v1"), Set.of(), output);
        try (var gzip = new java.util.zip.GZIPInputStream(new java.io.ByteArrayInputStream(output.toByteArray()));
             var lines = new java.io.BufferedReader(new java.io.InputStreamReader(gzip, StandardCharsets.UTF_8))) {
            var header = Arrays.asList(lines.readLine().split("\\t", -1));
            int index = header.indexOf("GENCODE@LongSourceValue");
            assertTrue(index >= 0, () -> "Expected source attribute column: " + header);
            assertEquals(longValue, lines.readLine().split("\\t", -1)[index]);
            assertNull(lines.readLine());
        }
    }

    @Test void referenceRecordsRemainOneJsonObjectPerPhysicalLine() throws Exception {
        Path dir = fixture(false);
        String first = "{\"recordKey\":\"gene:aa01\",\"recordId\":\"ENSG1.2\",\"resourceId\":\"gene\",\"resource\":\"GENCODE\"}";
        String second = "{\"recordKey\":\"gene:bb02\",\"recordId\":\"ENSG2\",\"resourceId\":\"gene\",\"resource\":\"GENCODE\"}";
        gzip(dir.resolve("raw/gene/records.jsonl.gz"), first + second + "\n");

        IOException error = assertThrows(IOException.class, () -> prepare(dir, false));
        assertTrue(error.getMessage().contains("records.jsonl.gz line 1"), error.getMessage());
    }

    @Test void structuredCrossReferencesAreResolvedAndCheckedAgainstRawAttributes() {
        var record = mapper.createObjectNode().put("geneId", "CFAP74");
        record.putObject("parsedAttributes").put("db_xref", "GeneID:79846,HGNC:HGNC:29368");
        assertEquals("ENSG00000142609", GeneEvidence.openTargetsId(record));
        record.put("rawAttributes", "db_xref \"HGNC:99999999\";");
        assertEquals("ambiguous", GeneEvidence.resolveTarget(record));
    }

    @Test void refseqOnlyTaskUsesTheOpenTargetsHgncMappingForFilterAndDetails() throws Exception {
        Path dir = fixture(false);
        gzip(dir.resolve("raw/gene/records.jsonl.gz"), """
                {"recordKey":"gene:aa01","recordId":"CFAP74","resourceId":"gene","resource":"GENCODE","geneId":"CFAP74","rawAttributes":"db_xref \"HGNC:HGNC:29368\";"}
                {"recordKey":"gene:bb02","recordId":"OTHER","resourceId":"gene","resource":"GENCODE","geneId":"OTHER","parsedAttributes":{"hgnc_id":"HGNC:29368"}}
                """.replace("xref \"HGNC:HGNC:29368\";", "xref \\\"HGNC:HGNC:29368\\\";"));
        Path db = prepare(dir, false);
        var reader = new SqliteResultReader(mapper);
        assertEquals("ENSG00000142609", reader.entity(db, "genes", "CFAP74").path("openTargetsGeneId").asText());
        var page = reader.variants(db, 1, 25, null, null, null, null, null, null, false,
                null, null, false, null, null, null, null, null, null, "open_targets_disease");
        assertEquals(1L, page.get("total"));
    }

    @Test void conflictingRecordsExcludeTheGeneFromOpenTargetsFilteringAndExport() throws Exception {
        Path dir = fixture(false);
        String other = mapper.readTree(getClass().getResourceAsStream("/open-targets-genes.json"))
                .path("ensembl").get(0).asText();
        assertNotEquals("ENSG00000142609", other);
        gzip(dir.resolve("raw/gene/records.jsonl.gz"), """
                {"recordKey":"gene:aa01","recordId":"CFAP74","resourceId":"gene","geneId":"CFAP74","parsedAttributes":{"hgnc_id":"HGNC:29368","gene_biotype":"protein_coding"}}
                {"recordKey":"gene:bb02","recordId":"CFAP74","resourceId":"gene","geneId":"CFAP74","parsedAttributes":{"gene_id":"%s"}}
                """.formatted(other));
        Path db = prepare(dir, false);
        var reader = new SqliteResultReader(mapper);
        var gene = reader.entity(db, "genes", "CFAP74");
        assertEquals("ambiguous", gene.path("openTargetsGeneIdStatus").asText());
        assertFalse(gene.has("openTargetsGeneId"));
        for (var filter : Map.of("open_targets_disease", 0L, "protein_coding", 1L).entrySet()) {
            var page = reader.variants(db, 1, 25, null, null, null, null, null, null, false,
                    null, null, false, null, null, null, null, null, null, filter.getKey());
            assertEquals(filter.getValue(), page.get("total"));
            var output = new java.io.ByteArrayOutputStream();
            new TaskStreamExportService().stream(db, "variants", Map.of("geneEvidence", filter.getKey()), Set.of("variantKey"), output);
            try (var gzip = new java.util.zip.GZIPInputStream(new java.io.ByteArrayInputStream(output.toByteArray()))) {
                assertEquals(filter.getValue() == 0 ? "variantKey\n" : "variantKey\nv1\n",
                        new String(gzip.readAllBytes(), StandardCharsets.UTF_8));
            }
        }
    }

    @Test void geneEvidenceIsIndexedOnlyForRetainedHitsAndScopesListAndExport() throws Exception {
        Path dir = fixture(false);
        gzip(dir.resolve("raw/gene/records.jsonl.gz"), """
                {"recordKey":"gene:aa01","recordId":"ENSG1.2","resourceId":"gene","parsedAttributes":{"gene_id":"ENSG1.2","gene_name":"A","gene_type":"protein_coding"}}
                {"recordKey":"gene:bb02","recordId":"ENSG2","resourceId":"gene","fields":{"gene_biotype":"protein_coding"}}
                """);
        Path db = prepare(dir, false);
        var reader = new SqliteResultReader(mapper);
        var page = reader.variants(db, 1, 25, null, null, null, null, null, null, false,
                null, null, false, null, null, null, null, null, null, "protein_coding");
        assertEquals(1L, page.get("total"));
        assertEquals("v1", ((JsonNode) page.get("items")).get(0).path("variantKey").asText());
        assertThrows(IllegalArgumentException.class, () -> reader.variants(db, 1, 25, null, null, null,
                null, null, null, false, null, null, false, null, null, null, null, null, null, "disease_dosage"));
        var output = new java.io.ByteArrayOutputStream();
        new TaskStreamExportService().stream(db, "variants", Map.of("geneEvidence", "protein_coding"), Set.of("variantKey"), output);
        try (var gzip = new java.util.zip.GZIPInputStream(new java.io.ByteArrayInputStream(output.toByteArray()))) {
            assertEquals("variantKey\nv1\n", new String(gzip.readAllBytes(), StandardCharsets.UTF_8));
        }
    }

    @Test void publishedFilterStatisticsSeparateUnassessedAndCountCombinedFailuresOnce() throws Exception {
        Path dir=fixture(false);
        String[] filters={"PASS", ".", "q10", "q10;LowQual", null, ""};
        StringBuilder input=new StringBuilder();
        for(int i=0;i<filters.length;i++) {
            var v=mapper.createObjectNode().put("variantKey","v"+(i+1)).put("ordinal",i+1)
                .put("assembly","GRCh38").put("id","sv"+i).put("chrom","1")
                .put("start",100).put("end",200).put("type","DEL").put("length",101);
            v.put("filter",filters[i]);var events=v.putArray("subEvents");events.addObject().put("subEvent","0");events.addObject().put("subEvent","1");
            input.append(mapper.writeValueAsString(v)).append('\n');
        }
        gzip(dir.resolve("input-variants.jsonl.gz"),input.toString());
        Path db=prepare(dir,false);
        try(var connection=DriverManager.getConnection("jdbc:sqlite:"+db);var q=connection.createStatement();
            var rows=q.executeQuery("SELECT json FROM metadata WHERE key='overview'")) {
            assertTrue(rows.next());var overview=mapper.readTree(rows.getString(1));
            assertEquals(1,overview.path("passCount").asLong());
            assertEquals(2,overview.path("filteredCount").asLong());
            assertEquals(3,overview.path("unassessedFilterCount").asLong());
        }
    }

    void gzip(Path file, String text) throws Exception {
        Files.createDirectories(file.getParent());
        try (var out = new GZIPOutputStream(Files.newOutputStream(file))) { out.write(text.getBytes(StandardCharsets.UTF_8)); }
    }

    Path fixture(boolean shared) throws Exception {
        Path dir = Files.createDirectory(root.resolve(shared ? "shared" : "ordinary"));
        Files.writeString(dir.resolve("input.vcf"), "already normalized; not reparsed by writer");
        gzip(dir.resolve("input-variants.jsonl.gz"), """
            {"variantKey":"v1","ordinal":1,"row":4,"assembly":"GRCh38","id":"dup","chrom":"1","start":100,"end":200,"type":"DEL","length":101,"af":"0","filter":"PASS","subEvents":[{"subEvent":"0"},{"subEvent":"1"}],"format":null,"genotypes":null}
            {"variantKey":"v2","ordinal":2,"row":5,"assembly":"GRCh38","id":"dup","chrom":"2","start":300,"end":300,"type":"INS","length":70,"af":"NaN","filter":"q10","subEvents":[{"subEvent":"0"}]}
            """);
        String identity = shared ? ",\"packageDigest\":\"abc\",\"dataDigest\":\"data\",\"schemaDigest\":\"schema\",\"indexDigest\":\"index\"" : "";
        String catalog = "[{\"id\":\"gene\",\"label\":\"GENCODE\",\"category\":\"gene\",\"release\":\"v1\",\"assembly\":\"GRCh38\",\"path\":\"gene.ecc\"" + identity + "}]";
        Files.writeString(dir.resolve("catalog.json"), catalog);
        Files.writeString(dir.resolve("local-resources.json"), catalog);
        Files.writeString(dir.resolve("resource-runs.json"), """
            [{"resourceId":"gene","status":"SUCCEEDED","rawHitCount":4,"retainedHitCount":3,"matchedRecordCount":2,"overlappingVariantCount":2,"retainedVariantCount":1}]
            """);
        String refs = """
            {"recordKey":"gene:aa01","recordId":"ENSG1.2","resourceId":"gene","resource":"GENCODE","release":"v1","assembly":"GRCh38","referenceCoordinates":{"chrom":"1","start":90,"end":210},"rawAttributes":"gene_id \\\"ENSG1.2\\\"; gene_name \\\"A\\\";","fields":{"name":"A","attributes":"gene_id \\\"ENSG1.2\\\"; gene_name \\\"A\\\";"}}
            {"recordKey":"gene:bb02","recordId":"ENSG2","resourceId":"gene","resource":"GENCODE","release":"v1","assembly":"GRCh38","referenceCoordinates":{"chrom":"2","start":290,"end":310},"parsedAttributes":{"gene_id":"ENSG2","gene_name":"B","nested":[1,2]},"fields":[]}
            {"recordKey":"unused","recordId":"unused","resourceId":"gene","resource":"GENCODE","fields":[]}
            """;
        if (shared) {
            StringBuilder lines = new StringBuilder();
            for (String line : refs.split("\n")) {
                var r = (com.fasterxml.jackson.databind.node.ObjectNode)mapper.readTree(line);
                r.remove("fields"); // Shared engine records are compact metadata, not source field dictionaries.
                r.put("geneId", r.path("recordId").asText()); r.put("geneSymbol", r.path("recordId").asText().startsWith("ENSG1") ? "A" : "B");
                r.putObject("sharedRef").put("packageDigest", "abc").put("recordKey", r.path("recordKey").asText());
                lines.append(mapper.writeValueAsString(r)).append('\n');
            }
            refs = lines.toString();
        }
        gzip(dir.resolve("raw/gene/records.jsonl.gz"), refs);
        gzip(dir.resolve("raw/gene/hits.tsv.gz"), """
            variant_key\trecord_key\tsub_event\toverlap_bp\tinput_fraction\treference_fraction\treciprocal_overlap\tmetric_status\ttype_match\tretained\tfilter_reasons
            v1\tgene:aa01\t0\t101\t1\t0.8\t0.8\tcalculated\ttrue\t1\t
            v1\tgene:aa01\t0\t101\t1\t0.8\t0.8\tcalculated\ttrue\t1\t
            v1\tgene:aa01\t1\t0\t0\t0\t0\tcalculated\tfalse\t1\t
            v2\tgene:bb02\t0\tNA\t.\tnull\t\tnot_applicable\tNA\t0\ttype_mismatch
            """);
        if (shared) {
            var lock = mapper.createObjectNode().put("resultSchemaVersion",4).put("renderSchemaVersion",2)
                    .put("inputRecordCount",2).put("normalizedInputSha256",TaskResultWriter.sha256(dir.resolve("input-variants.jsonl.gz")))
                    .put("inputSha256",TaskResultWriter.sha256(dir.resolve("input.vcf")));
            lock.set("resources",mapper.readTree(catalog));
            lock.put("engine","test"); lock.put("engineProfile","test");lock.putObject("filters");
            mapper.writeValue(dir.resolve("analysis.lock").toFile(),lock);
            var engine = mapper.createObjectNode();engine.set("analysisLock",lock);mapper.writeValue(dir.resolve("engine-manifest.json").toFile(),engine);
        }
        return dir;
    }

    Path prepare(Path dir, boolean shared) throws Exception {
        return new TaskResultWriter(mapper).prepare("task",dir.resolve("input.vcf"),dir,"GRCh38",dir,dir.resolve("catalog.json"),"server",false);
    }

    @Test void javaMatchesLegacyWriterIncludingDuplicateFilteredAndGeneRelations() throws Exception {
        Path dir=fixture(false), db=prepare(dir,false);
        Path python=Path.of("../build/dbnsfp-python/bin/python").toAbsolutePath().normalize();
        assertTrue(Files.isExecutable(python),"Use project report environment for parity validation");
        String code="""
            import importlib.util,json,sqlite3,sys
            from pathlib import Path
            source=Path.cwd().parent/'tools'/'result_export'
            spec=importlib.util.spec_from_file_location('svlink_report_export',source/'__init__.py',submodule_search_locations=[str(source)])
            package=importlib.util.module_from_spec(spec);sys.modules[spec.name]=package;spec.loader.exec_module(package)
            from svlink_report_export.build_full_report import schema,scan_normalized_input,import_resource,finish_indexes
            from svlink_report_export.object_store import detail_record
            d=Path(sys.argv[1]);actual=sqlite3.connect(sys.argv[2]); oracle=sqlite3.connect(':memory:');schema(oracle)
            ov=scan_normalized_input(oracle,d/'input-variants.jsonl.gz','task','GRCh38')
            r=json.loads((d/'catalog.json').read_text())[0];r.update(json.loads((d/'resource-runs.json').read_text())[0]);r.update(name=r['label'],version=r['release'],path=str(d/r['path']))
            # Separate object roots so oracle cannot overwrite Java objects.
            import tempfile,shutil
            with tempfile.TemporaryDirectory() as t:
                t=Path(t);shutil.copytree(d/'raw',t/'raw');r['indexedDetailBytes']=import_resource(oracle,t,r,r) or 0
                genes=finish_indexes(oracle,ov,[r]);aov=json.loads(actual.execute("select json from metadata where key='overview'").fetchone()[0]);assert ov==aov,(ov,aov)
                for table in ('variants','hits','variant_genes','genes'):
                    a=actual.execute('select * from '+table).fetchall();b=oracle.execute('select * from '+table).fetchall()
                    def normalize(row):
                        return tuple(json.loads(x) if isinstance(x,str) and x.startswith('{') else x for x in row)
                    assert [normalize(x) for x in a]==[normalize(x) for x in b],table
                for key,text in oracle.execute('select record_key,json from reference_records'):
                    ref=json.loads(actual.execute('select json from reference_records where record_key=?',(key,)).fetchone()[0])
                    assert detail_record(d,ref)==detail_record(t,json.loads(text)),key
                ar=json.loads(actual.execute('select json from resources').fetchone()[0]);assert ar['exportAttributes']==r['exportAttributes']
            """;
        var process=new ProcessBuilder(python.toString(),"-c",code,dir.toString(),db.toString()).redirectErrorStream(true).start();
        String output=new String(process.getInputStream().readAllBytes(),StandardCharsets.UTF_8);assertEquals(0,process.waitFor(),output);
        assertFalse(Files.exists(dir.resolve("results.sqlite")),"Unrendered results must not be published");
    }

    @Test void sharedCompactionPreservesLogicalRowsAndRejectsUnrenderedPublication() throws Exception {
        Path dir=fixture(true), db=prepare(dir,true);
        try(var conn=DriverManager.getConnection("jdbc:sqlite:"+db);var s=conn.createStatement()) {
            try(var rows=s.executeQuery("SELECT type FROM sqlite_master WHERE name='hits'")){assertTrue(rows.next());assertEquals("view",rows.getString(1));}
            try(var rows=s.executeQuery("SELECT count(*),sum(retained) FROM hits")){assertTrue(rows.next());assertEquals(4,rows.getInt(1));assertEquals(3,rows.getInt(2));}
            try(var rows=s.executeQuery("SELECT json FROM reference_records ORDER BY record_key")){assertTrue(rows.next());assertEquals("abc",mapper.readTree(rows.getString(1)).path("sharedRef").path("packageDigest").asText());}
        }
        assertThrows(Exception.class,()->new TaskResultWriter(mapper).publish(dir));
        assertTrue(Files.exists(db));assertTrue(Files.exists(dir.resolve("raw")));assertFalse(Files.exists(dir.resolve("results.sqlite")));
        assertFalse(Files.exists(dir.resolve("objects")),"Shared details must not be copied to task");
    }

    void render(Path dir, Path db, String profile, boolean shared) throws Exception {
        Path python=Path.of("../build/dbnsfp-python/bin/python").toAbsolutePath().normalize();
        String code="""
            import argparse,hashlib,sys
            from pathlib import Path
            from unittest.mock import patch
            from svlink_report_export import build_full_report as report
            d=Path(sys.argv[1]);db=Path(sys.argv[2]);before=hashlib.sha256(db.read_bytes()).hexdigest()
            args=argparse.Namespace(task_id='task',vcf=d/'input.vcf',annotation_dir=d,output=d/'export',assembly='GRCh38',resource_root=d,catalog=d/'catalog.json',reference_context_only=False,profile=sys.argv[3],gencode_gtf=None,refseq_gtf=None,prepared_index=db)
            with patch.object(report,'schema',side_effect=AssertionError('Python must not create schema')),patch.object(report,'scan_normalized_input',side_effect=AssertionError('Python must not import variants')),patch.object(report,'import_resource',side_effect=AssertionError('Python must not import resources')),patch.object(report,'finish_indexes',side_effect=AssertionError('Python must not build indexes')):
                report.build(args)
            assert before==hashlib.sha256(db.read_bytes()).hexdigest(),'Renderer modified prepared database'
            assert not (d/'results.sqlite').exists(),'Renderer published Java database'
            """;
        var builder=new ProcessBuilder(python.toString(),"-c",code,dir.toString(),db.toString(),profile).redirectErrorStream(true);
        if(Files.isDirectory(dir.resolve("gene-store")))builder.environment().put("SVLINK_GENE_LOCUS_ROOT",dir.resolve("gene-store").toString());
        Process process=builder.start();
        String output=new String(process.getInputStream().readAllBytes(),StandardCharsets.UTF_8);assertEquals(0,process.waitFor(),output);
        new TaskResultWriter(mapper).publish(dir);
        var reader=new SqliteResultReader(mapper);
        JsonNode variant=reader.variant(dir.resolve("results.sqlite"),"v1");
        assertEquals("v1",variant.path("variantKey").asText());
        assertEquals(mapper.readTree(dir.resolve("export/data/overview.json").toFile()).path("annotationHitCount").asInt(),variant.path("annotations").size());
        if(!shared){
            JsonNode detail=reader.annotation(dir.resolve("results.sqlite"),"v1","gene","gene:aa01");
            assertEquals("ENSG1.2",detail.path("parsedAttributes").path("gene_id").asText());
            assertEquals("A",detail.path("geneSymbol").asText());
        }
        assertTrue(Files.isRegularFile(dir.resolve("results.sqlite")));assertFalse(Files.exists(db));
    }

    @Test void rendererIsReadOnlyAndJavaPublishesOrdinaryPortableResult() throws Exception {
        Path dir=fixture(false);Path db=new TaskResultWriter(mapper).prepare("task",dir.resolve("input.vcf"),dir,"GRCh38",dir,dir.resolve("catalog.json"),"portable",false);
        render(dir,db,"portable",false);
        assertTrue(Files.isRegularFile(dir.resolve("export/assets/variants/000000.js")));
    }

    @Test void rendererIsReadOnlyAndJavaPublishesSharedServerResult() throws Exception {
        Path dir=fixture(true);render(dir,prepare(dir,true),"server",true);
    }

    @Test void preparedWriterPublishesSharedGeneModelReferencesForLaterExport() throws Exception {
        Path dir=fixture(false);
        var ref=SharedGeneLocusStoreTest.install(dir.resolve("gene-store"),false);
        var runs=mapper.readTree(dir.resolve("resource-runs.json").toFile());
        ((com.fasterxml.jackson.databind.node.ObjectNode)runs.get(0)).set("sharedGeneLocus",ref);
        mapper.writeValue(dir.resolve("resource-runs.json").toFile(),runs);
        render(dir,prepare(dir,false),"server",false);
        try(var db=DriverManager.getConnection("jdbc:sqlite:"+dir.resolve("results.sqlite"));
            var q=db.createStatement();var rows=q.executeQuery("SELECT json FROM metadata WHERE key='manifest'")){
            assertTrue(rows.next());
            assertEquals(mapper.readTree(ref.toString()),mapper.readTree(rows.getString(1)).path("sharedGeneLoci").path("gencode"));
        }
        assertFalse(Files.exists(dir.resolve("export/data/loci/gencode/ENSG1.json")));
    }

    @Test void repeatedBuildDoesNotOverwritePreparedIndex() throws Exception {
        Path dir=fixture(false);Path db=prepare(dir,false);
        ObjectMapper mapper=new ObjectMapper();var resources=mockResources(dir);
        var service=new ResultService(mapper,org.mockito.Mockito.mock(FileService.class),resources,new SqliteResultReader(mapper));
        // A prepared index is never silently overwritten or re-used by a second build.
        assertThrows(Exception.class,()->service.generateReport("task",dir.resolve("input.vcf"),null,dir,Map.of("assembly","GRCh38")));
        assertTrue(Files.isRegularFile(db));assertTrue(Files.isDirectory(dir.resolve("raw")));assertFalse(Files.exists(dir.resolve("results.sqlite")));
    }

    AnnotationResourceService mockResources(Path dir) {
        var resources=org.mockito.Mockito.mock(AnnotationResourceService.class);
        org.mockito.Mockito.when(resources.resourceRoot()).thenReturn(dir);
        org.mockito.Mockito.when(resources.catalogPath()).thenReturn(dir.resolve("catalog.json"));return resources;
    }

    @Test void serviceRendererFailureLeavesOnlyStagingResult() throws Exception {
        Path dir=fixture(false);var service=new ResultService(mapper,org.mockito.Mockito.mock(FileService.class),mockResources(dir),new SqliteResultReader(mapper));
        org.springframework.test.util.ReflectionTestUtils.setField(service,"pythonCommand","/usr/bin/false");
        org.springframework.test.util.ReflectionTestUtils.setField(service,"reportProfile","server");
        assertThrows(Exception.class,()->service.generateReport("task",dir.resolve("input.vcf"),null,dir,Map.of("assembly","GRCh38")));
        assertTrue(Files.isRegularFile(dir.resolve(TaskResultWriter.STAGING)));assertTrue(Files.isDirectory(dir.resolve("raw")));assertFalse(Files.exists(dir.resolve("results.sqlite")));
    }

    @Test void sharedZeroHitResourceRetainsItsPinnedPackageVersion() throws Exception {
        Path dir=fixture(true);gzip(dir.resolve("raw/gene/hits.tsv.gz"),"variant_key\trecord_key\tsub_event\n");
        var runs=mapper.readTree(dir.resolve("resource-runs.json").toFile());var run=(com.fasterxml.jackson.databind.node.ObjectNode)runs.get(0);
        run.put("status","SUCCEEDED_ZERO_HITS");for(String field:List.of("rawHitCount","retainedHitCount","matchedRecordCount","overlappingVariantCount","retainedVariantCount"))run.put(field,0);
        mapper.writeValue(dir.resolve("resource-runs.json").toFile(),runs);
        render(dir,prepare(dir,true),"server",true);
    }

    @Test void changedNormalizedInputOrRendererMetadataCannotBePublished() throws Exception {
        Path dir=fixture(false),db=prepare(dir,false);
        Path data=Files.createDirectories(dir.resolve("export/data"));Files.writeString(dir.resolve("export/index.html"),"partial");
        for(String name:List.of("overview","resources","genes","resource-runs")){
            try(var c=DriverManager.getConnection("jdbc:sqlite:"+db);var s=c.prepareStatement("SELECT json FROM metadata WHERE key=?")){s.setString(1,name);try(var r=s.executeQuery()){r.next();Files.writeString(data.resolve(name+".json"),r.getString(1));}}
        }
        Files.writeString(data.resolve("overview.json"),"{\"variantCount\":99}");Files.writeString(data.resolve("manifest.json"),"{}");
        assertThrows(Exception.class,()->new TaskResultWriter(mapper).publish(dir));assertFalse(Files.exists(dir.resolve("results.sqlite")));
    }

    @Test void sharedIntegerViewsMatchLegacyCompactionWithoutLosingMetadata() throws Exception {
        Path dir=fixture(true),db=prepare(dir,true);
        String code="""
            import json,sqlite3,sys
            from pathlib import Path
            from svlink_report_export.build_full_report import schema,scan_normalized_input,import_resource,finish_indexes,dump
            from svlink_report_export.compact_storage import compact_index
            d=Path(sys.argv[1]);actual=sqlite3.connect(sys.argv[2]);oracle=sqlite3.connect(':memory:');schema(oracle)
            ov=scan_normalized_input(oracle,d/'input-variants.jsonl.gz','task','GRCh38')
            r=json.loads((d/'local-resources.json').read_text())[0];r.update(json.loads((d/'resource-runs.json').read_text())[0]);r.update(name=r['label'],version=r['release'],path='package:'+r['packageDigest'])
            r['indexedDetailBytes']=import_resource(oracle,d,r,r,True) or 0
            oracle.execute('insert into resources values(?,?)',(r['id'],dump(r)));finish_indexes(oracle,ov,[r]);compact_index(oracle)
            for table,order in [('reference_records','record_key'),('hits','variant_key,record_key,sub_event,bp'),('variant_genes','variant_key,gene_id,resource'),('genes','gene_id')]:
                def rows(db):
                    return [tuple(json.loads(x) if isinstance(x,str) and x.startswith('{') else x for x in row) for row in db.execute('select * from '+table+' order by '+order)]
                assert rows(actual)==rows(oracle),table
            """;
        var process=new ProcessBuilder(Path.of("../build/dbnsfp-python/bin/python").toAbsolutePath().toString(),"-c",code,dir.toString(),db.toString()).redirectErrorStream(true).start();
        String output=new String(process.getInputStream().readAllBytes(),StandardCharsets.UTF_8);assertEquals(0,process.waitFor(),output);
    }

    @Test void failedResourceKeepsAuditCountersButNeverImportsPartialHits() throws Exception {
        Path dir=fixture(false);var catalog=(com.fasterxml.jackson.databind.node.ArrayNode)mapper.readTree(dir.resolve("catalog.json").toFile());
        catalog.addObject().put("id","broken").put("label","Broken").put("release","v1").put("path","broken.ecc").put("category","known_sv");
        mapper.writeValue(dir.resolve("catalog.json").toFile(),catalog);
        var runs=(com.fasterxml.jackson.databind.node.ArrayNode)mapper.readTree(dir.resolve("resource-runs.json").toFile());
        runs.addObject().put("resourceId","broken").put("status","FAILED").put("rawHitCount",50).put("retainedHitCount",40).put("matchedRecordCount",20).put("overlappingVariantCount",2).put("retainedVariantCount",2).put("error","failed after scanning partial resource");
        mapper.writeValue(dir.resolve("resource-runs.json").toFile(),runs);
        Path db=prepare(dir,false);render(dir,db,"server",false);
        JsonNode manifest=mapper.readTree(dir.resolve("export/data/manifest.json").toFile());assertEquals("partial",manifest.path("status").asText());
        assertEquals(50,manifest.path("resourceSnapshots").get(1).path("rawHitCount").asInt());
        try(var c=DriverManager.getConnection("jdbc:sqlite:"+dir.resolve("results.sqlite"));var stmt=c.createStatement();var rows=stmt.executeQuery("SELECT count(*) FROM reference_records WHERE resource_id='broken'")){rows.next();assertEquals(0,rows.getInt(1));}
    }

    @Test void danglingSubEventFailsBeforePublication() throws Exception {
        Path dir=fixture(false);
        gzip(dir.resolve("raw/gene/hits.tsv.gz"),"variant_key\trecord_key\tsub_event\n"+"v1\tgene:aa01\t99\n");
        assertThrows(Exception.class,()->prepare(dir,false));assertFalse(Files.exists(dir.resolve("results.sqlite")));
    }
}
