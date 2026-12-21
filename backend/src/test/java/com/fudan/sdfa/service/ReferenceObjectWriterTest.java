package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import com.fudan.sdfa.config.SvlinkLimitsProperties;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.io.IOException;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;

class ReferenceObjectWriterTest {
    @TempDir Path root;

    @Test void acceptsExactly256MiBAndReportsTheFullSizeAtOneByteOver() throws Exception {
        var mapper = new ObjectMapper();
        var writer = new ReferenceObjectWriter(mapper, root);
        var record = mapper.createObjectNode().put("recordKey", "gene:aa01")
                .put("recordId", "ENSG1").put("resourceId", "gene")
                .put("first", "").put("second", "").put("third", "").put("tail", "");
        int limit = 256 * 1024 * 1024;
        int payloadSize = limit - mapper.writeValueAsBytes(record).length;
        String payload = "x".repeat(payloadSize / 3);
        record.put("first", payload).put("second", payload).put("third", payload)
                .put("tail", "x".repeat(payloadSize % 3));
        var objectRef = writer.put(record).path("objectRef");
        Path path = root.resolve(objectRef.path("path").asText());
        byte[] originalMember = Files.readAllBytes(path);

        record.put("tail", record.path("tail").asText() + "x");
        IOException error = assertThrows(IOException.class, () -> writer.put(record));
        assertTrue(error.getMessage().contains("serializedBytes=268435457 limitBytes=268435456"), error.getMessage());
        assertTrue(error.getMessage().contains("resourceId=gene recordKey=gene:aa01 recordId=ENSG1"), error.getMessage());
        assertArrayEquals(originalMember, Files.readAllBytes(path));
    }

    @Test void reportsUtf8AndEscapedBytesEvenAfterCrossingTheLimit() throws Exception {
        var mapper = new ObjectMapper();
        var limits = new SvlinkLimitsProperties();
        limits.setMaxRecordObjectBytes(128);
        var writer = new ReferenceObjectWriter(mapper, root, new ReferenceRecordJson(mapper, limits));
        String payload = "\u6C49\t\"\\\u00E9".repeat(4000);
        var record = mapper.createObjectNode().put("recordKey", "source:aa").put("resourceId", "source")
                .put("recordId", "bad\nrecord").put("attributes", payload);
        byte[] expected = mapper.writeValueAsBytes(record);

        IOException error = assertThrows(IOException.class, () -> writer.put(record));
        assertTrue(error.getMessage().contains("serializedBytes=" + expected.length + " limitBytes=128"),
                error.getMessage());
        assertTrue(error.getMessage().contains("recordId=bad?record"));
        assertFalse(error.getMessage().contains(payload));
        assertFalse(Files.exists(root.resolve("objects")));
    }

    @Test void sourceNormalizationMatchesLegacyForVcfBedGtfAndTypedGwasAttributes() throws Exception {
        ObjectMapper mapper=new ObjectMapper();ArrayNode input=mapper.createArrayNode();
        String[] raws={
            "1\t10\t20\tref:ALT2\tchr1\t10\toriginal\tN\t<DEL>,<DUP>\t42\tPASS\tAF=0,0.15;END=20;SVTYPE=DUP;FLAG\tGT\t0/1",
            "1\t11\t20\tEH38E123\tchr1\t10\t20\tEH38E123\t0\t.\t10\t20\t255,0,0\tPLS",
            "gene_id \"ENSG1.2\"; gene_name \"BRCA 汉字\";",
            "{\"P-VALUE\":\"1E-400\",\"OR or BETA\":-0.4,\"FLAG\":true,\"nested\":[1,2],\"missing\":null}",
            "1\t10\t20\tknown\t1\t10\tsource\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=20;AF=2"
        };
        String[] ids={"ref:ALT2","EH38E123","ENSG1.2","rs123","known"};
        ReferenceObjectWriter writer=new ReferenceObjectWriter(mapper,root);ArrayNode expected=mapper.createArrayNode();
        for(int i=0;i<raws.length;i++){
            ObjectNode r=input.addObject().put("recordKey","resource:"+i).put("recordId",ids[i]).put("resourceId","resource").put("resourceLabel","资源").put("rawAttributes",raws[i]);r.putObject("fields").put("attributes",raws[i]).put("name","name");
            ObjectNode result=r.deepCopy();writer.normalize(result);expected.add(result);
        }
        Path fixture=root.resolve("input.json"),actual=root.resolve("actual.json");mapper.writeValue(fixture.toFile(),input);mapper.writeValue(actual.toFile(),expected);
        String code="""
            import json,sys
            from pathlib import Path
            from svlink_report_export.build_full_report import normalize_record
            expected=[normalize_record(r) for r in json.loads(Path(sys.argv[1]).read_text())]
            actual=json.loads(Path(sys.argv[2]).read_text())
            for a,b in zip(expected,actual):assert a==b,(a,b)
            assert 'GT' not in actual[0]['rawAttributes']
            assert actual[0]['frequency']['value']==0.15
            """;
        var p=new ProcessBuilder(Path.of("../build/dbnsfp-python/bin/python").toAbsolutePath().toString(),"-c",code,fixture.toString(),actual.toString()).redirectErrorStream(true).start();
        String output=new String(p.getInputStream().readAllBytes(),StandardCharsets.UTF_8);assertEquals(0,p.waitFor(),output);
    }
}
