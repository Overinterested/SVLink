package com.fudan.sdfa.repository;

import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.entity.Task.TaskStatus;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;
import java.util.List;

@Repository
public interface TaskRepository extends JpaRepository<Task, String> {
    List<Task> findByStatus(TaskStatus status);
    List<Task> findByStatusOrderByCreatedAtAsc(TaskStatus status);
    long countByStatus(TaskStatus status);
    long count();
    List<Task> findTop50ByOrderByCreatedAtDesc();
    List<Task> findTop10ByStatusOrderByCreatedAtAsc(TaskStatus status);
    @org.springframework.transaction.annotation.Transactional
    @org.springframework.data.jpa.repository.Modifying(clearAutomatically=true)
    @org.springframework.data.jpa.repository.Query("update Task t set t.status=:running,t.startedAt=:started where t.id=:id and t.status=:queued")
    int claimQueued(@org.springframework.data.repository.query.Param("id") String id,@org.springframework.data.repository.query.Param("started") java.time.LocalDateTime started,@org.springframework.data.repository.query.Param("queued") TaskStatus queued,@org.springframework.data.repository.query.Param("running") TaskStatus running);
}
