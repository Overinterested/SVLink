package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import jakarta.annotation.PreDestroy;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.LinkOption;
import java.io.IOException;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import com.fudan.sdfa.config.SvlinkLimitsProperties;

@Service
public class TaskExportService {
    private static final org.slf4j.Logger log = org.slf4j.LoggerFactory.getLogger(TaskExportService.class);
    private static final Set<String> FILTERS=Set.of("chrom","svType","minLength","maxLength","minAf","maxAf","afMissing","gene","geneEvidence","resource","resourceQuery","annotatedOnly","query","requireTypeMatch","minOverlapBp","minInputFraction","minReferenceFraction","minReciprocalOverlap");
    private static final Set<String> COLUMNS=Set.of("variantKey","id","chrom","start","end","type","length","af","carrierCount","genes");
    private final ObjectMapper mapper;
    private final FileService files;
    private final TaskAccessService access;
    private final TaskStorageService storage;
    private final ExecutorService executor=Executors.newSingleThreadExecutor(r->{Thread thread=new Thread(r,"sdfa-export");thread.setDaemon(true);return thread;});
    private final AtomicBoolean active=new AtomicBoolean();
    private volatile boolean ready;
    private final HeavyIoBudget heavyIo;
    private final SvlinkLimitsProperties limits;
    @org.springframework.beans.factory.annotation.Autowired private DbnsfpContextService dbnsfp;
    private final java.util.ArrayDeque<Path> queue=new java.util.ArrayDeque<>();
    private final Map<Path,Long> reservations=new java.util.HashMap<>();
    private final Map<Path,Thread> running=new java.util.HashMap<>();
    private final Map<Path,TaskAccessService.Lease> queuedLeases=new java.util.HashMap<>();
    private void releaseQueued(Path directory){var lease=queuedLeases.remove(directory);if(lease!=null)lease.close();}
    @Value("${sdfa.report-python:python3}") private String python="python3";
    @Value("${sdfa.export-script:../tools/result_export/export_results.py}") private String script;
    @Value("${sdfa.task-timeout-sec:3600}") private long timeout=3600;
    @Value("${sdfa.local-repository:}") private String localRepository="";
    @Value("${svlink.gene-locus-root:}") private String geneLocusRoot="";
    @org.springframework.beans.factory.annotation.Autowired
    public TaskExportService(ObjectMapper mapper,FileService files,TaskAccessService access,TaskStorageService storage,HeavyIoBudget heavyIo,SvlinkLimitsProperties limits){this.mapper=mapper;this.files=files;this.access=access;this.storage=storage;this.heavyIo=heavyIo;this.limits=limits;}

    public TaskExportService(ObjectMapper mapper,FileService files,TaskAccessService access,TaskStorageService storage) { this(mapper,files,access,storage,new HeavyIoBudget(),new SvlinkLimitsProperties()); }

