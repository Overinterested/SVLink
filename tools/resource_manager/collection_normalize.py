"""Strict streaming adapters. Preserve original source attributes; never invent AF."""
import csv
import gzip
import json
import re
from pathlib import Path


def text(path):
    return gzip.open(path,'rt',encoding='utf-8-sig',newline='') if str(path).endswith(('.gz','.bgz')) else open(path,encoding='utf-8-sig',newline='')


def compact(value):
    return json.dumps(value,ensure_ascii=True,separators=(',',':'),allow_nan=False)


def info(raw):
    return dict(item.split('=',1) if '=' in item else (item,True) for item in raw.split(';') if item and item!='.')


def vcf_reference_span(pos, ref, symbolic, kind, length, reported_end):
    """VCF record span includes the padding anchor, not just the altered bases."""
    if reported_end not in ('', '.') and not reported_end.isdigit():
        raise ValueError('Invalid explicit VCF END')
    if kind in ('INS', 'BND', 'TRA'):
        return pos, 'reference-anchor'
    if reported_end not in ('', '.'):
        return int(reported_end), 'INFO/END'
    if not symbolic:
        return pos+len(ref)-1, 'POS+len(REF)-1'
    if kind in ('DEL', 'DUP', 'INV', 'CNV') and length:
        return pos+length, 'POS+abs(SVLEN)'
    raise ValueError('No supported reference span for structural allele')


