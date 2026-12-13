import edu.sysu.pmglab.ecc.ECCOutputOption;
import edu.sysu.pmglab.ecc.ECCWriter;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import edu.sysu.pmglab.ecc.type.FieldType;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;

/** Write the audited flat gene schema consumed by the existing gene/RNA converter. */
public final class LocalSiteGeneEccBuilder {
    public static void main(String[] args) throws Exception {
        if (args.length != 4) throw new IllegalArgumentException("OUTPUT NAME RELEASE ASSEMBLY; validated 13-column stdin");
        if (Files.exists(Paths.get(args[0]))) throw new IllegalArgumentException("Output exists");
        String[] fields = {"contig", "contig_rank", "start", "end", "feature_type", "source",
            "record_id", "name", "parent_id", "strand", "ref", "alt", "attributes"};
        ECCOutputOption option = new ECCOutputOption(args[0])
            .addMeta("resource.name", args[1]).addMeta("resource.release", args[2])
            .addMeta("resource.assembly", args[3]).addMeta("resource.coordinate_system", "1-based-inclusive");
        for (int i = 0; i < fields.length; i++) option.addField(fields[i],
            i == 1 || i == 9 ? FieldType.int32 : i == 2 || i == 3 ? FieldType.int64 : FieldType.string);
        long count = 0;
        try (BufferedReader input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
             ECCWriter writer = option.instance()) {
            BoxRecord row = writer.getRecord();
            String line;
            while ((line = input.readLine()) != null) {
                String[] values = line.split("\t", -1);
                if (values.length != fields.length) throw new IllegalArgumentException("Expected 13 fields");
                for (int i = 0; i < fields.length; i++) {
                    if (i == 1 || i == 9) row.set(i, Integer.parseInt(values[i]));
                    else if (i == 2 || i == 3) row.set(i, Long.parseLong(values[i]));
                    else row.set(i, values[i]);
                }
                writer.write(row);
                count++;
            }
        }
        if (count == 0) throw new IllegalArgumentException("Empty gene source");
        System.out.println("[FLAT_GENE_ECC_WRITTEN] records=" + count);
    }
}
