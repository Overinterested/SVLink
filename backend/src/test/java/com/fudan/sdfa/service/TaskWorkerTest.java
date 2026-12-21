package com.fudan.sdfa.service;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.repository.TaskRepository;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Executor;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
class TaskWorkerTest {
 @Test void fourConfiguredJobsCanRunAndFifthWaits() throws Exception {
  var tasks=mock(TaskService.class);var repo=mock(TaskRepository.class);var storage=mock(TaskStorageService.class);
  when(storage.mayStart()).thenReturn(true);
  var queued=java.util.stream.IntStream.range(0,5).mapToObj(i->Task.builder().id("job"+i).parameters("{\"queue_weight\":2}").build()).toList();
  when(repo.findTop10ByStatusOrderByCreatedAtAsc(Task.TaskStatus.QUEUED)).thenReturn(queued);
  var limits=new com.fudan.sdfa.config.SvlinkLimitsProperties();limits.setMaxActiveJobs(4);limits.setMaxParallelSlots(8);limits.setHeavyIoConcurrency(4);
  List<Runnable> pending=new ArrayList<>();
  var worker=new TaskWorker(tasks,repo,storage,pending::add,new ObjectMapper(),limits,new HeavyIoBudget(limits));
  ReflectionTestUtils.setField(worker,"ready",true);worker.poll();worker.poll();
  assertEquals(4,pending.size());assertEquals("active_job_limit",ReflectionTestUtils.getField(worker,"blockedReason"));
  pending.forEach(Runnable::run);verify(tasks,never()).executeTask("job4");
 }
 @Test void invalidSlotConfigurationFailsBeforeScheduling() {
  TaskWorker worker=new TaskWorker(mock(TaskService.class),mock(TaskRepository.class),mock(TaskStorageService.class),Runnable::run,new ObjectMapper());
  ReflectionTestUtils.setField(worker,"maxParallelSlots",1);
  assertThrows(IllegalArgumentException.class,worker::validateLimits);
 }
 @Test void oneActiveJobAllowsWeightTwoAndDoesNotRedispatchPendingWork() throws Exception {
  var tasks=mock(TaskService.class);var repo=mock(TaskRepository.class);var storage=mock(TaskStorageService.class);
  List<Runnable> waiting=new ArrayList<>();Executor executor=waiting::add;
  Task a=Task.builder().id("a").parameters("{\"queue_weight\":2}").build(),b=Task.builder().id("b").parameters("{\"queue_weight\":1}").build();
  when(storage.mayStart()).thenReturn(true);
  when(repo.findTop10ByStatusOrderByCreatedAtAsc(Task.TaskStatus.QUEUED)).thenReturn(List.of(a,b));
  TaskWorker worker=new TaskWorker(tasks,repo,storage,executor,new ObjectMapper());ReflectionTestUtils.setField(worker,"ready",true);
  worker.poll();worker.poll();assertEquals(1,waiting.size());waiting.remove(0).run();verify(tasks).executeTask("a");
  when(repo.findTop10ByStatusOrderByCreatedAtAsc(Task.TaskStatus.QUEUED)).thenReturn(List.of(b));
  worker.poll();assertEquals(1,waiting.size());waiting.remove(0).run();verify(tasks).executeTask("b");
 }
 @Test void twoThousandQueuedJobsRemainBoundedFifoAndRecoverAfterFailureRejection() throws Exception {
  var tasks=mock(TaskService.class);var repo=mock(TaskRepository.class);var storage=mock(TaskStorageService.class);
  List<Task> queued=new ArrayList<>();for(int i=0;i<2000;i++)queued.add(Task.builder().id(String.format("job-%04d",i)).status(Task.TaskStatus.QUEUED).createdAt(java.time.LocalDateTime.of(2026,10,14,0,0).plusSeconds(i)).parameters(i%3==0?"{\"queue_weight\":2}":"{\"queue_weight\":1}").build());
  Task interrupted=Task.builder().id("pre-restart-running").status(Task.TaskStatus.RUNNING).build();when(repo.findByStatus(Task.TaskStatus.RUNNING)).thenReturn(List.of(interrupted));when(storage.mayStart()).thenReturn(true);
  when(repo.findTop10ByStatusOrderByCreatedAtAsc(Task.TaskStatus.QUEUED)).thenAnswer(call->queued.stream().filter(t->t.getStatus()==Task.TaskStatus.QUEUED).limit(10).toList());when(repo.save(any(Task.class))).thenAnswer(call->call.getArgument(0));
  List<Runnable> pending=new ArrayList<>();java.util.concurrent.atomic.AtomicBoolean reject=new java.util.concurrent.atomic.AtomicBoolean(true);Executor executor=run->{if(reject.getAndSet(false))throw new java.util.concurrent.RejectedExecutionException("first dispatch rejected");pending.add(run);};
  TaskWorker worker=new TaskWorker(tasks,repo,storage,executor,new ObjectMapper());ReflectionTestUtils.setField(worker,"maxParallelSlots",2);ReflectionTestUtils.setField(worker,"maxActiveJobs",1);worker.validateLimits();worker.recover();assertEquals(Task.TaskStatus.FAILED,interrupted.getStatus());verify(storage).completed(interrupted);
  List<String> order=new ArrayList<>();doAnswer(call->{String id=call.getArgument(0);Task task=queued.get(Integer.parseInt(id.substring(4)));task.setStatus(Task.TaskStatus.RUNNING);order.add(id);if(id.equals("job-0333")){task.setStatus(Task.TaskStatus.FAILED);throw new IllegalStateException("controlled annotation failure");}task.setStatus(Task.TaskStatus.COMPLETED);return null;}).when(tasks).executeTask(anyString());
  worker.poll();assertTrue(pending.isEmpty());assertEquals(0,((java.util.concurrent.atomic.AtomicInteger)ReflectionTestUtils.getField(worker,"activeJobs")).get());
  int failed=0,maxActive=0,maxSlots=0;for(int i=0;i<2000;i++){
   if(i==1000){when(storage.mayStart()).thenReturn(false);worker.poll();assertTrue(pending.isEmpty());when(storage.mayStart()).thenReturn(true);}
   worker.poll();worker.poll();assertEquals(1,pending.size());int active=((java.util.concurrent.atomic.AtomicInteger)ReflectionTestUtils.getField(worker,"activeJobs")).get(),slots=((java.util.concurrent.atomic.AtomicInteger)ReflectionTestUtils.getField(worker,"activeSlots")).get();maxActive=Math.max(maxActive,active);maxSlots=Math.max(maxSlots,slots);assertEquals(i%3==0?2:1,slots);
   try{pending.remove(0).run();}catch(IllegalStateException e){assertEquals("controlled annotation failure",e.getMessage());failed++;}
   assertEquals(0,((java.util.concurrent.atomic.AtomicInteger)ReflectionTestUtils.getField(worker,"activeJobs")).get());assertEquals(0,((java.util.concurrent.atomic.AtomicInteger)ReflectionTestUtils.getField(worker,"activeSlots")).get());assertTrue(((java.util.Set<?>)ReflectionTestUtils.getField(worker,"dispatched")).isEmpty());
  }
  worker.poll();assertTrue(pending.isEmpty());assertEquals(1,maxActive);assertEquals(2,maxSlots);assertEquals(1,failed);assertEquals(2000,order.size());for(int i=0;i<2000;i++)assertEquals(String.format("job-%04d",i),order.get(i));assertEquals(1999,queued.stream().filter(t->t.getStatus()==Task.TaskStatus.COMPLETED).count());verify(tasks,times(2000)).executeTask(anyString());
 }
 @Test void rejectedDispatchReleasesCountersAndIdentity() throws Exception {
  var tasks=mock(TaskService.class);var repo=mock(TaskRepository.class);var storage=mock(TaskStorageService.class);
  when(storage.mayStart()).thenReturn(true);
  when(repo.findTop10ByStatusOrderByCreatedAtAsc(Task.TaskStatus.QUEUED)).thenReturn(List.of(Task.builder().id("a").parameters("{}").build()));
  Executor executor=command->{throw new java.util.concurrent.RejectedExecutionException();};
  TaskWorker worker=new TaskWorker(tasks,repo,storage,executor,new ObjectMapper());ReflectionTestUtils.setField(worker,"ready",true);worker.poll();worker.poll();
  assertEquals(0,((java.util.concurrent.atomic.AtomicInteger)ReflectionTestUtils.getField(worker,"activeJobs")).get());
  assertTrue(((java.util.Set<?>)ReflectionTestUtils.getField(worker,"dispatched")).isEmpty());
 }
}
