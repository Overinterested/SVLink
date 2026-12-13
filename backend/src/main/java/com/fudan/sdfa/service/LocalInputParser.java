package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;

import java.io.*;
import java.lang.reflect.*;
import java.net.URLClassLoader;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.zip.GZIPInputStream;

/** Sites-only boundary and pinned legacy caller normalization, never a user-selected class/path. */
final class LocalInputParser implements AutoCloseable {
    static final Map<String,String> ARTIFACTS=Map.of(
        "annotate-ecc.jar","2b46404799dac3f9b41a75da74aa12bc270f94e3e52770b587962809c1a8406c",
        "SDFA5.0.jar","52203c444fdbe0399ebc37af8a6acd5c10d63d2a6fcee008b450b9f291907432",
        "ecc-alpha-5.1.jar","6b0e21d506ecdcdcc81c97f6b9ff70a81ef14342299f7ebc4b1da11bddfdd6f2");
    private static final List<String> CALLERS=List.of("CuteSV","Debreak","Delly","NanoSV","NanoVar","Pbsv","Sniffles","Svim","Svision","gnomAD","ukbb");
    static final long MAX_DECODED_BYTES=2L*1024*1024*1024;
    static final int MAX_LINE_CHARS=1024*1024,MAX_EVENTS=1000000;
    record Event(String key,String subEvent,String chrom,int start,int end,String type) {}
    record Input(List<Event> events,long records,Set<String> callers) {}
    private final ObjectMapper mapper;
    private final URLClassLoader loader;
    private final Method parse;
    private final Map<String,Field> fields=new HashMap<>();

