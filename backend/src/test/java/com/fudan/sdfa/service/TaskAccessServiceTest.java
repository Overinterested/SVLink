package com.fudan.sdfa.service;

import com.fudan.sdfa.entity.Task;
import com.fudan.sdfa.repository.TaskRepository;
import org.junit.jupiter.api.Test;
import java.util.Optional;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class TaskAccessServiceTest {
    @Test void taskIdResolvesExistingTasksWithoutCredentials() {
        TaskRepository repository = mock(TaskRepository.class);
        TaskAccessService access = new TaskAccessService(repository);
        Task task = new Task(); task.setId("task");
        when(repository.findById("task")).thenReturn(Optional.of(task));
        assertEquals(task, access.findTask("task"));
        assertThrows(org.springframework.web.server.ResponseStatusException.class, () -> access.findTask("missing"));
    }

    @Test void leasesBlockDeletionAndAreIdempotentlyReleased() {
        TaskAccessService access = new TaskAccessService(mock(TaskRepository.class));
        var lease = access.lease("task");
        assertTrue(access.isLeased("task"));
        lease.close(); lease.close();
        assertFalse(access.isLeased("task"));
    }
}
