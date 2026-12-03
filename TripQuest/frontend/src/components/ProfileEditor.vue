<script setup lang="ts">
import {computed,onBeforeUnmount,ref} from 'vue';
import {PhCamera,PhImage} from '@phosphor-icons/vue';
import {api,profileImageUrl,type UserProfile} from '../store';

const props=defineProps<{profile:UserProfile}>();
const emit=defineEmits<{saved:[profile:UserProfile];cancel:[];busy:[value:boolean]}>();
const name=ref(props.profile.name),bio=ref(props.profile.bio),error=ref(''),saving=ref(false);
const avatar=ref<File|null>(null),cover=ref<File|null>(null);
const avatarPreview=ref(''),coverPreview=ref(''),removeAvatar=ref(false),removeCover=ref(false);
const avatarSrc=computed(()=>avatarPreview.value||(!removeAvatar.value&&props.profile.has_avatar?profileImageUrl(props.profile,'avatar'):''));
const coverSrc=computed(()=>coverPreview.value||(!removeCover.value&&props.profile.has_cover?profileImageUrl(props.profile,'cover'):'/assets/landscape.png'));
function revoke(url:string){if(url)URL.revokeObjectURL(url);}
onBeforeUnmount(()=>{revoke(avatarPreview.value);revoke(coverPreview.value);});
function selectImage(kind:'avatar'|'cover',event:Event){
 const input=event.target as HTMLInputElement,file=input.files?.[0];input.value='';if(!file)return;
 if(file.size>4*1024*1024){error.value='每张图片不能超过 4MB。';return;}
 if(!/\.(jpe?g|png|webp)$/i.test(file.name)&&!['image/jpeg','image/png','image/webp'].includes(file.type)){error.value='请选择 JPG、PNG 或 WebP 图片。';return;}
 error.value='';
 if(kind==='avatar'){revoke(avatarPreview.value);avatar.value=file;avatarPreview.value=URL.createObjectURL(file);removeAvatar.value=false;}
 else{revoke(coverPreview.value);cover.value=file;coverPreview.value=URL.createObjectURL(file);removeCover.value=false;}
}
function resetImage(kind:'avatar'|'cover'){
 if(kind==='avatar'){revoke(avatarPreview.value);avatarPreview.value='';avatar.value=null;removeAvatar.value=true;}
 else{revoke(coverPreview.value);coverPreview.value='';cover.value=null;removeCover.value=true;}
}
async function save(){
 if(saving.value)return;
 if(!name.value.trim()){error.value='请填写名字。';return;}
 saving.value=true;emit('busy',true);error.value='';let result:UserProfile|undefined;
 try{
  const form=new FormData();form.append('name',name.value.trim());form.append('bio',bio.value.trim());
  if(avatar.value)form.append('avatar',avatar.value);if(cover.value)form.append('cover',cover.value);
  form.append('remove_avatar',String(removeAvatar.value));form.append('remove_cover',String(removeCover.value));
  result=await api<UserProfile>('/profile','PUT',form);
 }catch(e){error.value=(e as Error).message;}finally{saving.value=false;emit('busy',false);}
 if(result)emit('saved',result);
}
</script>

<template>
 <form class="profile-editor" @submit.prevent="save">
  <p class="editor-intro">让这里变成属于你的旅行空间。</p>
  <p v-if="error" class="editor-error" role="alert">{{error}}</p>
  <div class="image-settings">
   <div class="image-setting">
    <div class="avatar-preview"><img v-if="avatarSrc" :src="avatarSrc" alt="头像预览"/><span v-else>TR</span></div>
    <div class="image-setting-body"><strong>头像</strong><p>挑一张喜欢的照片</p><div class="image-actions"><label class="image-picker"><PhCamera/>更换头像<input type="file" accept="image/jpeg,image/png,image/webp" aria-label="选择头像图片" :disabled="saving" @change="selectImage('avatar',$event)"/></label><button v-if="avatarSrc" type="button" :disabled="saving" @click="resetImage('avatar')">恢复默认</button></div></div>
   </div>
   <div class="image-setting">
    <img class="cover-preview" :src="coverSrc" alt="主页背景预览"/>
    <div class="image-setting-body"><strong>主页背景</strong><p>选择你的个人主页封面</p><div class="image-actions"><label class="image-picker"><PhImage/>更换背景<input type="file" accept="image/jpeg,image/png,image/webp" aria-label="选择主页背景图片" :disabled="saving" @change="selectImage('cover',$event)"/></label><button v-if="coverPreview||(!removeCover&&profile.has_cover)" type="button" :disabled="saving" @click="resetImage('cover')">恢复默认</button></div></div>
   </div>
  </div>
  <p class="editor-note">支持 JPG、PNG、WebP，每张不超过 4MB；图片保存在本机。</p>
  <label class="text-field">名字<input v-model="name" maxlength="40" required :disabled="saving" placeholder="你希望大家怎么称呼你？"/></label>
  <label class="text-field">个性签名<textarea v-model="bio" maxlength="160" rows="2" :disabled="saving" placeholder="写一句属于你的旅行签名…"></textarea></label>
  <button class="primary wide" type="submit" :disabled="saving||!name.trim()">{{saving?'正在保存…':'保存个人资料'}}</button>
  <button class="outline wide" type="button" :disabled="saving" @click="emit('cancel')">取消</button>
 </form>
</template>

<style scoped>
.editor-intro,.editor-note{font-size:12px;color:#a4967b;line-height:1.7}.editor-intro{margin:-8px 0 15px}.editor-error{padding:10px 12px;background:#fff0e2;color:#a35d43;border-radius:10px;font-size:12px;line-height:1.6;margin:10px 0}.image-settings{display:grid;gap:10px}.image-setting{display:flex;align-items:center;gap:14px;padding:11px;border:1px solid #e9e2cf;border-radius:13px;background:#fffcf4}.avatar-preview{display:grid;place-items:center;flex:0 0 62px;width:62px;height:62px;border-radius:50%;overflow:hidden;background:#83965b;color:#fff9ed;font-size:20px}.avatar-preview img{width:100%;height:100%;object-fit:cover}.cover-preview{width:100px;height:62px;flex:0 0 100px;object-fit:cover;border-radius:8px}.image-setting-body{min-width:0}.image-setting-body strong{font-size:13px;color:#615a46}.image-setting-body p{font-size:11px;color:#a69a7e;margin:3px 0 6px}.image-actions{display:flex;align-items:center;flex-wrap:wrap;gap:10px}.image-actions button{font-size:11px;color:#a18868;padding:3px}.image-picker{position:relative;display:inline-flex!important;align-items:center;gap:5px;font-size:11px!important;color:#71854c!important;border:1px solid #dce1c8;padding:6px 10px;border-radius:14px;cursor:pointer;margin:0!important}.image-picker:focus-within{outline:2px solid #7e9d75;outline-offset:2px}.image-picker input{position:absolute;inset:0;opacity:0;width:100%;height:100%;cursor:pointer}.editor-note{margin:11px 0}.text-field{display:block;font-size:13px;color:#8b7b59;margin:14px 0}.text-field input,.text-field textarea{display:block;width:100%;margin-top:7px;background:#fffdf8;border:1px solid #dedac6;border-radius:10px;padding:10px 12px;color:#625840;font:inherit;resize:vertical}.profile-editor .outline{margin-top:9px}@media(max-width:400px){.cover-preview{width:78px;flex-basis:78px}.image-setting{gap:10px}.image-setting-body p{font-size:10px}}
</style>
