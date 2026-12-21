package com.fudan.sdfa.service;

import com.fudan.sdfa.repository.FileRepository;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.util.ReflectionTestUtils;
import java.nio.file.Path;
import java.nio.file.Files;
import java.util.List;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class FileServiceTest {
    @TempDir Path directory;
    private static final String HEADER="##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n";

    @Test void missingExampleIsAClientErrorWithAnUploadAlternative() throws Exception {
        FileService files = new FileService(mock(FileRepository.class));
        ReflectionTestUtils.setField(files, "uploadDir", directory.toString());
        try (var resources = mockConstruction(org.springframework.core.io.ClassPathResource.class,
                (resource, context) -> when(resource.exists()).thenReturn(false))) {
            var error = assertThrows(com.fudan.sdfa.exception.SdfaException.class, files::prepareExampleFile);
            assertEquals("Example input is not installed; upload a VCF or BED file", error.getMessage());
            var response = new com.fudan.sdfa.exception.GlobalExceptionHandler(new com.fudan.sdfa.config.SvlinkLimitsProperties())
                    .handleSdfaException(error);
            assertEquals(400, response.getStatusCode().value());
            try (var paths = Files.list(directory)) { assertEquals(0, paths.count()); }
        }
    }

    @Test void uploadSizeLimitIsStrictAndCheckedBeforeReadingOrSaving() throws Exception {
        FileService files=new FileService(mock(FileRepository.class));
        ReflectionTestUtils.setField(files,"uploadDir",directory.toString());
        ReflectionTestUtils.setField(files,"criticalWatermark",1.0d);
        for(long size:new long[]{500_000_000L,500_000_001L}) {
            var file=new MockMultipartFile("file","sites.vcf","text/plain",HEADER.getBytes()) {
                @Override public long getSize(){return size;}
            };
            var error=assertThrows(IllegalArgumentException.class,()->files.uploadFile(file));
            assertTrue(error.getMessage().contains("500 MB"));
        }
        try(var paths=Files.list(directory)){assertEquals(0,paths.count());}
    }

    @Test void firstRecordsAreSelectedBeforeLengthFilteringWithoutBackfilling() throws Exception {
        FileService files=new FileService(mock(FileRepository.class));
        Path source=Files.writeString(directory.resolve("sites.vcf"),HEADER+
                "1\t100\ttoo-long\tN\t<DEL>\t.\tPASS\tSVLEN=-1000001;END=1000101\n"+
                "1\t100\tboundary\tN\t<DEL>\t.\tPASS\tSVLEN=-1000000;END=1000100\n"+
                "1\t100\tshort\tN\t<INS>\t.\tPASS\tSVLEN=50\n"+
                "1\t100\tnot-in-first-three\tN\t<DEL>\t.\tPASS\tEND=101\n");
        var prepared=files.prepareAnnotationInput(source,directory.resolve("selected.vcf"),3,4);
        assertEquals(2,prepared.keptRecords());
        assertTrue(prepared.truncated());
        assertEquals("short",prepared.lastIncludedId());
        String selected=Files.readString(prepared.path());
        assertFalse(selected.contains("too-long"));assertFalse(selected.contains("not-in-first-three"));
        assertTrue(selected.contains("boundary"));assertTrue(selected.contains("short"));
        assertTrue(Files.readString(source).contains("too-long"),"Original upload must remain intact");
    }

    @Test void lengthFilterRunsBelowRecordLimitForVcfAndCompressedBed() throws Exception {
        FileService files=new FileService(mock(FileRepository.class));
        Path vcf=Files.writeString(directory.resolve("lengths.vcf"),HEADER+
                "1\t100\tspan-long\tN\t<INV>\t.\tPASS\tEND=1000101\n"+
                "1\t100\tspan-boundary\tN\t<INV>\t.\tPASS\tEND=1000100\n"+
                "1\t100\tins-long\tN\t<INS>\t.\tPASS\tEND=100;SVLEN=1000001\n"+
                "1\t100\tbnd-unknown\tN\tN]2:2000000]\t.\tPASS\tSVTYPE=BND\n");
        var prepared=files.prepareAnnotationInput(vcf,directory.resolve("lengths-filtered.vcf"),50000,4);
        assertEquals(2,prepared.keptRecords());assertFalse(prepared.truncated());
        assertTrue(Files.readString(prepared.path()).contains("span-boundary"));
        assertTrue(Files.readString(prepared.path()).contains("bnd-unknown"));
        Path bed=directory.resolve("lengths.bed.gz");
        try(var out=new java.util.zip.GZIPOutputStream(Files.newOutputStream(bed))) {
            out.write("# comment\nchr1\t0\t1000001\tlong\nchr1\t0\t1000000\tboundary\n".getBytes());
        }
        var selected=files.prepareAnnotationInput(bed,directory.resolve("filtered.bed"),50000,2);
        assertEquals(1,selected.keptRecords());assertFalse(selected.truncated());
        assertEquals("# comment\nchr1\t0\t1000000\tboundary\n",Files.readString(selected.path()));
        assertFalse(Files.exists(directory.resolve("filtered-vcf-records.tsv.gz")));
    }

    @Test void stagesSiteOnlyVcfForLegacySdfaReader() throws Exception {
        FileService files=new FileService(mock(FileRepository.class));
        Path source=Files.writeString(directory.resolve("site-only.vcf"),HEADER+
                "1\t100\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200\n");
        Path staged=files.prepareSdfaVcf(source,directory.resolve("staged.vcf"));
        assertEquals("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tGENOTYPE\n"+
                "1\t100\tx\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END=200\t.\t.\n",Files.readString(staged));
    }

    @Test void invalidIntervalsAreCountedWithinTheFirstNRecordsWithoutBackfilling() throws Exception {
        FileService files = new FileService(mock(FileRepository.class));
        Path source = Files.writeString(directory.resolve("mixed.vcf"), HEADER +
                "1\t100\tzero-mate\tN\tN[2:0[\t.\tPASS\tSVTYPE=BND\n" +
                "1\t0\tzero-pos\tN\t<INS>\t.\tPASS\tSVTYPE=INS;SVLEN=50\n" +
                "1\t100\tbad-brackets\tN\tN[2:100]\t.\tPASS\tSVTYPE=BND\n" +
                "1\t100\tzero-info-mate\tN\t<BND>\t.\tPASS\tSVTYPE=BND;CHR2=2;POS2=0\n" +
                "1\t100\tgood-bnd\tN\t]chr2:200]N\t.\tPASS\tSVTYPE=BND\n" +
                "1\t100\tgood-single\tN\tN.\t.\tPASS\tSVTYPE=BND\n" +
                "1\t100\tlong-del\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;SVLEN=-1000001\n" +
                "1\t100\tlater\tN\t<INS>\t.\tPASS\tSVTYPE=INS;SVLEN=50\n");
        var prepared = files.prepareAnnotationInput(source, directory.resolve("selected.vcf"), 7, -1);
        assertEquals(8, prepared.totalRecords());
        assertEquals(4, prepared.removedByInvalidInterval());
        assertEquals(1, prepared.removedByLength());
        assertEquals(2, prepared.keptRecords());
        assertEquals("good-single", prepared.lastIncludedId());
        assertEquals(List.of("good-bnd", "good-single"), Files.readAllLines(prepared.path()).stream()
                .filter(line -> !line.startsWith("#")).map(line -> line.split("\t")[2]).toList());
        Path rejected = directory.resolve("filtered-vcf-records.tsv.gz");
        try (var input = new java.util.zip.GZIPInputStream(Files.newInputStream(rejected));
             var reader = new java.io.BufferedReader(new java.io.InputStreamReader(input, java.nio.charset.StandardCharsets.UTF_8))) {
            assertEquals("invalid_interval\t1\t100\tzero-mate\tN\tN[2:0[", reader.readLine());
            assertEquals("invalid_interval\t1\t0\tzero-pos\tN\t<INS>", reader.readLine());
            assertEquals("invalid_interval\t1\t100\tbad-brackets\tN\tN[2:100]", reader.readLine());
            assertEquals("invalid_interval\t1\t100\tzero-info-mate\tN\t<BND>", reader.readLine());
            assertEquals("length\t1\t100\tlong-del\tN\t<DEL>", reader.readLine());
            assertNull(reader.readLine());
        }
        var error = assertThrows(IllegalArgumentException.class, () ->
                files.prepareAnnotationInput(source, directory.resolve("empty.vcf"), 4, 8));
        assertTrue(error.getMessage().contains("4 with invalid intervals"));
    }

    @Test void validatesComplexBreakpointsAndComparesFractionalSvlenBeforeRounding() throws Exception {
        FileService files = new FileService(mock(FileRepository.class));
        Path source = Files.writeString(directory.resolve("caller.vcf"), HEADER +
                "1\t100\tcomplex\tN\t<CSV>\t.\tPASS\tSVTYPE=INS+tDUP;BKPS=INS:5-100-101,tDUP:200-0-200\n" +
                "1\t100\tlong\tN\t<INS>\t.\tPASS\tSVTYPE=INS;SVLEN=1000000.4\n" +
                "1\t100\tshort\tN\t<INS>\t.\tPASS\tSVTYPE=INS;SVLEN=53.5\n");
        var prepared = files.prepareAnnotationInput(source, directory.resolve("caller-selected.vcf"), 3, 3);
        assertEquals(1, prepared.removedByInvalidInterval());
        assertEquals(1, prepared.removedByLength());
        assertEquals(1, prepared.keptRecords());
        assertTrue(Files.readString(prepared.path()).contains("SVLEN=53.5"));
    }

    @Test void validatesDebreakTranslocationsUsingChr2AndEnd() throws Exception {
        FileService files = new FileService(mock(FileRepository.class));
        Path source = Files.writeString(directory.resolve("debreak.vcf"), "##source=DeBreak\n" + HEADER +
                "chr1\t100\tzero-end\tN\t<TRA>\t.\tPASS\tSVTYPE=TRA;CHR2=chr2;END=0;END2=42\n" +
                "chr1\t100\tmissing-end\tN\t<TRA>\t.\tPASS\tSVTYPE=TRA;CHR2=chr2;END2=42\n" +
                "chr1\t100\tmissing-mate\tN\t<TRA>\t.\tPASS\tSVTYPE=TRA;CHR2=.;END=200\n" +
                "chr1\t100\tvalid-end\tN\t<TRA>\t.\tPASS\tSVTYPE=TRA;CHR2=chr2;END=200;END2=0\n");
        var prepared = files.prepareAnnotationInput(source, directory.resolve("debreak-filtered.vcf"), 10, -1);
        assertEquals(3, prepared.removedByInvalidInterval());
        assertEquals(1, prepared.keptRecords());
        assertEquals("valid-end", prepared.lastIncludedId());
    }

    @Test void removingEveryVariantGivesAnExplicitError() throws Exception {
        var limits = new com.fudan.sdfa.config.SvlinkLimitsProperties();
        limits.setMaxSvLengthBp(12_000);
        FileService files=new FileService(mock(FileRepository.class), limits);
        Path bed=Files.writeString(directory.resolve("long.bed"),"chr1\t0\t1000001\n");
        var error=assertThrows(IllegalArgumentException.class,()->files.prepareAnnotationInput(bed,directory.resolve("filtered.bed"),50000,1));
        assertTrue(error.getMessage().contains("No SV records remain"));
        assertTrue(error.getMessage().contains("12,000 bp"));
        assertEquals(error.getMessage(), TaskService.publicFailure(error, "prepare_input"));
        assertFalse(TaskService.publicFailure(new java.io.IOException("/private/path"), "annotation").contains("/private/path"));
        assertEquals(error.getMessage(), TaskService.persistedFailure(error.getMessage()));
        assertFalse(TaskService.persistedFailure("Unable to read /private/path").contains("/private/path"));
    }
    @Test void fullVcfUploadsPersistOnlySitesWithoutSampleMetadataOrGenotypeColumns() throws Exception {
        FileRepository repository=mock(FileRepository.class);
        when(repository.save(any())).thenAnswer(call->call.getArgument(0));
        FileService files=new FileService(repository);
        ReflectionTestUtils.setField(files,"uploadDir",directory.toString());
        ReflectionTestUtils.setField(files,"criticalWatermark",1.0d);
        String content="##fileformat=VCFv4.2\n##FORMAT=<ID=GT,Number=1,Type=String>\n##SAMPLE=<ID=private>\n##PEDIGREE=<Child=private>\n##INDIVIDUAL=<ID=private>\n"+
            "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tprivate\n"+
            "1\t1\tx\tA\t<DEL>\t.\tPASS\tEND=2;SVTYPE=DEL\tGT:DP\tPRIVATE_GENOTYPE\n";
        for(String extension:new String[]{"vcf","vcf.gz","vcf.bgz"}) {
            byte[] bytes=content.getBytes();
            if(!extension.equals("vcf")) {
                var compressed=new java.io.ByteArrayOutputStream();
                try(var out=new java.util.zip.GZIPOutputStream(compressed)){out.write(bytes);}
                bytes=compressed.toByteArray();
            }
            var result=files.uploadFile(new MockMultipartFile("file","input."+extension,"text/plain",bytes));
            Path stored=Path.of(result.getFilePath());
            String saved;
            try(var raw=Files.newInputStream(stored);var in=extension.equals("vcf")?raw:new java.util.zip.GZIPInputStream(raw)) {
                saved=new String(in.readAllBytes(),java.nio.charset.StandardCharsets.UTF_8);
            }
            assertEquals(HEADER+"1\t1\tx\tA\t<DEL>\t.\tPASS\tEND=2;SVTYPE=DEL\n",saved);
            assertEquals(1,result.getRecordCount());
            assertEquals(Files.size(stored),result.getFileSize());
        }
    }

    @Test void genotypeTailIsDiscardedWithoutBeingMaterializedAsOneHugeLine() throws Exception {
        FileRepository repository=mock(FileRepository.class);
        when(repository.save(any())).thenAnswer(call->call.getArgument(0));
        FileService files=new FileService(repository);
        ReflectionTestUtils.setField(files,"uploadDir",directory.toString());
        ReflectionTestUtils.setField(files,"criticalWatermark",1.0d);
        String content=HEADER.replace("INFO\n","INFO\tFORMAT\tsample\n")+
            "1\t1\tx\tN\t<DEL>\t.\tPASS\tEND=2\tGT\t"+"0".repeat(1_100_000)+"\n";
        var result=files.uploadFile(new MockMultipartFile("file","input.vcf","text/plain",content.getBytes()));
        assertTrue(Files.size(Path.of(result.getFilePath()))<200);
    }

    @Test void malformedProjectedUploadRemovesPartialFile() throws Exception {
        FileService files=new FileService(mock(FileRepository.class));
        ReflectionTestUtils.setField(files,"uploadDir",directory.toString());
        ReflectionTestUtils.setField(files,"criticalWatermark",1.0d);
        assertThrows(IllegalArgumentException.class,()->files.uploadFile(new MockMultipartFile("file","input.vcf","text/plain",(HEADER+"1\tbad\tx\tA\t<DEL>\t.\tPASS\tEND=2\tGT\t0/1\n").getBytes())));
        try(var paths=Files.list(directory)){assertEquals(0,paths.count());}
    }

    @Test void multiallelicUploadFailsWithoutPublishingAnInput() throws Exception {
        FileRepository repository=mock(FileRepository.class);
        FileService files=new FileService(repository);
        ReflectionTestUtils.setField(files,"uploadDir",directory.toString());
        ReflectionTestUtils.setField(files,"criticalWatermark",1.0d);
        String content=HEADER+"1\t100\tmulti\tN\t<DEL>,<DUP>\t.\tPASS\tSVTYPE=DEL;END=200;AF=0.1,0.7\n";
        var error=assertThrows(IllegalArgumentException.class,()->files.uploadFile(
                new MockMultipartFile("file","input.vcf","text/plain",content.getBytes())));
        assertTrue(error.getMessage().contains("one ALT"));
        verifyNoInteractions(repository);
        try(var paths=Files.list(directory)){assertEquals(0,paths.count());}
    }

    @Test void oversizedCompressedBedLineIsRejectedBeforeReadingTheRestOfTheLine() throws Exception {
        var repository=mock(FileRepository.class);
        var limits=new com.fudan.sdfa.config.SvlinkLimitsProperties();
        limits.setMaxDecompressedBytes(2L*1024*1024);
        var files=new FileService(repository,limits);
        ReflectionTestUtils.setField(files,"uploadDir",directory.toString());
        ReflectionTestUtils.setField(files,"criticalWatermark",1.0d);
        var compressed=new java.io.ByteArrayOutputStream();
        try(var out=new java.util.zip.GZIPOutputStream(compressed)) {
            out.write(("chr1\t0\t1\t"+"x".repeat(3*1024*1024)+"\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));
        }
        var error=assertThrows(IllegalArgumentException.class,()->files.uploadFile(new MockMultipartFile(
                "file","long.bed.gz","application/gzip",compressed.toByteArray())));
        assertEquals("Input line exceeds 1 MiB",error.getMessage());
        verifyNoInteractions(repository);
        try(var paths=Files.list(directory)){assertEquals(0,paths.count());}
    }
    @Test void unsupportedOpaqueFileIsRejected() {
        FileService files=new FileService(mock(FileRepository.class));
        ReflectionTestUtils.setField(files,"uploadDir",directory.toString());
        assertThrows(IllegalArgumentException.class,()->files.uploadFile(new MockMultipartFile("file","input.sdf","application/octet-stream",new byte[]{1,2})));
    }

    @Test void familyAndPlainTextUploadsAreRejectedBeforeSaving() throws Exception {
        FileRepository repository=mock(FileRepository.class);
        FileService files=new FileService(repository);
        ReflectionTestUtils.setField(files,"uploadDir",directory.toString());
        ReflectionTestUtils.setField(files,"criticalWatermark",1.0d);
        for(String extension:new String[]{"ped","fam","txt"})
            assertThrows(IllegalArgumentException.class,()->files.uploadFile(new MockMultipartFile("file","cohort."+extension,"text/plain","F A 0 0 1 2\n".getBytes())));
        verifyNoInteractions(repository);
        try(var paths=Files.list(directory)){assertEquals(0,paths.count());}
    }

    @Test void exactRecordLimitIsAcceptedAndNextRecordIsRejected() throws Exception {
        FileService files=new FileService(mock(FileRepository.class));
        ReflectionTestUtils.setField(files,"maxInputRecords",50000L);
        Path path=directory.resolve("sites.vcf");
        try(var out=Files.newBufferedWriter(path)) {
            out.write("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n");
            for(int i=1;i<=50000;i++)out.write("1\t"+i+"\tv"+i+"\tN\t<DEL>\t.\tPASS\tSVTYPE=DEL;END="+(i+1)+"\n");
        }
        assertEquals(50000,files.validateSiteInput(path));
        Files.writeString(path,"1\t50001\tv50001\tN\t<DEL>\t.\tPASS\tEND=50002\n",java.nio.file.StandardOpenOption.APPEND);
        assertEquals(50001,files.validateSiteInput(path));
    }
}
