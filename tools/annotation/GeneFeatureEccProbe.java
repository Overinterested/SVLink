package edu.sysu.pmglab.sdfa.command;

import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.header.*;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import static edu.sysu.pmglab.sdfa.command.AnnotateEccProgram.*;

/** Isolated read-only sparse-query comparison; no HTTP, export, or report rendering is timed. */
public final class GeneFeatureEccProbe {
    static List<String> flat(ECCTable table,Query q)throws Exception {
        List<String> result=new ArrayList<>();MessageDigest hash=MessageDigest.getInstance("SHA-256");
        try(ECCReader reader=new ECCReader(table)){
            BoxRecord row=reader.getRecord();while(reader.read(row))
                if(normalizeContig(value(row,"contig")).equals(normalizeContig(q.chrom))&&coordinate(row,"start")<=q.end&&coordinate(row,"end")>=q.start)
                    result.add(hex(GeneFeatureEcc.featureDigest(row,hash)));
        }Collections.sort(result);return result;
    }
    static Map<String,Object> blocks(ECCTable table,List<GeneFeatureEcc.Gene> genes){
        long count=0,bytes=0;
        for(ECCHeaders group:table.getHeaders()){
            BitSet touched=new BitSet();
            for(GeneFeatureEcc.Gene g:genes){int first=group.findBlockIndexForRecord(g.first,0),last=group.findBlockIndexForRecord(g.last,first);touched.set(first,last+1);}
            for(int i=touched.nextSetBit(0);i>=0;i=touched.nextSetBit(i+1)){count++;bytes+=group.getBlock(i).length();}
        }return map("uniqueReferencedBlocks",count,"uniqueReferencedCompressedBytes",bytes);
    }
    public static void main(String[] args)throws Exception {
        if(args.length!=4)throw new IllegalArgumentException("SOURCE MODEL INPUT OUTPUT_JSON");
        Options inputOptions=new Options();inputOptions.input=Paths.get(args[2]);Path snapshot=Files.createTempFile("gene-probe-input-",".gz");InputIndex input;
        try{input=readInput(inputOptions,snapshot);}finally{Files.delete(snapshot);}
        List<Query> eligible=new ArrayList<>();for(Query q:input.queries)if((long)q.end-q.start<10000)eligible.add(q);
        Collections.shuffle(eligible,new Random(405));List<Query> queries=eligible.subList(0,Math.min(8,eligible.size()));
        ECCTable source=new ECCTable(args[0]);long begin=System.nanoTime();
        try(GeneFeatureEcc.Store store=new GeneFeatureEcc.Store(Paths.get(args[1]))){
            double startup=(System.nanoTime()-begin)/1e9;List<Object> results=new ArrayList<>();int i=0;
            for(Query q:queries){
                long t=System.nanoTime();List<String> expected=flat(source,q);double flatSeconds=(System.nanoTime()-t)/1e9;
                List<String> actual=new ArrayList<>();MessageDigest hash=MessageDigest.getInstance("SHA-256");long rows=store.rowsRead;final long[] decoded={0};
                t=System.nanoTime();List<GeneFeatureEcc.Gene> selected=new ArrayList<>();
                for(GeneFeatureEcc.Gene g:store.candidates(q,1000,1000))if(g.overlaps(q,1000,1000)||g.lookupStart<=q.end&&g.lookupEnd>=q.start)selected.add(g);
                store.read(selected,(row,gene,ordinal)->decoded[0]+=GeneFeatureEcc.features(row,(feature,sourceOrdinal)->{
                    if(coordinate(feature,"start")<=q.end&&coordinate(feature,"end")>=q.start)actual.add(hex(GeneFeatureEcc.featureDigest(feature,hash)));
                }));
                double geneSeconds=(System.nanoTime()-t)/1e9;Collections.sort(actual);
                if(!expected.equals(actual))throw new AssertionError("Sparse query mismatch at "+q.chrom+":"+q.start+"-"+q.end);
                Map<String,Object> item=map("sample",i++,"chrom",q.chrom,"start",q.start,"end",q.end,"type",q.type,"matchedFeatures",actual.size(),"exactMatch",true,
                    "flatSeconds",flatSeconds,"indexedSeconds",geneSeconds,"selectedGenes",selected.size(),"modelRowsRead",store.rowsRead-rows,"sourceFeaturesDecoded",decoded[0],"blockCoverage",blocks(store.table,selected));
                results.add(item);System.out.println(json(item));
            }
            writeJsonAtomic(Paths.get(args[3]),map("status","PASSED","geneIndexStartupSeconds",startup,"cacheState","uncontrolled OS cache; shared index reused in one JVM; flat then indexed per query", "samples",results));
        }
    }
}
