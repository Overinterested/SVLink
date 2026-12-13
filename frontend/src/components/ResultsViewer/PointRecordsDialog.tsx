import { useEffect, useState } from 'react';
import { Alert, Button, Modal, Table, Typography, message } from 'antd';
import { taskService } from '../../services/taskService';
import type { AnnotationHit, ResultVariant } from '../../types';
import { isPointResource, pointLabel, pointValue, referenceTableColumns } from '../../utils/pointAnnotations';
import type { PointResource } from '../../utils/pointAnnotations';

export default function PointRecordsDialog({taskId, variant, resource, open, onClose, onOpenRecord}: {
  taskId: string; variant: ResultVariant; resource: PointResource; open: boolean; onClose: ()=>void;
  onOpenRecord: (record: AnnotationHit)=>void;
}) {
  const [page,setPage]=useState(1),[size,setSize]=useState(25),[reload,setReload]=useState(0);
  const [rows,setRows]=useState<AnnotationHit[]>([]),[total,setTotal]=useState(0),[loading,setLoading]=useState(false),[error,setError]=useState('');
  const id=resource.id || resource.resourceId || resource.label || '';
  const point = isPointResource(resource);
  const columns=referenceTableColumns(resource, rows);
  useEffect(()=>{
    const controller=new AbortController();setLoading(true);setError('');setRows([]);
    taskService.getReferenceRecords(taskId,variant.variantKey!,id,page,size,controller.signal).then(result=>{
      if(controller.signal.aborted)return;setRows(result.items);setTotal(result.total);
    }).catch(reason=>{if(!controller.signal.aborted)setError(reason instanceof Error?reason.message:'Associations unavailable');})
      .finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    return ()=>controller.abort();
  },[taskId,variant.variantKey,id,page,size,reload]);
  return <Modal title={`${resource.label || id} · ${point ? 'SNP associations' : 'Matched records'}`} open={open} onCancel={onClose} footer={null} width="min(1600px, 96vw)" style={{top:24}}>
    <div style={{display:'grid',gap:12,width:'100%',minWidth:0}}>
      <Typography.Text strong>{variant.id} · {variant.chrom}:{variant.start.toLocaleString()}–{variant.end.toLocaleString()}</Typography.Text>
      <Typography.Text type="secondary">Only {resource.label || id} matches for this SV are shown. Export All downloads every matched source record with all its attributes.</Typography.Text>
      <Typography.Text type="secondary">Scroll horizontally to view all columns.</Typography.Text>
      {error && <Alert type="error" showIcon message={error} action={<Button onClick={()=>setReload(n=>n+1)}>Retry</Button>} />}
      <Button disabled={loading || !total || !variant.variantKey} onClick={() => taskService.downloadResourceRecords(taskId,variant.variantKey!,id,error=>message.error(error.message)).catch(error=>message.error(error instanceof Error?error.message:'Export failed'))}>Export All · TSV.gz</Button>
      <div style={{minWidth:0,maxWidth:'100%',overflowX:'auto'}}><Table size="small" rowKey="recordKey" dataSource={rows} loading={loading} tableLayout="fixed" scroll={{x:columns.length*180,y:'58vh'}}
        pagination={{current:page,pageSize:size,total,showSizeChanger:true,pageSizeOptions:['25','50','100'],onChange:(p,s)=>{setPage(s!==size?1:p);setSize(s);},showTotal:n=>`${n.toLocaleString()} ${point ? 'source associations' : 'source records'}`}}
        columns={columns.map((column,index)=>({...column,fixed:index===0?'left' as const:undefined,width:180, render:(_: unknown,row: AnnotationHit)=>index===0?<Button type="link" style={{height:'auto',whiteSpace:'normal',textAlign:'left',overflowWrap:'anywhere'}} onClick={()=>onOpenRecord(row)}>{point?pointLabel(row):row.recordId}</Button>:<span title={String(pointValue(row,column.key) ?? 'Not reported')} style={{display:'-webkit-box',WebkitBoxOrient:'vertical',WebkitLineClamp:3,overflow:'hidden',overflowWrap:'anywhere'}}>{String(pointValue(row,column.key) ?? 'Not reported')}</span>}))} /></div>
    </div>
  </Modal>;
}
