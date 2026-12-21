package com.fudan.sdfa.service;

import com.fudan.sdfa.entity.FileEntity;
import com.fudan.sdfa.exception.SdfaException;
import com.fudan.sdfa.repository.FileRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Service;
import com.fudan.sdfa.config.SvlinkLimitsProperties;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.Locale;
import java.util.HashSet;
import java.util.Set;
import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.FilterInputStream;
import java.io.BufferedWriter;
import java.io.OutputStreamWriter;
import java.util.zip.GZIPInputStream;
import java.util.zip.GZIPOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.regex.Pattern;

@Service
public class FileService {

    private static final Logger log = LoggerFactory.getLogger(FileService.class);
    private static final int MAX_BED_LINE_CHARS = 1024 * 1024;
    private static final int MAX_VCF_SITE_CHARS = 2 * 1024 * 1024;
    private static final Pattern JOINED_BREAKEND = Pattern.compile(
            "(?:([^\\[\\]\\s]+)([\\[\\]])([^\\[\\]\\s]+):([0-9]+)\\2|([\\[\\]])([^\\[\\]\\s]+):([0-9]+)\\5([^\\[\\]\\s]+))");
    private static final Pattern COMPLEX_BREAKPOINT = Pattern.compile("[^:]+:[0-9]+-([0-9]+)-([0-9]+)");
    @Value("${sdfa.upload-dir:./data/uploads}")
    private String uploadDir;

    @Value("${sdfa.result-dir:./data/results}")
    private String resultDir;

    private final FileRepository fileRepository;
    private final SvlinkLimitsProperties limits;
    // Kept for focused unit tests and backwards-compatible reflection hooks.
    private double criticalWatermark = 0.90;
    private long maxInputRecords = 50_000L;

    @org.springframework.beans.factory.annotation.Autowired
    public FileService(FileRepository fileRepository, SvlinkLimitsProperties limits) {
        this.fileRepository = fileRepository;
        this.limits = limits; this.criticalWatermark=limits.getDiskCriticalWatermark(); this.maxInputRecords=limits.getMaxInputRecords();
    }

    public FileService(FileRepository repository) { this(repository, new SvlinkLimitsProperties()); }

    public FileEntity uploadFile(MultipartFile file) throws IOException {
        long started = System.nanoTime();
        if (file == null || file.isEmpty()) {
            throw new IllegalArgumentException("Uploaded file cannot be empty");
        }
        requireUploadSize(file.getSize());
        Path uploadPath = Paths.get(uploadDir).toAbsolutePath().normalize();
        Files.createDirectories(uploadPath);
        var disk=Files.getFileStore(uploadPath);
        if(1-(double)(disk.getUsableSpace()-file.getSize())/disk.getTotalSpace()>=criticalWatermark)
            throw new IllegalArgumentException("Server disk is at the critical watermark; try the upload later");

        String originalName = file.getOriginalFilename();
        if (originalName == null || originalName.isBlank()) {
            throw new IllegalArgumentException("File name cannot be empty");
        }
        String ext = supportedExtension(originalName);
        String storedName = UUID.randomUUID().toString() + ext;
        Path targetPath = uploadPath.resolve(storedName);
        long recordCount;
        try {
            if(ext.startsWith(".vcf")) projectVcfUpload(file,targetPath,!ext.equals(".vcf"));
            else file.transferTo(targetPath.toFile());
            recordCount = validateSiteInput(targetPath);
        }
        catch(Exception e) { Files.deleteIfExists(targetPath);throw e; }

        FileEntity fileEntity = FileEntity.builder()
                .fileName(originalName)
                .fileType(ext)
                .fileSize(Files.size(targetPath))
                .recordCount(recordCount)
                .filePath(targetPath.toString())
                .uploadedAt(LocalDateTime.now())
                .build();
        String token=TaskAccessService.token();
        fileEntity.setAccessTokenHash(TaskAccessService.digest(token));

        fileEntity = fileRepository.save(fileEntity);
        fileEntity.setIssuedAccessToken(token);
        log.info("event=upload_completed fileId={} type={} receivedBytes={} storedBytes={} records={} elapsedMs={}",
                fileEntity.getId(), ext, file.getSize(), fileEntity.getFileSize(), recordCount,
                com.fudan.sdfa.util.LogContext.elapsedMs(started));
        return fileEntity;
    }

