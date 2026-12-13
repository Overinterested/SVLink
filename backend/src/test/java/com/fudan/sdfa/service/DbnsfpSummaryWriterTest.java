package com.fudan.sdfa.service;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.sql.DriverManager;
import java.util.zip.GZIPOutputStream;
import static org.junit.jupiter.api.Assertions.*;

class DbnsfpSummaryWriterTest {
    @TempDir Path root;
    Path source(String row) throws Exception {
        Path source=root.resolve("summary.tsv.gz");
        try(var out=new GZIPOutputStream(Files.newOutputStream(source))){out.write(("variant_key\tordinal\tchrom\tstart\tend\ttype\tregion_kind\tsource_records\tunique_sites\tscored_records\tmissing_records\tfinite_elements\tnan_elements\tinfinite_elements\telement_min\telement_mean\telement_max\n"+row+"\n").getBytes(StandardCharsets.UTF_8));}return source;
    }
    @Test void summaryRetainsNullAndVersionAndMatchesPythonSchema() throws Exception {
        Path src=source("v1\t1\t1\t10\t20\tDEL\tinterval\t2\t2\t1\t1\t2\t1\t0\t-1\t0\t1\nv2\t2\t1\t30\t30\tINS\tbreakpoint_point\t0\t0\t0\t0\t0\t0\t0\tNA\tNA\tNA");
        Path target=root.resolve("dbnsfp.sqlite");DbnsfpSummaryWriter.build(src,target,"a".repeat(64),256*1024*1024L);
        try(var db=DriverManager.getConnection("jdbc:sqlite:"+target);var s=db.createStatement()){
            try(var r=s.executeQuery("SELECT element_mean FROM summary WHERE variant_key='v2'")){assertTrue(r.next());assertNull(r.getObject(1));}
            try(var r=s.executeQuery("SELECT value FROM metadata WHERE key='generation'")){assertTrue(r.next());assertEquals("a".repeat(64),r.getString(1));}
        }
        String python="""
            import importlib.util,sqlite3,sys
            from pathlib import Path
            s=importlib.util.spec_from_file_location('summary',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
            m.build(sys.argv[2],sys.argv[3],'a'*64)
            a=sqlite3.connect(sys.argv[3]);b=sqlite3.connect(sys.argv[4])
            for table in ('summary','metadata'):
                assert a.execute('select * from '+table+' order by 1').fetchall()==b.execute('select * from '+table+' order by 1').fetchall(),table
            """;
        var p=new ProcessBuilder("python3","-c",python,Path.of("../tools/annotation/import_dbnsfp_summary.py").toAbsolutePath().toString(),src.toString(),root.resolve("oracle.sqlite").toString(),target.toString()).redirectErrorStream(true).start();
        String output=new String(p.getInputStream().readAllBytes(),StandardCharsets.UTF_8);assertEquals(0,p.waitFor(),output);
    }
    @Test void invalidAggregateOrDiskBudgetNeverPublishesSummary() throws Exception {
        Path target=root.resolve("bad.sqlite");Path src=source("v1\t1\t1\t10\t20\tDEL\tinterval\t1\t1\t1\t0\t1\t0\t0\t0\tNaN\t1");
        Path invalid=src;assertThrows(Exception.class,()->DbnsfpSummaryWriter.build(invalid,target,"a".repeat(64),1024*1024));assertFalse(Files.exists(target));assertFalse(Files.exists(root.resolve("bad.sqlite.partial")));
        src=source("v1\t1\t1\t10\t20\tDEL\tinterval\t0\t0\t0\t0\t0\t0\t0\tNA\tNA\tNA");Path valid=src;
        assertThrows(Exception.class,()->DbnsfpSummaryWriter.build(valid,target,"a".repeat(64),1));assertFalse(Files.exists(target));
    }
    @Test void sameVariantCanStoreIndependentSubeventSummaries() throws Exception {
        Path src=root.resolve("multi.tsv.gz");String text="variant_key\tsub_event\tordinal\tchrom\tstart\tend\ttype\tregion_kind\tsource_records\tunique_sites\tscored_records\tmissing_records\tfinite_elements\tnan_elements\tinfinite_elements\telement_min\telement_mean\telement_max\n"
                +"bnd-1\tlocal\t1\t1\t100\t100\tBND\tbreakpoint_point\t1\t1\t1\t0\t1\t0\t0\t0.5\t0.5\t0.5\n"
                +"bnd-1\tremote\t2\t15\t200\t200\tBND\tbreakpoint_point\t0\t0\t0\t0\t0\t0\t0\tNA\tNA\tNA\n";
        try(var out=new GZIPOutputStream(Files.newOutputStream(src))){out.write(text.getBytes(StandardCharsets.UTF_8));}
        Path target=root.resolve("multi.sqlite");DbnsfpSummaryWriter.build(src,target,"b".repeat(64),256*1024*1024L);
        try(var db=DriverManager.getConnection("jdbc:sqlite:"+target);var q=db.createStatement();var rows=q.executeQuery("SELECT variant_key,sub_event,ordinal FROM summary ORDER BY ordinal")){
            assertTrue(rows.next());assertEquals("bnd-1",rows.getString(1));assertEquals("local",rows.getString(2));
            assertTrue(rows.next());assertEquals("bnd-1",rows.getString(1));assertEquals("remote",rows.getString(2));assertFalse(rows.next());
        }
    }
}
