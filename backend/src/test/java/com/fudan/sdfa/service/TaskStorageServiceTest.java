package com.fudan.sdfa.service;

import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.repository.TaskRepository;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.nio.file.Path;
import java.nio.file.Files;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;
import static org.mockito.Mockito.*;
import static org.junit.jupiter.api.Assertions.*;

class TaskStorageServiceTest {
    @TempDir Path directory;

    @Test void orphanCleanupCannotRaceUploadAssignmentDuringAdmission() throws Exception {
        var repository=mock(TaskRepository.class);var files=mock(FileService.class);
        var access=new TaskAccessService(repository);
        var storage=new TaskStorageService(repository,files,access);
        doAnswer(call->{assertTrue(Thread.holdsLock(access),"Orphan selection and removal must exclude queue admission and upload assignment");return null;})
                .when(files).removeOrphanUploads(any());
        storage.cleanup();
        verify(files).removeOrphanUploads(any());
    }
    @Test void expirySkipsDownloadsAndKeptTasksThenDeletesTerminalStorage() throws Exception {
        TaskRepository repository=mock(TaskRepository.class);FileService files=mock(FileService.class);
        TaskAccessService access=new TaskAccessService(repository);TaskStorageService storage=new TaskStorageService(repository,files,access);
        Task task=Task.builder().id("old").status(Task.TaskStatus.COMPLETED).createdAt(LocalDateTime.now().minusDays(10)).completedAt(LocalDateTime.now().minusDays(9)).expiresAt(LocalDateTime.now().minusDays(1)).build();
        when(repository.findById("old")).thenReturn(Optional.of(task));
        when(repository.findByStatus(Task.TaskStatus.COMPLETED)).thenReturn(List.of(task));
        when(files.getTaskOutputDirectory("old")).thenReturn(directory.resolve("old"));
        Files.createDirectories(directory.resolve("old"));Files.writeString(directory.resolve("old/results.sqlite"),"private");
        try(var lease=access.lease("old")){storage.cleanup();assertTrue(Files.exists(directory.resolve("old/results.sqlite")));assertThrows(org.springframework.web.server.ResponseStatusException.class,()->storage.delete("old"));}
        storage.keep("old",15);storage.cleanup();assertTrue(Files.exists(directory.resolve("old/results.sqlite")));
        assertThrows(IllegalArgumentException.class,()->storage.keep("old",16));
        task.setExpiresAt(LocalDateTime.now().minusSeconds(1));storage.cleanup();
        assertEquals(Task.TaskStatus.EXPIRED,task.getStatus());assertFalse(Files.exists(directory.resolve("old")));
        verify(files).removeTaskUploads("old");
    }
}
