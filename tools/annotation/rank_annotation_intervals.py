#!/usr/bin/env python3
"""Prefix normalized intervals with a stable natural contig ordering key."""
import sys

for number,line in enumerate(sys.stdin,1):
    fields=line.rstrip('\r\n').split('\t')
    if len(fields)!=5:
        raise ValueError('Expected five normalized columns at line '+str(number))
    contig=fields[0]
    value=contig.lower()
    if value.startswith('chr'): value=value[3:]
    rank=int(value) if value.isdigit() and 1<=int(value)<=22 else {'x':23,'y':24,'m':25,'mt':25}.get(value,1000)
    print(str(rank)+'\t'+'\t'.join(fields))
