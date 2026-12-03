<script setup lang="ts">
import {onBeforeUnmount,onMounted,ref} from 'vue';
import {PhCamera,PhImage,PhTrash,PhSparkle} from '@phosphor-icons/vue';
import {api} from '../store';
const props=defineProps<{tripId:string;dayNumber:number}>();
const emit=defineEmits<{photosChanged:[]}>();
interface Photo {id:string;caption:string;day_number:number;created_at:string}
interface Journal {status:'waiting'|'generating'|'ready'|'failed';content:string;error:string;used_photos:boolean;trip_finished:boolean;photos:Photo[]}
const data=ref<Journal|null>(null),loading=ref(true),busy=ref(false),error=ref(''),caption=ref(''),deleteId=ref('');
let timer:number|undefined,disposed=false;
const base=`/trips/${encodeURIComponent(props.tripId)}/journal`;
async function refresh(){
 try{const result=await api<Journal>(base);if(disposed)return;data.value=result;error.value='';
  if(timer)clearTimeout(timer);if(result.status==='generating')timer=window.setTimeout(refresh,2500);
 }catch(e){if(!disposed)error.value=(e as Error).message;}finally{if(!disposed)loading.value=false;}
}
onMounted(refresh);onBeforeUnmount(()=>{disposed=true;if(timer)clearTimeout(timer);});
async function upload(event:Event){
 const input=event.target as HTMLInputElement,file=input.files?.[0];input.value='';if(!file)return;
 if(file.size>4*1024*1024){error.value='每张照片不能超过 4MB。';return;}
 busy.value=true;error.value='';try{const form=new FormData();form.append('file',file);form.append('caption',caption.value);form.append('day_number',String(props.dayNumber));await api(base+'/photos','POST',form);emit('photosChanged');caption.value='';await refresh();}catch(e){error.value=(e as Error).message;}finally{busy.value=false;}
}
async function removePhoto(id:string){busy.value=true;error.value='';try{await api(base+'/photos/'+encodeURIComponent(id),'DELETE');emit('photosChanged');deleteId.value='';await refresh();}catch(e){error.value=(e as Error).message;}finally{busy.value=false;}}
async function generate(){busy.value=true;error.value='';try{await api(base+'/generate','POST');await refresh();}catch(e){error.value=(e as Error).message;}finally{busy.value=false;}}
</script>

<template>
 <div class="journal">
  <p class="journal-intro">把沿途的瞬间放进来，旅程全部结束后，AI 会为你写下这段回忆。</p>
  <p v-if="error" class="journal-error" role="alert">{{error}}</p>
  <button v-if="error&&!data&&!loading" class="journal-generate" @click="refresh">重新加载手账</button>
  <p v-if="loading" class="journal-hint">正在打开手账…</p>
  <template v-if="data">
   <div class="journal-section-title"><h3>旅行照片</h3><span>{{data.photos.length}} / 8</span></div>
   <div v-if="data.photos.length" class="photo-grid">
    <figure v-for="photo in data.photos" :key="photo.id">
     <img :src="`/api/v1${base}/photos/${photo.id}`" :alt="photo.caption||`第 ${photo.day_number} 天的旅行照片`" />
     <figcaption>第 {{photo.day_number}} 天<span v-if="photo.caption"> · {{photo.caption}}</span></figcaption>
     <button v-if="deleteId!==photo.id" class="photo-delete" :aria-label="`删除第 ${photo.day_number} 天照片`" :disabled="busy" @click="deleteId=photo.id"><PhTrash/></button>
     <div v-else class="photo-confirm"><span>删除这张照片？</span><button :disabled="busy" @click="removePhoto(photo.id)">删除</button><button @click="deleteId=''">取消</button></div>
    </figure>
   </div>
   <div v-else class="photo-empty"><PhImage :size="26"/><span>还没有照片，留一张喜欢的风景吧</span></div>
   <label class="caption-label">照片备注（选填）<input v-model="caption" maxlength="200" placeholder="这一刻想记下什么？" /></label>
   <label class="photo-upload" :class="{disabled:busy||data.photos.length>=8}"><PhCamera/>添加第 {{dayNumber}} 天的照片<input type="file" accept="image/jpeg,image/png,image/webp" :disabled="busy||data.photos.length>=8" @change="upload" /></label>
   <p class="journal-hint">支持 JPG、PNG、WebP，每张不超过 4MB，最多 8 张。照片保存在本地；生成日志时会发送给已配置的 AI 服务。</p>
   <div class="journal-section-title log-title"><h3><PhSparkle/>旅行日志</h3></div>
   <p v-if="data.status==='generating'" class="journal-status" role="status">AI 正在整理这段旅程，稍后会自动显示在这里…</p>
   <p v-else-if="data.status==='failed'" class="journal-error" role="alert">{{data.error}}</p>
   <p v-else-if="!data.trip_finished" class="journal-hint">完成所有天的地点后，将自动生成旅行日志。</p>
   <p v-else-if="data.status==='waiting'" class="journal-hint">这段旅程已完成，点击下方按钮生成日志。</p>
   <article v-if="data.content" class="journal-entry">{{data.content}}</article>
   <p v-if="data.content&&data.photos.length" class="journal-hint">{{data.used_photos?'照片已提交给模型作为参考，具体识别效果取决于模型。':'当前模型未使用照片内容，日志根据行程和照片备注生成。'}}</p>
   <button v-if="data.trip_finished" class="journal-generate" :disabled="busy" @click="generate"><PhSparkle/>{{data.status==='generating'?'重新尝试生成':data.status==='ready'?'重新生成日志':'生成旅行日志'}}</button>
  </template>
 </div>