    /** Persist only site columns; the genotype tail is consumed without decoding its fields. */
    private void projectVcfUpload(MultipartFile file,Path target,boolean compressed) throws IOException {
        try(InputStream raw=file.getInputStream();InputStream decoded=compressed?new GZIPInputStream(raw):raw;
            BufferedReader reader=new BufferedReader(new InputStreamReader(boundedDecoded(decoded),StandardCharsets.UTF_8));
            var output=Files.newOutputStream(target);
            var encoded=compressed?new GZIPOutputStream(output):output;
            BufferedWriter writer=new BufferedWriter(new OutputStreamWriter(encoded,StandardCharsets.UTF_8))) {
            String line;
            while((line=readSiteColumns(reader))!=null) {
                if(line.matches("(?i)##(?:FORMAT|SAMPLE|PEDIGREE|INDIVIDUAL)=.*"))continue;
                writer.write(line);writer.newLine();
            }
        }
    }

    private static String readSiteColumns(BufferedReader reader) throws IOException {
        StringBuilder sites=new StringBuilder();int tabs=0,value;boolean any=false;
        while((value=reader.read())!=-1) {
            any=true;
            if(value=='\n')break;
            if(value=='\t')tabs++;
            if(tabs<8) {
                if(sites.length()>=MAX_VCF_SITE_CHARS)throw new IllegalArgumentException("Input site columns exceed 2 MiB");
                sites.append((char)value);
            }
        }
        if(!any)return null;
        if(!sites.isEmpty()&&sites.charAt(sites.length()-1)=='\r')sites.setLength(sites.length()-1);
        return sites.toString();
    }

    private String supportedExtension(String original) {
        String name=original.toLowerCase(Locale.ROOT);
        for(String extension:List.of(".vcf.bgz",".vcf.gz",".bed.gz",".vcf",".bed")) if(name.endsWith(extension)) return extension;
        throw new IllegalArgumentException("Only VCF/BED is supported; FAM/PED input is disabled");
    }

    private static String readBoundedLine(BufferedReader reader, boolean vcf) throws IOException {
        StringBuilder line = new StringBuilder();
        int maxChars = vcf ? MAX_VCF_SITE_CHARS : MAX_BED_LINE_CHARS;
        int value;
        while ((value = reader.read()) != -1 && value != '\n' && value != '\r') {
            if (line.length() == maxChars) throw new IllegalArgumentException(vcf ? "Input line exceeds 2 MiB" : "Input line exceeds 1 MiB");
            line.append((char) value);
        }
        if (value == '\r') {
            reader.mark(1);
            if (reader.read() != '\n') reader.reset();
        }
        return value == -1 && line.isEmpty() ? null : line.toString();
    }

