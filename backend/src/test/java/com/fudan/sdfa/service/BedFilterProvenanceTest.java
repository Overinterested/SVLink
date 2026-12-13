package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.nio.file.Files;
import java.nio.file.Path;
import static org.junit.jupiter.api.Assertions.*;

class BedFilterProvenanceTest {
    @TempDir Path root;

    @Test void compatibilityVcfDoesNotInventCallerPass() throws Exception {
        var mapper=new ObjectMapper();
        var service=new ResultService(mapper,null,null,new SqliteResultReader(mapper));
        Path bed=Files.writeString(root.resolve("input.bed"),"1\t99\t200\tregion\n");
        Path vcf=service.convertBedToVcf(bed,root.resolve("input.vcf"));
        String row=Files.readAllLines(vcf).get(2);
        assertEquals(".",row.split("\t")[6]);
    }
}
