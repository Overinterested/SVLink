# SVLink HG002 benchmark run notes

[runs.tsv](runs.tsv) contains the 20 completed GRCh38 web runs reported in Supplementary Tables S3 and S4. Each row represents one observation. Rows follow the table order. Use `series`, `caller`, `input_records` and `panel` together to select a run.

| Series | Inputs | Resource panels | Rows |
| --- | --- | --- | ---: |
| `caller` (Table S3) | Ten original caller VCFs | Baseline-27 | 10 |
| `size` (Table S4 and main Table 2) | Five nested cuteSV subsets, each used twice | Baseline-27 and All-30 | 10 |

## Notes

1. **Inputs and panels.** The caller names match the benchmark downloads. The tables label cuteSV 2.0.3 as `cuteSV2` and pbsv as `PBSV`. Match a file by caller and input count, then verify it against [SHA256SUMS](SHA256SUMS). The [sampling instructions](README.md) describe the nested subsets. All-30 appears as Expanded-30 in Table S4. It adds GWAS Catalog, phyloP100way and phastCons100way to Baseline-27. Both exclude dbNSFP. [panels.tsv](panels.tsv) lists membership and the release labels recorded on 8 December 2026.

2. **Filtering.** `input_records` counts VCF rows excluding headers. The server considered the first 50,000 records in file order, or all records for smaller inputs. It removed invalid intervals first, then events longer than 1,000,000 bp. No later records replaced exclusions. The counts satisfy both equations below.

   ```text
   considered_records = input_records - skipped_by_record_limit
   retained_records   = considered_records - invalid_intervals - over_1mb
   ```

3. **Execution.** Each annotation JVM had a limit of three resource workers (`resource_threads`) and a 20 GiB heap (`annotation_heap_gib`). `active_jobs_at_dispatch` counts jobs when the scheduler dispatched the run. It does not measure peak concurrency or CPU cores. The size series ran sequentially on 8 December 2026 for Baseline-27 and 9 December 2026 for All-30. Each combination ran once, with no control for cache state.

4. **Measurements.** `annotation_wall_s` measures elapsed time for the annotation subprocess. `annotation_peak_rss_gib` is its peak resident set size in GiB, converted from KiB by dividing by 1,048,576. This measure excludes other server processes. `report_and_index_s` covers the entire report and indexing stage. `task_elapsed_s` measures backend execution from task start to completion, including preparation and other overhead. It excludes upload and `queue_wait_ms`. The stage times therefore need not sum to the total. Round only for display.

5. **Evidence and missing values.** The final results workbook agrees with all 20 rows in Tables S3 and S4. Archived task logs corroborate the ten size runs and nine caller runs. For the successful **pbsv** rerun, the authors verified three resource workers, a `20g` heap limit and 1,285,856 ms elapsed (1,285.856 s) in the server history. The filtering counts, annotation time, peak RSS and report and indexing time come from Table S3 and the final results workbook. The successful run's dispatch count and queue wait were unavailable and appear as `NA`. Earlier failed pbsv attempts and a separate 31-resource diagnostic are excluded.
