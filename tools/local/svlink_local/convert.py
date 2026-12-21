"""Declarative resource conversion; no user code or expressions."""
import hashlib
import json
import math
import re
from .common import canonical, checked_name, digest_value, text_lines

MODELS = {'interval', 'sv_event', 'gene_feature'}
TYPES = {'string', 'integer', 'decimal', 'boolean'}
SV_TYPES = {'DEL', 'DUP', 'INV', 'CNV', 'INS'}


def validate_schema(schema):
    checked_name(schema['id'])
    if schema['model'] not in MODELS or schema['format'] not in {'bed','tsv','vcf','gtf','ecc'}:
        raise ValueError('Supported models: interval, sv_event, gene_feature; no SNV/dbNSFP')
    if schema['coordinateSystem'] not in {'0-based-half-open', '1-based-inclusive'}:
        raise ValueError('Explicit coordinate system required')
    if not schema.get('assembly') or not schema.get('contigs'):
        raise ValueError('assembly and reference contig lengths are required')
    for contig, length in schema['contigs'].items():
        if not isinstance(contig,str) or not isinstance(length,int) or isinstance(length,bool) or not 1 <= length <= 2147483647:
            raise ValueError('Invalid reference contig dictionary')
    for alias, target in schema.get('aliases',{}).items():
        if target not in schema['contigs'] or alias in schema['contigs'] and alias != target:
            raise ValueError('Ambiguous contig alias')
    if schema['format'] in {'vcf','gtf','ecc'} and schema['coordinateSystem']!='1-based-inclusive':
        raise ValueError('VCF/GTF/ECC require 1-based-inclusive declaration')
    if schema['format']=='bed' and schema['coordinateSystem']!='0-based-half-open':
        raise ValueError('BED requires 0-based-half-open declaration')
    if schema.get('license',{}).get('redistribution') not in {'allowed','local-only','recipe-only'}:
        raise ValueError('Explicit redistribution policy required')
    for item in schema.get('fields',{}).values():
        if item not in TYPES: raise ValueError('Unsupported column type')
    if schema.get('unknownContigPolicy','strict') not in {'strict','exclude'}:
        raise ValueError('Unknown contig policy must be strict or exclude')
    if schema['model']=='gene_feature' and schema['format'] not in {'gtf','ecc'}:
        raise ValueError('Gene models require GTF or ECC feature data')
    if schema['format']=='vcf' and schema['model']!='sv_event':
        raise ValueError('VCF imports must declare sv_event')
    return schema


def contig_name(chrom, schema):
    canonical = schema.get('aliases',{}).get(chrom,chrom)
    if canonical not in schema['contigs']:
        if schema.get('unknownContigPolicy') == 'exclude': return None
        raise ValueError('Unknown reference contig: '+chrom)
    return canonical


def info_map(raw):
    return dict(item.split('=',1) if '=' in item else (item,True) for item in raw.split(';') if item and item!='.')


def attributes(raw):
    if raw.lstrip().startswith('{'):
        value=json.loads(raw)
        if not isinstance(value,dict):raise ValueError('Expected resource attribute object')
        from svlink_report_export.reference_attributes import source_attributes
        return source_attributes(value)
    return dict(re.findall(r'([\w.-]+)\s+"([^"\r\n]*)"\s*;',raw))


def typed(value, kind):
    if value in {'','.','NA','null'}: return None
    if kind=='string': return value
    if kind=='integer': return int(value)
    if kind=='decimal':
        number=float(value)
        if not math.isfinite(number): raise ValueError('Non-finite numeric attribute')
        return number
    if value not in {'true','false','1','0'}: raise ValueError('Invalid boolean attribute')
    return value in {'true','1'}


