import com.formdev.flatlaf.json.Json;
import edu.sysu.pmglab.ecc.*;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.nio.file.*;
import java.io.*;
import java.util.*;

/** Test-only: materialize captured sample records without pretending they are a full resource. */
public final class SampleToEccFixture {
    public static void main(String[] args) throws Exception {
        ECCOutputOption opt=new ECCOutputOption(args[1]).addMeta("resource.assembly","GRCh38")
            .addMeta("resource.release","captured-sample-fixture")
            .addField("contig",FieldType.string).addField("contig_rank",FieldType.int32)
            .addField("start",FieldType.int64).addField("end",FieldType.int64)
            .addField("source_record_id",FieldType.string).addField("attributes",FieldType.string);
        try(BufferedReader reader=Files.newBufferedReader(Paths.get(args[0]));ECCWriter writer=opt.instance()) {
            String line;BoxRecord row=writer.getRecord();
            while((line=reader.readLine())!=null) {
                Map<?,?> r=(Map<?,?>)Json.parse(new StringReader(line));Map<?,?> f=(Map<?,?>)r.get("fields");
                row.set("contig",f.get("contig"));row.set("contig_rank",Integer.parseInt(String.valueOf(f.get("contig_rank"))));
                row.set("start",Long.parseLong(String.valueOf(f.get("start"))));row.set("end",Long.parseLong(String.valueOf(f.get("end"))));
                row.set("source_record_id",f.get("source_record_id"));row.set("attributes",f.get("attributes"));writer.write(row);
            }
        }
    }
}
