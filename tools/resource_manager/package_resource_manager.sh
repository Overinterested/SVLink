#!/usr/bin/env bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
OUTPUT="${1:-$REPO/data/resource-management/sdfa-resource-manager.tar.gz}"
mkdir -p "$(dirname "$OUTPUT")"
"${PYTHON_BIN:-python3}" - "$HERE" "$REPO" "$OUTPUT" <<'PY'
import os,csv,hashlib,json,shutil,sys,tarfile,tempfile
from pathlib import Path
here,repo,output=map(Path,sys.argv[1:])
names=['resource_inventory.py','record_operation.py','update_resource_inventory.sh','inventory.html','inventory.css','inventory.js',
       'resource-plan.tsv','README.md','COLLECTION.md','InventoryEccInfo.java','icons.json','ICONS-LICENSE.txt','pull_resource_inventory.sh',
       'collection-manifest.json','collection_pipeline.py','collection_normalize.py','LookupEccBuilder.java',
       'download_managed_resources.sh','convert_managed_resources.sh','check_collection_links.py','recover_core_remaining.sh','convert_all_downloaded.sh','recover_next_remaining.sh',
       'AuditResourceEcc.java','audit_resource_ecc.py','audit_resource_ecc.sh','resource_guidance.py','ECC-AUDIT.md',
       'repair_legacy_ecc_ranges.py','render_resource_snapshot.py','plan_active_resources.py','prepare_resource_candidates.sh',
       'recheck_failed_ecc.py','recheck_failed_ecc.sh','RepairResourceEcc.java','check_local_grch37_candidates.py',
       'review_selected_repairs.sh','SampleResourceEcc.java',
       'build_sites_only_resources.py','SitesOnlyResourceEcc.java','smoke_sites_only_resources.py',
       'package_sites_only_resources.py', 'plan_assembly_completion.py','LiftIntervalEcc.java',
       'lift_interval_resource.py','prepare_assembly_liftover.py','complete_assembly_resources.sh','GRCH37-GRCH38.md','EccSortIntervals.java','assembly_completion.env','assembly_runtime.py',
       'bridge_assembly_downloads.py','recover_assembly_downloads.sh','OFFLINE-ASSEMBLY-DOWNLOAD.md','recover_gnomad_grch37.py',
       'rebuild_legacy_coordinate_sources.py','legacy-source-coordinates.json','LEGACY-SOURCE-COORDINATES.md',
       'reenable_dbnsfp.sh','reenable_dbnsfp.py','DbnsfpEccInspect.java']
