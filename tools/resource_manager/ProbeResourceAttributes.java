import com.formdev.flatlaf.json.Json;
import java.lang.reflect.Method;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.io.*;
import java.util.*;

/** Exercise the actual AnnotateEccProgram parser without running annotation or modifying ECCs. */
public final class ProbeResourceAttributes {
    public static void main(String[] args) throws Exception {
        Method parse=Class.forName("edu.sysu.pmglab.sdfa.command.AnnotateEccProgram")
            .getDeclaredMethod("parseAttributes",String.class);
        parse.setAccessible(true);
        for(String name:args) {
            int count=0,contaminated=0,dropped=0,empty=0;
            try(BufferedReader input=Files.newBufferedReader(Paths.get(name),StandardCharsets.UTF_8)) {
                String line;
                while((line=input.readLine())!=null) {
                    Map<?,?> sample=(Map<?,?>)Json.parse(new StringReader(line));
                    Map<?,?> fields=(Map<?,?>)sample.get("fields");
                    String raw=String.valueOf(fields.get("attributes"));
                    Map<?,?> parsed=(Map<?,?>)parse.invoke(null,raw);
                    count++;if(parsed.isEmpty())empty++;
                    String source=raw.split("\t",5)[4];
                    String[] tokens=source.split("\\s+");
                    boolean bed=tokens.length==10&&tokens[1].matches("\\d+")&&tokens[2].matches("\\d+");
                    if(!bed&&tokens.length>=8) {
                        String last=tokens[7].substring(tokens[7].lastIndexOf(';')+1);
                        int eq=last.indexOf('=');
                        String key=eq<0?last:last.substring(0,eq),expected=eq<0?"true":last.substring(eq+1);
                        if(!parsed.containsKey(key))dropped++;
                        else if(!expected.equals(String.valueOf(parsed.get(key))))contaminated++;
                    }
                }
            }
            System.out.println(Paths.get(name).getFileName()+"\trecords="+count+
                "\tlastInfoContaminated="+contaminated+"\tlastInfoDropped="+dropped+"\temptyAttributes="+empty);
        }
    }
}
