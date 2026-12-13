import edu.sysu.pmglab.ecc.ECCReader;
import edu.sysu.pmglab.ecc.ECCTable;
import edu.sysu.pmglab.ecc.record.BoxRecord;
import java.nio.file.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
/** One publication-time ECC pass into the declarative local converter; no web-time full scans. */
public class EccResourceExport {
 static String quote(Object value) {
  if(value==null)return "null";
  String s=String.valueOf(value);StringBuilder b=new StringBuilder("\"");
  for(char c:s.toCharArray())switch(c){case '\\':b.append("\\\\");break;case '"':b.append("\\\"");break;case '\n':b.append("\\n");break;case '\r':b.append("\\r");break;case '\t':b.append("\\t");break;default:if(c<32)b.append(String.format("\\u%04x",(int)c));else b.append(c);}
  return b.append('"').toString();
 }
 public static void main(String[] args)throws Exception {
  if(args.length!=2)throw new IllegalArgumentException("Usage: EccResourceExport INPUT OUTPUT.jsonl");
  try(ECCReader reader=new ECCReader(new ECCTable(new File(args[0])));BufferedWriter out=Files.newBufferedWriter(Path.of(args[1]),StandardCharsets.UTF_8)) {
   BoxRecord row=reader.getRecord();while(reader.read(row)) {
    out.write("{");for(int i=0;i<row.numOfFields();i++) {if(i>0)out.write(",");out.write(quote(row.getField(i).simpleName())+":"+quote(row.get(i)));}out.write("}\n");
   }
  }
 }
}