java=['SortedIntervalEccBuilder.java','AddEccRangeOptions.java','VerifyResourceEcc.java','ConservationEccBuilder.java']
with tempfile.TemporaryDirectory() as temp:
    stage=Path(temp)
    for name in names:shutil.copy2(here/name,stage/name)
    parser=Path(os.environ.get('SDFA_HOME',repo/'.local/SDFA5.0'))/'src/edu/sysu/pmglab/sdfa/command/AnnotateEccProgram.java'
    if not parser.is_file():raise SystemExit('Missing tested annotation parser source: '+str(parser))
    shutil.copy2(parser,stage/parser.name)
    if (here/'recovery-assets/assets.json').exists():shutil.copytree(here/'recovery-assets',stage/'recovery-assets')
    for name in java:shutil.copy2(repo/'tools/annotation'/name,stage/name)
    for name in ['EccCoordinateIndex.java', 'RepairConservationBlocks.java']:
        shutil.copy2(repo/'tools/annotation/runtime-src'/name,stage/name)
    context=stage/'dbnsfp-runtime-src';context.mkdir()
    for name in ['AnnotateEccProgram.java','SpecializedEccProgram.java','GeneFeatureEcc.java','EccCoordinateIndex.java','TypedAttributeJson.java','DbnsfpContextProgram.java']:
        shutil.copy2(repo/'tools/annotation/runtime-src'/name,context/name)
    builder=stage/'dbnsfp-builder';builder.mkdir()
    for name in ['build_dbnsfp_ecc.sh','dbnsfp_ecc_schema.py','DbnsfpEccBuilder.java']:
        shutil.copy2(repo/'tools/annotation'/name,builder/name)
    guide=repo/'docs/dbnsfp-reenable-20261107.md'
    if guide.exists():shutil.copy2(guide,stage/'DBNSFP-REENABLE.md')
    if (here/'ECC-RECHECK-20261019.md').exists():shutil.copy2(here/'ECC-RECHECK-20261019.md',stage/'ECC-RECHECK-20261019.md')
    evidence=repo/'docs/resource-link-research-20261017.md'
    if evidence.exists():shutil.copy2(evidence,stage/evidence.name)
    recovery=repo/'docs/resource-managed-recovery-20261017.md'
    if recovery.exists():shutil.copy2(recovery,stage/'RECOVERY-20261017.md')
    recovery=repo/'docs/resource-managed-recovery-20261018.md'
    if recovery.exists():shutil.copy2(recovery,stage/'RECOVERY-20261018.md')
    recovery=repo/'docs/resource-managed-recovery-20261019.md'
    if recovery.exists():shutil.copy2(recovery,stage/'RECOVERY-20261019.md')
    actions=repo/'docs/resource-next-actions-server-20261019.md'
    if actions.exists():shutil.copy2(actions,stage/'NEXT-ACTIONS-20261019.md')
    metadata=repo/'docs/resource-metadata-storage-20261019.md'
    if metadata.exists():shutil.copy2(metadata,stage/'METADATA-STORAGE-20261019.md')
    readiness=repo/'docs/resource-readiness-20261019.md'
    if readiness.exists():shutil.copy2(readiness,stage/'READINESS-20261019.md')
    implementation=repo/'docs/resource-attribute-fix-20261020.md'
    if implementation.exists():shutil.copy2(implementation,stage/'ATTRIBUTE-FIX-20261020.md')
    linkroot=repo/'data/resource-management/link-checks-20261017-final'
    for name in ['link-checks.json','link-checks.tsv','gencc-final-recheck.json','validation-summary.json']:
        if (linkroot/name).exists():shutil.copy2(linkroot/name,stage/name)
    sys.path.insert(0,str(here))
    from collection_pipeline import entries
    from resource_inventory import catalog_rows
    collection=entries(here/'collection-manifest.json')
    with (stage/'collection-coverage.tsv').open('w') as stream:
        writer=csv.writer(stream,delimiter='\t',lineterminator='\n')
        writer.writerow(['resource_id','assembly','implementation','adapters','note'])
        for row in catalog_rows(here/'resource-plan.tsv'):
            matches=[r for r in collection if r['id']==row['resourceId'] and r['assembly']==row['assembly']]
            status='NOT_IMPLEMENTED_OR_ACCESS_SELECTION_REQUIRED' if not matches else 'MANUAL_EXPORT_REQUIRED' if all(r.get('blockedReason') for r in matches) else 'DOWNLOAD_ONLY_COORDINATE_CONFIRMATION_REQUIRED' if any(r['coordinates'].startswith('pending') for r in matches) else 'ADAPTER_AVAILABLE'
            writer.writerow([row['resourceId'],row['assembly'],status,','.join(sorted({r['adapter'] for r in matches})),row['notes']])
    checks={str(p.relative_to(stage)):hashlib.sha256(p.read_bytes()).hexdigest() for p in stage.rglob('*') if p.is_file()}
    (stage/'bundle-manifest.json').write_text(json.dumps(dict(schema='sdfa-private-resource-tools/v1',files=checks),indent=2))
    partial=output.with_name(output.name+'.partial')
    with tarfile.open(partial,'w:gz') as archive:
        for p in sorted(stage.iterdir()):archive.add(p,arcname=p.name)
    partial.replace(output)
PY
printf '[PACKAGED] %s\n' "$OUTPUT"