    public long validateSiteInput(Path path) throws IOException {
        requireUploadSize(Files.size(path));
        String name=path.getFileName().toString().toLowerCase(Locale.ROOT);
        boolean vcf=name.endsWith(".vcf") || name.endsWith(".vcf.gz") || name.endsWith(".vcf.bgz");
        boolean bed=name.endsWith(".bed") || name.endsWith(".bed.gz");
        if(!vcf && !bed) throw new IllegalArgumentException("Public annotation accepts site-only VCF or BED files");
        boolean header=false;long records=0;
        try(InputStream input=boundedInput(path, name.endsWith(".gz")||name.endsWith(".bgz"));
            BufferedReader reader=new BufferedReader(new InputStreamReader(input,StandardCharsets.UTF_8))) {
            String line;
            while((line=readBoundedLine(reader, vcf))!=null) {
                if(line.isBlank())continue;
                if(vcf) {
                    String upper=line.toUpperCase(Locale.ROOT);
                    if(upper.startsWith("##SAMPLE=") || upper.startsWith("##PEDIGREE=") || upper.startsWith("##INDIVIDUAL=") || upper.startsWith("##FORMAT="))
                        throw new IllegalArgumentException("Site-only VCF must omit FORMAT, SAMPLE, PEDIGREE and INDIVIDUAL metadata");
                    if(line.startsWith("##"))continue;
                    if(line.startsWith("#CHROM")) {
                        if(!line.equals("#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO")) throw new IllegalArgumentException("Site-only VCF must contain exactly eight columns and no FORMAT or sample columns");
                        header=true;continue;
                    }
                    if(line.startsWith("#"))continue;
                    String[] fields=line.split("\t",-1);
                    if(!header || fields.length!=8) throw new IllegalArgumentException("VCF requires an eight-column #CHROM header and site-only rows");
                    if(fields[4].contains(",")) throw new IllegalArgumentException("VCF requires one ALT allele per record. Split multi-allelic records before uploading.");
                    try { Long.parseLong(fields[1]); }
                    catch (NumberFormatException e) { throw new IllegalArgumentException("Invalid VCF position"); }
                } else {
                    if(line.startsWith("#")||bedDirective(line))continue;
                    String[] fields=line.split("\t",-1);
                    try{if(fields.length<3 || Long.parseLong(fields[1])<0 || Long.parseLong(fields[2])<=Long.parseLong(fields[1]))throw new NumberFormatException();}
                    catch(NumberFormatException e){throw new IllegalArgumentException("BED requires chromosome, zero-based start and greater end");}
                }
                records++;
            }
        }
        if(vcf&&!header)throw new IllegalArgumentException("VCF header is missing");
        if(records==0)throw new IllegalArgumentException("Input must contain at least one variant");
        return records;
    }

    public AnnotationInput prepareAnnotationInput(Path source, Path target, long limit, long total) throws IOException {
        requireUploadSize(Files.size(source));
        if(limit<1 || limit>maxInputRecords) throw new IllegalArgumentException("Annotation record limit exceeds the configured maximum");
        if(source.toAbsolutePath().normalize().equals(target.toAbsolutePath().normalize()))
            throw new IllegalArgumentException("Prepared annotation input must not overwrite the uploaded file");
        if(total<0) total=validateSiteInput(source);
        String name = source.getFileName().toString().toLowerCase(Locale.ROOT);
        boolean vcf = name.endsWith(".vcf") || name.endsWith(".vcf.gz") || name.endsWith(".vcf.bgz");
        Files.createDirectories(target.toAbsolutePath().normalize().getParent());
        Path rejectedVcf = target.resolveSibling("filtered-vcf-records.tsv.gz");
        Files.deleteIfExists(rejectedVcf);
        String lastId = null;
        long kept = 0, considered = 0, removedByLength = 0, removedByInvalidInterval = 0;
        try (InputStream input=boundedInput(source, name.endsWith(".gz")||name.endsWith(".bgz"));
             BufferedReader reader=new BufferedReader(new InputStreamReader(input,StandardCharsets.UTF_8));
             var writer=Files.newBufferedWriter(target,StandardCharsets.UTF_8);
             BufferedWriter rejectedWriter = vcf ? new BufferedWriter(new OutputStreamWriter(
                     new GZIPOutputStream(Files.newOutputStream(rejectedVcf)), StandardCharsets.UTF_8)) : null) {
            String line; boolean header=false, deBreak=false;
            while(considered<limit && (line=readBoundedLine(reader, vcf))!=null) {
                if(line.isBlank()) continue;
                if(vcf && (line.startsWith("#") || !header)) {
                    if (!header && line.startsWith("##source=")
                            && line.substring(9).toLowerCase(Locale.ROOT).contains("debreak")) deBreak = true;
                    writer.write(line); writer.newLine(); if(line.startsWith("#CHROM")) header=true; continue;
                }
                if(!vcf && (line.startsWith("#") || bedDirective(line))) { writer.write(line); writer.newLine(); continue; }
                considered++;
                String[] fields = line.split("\\t", -1);
                Map<String, String> info = vcf ? parseInfo(fields[7]) : Map.of();
                if (vcf && invalidVcfInterval(fields, info, deBreak)) {
                    removedByInvalidInterval++;
                    writeFilteredVcfRecord(rejectedWriter, "invalid_interval", fields);
                    continue;
                }
                if (exceedsSvLength(fields, vcf, info)) {
                    removedByLength++;
                    if (vcf) writeFilteredVcfRecord(rejectedWriter, "length", fields);
                    continue;
                }
                lastId=fields.length>(vcf?2:3)&&!fields[vcf?2:3].isBlank()&&!fields[vcf?2:3].equals(".")?fields[vcf?2:3]:"record-"+considered;
                writer.write(line); writer.newLine(); kept++;
            }
        }
        if (considered == 0) {
            throw new AnnotationInputException("The uploaded file contains no usable SV records.");
        }
        if (kept == 0) {
            if (removedByInvalidInterval > 0) {
                throw new AnnotationInputException(String.format(Locale.US,
                        "No SV records remain. Of %,d considered records, %,d with invalid intervals were excluded; %,d exceeded the maximum SV length of %,d bp.",
                        considered, removedByInvalidInterval, removedByLength, limits.getMaxSvLengthBp()));
            }
            throw new AnnotationInputException(String.format(Locale.US,
                    "No SV records remain. All %,d considered %s records exceed this deployment's maximum SV length of %,d bp.",
                    considered, vcf ? "VCF" : "BED", limits.getMaxSvLengthBp()));
        }
        return new AnnotationInput(target, total, kept, total > limit, lastId, removedByLength, removedByInvalidInterval);
    }

