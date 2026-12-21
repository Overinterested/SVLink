package com.fudan.sdfa.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.ObjectReader;
import com.fudan.sdfa.config.SvlinkLimitsProperties;
import org.springframework.stereotype.Component;

/** Parser for task-local reference records stored by the annotation pipeline. */
@Component
final class ReferenceRecordJson {
    static final int MAX_STRING_CHARS = 96_000_000;
    final ObjectReader reader;
    final long maxObjectBytes;

    ReferenceRecordJson(ObjectMapper mapper, SvlinkLimitsProperties limits) {
        int maxChars = limits.getMaxResultJsonStringChars();
        if (maxChars < 1 || maxChars > MAX_STRING_CHARS) {
            throw new IllegalArgumentException("svlink.limits.max-result-json-string-chars must be between 1 and " + MAX_STRING_CHARS);
        }
        maxObjectBytes = limits.getMaxRecordObjectBytes();
        if (maxObjectBytes < 1 || maxObjectBytes > SvlinkLimitsProperties.MAX_REFERENCE_OBJECT_BYTES) {
            throw new IllegalArgumentException("svlink.limits.max-record-object-bytes must be between 1 and "
                    + SvlinkLimitsProperties.MAX_REFERENCE_OBJECT_BYTES);
        }
        ObjectMapper referenceMapper = mapper.copy();
        var factory = referenceMapper.getFactory();
        factory.setStreamReadConstraints(factory.streamReadConstraints().rebuild().maxStringLength(maxChars).build());
        reader = referenceMapper.reader();
    }
}
