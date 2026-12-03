export interface ArchiveChange {all:boolean;trip_id?:string;conversation_ids:string[];document_ids?:string[]}
export const archiveChangeKey='tripquest-data-change';
// Scope cleanup to this app, including recovery keys from earlier demo versions.
export function clearRecoveryStorage(storage:Storage,change:ArchiveChange){
 const ids=new Set([...(change.conversation_ids||[]),...(change.document_ids||[]),change.trip_id].filter(Boolean));
 const keys=Array.from({length:storage.length},(_,i)=>storage.key(i)).filter((key):key is string=>!!key&&key.startsWith('tripquest-'));
 for(const key of keys)if(change.all||ids.has(storage.getItem(key)||''))storage.removeItem(key);
}
export function clearBrowserRecovery(change:ArchiveChange){
 try{clearRecoveryStorage(localStorage,change);}catch{/* The new session also works without persistent storage. */}
 try{clearRecoveryStorage(sessionStorage,change);}catch{/* No session recovery is available. */}
 try{localStorage.setItem(archiveChangeKey,JSON.stringify({...change,nonce:Date.now()+Math.random()}));}catch{/* Current-tab cleanup is already complete. */}
}