    private static void writeFilteredVcfRecord(BufferedWriter writer, String reason, String[] fields) throws IOException {
        writer.write(reason);
        for (int i = 0; i < 5; i++) {
            writer.write('\t');
            writer.write(fields[i]);
        }
        writer.newLine();
    }

    private static boolean bedDirective(String line) {
        return line.equals("track") || line.startsWith("track ") || line.startsWith("track\t")
                || line.startsWith("browser ") || line.startsWith("browser\t");
    }

    static final class AnnotationInputException extends IllegalArgumentException {
        AnnotationInputException(String message) { super(message); }
    }

    /** Stage a site-only VCF in the legacy SDFA reader's ten-column shape. */
    public Path prepareSdfaVcf(Path source, Path target) throws IOException {
        String name = source.getFileName().toString().toLowerCase(Locale.ROOT);
        if (!(name.endsWith(".vcf") || name.endsWith(".vcf.gz") || name.endsWith(".vcf.bgz")))
            throw new IllegalArgumentException("SDFA conversion requires a VCF input");
        Files.createDirectories(target.toAbsolutePath().normalize().getParent());
        try (InputStream input=boundedInput(source,name.endsWith(".gz")||name.endsWith(".bgz"));
             BufferedReader reader=new BufferedReader(new InputStreamReader(input,StandardCharsets.UTF_8));
             BufferedWriter writer=Files.newBufferedWriter(target,StandardCharsets.UTF_8)) {
            String line;
            while((line=reader.readLine())!=null) {
                if(line.startsWith("#CHROM")) {
                    if(line.split("\\t",-1).length==8) line += "\tFORMAT\tGENOTYPE";
                } else if(!line.isBlank()&&!line.startsWith("#")) {
                    String[] fields=line.split("\\t",-1);
                    if(fields.length==8) line += "\t.\t.";
                    else if(fields.length!=10) throw new IllegalArgumentException("VCF must contain eight site columns before SDFA conversion");
                }
                writer.write(line); writer.newLine();
            }
        }
        return target;
    }

