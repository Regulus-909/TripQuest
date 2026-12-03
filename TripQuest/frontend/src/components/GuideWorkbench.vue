<script setup lang="ts">
import ChatPlanner from './ChatPlanner.vue';
import type {Trip} from '../store';
const emit=defineEmits<{created:[trip:Trip]}>();
</script>
<template><section class="guide-workbench"><ChatPlanner @created="trip=>emit('created',trip)"/></section></template>
