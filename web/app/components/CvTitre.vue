<template>
  <!-- Titre du CV dans Modifier (EXE-130, EXE-237). Le champ suit la bascule
       FR / EN de la page : il montre et enregistre le titre de la langue
       regardée, seule. La phrase d'origine est celle que rend l'API. La case et
       le titre par défaut ne valent que pour le titre français. -->
  <div class="space-y-3">
    <div class="flex items-center gap-2">
      <input
        v-model="titreEdit"
        type="text"
        placeholder="Titre du CV"
        class="flex-1 rounded border border-gray-200 px-2 py-1 text-xs"
      >
      <button
        @click="enregistrer"
        class="px-2.5 py-1 rounded bg-indigo-50 text-indigo-700 hover:bg-indigo-100 text-xs flex-shrink-0"
      >Enregistrer</button>
    </div>
    <p v-if="cv.titre_phrase" data-titre-phrase class="text-xs text-gray-500">{{ cv.titre_phrase }}</p>
    <label v-if="langueTitre === 'fr'" class="flex items-center gap-2 text-xs text-gray-500">
      <input type="checkbox" v-model="parDefaut">
      Utiliser ce titre pour les prochains CV
    </label>
    <p v-if="erreur" class="text-xs text-red-600">{{ erreur }}</p>

    <div v-if="langueTitre === 'fr' && titreDefaut" class="flex items-center gap-2 text-xs text-gray-500 pt-2 border-t border-gray-100">
      <span>Titre par défaut <span class="font-medium text-gray-700">{{ titreDefaut }}</span></span>
      <button @click="effacerTitreDefaut" class="text-gray-400 hover:text-red-500">Effacer</button>
    </div>
    <p v-if="erreurDefaut" class="text-xs text-red-600">{{ erreurDefaut }}</p>
  </div>
</template>

<script setup lang="ts">
import type { Cv } from '~/stores/offers'

const props = defineProps<{ offerId: number, cv: Cv, langue: 'fr' | 'en' }>()
const emit = defineEmits<{ enregistre: [cv: Cv] }>()
const config = useRuntimeConfig()

const titreEdit = ref('')
const parDefaut = ref(false)
const erreur = ref<string | null>(null)
const titreDefaut = ref<string | null>(null)
const erreurDefaut = ref<string | null>(null)

// Sans version anglaise, aucune bascule : le titre est le français.
const langueTitre = computed<'fr' | 'en'>(() => (props.cv.en_html ? props.langue : 'fr'))

watch(
  () => [langueTitre.value, props.cv.titre, props.cv.titre_en],
  () => {
    titreEdit.value = (langueTitre.value === 'en' ? props.cv.titre_en : props.cv.titre) ?? ''
  },
  { immediate: true },
)

function messageErreur(e: unknown): string {
  const detail = (e as { data?: { detail?: string } })?.data?.detail
  return detail ?? 'Action impossible.'
}

async function chargerTitreDefaut() {
  try {
    const res = await $fetch<{ titre_defaut: string | null }>(`${config.public.apiBase}/cv/titre-defaut`)
    titreDefaut.value = res.titre_defaut
  } catch {
    titreDefaut.value = null
  }
}

async function enregistrer() {
  erreur.value = null
  const pourDefaut = langueTitre.value === 'fr' && parDefaut.value
  try {
    const cv = await $fetch<Cv>(`${config.public.apiBase}/offers/${props.offerId}/cv/titre`, {
      method: 'PUT',
      body: { titre: titreEdit.value, par_defaut: pourDefaut, lang: langueTitre.value },
    })
    emit('enregistre', cv)
    if (pourDefaut) await chargerTitreDefaut()
  } catch (e) {
    erreur.value = messageErreur(e)
  }
}

async function effacerTitreDefaut() {
  erreurDefaut.value = null
  try {
    await $fetch(`${config.public.apiBase}/cv/titre-defaut`, { method: 'DELETE' })
    titreDefaut.value = null
  } catch (e) {
    erreurDefaut.value = messageErreur(e)
  }
}

onMounted(chargerTitreDefaut)
</script>
