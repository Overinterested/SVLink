package edu.sysu.pmglab.sdfa.command;

import com.formdev.flatlaf.json.Json;
import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import static edu.sysu.pmglab.sdfa.command.AnnotateEccProgram.*;

/** Bounded score summaries and explicit identifier joins, not interval overlap claims. */
public final class SpecializedEccProgram {
    static Map<String,Object> annotate(Resource resource,InputIndex input,Options options,Map<String,Object> run,
                                      Path stage,Path target,Path log,long started)throws Exception {
        ECCTable table=new ECCTable(resource.path.toFile());
        validateMetadata(table,resource);
        java.nio.file.attribute.BasicFileAttributes before=Files.readAttributes(resource.path,java.nio.file.attribute.BasicFileAttributes.class);
        String hash=sha256(resource.path);run.put("resourceSha256",hash);run.put("resourceRecordCount",table.numOfRecords());
        run.put("evidenceFamily",resource.kind.equals("score")?"conservation":"identifier_join");
        if(resource.kind.equals("score"))score(resource,input,options,run,stage);
        else lookup(table,resource,input,options,run,stage,hash);
        java.nio.file.attribute.BasicFileAttributes after=Files.readAttributes(resource.path,java.nio.file.attribute.BasicFileAttributes.class);
        if(before.size()!=after.size()||!before.lastModifiedTime().equals(after.lastModifiedTime())||!Objects.equals(before.fileKey(),after.fileKey()))
            throw new IOException("Resource changed during specialized annotation");
        Map<String,Object> hashes=new TreeMap<>();
        try(java.util.stream.Stream<Path> files=Files.walk(stage)){
            for(Path file:(Iterable<Path>)files.filter(Files::isRegularFile)::iterator)
                hashes.put(stage.relativize(file).toString(),sha256(file));
        }
        run.put("outputSha256",hashes);run.put("recordsFile","raw/"+resource.id+"/records.jsonl.gz");run.put("hitsFile","raw/"+resource.id+"/hits.tsv.gz");
        Files.move(stage,target,StandardCopyOption.ATOMIC_MOVE);
        run.put("status",((Number)run.get("rawHitCount")).longValue()==0?"SUCCEEDED_ZERO_HITS":"SUCCEEDED");
        Files.write(log,Collections.singletonList(json(run)),StandardCharsets.UTF_8);
        return finish(run,started);
    }

    static void hit(BufferedWriter writer,Query q,String key,String status)throws IOException {
        writer.write(q.key+"\t"+key+"\t"+q.subEvent+"\t\t\t\t\t"+status+"\t\t1\t\n");
    }
    static void counters(Map<String,Object> run,long records,long hits,Set<String> variants){
        run.put("matchedRecordCount",records);run.put("rawHitCount",hits);run.put("retainedHitCount",hits);
        run.put("overlappingVariantCount",variants.size());run.put("retainedVariantCount",variants.size());
        run.put("metricPolicy","Not an interval-overlap metric; overlap columns are null");
    }

