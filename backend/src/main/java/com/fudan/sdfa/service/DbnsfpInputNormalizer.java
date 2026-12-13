package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.BufferedWriter;
import java.io.IOException;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.Map;
import java.util.zip.GZIPOutputStream;

/** Shares the pinned sites-only caller/BED boundary with ordinary local annotation. */
final class DbnsfpInputNormalizer {
    private DbnsfpInputNormalizer() {}

    static Path ensure(ObjectMapper mapper, Path input, Path root, Path libs,
                       Map<String,Object> parameters) throws IOException {
        Path output=root.resolve("input-variants.jsonl.gz");
        if(Files.isRegularFile(output))return output;
        String assembly=String.valueOf(parameters.getOrDefault("assembly","GRCh38"));
        ObjectNode reference = referenceDictionary(mapper, assembly);
        Integer bedTypeColumn=null;
        if(parameters.get("bed_type_column")!=null){
            Object column=parameters.get("bed_type_column");
            if(!(column instanceof Number n)||n.doubleValue()!=n.intValue()||n.intValue()<0)
                throw new IOException("BED type column must be an explicit nonnegative zero-based index");
            bedTypeColumn=((Number)column).intValue();
        }
        Files.createDirectories(root);
        Path temporary=Files.createTempFile(root,".dbnsfp-normalized-",".partial");
        String sourceHash=LocalInputParser.sha256(input);
        try {
            try(LocalInputParser parser=new LocalInputParser(mapper,libs);
                BufferedWriter writer=new BufferedWriter(new OutputStreamWriter(
                    new GZIPOutputStream(Files.newOutputStream(temporary)),StandardCharsets.UTF_8))){
                Object caller=parameters.get("caller");
                parser.read(input,assembly,reference,caller==null?null:String.valueOf(caller),bedTypeColumn,writer);
            }
            if(!LocalInputParser.sha256(input).equals(sourceHash))throw new IOException("Input changed during normalization");
            Files.move(temporary,output,StandardCopyOption.ATOMIC_MOVE);
            return output;
        } finally {Files.deleteIfExists(temporary);}
    }

    private static ObjectNode referenceDictionary(ObjectMapper mapper, String assembly) throws IOException {
        long[] lengths = switch (assembly) {
            case "GRCh37" -> new long[]{249250621,243199373,198022430,191154276,180915260,171115067,
                    159138663,146364022,141213431,135534747,135006516,133851895,115169878,107349540,
                    102531392,90354753,81195210,78077248,59128983,63025520,48129895,51304566,155270560,59373566};
            case "GRCh38" -> new long[]{248956422,242193529,198295559,190214555,181538259,170805979,
                    159345973,145138636,138394717,133797422,135086622,133275309,114364328,107043718,
                    101991189,90338345,83257441,80373285,58617616,64444167,46709983,50818468,156040895,57227415};
            default -> throw new IOException("dbNSFP context supports GRCh37 and GRCh38");
        };
        ObjectNode schema=mapper.createObjectNode(),contigs=schema.putObject("contigs"),aliases=schema.putObject("aliases");
        for(int i=0;i<22;i++){String c=String.valueOf(i+1);contigs.put(c,lengths[i]);aliases.put("chr"+c,c);}
        contigs.put("X",lengths[22]);contigs.put("Y",lengths[23]);contigs.put("MT",16569);
        aliases.put("chrX","X");aliases.put("chrY","Y");aliases.put("M","MT");aliases.put("chrM","MT");aliases.put("chrMT","MT");
        return schema;
    }
}