def normalize(row, source, stage, dictionary, report=None, chrom_info=None):
    stage=Path(stage)
    adapter=row['adapter']
    sizes={};aliases={}
    if adapter!='lookup_tsv':
        if dictionary is None:raise ValueError('Genomic conversion requires an explicit reference contig dictionary')
        for line in Path(dictionary).read_text().splitlines():
            chrom,length=line.split('\t');sizes[chrom]=int(length)
            aliases[chrom]=chrom
            if chrom.startswith('chr'):aliases[chrom[3:]]=chrom
        aliases['MT']='chrM' if 'chrM' in sizes else 'MT'
        if chrom_info:
            with text(chrom_info) as stream:
                for line in stream:
                    fields=line.rstrip('\r\n').split('\t')
                    if len(fields)<2:raise ValueError('Bad official chromInfo row')
                    chrom,length=fields[0],int(fields[1])
                    if chrom in sizes and sizes[chrom]!=length:raise ValueError('chromInfo/chrom.sizes length mismatch: '+chrom)
                    sizes[chrom]=length;aliases[chrom]=chrom
        report=Path(report) if report else Path(dictionary).parent/'assembly-report.txt'
        if report.exists():
            for line in report.read_text().splitlines():
                if line.startswith('#') or not line:continue
                fields=line.split('\t')
                if len(fields)<10:raise ValueError('Bad assembly report')
                canonical=fields[9] if fields[9]!='na' else fields[6] if fields[6]!='na' else fields[4]
                length=int(fields[8])
                if canonical in sizes and sizes[canonical]!=length:
                    if fields[1]=='assembled-molecule' and fields[2] in ('MT','M'):
                        canonical=fields[6] if fields[6]!='na' else fields[4]
                    else:raise ValueError('Reference dictionary and assembly report disagree')
                sizes[canonical]=length
                for alias in (fields[0],fields[4],fields[6],fields[9]):
                    if alias!='na' and not (alias in sizes and sizes[alias]!=length):aliases[alias]=canonical
        primary=['chr'+str(i) for i in range(1,23)]+['chrX','chrY','chrM']
        order=[c for c in primary if c in sizes]+sorted(set(sizes)-set(primary))
        ranks={c:i+1 for i,c in enumerate(order)}
        (stage/'reference-dictionary.json').write_text(compact(dict(assembly=row['assembly'],contigs=[dict(contig=c,length=sizes[c],rank=ranks[c]) for c in order])))
    case_aliases={}
    for alias,canonical in aliases.items():
        folded=alias.casefold()
        if folded in case_aliases and case_aliases[folded]!=canonical:case_aliases[folded]=None
        else:case_aliases[folded]=canonical
    metrics=dict(inputRecords=0,records=0,droppedRecords=0,maxAttributesPerRecord=0,sourceHeader=[],excludedReasons={},contigAliasRecords=0,contigAliases={})
    span_policy=row.get('vcfSpanPolicy')
    if span_policy not in (None,'vcf-record-anchor-inclusive/v1'):
        raise ValueError('Unknown VCF span policy')
    if span_policy or adapter=='ccre':
        metrics.update(legacyCoordinateChanges=0,referenceSpanRules={},genotypeColumnsIncluded=False,
            coordinatePolicy=span_policy or 'BED0-half-open-to-inclusive/v1')
    seen_attributes=set()
    def drop(reason):
        metrics['droppedRecords']+=1
        metrics['excludedReasons'][reason]=metrics['excludedReasons'].get(reason,0)+1
    with text(source) as stream,(stage/'normalized.tsv').open('w',encoding='utf-8') as out,(stage/'excluded.jsonl').open('w') as excluded:
        header=None
        def emit(chrom,start,end,identifier,attrs,line_no):
            if start<1 or end<start:raise ValueError('Invalid coordinate at source line '+str(line_no))
            exclusion=row.get('coordinateExclusions',{}).get(str(identifier))
            if exclusion:
                if (chrom,start,end)!=(exclusion['contig'],exclusion['start'],exclusion['end']):
                    raise ValueError('Configured coordinate exclusion differs from source record '+str(identifier))
                excluded.write(compact(dict(sourceRow=line_no,sourceContig=chrom,start=start,end=end,
                    recordId=identifier,attributes=attrs,reason=exclusion['reason']))+'\n')
                drop('explicit-source-coordinate-exclusion');return
            canonical=aliases.get(chrom)
            if canonical is None:canonical=case_aliases.get(chrom.casefold())
            if canonical not in sizes and chrom in row.get('excludedContigs',{}):
                excluded.write(compact(dict(sourceRow=line_no,sourceContig=chrom,start=start,end=end,attributes=attrs,reason=row['excludedContigs'][chrom]))+'\n')
                drop('explicit-excluded-contig');return
            if canonical not in sizes:raise ValueError('Unmapped source contig '+chrom+' at line '+str(line_no))
            if end>sizes[canonical]:raise ValueError('Coordinate outside reference dictionary at line '+str(line_no))
            if chrom!=canonical:
                metrics['contigAliasRecords']+=1
                metrics['contigAliases'][chrom]=canonical
            attrs=dict(attrs,sourceContig=chrom,sourceRow=line_no,sourceAssembly=row['assembly'],sourceCoordinateSystem=row['coordinates'])
            record_id=str(identifier or 'source-row-'+str(line_no)).replace('\t',' ').replace('\r',' ').replace('\n',' ')
            out.write('{}\t{}\t{}\t{}\t{}\t{}\n'.format(ranks[canonical],canonical,start,end,record_id,compact(attrs)))
            metrics['records']+=1
            metrics['maxAttributesPerRecord']=max(metrics['maxAttributesPerRecord'],len(attrs))
            seen_attributes.update(attrs)
        def input_rows():
            if adapter in ('lookup_tsv','enhancerdb'):
                reader=csv.reader(stream,delimiter='\t',strict=True)
                for fields in reader:
                    yield reader.line_num,'\t'.join(fields),fields
            else:
                for line_no,line in enumerate(stream,1):
                    yield line_no,line.rstrip('\r\n'),line.rstrip('\r\n').split('\t')
        for line_no,line,fields in input_rows():
            if not line.strip():continue
            if line.startswith(('##','track','browser')):
                if len(metrics['sourceHeader'])<40:metrics['sourceHeader'].append(line[:4000])
                if adapter=='clingen' and ('GRCh37' in line or 'GRCh38' in line) and row['assembly'] not in line:
                    raise ValueError('ClinGen source assembly mismatch')
                continue
            if adapter=='clingen' and line.startswith('#'):
                if row['assembly'] not in line and ('GRCh37' in line or 'GRCh38' in line):raise ValueError('ClinGen assembly mismatch')
                if 'Genomic Location' in fields:header=[x.lstrip('#') for x in fields]
                if len(metrics['sourceHeader'])<40:metrics['sourceHeader'].append(line)
                continue
            if adapter in ('lookup_tsv','bed_header','dgv','enhancerdb','pgg_tsv') and header is None:
                header=[f.lstrip('#') for f in fields]
                if adapter=='bed_header' and not any(x.lower() in ('start','chromstart') for x in header):
                    if line.startswith('#'):continue
                    raise ValueError('Expected a source header with named coordinates')
                if len(header)!=len(set(header)):raise ValueError('Duplicate column in source header')
                metrics['sourceHeader'].append(line)
                continue
            if line.startswith('#'):
                if len(metrics['sourceHeader'])<40:metrics['sourceHeader'].append(line[:4000])
                continue
            metrics['inputRecords']+=1
            try:
                if adapter=='lookup_tsv':
                    if len(fields)!=len(header):raise ValueError('TSV header/row width mismatch')
                    attrs=dict(zip(header,fields));keys=[attrs[k] for k in row['keyColumns']]
                    if any(not k or k=='.' for k in keys):raise ValueError('Missing lookup identity')
                    key=compact(keys)
                    out.write('{}\t{}\t{}\n'.format(key,line_no,compact(attrs)))
                    metrics['records']+=1;metrics['maxAttributesPerRecord']=max(metrics['maxAttributesPerRecord'],len(attrs));seen_attributes.update(attrs)
                elif adapter=='vcf_sv':
                    if len(fields)<8:raise ValueError('VCF requires at least eight columns')
                    chrom,pos,rid,ref,alts,qual,filt,raw=fields[:8];pos=int(pos);attrs=info(raw)
                    emitted=0
                    for ai,alt in enumerate(alts.split(','),1):
                        if alt in ('.','*','<NON_REF>','<*>'):continue
                        def av(name):
                            values=str(attrs.get(name,'')).split(',')
                            if span_policy and len(values) not in (1,len(alts.split(','))):
                                raise ValueError('Ambiguous allele cardinality for '+name)
                            return values[ai-1] if len(values)>1 else values[0]
                        symbolic=alt.startswith('<') or '[' in alt or ']' in alt
                        try:length=abs(int(av('SVLEN')))
                        except ValueError:length=None if symbolic else abs(len(ref)-len(alt))
                        if not symbolic and (length is None or length<50):continue
                        kind=av('SVTYPE') or (alt.strip('<>').split(':')[0] if symbolic else 'DEL' if len(ref)>len(alt) else 'INS')
                        if '[' in alt or ']' in alt:kind='BND'
                        kind=kind.upper().split(':')[0]
                        end=pos if kind in ('INS','BND','TRA') else int(av('END')) if av('END').isdigit() else pos+len(ref)-1 if not symbolic else pos+length-1 if length else None
                        if end is None:raise ValueError('No reference span for structural allele')
                        values=dict(attrs,SVTYPE=kind,REF=ref,ALT=alt,QUAL=qual,FILTER=filt,altIndex=ai,
                            sourceRecordId=rid,originalRecord='\t'.join(fields[:8]),queryRule='reference-anchor' if kind in ('INS','BND','TRA') else 'reference-interval')
                        if span_policy:
                            end,rule=vcf_reference_span(pos,ref,symbolic,kind,length,av('END'))
                            try:old_end=int(attrs['END']) if attrs.get('END') else pos+max(1,abs(int(str(attrs.get('SVLEN','')).split(',')[0])))-1
                            except ValueError:old_end=pos
                            metrics['legacyCoordinateChanges']+=int(old_end!=end)
                            metrics['referenceSpanRules'][rule]=metrics['referenceSpanRules'].get(rule,0)+1
                            values.update(referenceSpanRule=rule,referenceSpanPolicy=span_policy,sourcePos=pos)
                        emit(chrom,pos,end,(rid if rid!='.' else 'line-'+str(line_no))+':ALT'+str(ai),values,line_no);emitted+=1
                    if not emitted:drop('no-retained-structural-allele')
                elif adapter=='ccre':
                    if len(fields)!=10:raise ValueError('ENCFF420VPZ BED9+1 requires exactly ten columns')
                    chrom,start,end,name,score,strand,thick_start,thick_end,rgb,ccre_class=fields
                    start,end,thick_start,thick_end=map(int,(start,end,thick_start,thick_end))
                    if not 0<=start<end or not start<=thick_start<=thick_end<=end:
                        raise ValueError('Invalid source BED coordinates')
                    if strand not in ('+','-','.') or not 0<=int(score)<=1000:
                        raise ValueError('Invalid BED score/strand')
                    attrs=dict(sourceBedChrom=chrom,sourceBedStart=start,sourceBedEnd=end,name=name,score=score,
                        strand=strand,sourceThickStart=thick_start,sourceThickEnd=thick_end,itemRgb=rgb,
                        ccreClass=ccre_class,originalRecord=line)
                    emit(chrom,start+1,end,name,attrs,line_no)
                elif adapter=='clingen':
                    if not header or len(fields)!=len(header):raise ValueError('ClinGen header/row width mismatch')
                    attrs=dict(zip(header,fields));location=attrs['Genomic Location']
                    match=re.fullmatch(r'([^:]+):(\d+)-(\d+)',location)
                    if not match:
                        excluded.write(compact(dict(sourceRow=line_no,reason='no-genomic-location',original=line))+'\n');drop('no-genomic-location');continue
                    chrom,start,end=match.groups();identifier=attrs.get('ISCA ID') or attrs.get('Gene ID') or attrs.get('Gene Symbol')
                    emit(chrom,int(start),int(end),identifier,attrs,line_no)
                elif adapter=='gtf':
                    if len(fields)!=9:raise ValueError('GTF requires nine fields')
                    pairs=re.findall(r'([^\s;]+)\s+"([^"\n]*)"\s*;',fields[8]);attrs={}
                    for key,value in pairs:
                        if key in attrs:
                            attrs[key]=attrs[key]+[value] if isinstance(attrs[key],list) else [attrs[key],value]
                        else:attrs[key]=value
                    attrs.update(feature=fields[2],strand=fields[6],frame=fields[7],source=fields[1],score=fields[5],originalRecord=line)
                    identifier=attrs.get('exon_id') or attrs.get('transcript_id') or attrs.get('gene_id') or str(line_no)
                    emit(fields[0],int(fields[3]),int(fields[4]),identifier,attrs,line_no)
                elif adapter in ('bed_header','dgv','enhancerdb','pgg_tsv'):
                    if len(fields)!=len(header):raise ValueError('Tabular header/row width mismatch')
                    attrs=dict(zip(header,fields));lower={k.lower():v for k,v in attrs.items()}
                    chrom=lower.get('chrom') or lower.get('chr') or lower.get('chromosome') or lower.get('contig')
                    start=int(lower.get('start',lower.get('chromstart')));end=int(lower.get('end',lower.get('chromend')))
                    identifier=lower.get('sv_id') or lower.get('svid') or lower.get('name') or lower.get('variantaccession') or lower.get('eid') or str(line_no)
                    if row['coordinates']=='0-based-half-open':start+=1
                    if adapter=='pgg_tsv':
                        attrs['reportedSourceEnd']=end
                        attrs['SVTYPE']=lower.get('svtype') or lower.get('sv_type')
                        if str(attrs['SVTYPE']).upper() in ('INS','BND','TRA'):end=start
                    emit(chrom,start,end,identifier,attrs,line_no)
                else:
                    layout={'bed':(0,1,2,3),'ucsc_segdup':(1,2,3,4),'ucsc_rmsk':(5,6,7,10),
                        'ucsc_simple':(1,2,3,-1),'ucsc_gap':(1,2,3,-1),'bedgraph':(0,1,2,-1)}
                    if adapter not in layout:raise ValueError('Adapter not implemented: '+adapter)
                    c,s,e,i=layout[adapter]
                    if len(fields)<=max(c,s,e):raise ValueError('Not enough source columns')
                    start=int(fields[s])+1;end=int(fields[e]);identifier=fields[i] if i>=0 and len(fields)>i else 'source-row-'+str(line_no)
                    attrs=dict(originalRecord=line,sourceColumns=fields)
                    if adapter=='bedgraph':attrs['score']=fields[3]
                    if adapter=='ucsc_rmsk' and len(fields)>12:attrs.update(repeatName=fields[10],repeatClass=fields[11],repeatFamily=fields[12])
                    emit(fields[c],start,end,identifier,attrs,line_no)
            except (ValueError,KeyError,TypeError) as error:
                raise ValueError('source line {} adapter {}: {}'.format(line_no,adapter,error)) from error
    if not metrics['records']:raise ValueError('No output records; refusing empty ECC')
    metrics['sourceAttributes']=sorted(seen_attributes)
    metrics['recordAccounting']='Input counts source data rows; multiallelic VCF may emit >1 record; dropped counts source rows without retained structural allele or mapped location.'
    return metrics