    static void score(Resource resource,InputIndex input,Options options,Map<String,Object> run,Path stage)throws Exception {
        Path ranges=Paths.get(resource.path+".ranges.tsv");
        if(!resource.rangesSha256.matches("[a-f0-9]{64}")||!resource.rangesSha256.equals(sha256(ranges)))
            throw new IOException("Score ranges sidecar is not bound to the accepted catalog generation");
        run.put("rangesSha256",resource.rangesSha256);
        Path queries=stage.resolve("queries.tsv"),scores=stage.resolve("scores.tsv");
        Map<String,Query> keys=new LinkedHashMap<>();
        try(BufferedWriter writer=Files.newBufferedWriter(queries,StandardCharsets.UTF_8)){
            int n=0;for(Query q:input.queries){String key="q"+(++n);keys.put(key,q);
                boolean point=isPoint(q.type);
                writer.write(key+"\t"+q.chrom+"\t"+q.start+"\t"+(point?q.start:q.end)+"\t"+(point?"breakpoint_anchor":"reference_interval")+"\n");}
        }
        // Reuse the independently tested legacy batch CLI, including its block-range checks.
        try {Map<?,?> metrics=(Map<?,?>)Class.forName("ConservationEccBatch").getMethod("run",String[].class).invoke(null,(Object)new String[]{resource.path.toString(),queries.toString(),scores.toString(),options.assembly});
            run.put("recordsScanned",metrics.get("decodedRecords"));run.put("scoreBatchMetrics",metrics);}
        catch(java.lang.reflect.InvocationTargetException e){throw new IOException("Score batch failed",e.getCause());}
        if(!resource.rangesSha256.equals(sha256(ranges)))throw new IOException("Score ranges changed during annotation");
        long records=0;Set<String> scored=new HashSet<>(),seen=new HashSet<>();
        try(BufferedReader reader=Files.newBufferedReader(scores,StandardCharsets.UTF_8);
            BufferedWriter out=gzipWriter(stage.resolve("records.jsonl.gz"));BufferedWriter hits=gzipWriter(stage.resolve("hits.tsv.gz"))){
            hits.write(HIT_HEADER);reader.readLine();String line;
            while((line=reader.readLine())!=null){if(Thread.currentThread().isInterrupted())throw new InterruptedIOException("Score annotation cancelled");String[] f=line.split("\t",-1);Query q=keys.get(f[0]);
                if(f.length!=10||q==null||!seen.add(f[0]))throw new IOException("Invalid score response");
                if(!f[1].equals("SCORED"))continue;
                Map<String,Object> attrs=map("status",f[1],"queryRule",f[4],"coveredBases",Long.parseLong(f[5]),"coverage",Double.parseDouble(f[6]),
                    "mean",Double.parseDouble(f[7]),"min",Double.parseDouble(f[8]),"max",Double.parseDouble(f[9]));
                String key=resource.id+":"+f[0];records++;
                out.write(json(map("recordKey",key,"recordId",q.chrom+":"+f[2]+"-"+f[3],"resourceId",resource.id,"resource",resource.label,
                    "release",resource.release,"assembly",resource.assembly,"summaryQueryOrdinal",records,"referenceType","REFERENCE_BACKGROUND",
                    "referenceCoordinates",map("chrom",q.chrom,"start",Integer.parseInt(f[2]),"end",Integer.parseInt(f[3]),"coordinateSystem","1-based-inclusive"),
                    "associationKind","reference_background","fields",Collections.emptyList(),"parsedAttributes",attrs)));
                out.newLine();hit(hits,q,key,"reference_background");scored.add(q.key);
            }
        }
        if(seen.size()!=keys.size())throw new IOException("Score queries missing from batch response");
        counters(run,records,records,scored);run.put("scoreSummary",map("scoredVariants",scored.size(),"missingVariants",input.records-scored.size(),
            "queries",keys.size(),"scoredQueries",records,"missingQueries",keys.size()-records,
            "aggregation","Length-weighted over covered bases per normalized sub-event; point events use their own anchors"));
        run.put("scoreFile","raw/"+resource.id+"/scores.tsv");
        Files.delete(queries);
    }

