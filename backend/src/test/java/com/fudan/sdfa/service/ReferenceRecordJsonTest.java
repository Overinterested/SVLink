package com.fudan.sdfa.service;

import com.fasterxml.jackson.core.exc.StreamConstraintsException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fudan.sdfa.config.SvlinkLimitsProperties;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.ConfigDataApplicationContextInitializer;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.*;

class ReferenceRecordJsonTest {
    @TempDir Path root;

    @EnableConfigurationProperties(SvlinkLimitsProperties.class)
    static class LimitsConfig {}

    @Test void defaultObjectLimitIs256MiBAndCannotExceedItsHardCeiling() {
        var limits = new SvlinkLimitsProperties();
        var mapper = new ObjectMapper();
        assertEquals(268_435_456, new ReferenceRecordJson(mapper, limits).maxObjectBytes);
        limits.setMaxRecordObjectBytes(268_435_457);
        assertThrows(IllegalArgumentException.class, () -> new ReferenceRecordJson(mapper, limits));
    }

    @Test void defaultStringLimitIs96MillionAndCannotExceedItsHardCeiling() {
        var limits = new SvlinkLimitsProperties();
        assertEquals(96_000_000, limits.getMaxResultJsonStringChars());
        assertDoesNotThrow(() -> new ReferenceRecordJson(new ObjectMapper(), limits));

        limits.setMaxResultJsonStringChars(96_000_001);
        assertThrows(IllegalArgumentException.class,
                () -> new ReferenceRecordJson(new ObjectMapper(), limits));
    }

    @Test void serverConfigurationOverridesOnlyTheReferenceParser() throws Exception {
        Path config = Files.writeString(root.resolve("svlink-server.yml"), """
                {"svlink":{"limits":{"max-result-json-string-chars":1024,"max-record-object-bytes":1048576}}}
                """);
        ObjectMapper mapper = new ObjectMapper();
        int originalLimit = mapper.getFactory().streamReadConstraints().getMaxStringLength();
        String json = "{\"value\":\"" + "x".repeat(40_000) + "\"}";
        new ApplicationContextRunner()
                .withInitializer(new ConfigDataApplicationContextInitializer())
                .withPropertyValues("spring.config.additional-location=" + config.toUri())
                .withUserConfiguration(LimitsConfig.class, ReferenceRecordJson.class)
                .withBean(ObjectMapper.class, () -> mapper)
                .run(context -> {
                    assertNull(context.getStartupFailure());
                    assertEquals(1024, context.getBean(SvlinkLimitsProperties.class).getMaxResultJsonStringChars());
                    assertEquals(1_048_576, context.getBean(ReferenceRecordJson.class).maxObjectBytes);
                    assertThrows(StreamConstraintsException.class,
                            () -> context.getBean(ReferenceRecordJson.class).reader.readTree(json));
                    assertEquals(originalLimit, mapper.getFactory().streamReadConstraints().getMaxStringLength());
                    assertEquals(40_000, mapper.readTree(json).path("value").asText().length());
                });
    }
}
