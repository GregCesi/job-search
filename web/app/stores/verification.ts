// Avancement de la vérification des offres (EXE-225), tel que GET /verification
// le rend. L'écran ne calcule rien : il garde ce que l'API rend, le relit au plus
// une fois par seconde tant que la vérification est en cours, et ouvre ou ferme
// la fenêtre « Vérification des offres » sur mon clic.
// Les offres à vérifier à la main (EXE-228) : leur liste et leur nombre viennent
// de GET /verification/a-la-main ; mon verdict part à l'API, puis tout se relit.

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { useOffersStore } from '~/stores/offers'

export type EtatVerification = 'aucune' | 'en cours' | 'terminée' | 'interrompue'

export interface OffreVerification {
  id: number
  titre: string | null
  entreprise: string | null
  resultat?: string
  // Cause d'un « non vérifiable », rendue par l'API (EXE-233) ; absente sinon.
  cause?: string | null
}

export interface CompositionVerification {
  a_postuler: number
  a_etudier: number
  jumelles: number
  candidatures: number
  deja_traitees: number
}

export interface AvancementVerification {
  etat: EtatVerification
  total: number
  faites: number
  en_cours: OffreVerification | null
  verifiees: OffreVerification[]
  composition: CompositionVerification | null
  commencee_le: string | null
  secondes_restantes: number | null
  duree_secondes: number | null
  nouvelles_sorties: number | null
  erreur: string | null
  navigateurs_impossibles: string[]
}

export interface OffreALaMain {
  id: number
  titre: string
  entreprise: string
  endroit: string
  adresse: string
  // Cause du « non vérifiable », rendue par l'API (EXE-232) ; null si inconnue.
  cause: string | null
}

export interface ALaMain {
  nombre: number
  offres: OffreALaMain[]
}

export type VerdictALaMain = 'ouverte' | 'fermée'

// Jamais plus d'une demande d'avancement par seconde.
const INTERVALLE_MS = 1000

export const useVerificationStore = defineStore('verification', () => {
  const config = useRuntimeConfig()

  const avancement = ref<AvancementVerification | null>(null)
  const aLaMain = ref<ALaMain | null>(null)
  const fenetreOuverte = ref(false)
  // Une demande de vérification partie de cet écran attend sa réponse.
  const demandee = ref(false)
  let derniere = 0
  let minuterie: ReturnType<typeof setTimeout> | null = null

  const enCours = computed(() => avancement.value?.etat === 'en cours')
  const visible = computed(() => !!avancement.value && avancement.value.etat !== 'aucune')

  async function charger() {
    derniere = Date.now()
    try {
      avancement.value = await $fetch<AvancementVerification>(`${config.public.apiBase}/verification`)
    } finally {
      planifier()
    }
  }

  function planifier() {
    if (minuterie !== null || (!enCours.value && !demandee.value)) return
    const attente = Math.max(0, INTERVALLE_MS - (Date.now() - derniere))
    minuterie = setTimeout(() => {
      minuterie = null
      charger()
    }, attente)
  }

  // Appelé quand une demande de vérification part, puis quand elle répond.
  function suivre(actif: boolean) {
    demandee.value = actif
    planifier()
  }

  async function chargerALaMain() {
    aLaMain.value = await $fetch<ALaMain>(`${config.public.apiBase}/verification/a-la-main`)
  }

  // Mon verdict, puis la liste et la vue affichée relues depuis l'API.
  async function trancher(id: number, verdict: VerdictALaMain) {
    await $fetch(`${config.public.apiBase}/offers/${id}/verification-a-la-main`, {
      method: 'POST',
      body: { verdict },
    })
    await Promise.all([chargerALaMain(), useOffersStore().rafraichir()])
  }

  function ouvrir() {
    fenetreOuverte.value = true
  }

  function fermer() {
    fenetreOuverte.value = false
  }

  return {
    avancement,
    aLaMain,
    fenetreOuverte,
    enCours,
    visible,
    charger,
    chargerALaMain,
    trancher,
    suivre,
    ouvrir,
    fermer,
  }
})
