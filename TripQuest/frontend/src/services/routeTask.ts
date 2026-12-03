// Cancelling a view's task must release the UI even if a shared SDK is still loading.
export function abortable<T>(work:Promise<T>,signal?:AbortSignal):Promise<T>{
 if(!signal)return work;
 return new Promise((resolve,reject)=>{
  const abort=()=>{signal.removeEventListener('abort',abort);reject(new DOMException('任务已取消','AbortError'));};
  work.then(value=>{signal.removeEventListener('abort',abort);if(!signal.aborted)resolve(value);},error=>{signal.removeEventListener('abort',abort);if(!signal.aborted)reject(error);});
  if(signal.aborted)abort();else signal.addEventListener('abort',abort,{once:true});
 });
}
export function checkTask(signal?:AbortSignal){if(signal?.aborted)throw new DOMException('任务已取消','AbortError');}
export function isCancelled(error:unknown){return error instanceof Error&&error.name==='AbortError';}
