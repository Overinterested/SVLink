package com.fudan.sdfa.service;

public final class TaskQueuedEvent {

    private final String taskId;

    public TaskQueuedEvent(String taskId) {
        this.taskId = taskId;
    }

    public String getTaskId() {
        return taskId;
    }
}
