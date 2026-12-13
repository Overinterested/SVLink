package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.util.List;
import java.util.Map;
import java.nio.file.Files;
import java.io.ByteArrayOutputStream;
import java.util.zip.GZIPOutputStream;
import java.security.MessageDigest;
import java.util.HexFormat;
import static org.junit.jupiter.api.Assertions.*;

class SqliteResultReaderTest {
    @TempDir Path directory;
    Path database;
    SqliteResultReader reader = new SqliteResultReader(new ObjectMapper());

    @Test void compactVariantPreservesSpecializedAssociationKind() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE reference_records SET json=? WHERE record_key='r2'",
                    "{\"recordId\":\"context1\",\"associationKind\":\"identifier_join\",\"identifierPolicy\":\"exact transcript accession including version\",\"referenceCoordinates\":null}");
        }
        JsonNode item=((JsonNode)reader.variants(database,1,25,null,null,null,null,null,null,false,null,null,false,null,null,null,null,null,null).get("items")).get(0);
        assertTrue(item.path("annotations").toString().contains("identifier_join"));
        assertEquals("identifier_join",reader.annotation(database,"v1","gene","gene1").path("associationKind").asText());
    }

    @Test void legacyRawSegdupIsVisibleInDetailPagesAndSampledExportDirectory() throws Exception {
        var mapper=new ObjectMapper();
        var source=mapper.readTree(getClass().getResourceAsStream("/reference-attributes/legacy-segdup-container.json"));
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"INSERT INTO resources VALUES(?,?)","ucsc_segdup","{\"label\":\"UCSC genomicSuperDups\",\"exportAttributes\":[]}");
            insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)","sd1","ucsc_segdup","UCSC genomicSuperDups","chr10:10000",source.toString());
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v1","sd1","main",1,1,1,1,"calculated",1,1,"[]");
        }
        var detail=reader.annotation(database,"v1","ucsc_segdup","chr10:10000");
        assertEquals("10000",detail.path("parsedAttributes").path("otherStart").asText());
        assertEquals(source.path("rawAttributes"),detail.path("rawAttributes"));
        var row=((JsonNode)reader.referenceRecords(database,"v1","ucsc_segdup",1,25).get("items")).get(0);
        assertEquals("0.979191",row.path("parsedAttributes").path("fracMatch").asText());
        assertTrue(row.path("fields").isEmpty());
        var resource=reader.exportFields(database,"ucsc_segdup").get(0);
        assertFalse(resource.path("complete").asBoolean());
        var names=new java.util.HashSet<String>();resource.path("attributes").forEach(field->names.add(field.asText()));
        assertTrue(names.contains("otherStart"));assertTrue(names.contains("fracMatch"));
        assertFalse(names.contains("rawAttributes"));assertFalse(names.contains("originalRecord"));assertFalse(names.contains("sourceColumns"));
        var bytes=new ByteArrayOutputStream();
        try(var gzip=new GZIPOutputStream(bytes)){gzip.write(mapper.writeValueAsBytes(source));}
        Path object=directory.resolve("objects/records/ucsc_segdup/legacy.gz");Files.createDirectories(object.getParent());Files.write(object,bytes.toByteArray());
        var compact=mapper.createObjectNode();compact.putObject("objectRef").put("path","objects/records/ucsc_segdup/legacy.gz")
                .put("offset",0).put("size",bytes.size()).put("sha256",HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(mapper.writeValueAsBytes(source))));
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE reference_records SET json=? WHERE record_key='sd1'",compact.toString());
        }
        assertEquals("10000",reader.annotation(database,"v1","ucsc_segdup","chr10:10000").path("parsedAttributes").path("otherStart").asText());
        row=((JsonNode)reader.referenceRecords(database,"v1","ucsc_segdup",1,25).get("items")).get(0);
        assertEquals("0.979191",row.path("parsedAttributes").path("fracMatch").asText());
    }

    @Test void countCacheKeepsFilterArgumentBoundaries() throws Exception {
        try (Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE variants SET chrom=?,type=? WHERE variant_key='v1'","contig, alt","DEL");
        }
        var first=reader.variants(database,1,25,"contig, alt","DEL",null,null,null,null,false,null,null,false,null,null,null,null,null,null);
        var second=reader.variants(database,1,25,"contig","alt, DEL",null,null,null,null,false,null,null,false,null,null,null,null,null,null);
        assertEquals(1L,first.get("total"));assertEquals(0L,second.get("total"));
        assertEquals(0,((JsonNode)second.get("items")).size());
    }

    @Test void variantGenePreviewPreservesDistinctSourceIdsForOneSymbol() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"INSERT INTO genes VALUES(?,?)","gene2","{\"id\":\"gene2\",\"symbol\":\"ABC\"}");
            insert(c,"INSERT INTO variant_genes VALUES(?,?,?)","v1","gene2","RefSeq");
        }
        JsonNode item=((JsonNode)reader.variants(database,1,25,null,null,null,null,null,null,false,null,null,false,null,null,null,null,null,null).get("items")).get(0);
        assertEquals(2,item.path("geneRefs").size());
        assertEquals(List.of("gene1","gene2"),java.util.stream.StreamSupport.stream(item.path("geneRefs").spliterator(),false)
                .map(node->node.path("id").asText()).sorted().toList());
    }

    @Test void symbolLookupDoesNotSilentlyPickOneOfMultipleGenes() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"INSERT INTO genes VALUES(?,?)","gene2","{\"id\":\"gene2\",\"symbol\":\"ABC\"}");
        }
        assertNull(reader.entity(database,"genes","ABC"));
        assertEquals("gene1",reader.entity(database,"genes","gene1").path("id").asText());
    }

    @Test void geneDetailDoesNotTreatOneMatchingSymbolAsAnIdentifier() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"INSERT INTO genes VALUES(?,?)","ENSG00000142609","{\"id\":\"ENSG00000142609\",\"symbol\":\"CFAP74\"}");
            insert(c,"INSERT INTO genes VALUES(?,?)","CFAP74","{\"id\":\"CFAP74\",\"symbol\":\"CFAP74\"}");
        }
        var gene=reader.entity(database,"genes","CFAP74");
        assertFalse(gene.has("openTargetsGeneId"));
        assertTrue(reader.entity(database,"genes","ENSG00000142609").path("openTargetsGeneId").asText().equals("ENSG00000142609"));
    }

    @Test void geneDetailDoesNotGuessWhenSymbolMapsToMultipleEnsemblIds() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"INSERT INTO genes VALUES(?,?)","ENSG00000142609","{\"id\":\"ENSG00000142609\",\"symbol\":\"CFAP74\"}");
            insert(c,"INSERT INTO genes VALUES(?,?)","ENSG00000999999","{\"id\":\"ENSG00000999999\",\"symbol\":\"CFAP74\"}");
            insert(c,"INSERT INTO genes VALUES(?,?)","CFAP74","{\"id\":\"CFAP74\",\"symbol\":\"CFAP74\"}");
        }
        var gene=reader.entity(database,"genes","CFAP74");
        assertFalse(gene.has("openTargetsGeneId"));
    }

    @Test void geneDetailBlocksAnAmbiguousEnsemblCandidateAndDirectLookup() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"INSERT INTO genes VALUES(?,?)","ENSG00000142609","""
                    {"id":"ENSG00000142609","symbol":"CFAP74","openTargetsGeneId":"ENSG00000142609","openTargetsGeneIdStatus":"ambiguous"}
                    """);
            insert(c,"INSERT INTO genes VALUES(?,?)","CFAP74","{\"id\":\"CFAP74\",\"symbol\":\"CFAP74\"}");
        }
        for (var id : List.of("CFAP74", "ENSG00000142609")) {
            var gene = reader.entity(database, "genes", id);
            assertFalse(gene.has("openTargetsGeneId"));
            if (id.startsWith("ENSG")) assertEquals("ambiguous", gene.path("openTargetsGeneIdStatus").asText());
        }
    }

    @Test void oldRefSeqOnlyTaskCanRecoverAnExactSavedCrossReference() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"CREATE INDEX gene_variants ON variant_genes(gene_id,variant_key)");
            insert(c,"CREATE INDEX hits_variant ON hits(variant_key,retained)");
            insert(c,"INSERT INTO genes VALUES(?,?)","CFAP74","{\"id\":\"CFAP74\",\"symbol\":\"CFAP74\"}");
            insert(c,"INSERT INTO resources VALUES(?,?)","refseq","{\"category\":\"gene\"}");
            var record = new ObjectMapper().createObjectNode().put("geneId","CFAP74")
                    .put("rawAttributes","db_xref \"HGNC:HGNC:29368\";");
            insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)","refseq-key","refseq","RefSeq","CFAP74",record.toString());
            insert(c,"INSERT INTO variant_genes VALUES(?,?,?)","v1","CFAP74","RefSeq");
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v1","refseq-key","main",1,1,1,1,"calculated",1,1,"[]");
        }
        assertEquals("ENSG00000142609", reader.entity(database,"genes","CFAP74").path("openTargetsGeneId").asText());
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"DROP INDEX hits_variant");
        }
        assertFalse(reader.entity(database,"genes","CFAP74").has("openTargetsGeneId"));
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"CREATE INDEX hits_variant ON hits(variant_key,retained)");
        }
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE reference_records SET json=? WHERE record_key='refseq-key'","{\"geneId\":\"CFAP74\"}");
            insert(c,"INSERT INTO genes VALUES(?,?)","ENSG00000142609","{\"id\":\"ENSG00000142609\",\"symbol\":\"CFAP74\"}");
        }
        assertFalse(reader.entity(database,"genes","CFAP74").has("openTargetsGeneId"));
    }

    @Test void sourceAssociationsRetainSourceFieldsAlongsideParsedAttributes() throws Exception {
        var mapper=new ObjectMapper();
        for (JsonNode fields:List.of(
                mapper.readTree("[{\"field\":\"feature_type\",\"value\":\"exon\"},{\"field\":\"source\",\"value\":\"private\"},{\"field\":\"strand\",\"value\":1},{\"field\":\"gene_id\",\"value\":\"field-value\"},{\"field\":\"contig_rank\",\"value\":0}]"),
                mapper.valueToTree(Map.of("feature_type","exon","source","private","strand",1,"gene_id","field-value","contig_rank",0)))) {
            var record=mapper.createObjectNode();record.set("fields",fields);
            record.putObject("parsedAttributes").put("gene_id","PRIVATE_G1").put("transcript_id","PRIVATE_T1");
            try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
                insert(c,"UPDATE reference_records SET json=? WHERE record_key='r2'",mapper.writeValueAsString(record));
            }
            JsonNode row=((JsonNode)reader.referenceRecords(database,"v1","gene",1,25).get("items")).get(0);
            assertEquals(ReferenceAttributes.present(record.deepCopy()).path("fields"),row.path("fields"));
            assertEquals(record.path("parsedAttributes"),row.path("parsedAttributes"));
        }
    }

    @Test void legacyWrappedExportMetadataExpandsToSelectableSourceAttributes() throws Exception {
        var mapper=new ObjectMapper();var attrs=mapper.readTree(getClass().getResourceAsStream("/reference-attributes/047-liftover.json"));
        var record=mapper.createObjectNode().put("resourceId","gnomad_sv").put("attributePresentationVersion",1);record.set("parsedAttributes",attrs);
        record.putObject("fields").set("sourceAttributes",attrs.path("sourceAttributes"));
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE reference_records SET json=? WHERE record_key='r1'",mapper.writeValueAsString(record));
            insert(c,"UPDATE resources SET json=? WHERE resource_id='gnomad_sv'","{\"exportAttributes\":[\"sourceAttributes\",\"liftover\",\"SVTYPE\"]}");
        }
        var resource=reader.exportFields(database,"gnomad_sv").get(0);
        assertFalse(resource.path("complete").asBoolean());
        var fields=resource.path("attributes");
        var names=new java.util.HashSet<String>();fields.forEach(field->names.add(field.asText()));
        assertTrue(names.contains("MALE_AF"));assertTrue(names.contains("liftover.sourceAssembly"));
        assertFalse(names.contains("sourceAttributes"));assertFalse(names.contains("liftover"));
        var row=((JsonNode)reader.referenceRecords(database,"v2","gnomad_sv",1,25).get("items")).get(0);
        assertFalse(row.path("fields").has("sourceAttributes"));
        assertEquals("0.238973",row.path("parsedAttributes").path("MALE_AF").asText());
    }

    @Test void listOmitsInputInfoButClickedSvRetainsIt()throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)){c.createStatement().executeUpdate("UPDATE variants SET json=json_set(json,'$.info.SUPP_VEC','large-input-value')");}
        JsonNode listed=((com.fasterxml.jackson.databind.node.ArrayNode)reader.variants(database,1,25,null,null,null,null,null,null,false,null,null,false,null,null,null,null,null,null).get("items")).get(0);
        assertFalse(listed.has("info"));assertEquals("large-input-value",reader.variant(database,"v1").path("info").path("SUPP_VEC").asText());
        assertFalse(listed.path("annotations").get(0).has("inputCoordinates"));
    }

    @Test void annotatedOnlyCountsDistinctInputsAndExcludesUnmatchedVariants() throws Exception {
        try (Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)","v3",3,3,"unmatched","1",600,700,"DEL",101,null,0,"{\"id\":\"unmatched\"}");
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v2","r1","second",100,.5,.2,.2,"calculated",1,1,"[]");
        }
        assertEquals(3L, reader.variants(database,1,25,null,null,null,null,null,null,false,null,null,false,null,null,null,null,null,null).get("total"));
        assertEquals(2L, reader.variants(database,1,25,null,null,null,null,null,null,true,null,null,false,null,null,null,null,null,null).get("total"));
    }

    @Test void legacyCompleteSegdupMetadataIsExpandedForExportWithoutChangingSource() throws Exception {
        String source="589 chr1 614573 626782 chr1:223888834 0 + chr1 223888834 223900984 12150 49 1000 N/A N/A N/A N/A align_both/0014/both0071908 12271 12 183 12088 11851 237 162 75 0.980394 0.979421 0.019867 0.0199042";
        try (Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"INSERT INTO resources VALUES(?,?)","segdup","{\"label\":\"UCSC genomicSuperDups\",\"exportAttributes\":[\"originalRecord\",\"start\",\"contig_rank\"]}");
            insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)","sd1","segdup","UCSC genomicSuperDups","sd1",new ObjectMapper().writeValueAsString(Map.of("resourceId","segdup","parsedAttributes",Map.of("originalRecord",source))));
        }
        var resource=reader.exportFields(database,"segdup").get(0);
        assertFalse(resource.path("complete").asBoolean());
        var attributes=resource.path("attributes");
        var names=new java.util.HashSet<String>();attributes.forEach(n->names.add(n.asText()));
        assertTrue(names.contains("fracMatch"));assertTrue(names.contains("otherStart"));
        assertFalse(names.contains("originalRecord"));assertFalse(names.contains("start"));
        try (Connection c=DriverManager.getConnection("jdbc:sqlite:"+database);var q=c.createStatement();var r=q.executeQuery("SELECT json FROM reference_records WHERE record_key='sd1'")) {
            assertTrue(r.next());assertTrue(r.getString(1).contains("originalRecord"));
        }
    }

    @Test void explicitNormalizedExportMetadataRemainsComplete() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE resources SET json=? WHERE resource_id='gnomad_sv'","{\"exportAttributes\":[\"AF\",\"liftover.sourceAssembly\"]}");
        }
        var resource=reader.exportFields(database,"gnomad_sv").get(0);
        assertTrue(resource.path("complete").asBoolean());
        assertTrue(resource.path("attributes").toString().contains("liftover.sourceAssembly"));
    }

    @BeforeEach void createIndexedResults() throws Exception {
        database = directory.resolve("results.sqlite");
        try (Connection c = DriverManager.getConnection("jdbc:sqlite:" + database)) {
            for (String sql : List.of(
                    "CREATE TABLE variants(variant_key TEXT PRIMARY KEY,ordinal INTEGER,row INTEGER,id TEXT,chrom TEXT,start INTEGER,end INTEGER,type TEXT,length INTEGER,af REAL,carrier_count INTEGER,json TEXT)",
                    "CREATE TABLE reference_records(record_key TEXT PRIMARY KEY,resource_id TEXT,resource TEXT,record_id TEXT,json TEXT)",
                    "CREATE TABLE hits(variant_key TEXT,record_key TEXT,sub_event TEXT,bp INTEGER,input_fraction REAL,reference_fraction REAL,reciprocal_overlap REAL,metric_status TEXT,type_match INTEGER,retained INTEGER,filter_reasons TEXT)",
                    "CREATE TABLE genes(gene_id TEXT PRIMARY KEY,json TEXT)",
                    "CREATE TABLE resources(resource_id TEXT PRIMARY KEY,json TEXT)",
                    "CREATE TABLE variant_genes(variant_key TEXT,gene_id TEXT,resource TEXT)")) c.createStatement().execute(sql);
            insert(c, "INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", "v1", 1, 1,"duplicate","1",100,200,"DEL",101,null,1,"{\"id\":\"duplicate\",\"chrom\":\"1\",\"start\":100,\"end\":200,\"type\":\"DEL\",\"length\":101}");
            insert(c, "INSERT INTO variants VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", "v2", 2, 2,"duplicate","1",300,500,"DUP",201,0.0,2,"{\"id\":\"duplicate\",\"chrom\":\"1\",\"start\":300,\"end\":500,\"type\":\"DUP\",\"length\":201,\"af\":0}");
            insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)","r1","gnomad_sv","gnomAD","known1","{\"recordId\":\"known1\",\"parsedAttributes\":{\"AF\":0.8}}");
            insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)","r2","gene","GENCODE","gene1","{\"recordId\":\"gene1\",\"fields\":[{\"field\":\"gene_name\",\"value\":\"ABC\"}]}");
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v1","r1","main",50,.5,.1,.1,"calculated",0,0,"[\"type_mismatch\"]");
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v2","r1","main",100,.5,.2,.2,"calculated",1,1,"[]");
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v1","r2","main",null,null,null,null,"not_applicable",null,1,"[]");
            insert(c,"INSERT INTO genes VALUES(?,?)","gene1","{\"id\":\"gene1\",\"symbol\":\"ABC\"}");
            insert(c,"INSERT INTO resources VALUES(?,?)","gnomad_sv","{\"category\":\"known_sv\"}");
            insert(c,"INSERT INTO resources VALUES(?,?)","gene","{\"category\":\"gene\"}");
            insert(c,"INSERT INTO variant_genes VALUES(?,?,?)","v1","gene1","GENCODE");
        }
    }

    void insert(Connection c,String sql,Object...values) throws Exception {
        try(PreparedStatement q=c.prepareStatement(sql)){for(int i=0;i<values.length;i++)q.setObject(i+1,values[i]);q.executeUpdate();}
    }

    @Test void knownSvTableContainsOnlyRetainedKnownReferencesWithStableIdsAndDistinctInputCounts() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE reference_records SET json=? WHERE record_key='r1'", "{\"referenceCoordinates\":{\"chrom\":\"1\",\"start\":100,\"end\":500},\"referenceType\":\"DUP\",\"objectRef\":{\"path\":\"not-loaded-in-list\"}}");
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v2","r1","second",100,.5,.2,.2,"calculated",1,1,"[]");
            for(String key:List.of("filtered","unused")) {
                insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)",key,"gnomad_sv","gnomAD",key,"{}");
            }
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v1","filtered","main",1,.1,.1,.1,"calculated",0,0,"[]");
        }
        var page=reader.entitiesPage(database,"reference_records",1,25);
        assertEquals(1L,page.get("total"));
        JsonNode items=(JsonNode)page.get("items");assertEquals(1,items.size());
        JsonNode known=items.get(0);
        assertEquals("r1",known.path("id").asText());assertEquals("known1",known.path("recordId").asText());
        assertEquals("gnomAD",known.path("resource").asText());assertEquals(1,known.path("variantCount").asInt());
        assertEquals(100,known.path("start").asInt());assertEquals("DUP",known.path("type").asText());
        assertEquals(1,reader.entities(database,"reference_records",1,100).size());
        assertTrue(((JsonNode)reader.entitiesPage(database,"reference_records",2,1).get("items")).isEmpty());
        assertNull(reader.entity(database,"reference_records","r2"));
        assertNull(reader.entity(database,"reference_records","filtered"));
        assertEquals("ABC",reader.entities(database,"genes",1,25).get(0).path("symbol").asText());
    }

    @Test void knownSvDetailKeepsReferenceIdentityAndCountsInputsWithRepeatedDisplayIdsSeparately() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE hits SET retained=1 WHERE record_key='r1'");
            insert(c,"UPDATE reference_records SET json=? WHERE record_key='r1'", "{\"referenceCoordinates\":{\"chrom\":\"1\",\"start\":50,\"end\":600},\"referenceType\":\"DUP\",\"parsedAttributes\":{\"AF\":0,\"CLNSIG\":\"Benign\",\"CLNREVSTAT\":\"reviewed\"}}");
            insert(c,"INSERT INTO resources VALUES(?,?)","other","{\"category\":\"known_sv\"}");
            insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)","r3","other","Other","known1","{}");
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v1","r3","main",1,.1,.1,.1,"calculated",1,1,"[]");
        }
        assertEquals(2L,reader.entitiesPage(database,"reference_records",1,1).get("total"));
        JsonNode known=reader.entity(database,"reference_records","r1");
        assertEquals("r1",known.path("id").asText());assertEquals("gnomAD",known.path("resource").asText());
        assertEquals(2,known.path("variantCount").asInt());assertEquals(2,known.path("variantIds").size());
        assertEquals("duplicate",known.path("variantIds").get(0).asText());
        assertEquals(0,known.path("attributes").path("AF").asDouble());
        assertEquals("Benign",known.path("clinicalSignificance").asText());assertEquals("reviewed",known.path("reviewStatus").asText());
        assertEquals(50,known.path("start").asInt());assertTrue(known.path("externalLinks").isArray());
        assertEquals("Other",reader.entity(database,"reference_records","r3").path("resource").asText());
    }

    @Test void listPreviewsEachResourceAndPreservesFullDetailPagination() throws Exception {
        try (Connection c = DriverManager.getConnection("jdbc:sqlite:" + database)) {
            for (int i=0;i<15;i++) {
                insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)","extra"+i,"gene","GENCODE","feature"+i,"{\"recordId\":\"feature"+i+"\"}");
                insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v2","extra"+i,"main",1,.1,.1,.1,"calculated",null,1,"[]");
            }
        }
        JsonNode listed = ((JsonNode)query(2,null,null,null,false,null).get("items")).get(0);
        assertEquals(16, listed.path("annotationCount").asInt());
        assertEquals(4, listed.path("annotations").size());
        assertEquals(15, listed.path("resourceSummaries").path("GENCODE").path("count").asInt());
        assertEquals(3, listed.path("resourceSummaries").path("GENCODE").path("previewCount").asInt());
        assertFalse(listed.path("annotationsComplete").asBoolean());
        assertEquals(16, reader.variant(database,"v2").path("annotations").size());
        assertEquals(15, ((JsonNode)reader.referenceRecords(database,"v2","gene",1,25).get("items")).size());
    }

    @Test void pointTablePagesAssociationsWithoutCollapsingRepeatedSnpOrReadingOtherResources() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"INSERT INTO resources VALUES(?,?)","gwas_catalog","{\"category\":\"gwas\",\"annotationKind\":\"point\"}");
            insert(c,"UPDATE variants SET json=? WHERE variant_key='v1'", "{\"id\":\"bnd\",\"chrom\":\"1\",\"start\":100,\"end\":100,\"type\":\"BND\",\"subEvents\":[{\"subEvent\":\"1\",\"chrom\":\"1\",\"start\":100,\"end\":100,\"type\":\"BND\"},{\"subEvent\":\"2\",\"chrom\":\"2\",\"start\":300,\"end\":300,\"type\":\"BND\"}]}");
            for(int i=0;i<27;i++) {
                String json="{\"recordId\":\"rs1\",\"referenceCoordinates\":{\"chrom\":\"1\",\"start\":150,\"end\":150},\"sourceEccRow\":"+i+",\"parsedAttributes\":{\"SNPS\":\"rs1\",\"P-VALUE\":\"1E-400\",\"STUDY ACCESSION\":\"GCST"+i+"\"}}";
                insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)","p"+i,"gwas_catalog","GWAS Catalog","rs1",json);
                for(String sub:List.of("1","2"))insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v1","p"+i,sub,1,null,null,null,"anchor",null,1,"[]");
            }
        }
        JsonNode listed = ((JsonNode)query(1,"gwas_catalog",null,null,false,null).get("items")).get(0);
        assertEquals(54, listed.path("annotationCount").asInt());
        assertEquals(27, listed.path("resourceSummaries").path("GWAS Catalog").path("count").asInt());
        assertEquals(List.of("p0", "p1", "p10"), java.util.stream.StreamSupport.stream(
                listed.path("annotations").spliterator(), false).map(node -> node.path("recordKey").asText()).toList());

        var page=reader.referenceRecords(database,"v1","gwas_catalog",1,25);
        assertEquals(27L,page.get("total"));
        JsonNode items=(JsonNode)page.get("items");assertEquals(25,items.size());
        assertEquals("1E-400",items.get(0).path("parsedAttributes").path("P-VALUE").asText());
        assertEquals(List.of("1", "2"), java.util.stream.StreamSupport.stream(items.get(0).path("matchedSubEvents").spliterator(), false).map(n -> n.path("subEvent").asText()).toList());
        assertEquals("2", items.get(0).path("matchedSubEvents").get(1).path("inputCoordinates").path("chrom").asText());
        var detail = reader.annotation(database, "v1", "gwas_catalog", items.get(1).path("recordKey").asText());
        assertEquals("GCST1", detail.path("parsedAttributes").path("STUDY ACCESSION").asText());
        assertEquals(items.get(1).path("matchedSubEvents"), detail.path("matchedSubEvents"));
        assertEquals(2,((JsonNode)reader.referenceRecords(database,"v1","gwas_catalog",2,25).get("items")).size());
        assertEquals(0L,reader.referenceRecords(database,"v2","gwas_catalog",1,25).get("total"));
        assertNull(reader.referenceRecords(database,"missing","gwas_catalog",1,25));
        assertEquals(0L,reader.genomeLocus(database,"v1",null,1,25).path("total").asLong());
    }

    @Test void referenceDetailUsesTheMatchedEndpointRatherThanTheParentAnchor() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE variants SET json=? WHERE variant_key='v1'", """
                    {"id":"bnd","chrom":"1","start":100,"end":100,"type":"BND","subEvents":[
                    {"subEvent":"local","chrom":"1","start":100,"end":100,"type":"BND"},
                    {"subEvent":"remote","chrom":"2","start":300,"end":300,"type":"BND"}]}
                    """);
            insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)","remote-association","gwas_catalog","GWAS Catalog","rs2",
                    "{\"referenceCoordinates\":{\"chrom\":\"2\",\"start\":300,\"end\":300}}");
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v1","remote-association","remote",null,null,null,null,"anchor",null,1,"[]");
        }
        var detail=reader.annotation(database,"v1","gwas_catalog","remote-association");
        assertEquals("remote", detail.path("subEvent").asText());
        assertEquals("2", detail.path("inputCoordinates").path("chrom").asText());
        assertEquals(300, detail.path("inputCoordinates").path("start").asInt());
    }

    Map<String,Object> query(int page,String resource,String resourceQuery,Double af,boolean missing,Boolean typeMatch) throws Exception {
        return reader.variants(database,page,1,null,null,null,null,null,resource,false,af,af,missing,resourceQuery,typeMatch,null,null,null,null);
    }

    @Test void duplicateDisplayIdsResolveByStableKeyAndHydrateTheCurrentInput() throws Exception {
        assertEquals(100,reader.variant(database,"v1").path("start").asInt());
        JsonNode v=reader.variant(database,"v2");
        assertEquals(300,v.path("start").asInt());
        assertEquals("v2",v.path("annotations").get(0).path("variantKey").asText());
        assertEquals(300,v.path("annotations").get(0).path("inputCoordinates").path("start").asInt());
        assertNull(reader.annotation(database,"v1","gnomAD","absent"));
    }

    @Test void sqlPaginationAndResourceScopedSearchDoNotReadTheLegacyJson() throws Exception {
        assertEquals(2L,query(1,null,null,null,false,null).get("total"));
        assertEquals("v2",((JsonNode)query(2,null,null,null,false,null).get("items")).get(0).path("variantKey").asText());
        assertTrue(((JsonNode)query(Integer.MAX_VALUE,null,null,null,false,null).get("items")).isEmpty());
        assertEquals(0L,query(1,"gnomAD","ABC",null,false,null).get("total"));
        assertEquals(1L,query(1,"gnomad_sv","known1",null,false,null).get("total"));
    }

    @Test void inputAfZeroAndMissingRemainDistinctFromReferenceFrequency() throws Exception {
        assertEquals(1L,query(1,null,null,0.0,false,null).get("total"));
        assertEquals(1L,query(1,null,null,null,true,null).get("total"));
        assertEquals(0L,query(1,null,null,.8,false,null).get("total"));
    }

    @Test void relaxingKnownSvFiltersReevaluatesRawCandidatesWhileTypeFilterRetainsGeneEvidence() throws Exception {
        assertEquals(1L,query(1,"gnomAD",null,null,false,null).get("total"));
        assertEquals(2L,query(1,"gnomAD",null,null,false,false).get("total"));
        assertEquals(1L,query(1,"gnomAD",null,null,false,true).get("total"));
        assertEquals(2L,query(1,null,null,null,false,true).get("total"));
    }

    @Test void objectReferencesHydrateOnlyOnAnnotationDetailAndVerifyTheirDigest() throws Exception {
        byte[] content = "{\"recordId\":\"known1\",\"parsedAttributes\":{\"AF\":0.8}}".getBytes(java.nio.charset.StandardCharsets.UTF_8);
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (GZIPOutputStream gzip = new GZIPOutputStream(bytes)) { gzip.write(content); }
        Path object = directory.resolve("objects/records/gnomad_sv/aa.jsonl.gz");
        ByteArrayOutputStream prefix = new ByteArrayOutputStream();
        try(GZIPOutputStream gzip=new GZIPOutputStream(prefix)){gzip.write("{\"neighbor\":true}".getBytes());}
        Files.createDirectories(object.getParent());
        ByteArrayOutputStream shard=new ByteArrayOutputStream();shard.write(prefix.toByteArray());shard.write(bytes.toByteArray());Files.write(object,shard.toByteArray());
        String digest = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(content));
        String compact = "{\"recordId\":\"known1\",\"objectRef\":{\"path\":\"objects/records/gnomad_sv/aa.jsonl.gz\",\"offset\":"+prefix.size()+",\"size\":" + bytes.size() + ",\"sha256\":\"" + digest + "\"}}";
        try (Connection c = DriverManager.getConnection("jdbc:sqlite:" + database)) {
            insert(c, "UPDATE reference_records SET json=? WHERE record_key='r1'", compact);
        }
        JsonNode listed = reader.variant(database,"v2").path("annotations").get(0);
        assertFalse(listed.has("parsedAttributes"));
        assertEquals(.8, reader.annotation(database,"v2","gnomAD","r1").path("parsedAttributes").path("AF").asDouble());
        assertEquals(.8, reader.entity(database,"reference_records","r1").path("attributes").path("AF").asDouble());
        Files.writeString(object,"corrupt");
        assertThrows(java.io.IOException.class, () -> reader.annotation(database,"v2","gnomAD","r1"));
    }

    @Test void objectReferencesCannotEscapeTheTaskDirectory() throws Exception {
        try (Connection c = DriverManager.getConnection("jdbc:sqlite:" + database)) {
            insert(c,"UPDATE reference_records SET json=? WHERE record_key='r1'", "{\"objectRef\":{\"path\":\"../outside.gz\",\"offset\":0,\"size\":1,\"sha256\":\"bad\"}}");
        }
        assertThrows(java.io.IOException.class, () -> reader.annotation(database,"v2","gnomAD","r1"));
    }

    @Test void commaSeparatedFilterReasonsAndPointRatiosRemainReadable() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE hits SET filter_reasons=?,input_fraction=NULL,reference_fraction=NULL,reciprocal_overlap=NULL WHERE variant_key='v2'", "low_overlap,type_mismatch");
        }
        JsonNode detail=reader.annotation(database,"v2","gnomAD","r1");
        assertEquals("low_overlap",detail.path("filterReasons").get(0).asText());
        assertEquals(2,detail.path("filterReasons").size());
        assertEquals(1L,reader.variants(database,1,25,null,null,null,null,null,"gnomad_sv",false,null,null,false,null,true,null,.5,.5,.5).get("total"));
    }

    @Test void genomeLocusPagesRetainedCoordinateRecordsWithoutLoadingSourceObjects() throws Exception {
        try(Connection c=DriverManager.getConnection("jdbc:sqlite:"+database)) {
            insert(c,"UPDATE reference_records SET json=? WHERE record_key='r1'", "{\"recordId\":\"known1\",\"referenceCoordinates\":{\"chrom\":\"chr1\",\"start\":250,\"end\":600},\"referenceType\":\"DUP\",\"sourceEccRow\":7,\"objectRef\":{\"path\":\"missing-object\"}}");
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v2","r1","second",100,.5,.2,.2,"calculated",1,1,"[]");
            insert(c,"INSERT INTO reference_records VALUES(?,?,?,?,?)","r3","regulatory","Enhancer","enhancer1","{\"referenceCoordinates\":{\"chrom\":\"chr1\",\"start\":301,\"end\":350},\"sourceEccRow\":2}");
            insert(c,"INSERT INTO hits VALUES(?,?,?,?,?,?,?,?,?,?,?)","v2","r3","main",50,.5,.2,.2,"calculated",null,1,"[]");
        }
        JsonNode first=reader.genomeLocus(database,"v2",null,1,1);
        assertEquals("task_retained_matches",first.path("scope").asText());
        assertEquals(2,first.path("total").asInt());
        assertTrue(first.path("hasNext").asBoolean());
        assertTrue(first.path("truncated").asBoolean());
        assertEquals("v2",first.path("selectedSv").path("variantKey").asText());
        JsonNode interval=first.path("tracks").get(0).path("intervals").get(0);
        assertEquals("known1",interval.path("recordId").asText());
        assertEquals(250,interval.path("start").asInt());
        assertFalse(interval.has("objectRef"));
        assertFalse(interval.has("parsedAttributes"));
        JsonNode second=reader.genomeLocus(database,"v2",null,2,1);
        assertEquals("enhancer1",second.path("tracks").get(0).path("intervals").get(0).path("recordId").asText());
        assertFalse(second.path("hasNext").asBoolean());
        assertEquals(1,reader.genomeLocus(database,"v2","gnomad_sv",1,100).path("total").asInt());
        assertEquals(0,reader.genomeLocus(database,"v1",null,1,100).path("total").asInt(),"Filtered and missing-coordinate records are not fabricated as tracks");
        assertNull(reader.genomeLocus(database,"absent",null,1,100));
    }

    @Test void sqliteVmDeadlineInterruptsCpuQueriesRatherThanOnlyLockWaits() throws Exception {
        org.springframework.test.util.ReflectionTestUtils.setField(reader,"queryTimeoutSeconds",1);
        var method=SqliteResultReader.class.getDeclaredMethod("connect",Path.class);method.setAccessible(true);
        long started=System.nanoTime();
        try(Connection connection=(Connection)method.invoke(reader,database);var query=connection.createStatement()){
            var error=assertThrows(java.sql.SQLException.class,()->query.executeQuery("WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<100000000) SELECT sum(x) FROM n"));
            assertEquals(9,error.getErrorCode());
        }
        assertTrue((System.nanoTime()-started)/1e9<5,"CPU-heavy read must stop within the configured budget");
    }
}