    LocalInputParser(ObjectMapper mapper,Path libs)throws IOException {
        this.mapper=mapper;
        for(var artifact:ARTIFACTS.entrySet()) if(!artifact.getValue().equals(sha256(libs.resolve(artifact.getKey()))))
            throw new IOException("Pinned caller artifact checksum mismatch: "+artifact.getKey());
        try {
            loader=new URLClassLoader(new java.net.URL[]{libs.resolve("annotate-ecc.jar").toUri().toURL(),libs.resolve("SDFA5.0.jar").toUri().toURL(),libs.resolve("ecc-alpha-5.1.jar").toUri().toURL()},ClassLoader.getPlatformClassLoader());
            Class<?> program=loader.loadClass("edu.sysu.pmglab.sdfa.command.AnnotateEccProgram");
            parse=program.getDeclaredMethod("vcfQueries",String.class,String.class,String.class);parse.setAccessible(true);
            Class<?> query=loader.loadClass("edu.sysu.pmglab.sdfa.command.AnnotateEccProgram$Query");
            for(String name:List.of("subEvent","chrom","start","end","type")){Field field=query.getDeclaredField(name);field.setAccessible(true);fields.put(name,field);}
        } catch(ReflectiveOperationException e){throw new IOException("Pinned caller API incompatible",e);}
    }
    Input read(Path path,String assembly,JsonNode schema,String requestedCaller,Integer bedTypeColumn,BufferedWriter normalized)throws IOException {
        String name=path.getFileName().toString().toLowerCase(Locale.ROOT);
        if(!name.matches(".*\\.(?:vcf(?:\\.gz|\\.bgz)?|bed(?:\\.gz)?)$"))throw new IOException("Only sites-only VCF/BED is supported; FAM/PED excluded");
        boolean bed=name.matches(".*\\.bed(?:\\.gz)?$");
        String caller=caller(requestedCaller);List<Event> events=new ArrayList<>();Set<String> callers=new TreeSet<>();long ordinal=0,physical=0;boolean header=false;
        try(InputStream raw=Files.newInputStream(path);InputStream stream=name.endsWith(".gz")||name.endsWith(".bgz")?new GZIPInputStream(raw):raw;
            BufferedReader reader=new BufferedReader(new InputStreamReader(new LimitedInputStream(stream),StandardCharsets.UTF_8))){
            String line;
            while((line=boundedLine(reader))!=null){physical++;if(line.isBlank()||bed&&(line.startsWith("track ")||line.startsWith("browser ")))continue;
                if(line.startsWith("#")){
                    if(!bed&&line.matches("(?i)##(?:FORMAT|SAMPLE|PEDIGREE|INDIVIDUAL)=.*"))throw new IOException("Sites-only input required; explicitly project sample VCF first");
                    if(line.startsWith("#CHROM")){if(!line.equals("#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO"))throw new IOException("Eight-column VCF header required");header=true;}
                    if(!bed&&requestedCaller==null&&line.startsWith("##source=")){for(String candidate:CALLERS)if(line.toLowerCase(Locale.ROOT).contains(candidate.toLowerCase(Locale.ROOT)))caller=candidate;}
                    continue;
                }
                String[] f=line.split("\t",-1);String key=String.format(Locale.ROOT,"v%09d",++ordinal);List<Event> parts=new ArrayList<>();
                ObjectNode variant=mapper.createObjectNode();variant.put("variantKey",key);variant.put("ordinal",ordinal);variant.put("row",physical);variant.put("sourceLine",physical);variant.put("assembly",assembly);
                Map<String,String> info=new LinkedHashMap<>();String selectedCaller=caller==null?"standard":caller;String parentType="UNKNOWN";int parentStart,parentEnd;String chrom,id;
                try {
                    if(bed){if(f.length<3)throw new IOException("BED requires 3 columns");chrom=f[0];parentStart=Math.addExact(Integer.parseInt(f[1]),1);parentEnd=Integer.parseInt(f[2]);id=f.length>3?f[3]:".";if(bedTypeColumn!=null&&bedTypeColumn>=f.length)throw new IOException("Explicit BED type column unavailable");parentType=bedTypeColumn!=null&&!f[bedTypeColumn].isBlank()?f[bedTypeColumn].toUpperCase(Locale.ROOT):"UNKNOWN";parts.add(new Event(key,"1",chrom,parentStart,parentType.equals("INS")?parentStart:parentEnd,parentType));}
                    else {
                        if(!header||f.length!=8)throw new IOException("Only sites-only VCF with eight fields is supported");
                        if(f[4].contains(","))throw new IOException("Multi-ALT unsupported in this validated profile");
                        chrom=f[0];parentStart=Integer.parseInt(f[1]);id=f[2];
                        for(String item:f[7].split(";")){String[] pair=item.split("=",2);if(!pair[0].equals(".")&&!pair[0].isBlank())info.put(pair[0],pair.length>1?pair[1]:"true");}
                        parentType=info.getOrDefault("SVTYPE",f[4].contains("[")||f[4].contains("]")?"BND":f[4].replace("<","").replace(">","")).toUpperCase(Locale.ROOT);
                        boolean breakend = parentType.equals("BND") || parentType.equals("TRA");
                        boolean breakendAlt = f[4].contains("[") || f[4].contains("]");
                        if (breakendAlt && !breakend) throw new IOException("Breakend ALT conflicts with SVTYPE at record " + ordinal);
                        if (parentType.equals("BND") && !breakendAlt) throw new IOException("Breakend ALT lacks a mate at record " + ordinal);
                        if(info.containsKey("BKPS"))selectedCaller="Svision";
                        Object parsed=parse.invoke(null,line,key,selectedCaller.equals("standard")?null:selectedCaller);
                        List<?> parsedEvents=(List<?>)parsed;
                        boolean localAssigned=false;
                        String inputContig=contig(chrom,parentStart,parentStart,schema);
                        for(int i=0;i<parsedEvents.size();i++){
                            Object query=parsedEvents.get(i);String type=(String)fields.get("type").get(query);
                            String eventChrom=(String)fields.get("chrom").get(query);int eventStart=fields.get("start").getInt(query),eventEnd=fields.get("end").getInt(query);
                            String subEvent=(String)fields.get("subEvent").get(query);
                            if(breakend){
                                boolean local=!localAssigned&&contig(eventChrom,eventStart,eventEnd,schema).equals(inputContig)&&eventStart==parentStart;
                                if(local){subEvent="local";localAssigned=true;}
                                else if(i==0||localAssigned)subEvent="remote";
                                if(i>1)subEvent="event_"+(i+1);
                            }
                            parts.add(new Event(key,subEvent,eventChrom,eventStart,eventEnd,type));
                        }
                        if(parts.isEmpty())throw new IOException("Non-SV/unknown input cannot enter SV annotation profile");
                        parentEnd=info.containsKey("END")?Integer.parseInt(info.get("END")):parts.stream().mapToInt(Event::end).max().orElse(parentStart);
                        if(parentType.equals("INS"))parentEnd=parentStart;
                        if(parentType.equals("BND")||parentType.equals("TRA"))parentEnd=parentStart;
                    }
                }catch(ReflectiveOperationException|ArithmeticException|NumberFormatException e){throw new IOException("Caller normalization failed at record "+ordinal,e);}
                chrom=contig(chrom,parentStart,parentEnd,schema);ArrayNode children=mapper.createArrayNode();
                for(Event event:parts){if(!Set.of("DEL","DUP","TDUP","INV","CNV","INS","BND","TRA","UNKNOWN").contains(event.type())||(!bed&&event.type().equals("UNKNOWN")))throw new IOException("Unsupported normalized SV type: "+event.type());
                    String childChrom=contig(event.chrom(),event.start(),event.end(),schema);Event child=new Event(key,event.subEvent(),childChrom,event.start(),event.end(),event.type());if(events.size()>=MAX_EVENTS)throw new IOException("Normalized event memory budget exceeded");events.add(child);
                    ObjectNode item=mapper.createObjectNode();item.put("subEvent",child.subEvent());item.put("chrom",child.chrom());item.put("start",child.start());item.put("end",child.end());item.put("type",child.type());children.add(item);
                }
                boolean reportedLength=info.containsKey("SVLEN")&&!info.get("SVLEN").equals(".");
                variant.put("id",id.equals(".")?"input-"+ordinal:id);variant.put("originalId",id);variant.put("chrom",chrom);variant.put("start",parentStart);variant.put("end",parentEnd);variant.put("type",parentType);variant.put("length",reportedLength?Math.abs(Long.parseLong(info.get("SVLEN"))):(long)parentEnd-parentStart+1);variant.put("lengthSource",reportedLength?"INFO/SVLEN":"reference_interval_span");variant.put("caller",selectedCaller);variant.put("filter",bed?".":f[6]);variant.put("coordinateSystem","1-based-inclusive");variant.set("subEvents",children);variant.set("info",mapper.valueToTree(info));
                if(info.containsKey("AF")&&!info.get("AF").equals(".")){try{double af=Double.parseDouble(info.get("AF"));if(!Double.isFinite(af)||af<0||af>1)throw new IOException("Invalid INFO/AF");variant.put("af",af);}catch(NumberFormatException e){throw new IOException("Invalid INFO/AF",e);}}else variant.putNull("af");
                variant.putNull("carrierCount");variant.set("genotypeSummary",mapper.valueToTree(Map.of("status","GT_unavailable","sampleCount",0)));variant.put("subEventOrder","pinned_parser_sorted_order");
                variant.put("inputSchemaVersion",1);variant.putNull("format");variant.putNull("genotypes");
                if(!bed&&!f[5].equals("."))variant.put("quality",f[5]);else variant.putNull("quality");
                // Original sites fields/BKPS retain caller provenance without any sample/genotype column.
                variant.put("sourceRecord",line);normalized.write(mapper.writeValueAsString(variant));normalized.newLine();callers.add(selectedCaller);
            }
        }
        if(ordinal==0)throw new IOException("Empty input");return new Input(events,ordinal,callers);
    }
    private static String boundedLine(BufferedReader reader)throws IOException {StringBuilder line=new StringBuilder();int value;while((value=reader.read())!=-1){if(value=='\n')break;if(line.length()>=MAX_LINE_CHARS)throw new IOException("Input line budget exceeded");line.append((char)value);}if(value==-1&&line.isEmpty())return null;if(!line.isEmpty()&&line.charAt(line.length()-1)=='\r')line.setLength(line.length()-1);return line.toString();}
    private static final class LimitedInputStream extends FilterInputStream {
        long bytes;
        LimitedInputStream(InputStream stream){super(stream);}
        private void account(long count)throws IOException {if(count>0&&(bytes+=count)>MAX_DECODED_BYTES)throw new IOException("Decoded input byte budget exceeded");}
        @Override public int read()throws IOException {int value=in.read();account(value<0?0:1);return value;}
        @Override public int read(byte[] buffer,int offset,int length)throws IOException {int count=in.read(buffer,offset,length);account(count);return count;}
    }
    private static String caller(String name)throws IOException {if(name==null||name.isBlank()||name.equalsIgnoreCase("standard"))return null;for(String item:CALLERS)if(item.equalsIgnoreCase(name))return item;throw new IOException("Unsupported caller profile: "+name);}
    private static String contig(String raw,int start,int end,JsonNode schema)throws IOException {String canonical=schema.path("aliases").path(raw).asText(raw);JsonNode length=schema.path("contigs").get(canonical);if(length==null)throw new IOException("Unknown reference contig: "+raw);if(start<1||end<start||end>length.asLong())throw new IOException("Input outside reference contig: "+canonical);return canonical;}
    static String sha256(Path file)throws IOException {try{MessageDigest hash=MessageDigest.getInstance("SHA-256");try(InputStream in=Files.newInputStream(file)){byte[] bytes=new byte[1024*1024];int count;while((count=in.read(bytes))!=-1)hash.update(bytes,0,count);}return HexFormat.of().formatHex(hash.digest());}catch(java.security.NoSuchAlgorithmException e){throw new AssertionError(e);}}
    @Override public void close()throws IOException {loader.close();}
}
