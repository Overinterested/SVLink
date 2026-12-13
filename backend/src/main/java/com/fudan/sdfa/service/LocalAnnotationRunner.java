package com.fudan.sdfa.service;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.file.*;
import java.util.*;

/** Offline invocation of the actual production service; no Spring/Redis/database server. */
public final class LocalAnnotationRunner {
    public static void main(String[] args)throws Exception {
        if(args.length<6||args.length>7)throw new IllegalArgumentException("Usage: LocalAnnotationRunner REPOSITORY INPUT OUTPUT DIGESTS_CSV PLAN LIBS [PARAMETERS_JSON]");
        ObjectMapper mapper=new ObjectMapper();Path root=Path.of(args[0]);String[] digests=args[3].split(",");
        LocalResourceRepository repository=new LocalResourceRepository(mapper);repository.configure(root,Arrays.asList(digests));
        LocalAnnotationService service=new LocalAnnotationService(mapper,null,repository);service.configure(root,Path.of(args[5]));
        Map<String,Object> parameters=args.length==7?mapper.readValue(Path.of(args[6]).toFile(),new TypeReference<Map<String,Object>>(){}):new HashMap<>();parameters.put("query_plan",args[4]);
        long start=System.nanoTime();service.annotate(Path.of(args[1]),Path.of(args[2]),digests,parameters);
        System.out.println(mapper.writeValueAsString(Map.of("status","JAVA_LOCAL_ANNOTATION_COMPLETE","durationMillis",(System.nanoTime()-start)/1_000_000,"output",args[2])));
    }
}
