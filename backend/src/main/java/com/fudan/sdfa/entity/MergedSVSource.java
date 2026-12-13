package com.fudan.sdfa.entity;

import jakarta.persistence.*;
import lombok.*;
import java.io.Serializable;
import java.time.LocalDateTime;

@Entity
@Table(name = "merged_sv_sources")
@Data
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class MergedSVSource implements Serializable {

    private static final long serialVersionUID = 1L;

    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;

    @Column(name = "merge_task_id")
    private String mergeTaskId;

    @Column(name = "merged_sv_id")
    private String mergedSvId;

    @Column(name = "sample_id")
    private String sampleId;

    @Column(name = "source_sv_id")
    private String sourceSvId;

    @Column(name = "chrom")
    private String chrom;

    @Column(name = "start_pos")
    private Long startPos;

    @Column(name = "end_pos")
    private Long endPos;

    @Column(name = "sv_type")
    private String svType;

    @Column(name = "overlap_percentage")
    private Float overlapPercentage;

    @Column(name = "created_at")
    private LocalDateTime createdAt;
}
