package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class ReferenceAttributesTest {
    final ObjectMapper mapper=new ObjectMapper();
    @Test void legacySegdupContainerIsStrictlyRecognizedDespitePresentationMarker() throws Exception {
        var source=(com.fasterxml.jackson.databind.node.ObjectNode)mapper.readTree(getClass().getResourceAsStream("/reference-attributes/legacy-segdup-container.json"));
        var record=source.deepCopy();ReferenceAttributes.present(record);
        assertEquals("10000",record.path("parsedAttributes").path("otherStart").asText());
        assertEquals("0.979191",record.path("parsedAttributes").path("fracMatch").asText());
        assertEquals(29,record.path("parsedAttributes").size());assertTrue(record.path("fields").isEmpty());
        assertEquals(source.path("rawAttributes"),record.path("rawAttributes"));
        assertEquals(source.path("referenceCoordinates"),record.path("referenceCoordinates"));
        var once=record.deepCopy();ReferenceAttributes.present(record);assertEquals(once,record);
        for(String invalid:java.util.List.of(
                source.path("rawAttributes").asText().replace("chr18\t10028", "chr18\t10027"),
                source.path("rawAttributes").asText().replace("chr10:10000\t", "another-id\t"),
                source.path("rawAttributes").asText().replace("chr18\t", "chr19\t"),
                source.path("rawAttributes").asText()+"\textra",
                source.path("rawAttributes").asText().replace('\t',' '))) {
            var unknown=source.deepCopy().put("rawAttributes",invalid);
            assertTrue(ReferenceAttributes.present(unknown).path("parsedAttributes").isEmpty(),invalid);
        }
        var unrelated=source.deepCopy().put("resourceId","unrelated").put("resource","unrelated");
        assertTrue(ReferenceAttributes.present(unrelated).path("parsedAttributes").isEmpty());
    }
    @Test void nestedSourceWrappersNormalizeOnceAndKeepTypedTopLevelValues() throws Exception {
        var record=mapper.createObjectNode().put("resourceId","dbvar").put("attributePresentationVersion",1);
        record.set("parsedAttributes",mapper.readTree("{\"sourceAttributes\":{\"sourceAttributes\":{\"AF\":0.1,\"DESC\":\"A%252FB\"},\"liftover\":{\"targetAssembly\":\"GRCh38\"}},\"AF\":0,\"liftover\":{\"targetAssembly\":\"GRCh37\",\"validated\":false}}"));
        record.putObject("fields").put("liftover","{\"targetAssembly\":\"GRCh37\"}");
        ReferenceAttributes.present(record);
        var attrs=record.path("parsedAttributes");
        assertEquals(0,attrs.path("AF").intValue());assertTrue(attrs.path("AF").isNumber());
        assertEquals("A%2FB",attrs.path("DESC").asText());
        assertEquals("GRCh37",attrs.path("liftover.targetAssembly").asText());
        assertFalse(attrs.path("liftover.validated").asBoolean(true));assertFalse(attrs.has("sourceAttributes"));
        var once=record.deepCopy();ReferenceAttributes.present(record);assertEquals(once,record);
    }
    @Test void realLiftedSourceAttributesRemainSelectableAndTopLevelWins() throws Exception {
        var source=(com.fasterxml.jackson.databind.node.ObjectNode)mapper.readTree(getClass().getResourceAsStream("/reference-attributes/047-liftover.json"));
        source.put("SVTYPE","DEL");
        for(boolean asString:java.util.List.of(false,true)) {
            var attrs=source.deepCopy();
            if(asString)attrs.put("sourceAttributes",mapper.writeValueAsString(attrs.get("sourceAttributes")));
            String raw=mapper.writeValueAsString(attrs);
            var record=mapper.createObjectNode().put("resourceId","1000g_sv_GRCh37").put("rawAttributes",raw).put("attributePresentationVersion",1);
            record.set("parsedAttributes",attrs);
            ReferenceAttributes.present(record);
            var displayed=record.path("parsedAttributes");
            assertEquals("0.241208",displayed.path("AF").asText());
            assertEquals("DEL",displayed.path("SVTYPE").asText());
            assertEquals("0.238973",displayed.path("MALE_AF").asText());
            assertEquals("GRCh38",displayed.path("liftover.sourceAssembly").asText());
            assertFalse(displayed.path("liftover.variantSemanticsValidated").asBoolean(true));
            assertFalse(displayed.has("sourceAttributes"));assertFalse(displayed.has("liftover"));
            assertEquals(raw,record.path("rawAttributes").asText());
            var once=record.deepCopy();ReferenceAttributes.present(record);assertEquals(once,record);
        }
    }
    @Test void realManagedSegdupColumnsReplaceDuplicatedRawTextAndPreserveRawPayload() throws Exception {
        var attrs=mapper.readTree(getClass().getResourceAsStream("/reference-attributes/025-segdup.json"));
        String raw=mapper.writeValueAsString(attrs);
        var record=mapper.createObjectNode().put("resourceId","ucsc_segdup").put("rawAttributes",raw).put("attributePresentationVersion",1);
        record.set("parsedAttributes",attrs);
        ReferenceAttributes.present(record);
        assertEquals("156020216",record.path("parsedAttributes").path("otherStart").asText());
        assertEquals("0.982898",record.path("parsedAttributes").path("fracMatch").asText());
        assertFalse(record.path("parsedAttributes").has("originalRecord"));assertFalse(record.path("parsedAttributes").has("sourceColumns"));
        assertEquals(raw,record.path("rawAttributes").asText());
    }
    @Test void decodesDescriptionOnceAndPreservesLiteralPlusAndSource() {
        var record=mapper.createObjectNode().put("resourceId","dbvar_nstd102").put("rawAttributes","source unchanged");
        record.putObject("parsedAttributes").put("DESC","GRCh37%2Fhg19%201p36%20AND%20A+B%252F");
        ReferenceAttributes.present(record);ReferenceAttributes.present(record);
        assertEquals("GRCh37/hg19 1p36 AND A+B%2F",record.path("parsedAttributes").path("DESC").asText());
        assertEquals("source unchanged",record.path("rawAttributes").asText());
    }
    @Test void splitsUcscDumpAndHidesStorageCoordinatesWithoutChangingCanonicalStart() {
        var record=mapper.createObjectNode().put("resourceId","ucsc_segdup");
        record.putObject("referenceCoordinates").put("start",614574);
        var attrs=record.putObject("parsedAttributes");attrs.put("start",614573);
        attrs.put("originalRecord","589 chr1 614573 626782 chr1:223888834 0 + chr1 223888834 223900984 12150 49 1000 N/A N/A N/A N/A align_both/0014/both0071908 12271 12 183 12088 11851 237 162 75 0.980394 0.979421 0.019867 0.0199042");
        record.putArray("fields").addObject().put("field","contig_rank").put("value",1);
        ReferenceAttributes.present(record);
        assertEquals("223888834",record.path("parsedAttributes").path("otherStart").asText());
        assertEquals("0.0199042",record.path("parsedAttributes").path("k2K").asText());
        assertFalse(record.path("parsedAttributes").has("originalRecord"));
        assertFalse(record.path("parsedAttributes").has("start"));
        assertTrue(record.path("fields").isEmpty());
        assertEquals(614574,record.path("referenceCoordinates").path("start").asInt());
    }
    @Test void doesNotGuessUnknownRawLayouts() {
        var record=mapper.createObjectNode().put("resourceId","ucsc_segdup");
        record.putObject("parsedAttributes").put("originalRecord","unexpected data");
        assertEquals("unexpected data",ReferenceAttributes.present(record).path("parsedAttributes").path("originalRecord").asText());
    }
    @Test void keepsMalformedSourceEnvelopesAndColumnPayloadsVerbatim() throws Exception {
        var record=mapper.createObjectNode().put("resourceId","ucsc_segdup");
        var attrs=mapper.readTree("{\"sourceAttributes\":\"not JSON\",\"liftover\":[1,2],\"sourceColumns\":\" \",\"originalRecord\":\"unexpected data\"}");
        record.set("parsedAttributes",attrs);
        assertEquals(attrs,ReferenceAttributes.present(record).path("parsedAttributes"));
    }
}