    public JsonNode validate(Map<String,Object> request) {
        JsonNode value=mapper.valueToTree(request);
        if(!value.isObject() || !List.of("tsv.gz","tsv","jsonl","html").contains(value.path("format").asText()))throw new IllegalArgumentException("Export format must be tsv.gz, tsv, jsonl or html");
        if(value.has("mode") && !value.path("mode").asText().equals("associations"))throw new IllegalArgumentException("Unsupported ordinary export mode");
        for(String flag:List.of("includeFiltered","includeAttributes"))if(value.has(flag)&&!value.path(flag).isBoolean())throw new IllegalArgumentException(flag+" must be boolean");
        if(value.path("mode").asText().equals("associations")&&value.path("format").asText().equals("html"))throw new IllegalArgumentException("Association export requires TSV or JSONL");
        if(value.has("filters")&&!value.path("filters").isObject())throw new IllegalArgumentException("Export filters must be an object");
        JsonNode filters=value.path("filters");
        filters.fieldNames().forEachRemaining(key->{if(!FILTERS.contains(key))throw new IllegalArgumentException("Unsupported export filter: "+key);});
        for(String key:List.of("minLength","maxLength","minAf","maxAf","minOverlapBp","minInputFraction","minReferenceFraction","minReciprocalOverlap")) {
            JsonNode bound=filters.get(key);if(bound==null||bound.isNull())continue;
            if(!bound.isNumber() || !Double.isFinite(bound.asDouble()) || bound.asDouble()<0 || (!List.of("minLength","maxLength","minOverlapBp").contains(key)&&bound.asDouble()>1))throw new IllegalArgumentException("Invalid export filter: "+key);
        }
        for(String[] pair:List.of(new String[]{"minLength","maxLength"},new String[]{"minAf","maxAf"}))if(filters.hasNonNull(pair[0])&&filters.hasNonNull(pair[1])&&filters.path(pair[0]).asDouble()>filters.path(pair[1]).asDouble())throw new IllegalArgumentException("Export filter bounds are reversed");
        for(String key:List.of("afMissing","annotatedOnly","requireTypeMatch"))if(filters.hasNonNull(key)&&!filters.path(key).isBoolean())throw new IllegalArgumentException(key+" must be boolean");
        if (filters.hasNonNull("geneEvidence")) GeneEvidence.predicate("v.variant_key", filters.path("geneEvidence").asText(), new java.util.ArrayList<>());
        if(value.has("columns")) {
            if(!value.path("columns").isArray() || value.path("columns").size()>100)throw new IllegalArgumentException("Export columns must be an array of at most 100 names");
            for(JsonNode column:value.path("columns"))if(!column.isTextual() || (!COLUMNS.contains(column.asText()) && !column.asText().matches("resource[:-][A-Za-z0-9_.-]+")))throw new IllegalArgumentException("Unsupported export column");
        }
        if(value.has("annotationColumns")) {
            JsonNode columns=value.path("annotationColumns");
            if(!columns.isArray() || columns.size()>100)throw new IllegalArgumentException("Select at most 100 annotation attributes");
            Set<String> identities=new java.util.HashSet<>();
            for(JsonNode column:columns) {
                if(!column.isObject() || column.size()!=2 || !column.path("resourceId").isTextual() || !column.path("attribute").isTextual())throw new IllegalArgumentException("Each annotation column requires resourceId and attribute");
                String resource=column.path("resourceId").asText(), attribute=column.path("attribute").asText();
                if(resource.isBlank() || resource.length()>256 || attribute.isBlank() || attribute.length()>256 || attribute.chars().anyMatch(c->c<32||c==127))throw new IllegalArgumentException("Invalid annotation column");
                if(!identities.add(resource+"\t"+attribute))throw new IllegalArgumentException("Duplicate annotation column");
            }
        }
        if(value.has("separator")) {
            JsonNode separator=value.path("separator");String text=separator.asText();
            if(!separator.isTextual() || text.isEmpty() || text.codePointCount(0,text.length())>8 || text.chars().anyMatch(c->c<32||c==127||c=='\\'))throw new IllegalArgumentException("Separator must contain 1–8 printable characters, excluding backslash");
        }
        return value;
    }
    public JsonNode fields(String taskId,SqliteResultReader reader) throws IOException {
        TaskAccessService.Lease lease;
        synchronized(access) {
            access.requireFinished(taskId);
            lease=access.lease(taskId);
        }
        try(lease) {return reader.exportFields(files.getTaskOutputDirectory(taskId).resolve("results.sqlite"));}
    }
    public JsonNode create(String taskId,Map<String,Object> request) throws IOException {
        JsonNode value=mapper.valueToTree(request);
        JsonNode validated=isDbnsfp(value)?dbnsfp.validateExport(taskId,value):validate(request);
        if(value.has("requestKey")){
            JsonNode key=value.get("requestKey");if(!key.isTextual()||key.asText().isBlank()||key.asText().length()>128||key.asText().chars().anyMatch(c->c<32))throw new IllegalArgumentException("Invalid export requestKey");
            ((ObjectNode)validated).put("requestKey",key.asText());
        }
        synchronized(access) {
            access.requireFinished(taskId);
            if(!ready)throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE,"Export queue is recovering");
            if(!storage.mayStart())throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS,"Disk high watermark; export was not accepted");
            Path root=files.getTaskOutputDirectory(taskId);
            if(!Files.isRegularFile(root.resolve("results.sqlite")))throw new ResponseStatusException(HttpStatus.CONFLICT,"Indexed task results are not available for export");
            // Status files are the durable identity index; scan only this task on submission, never on polls.
            boolean hasQueued=false;
            for(Path existing:taskExports(taskId)) {
                ObjectNode state=read(existing);expire(existing,state);
                String status=state.path("status").asText();
                if(List.of("QUEUED","RUNNING","COMPLETED").contains(status) && equivalent(state.path("request"),validated))return response(state);
                if(validated.hasNonNull("requestKey") && state.path("request").path("requestKey").equals(validated.get("requestKey")) && !equivalent(state.path("request"),validated))
                    throw new ResponseStatusException(HttpStatus.CONFLICT,"requestKey already identifies another request");
                if(status.equals("QUEUED"))hasQueued=true;
            }
            if(hasQueued)throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS,"Task already has a queued export");
            if(queue.size()>=limits.getMaxQueuedTasks())throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS,"Export queue is full; request was not accepted");
            long budget=remaining(taskId);
            String id=UUID.randomUUID().toString();Path directory=root.resolve("exports").resolve(id);Files.createDirectories(directory);
            ObjectNode state=mapper.createObjectNode();state.put("exportId",id);state.put("taskId",taskId);state.put("format",validated.path("format").asText());state.put("status","QUEUED");state.put("createdAt",Instant.now().toString());state.set("request",validated);state.put("sizeBytes",0L);state.put("reservedBytes",budget);
            if (org.slf4j.MDC.get("requestId") != null) state.put("requestId", org.slf4j.MDC.get("requestId"));
            write(directory,state);queuedLeases.put(directory,access.lease(taskId));reservations.put(directory,budget);queue.addLast(directory);
            log.info("event=export_queued taskId={} exportId={} format={} reservedBytes={}",taskId,id,state.path("format").asText(),budget);
            return response(state);
        }
    }
    private boolean isDbnsfp(JsonNode request){return request.path("mode").asText().startsWith("dbnsfp-");}
    private boolean equivalent(JsonNode left,JsonNode right){
        var a=((ObjectNode)left).deepCopy();var b=((ObjectNode)right).deepCopy();a.remove("requestKey");b.remove("requestKey");return a.equals(b);
    }
    private long remaining(String taskId) throws IOException {
        Map<String,Object> stats=storage.stats(taskId);
        long quota=((Number)stats.getOrDefault("quotaBytes",21474836480L)).longValue();
        long used=((Number)stats.getOrDefault("storageBytes",0L)).longValue();
        long reserved=0;Path exports=files.getTaskOutputDirectory(taskId).resolve("exports");
        for(var entry:reservations.entrySet())if(entry.getKey().startsWith(exports))reserved=Math.addExact(reserved,entry.getValue());
        long available=Math.min(2147483648L,Math.min(quota-used-reserved-65536L,4294967296L-storage.bytes(exports)-reserved-65536L));
        if(available<=0)throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS,"Insufficient task/export storage quota");
        return available;
    }
    public JsonNode list(String taskId) throws IOException {
        synchronized(access){var result=mapper.createArrayNode();for(Path directory:taskExports(taskId)){ObjectNode state=read(directory);expire(directory,state);result.add(response(state));}return result;}
    }
    public JsonNode get(String taskId,String id) throws IOException {synchronized(access){Path directory=directory(taskId,id);ObjectNode state=read(directory);expire(directory,state);return response(state);}}
    public JsonNode cancel(String taskId,String id) throws IOException {
        synchronized(access){Path directory=directory(taskId,id);ObjectNode state=read(directory);
            if(List.of("QUEUED","RUNNING").contains(state.path("status").asText())){
                state.put("status","CANCELLED");write(directory,state);queue.remove(directory);
                log.info("event=export_cancelled taskId={} exportId={}",taskId,id);
                Thread thread=running.get(directory);if(thread!=null)thread.interrupt();else{reservations.remove(directory);releaseQueued(directory);clean(directory);}
            }return response(state);}
    }
    public JsonNode data(String taskId,String id) throws IOException {
        synchronized(access){Path file=artifact(taskId,id);if(!file.getFileName().toString().endsWith(".json")||Files.size(file)>524288)throw new ResponseStatusException(HttpStatus.CONFLICT,"Export is not a small JSON result");return mapper.readTree(file.toFile());}
    }
    public Path artifact(String taskId,String id) throws IOException {
        synchronized(access){Path directory=directory(taskId,id);ObjectNode state=read(directory);expire(directory,state);
        if(state.path("status").asText().equals("EXPIRED"))throw new ResponseStatusException(HttpStatus.GONE,"Export has expired");
        if(!state.path("status").asText().equals("COMPLETED"))throw new ResponseStatusException(HttpStatus.CONFLICT,"Export is not complete");
        Path file=directory.resolve(state.path("fileName").asText()).normalize();
        if(!file.startsWith(directory) || !Files.isRegularFile(file) || !file.toRealPath().startsWith(directory.toRealPath()))throw new ResponseStatusException(HttpStatus.NOT_FOUND,"Export artifact not found");
        return file;}
    }
    private Path directory(String taskId,String id) {
        if(!id.matches("[a-fA-F0-9-]{36}"))throw new IllegalArgumentException("Invalid export ID");
        return files.getTaskOutputDirectory(taskId).resolve("exports").resolve(id);
    }
    private ObjectNode read(Path directory) throws IOException {
        Path file=directory.resolve("status.json");
        if(!Files.isRegularFile(file) || !file.toRealPath().startsWith(files.resultRoot().toRealPath()))throw new ResponseStatusException(HttpStatus.NOT_FOUND,"Export not found");
        return (ObjectNode)mapper.readTree(file.toFile());
    }
    private ObjectNode response(JsonNode state) {
        ObjectNode response=((ObjectNode)state).deepCopy();response.remove(List.of("request","fileName","reservedBytes","artifactCleanupPending"));
        for(String name:List.of("mode","fields","variantKeys","subEvent","snapshot","requestKey"))if(state.path("request").has(name))response.set(name,state.path("request").get(name));
        if(state.path("status").asText().equals("COMPLETED"))response.put("downloadUrl","/svlink/api/v1/tasks/"+state.path("taskId").asText()+"/exports/"+state.path("exportId").asText()+"/download");
        return response;
    }
    private void write(Path directory,JsonNode state) throws IOException {
        Path temporary=directory.resolve("status.json.partial");mapper.writeValue(temporary.toFile(),state);
        Files.move(temporary,directory.resolve("status.json"),StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);
    }
    @EventListener(ApplicationReadyEvent.class)
    public void recover() throws IOException {
        synchronized(access){if(ready)return;
        for(Path directory:pending()) {
            try{
            ObjectNode state=read(directory);String status=state.path("status").asText();
            if(status.equals("RUNNING")){state.put("status","FAILED");state.put("error","Server restarted during export; create a new export");cleanFailed(directory,state);write(directory,state);}
            else if(status.equals("QUEUED")){
                if(queue.size()<limits.getMaxQueuedTasks() && queue.stream().noneMatch(p->p.getParent().equals(directory.getParent()))){queuedLeases.put(directory,access.lease(state.path("taskId").asText()));queue.addLast(directory);reservations.put(directory,state.path("reservedBytes").asLong(2147483648L));}
                else{state.put("status","FAILED");state.put("error","Recovered queue exceeds admission limit; resubmit");clean(directory);write(directory,state);}
            }else expire(directory,state);
            if(status.equals("RUNNING")||status.equals("QUEUED"))log.info("event=export_recovered taskId={} exportId={} previousStatus={} status={}",
                    state.path("taskId").asText(),state.path("exportId").asText(),status,state.path("status").asText());
            }catch(IOException|RuntimeException error){log.warn("event=export_recovery_failed taskId={} exportId={} errorType={}",
                    directory.getParent().getParent().getFileName(),directory.getFileName(),error.getClass().getSimpleName());}
        }ready=true;}
    }
    private List<Path> taskExports(String taskId) throws IOException {
        Path root=files.getTaskOutputDirectory(taskId).resolve("exports");if(!Files.isDirectory(root,LinkOption.NOFOLLOW_LINKS))return List.of();
        var result=new java.util.ArrayList<Path>();
        try(var directories=Files.newDirectoryStream(root)){for(Path directory:directories)if(Files.isDirectory(directory,LinkOption.NOFOLLOW_LINKS)&&Files.isRegularFile(directory.resolve("status.json"),LinkOption.NOFOLLOW_LINKS))result.add(directory);}return result;
    }
    private List<Path> pending() throws IOException {
        Path root=files.resultRoot();if(!Files.isDirectory(root))return List.of();var result=new java.util.ArrayList<Path>();
        try(var tasks=Files.newDirectoryStream(root)){for(Path task:tasks)if(Files.isDirectory(task,LinkOption.NOFOLLOW_LINKS))result.addAll(taskExports(task.getFileName().toString()));}return result;
    }
    private void expire(Path directory,ObjectNode state) throws IOException {
        if(state.hasNonNull("diagnosticsExpiresAt") && !state.path("diagnosticsExpired").asBoolean()
                && !Instant.parse(state.path("diagnosticsExpiresAt").asText()).isAfter(Instant.now())
                && !access.isLeased(state.path("taskId").asText())){
            clean(directory);state.put("diagnosticsExpired",true);write(directory,state);
            log.info("event=export_diagnostics_expired taskId={} exportId={}",state.path("taskId").asText(),state.path("exportId").asText());
        }
        if(state.path("status").asText().equals("COMPLETED")){
            Instant until=state.hasNonNull("expiresAt")?Instant.parse(state.path("expiresAt").asText()):Instant.parse(state.path("completedAt").asText()).plusSeconds(java.time.Duration.ofHours(limits.getExportRetentionHours()).getSeconds());
            if(!until.isAfter(Instant.now())){
                state.put("status","EXPIRED").put("sizeBytes",0).put("artifactCleanupPending",true);
                write(directory,state);
                log.info("event=export_expired taskId={} exportId={}",state.path("taskId").asText(),state.path("exportId").asText());
            }
        }
        // Reject new reads at the deadline while preserving files for admitted downloads.
        if(state.path("artifactCleanupPending").asBoolean() && !access.isLeased(state.path("taskId").asText())){
            clean(directory);
            state.remove("artifactCleanupPending");
            write(directory,state);
        }
    }
    @Scheduled(fixedDelayString="${sdfa.cleanup-interval-ms:3600000}")
    public void cleanup(){synchronized(access){
        if(!ready)return;long started=System.nanoTime();int checked=0,errors=0;
        try{
            for(Path directory:pending()){
                try{ObjectNode state=read(directory);expire(directory,state);checked++;}
                catch(IOException|RuntimeException error){errors++;log.warn("event=export_cleanup_failed taskId={} exportId={} errorType={}",
                        directory.getParent().getParent().getFileName(),directory.getFileName(),error.getClass().getSimpleName());}
            }
        }catch(IOException error){errors++;log.warn("event=export_cleanup_scan_failed errorType={}",error.getClass().getSimpleName(),error);}
        log.info("event=export_cleanup_completed checked={} errors={} elapsedMs={}",checked,errors,com.fudan.sdfa.util.LogContext.elapsedMs(started));
    }}
    private void clean(Path directory) throws IOException {
        try(var paths=Files.walk(directory)){for(Path path:(Iterable<Path>)paths.sorted(java.util.Comparator.reverseOrder())::iterator)if(!path.equals(directory)&&!path.equals(directory.resolve("status.json")))Files.deleteIfExists(path);}
    }
    private void cleanFailed(Path directory,ObjectNode state) throws IOException {
        Path diagnostic=directory.resolve("export.log");
        byte[] tail=null;
        if(Files.isRegularFile(diagnostic,java.nio.file.LinkOption.NOFOLLOW_LINKS)){
            try(var input=Files.newByteChannel(diagnostic)){
                int length=(int)Math.min(input.size(),65536L);
                var buffer=java.nio.ByteBuffer.allocate(length);input.position(input.size()-length);
                while(buffer.hasRemaining() && input.read(buffer)!=-1) { }
                tail=java.util.Arrays.copyOf(buffer.array(),buffer.position());
            }
        }
        clean(directory);
        if(tail!=null){
            Files.write(diagnostic,tail);
            state.put("diagnosticsExpiresAt",Instant.now().plus(java.time.Duration.ofHours(limits.getExportRetentionHours())).toString());
        }
    }
    @Scheduled(fixedDelayString="${sdfa.queue-poll-interval-ms:2000}")
    public void poll() {
        synchronized(access){if(!ready||active.get()||queue.isEmpty()){if(queue.isEmpty())heavyIo.withdraw("export");return;}
        HeavyIoBudget.Lease heavy=null;TaskAccessService.Lease lease=null;Path directory=null;
        try {
            if(!storage.mayStart())return;heavy=heavyIo.tryAcquire("export");if(heavy==null)return;
            directory=queue.removeFirst();ObjectNode state=read(directory);
            if(!state.path("status").asText().equals("QUEUED")){reservations.remove(directory);releaseQueued(directory);heavy.close();return;}
            String taskId=state.path("taskId").asText();access.requireFinished(taskId);
            long reserved=reservations.remove(directory);long budget=Math.min(reserved,remaining(taskId));reservations.put(directory,budget);
            state.put("reservedBytes",budget);lease=queuedLeases.remove(directory);if(lease==null)lease=access.lease(taskId);state.put("status","RUNNING");state.put("startedAt",Instant.now().toString());write(directory,state);active.set(true);
            final var jobDirectory=directory;final var jobLease=lease;final var ioLease=heavy;
            executor.execute(()->{synchronized(access){running.put(jobDirectory,Thread.currentThread());}try(jobLease;ioLease){run(jobDirectory,state);}finally{synchronized(access){running.remove(jobDirectory);reservations.remove(jobDirectory);active.set(false);}Thread.interrupted();}});
        }catch(Exception e){if(heavy!=null)heavy.close();if(lease!=null)lease.close();active.set(false);
            if(directory!=null){reservations.remove(directory);releaseQueued(directory);try{ObjectNode state=read(directory);state.put("status","FAILED");state.put("error",e.getMessage());clean(directory);write(directory,state);}catch(IOException|ResponseStatusException ignored){}}
            log.warn("event=export_dispatch_failed taskId={} exportId={} errorType={}",
                    directory==null?"none":directory.getParent().getParent().getFileName(),directory==null?"none":directory.getFileName(),e.getClass().getSimpleName(),e);
        }}
    }
    private boolean cancelled(Path directory){if(Thread.currentThread().isInterrupted())return true;synchronized(access){try{return read(directory).path("status").asText().equals("CANCELLED");}catch(IOException e){return true;}}}
    private void run(Path directory,ObjectNode state) {
        java.util.Map<String,String> context = new java.util.HashMap<>();
        context.put("taskId",state.path("taskId").asText());context.put("exportId",state.path("exportId").asText());
        if(state.path("requestId").asText().matches("[a-f0-9-]{36}"))context.put("requestId",state.path("requestId").asText());
        try(var scope=com.fudan.sdfa.util.LogContext.restore(context)){runInContext(directory,state);}
    }
    private void runInContext(Path directory,ObjectNode state) {
        Process process=null;
        long started=System.nanoTime();
        log.info("event=export_started format={}",state.path("format").asText());
        try {
            String id=state.path("taskId").asText();storage.checkpoint(id);long budget=state.path("reservedBytes").asLong();
            Path artifact;
            if(cancelled(directory))throw new InterruptedException("Export cancelled");
            if(isDbnsfp(state.path("request")))artifact=dbnsfp.export(id,state.path("request"),directory,()->cancelled(directory),budget);
            else {
                Path database=files.getTaskOutputDirectory(id).resolve("results.sqlite").toAbsolutePath();
                List<String> command=new java.util.ArrayList<>(List.of(resolvePython(),Path.of(script).toAbsolutePath().normalize().toString(),"--database",database.toString(),"--output",directory.toString(),"--format",state.path("format").asText(),"--request-json",mapper.writeValueAsString(state.path("request"))));
                if(localRepository!=null&&!localRepository.isBlank()){command.add("--repository");command.add(Path.of(localRepository).toAbsolutePath().normalize().toString());}
                ProcessBuilder builder=new ProcessBuilder(command);
                Path scriptPath=Path.of(script).toAbsolutePath().normalize();
                if(scriptPath.getFileName().toString().equals("export_results.py")&&Files.isRegularFile(scriptPath.getParent().resolve("__init__.py"))){
                    command.set(1,"-m");command.add(2,scriptPath.getParent().getFileName()+".export_results");
                    builder=new ProcessBuilder(command).directory(scriptPath.getParent().getParent().toFile());
                }
                if(!geneLocusRoot.isBlank())builder.environment().put("SVLINK_GENE_LOCUS_ROOT",geneLocusRoot);
                process=builder.redirectErrorStream(true).redirectOutput(directory.resolve("export.log").toFile()).start();
                long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(timeout);
                while(!process.waitFor(250,TimeUnit.MILLISECONDS)){
                    if(cancelled(directory))throw new InterruptedException("Export cancelled");
                    if(System.nanoTime()>deadline)throw new IOException("Export timed out");
                    if(storage.bytes(directory)>budget)throw new IOException("Export storage budget exceeded");
                }
                if(process.exitValue()!=0){log.warn("event=export_process_failed exitCode={} logFile={}",process.exitValue(),directory.resolve("export.log"));throw new IOException("Export process failed; check server configuration");}
                String format=state.path("format").asText();artifact=directory.resolve(format.equals("html")?"report.zip":"variants."+format);
            }
            if(!Files.isRegularFile(artifact)||!artifact.toRealPath().startsWith(directory.toRealPath()))throw new IOException("Export did not produce a valid artifact");
            if(Files.size(artifact)>budget)throw new IOException("Export storage budget exceeded");
            MessageDigest digest=MessageDigest.getInstance("SHA-256");
            try(var stream=Files.newInputStream(artifact)){byte[] buffer=new byte[65536];int count;while((count=stream.read(buffer))!=-1){if(cancelled(directory))throw new InterruptedException("Export cancelled");digest.update(buffer,0,count);}}
            synchronized(access){if(cancelled(directory))throw new InterruptedException("Export cancelled");
                storage.checkpoint(id);state.put("status","COMPLETED");state.put("fileName",artifact.getFileName().toString());state.put("sizeBytes",Files.size(artifact));state.put("sha256",HexFormat.of().formatHex(digest.digest()));Instant completed=Instant.now();state.put("completedAt",completed.toString());state.put("expiresAt",completed.plus(java.time.Duration.ofHours(limits.getExportRetentionHours())).toString());write(directory,state);}
            log.info("event=export_completed elapsedMs={} sizeBytes={} expiresAt={}",com.fudan.sdfa.util.LogContext.elapsedMs(started),state.path("sizeBytes").asLong(),state.path("expiresAt").asText());
        }catch(Exception e){
            log.warn("event=export_failed elapsedMs={} errorType={}",com.fudan.sdfa.util.LogContext.elapsedMs(started),e.getClass().getSimpleName(),e);
            if(process!=null){process.descendants().forEach(ProcessHandle::destroyForcibly);process.destroyForcibly();try{process.waitFor(5,TimeUnit.SECONDS);}catch(InterruptedException ignored){}}
            synchronized(access){try{boolean cancelled=cancelled(directory)||e instanceof InterruptedException;state.put("status",cancelled?"CANCELLED":"FAILED");state.put("error",e.getMessage()==null?"Export failed":e.getMessage());cleanFailed(directory,state);write(directory,state);}catch(IOException persist){org.slf4j.LoggerFactory.getLogger(getClass()).error("Unable to persist export status",persist);}}
        }
    }
    private String resolvePython(){Path configured=Path.of(python);return Files.isRegularFile(configured)?configured.toAbsolutePath().normalize().toString():python;}
    @PreDestroy public void stop(){executor.shutdownNow();synchronized(access){for(var lease:queuedLeases.values())if(lease!=null)lease.close();queuedLeases.clear();}}
}
