package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.*;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** Presentation only: immutable source payloads and their checksums remain unchanged. */
final class ReferenceAttributes {
    private static final ObjectMapper MAPPER = new ObjectMapper();
    static final Set<String> INTERNAL = Set.of("attributes", "raw", "contig", "contig_rank", "start", "end", "source_record_id");
    // UCSC kent/src/hg/lib/genomicSuperDups.as; database dumps prepend the bin column.
    static final String[] SUPER_DUPS = ("chrom chromStart chromEnd name score strand otherChrom otherStart otherEnd otherSize uid posBasesHit testResult verdict chits ccov alignfile alignL indelN indelS alignB matchB mismatchB transitionsB transversionsB fracMatch fracMatchIndel jcK k2K").split(" ");
    static ObjectNode present(ObjectNode record) {
        boolean descriptionDecoded = record.path("attributePresentationVersion").asInt() >= 1;
        ObjectNode originalAttrs = record.path("parsedAttributes").isObject()
                ? (ObjectNode)record.path("parsedAttributes").deepCopy() : JsonNodeFactory.instance.objectNode();
        ObjectNode attrs = sourceAttributes(originalAttrs);
        Set<String> hidden = new HashSet<>(INTERNAL);
        for(String wrapper:List.of("sourceAttributes","liftover"))if(!attrs.has(wrapper)) {
            JsonNode fieldValue=record.path("fields").get(wrapper);
            if(record.path("fields").isArray())for(JsonNode field:record.path("fields")) {
                if(wrapper.equals(field.path("field").asText()))fieldValue=field.get("value");
            }
            if(originalAttrs.has(wrapper) || objectValue(fieldValue)!=null)hidden.add(wrapper);
        }
        String identity = (record.path("resourceId").asText()+" "+record.path("resource").asText()).toLowerCase(Locale.ROOT);
        if ((!descriptionDecoded || !originalAttrs.has("DESC")) && (identity.contains("dbvar") || identity.contains("nstd"))) {
            JsonNode desc=attrs.get("DESC");
            if (desc != null && desc.isTextual()) {
                try { attrs.put("DESC", URLDecoder.decode(desc.asText().replace("+", "%2B"), StandardCharsets.UTF_8)); }
                catch (IllegalArgumentException malformed) { /* Retain invalid source encoding verbatim. */ }
            }
        }
        if (identity.contains("segdup") || identity.contains("genomicsuperdups")) {
            String original=attrs.path("originalRecord").asText("");
            String[] columns=original.strip().split("\\s+");
            JsonNode storedColumns=attrs.path("sourceColumns");
            if(storedColumns.isTextual())try {storedColumns=MAPPER.readTree(storedColumns.asText());}catch(java.io.IOException malformed){ /* Retain unrecognized source text. */ }
            if (storedColumns!=null && storedColumns.isArray() && java.util.stream.StreamSupport.stream(storedColumns.spliterator(),false).allMatch(JsonNode::isTextual)) {
                String[] candidate=new String[storedColumns.size()];
                for(int i=0;i<candidate.length;i++)candidate[i]=storedColumns.get(i).asText();
                if(superDupsColumns(candidate))columns=candidate;
            }
            if(!superDupsColumns(columns))columns=original.strip().split("\\\\t",-1);
            if(!superDupsColumns(columns))columns=legacySuperDupsColumns(record.path("rawAttributes").asText(""));
            int offset=columns.length==SUPER_DUPS.length+1 ? 1 : 0;
            if (superDupsColumns(columns)) {
                for (int i=0;i<SUPER_DUPS.length;i++) if(!attrs.has(SUPER_DUPS[i]))attrs.put(SUPER_DUPS[i], columns[i+offset]);
                attrs.remove("originalRecord");
                attrs.remove("sourceColumns");
            }
            if (Arrays.stream(SUPER_DUPS).allMatch(attrs::has)) {
                hidden.add("originalRecord");hidden.add("sourceColumns");
            }
        }
        INTERNAL.forEach(attrs::remove);
        record.set("parsedAttributes",attrs);
        JsonNode fields=record.path("fields");
        if(fields.isArray()) {
            ArrayNode visible=JsonNodeFactory.instance.arrayNode();
            for(JsonNode field:fields) if(!hidden.contains(field.path("field").asText())) visible.add(field);
            record.set("fields",visible);
        } else if(fields.isObject()) {
            ObjectNode visible=(ObjectNode)fields.deepCopy();hidden.forEach(visible::remove);record.set("fields",visible);
        }
        record.put("attributePresentationVersion",1);
        return record;
    }

    private static ObjectNode objectValue(JsonNode value) {
        if(value!=null && value.isTextual()) {
            try { value=MAPPER.readTree(value.asText()); }
            catch(java.io.IOException malformed) { return null; }
        }
        return value!=null && value.isObject() ? ((ObjectNode)value).deepCopy() : null;
    }

    private static ObjectNode sourceAttributes(ObjectNode values) {
        ObjectNode top=values.deepCopy(),source=objectValue(top.get("sourceAttributes"));
        ObjectNode result=source==null ? JsonNodeFactory.instance.objectNode() : sourceAttributes(source);
        if(source!=null)top.remove("sourceAttributes");
        ObjectNode liftover=objectValue(top.get("liftover"));
        if(liftover!=null) {
            top.remove("liftover");
            for(var fields=liftover.fields();fields.hasNext();) {
                var field=fields.next();String name="liftover."+field.getKey();
                if(!top.has(name))top.set(name,field.getValue());
            }
        }
        result.setAll(top);return result;
    }

    private static boolean superDupsColumns(String[] columns) {
        int offset=columns.length==SUPER_DUPS.length+1 ? 1 : 0;
        return columns.length==SUPER_DUPS.length+offset
                && (offset==0 || columns[0].matches("\\d+"))
                && !columns[offset].isBlank() && columns[offset+1].matches("\\d+")
                && columns[offset+2].matches("\\d+") && List.of("+","-",".").contains(columns[offset+5])
                && !columns[offset+6].isBlank() && columns[offset+7].matches("\\d+") && columns[offset+8].matches("\\d+");
    }

    private static String[] legacySuperDupsColumns(String raw) {
        String[] container=raw.split("\t",-1);
        if(container.length!=5)return new String[0];
        String[] columns=container[4].strip().split("\\s+");
        if(!superDupsColumns(columns))return new String[0];
        int offset=columns.length==SUPER_DUPS.length+1 ? 1 : 0;
        // Legacy interval containers store a 1-based start around the original UCSC row.
        try {
            if(container[0].equals(columns[offset]) && container[3].equals(columns[offset+3])
                    && Long.parseLong(container[1])==Math.addExact(Long.parseLong(columns[offset+1]),1)
                    && Long.parseLong(container[2])==Long.parseLong(columns[offset+2]))return columns;
        }catch(NumberFormatException | ArithmeticException malformed) { /* Do not infer fields from inconsistent raw payloads. */ }
        return new String[0];
    }
}
