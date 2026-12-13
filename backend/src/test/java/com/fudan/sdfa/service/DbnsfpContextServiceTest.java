package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import edu.sysu.pmglab.bytecode.Bytes;
import edu.sysu.pmglab.ecc.ECCOutputOption;
import edu.sysu.pmglab.ecc.ECCWriter;
import edu.sysu.pmglab.ecc.meta.ECCOptionItem;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.util.ReflectionTestUtils;
import java.nio.file.*;
import java.sql.DriverManager;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class DbnsfpContextServiceTest {
    /** 各测试使用的临时资源目录。 */
    @TempDir Path directory;
    /** 验证两个组装的绑定独立列出，并在路径不可用时报告未就绪。 */
    @Test void bothAssemblyBindingsAreListedIndependently() throws Exception {
        var service=new DbnsfpContextService(new ObjectMapper(),mock(FileService.class));
        var rows=service.catalogEntries();
        assertEquals(2,rows.size());
        assertEquals("GRCh38",rows.get(0).path("assembly").asText());
        assertEquals("GRCh37",rows.get(1).path("assembly").asText());
        assertFalse(rows.get(1).path("available").asBoolean());
        assertEquals("site_context",rows.get(0).path("kind").asText());
        assertTrue(rows.get(0).path("unavailableReason").asText().contains("not configured"));
        ReflectionTestUtils.setField(service,"contextPath",directory.resolve("missing.ecc").toString());
        ReflectionTestUtils.setField(service,"release","5.4a");
        rows=service.catalogEntries();
        assertEquals("5.4a",rows.get(0).path("release").asText());
        assertTrue(rows.get(0).path("unavailableReason").asText().contains("not accessible"));
        assertEquals("restricted",rows.get(0).path("license").path("redistribution").asText());
    }
    /** 验证直方图不会覆盖成请求以外的资源代次。 */
    @Test void histogramCannotRelabelAnotherGeneration() throws Exception {
        var service=new DbnsfpContextService(new ObjectMapper(),mock(FileService.class));
        Path artifact=directory.resolve("histogram.json");Files.writeString(artifact,"{\"generation\":\"other\"}");
        assertThrows(Exception.class,()->ReflectionTestUtils.invokeMethod(service,"normalizeHistogram",artifact,new ObjectMapper().createObjectNode(),"expected"));
        assertEquals("other",new ObjectMapper().readTree(artifact.toFile()).path("generation").asText());
    }
    /** 验证任务摘要保留空值与绑定代次。 */
    @Test void oldTaskIsNotSelectedAndSummaryPreservesMissingWithGeneration() throws Exception {
        checkSummaryAndCursor("GRCh38");
    }
    /** 验证 GRCh37 任务固定使用对应组装的绑定。 */
    @Test void grch37TaskUsesItsOwnBindingForSummaryAndCursor() throws Exception {
        checkSummaryAndCursor("GRCh37");
    }
    /** 旧任务摘要没有 sub_event 列；空端点选择仍须允许查询和导出。 */
    @Test void legacySingleEventSummaryWithoutSubEventColumnRemainsReadable() throws Exception {
        FileService files=mock(FileService.class);when(files.getTaskOutputDirectory("task")).thenReturn(directory);
        var mapper=new ObjectMapper();var service=new DbnsfpContextService(mapper,files);
        Path context=directory.resolve("context.ecc"),ecc=directory.resolve("source.ecc");Files.writeString(ecc,"fixture");
        var attrs=Files.readAttributes(ecc,java.nio.file.attribute.BasicFileAttributes.class);String hash=TaskAccessService.digest("index"),generation=TaskAccessService.digest("dbnsfp-context/v1\nsource\n"+hash+"\nschema");
        Map<String,String> metadata=new LinkedHashMap<>();metadata.put("version","dbnsfp-context/v2");metadata.put("assembly","GRCh38");metadata.put("generation",generation);metadata.put("ecc",ecc.toRealPath().toString());metadata.put("eccSha256","source");metadata.put("schemaSha256","schema");metadata.put("indexSha256",hash);metadata.put("records","10");metadata.put("size",Long.toString(attrs.size()));metadata.put("mtime",attrs.lastModifiedTime().toString());metadata.put("fileKey",String.valueOf(attrs.fileKey()));metadata.put("release","5.4a");
        writeContext(context,metadata,"index");ReflectionTestUtils.setField(service,"contextPath",context.toString());
        mapper.writeValue(directory.resolve("dbnsfp.json").toFile(),mapper.createObjectNode().put("generation",generation).put("status","READY"));
        try(var c=DriverManager.getConnection("jdbc:sqlite:"+directory.resolve("dbnsfp.sqlite"));var q=c.createStatement()) {
            q.execute("CREATE TABLE summary(variant_key TEXT PRIMARY KEY,ordinal INTEGER,chrom TEXT,start INTEGER,end INTEGER,type TEXT,region_kind TEXT,source_records INTEGER,unique_sites INTEGER,scored_records INTEGER,missing_records INTEGER,finite_elements INTEGER,nan_elements INTEGER,infinite_elements INTEGER,element_min REAL,element_mean REAL,element_max REAL)");
            q.execute("INSERT INTO summary VALUES('v000000001',1,'1',100,100,'DEL','parser_interval_inclusive',2,2,2,0,2,0,0,1,2,3)");
        }
        var item=service.summary("task",List.of("v000000001")).path("items").get(0);
        assertEquals("",item.path("subEvent").asText());
        var request=mapper.createObjectNode().put("mode","dbnsfp-records").put("subEvent","");request.putArray("variantKeys").add("v000000001");request.putArray("fields").add("CADD_raw");
        var checked=service.validateExport("task",request);
        assertFalse(checked.has("subEvent"));assertEquals(generation,checked.path("generation").asText());
        assertNull(ReflectionTestUtils.invokeMethod(service,"validatedSubEvent",""));
    }
    /** 验证指定组装的绑定、摘要、分页游标和损坏拒绝行为。 */
    private void checkSummaryAndCursor(String assembly) throws Exception {
        FileService files=mock(FileService.class);when(files.getTaskOutputDirectory("task")).thenReturn(directory);
        var mapper=new ObjectMapper();var service=new DbnsfpContextService(mapper,files);
        assertEquals("NOT_SELECTED",service.summary("task",List.of("v000000001")).path("status").asText());
        Path context=directory.resolve("context.ecc"),ecc=directory.resolve("source.ecc");Files.writeString(ecc,"fixture");
        var attrs=Files.readAttributes(ecc,java.nio.file.attribute.BasicFileAttributes.class);String hash=TaskAccessService.digest("index"),generation=TaskAccessService.digest("dbnsfp-context/v1\nsource\n"+hash+"\nschema");
        Map<String,String> metadata=new LinkedHashMap<>();metadata.put("version","dbnsfp-context/v2");metadata.put("assembly",assembly);metadata.put("generation",generation);metadata.put("ecc",ecc.toRealPath().toString());metadata.put("eccSha256","source");metadata.put("schemaSha256","schema");metadata.put("indexSha256",hash);metadata.put("records","10");metadata.put("size",Long.toString(attrs.size()));metadata.put("mtime",attrs.lastModifiedTime().toString());metadata.put("fileKey",String.valueOf(attrs.fileKey()));metadata.put("release","5.4a");
        writeContext(context,metadata,"index");
        ReflectionTestUtils.setField(service,assembly.equals("GRCh37")?"context37Path":"contextPath",context.toString());
        assertTrue(service.catalogEntries().get(assembly.equals("GRCh37")?1:0).path("available").asBoolean());
        mapper.writeValue(directory.resolve("dbnsfp.json").toFile(),mapper.createObjectNode().put("generation",generation).put("status","READY"));
        try(var c=DriverManager.getConnection("jdbc:sqlite:"+directory.resolve("dbnsfp.sqlite"))) {
            c.createStatement().execute("CREATE TABLE summary(variant_key TEXT,sub_event TEXT,ordinal INTEGER,chrom TEXT,start INTEGER,end INTEGER,type TEXT,region_kind TEXT,source_records INTEGER,unique_sites INTEGER,scored_records INTEGER,missing_records INTEGER,finite_elements INTEGER,nan_elements INTEGER,infinite_elements INTEGER,element_min REAL,element_mean REAL,element_max REAL,PRIMARY KEY(variant_key,sub_event))");
            c.createStatement().execute("INSERT INTO summary VALUES('v000000001','local',1,'1',100,100,'BND','breakpoint_point',0,0,0,0,0,0,0,NULL,NULL,NULL)");
            c.createStatement().execute("INSERT INTO summary VALUES('v000000001','remote',2,'15',200,200,'BND','breakpoint_point',1,1,1,0,1,0,0,0.5,0.5,0.5)");
        }
        var result=service.summary("task",List.of("v000000001"));
        assertEquals(generation,result.path("generation").asText());
        assertEquals(2,result.path("items").size());assertEquals("remote",result.path("items").get(1).path("subEvent").asText());
        assertEquals(0,result.path("items").get(0).path("sourceRecords").asLong());
        assertTrue(result.path("items").get(0).path("elementMean").isNull());
        var page=service.summaryPage("task",1,25);assertEquals(1,page.path("items").size());assertEquals(2,page.path("items").get(0).path("subEvents").size());
        var exportRequest=mapper.createObjectNode().put("mode","dbnsfp-records").put("subEvent","remote");exportRequest.putArray("variantKeys").add("v000000001");exportRequest.putArray("fields").add("CADD_raw");
        assertEquals("remote",service.validateExport("task",exportRequest).path("subEvent").asText());
        assertEquals("READY",service.fields("task").path("status").asText());
        when(files.getTaskOutputDirectory("other")).thenReturn(directory);
        var cursor=mapper.createObjectNode().put("taskId","other").put("generation",generation).put("key","v000000001").put("fields","CADD_raw").put("after",1);
        cursor.put("regionHash",TaskAccessService.digest(mapper.writeValueAsString(result.path("items").get(0))));
        String token=java.util.Base64.getUrlEncoder().encodeToString(mapper.writeValueAsBytes(cursor));
        assertThrows(IllegalArgumentException.class,()->service.records("task","v000000001",token,50,"CADD_raw"));
        cursor.put("taskId","task").put("after",10);
        String huge=java.util.Base64.getUrlEncoder().encodeToString(mapper.writeValueAsBytes(cursor));
        assertThrows(IllegalArgumentException.class,()->service.records("task","v000000001",huge,50,"CADD_raw"));
        cursor.put("after","1");
        String text=java.util.Base64.getUrlEncoder().encodeToString(mapper.writeValueAsBytes(cursor));
        assertThrows(IllegalArgumentException.class,()->service.records("task","v000000001",text,50,"CADD_raw"));
        writeContext(context,metadata,"tampered-index");
        assertFalse(service.fields("task").path("available").asBoolean());
        assertThrows(Exception.class,()->service.summary("task",List.of("v000000001")));
        assertThrows(IllegalArgumentException.class,()->service.summary("task",java.util.Collections.nCopies(101,"v1")));
    }

    /** 创建仅含 dbNSFP 元数据和索引 Bytes 的 ECC 绑定夹具。 */
    private void writeContext(Path path,Map<String,String> metadata,String index) throws Exception {
        ECCOutputOption option=new ECCOutputOption(path.toFile());option.addOption(ECCOptionItem.of("DBNSFP_CONTEXT_META",metadata));option.addOption(ECCOptionItem.of("DBNSFP_CONTEXT_INDEX",new Bytes(index)));
        try(ECCWriter writer=option.instance()){}
    }
}
