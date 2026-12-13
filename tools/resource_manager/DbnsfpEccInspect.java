package edu.sysu.pmglab.sdfa.command;

import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.util.*;

/** Bounded metadata and coordinate sampling; never reports a full audit. */
public final class DbnsfpEccInspect {
    public static void main(String[] args) throws Exception {
        ECCTable t=new ECCTable(args[0]);
        Map<String,Object> out=new LinkedHashMap<>();
        out.put("records",t.numOfRecords());out.put("fields",t.getFields().numOfFields());
        out.put("groups",t.getFields().numOfFieldGroups());out.put("assembly",t.getMetas("resource.assembly"));
        out.put("schema",t.getMetas("resource.schema"));out.put("optionKeys",t.getOptions().keys().toString());
        EccCoordinateIndex index=EccCoordinateIndex.load(t);
        out.put("coordinateIndex",index==null?null:AnnotateEccProgram.map("stepBp",index.step,"contigs",index.contigs.size()));
        out.put("fullScan",false);
        List<Object> samples=new ArrayList<>();
        try(ECCReader reader=new ECCInputOption(t).clearFields().addFields("Index@contig","Index@start","Index@end").instance()) {
            BoxRecord r=reader.getRecord();
            for(long n:new long[]{0,t.numOfRecords()/2,t.numOfRecords()-1}) {
                if(n<0)continue;reader.seek(n);if(!reader.read(r))throw new IllegalStateException("Seek failed: "+n);
                samples.add(AnnotateEccProgram.map("ordinal",n,"contig",r.get(0),"start",r.get(1),"end",r.get(2)));
            }
        }
        out.put("samples",samples);System.out.println(AnnotateEccProgram.json(out));
    }
}
