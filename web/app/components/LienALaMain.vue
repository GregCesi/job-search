<template>
  <!-- Lien donné à la main (EXE-235) : le champ n'existe que quand l'API rend
       « modifiable » ; le droit n'est jamais calculé ici. -->
  <div v-if="etat?.modifiable" class="rounded-lg border border-gray-200 bg-white px-4 py-3 space-y-2 flex-shrink-0 text-xs">
    <div class="flex items-center gap-2">
      <label :for="champId" class="text-gray-400 shrink-0">Lien de l'annonce</label>
      <input
        :id="champId"
        v-model="saisie"
        type="text"
        placeholder="https://..."
        class="flex-1 rounded border border-gray-200 px-2 py-1 text-xs"
      >
      <button
        :disabled="occupe"
        class="px-2.5 py-1 rounded bg-indigo-50 text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 shrink-0"
        @click="enregistrer"
      >Enregistrer le lien</button>
    </div>
    <p v-if="erreur" class="text-red-600" role="alert">{{ erreur }}</p>
  </div>
</template>

<script setup lang="ts">
interface LienALaMain {
  url: string | null
  modifiable: boolean
}

const props = defineProps<{ offerId: number }>()
const config = useRuntimeConfig()

const etat = ref<LienALaMain | null>(null)
const saisie = ref('')
const occupe = ref(false)
const erreur = ref<string | null>(null)
const champId = computed(() => `lien-annonce-${props.offerId}`)

function route(): string {
  return `${config.public.apiBase}/offers/${props.offerId}/lien-a-la-main`
}

async function charger() {
  try {
    etat.value = await $fetch<LienALaMain>(route())
    saisie.value = etat.value.url ?? ''
  } catch {
    etat.value = null
  }
}

async function enregistrer() {
  erreur.value = null
  occupe.value = true
  try {
    await $fetch(route(), { method: 'PUT', body: { url: saisie.value } })
    await charger()
  } catch (e) {
    erreur.value = (e as { data?: { detail?: string } })?.data?.detail ?? 'Action impossible.'
  } finally {
    occupe.value = false
  }
}

watch(() => props.offerId, charger, { immediate: true })
</script>
