<template>
  <Teleport to="body">
    <div
      v-if="verification.fenetreOuverte && a"
      class="fixed inset-0 z-40 bg-black/20 flex items-start justify-center pt-24"
      @click.self="verification.fermer()"
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="verification-titre"
        class="bg-white rounded-lg shadow-xl w-[32rem] max-h-[70vh] flex flex-col"
      >
        <header class="flex items-center justify-between px-4 py-3 border-b border-gray-100">
          <h2 id="verification-titre" class="text-sm font-semibold text-gray-800">
            Vérification des offres
          </h2>
          <button
            class="px-2 py-1 rounded text-xs font-medium text-gray-600 hover:bg-gray-100"
            @click="verification.fermer()"
          >
            Fermer
          </button>
        </header>

        <div class="px-4 py-3 space-y-1 text-sm text-gray-700">
          <template v-if="a.etat === 'en cours'">
            <p>{{ a.faites }} sur {{ a.total }} offres vérifiées</p>
            <p v-if="restant">{{ restant }}</p>
            <p v-if="a.en_cours">En cours : {{ libelle(a.en_cours) }}</p>
          </template>
          <p v-else-if="a.etat === 'terminée'">{{ bilan }}</p>
          <p v-else-if="a.etat === 'interrompue'" class="text-red-700">
            Vérification interrompue : {{ a.erreur }}
          </p>
          <p v-if="lot" class="text-gray-500">À vérifier : {{ lot }}</p>
          <p
            v-for="moyen in a.navigateurs_impossibles ?? []"
            :key="moyen"
            class="text-amber-800"
          >
            {{ NAVIGATEUR_IMPOSSIBLE[moyen] ?? moyen }}
          </p>
        </div>

        <VerificationALaMain />

        <h3 class="px-4 pt-1 text-xs font-semibold uppercase tracking-wide text-gray-500">
          Déjà vérifiées
        </h3>
        <ul aria-label="Déjà vérifiées" class="flex-1 overflow-y-auto divide-y divide-gray-100 px-4 pb-3">
          <li
            v-for="o in a.verifiees"
            :key="o.id"
            :data-offer-id="o.id"
            class="py-1.5 text-sm flex items-baseline justify-between gap-3"
          >
            <span class="text-gray-800 truncate">{{ libelle(o) }}</span>
            <span class="text-xs text-gray-500 shrink-0">{{ o.resultat }}</span>
            <span v-if="o.cause" class="text-xs text-amber-800 shrink-0">{{ o.cause }}</span>
          </li>
        </ul>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { useVerificationStore } from '~/stores/verification'
import type { OffreVerification } from '~/stores/verification'

const verification = useVerificationStore()
const a = computed(() => verification.avancement)

// Le texte de chaque navigateur que la vérification n'a pas pu lancer (EXE-231).
const NAVIGATEUR_IMPOSSIBLE: Record<string, string> = {
  navigateur: 'Navigateur sans fenêtre impossible à lancer : ses pages restent non vérifiables',
  'navigateur visible':
    'Navigateur à fenêtre visible impossible à lancer : ses pages restent non vérifiables',
}

function libelle(o: OffreVerification): string {
  return [o.titre, o.entreprise].filter(Boolean).join(' · ')
}

function pluriel(n: number, un: string, plusieurs: string): string {
  return `${n} ${n === 1 ? un : plusieurs}`
}

// La seule mise en forme faite ici : les secondes rendues par l'API, en minutes.
const restant = computed(() => {
  const s = a.value?.secondes_restantes
  if (s === null || s === undefined) return ''
  if (s < 60) return "moins d'une minute"
  return `environ ${Math.round(s / 60)} min restantes`
})

function duree(s: number): string {
  if (s < 60) return `${s} s`
  return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`
}

const bilan = computed(() => {
  const v = a.value
  if (!v) return ''
  let texte = `Vérification terminée : ${pluriel(v.total, 'offre', 'offres')}`
  if (v.duree_secondes !== null) texte += ` en ${duree(v.duree_secondes)}`
  if (v.nouvelles_sorties === 0) texte += ', aucune sortie'
  else if (v.nouvelles_sorties !== null) {
    texte += `, ${pluriel(v.nouvelles_sorties, 'nouvelle sortie', 'nouvelles sorties')}`
  }
  return texte
})

const lot = computed(() => {
  const c = a.value?.composition
  if (!c) return ''
  return [
    c.a_postuler && pluriel(c.a_postuler, 'ligne de À postuler', 'lignes de À postuler'),
    c.a_etudier && pluriel(c.a_etudier, 'ligne de À étudier', 'lignes de À étudier'),
    c.jumelles && pluriel(c.jumelles, 'jumelle', 'jumelles'),
    c.candidatures && pluriel(c.candidatures, 'candidature en cours', 'candidatures en cours'),
    c.deja_traitees && pluriel(c.deja_traitees, 'offre déjà traitée', 'offres déjà traitées'),
  ].filter(Boolean).join(', ')
})

function surTouche(e: KeyboardEvent) {
  if (e.key === 'Escape' && verification.fenetreOuverte) verification.fermer()
}

onMounted(() => window.addEventListener('keydown', surTouche))
onBeforeUnmount(() => window.removeEventListener('keydown', surTouche))
</script>
