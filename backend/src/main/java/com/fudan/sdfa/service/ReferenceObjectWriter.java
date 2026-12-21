package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import java.io.*;
import java.nio.file.*;
import java.security.*;
import java.util.*;
import java.util.regex.*;
import java.util.zip.GZIPOutputStream;

/** Keeps reference presentation/provenance and independent gzip members compatible with existing readers. */
final class ReferenceObjectWriter {
    static final Pattern ALT=Pattern.compile(":ALT(\\d+)$"), GTF=Pattern.compile("\\s*([A-Za-z_][A-Za-z0-9_.]*)\\s+(?:\"([^\"]*)\"|(\\S+))\\s*");
    static final List<String> COMPACT=List.of("recordKey","resourceId","resource","resourceLabel","recordId","recordIdType","release","assembly","referenceCoordinates","referenceType","geneId","geneSymbol","feature","sourceEccRow","frequency","detailKey","detailAsset","associationKind","identifierPolicy","summaryQueryOrdinal");
    final ObjectMapper mapper;final Path root;final Set<Path> written=new HashSet<>();
    private final ReferenceRecordJson referenceJson;
    ReferenceObjectWriter(ObjectMapper mapper,Path root){this(mapper,root,new ReferenceRecordJson(mapper,new com.fudan.sdfa.config.SvlinkLimitsProperties()));}
    ReferenceObjectWriter(ObjectMapper mapper, Path root, ReferenceRecordJson referenceJson) {
        this.mapper = mapper;
        this.root = root;
        this.referenceJson = referenceJson;
    }
    private static MessageDigest sha256(){try{return MessageDigest.getInstance("SHA-256");}catch(NoSuchAlgorithmException e){throw new AssertionError(e);}}
    static String hash(byte[] bytes){return HexFormat.of().formatHex(sha256().digest(bytes));}
    static String prefix(String key){String[] parts=key.split("[:/]",-1);String last=parts[parts.length-1];return last.matches("[a-fA-F0-9]{2,}")?last.substring(0,2).toLowerCase(Locale.ROOT):hash(key.getBytes(java.nio.charset.StandardCharsets.UTF_8)).substring(0,2);}
    ObjectNode put(ObjectNode record) throws IOException {
        String rid=record.path("resourceId").asText();if(!rid.matches("[A-Za-z0-9_-][A-Za-z0-9_.-]*"))throw new IOException("Invalid resource identity");
        String recordKey=record.path("recordKey").asText();
        String relative="objects/records/"+rid+"/"+prefix(recordKey)+".jsonl.gz";Path path=root.resolve(relative);
        long limit=referenceJson.maxObjectBytes;
        ByteArrayOutputStream bytes=new ByteArrayOutputStream();
        MessageDigest digest=sha256();

        class CountingOutput extends OutputStream {
            long serializedBytes;
            OutputStream destination;

            // After crossing the limit, count the remaining UTF-8 bytes without storing them.
            @Override public void write(int value) throws IOException {
                if (++serializedBytes <= limit) destination.write(value);
            }
            @Override public void write(byte[] value, int offset, int length) throws IOException {
                serializedBytes += length;
                if (serializedBytes <= limit) destination.write(value, offset, length);
            }
        }
        var counter = new CountingOutput();
        try(var gzip=new GZIPOutputStream(bytes){ {def.setLevel(1);} };
            var hashed=new DigestOutputStream(gzip,digest)){
            counter.destination = hashed;
            mapper.writeValue(counter, record);
        }
        if (counter.serializedBytes > limit) {
            throw new IOException("Reference record exceeds byte limit: serializedBytes=" + counter.serializedBytes
                    + " limitBytes=" + limit + " resourceId=" + logIdentity(rid) + " recordKey=" + logIdentity(recordKey)
                    + " recordId=" + logIdentity(record.path("recordId").asText()));
        }
        if (bytes.size() > limit) {
            throw new IOException("Compressed reference member exceeds byte limit: compressedBytes=" + bytes.size()
                    + " serializedBytes=" + counter.serializedBytes + " limitBytes=" + limit
                    + " resourceId=" + logIdentity(rid) + " recordKey=" + logIdentity(recordKey)
                    + " recordId=" + logIdentity(record.path("recordId").asText()));
        }
        Files.createDirectories(path.getParent());boolean append=written.contains(path);long offset=append?Files.size(path):0;
        try(var out=Files.newOutputStream(path,StandardOpenOption.CREATE,StandardOpenOption.WRITE,append?StandardOpenOption.APPEND:StandardOpenOption.TRUNCATE_EXISTING)){bytes.writeTo(out);}written.add(path);
        ObjectNode compact=mapper.createObjectNode();for(String key:COMPACT)if(record.has(key))compact.set(key,record.get(key));
        compact.putObject("objectRef").put("path",relative).put("offset",offset).put("size",bytes.size()).put("sha256",HexFormat.of().formatHex(digest.digest()));return compact;
    }
    private static String logIdentity(String value) {
        return value.substring(0, Math.min(256, value.length())).replaceAll("[\\p{Cntrl}\\p{Zl}\\p{Zp}]", "?");
    }
    void normalize(ObjectNode record) throws IOException {
        String raw=record.path("rawAttributes").asText("");String[][] embedded=embedded(raw);
        if(embedded!=null){raw=sitesOnly(raw);record.put("rawAttributes",raw);record.set("parsedAttributes",parse(raw,record.path("recordId").asText()).attributes);}
        String resource=first(record.get("resource"),record.get("resourceLabel"),record.get("resourceId"));record.put("resource",resource).put("resourceLabel",resource);
        JsonNode input=record.path("fields");ArrayNode fields=mapper.createArrayNode();
        if(input.isObject())input.fields().forEachRemaining(e->{ObjectNode f=fields.addObject().put("field",e.getKey());f.set("value",e.getValue());});
        else if(input.isArray())fields.addAll((ArrayNode)input.deepCopy());
        for(JsonNode f:fields)if(Set.of("attributes","raw").contains(f.path("field").asText())&&f.path("value").isTextual())((ObjectNode)f).put("value",sitesOnly(f.path("value").asText()));record.set("fields",fields);
        JsonNode attrs=record.get("parsedAttributes");
        if(attrs==null||attrs.isNull()||attrs.isEmpty()) {Parsed parsed=parse(record.path("rawAttributes").asText(""),record.path("recordId").asText());attrs=parsed.attributes;if(parsed.reference!=null){if(!record.has("referenceType"))record.set("referenceType",parsed.reference.get("type"));record.set("referenceRecord",parsed.reference);}}
        record.set("parsedAttributes",attrs);Matcher alt=ALT.matcher(record.path("recordId").asText());int index=alt.find()?Math.max(0,Integer.parseInt(alt.group(1))-1):0;
        record.set("frequency",frequency(mapper,attrs.get("AF"),"Reference population INFO/AF",index));
        record.put("detailKey",record.path("recordKey").asText()).put("detailAsset","assets/annotation-details/"+record.path("resourceId").asText()+"/"+prefix(record.path("recordKey").asText())+".js");
        String[] gene=gene(record);if(gene!=null)record.put("geneId",gene[0]).put("geneSymbol",gene[1]);
        ReferenceAttributes.present(record);
    }
    Set<String> attributes(JsonNode r){Set<String> fields=new HashSet<>();for(JsonNode f:r.path("fields"))fields.add(f.path("field").asText());r.path("parsedAttributes").fieldNames().forEachRemaining(fields::add);fields.addAll(List.of("ID","CHROM","START","END","SVTYPE"));fields.remove("attributes");return fields;}
    static String first(JsonNode...values){for(JsonNode v:values)if(v!=null&&!v.isNull()&&!v.asText().isEmpty())return v.asText();return null;}
    static String[] gene(JsonNode record){JsonNode attrs=record.path("parsedAttributes");Map<String,JsonNode> fields=new HashMap<>();for(JsonNode f:record.path("fields"))fields.put(f.path("field").asText(),f.get("value"));
        String id=first(record.get("geneId"),attrs.get("gene_id"),attrs.get("gene"),fields.get("gene_id"));if(id==null)return null;
        String symbol=first(record.get("geneSymbol"),attrs.get("gene_name"),attrs.get("gene_symbol"),attrs.get("gene"),fields.get("name"));return new String[]{id.replaceFirst("\\.\\d+$",""),symbol==null?id:symbol};}
    static ObjectNode frequency(ObjectMapper mapper,JsonNode raw,String provenance,int index){ObjectNode out=mapper.createObjectNode().putNull("value").put("status","missing").put("provenance",provenance);out.set("raw",raw==null?NullNode.instance:raw);
        if(raw==null||raw.isNull()||raw.asText().strip().isEmpty()||raw.asText().strip().equals("."))return out;
        String[] values=raw.asText().split(",",-1);if(index>=values.length)return out.put("status","allele_unavailable");
        try{double value=Double.parseDouble(values[index]);if(!Double.isFinite(value)||value<0||value>1)throw new NumberFormatException();out.put("value",value).put("status","reported");}catch(NumberFormatException e){out.put("status","invalid");}return out;}
    static String[][] embedded(String raw){String[] parts=raw.strip().split("\\s+",5);return parts.length==5&&parts[1].matches("\\d+")&&parts[2].matches("\\d+")?new String[][]{Arrays.copyOf(parts,4),parts[4].split("\\s+")}:null;}
    static boolean vcf(String[][] e){if(e==null)return false;String[] p=e[0],s=e[1];return s.length>=8&&s[1].matches("\\d+")&&contig(p[0]).equals(contig(s[0]))&&s[3].matches("[ACGTNacgtn]+")&&(s[4].startsWith("<")||s[4].contains("[")||s[4].contains("]")||s[4].matches("[ACGTNacgtn*,.]+"));}
    static String contig(String c){return c.startsWith("chr")?c.substring(3):c;}
    static String sitesOnly(String raw){String[][] e=embedded(raw);return vcf(e)&&e[1].length>8?String.join("\t",e[0])+"\t"+String.join("\t",Arrays.copyOf(e[1],8)):raw;}
    record Parsed(ObjectNode attributes,ObjectNode reference){}
    Parsed parse(String raw,String id) throws IOException {
        if(raw.stripLeading().startsWith("{")){JsonNode attrs=referenceJson.reader.readTree(raw);if(!attrs.isObject())throw new IOException("Expected resource attribute object");return new Parsed((ObjectNode)attrs,null);}
        ObjectNode attrs=mapper.createObjectNode();String[][] e=embedded(raw);
        if(e!=null){String[] p=e[0],s=e[1];
            if(s.length==10 && s[3].matches("EH38E\\d+") && s[1].matches("\\d+") && s[2].matches("\\d+") && p[3].equals(s[3]) && p[3].equals(id) && contig(p[0]).equals(contig(s[0])) && Long.parseLong(p[1])==Long.parseLong(s[1])+1 && p[2].equals(s[2])){
                String[] names={"bedName","score","strand","thickStart","thickEnd","itemRgb","cCREClass"};for(int i=0;i<names.length;i++)attrs.put(names[i],s[i+3]);return new Parsed(attrs,mapper.createObjectNode().put("chrom",p[0]).put("start",Long.parseLong(p[1])).put("end",Long.parseLong(p[2])).put("type","REGULATORY").put("coordinateSystem","1-based-inclusive").put("provenance","embedded_reference_bed0").put("originalId",s[3]));
            }
            if(vcf(e)&&p[3].equals(id)){
                for(String token:s[7].split(";")){String[] kv=token.split("=",2);if(kv[0].matches("[A-Za-z_][A-Za-z0-9_.]*")){if(kv.length==2)attrs.put(kv[0],kv[1]);else attrs.put(kv[0],true);}}
                long start=Long.parseLong(s[1]);String endValue=attrs.path("END").asText("");Long end=endValue.matches("\\d+")?Long.parseLong(endValue):null;
                if(start<1||end!=null&&end<start)return new Parsed(mapper.createObjectNode(),null);
                Matcher m=ALT.matcher(id);int index=m.find()?Math.max(0,Integer.parseInt(m.group(1))-1):0;String[] alts=s[4].split(",",-1);String alt=index<alts.length?alts[index]:"";
                String type=attrs.path("SVTYPE").asText(alt.startsWith("<")&&alt.endsWith(">")?alt.substring(1,alt.length()-1):"UNKNOWN");
                ObjectNode ref=mapper.createObjectNode().put("chrom",s[0]).put("start",start).put("coordinateSystem","1-based-inclusive").put("type",type.toUpperCase(Locale.ROOT)).put("originalId",s[2]).put("ref",s[3]).put("alt",alt).put("filter",s[6]).put("provenance","embedded_reference_vcf").put("alleleIndex",index);
                if(end==null)ref.putNull("end");else ref.put("end",end);if(s[5].equals("."))ref.putNull("quality");else ref.put("quality",s[5]);return new Parsed(attrs,ref);
            }
        }
        for(String token:raw.split(";")){Matcher m=GTF.matcher(token);if(m.matches())attrs.put(m.group(1),m.group(2)==null?m.group(3):m.group(2));}return new Parsed(attrs,null);
    }
}