    public record AnnotationInput(Path path, long totalRecords, long keptRecords, boolean truncated,
                                  String lastIncludedId, long removedByLength, long removedByInvalidInterval) { }

    public long maxUploadBytes() { return limits.getMaxUploadBytes(); }
    public long maxSvLengthBp() { return limits.getMaxSvLengthBp(); }
    private void requireUploadSize(long size) {
        if(size>=limits.getMaxUploadBytes()) throw new IllegalArgumentException("Uploaded files must be smaller than " + (limits.getMaxUploadBytes() / 1_000_000) + " MB (" + limits.getMaxUploadBytes() + " bytes)");
    }

    private static Map<String, String> parseInfo(String raw) {
        Map<String, String> info = new HashMap<>();
        for (String entry : raw.split(";")) {
            int separator = entry.indexOf('=');
            if (separator >= 0) info.put(entry.substring(0, separator), entry.substring(separator + 1));
        }
        return info;
    }

    private static boolean invalidVcfInterval(String[] fields, Map<String, String> info, boolean deBreak) {
        if (!positiveCoordinate(fields[1])) return true;
        String alt = fields[4];
        if (deBreak && alt.equals("<TRA>")) {
            String mateContig = info.get("CHR2");
            return mateContig == null || mateContig.isBlank() || mateContig.equals(".")
                    || !positiveCoordinate(info.get("END"));
        }
        String breakpoints = info.get("BKPS");
        if (breakpoints != null) {
            for (String event : breakpoints.split(",", -1)) {
                var breakpoint = COMPLEX_BREAKPOINT.matcher(event);
                if (!breakpoint.matches() || !positiveCoordinate(breakpoint.group(1)) || !positiveCoordinate(breakpoint.group(2))
                        || Integer.parseInt(breakpoint.group(2)) < Integer.parseInt(breakpoint.group(1))) return true;
            }
        }
        if (alt.indexOf('[') >= 0 || alt.indexOf(']') >= 0) {
            var joined = JOINED_BREAKEND.matcher(alt);
            if (!joined.matches() || !positiveCoordinate(joined.group(4) != null ? joined.group(4) : joined.group(7)))
                return true;
        }
        String type = info.getOrDefault("SVTYPE", alt);
        if (!type.equals("BND") && !type.equals("TRA") && !alt.equals("<BND>") && !alt.equals("<TRA>")) return false;
        String mateContig = info.get("CHR2");
        if (mateContig == null || mateContig.isBlank() || mateContig.equals(".")) return false;
        for (String key : List.of("POS2", "END2", "END")) {
            String mate = info.get(key);
            if (mate != null && !mate.isBlank() && !mate.equals(".")) return !positiveCoordinate(mate);
        }
        return false;
    }

    private static boolean positiveCoordinate(String value) {
        try { return Integer.parseInt(value) > 0; }
        catch (NumberFormatException ignored) { return false; }
    }

    private boolean exceedsSvLength(String[] fields, boolean vcf, Map<String, String> info) {
        try {
            if(!vcf) return Math.subtractExact(Long.parseLong(fields[2]),Long.parseLong(fields[1]))>limits.getMaxSvLengthBp();
            boolean knownLength=false;
            for(String value:info.getOrDefault("SVLEN", ".").split(",")) {
                if(value.equals(".")||value.isBlank())continue;
                knownLength=true;
                if (value.indexOf('.') >= 0) {
                    if (new BigDecimal(value).abs().compareTo(BigDecimal.valueOf(limits.getMaxSvLengthBp())) > 0) return true;
                } else {
                    long length = Long.parseLong(value);
                    if (length > limits.getMaxSvLengthBp() || length < -limits.getMaxSvLengthBp()) return true;
                }
            }
            if(knownLength)return false;
            String alt=fields[4],type=info.getOrDefault("SVTYPE",alt);
            // Breakends have no single interval length; never subtract coordinates on different contigs.
            if(alt.contains("[")||alt.contains("]")||type.contains("BND")||type.contains("TRA"))return false;
            if(!type.contains("INS") && info.containsKey("END") && !info.get("END").equals("."))
                return Math.subtractExact(Long.parseLong(info.get("END")),Long.parseLong(fields[1]))>limits.getMaxSvLengthBp();
            if(!alt.contains("<"))for(String allele:alt.split(","))
                if(Math.abs((long)allele.length()-fields[3].length())>limits.getMaxSvLengthBp())return true;
            return false;
        } catch(NumberFormatException|ArithmeticException|ArrayIndexOutOfBoundsException error) {
            throw new AnnotationInputException("Unable to determine SV length. Check BED coordinates or VCF SVLEN and END.");
        }
    }

