package com.fudan.sdfa.config;

import lombok.Getter;
import lombok.Setter;
import org.springframework.boot.context.properties.ConfigurationProperties;

@Getter
@Setter
@ConfigurationProperties(prefix = "svlink.feedback")
public class FeedbackProperties {
    private boolean enabled = false;
    private String directory = "./data/feedback";
    private int retentionDays = 90;
    private int maxSubmissionsPerHour = 60;
    private int maxStoredSubmissions = 10000;
}
