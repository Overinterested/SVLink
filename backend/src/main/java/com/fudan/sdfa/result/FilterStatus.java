package com.fudan.sdfa.result;

/** VCF '.' and absent BED FILTER describe unassessed records, not caller PASS. */
public final class FilterStatus {
    private FilterStatus() {}

    public static String label(String value) {
        return value == null || value.isBlank() ? "MISSING" : value.trim();
    }

    public static boolean passed(String value) { return "PASS".equalsIgnoreCase(label(value)); }

    public static boolean unassessed(String value) {
        String label = label(value);
        return ".".equals(label) || "MISSING".equalsIgnoreCase(label);
    }
}