</template>

<style scoped>
.journal-intro,.journal-hint{font-size:12px;color:#9a8d72;line-height:1.8}.journal-error{font-size:12px;color:#a35d43;background:#fff0e2;padding:10px;border-radius:10px;line-height:1.7;margin:10px 0}.journal-section-title{display:flex;align-items:center;justify-content:space-between;margin:22px 0 12px}.journal-section-title h3{display:flex;align-items:center;gap:6px;font-size:15px;color:#5e6e3e}.journal-section-title span{font-size:11px;color:#a79a7d}.photo-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}.photo-grid figure{position:relative;margin:0;min-width:0}.photo-grid img{width:100%;aspect-ratio:1;object-fit:cover;border-radius:11px;background:#e9eadc}.photo-grid figcaption{font-size:10px;color:#9c8d72;line-height:1.4;overflow-wrap:anywhere}.photo-delete{position:absolute;top:5px;right:5px;background:#fffdf3ed;border-radius:50%;width:28px;height:28px;color:#786a51}.photo-confirm{position:absolute;inset:0;background:#393c30df;color:white;border-radius:11px;padding:8px;display:flex;flex-wrap:wrap;align-content:center;justify-content:center;gap:5px;text-align:center;font-size:11px}.photo-confirm button{color:#fff;text-decoration:underline}.photo-empty{display:flex;gap:9px;align-items:center;color:#a9aa82;background:#f5f3e6;padding:19px;border-radius:12px;font-size:12px}.caption-label{margin:12px 0 8px!important}.caption-label input{margin-top:6px}.photo-upload{position:relative;display:flex!important;align-items:center;justify-content:center;gap:7px;border:1px dashed #a9b68a;border-radius:12px;padding:11px;color:#6d8148!important;margin:9px 0!important;cursor:pointer}.photo-upload input{position:absolute;inset:0;width:100%;opacity:0;cursor:pointer}.photo-upload.disabled{opacity:.5}.log-title{border-top:1px solid #e9e0ce;padding-top:18px;margin-top:20px}.journal-status{font-size:12px;color:#728549;background:#eef1de;padding:12px;border-radius:10px}.journal-entry{white-space:pre-wrap;overflow-wrap:anywhere;line-height:2;color:#625840;font-size:14px;padding:15px;border-radius:12px;background:#f7f3e6}.journal-generate{display:flex;align-items:center;justify-content:center;gap:6px;width:100%;margin-top:12px;padding:11px;background:#778d4c;color:white;border-radius:20px;font-size:13px}
</style>
