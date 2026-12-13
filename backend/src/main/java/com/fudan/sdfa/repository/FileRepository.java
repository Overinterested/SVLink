package com.fudan.sdfa.repository;

import com.fudan.sdfa.entity.FileEntity;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

@Repository
public interface FileRepository extends JpaRepository<FileEntity, String> {
    java.util.List<FileEntity> findByTaskId(String taskId);
    java.util.List<FileEntity> findByTaskIdIsNullAndUploadedAtBefore(java.time.LocalDateTime before);
    @org.springframework.transaction.annotation.Transactional
    @org.springframework.data.jpa.repository.Modifying(clearAutomatically=true,flushAutomatically=true)
    @org.springframework.data.jpa.repository.Query("update FileEntity f set f.taskId=:taskId where f.id=:id and f.taskId is null")
    int claimTask(@org.springframework.data.repository.query.Param("id") String id,@org.springframework.data.repository.query.Param("taskId") String taskId);
}
