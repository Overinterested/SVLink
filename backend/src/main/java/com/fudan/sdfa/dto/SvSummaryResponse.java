package com.fudan.sdfa.dto;

import java.util.LinkedHashMap;
import java.util.Map;

public class SvSummaryResponse {
    private long totalVariants;
    private long totalLength;
    private double meanLength;
    private long passCount;
    private long filteredCount;
    private long unassessedFilterCount;
    private final Map<String, Long> svTypeCounts = new LinkedHashMap<>();
    private final Map<String, Long> chromosomeCounts = new LinkedHashMap<>();
    private final Map<String, Long> lengthBins = new LinkedHashMap<>();
    private final Map<String, Long> geneRegionCounts = new LinkedHashMap<>();
    private final Map<String, Long> filterCounts = new LinkedHashMap<>();
    private final Map<String, Long> qualityCounts = new LinkedHashMap<>();
    private final Map<String, Long> alleleFrequencyBins = new LinkedHashMap<>();
    private final Map<String, Long> carrierBins = new LinkedHashMap<>();

    public long getTotalVariants() { return totalVariants; }
    public void setTotalVariants(long totalVariants) { this.totalVariants = totalVariants; }
    public long getTotalLength() { return totalLength; }
    public void setTotalLength(long totalLength) { this.totalLength = totalLength; }
    public double getMeanLength() { return meanLength; }
    public void setMeanLength(double meanLength) { this.meanLength = meanLength; }
    public long getPassCount() { return passCount; }
    public void setPassCount(long passCount) { this.passCount = passCount; }
    public long getFilteredCount() { return filteredCount; }
    public void setFilteredCount(long filteredCount) { this.filteredCount = filteredCount; }
    public long getUnassessedFilterCount() { return unassessedFilterCount; }
    public void setUnassessedFilterCount(long unassessedFilterCount) { this.unassessedFilterCount = unassessedFilterCount; }
    public Map<String, Long> getSvTypeCounts() { return svTypeCounts; }
    public Map<String, Long> getChromosomeCounts() { return chromosomeCounts; }
    public Map<String, Long> getLengthBins() { return lengthBins; }
    public Map<String, Long> getGeneRegionCounts() { return geneRegionCounts; }
    public Map<String, Long> getFilterCounts() { return filterCounts; }
    public Map<String, Long> getQualityCounts() { return qualityCounts; }
    public Map<String, Long> getAlleleFrequencyBins() { return alleleFrequencyBins; }
    public Map<String, Long> getCarrierBins() { return carrierBins; }
}
