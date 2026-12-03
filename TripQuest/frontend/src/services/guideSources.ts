import {api,type Trip} from '../store';

// A source is an imported resource, separate from chat instructions.
// A future link adapter can return the same document_id contract as a file.
export type GuideSource = {kind:'file';file:File;requestedDays?:number}|{kind:'link';url:string};
const importedDocuments=new WeakMap<File,string>();

export async function importGuide(source:GuideSource,onStage?:(stage:'reading'|'organizing')=>void):Promise<Trip>{
 if(source.kind==='link')throw new Error('外部链接导入尚未开放，请先上传攻略文件。');
 onStage?.('reading');
 let documentId=importedDocuments.get(source.file);
 if(!documentId){const body=new FormData();body.append('file',source.file);const document=await api<{document_id:string}>('/documents','POST',body);documentId=document.document_id;importedDocuments.set(source.file,documentId);}
 onStage?.('organizing');
 return api<Trip>('/trips','POST',{document_id:documentId,requested_days:source.requestedDays||null});
}
