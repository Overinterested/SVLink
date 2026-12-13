export type PointResource = { id?: string; resourceId?: string; label?: string; category?: string; annotationKind?: string; recordKind?: string; evidenceFamily?: string; pointTableFields?: string[]; exportAttributes?: string[]; [key: string]: unknown };
export type PointRecord = { recordKey?: string; recordId?: string; referenceCoordinates?: { chrom?: string; start?: number | null; end?: number | null } | null; parsedAttributes?: Record<string, unknown> | null; fields?: Array<{field: string; value: unknown}> | Record<string, unknown> | null };
export function referenceFields(fields: PointRecord['fields']): Array<{field: string; value: unknown}> {
  return Array.isArray(fields) ? fields : Object.entries(fields || {}).map(([field,value])=>({field,value}));
}
export function referenceTableColumns(resource: PointResource, rows: PointRecord[]) {
  const identity = [{key:'recordId',title:'Source record'},{key:'chrom',title:'Contig'},{key:'position',title:'Start'},{key:'end',title:'End'}];
  const reserved = new Set(['ID','CHROM','START','END','recordId','chrom','position','attributes','raw','contig','contig_rank','start','end','source_record_id']);
  const splitOriginal = rows.length > 0 && rows.every(row => row.parsedAttributes?.chromStart != null && row.parsedAttributes?.otherChrom != null && !row.parsedAttributes?.originalRecord);
  if (splitOriginal) reserved.add('originalRecord');
  const fields = new Set([...(resource.exportAttributes || []), ...rows.flatMap(row => [...Object.keys(row.parsedAttributes || {}), ...referenceFields(row.fields).map(field => field.field)])]);
  return [...identity,...Array.from(fields).filter(key => !reserved.has(key)).map(key=>({key,title:key}))];
}
export function isPointResource(resource: PointResource) {
  const kind=String(resource.annotationKind || resource.recordKind || resource.evidenceFamily || '').toLowerCase();
  return kind ? ['point','snp','snv'].includes(kind) : ['gwas','snp','snv','point'].includes(String(resource.category || '').toLowerCase()) || /gwas|dbnsfp|dbsnp/i.test(resource.id || resource.resourceId || resource.label || '');
}
export function pointColumns(resource: PointResource): {key: string; title: string}[] {
  const fields = /gwas/i.test((resource.id || '')+(resource.category || '')) ? [
    ['SNPS','SNP / rsID'],['chrom','Contig'],['position','Position'],['DISEASE/TRAIT','Trait'],['P-VALUE','P value'],['OR or BETA','OR / BETA'],['MAPPED_GENE','Mapped gene'],['STUDY ACCESSION','Study'],['recordId','Source record'],
  ] : [['recordId','Source record'],['chrom','Contig'],['position','Position'],...(resource.pointTableFields || (resource.exportAttributes || []).filter(k=>!k.includes('@')&&!['CHROM','START','END','ID','SVTYPE'].includes(k)).slice(0,6)).map(k=>[k,k])];
  return fields.map(([key,title])=>({key,title}));
}
export function pointLabel(record: PointRecord) { return String(record.parsedAttributes?.SNPS || record.parsedAttributes?.rsid || record.recordId || 'SNP'); }
export function pointValue(record: PointRecord, key: string): unknown {
  return key === 'recordId' ? record.recordId : key === 'chrom' ? record.referenceCoordinates?.chrom : key === 'position' ? record.referenceCoordinates?.start : key === 'end' ? record.referenceCoordinates?.end : record.parsedAttributes?.[key] ?? referenceFields(record.fields).find(field => field.field === key)?.value;
}
export function referenceAttributes(record: PointRecord): Array<[string, unknown]> {
  return referenceTableColumns({}, [record]).slice(4)
    .map<[string, unknown]>(({key}) => [key, pointValue(record, key)])
    .filter(([, value]) => value != null);
}
