import edu.sysu.pmglab.ecc.ECCTable;
import edu.sysu.pmglab.ecc.field.FieldMeta;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/** Reads ECC schema/options only. Does not claim complete record/order validation. */
public final class InventoryEccInfo {
    public static void main(String[] args) throws Exception {
        if (args.length != 1) throw new IllegalArgumentException("Usage: InventoryEccInfo FILE.ecc");
        ECCTable table = new ECCTable(args[0]);
        long fields = 0;
        Set<String> groups = new HashSet<String>();
        java.util.List<String> names = new java.util.ArrayList<>();
        for (FieldMeta field : table.getFields()) {
            fields++;
            groups.add(field.groupName());
            names.add(field.simpleName());
        }
        Map<String,String> ranges = table.getOptionValue("RESOURCE_RECORD_RANGES");
        System.out.println("records\t" + table.numOfRecords());
        System.out.println("fieldCount\t" + fields);
        System.out.println("groupCount\t" + groups.size());
        System.out.println("fieldNames\t" + String.join(",", names));
        if (ranges != null) System.out.println("contigRangeCount\t" + ranges.size());
        for (String key : new String[]{"resource.release", "resource.assembly", "resource.coordinate_system",
                "annotation.release", "annotation.version", "source.release", "resource.published_at",
                "source.published_at", "resource.source_url", "source.url"}) {
            java.util.List<String> values = table.getMetas(key);
            if (values != null && !values.isEmpty()) {
                System.out.println(key + "\t" + values.get(0).replace('\t', ' ').replace('\n', ' ').replace('\r', ' '));
            }
        }
    }
}