    private InputStream boundedInput(Path path, boolean compressed) throws IOException {
        InputStream raw = Files.newInputStream(path);
        try { return boundedDecoded(compressed ? new GZIPInputStream(raw) : raw); }
        catch(IOException error){raw.close();throw error;}
    }

    private InputStream boundedDecoded(InputStream decoded) {
        return new FilterInputStream(decoded) {
            private long count;
            @Override public int read() throws IOException {
                int value = super.read();
                if (value >= 0 && ++count > limits.getMaxDecompressedBytes()) throw new IOException("Decompressed input exceeds configured byte limit");
                return value;
            }
            @Override public int read(byte[] buffer, int offset, int length) throws IOException {
                int read = super.read(buffer, offset, length);
                if (read > 0 && (count += read) > limits.getMaxDecompressedBytes()) throw new IOException("Decompressed input exceeds configured byte limit");
                return read;
            }
        };
    }

    public void authorizeUploads(List<String> ids,Map<String,String> tokens) {
        for(String id:ids) {
            FileEntity file=fileRepository.findById(id).orElseThrow(()->new IllegalArgumentException("Uploaded file not found"));
            if(!TaskAccessService.matches(file.getAccessTokenHash(),tokens==null?null:tokens.get(id)))
                throw new org.springframework.web.server.ResponseStatusException(org.springframework.http.HttpStatus.FORBIDDEN,"A valid access token is required for every uploaded file");
            if(file.getTaskId()!=null) throw new IllegalArgumentException("Uploaded file has already been assigned to a task; upload it again");
        }
    }

    public long uploadedRecordCount(List<String> ids) {
        long total = 0;
        for (FileEntity file : fileRepository.findAllById(ids)) {
            if (file.getRecordCount() == null) return -1;
            total = Math.addExact(total, file.getRecordCount());
        }
        return total;
    }

    public void assignUploads(List<String> ids,String taskId) {
        for(String id:ids)if(fileRepository.claimTask(id,taskId)!=1)throw new IllegalArgumentException("Uploaded file has already been assigned to a task; upload it again");
    }

    public void removeTaskUploads(String taskId) throws IOException {
        for(FileEntity file:fileRepository.findByTaskId(taskId)){if(Files.exists(Path.of(file.getFilePath())))Files.deleteIfExists(checkedUploadPath(file.getFilePath()));fileRepository.delete(file);}
    }
    public void removeOrphanUploads(LocalDateTime before) throws IOException {
        for(FileEntity file:fileRepository.findByTaskIdIsNullAndUploadedAtBefore(before)) {
            Path path=Path.of(file.getFilePath());if(Files.exists(path))Files.deleteIfExists(checkedUploadPath(file.getFilePath()));fileRepository.delete(file);
        }
    }
    public Path resultRoot(){return Paths.get(resultDir).toAbsolutePath().normalize();}
    public long taskUploadBytes(String taskId) {
        long bytes=0;for(FileEntity file:fileRepository.findByTaskId(taskId))bytes+=file.getFileSize()==null?0:file.getFileSize();return bytes;
    }
    public List<Path> taskInputs(String taskId) {
        List<Path> paths=new ArrayList<>();for(FileEntity file:fileRepository.findByTaskId(taskId))paths.add(checkedUploadPath(file.getFilePath()));return paths;
    }

