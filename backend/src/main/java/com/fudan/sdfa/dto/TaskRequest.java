package com.fudan.sdfa.dto;

import java.util.List;
import java.util.Map;

public class TaskRequest {
    private List<String> inputFileIds;
    /**
     * Kept for clients built against the first prototype. New clients must use
     * inputFileIds so the server remains in control of the resolved paths.
     */
    private List<String> inputFiles;
    private Map<String, Object> parameters;
    private Map<String, String> uploadTokens;

    public TaskRequest() {}

    public List<String> getInputFileIds() { return inputFileIds; }
    public void setInputFileIds(List<String> inputFileIds) { this.inputFileIds = inputFileIds; }
    public List<String> getInputFiles() { return inputFiles; }
    public void setInputFiles(List<String> inputFiles) { this.inputFiles = inputFiles; }
    public Map<String, Object> getParameters() { return parameters; }
    public void setParameters(Map<String, Object> parameters) { this.parameters = parameters; }
    public Map<String, String> getUploadTokens() { return uploadTokens; }
    public void setUploadTokens(Map<String, String> uploadTokens) { this.uploadTokens = uploadTokens; }
}
