<template>
  <!-- Offres que la machine n'a pas pu lire (EXE-228) : liste, nombre, adresse et
       cause (EXE-232) rendus par GET /verification/a-la-main, jamais calculés ici. -->
  <section
    v-if="!verification.enCours && liste && liste.nombre > 0"
    class="px-4 pb-3"
  >
    <h3 class="pt-1 text-xs font-semibold uppercase tracking-wide text-amber-700">
      À vérifier à la main ({{ liste.nombre }})
    </h3>
    <ul aria-label="À vérifier à la main" class="divide-y divide-gray-100">
      <li
        v-for="o in liste.offres"
        :key="o.id"
        :data-offer-id="o.id"
        class="py-1.5 text-sm flex items-baseline gap-3"
      >
        <span class="text-gray-800 truncate">{{ libelle(o) }}</span>
        <span class="text-xs text-gray-400 shrink-0">{{ o.endroit }}</span>
        <span v-if="o.cause" data-testid="cause" class="text-xs text-amber-700 shrink-0">{{ o.cause }}</span>
        <a
          :href="o.adresse"
          target="_blank"
          rel="noopener noreferrer"
          class="text-xs text-indigo-600 hover:underline shrink-0"
        >
          Ouvrir l'annonce
        </a>
        <span class="ml-auto flex gap-1 shrink-0">
          <button
            class="px-2 py-0.5 rounded text-xs font-medium bg-green-50 text-green-700 hover:bg-green-100 disabled:opacity-50"
            :disabled="occupee"
            @click="trancher(o.id, 'ouverte')"
          >
            Ouverte
          </button>
          <button
            class="px-2 py-0.5 rounded text-xs font-medium bg-red-50 text-red-700 hover:bg-red-100 disabled:opacity-50"
            :disabled="occupee"
            @click="trancher(o.id, 'fermée')"
          >
            Fermée
          </button>
        </span>
      </li>
    </ul>
  </section>
</template>

<script setup lang="ts">
import { useVerificationStore } from '~/stores/verification'
import type { OffreALaMain, VerdictALaMain } from '~/stores/verification'

const verification = useVerificationStore()
const liste = computed(() => verification.aLaMain)
// Un verdict à la fois : le suivant attend que la liste soit relue.
const occupee = ref(false)

function libelle(o: OffreALaMain): string {
  return [o.titre, o.entreprise].filter(Boolean).join(' · ')
}

async function trancher(id: number, verdict: VerdictALaMain) {
  occupee.value = true
  try {
    await verification.trancher(id, verdict)
  } finally {
    occupee.value = false
  }
}

// La liste se relit à l'ouverture de la fenêtre et à la fin d'une vérification.
watch(
  () => [verification.fenetreOuverte, verification.avancement?.etat] as const,
  ([ouverte, etat]) => {
    if (ouverte && etat && etat !== 'aucune' && etat !== 'en cours') {
      verification.chargerALaMain()
    }
  },
  { immediate: true },
)
</script>
