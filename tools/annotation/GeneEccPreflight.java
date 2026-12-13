package edu.sysu.pmglab.sdfa.command;

import edu.sysu.pmglab.ecc.ECCTable;
import java.nio.file.*;
import java.util.*;
import static edu.sysu.pmglab.sdfa.command.AnnotateEccProgram.*;

/** Migration-only metadata check. Runtime conversion and lossless verify stay unchanged. */
public final class GeneEccPreflight {
    public static void main(String[] args) throws Exception {
        if(args.length!=2)throw new IllegalArgumentException("SOURCE_FLAT_GTF_ECC EXPECTED_ASSEMBLY");
        Path source=Paths.get(args[0]);ECCTable table=new ECCTable(source.toFile());
        GeneFeatureEcc.checkSource(table);
        String assembly=GeneFeatureEcc.sourceAssembly(table);
        if(!args[1].equals(assembly))throw new IllegalArgumentException("Expected "+args[1]+" source assembly; found "+assembly);
        Map<String,Object> meta=new LinkedHashMap<>();
        for(String key:table.getMetas())meta.put(key,table.getMetas(key));
        System.out.println(json(map("path",source.toAbsolutePath().toString(),"assembly",assembly,
                "recordCount",table.numOfRecords(),"bytes",Files.size(source),"sha256",sha256(source),"metadata",meta)));
    }
}
