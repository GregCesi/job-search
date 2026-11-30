<template>
  <!-- Historique de la candidature (EXE-198, critère 14) : trié par
       l'API, jamais retrié ici — une ligne par geste non annulé. -->
  <div v-if="historique.length" class="rounded-lg border border-gray-200 bg-white px-4 py-3 space-y-1.5 flex-shrink-0 text-xs">
    <p class="font-medium text-gray-500">Historique</p>
    <ul class="space-y-1">
      <li v-for="(h, idx) in historique" :key="idx" class="flex items-start gap-2 text-gray-600">
        <span class="text-gray-400 shrink-0 w-20">{{ formatDateFr(h.effet_at) }}</span>
        <span class="font-medium shrink-0">{{ h.libelle }}</span>
        <span v-if="h.motif" class="text-gray-400 truncate">{{ h.motif }}</span>
      </li>
    </ul>
  </div>
</template>

<script setup lang="ts">
// Sorti tel quel de pages/offers/[id].vue (EXE-235), pour faire la place du
// champ « Lien de l'annonce » sous le plafond de la page.
import type { EvenementHistorique } from '~/stores/offers'

defineProps<{ historique: EvenementHistorique[] }>()

// Date lisible, fuseau local (EXE-143), comme dans la page de l'offre.
function formatDateFr(iso: string): string {
  return new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'long', year: 'numeric' }).format(new Date(iso))
}
</script>