    static String stable(String value){return value.replaceFirst("\\.[0-9]+$","");}
    static void alias(Set<String> out,String prefix,String value,boolean strip){
        if(value==null||value.isEmpty()||value.equals(".")||value.equals("NA"))return;
        out.add(prefix+(strip?stable(value):value));
    }
    static Set<String> geneAliases(Map<?,?> record){
        Set<String> aliases=new HashSet<>();
        Object obj=record.get("parsedAttributes");Map<?,?> a=obj instanceof Map?(Map<?,?>)obj:Collections.emptyMap();
        for(String k:Arrays.asList("gene_id","geneId","Ensembl_Gene"))alias(aliases,"gene:",text(a.get(k)),true);
        alias(aliases,"gene:",text(record.get("geneId")),true);
        for(String k:Arrays.asList("gene_name","gene","geneSymbol"))alias(aliases,"symbol:",text(a.get(k)),false);
        alias(aliases,"symbol:",text(record.get("geneSymbol")),false);
        alias(aliases,"transcript:",text(a.get("transcript_id")),false);
        alias(aliases,"hgnc:",text(a.get("hgnc_id")),false);
        return aliases;
    }
    static Set<String> lookupAliases(String policy,Map<?,?> attrs)throws IOException {
        Set<String> out=new HashSet<>();
        switch(policy){
            case "hgnc":
                alias(out,"gene:",text(attrs.get("ensembl_gene_id")),true);
                alias(out,"gene:",text(attrs.get("entrez_id")),true);
                alias(out,"hgnc:",text(attrs.get("hgnc_id")),false);break;
            case "gencc":
                alias(out,"hgnc:",text(attrs.get("gene_curie")),false);
                alias(out,"symbol:",text(attrs.get("gene_symbol")),false);break;
            case "gnomad_constraint": alias(out,"transcript:",text(attrs.get("transcript")),false);break;
            case "mane":
                alias(out,"transcript:",text(attrs.get("Ensembl_nuc")),false);
                alias(out,"transcript:",text(attrs.get("RefSeq_nuc")),false);break;
            default:throw new IOException("Unsupported explicit lookupPolicy: "+policy);
        }return out;
    }
    static String lookupId(BoxRecord row)throws IOException {
        String raw=text(row.get("Identity","key"));
        if(!raw.startsWith("["))return raw;
        Object parsed=Json.parse(new StringReader(raw));
        if(!(parsed instanceof List)||((List<?>)parsed).isEmpty())throw new IOException("Invalid lookup identity");
        List<String> parts=new ArrayList<>();for(Object part:(List<?>)parsed)parts.add(text(part));
        return String.join(" / ",parts);
    }
    static Map<String,Set<String>> identifierJoins(InputIndex input,Options options)throws Exception {
        if(input.identifierJoins!=null)return input.identifierJoins;
        Map<String,Set<String>> joins=new HashMap<>(),symbolGenes=new HashMap<>();
        boolean geneSelected=false;
        for(Resource gene:catalog(options))if("gene".equals(gene.category)&&options.selected.contains(gene.id)){
            geneSelected=true;Path raw=options.output.resolve("raw").resolve(gene.id);
            if(!Files.isRegularFile(raw.resolve("records.jsonl.gz")))throw new IOException("Selected gene resource did not complete: "+gene.id);
            // Both immutable streams are written in reference-record order. Keep only one feature's aliases.
            try(BufferedReader records=openText(raw.resolve("records.jsonl.gz"));BufferedReader hits=openText(raw.resolve("hits.tsv.gz"))){hits.readLine();String line,key="";Set<String> aliases=Collections.emptySet();
                while((line=hits.readLine())!=null){String[] f=line.split("\t",-1);if(f.length!=11)throw new IOException("Invalid gene relation row");if(!f[9].equals("1")&&!f[9].equals("true"))continue;
                    if(Thread.currentThread().isInterrupted())throw new InterruptedIOException("Identifier join cancelled");
                    while(!key.equals(f[1])){String next=records.readLine();if(next==null)throw new IOException("Gene records/hits order mismatch");Map<?,?> record=(Map<?,?>)Json.parse(new StringReader(next));key=text(record.get("recordKey"));aliases=geneAliases(record);}
                    for(String alias:aliases){joins.computeIfAbsent(alias,k->new HashSet<>()).add(f[0]);
                        if(alias.startsWith("symbol:"))for(String id:aliases)if(id.startsWith("gene:")){
                            String namespace=id.startsWith("gene:ENSG")?"ensembl":id.matches("gene:[0-9]+")?"entrez":"other";
                            symbolGenes.computeIfAbsent(alias+"@"+namespace,k->new HashSet<>()).add(id);}}
                }}
        }
        if(!geneSelected)throw new IOException("Identifier resources require a selected gene/transcript annotation resource");
        Set<String> ambiguous=new HashSet<>();
        for(Map.Entry<String,Set<String>> entry:symbolGenes.entrySet())if(entry.getValue().size()>1)ambiguous.add(entry.getKey().substring(0,entry.getKey().lastIndexOf('@')));
        for(String symbol:ambiguous)joins.remove(symbol);input.ambiguousIdentifierSymbols=ambiguous.size();
        input.identifierJoins=joins;return joins;
    }
    static void lookup(ECCTable table,Resource resource,InputIndex input,Options options,Map<String,Object> run,Path stage,String hash)throws Exception {
        if(!table.getMetas("resource.schema").contains("lookup-source-json-v1"))throw new IOException("Unsupported lookup ECC schema");
        Map<String,Set<String>> joins=identifierJoins(input,options);Map<String,Query> parents=new HashMap<>();
        run.put("identifierIndexAliases",joins.size());run.put("ambiguousSymbolsExcluded",input.ambiguousIdentifierSymbols);
        for(Query q:input.queries)parents.putIfAbsent(q.key,q);
        long scanned=0,records=0,hitsCount=0;Set<String> variants=new HashSet<>();
        try(ECCReader reader=new ECCReader(table);BufferedWriter out=gzipWriter(stage.resolve("records.jsonl.gz"));BufferedWriter hits=gzipWriter(stage.resolve("hits.tsv.gz"))){
            BoxRecord row=reader.getRecord();hits.write(HIT_HEADER);
            while(reader.read(row)){if(Thread.currentThread().isInterrupted())throw new InterruptedIOException("Identifier annotation cancelled");scanned++;Map<?,?> attrs=(Map<?,?>)Json.parse(new StringReader(text(row.get("Source","attributes"))));
                Set<String> matched=new TreeSet<>(),matchedAliases=new TreeSet<>();
                for(String alias:lookupAliases(resource.lookupPolicy,attrs))if(joins.containsKey(alias)){matched.addAll(joins.get(alias));matchedAliases.add(alias);}
                if(matched.isEmpty())continue;
                String key=resource.id+":"+hash+":"+scanned;
                out.write(json(map("recordKey",key,"recordId",lookupId(row),"sourceEccRow",scanned,"resourceId",resource.id,"resource",resource.label,
                    "release",resource.release,"assembly","Independent","referenceCoordinates",null,"referenceType",null,"associationKind","identifier_join",
                    "matchedIdentifiers",new ArrayList<>(matchedAliases),"identifierPolicy",resource.lookupPolicy.equals("mane")||resource.lookupPolicy.equals("gnomad_constraint")?"exact transcript accession including version":"stable gene ID or exact declared gene symbol; no alias-symbol matching",
                    "fields",Collections.emptyList(),"parsedAttributes",attrs)));
                out.newLine();records++;
                for(String variant:matched){hit(hits,parents.get(variant),key,"identifier_join");hitsCount++;variants.add(variant);}
            }
        }
        counters(run,records,hitsCount,variants);run.put("recordsScanned",scanned);run.put("joinPolicy",resource.lookupPolicy);
    }
}