    public List<String> resolveInputFiles(List<String> fileIds, List<String> legacyPaths) {
        List<String> resolved = new ArrayList<>();
        if (fileIds != null && !fileIds.isEmpty()) {
            List<FileEntity> entities = fileRepository.findAllById(fileIds);
            Map<String, FileEntity> byId = new HashMap<>(entities.size() * 2 + 1);
            for (int i = 0; i < entities.size(); i++) {
                FileEntity entity = entities.get(i);
                byId.put(entity.getId(), entity);
            }
            for (int i = 0; i < fileIds.size(); i++) {
                FileEntity entity = byId.get(fileIds.get(i));
                if (entity == null) {
                    throw new IllegalArgumentException("Uploaded file not found: " + fileIds.get(i));
                }
                resolved.add(checkedUploadPath(entity.getFilePath()).toString());
            }
            return resolved;
        }
        if (legacyPaths != null && !legacyPaths.isEmpty()) {
            Path uploadPath = Paths.get(uploadDir).toAbsolutePath().normalize();
            for (int i = 0; i < legacyPaths.size(); i++) {
                Path candidate = Paths.get(legacyPaths.get(i)).toAbsolutePath().normalize();
                if (!candidate.startsWith(uploadPath)) {
                    throw new IllegalArgumentException("Input files must come from the upload directory");
                }
                if (!Files.isRegularFile(candidate)) {
                    throw new IllegalArgumentException("Input file does not exist: " + candidate.getFileName());
                }
                resolved.add(checkedUploadPath(candidate.toString()).toString());
            }
        }
        if (resolved.isEmpty()) {
            throw new IllegalArgumentException("At least one input file is required");
        }
        return resolved;
    }

    public String prepareExampleFile() throws IOException {
        ClassPathResource resource = new ClassPathResource("examples/example.vcf");
        if (!resource.exists()) {
            throw new SdfaException("Example input is not installed; upload a VCF or BED file");
        }
        Path uploadPath = Paths.get(uploadDir).toAbsolutePath().normalize();
        Files.createDirectories(uploadPath);
        Path target = uploadPath.resolve("example-" + UUID.randomUUID() + ".vcf");
        try (java.io.InputStream input = resource.getInputStream()) {
            Files.copy(input, target, StandardCopyOption.REPLACE_EXISTING);
        }
        return target.toString();
    }

    public String generateOutputPath(String taskId, String extension) {
        try {
            Path resultPath = Paths.get(resultDir).toAbsolutePath().normalize();
            Files.createDirectories(resultPath);
            return resultPath.resolve(taskId + "." + extension).toString();
        } catch (IOException e) {
            throw new RuntimeException("Failed to create result directory", e);
        }
    }

    public Path generateTaskOutputDirectory(String taskId) throws IOException {
        Path directory = Paths.get(resultDir).toAbsolutePath().normalize().resolve(taskId);
        Files.createDirectories(directory);
        return directory;
    }

    public Path getTaskOutputDirectory(String taskId) {
        Path root = Paths.get(resultDir).toAbsolutePath().normalize();
        Path directory = root.resolve(taskId).normalize();
        if (!directory.startsWith(root)) throw new IllegalArgumentException("Invalid task result path");
        return directory;
    }

    public Path getResultFile(String filePath) {
        return Paths.get(filePath);
    }

    private Path checkedUploadPath(String filePath) {
        Path uploadPath = Paths.get(uploadDir).toAbsolutePath().normalize();
        Path candidate = Paths.get(filePath).toAbsolutePath().normalize();
        if (!candidate.startsWith(uploadPath) || !Files.isRegularFile(candidate)) {
            throw new IllegalArgumentException("Invalid uploaded file path");
        }
        try { if(!candidate.toRealPath().startsWith(uploadPath.toRealPath())) throw new IllegalArgumentException("Invalid uploaded file path"); }
        catch(IOException e){throw new IllegalArgumentException("Invalid uploaded file path",e);}
        return candidate;
    }
}
