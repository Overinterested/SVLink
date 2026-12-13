package com.fudan.sdfa.service;

import java.io.IOException;
import java.nio.file.*;
import java.sql.*;
import java.util.*;
import static com.fudan.sdfa.service.TaskResultWriter.*;

/** Validates bounded context aggregates without a second Python result-database writer. */
final class DbnsfpSummaryWriter {
    static final List<String> COUNTS=List.of("source_records","unique_sites","scored_records","missing_records","finite_elements","nan_elements","infinite_elements");
    static final List<String> FLOATS=List.of("element_min","element_mean","element_max");

    static void build(Path source, Path target, String generation, long maxBytes) throws IOException {
        if(Files.exists(target))throw new IOException("Summary already exists");
        if(!generation.matches("[a-f0-9]{64}"))throw new IOException("Invalid dbNSFP generation");
        Path partial=target.resolveSibling(target.getFileName()+".partial");Files.deleteIfExists(partial);
        try {
            try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+partial)) {
                execute(db,"PRAGMA cache_size=-4096",
                    "CREATE TABLE summary(variant_key TEXT NOT NULL,sub_event TEXT NOT NULL,ordinal INTEGER UNIQUE NOT NULL,chrom TEXT NOT NULL,start INTEGER NOT NULL,end INTEGER NOT NULL,type TEXT NOT NULL,region_kind TEXT NOT NULL,source_records INTEGER,unique_sites INTEGER,scored_records INTEGER,missing_records INTEGER,finite_elements INTEGER,nan_elements INTEGER,infinite_elements INTEGER,element_min REAL,element_mean REAL,element_max REAL,PRIMARY KEY(variant_key,sub_event))",
                    "CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)");
                db.setAutoCommit(false);
                for(var entry:Map.of("generation",generation,"schema","dbnsfp-context/v2","field","CADD_raw","numericSource","ecc_projection").entrySet())update(db,"INSERT INTO metadata VALUES(?,?)",entry.getKey(),entry.getValue());
                long[] rows={0};
                try(var insert=db.prepareStatement("INSERT INTO summary VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")){
                    readTsv(source,row->{
                        long ordinal=integer(row,"ordinal");if(++rows[0]>1000000 || ordinal!=rows[0])throw new IOException("Invalid or oversized input ordinal sequence");
                        long[] counts=new long[COUNTS.size()];for(int i=0;i<counts.length;i++){counts[i]=integer(row,COUNTS.get(i));if(counts[i]<0)throw new IOException("Negative summary count");}
                        if(counts[1]>counts[0] || counts[2]>counts[0] || counts[3]!=counts[0]-counts[2])throw new IOException("Invalid summary counts");
                        Double[] values=new Double[3];for(int i=0;i<3;i++){Number value=number(row.get(FLOATS.get(i)),false);values[i]=value==null?null:value.doubleValue();}
                        if(counts[4]==0){if(Arrays.stream(values).anyMatch(Objects::nonNull))throw new IOException("Empty score set must have null aggregates");}
                        else if(Arrays.stream(values).anyMatch(Objects::isNull) || !(values[0]<=values[1] && values[1]<=values[2]))throw new IOException("Invalid score aggregates");
                        long start=integer(row,"start"),end=integer(row,"end");String key=row.get("variant_key");
                        if(start<1 || end<start || key==null || key.length()>256)throw new IOException("Invalid query identity or coordinates");
                        List<Object> fields=new ArrayList<>(Arrays.asList(key,row.getOrDefault("sub_event",""),ordinal,row.get("chrom"),start,end,row.get("type"),row.get("region_kind")));
                        for(long count:counts)fields.add(count);Collections.addAll(fields,values);bind(insert,fields.toArray());insert.addBatch();
                        if(rows[0]%1000==0){insert.executeBatch();diskBudget(db,maxBytes);}
                    });
                    insert.executeBatch();
                }
                if(rows[0]==0)throw new IOException("Empty summary");
                update(db,"INSERT INTO metadata VALUES('inputRows',?)",Long.toString(rows[0]));diskBudget(db,maxBytes);db.commit();integrity(db);
            }
            if(Files.size(partial)>maxBytes)throw new IOException("Summary disk budget exceeded");
            Files.move(partial,target,StandardCopyOption.ATOMIC_MOVE);
        }catch(Exception e){Files.deleteIfExists(partial);Files.deleteIfExists(partial.resolveSibling(partial.getFileName()+"-journal"));if(e instanceof IOException io)throw io;throw new IOException("dbNSFP summary construction failed",e);}
    }
    static long integer(Map<String,String> row,String key) throws IOException {try{return Long.parseLong(row.get(key));}catch(RuntimeException e){throw new IOException("Invalid summary integer: "+key,e);}}
    static void diskBudget(Connection db,long maxBytes) throws SQLException,IOException {if(count(db,"PRAGMA page_count")*count(db,"PRAGMA page_size")>maxBytes)throw new IOException("Summary disk budget exceeded");}
}