def records(source, schema):
    """Yield canonical source records, preserving occurrence and complete gene features."""
    validate_schema(schema)
    fmt=schema['format']; header=None; ordinal=0
    with text_lines(source, int(schema.get('maxDecodedBytes',2*1024**3))) as lines:
        for physical,line in enumerate(lines,1):
            if not line or line.startswith('#') or line.startswith(('track ','browser ')): continue
            fields=line.split('\t')
            ordinal+=1; gene=None; transcript=None; feature=None; strand='.'; extra={}; svtype=None
            if fmt=='ecc':
                item=json.loads(line)
                chrom=item['contig'];start=int(item['start']);end=int(item['end']);sid=str(item.get('source_record_id') or item.get('record_id') or ordinal)
                raw=str(item.get('attributes',''));extra=attributes(raw)
                extra.update({k:v for k,v in item.items() if k not in {'contig','start','end','attributes'}})
                svtype=extra.get('SVTYPE') or info_map(raw).get('SVTYPE') or item.get('svtype')
                feature=item.get('feature_type') or extra.get('feature');gene=extra.get('gene_id')
                if not gene and feature=='gene': gene=sid
                transcript=extra.get('transcript_id');strand=extra.get('strand','.')
            elif fmt=='vcf':
                if len(fields)!=8: raise ValueError('Only eight-column sites-only SV VCF resources are supported')
                chrom,pos,sid,ref,alt,qual,filt,raw=fields
                if ',' in alt or '[' in alt or ']' in alt:
                    raise ValueError('Multi-ALT and BND resources require a validated event profile; not supported in v1')
                extra=info_map(raw);svtype=str(extra.get('SVTYPE',alt.strip('<>'))).upper()
                if svtype not in SV_TYPES: raise ValueError('Unsupported SV event: '+svtype)
                start=int(pos)
                if svtype=='INS': end=start
                elif 'END' in extra: end=int(extra['END'])
                elif 'SVLEN' in extra: end=start+abs(int(extra['SVLEN']))-1
                else: raise ValueError('Interval SV requires END or SVLEN')
                extra.update(REF=ref,ALT=alt,FILTER=filt)
            elif fmt=='gtf':
                if len(fields)!=9: raise ValueError('GTF requires nine columns')
                chrom,src,feature,start,end,score,strand,phase,raw=fields
                start=int(start);end=int(end);extra=attributes(raw)
                gene=extra.get('gene_id');transcript=extra.get('transcript_id')
                if not gene: raise ValueError('GTF feature missing gene_id')
                if feature!='gene' and not transcript: raise ValueError('GTF child feature missing transcript_id')
                sid=transcript or gene;extra.update(feature=feature,strand=strand,source=src,phase=phase)
            else:
                if fmt=='tsv' and header is None:
                    header=fields
                    if len(set(header))!=len(header): raise ValueError('Duplicate TSV column name')
                    ordinal-=1;continue
                if fmt=='tsv' and len(fields)!=len(header): raise ValueError('TSV column count mismatch')
                cols=schema.get('columns',{'chrom':0,'start':1,'end':2,'id':3})
                def get(key,default=None):
                    column=cols.get(key)
                    if column is None: return default
                    idx=header.index(column) if isinstance(column,str) and header else int(column)
                    if idx<0 or idx>=len(fields): raise ValueError('Column out of range: '+key)
                    return fields[idx]
                chrom=get('chrom');start=int(get('start'));end=int(get('end'));sid=get('id') or str(ordinal)
                svtype=get('svType');raw=line
                if fmt=='tsv': extra={k:typed(v,schema.get('fields',{}).get(k,'string')) for k,v in zip(header,fields)}
                if schema['coordinateSystem']=='0-based-half-open': start+=1
            if schema['model']=='sv_event':
                svtype=str(svtype or schema.get('defaultSvType','')).upper()
                if svtype not in SV_TYPES: raise ValueError('SV resource requires valid SVTYPE; BND/TRA excluded')
                if svtype=='INS': end=start
            chrom=contig_name(chrom,schema)
            if chrom is None:
                ordinal-=1;continue
            if start<1 or end<start or end>schema['contigs'][chrom]:
                raise ValueError(f'Invalid interval at source line {physical}')
            if schema['model']=='gene_feature':
                if feature not in {'gene','transcript','exon','CDS','UTR','five_prime_utr','three_prime_utr','start_codon','stop_codon'} or not gene or strand not in {'+','-'}:
                    raise ValueError('Gene feature requires valid feature, gene ID and strand')
                if feature!='gene' and not transcript:raise ValueError('Gene child requires transcript ID')
            payload=dict(recordId=sid,sourceLine=physical,occurrence=ordinal,referenceCoordinates=dict(chrom=chrom,start=start,end=end,coordinateSystem='1-based-inclusive'),referenceType=svtype,
                         feature=feature,geneId=gene,transcriptId=transcript,geneSymbol=extra.get('gene_name'),strand=strand,
                         parsedAttributes=extra,rawAttributes=raw,
                         fields=[dict(field=k,value=v) for k,v in extra.items()])
            if fmt=='ecc' and item.get('sourceEccRow') is not None:
                row=int(item['sourceEccRow'])
                if row<1:raise ValueError('Invalid original ECC occurrence')
                payload['sourceEccRow']=row
                payload['sourceEccSha256']=schema.get('sourceEccSha256') or item.get('sourceEccSha256')
            payload['recordKey']=schema['id']+':'+digest_value(payload)
            yield payload
