import html
import io
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

try:
    from supabase import create_client
except Exception:
    create_client = None


st.set_page_config(
    page_title="Archétype Sectoriel — Audit Cible & Études Stratégiques de Filière",
    layout="wide",
)

NOM_SOLUTION = "Archétype Sectoriel"
SURTITRE_SERIE = "SÉRIE ARCHÉTYPE • AUDIT DE CIBLE (BDC 1-2) & ÉTUDE STRATÉGIQUE DE FILIÈRE (BDC 3)"
SIGNATURE_SOLUTION = (
    "Double moteur : instruction d'une entité cible (marché, outil, gearing, IA) OU étude stratégique de filière "
    "(modèles, equity gap agrégé, prospective emplois IA & doctrine d'investissement) — France entière."
)
MENTION_IDENTITE = (
    "Archétype Sectoriel — Études de marché flash/courtes sur cible & études sectorielles stratégiques de filière "
    "(Entreprises, Collectivités/EPL & ESS/Formation) • Données INSEE/DARES/DREES/OIT, Gearing & Prospective IA."
)
SEUIL_POSITIF = 65.0

POIDS_REGIONS_INSEE: Dict[str, float] = {
    "Auvergne-Rhône-Alpes": 0.118,
    "Bourgogne-Franche-Comté": 0.036,
    "Bretagne": 0.048,
    "Centre-Val de Loire": 0.034,
    "Corse": 0.005,
    "Grand Est": 0.073,
    "Hauts-de-France": 0.076,
    "Île-de-France": 0.285,
    "Normandie": 0.044,
    "Nouvelle-Aquitaine": 0.084,
    "Occitanie": 0.083,
    "Pays de la Loire": 0.056,
    "Provence-Alpes-Côte d'Azur": 0.074,
    "Guadeloupe": 0.005,
    "Martinique": 0.005,
    "Guyane": 0.003,
    "La Réunion": 0.011,
    "Mayotte": 0.002,
    "Échelle nationale / Multi-régions": 1.000,
}

REGIONS_FRANCE = list(POIDS_REGIONS_INSEE.keys())

PERIMETRES_ETUDE = [
    "1. Instruction d'une Entité Cible (pré-investissement / prise de participation / conseil)",
    "2. Étude Stratégique de Filière (panorama, modèles, equity gap agrégé & doctrine)",
]

NATURES_INVESTISSEMENT = [
    "Développement / Conquête de nouveaux marchés / Essaimage",
    "Renouvellement / Modernisation de l'appareil de production",
    "Opération mixte (Modernisation de l'outil + Développement)",
    "Croissance externe / Reprise d'activité ou d'actifs",
]

VEHICULES_FILIERE = [
    "Fonds propres en pari-passu (actions SAS ESUS / SCIC / sociétés de projet)",
    "Quasi-fonds propres (Titres participatifs, Titres associatifs, Obligations convertibles)",
    "Portage immobilier / Foncière solidaire (dissociation Murs / Exploitation)",
    "Prêts subordonnés / Comptes courants d'associés + co-financement bancaire",
]

ECHELLES_ZONE_GEO: Dict[str, Tuple[float, str]] = {
    "1. Bassin de vie local / Agglomération (~25 % de la région)": (0.25, "Pertinent pour un équipement de proximité (crèche, tiers-lieu, agence locale)."),
    "2. Échelle Départementale (~45 % de la région)": (0.45, "Pertinent pour une SIAE, un organisme de formation départemental ou une PME B2B."),
    "3. Échelle Régionale complète (100 % de la région)": (1.00, "Pertinent pour un réseau multi-sites, une étude de filière régionale ou une foncière."),
}

CRENEAUX_OFFRE_SAM: Dict[str, Tuple[float, str]] = {
    "1. Offre de niche très pointue (~8 % du marché total de la zone)": (0.08, "Ex. formation sur un seul métier rare, habitat spécifique très ciblé."),
    "2. Spécialité métier ciblée (~20 % du marché total de la zone)": (0.20, "Ex. formation BTP/industrie uniquement, SIAE spécialisée logistique/réemploi."),
    "3. Offre multi-segments large (~38 % du marché total de la zone)": (0.38, "Ex. organisme de formation multi-filières, ESN ou industriel diversifié."),
    "4. Offre généraliste couvrant la quasi-totalité du secteur (~65 %)": (0.65, "Ex. étude de filière globale ou service d'intérêt général large."),
}

TYPES_MISSION = [
    "Étude de marché Flash (BDC 1 — 5 j/h, remise 20 j) : taille, concurrence & positionnement",
    "Étude de marché Courte (BDC 2 — 10 j/h, remise 30 j) : marché, pipeline & modèle économique",
    "Étude sectorielle Stratégique (BDC 3 — 20 j/h, remise 30 j) : modèles, gearing & prospective IA",
    "Étude de faisabilité & positionnement hors accord-cadre (Entreprise / Collectivité / ESS)",
]

GABARITS_CIBLE: Dict[str, Dict[str, Any]] = {
    "1. Amorçage / Jeune structure (< 500 k€ CA ou budget, < 15 ETP)": {
        "code": "emergent",
        "gearing_max_tolere": 0.80,
        "part_fp_minimale_pct": 40.0,
        "concentration_alerte_pct": 45.0,
        "explication": (
            "Structure jeune ou projet en création : capacité d'endettement bancaire limitée (gearing soutenable ~0,8x). "
            "Il faut au moins 40 % de fonds propres / quasi-fonds propres."
        ),
    },
    "2. Développement / Structure établie (0,5 à 10 M€, 15 à 150 ETP)": {
        "code": "etabli",
        "gearing_max_tolere": 1.30,
        "part_fp_minimale_pct": 30.0,
        "concentration_alerte_pct": 35.0,
        "explication": (
            "Modèle déjà prouvé en changement d'échelle ou essaimage : effet de levier bancaire mobilisable "
            "(gearing soutenable ~1,3x) sous réserve d'un socle de fonds propres / quasi-fonds propres >= 30 %."
        ),
    },
    "3. Opérateur structurant / ETI / Réseau (> 10 M€, > 150 ETP)": {
        "code": "structurant",
        "gearing_max_tolere": 1.80,
        "part_fp_minimale_pct": 25.0,
        "concentration_alerte_pct": 30.0,
        "explication": (
            "Acteur solide multi-sites disposant d'actifs ou de flux mutualisés : accès élargi au crédit long terme "
            "(gearing soutenable jusqu'à 1,8x) avec un socle propre >= 25 %."
        ),
    },
}

SOURCE_IA_EXPOSITION_STD = "OIT (Generative AI and Jobs), DARES & France Stratégie (exposition des métiers à l'IA) ; barèmes OPCO"
SOURCE_IA_ADOPTION_STD = "INSEE (Enquête TIC Entreprises), Baromètre France Num & Bpifrance Le Lab"

SECTEURS_REFERENTIEL: Dict[str, Dict[str, Dict[str, Any]]] = {
    "ESS, Inclusion & Formation (Périmètre Lot 6 CDC & Économie sociale)": {
        "Inclusion dans l'emploi (SIAE, EA, ESAT, STPA)": {
            "naf_defaut": "88.99B",
            "marche_national_me": 5200.0,
            "etp_national_filiere": 145000,
            "unite_tarif": "€ HT / heure de prestation B2B",
            "tarif_median_fr": 24.0,
            "source_tarif": "Repères réseaux IAE / Entreprises Adaptées",
            "poids": {"marche": 0.20, "modele": 0.25, "pipeline": 0.20, "financement": 0.20, "ia": 0.15},
            "justification_poids": (
                "La viabilité repose avant tout sur la solidité du modèle hybride (25 %), la sécurisation des conventions/marchés (20 %) "
                "et le financement du BFR de montée en charge et des équipements d'atelier (20 %)."
            ),
            "croissance_marche_an_pct": 4.2,
            "ebitda_median_pct": 5.5,
            "gearing_median_x": 0.65,
            "recurrence_mediane_pct": 62.0,
            "concentration_top3_median_pct": 38.0,
            "projet_type_ke": 750.0,
            "autofin_subv_type_ke": 180.0,
            "fp_moyen_ke": 320.0,
            "dette_moyenne_ke": 120.0,
            "intensite_immo": False,
            "exposition_ia_admin_pct": 22.0,
            "exposition_ia_coeur_pct": 18.0,
            "taux_adoption_ia_filiere_pct": 14.0,
            "source_ia_exposition": SOURCE_IA_EXPOSITION_STD,
            "source_ia_adoption": "Baromètre France Num (TPE/PME), INSEE TIC & Observatoire ESS (structures d'insertion)",
            "cout_form_ia_etp_ke": 1.4,
            "cout_equip_ia_etp_ke": 0.9,
            "etalon_nom": "Top 10 % — Groupe SIAE/EA multi-filières (réemploi, logistique, numérique inclusif)",
            "etalon_scores": [86.0, 88.0, 88.0, 90.0, 85.0],
            "mediane_scores": [62.0, 58.0, 61.0, 54.0, 48.0],
            "modeles_types": [
                {"Modèle type": "Association ACI mono-activité", "Revenus dominants": "Aides aux postes (65%) + ventes (35%)", "Gouvernance": "CA bénévole", "Gearing typique": "0,3x", "Réplicabilité": "Locale (dépendance subventions)", "Limite principale": "Sous-capitalisation chronique du BFR"},
                {"Modèle type": "SAS ESUS / Entreprise d'Insertion (EI)", "Revenus dominants": "Ventes B2B/marchés publics (75%) + aides (25%)", "Gouvernance": "Dirigeant + Comité ESUS", "Gearing typique": "0,8x", "Réplicabilité": "Régionale (modèle hybride)", "Limite principale": "Besoin en quasi-fonds propres pour équipements"},
                {"Modèle type": "SCIC / Groupe coopératif d'insertion", "Revenus dominants": "Contrats pluriannuels B2B & collectivités (80%)", "Gouvernance": "Multi-sociétaires (salariés, publics, clients)", "Gearing typique": "1,0x", "Réplicabilité": "Nationale par essaimage", "Limite principale": "Complexité d'animation de gouvernance"},
            ],
            "source_stat": "DARES (IAE), Observatoire national de l'ESS, Banque des Territoires & France Active",
        },
        "Formation professionnelle & Compétences": {
            "naf_defaut": "85.59A",
            "marche_national_me": 24000.0,
            "etp_national_filiere": 195000,
            "unite_tarif": "€ / heure-stagiaire",
            "tarif_median_fr": 22.0,
            "source_tarif": "Référentiel France Compétences (coûts horaires moyens OPCO / marchés publics)",
            "poids": {"marche": 0.25, "modele": 0.25, "pipeline": 0.15, "financement": 0.15, "ia": 0.20},
            "justification_poids": (
                "Forte exposition du marché (25 %) et du modèle économique (25 %) aux réformes de financement, combinée à un impact "
                "élevé de l'IA (20 %) sur l'ingénierie pédagogique et l'adaptation des parcours."
            ),
            "croissance_marche_an_pct": 5.1,
            "ebitda_median_pct": 8.5,
            "gearing_median_x": 0.75,
            "recurrence_mediane_pct": 55.0,
            "concentration_top3_median_pct": 34.0,
            "projet_type_ke": 1000.0,
            "autofin_subv_type_ke": 220.0,
            "fp_moyen_ke": 450.0,
            "dette_moyenne_ke": 160.0,
            "intensite_immo": False,
            "exposition_ia_admin_pct": 35.0,
            "exposition_ia_coeur_pct": 45.0,
            "taux_adoption_ia_filiere_pct": 32.0,
            "source_ia_exposition": "OIT (Generative AI and Jobs — métiers de l'enseignement), DARES & France Compétences",
            "source_ia_adoption": "Baromètre France Num, INSEE TIC & études sectorielles EdTech / Formation",
            "cout_form_ia_etp_ke": 2.2,
            "cout_equip_ia_etp_ke": 1.6,
            "etalon_nom": "Top 10 % — CFA / École des métiers en tension hybride (IA pédagogique maîtrisée)",
            "etalon_scores": [90.0, 88.0, 85.0, 88.0, 92.0],
            "mediane_scores": [64.0, 60.0, 57.0, 58.0, 52.0],
            "modeles_types": [
                {"Modèle type": "Organisme de formation associatif local", "Revenus dominants": "Commandes publiques Régions / France Travail", "Gouvernance": "Association loi 1901", "Gearing typique": "0,4x", "Réplicabilité": "Faible (appels d'offres locaux)", "Limite principale": "Forte exposition aux baisses CPF/marchés publics"},
                {"Modèle type": "CFA / École de production sectorielle", "Revenus dominants": "OPCO / Apprentissage (70%) + entreprises (30%)", "Gouvernance": "Paritaire / Branche / SCIC", "Gearing typique": "0,9x", "Réplicabilité": "Forte sur bassins industriels", "Limite principale": "CAPEX plateaux techniques élevé"},
                {"Modèle type": "EdTech / Réseau national certifiant ESUS", "Revenus dominants": "Mix B2B grands comptes + OPCO + alternance", "Gouvernance": "SAS ESS / Société à Mission", "Gearing typique": "1,1x", "Réplicabilité": "Très élevée (plateforme + campus)", "Limite principale": "Obsolescence rapide des contenus face à l'IA"},
            ],
            "source_stat": "France Compétences (comptes de la formation), DARES & Xerfi Formation",
        },
        "Tiers-lieux d'innovation sociale & Économie locale": {
            "naf_defaut": "82.11Z",
            "marche_national_me": 1600.0,
            "etp_national_filiere": 28000,
            "unite_tarif": "€ HT / mois par poste résident",
            "tarif_median_fr": 180.0,
            "source_tarif": "Baromètre France Tiers-Lieux",
            "poids": {"marche": 0.25, "modele": 0.25, "pipeline": 0.20, "financement": 0.20, "ia": 0.10},
            "justification_poids": (
                "La pérennité d'un tiers-lieu dépend étroitement du bassin de demande local (25 %), de l'équilibre multi-flux "
                "du modèle (25 %), des baux/conventions (20 %) et du montage financier murs/exploitation (20 %)."
            ),
            "croissance_marche_an_pct": 6.0,
            "ebitda_median_pct": 6.0,
            "gearing_median_x": 1.10,
            "recurrence_mediane_pct": 58.0,
            "concentration_top3_median_pct": 30.0,
            "projet_type_ke": 950.0,
            "autofin_subv_type_ke": 250.0,
            "fp_moyen_ke": 300.0,
            "dette_moyenne_ke": 130.0,
            "intensite_immo": True,
            "exposition_ia_admin_pct": 28.0,
            "exposition_ia_coeur_pct": 22.0,
            "taux_adoption_ia_filiere_pct": 24.0,
            "source_ia_exposition": SOURCE_IA_EXPOSITION_STD,
            "source_ia_adoption": "Baromètre France Num & France Tiers-Lieux (usages numériques)",
            "cout_form_ia_etp_ke": 1.3,
            "cout_equip_ia_etp_ke": 1.1,
            "etalon_nom": "Top 10 % — SCIC Tiers-Lieu productif & culturel propriétaire/emphytéote",
            "etalon_scores": [87.0, 86.0, 86.0, 89.0, 84.0],
            "mediane_scores": [60.0, 54.0, 56.0, 52.0, 54.0],
            "modeles_types": [
                {"Modèle type": "Tiers-lieu associatif subventionné", "Revenus dominants": "Amorçage public (Fabriques) + adhésions", "Gouvernance": "Association citoyenne", "Gearing typique": "0,3x", "Réplicabilité": "Fragile après fin des aides d'amorçage", "Limite principale": "Modèle économique non stabilisé à 3 ans"},
                {"Modèle type": "SCIC Tiers-lieu multi-activités (exploitation)", "Revenus dominants": "Loyers résidents, formation, événementiel, restauration", "Gouvernance": "SCIC (collectivité + usagers + salariés)", "Gearing typique": "0,9x", "Réplicabilité": "Bonne en villes moyennes & ruralité", "Limite principale": "Poids du loyer si non maîtrise foncière"},
                {"Modèle type": "Montage dissocié Foncière + Exploitant ESS", "Revenus dominants": "Revenus locatifs sécurisés + services mutualisés", "Gouvernance": "SCI/SAS Foncière (avec CDC) + SCIC exploitante", "Gearing typique": "1,6x", "Réplicabilité": "Optimale pour investisseurs long terme", "Limite principale": "Calibrage du taux d'effort locatif de l'exploitant"},
            ],
            "source_stat": "France Tiers-Lieux (Recensement national), ANCT & Banque des Territoires",
        },
        "Petite enfance, Enfance protégée & Handicap": {
            "naf_defaut": "88.91A",
            "marche_national_me": 16500.0,
            "etp_national_filiere": 260000,
            "unite_tarif": "€ / heure-enfant (coût de revient / PSU)",
            "tarif_median_fr": 9.5,
            "source_tarif": "Observatoire national de la petite enfance CNAF / DREES",
            "poids": {"marche": 0.25, "modele": 0.25, "pipeline": 0.20, "financement": 0.15, "ia": 0.15},
            "justification_poids": (
                "Poids majeur sur le besoin territorial et la demande (25 %), l'équilibre d'exploitation face aux charges de personnel "
                "(25 %) et la sécurisation des conventions/autorisations publiques (20 %)."
            ),
            "croissance_marche_an_pct": 3.8,
            "ebitda_median_pct": 7.2,
            "gearing_median_x": 0.95,
            "recurrence_mediane_pct": 78.0,
            "concentration_top3_median_pct": 42.0,
            "projet_type_ke": 850.0,
            "autofin_subv_type_ke": 240.0,
            "fp_moyen_ke": 350.0,
            "dette_moyenne_ke": 150.0,
            "intensite_immo": True,
            "exposition_ia_admin_pct": 25.0,
            "exposition_ia_coeur_pct": 12.0,
            "taux_adoption_ia_filiere_pct": 12.0,
            "source_ia_exposition": "OIT (Generative AI and Jobs — métiers du soin/accompagnement), DARES & DREES",
            "source_ia_adoption": "INSEE TIC Entreprises, Baromètre France Num & CNSA (numérique médico-social)",
            "cout_form_ia_etp_ke": 1.1,
            "cout_equip_ia_etp_ke": 0.8,
            "etalon_nom": "Top 10 % — Réseau Crèches AVIP / Médico-social solidaire à qualité renforcée",
            "etalon_scores": [90.0, 87.0, 90.0, 88.0, 84.0],
            "mediane_scores": [66.0, 59.0, 68.0, 58.0, 50.0],
            "modeles_types": [
                {"Modèle type": "Gestionnaire associatif mono-établissement", "Revenus dominants": "PSU CAF / Dotations Département-ARS", "Gouvernance": "Association parentale / locale", "Gearing typique": "0,4x", "Réplicabilité": "Limitée (tension recrutement)", "Limite principale": "Fragilité face à l'inflation salariale et énergétique"},
                {"Modèle type": "Réseau solidaire ESUS (Crèches AVIP / Handicap)", "Revenus dominants": "PSU CAF + réservations berceaux publics/entreprises", "Gouvernance": "SAS ESUS / SCIC / Fondation", "Gearing typique": "1,1x", "Réplicabilité": "Élevée en zones sous-dotées", "Limite principale": "Financement des travaux d'aménagement initiaux"},
            ],
            "source_stat": "DREES, CNAF (Observatoire national de la petite enfance) & CNSA",
        },
        "Habitat spécifique & Foncières solidaires": {
            "naf_defaut": "68.20A",
            "marche_national_me": 6800.0,
            "etp_national_filiere": 42000,
            "unite_tarif": "€ HT / m² / an (loyer économique maîtrisé)",
            "tarif_median_fr": 110.0,
            "source_tarif": "Réseau des Foncières Solidaires / IEIF",
            "poids": {"marche": 0.25, "modele": 0.25, "pipeline": 0.20, "financement": 0.20, "ia": 0.10},
            "justification_poids": (
                "Forte intensité immobilière et financière : le marché/loyers (25 %), le modèle d'équilibre locatif (25 %), "
                "la sécurisation des baux/usagers (20 %) et le gearing/financement (20 %) pèsent pour 90 %."
            ),
            "croissance_marche_an_pct": 4.5,
            "ebitda_median_pct": 42.0,
            "gearing_median_x": 1.75,
            "recurrence_mediane_pct": 88.0,
            "concentration_top3_median_pct": 22.0,
            "projet_type_ke": 2200.0,
            "autofin_subv_type_ke": 350.0,
            "fp_moyen_ke": 950.0,
            "dette_moyenne_ke": 850.0,
            "intensite_immo": True,
            "exposition_ia_admin_pct": 30.0,
            "exposition_ia_coeur_pct": 15.0,
            "taux_adoption_ia_filiere_pct": 18.0,
            "source_ia_exposition": SOURCE_IA_EXPOSITION_STD,
            "source_ia_adoption": SOURCE_IA_ADOPTION_STD,
            "cout_form_ia_etp_ke": 1.5,
            "cout_equip_ia_etp_ke": 1.2,
            "etalon_nom": "Top 10 % — Foncière Solidaire ESUS (habitat inclusif, pensions de famille, locaux ESS)",
            "etalon_scores": [90.0, 89.0, 92.0, 91.0, 85.0],
            "mediane_scores": [67.0, 64.0, 72.0, 60.0, 54.0],
            "modeles_types": [
                {"Modèle type": "Habitat inclusif associatif (exploitation locative)", "Revenus dominants": "Loyers modérés + Aide à la Vie Partagée (AVP)", "Gouvernance": "Association agréée", "Gearing typique": "0,9x", "Réplicabilité": "Moyenne (conventionnement départemental)", "Limite principale": "Couverture des coûts d'animation sur le long terme"},
                {"Modèle type": "Foncière solidaire ESUS capitalisée", "Revenus dominants": "Loyers maîtrisés sécurisés (GLA/APL/baux commerciaux ESS)", "Gouvernance": "SCA / SAS ESUS + Comité d'investissement", "Gearing typique": "1,9x", "Réplicabilité": "Très forte avec effet de levier CDC/banques", "Limite principale": "Hausse des coûts de réhabilitation thermique"},
            ],
            "source_stat": "USH, FAP, Réseau des Foncières Solidaires & Banque des Territoires",
        },
    },
    "Entreprises Privées (Industrie, Services, Numérique & Commerce)": {
        "Industrie, Production, Agroalimentaire & Logistique": {
            "naf_defaut": "25.11Z",
            "marche_national_me": 65000.0,
            "etp_national_filiere": 480000,
            "unite_tarif": "€ HT / heure atelier ou production",
            "tarif_median_fr": 68.0,
            "source_tarif": "Enquêtes coûts horaires PMI / UIMM",
            "poids": {"marche": 0.25, "modele": 0.25, "pipeline": 0.20, "financement": 0.15, "ia": 0.15},
            "justification_poids": (
                "Équilibre industriel classique : demande/concurrence (25 %), marge et outil de production (25 %), "
                "carnet de commandes (20 %), structure d'endettement (15 %) et automatisation/IA (15 %)."
            ),
            "croissance_marche_an_pct": 2.8,
            "ebitda_median_pct": 9.8,
            "gearing_median_x": 0.90,
            "recurrence_mediane_pct": 48.0,
            "concentration_top3_median_pct": 36.0,
            "projet_type_ke": 1500.0,
            "autofin_subv_type_ke": 300.0,
            "fp_moyen_ke": 950.0,
            "dette_moyenne_ke": 450.0,
            "intensite_immo": False,
            "exposition_ia_admin_pct": 32.0,
            "exposition_ia_coeur_pct": 26.0,
            "taux_adoption_ia_filiere_pct": 21.0,
            "source_ia_exposition": "OIT, DARES, France Stratégie & UIMM (Industrie 4.0 / IA industrielle)",
            "source_ia_adoption": "INSEE TIC Entreprises (Industrie) & Bpifrance Le Lab (PME/ETI)",
            "cout_form_ia_etp_ke": 1.8,
            "cout_equip_ia_etp_ke": 2.1,
            "etalon_nom": "Top 10 % — PME/ETI Industrielle différenciée (contrats pluriannuels & industrie 4.0)",
            "etalon_scores": [88.0, 90.0, 86.0, 88.0, 88.0],
            "mediane_scores": [58.0, 60.0, 56.0, 62.0, 52.0],
            "modeles_types": [
                {"Modèle type": "Sous-traitant industriel de capacité", "Revenus dominants": "Commandes spot donneurs d'ordres", "Gouvernance": "PME familiale / SAS", "Gearing typique": "0,9x", "Réplicabilité": "Faible pouvoir de prix", "Limite principale": "Dépendance au Top 3 clients & coût énergie/CAPEX"},
                {"Modèle type": "Industriel propriétaire de gamme + services", "Revenus dominants": "Produits propres + maintenance récurrente", "Gouvernance": "SAS + Comité stratégique", "Gearing typique": "1,1x", "Réplicabilité": "Nationale / Export", "Limite principale": "Financement R&D, robotisation et IA industrielle"},
            ],
            "source_stat": "Banque de France (FIBEN ratios sectoriels), INSEE Ésane & Bpifrance Le Lab",
        },
        "Services B2B, Conseil, Ingénierie & Numérique": {
            "naf_defaut": "62.02A",
            "marche_national_me": 48000.0,
            "etp_national_filiere": 520000,
            "unite_tarif": "€ HT / jour facturé (TJM moyen)",
            "tarif_median_fr": 650.0,
            "source_tarif": "Baromètre Numeum / Syntec Conseil & Ingénierie",
            "poids": {"marche": 0.25, "modele": 0.25, "pipeline": 0.20, "financement": 0.10, "ia": 0.20},
            "justification_poids": (
                "Faible besoin de dette matérielle (10 %), mais forte sensibilité à la différenciation (25 %), au modèle de facturation "
                "(25 %), à la récurrence (20 %) et à la disruption des métiers par l'IA (20 %)."
            ),
            "croissance_marche_an_pct": 5.6,
            "ebitda_median_pct": 11.5,
            "gearing_median_x": 0.55,
            "recurrence_mediane_pct": 60.0,
            "concentration_top3_median_pct": 32.0,
            "projet_type_ke": 800.0,
            "autofin_subv_type_ke": 180.0,
            "fp_moyen_ke": 520.0,
            "dette_moyenne_ke": 140.0,
            "intensite_immo": False,
            "exposition_ia_admin_pct": 45.0,
            "exposition_ia_coeur_pct": 55.0,
            "taux_adoption_ia_filiere_pct": 48.0,
            "source_ia_exposition": "OIT (Generative AI and Jobs), DARES, France Stratégie & Numeum",
            "source_ia_adoption": "INSEE TIC Entreprises (Information-Communication), Numeum & Baromètre France Num",
            "cout_form_ia_etp_ke": 2.6,
            "cout_equip_ia_etp_ke": 1.9,
            "etalon_nom": "Top 10 % — Opérateur B2B / SaaS à revenus récurrents (> 75 % MRR) & offre augmentée IA",
            "etalon_scores": [90.0, 91.0, 90.0, 88.0, 94.0],
            "mediane_scores": [63.0, 62.0, 60.0, 64.0, 55.0],
            "modeles_types": [
                {"Modèle type": "Prestation intellectuelle au temps passé (régie)", "Revenus dominants": "Jours/hommes facturés", "Gouvernance": "SAS associés", "Gearing typique": "0,4x", "Réplicabilité": "Linéaire (liée aux recrutements)", "Limite principale": "Pression tarifaire directe liée à l'IA générative"},
                {"Modèle type": "Modèle hybride Conseil + Plateforme / Abonnement", "Revenus dominants": "Forfaits + licences/abonnements récurrents", "Gouvernance": "SAS + Board", "Gearing typique": "0,7x", "Réplicabilité": "Scalabilité élevée", "Limite principale": "Besoin d'investissement immatériel non financé par les banques"},
            ],
            "source_stat": "Numeum, Banque de France FIBEN Services & INSEE",
        },
    },
    "Projets Territoriaux, Santé, Tourisme & Résidentiel Géré": {
        "Santé de proximité, Résidentiel géré (Seniors/Étudiants) & Équipements": {
            "naf_defaut": "87.30A",
            "marche_national_me": 19000.0,
            "etp_national_filiere": 210000,
            "unite_tarif": "€ / mois par résident",
            "tarif_median_fr": 1450.0,
            "source_tarif": "DREES / IEIF Résidences services & habitat géré",
            "poids": {"marche": 0.30, "modele": 0.25, "pipeline": 0.20, "financement": 0.15, "ia": 0.10},
            "justification_poids": (
                "La localisation, la démographie locale et l'accessibilité tarifaire sont déterminantes (Marché 30 %), "
                "épaulées par le modèle d'exploitation (25 %) et la sécurisation des flux/places (20 %)."
            ),
            "croissance_marche_an_pct": 4.4,
            "ebitda_median_pct": 14.0,
            "gearing_median_x": 1.60,
            "recurrence_mediane_pct": 82.0,
            "concentration_top3_median_pct": 25.0,
            "projet_type_ke": 2500.0,
            "autofin_subv_type_ke": 400.0,
            "fp_moyen_ke": 1100.0,
            "dette_moyenne_ke": 900.0,
            "intensite_immo": True,
            "exposition_ia_admin_pct": 28.0,
            "exposition_ia_coeur_pct": 16.0,
            "taux_adoption_ia_filiere_pct": 16.0,
            "source_ia_exposition": "OIT, DARES & DREES (métiers de la santé et du résidentiel géré)",
            "source_ia_adoption": SOURCE_IA_ADOPTION_STD,
            "cout_form_ia_etp_ke": 1.3,
            "cout_equip_ia_etp_ke": 1.2,
            "etalon_nom": "Top 10 % — Montage dissocié Murs (Foncière) / Exploitation à taux d'effort soutenable",
            "etalon_scores": [91.0, 88.0, 90.0, 90.0, 84.0],
            "mediane_scores": [66.0, 61.0, 67.0, 60.0, 52.0],
            "modeles_types": [
                {"Modèle type": "Exploitant locataire (prise à bail commercial BEFA)", "Revenus dominants": "Redevances résidents / tarifs soins", "Gouvernance": "SAS / Association / SISA", "Gearing typique": "0,8x", "Réplicabilité": "Forte si loyer <= taux d'effort normatif", "Limite principale": "Risque d'effet ciseaux loyers indexés vs tarifs"},
                {"Modèle type": "Portage intégré Murs + Fonds (SPV dédiée)", "Revenus dominants": "Exploitation directe + valorisation patrimoniale", "Gouvernance": "SPV Opérateur + Investisseurs (49% CDC)", "Gearing typique": "1,8x", "Réplicabilité": "Ciblée sur emplacements prime/tendus", "Limite principale": "Intensité capitalistique initiale très élevée"},
            ],
            "source_stat": "DREES, IEIF, Charte de l'Expertise Immobilière & Banque des Territoires",
        },
        "Tourisme durable, Culture, Loisirs & Revitalisation territoriale": {
            "naf_defaut": "55.10Z",
            "marche_national_me": 28000.0,
            "etp_national_filiere": 290000,
            "unite_tarif": "€ HT / nuitée ou panier moyen visiteur",
            "tarif_median_fr": 95.0,
            "source_tarif": "Atout France / Insee Tourisme",
            "poids": {"marche": 0.30, "modele": 0.25, "pipeline": 0.15, "financement": 0.20, "ia": 0.10},
            "justification_poids": (
                "L'attractivité touristique/territoriale (30 %), l'équilibre du modèle 4 saisons (25 %) et le financement "
                "des équipements/rénovations (20 %) concentrent 75 % de la décision."
            ),
            "croissance_marche_an_pct": 3.5,
            "ebitda_median_pct": 16.5,
            "gearing_median_x": 1.45,
            "recurrence_mediane_pct": 38.0,
            "concentration_top3_median_pct": 28.0,
            "projet_type_ke": 1800.0,
            "autofin_subv_type_ke": 350.0,
            "fp_moyen_ke": 850.0,
            "dette_moyenne_ke": 650.0,
            "intensite_immo": True,
            "exposition_ia_admin_pct": 34.0,
            "exposition_ia_coeur_pct": 24.0,
            "taux_adoption_ia_filiere_pct": 22.0,
            "source_ia_exposition": SOURCE_IA_EXPOSITION_STD,
            "source_ia_adoption": "INSEE TIC (Hébergement-Restauration), Baromètre France Num & Atout France",
            "cout_form_ia_etp_ke": 1.2,
            "cout_equip_ia_etp_ke": 1.3,
            "etalon_nom": "Top 10 % — Équipement quatre-saisons labellisé (Clef Verte / Décret Tertiaire) multi-clientèles",
            "etalon_scores": [89.0, 88.0, 84.0, 88.0, 86.0],
            "mediane_scores": [62.0, 60.0, 52.0, 58.0, 53.0],
            "modeles_types": [
                {"Modèle type": "Exploitation saisonnière mono-segment", "Revenus dominants": "B2C haute saison uniquement", "Gouvernance": "PME / Régie locale", "Gearing typique": "1,1x", "Réplicabilité": "Limitée par la saisonnalité", "Limite principale": "Creux de trésorerie hivernal et CAPEX rénovation"},
                {"Modèle type": "Concept 4 saisons hybride (Loisirs + Séminaires + Local)", "Revenus dominants": "Mix B2C loisirs + B2B séminaires + F&B", "Gouvernance": "Murs (Foncière) + Contrat management/exploitation", "Gearing typique": "1,6x", "Réplicabilité": "Élevée en territoires patrimoniaux/nature", "Limite principale": "Calibrage FF&E et partage de valeur Murs/Fonds"},
            ],
            "source_stat": "Atout France, Insee Tourisme & Banque des Territoires",
        },
    },
}

PALIERS_SECTORIELS: Dict[str, List[Tuple[str, float]]] = {
    "diff_concurrentielle": [
        ("Niveau 1 (20 pts) — Offre banalisée, guerre des prix frontale, aucune barrière à l'entrée", 20.0),
        ("Niveau 2 (40 pts) — Légère adaptation locale mais forte substituabilité par les concurrents", 40.0),
        ("Niveau 3 (60 pts) — Positionnement clair, bon rapport qualité/prix, notoriété locale établie", 60.0),
        ("Niveau 4 (80 pts) — Avantage comparatif net (agrément ESUS/Qualiopi, label, savoir-faire rare, emplacement clé)", 80.0),
        ("Niveau 5 (95 pts) — Offre référente / quasi-unique sur sa zone avec fortes synergies et barrières à l'entrée", 95.0),
    ],
    "etat_outil_productif": [
        ("Niveau 1 (20 pts) — Outil obsolète / pannes fréquentes / non conforme aux normes actuelles", 20.0),
        ("Niveau 2 (40 pts) — Outil vieillissant nécessitant un renouvellement ou une mise à niveau rapide", 40.0),
        ("Niveau 3 (60 pts) — Outil opérationnel standard avec quelques équipements à moderniser", 60.0),
        ("Niveau 4 (80 pts) — Outil performant, entretenu et dimensionné pour l'activité courante", 80.0),
        ("Niveau 5 (95 pts) — Outil moderne / récent / haute performance offrant une capacité disponible", 95.0),
    ],
    "solidite_pipeline": [
        ("Niveau 1 (20 pts) — Chiffre d'affaires aléatoire sans carnet de commandes ni conventions signées", 20.0),
        ("Niveau 2 (40 pts) — Visibilité < 3 mois, forte dépendance à 1 ou 2 donneurs d'ordres", 40.0),
        ("Niveau 3 (60 pts) — Carnet de commandes / conventions à 6-12 mois, portefeuille diversifié", 60.0),
        ("Niveau 4 (80 pts) — Contrats pluriannuels (CPOM, marchés cadres, abonnements), fidélité élevée", 80.0),
        ("Niveau 5 (95 pts) — Revenus contractualisés à long terme (> 75 % sécurisés) et demande supérieure à l'offre", 95.0),
    ],
    "maturite_filiere": [
        ("Niveau 1 (20 pts) — Filière émergente / fragmentée sans modèle économique stabilisé", 20.0),
        ("Niveau 2 (40 pts) — Modèles dépendants de subventions d'amorçage, forte mortalité à 3 ans", 40.0),
        ("Niveau 3 (60 pts) — Modèles hybrides éprouvés localement, besoin de structuration pour essaimer", 60.0),
        ("Niveau 4 (80 pts) — Filière mûre avec modèles réplicables et co-financeurs identifiés", 80.0),
        ("Niveau 5 (95 pts) — Filière structurée à forte profondeur d'investissement et effet de levier élevé", 95.0),
    ],
    "maturite_ia": [
        ("Niveau 1 (20 pts) — Aucune réflexion IA ; usages non encadrés (risque RGPD / perte de compétitivité)", 20.0),
        ("Niveau 2 (40 pts) — Sensibilisation initiale sans budget formation ni charte d'usage", 40.0),
        ("Niveau 3 (60 pts) — Premiers outils déployés sur les fonctions support avec charte de confidentialité", 60.0),
        ("Niveau 4 (80 pts) — Plan structuré : cartographie des métiers, budget formation/outillage chiffré & IA souveraine", 80.0),
        ("Niveau 5 (95 pts) — Transformation métier exemplaire : offre enrichie par l'IA, équipes formées, conformité AI Act & supervision humaine", 95.0),
    ],
}

SCENARIOS_IA = {
    "Scénario 1 — Prudent (Adoption progressive centrée fonctions support)": {
        "mult_adoption": 0.65,
        "gain_prod_admin_pct": 12.0,
        "gain_prod_coeur_pct": 5.0,
        "desc": "Déploiement ciblé sur la bureautique, les comptes rendus et la gestion administrative, avec maintien intégral des processus métiers actuels.",
    },
    "Scénario 2 — Central / Référence (Transformation équilibrée des métiers)": {
        "mult_adoption": 1.00,
        "gain_prod_admin_pct": 22.0,
        "gain_prod_coeur_pct": 12.0,
        "desc": "Intégration structurée dans les fonctions support et outillage des équipes opérationnelles (préparation pédagogique, suivi usagers, planification), accompagnée d'un plan de formation complet.",
    },
    "Scénario 3 — Accéléré (Refonte profonde de l'offre et des processus par l'IA)": {
        "mult_adoption": 1.35,
        "gain_prod_admin_pct": 32.0,
        "gain_prod_coeur_pct": 20.0,
        "desc": "Automatisation avancée des tâches répétitives et création de nouveaux services augmentés, exigeant un investissement soutenu en compétences, cybersécurité et gouvernance AI Act.",
    },
}

TABLE_SEUILS_CIBLE = [
    {"Tranche (/100)": "Moins de 48 / 100", "Orientation Cible": "Défavorable / Risque critique", "Lecture": "Marché saturé, modèle déficitaire, fuite en avant sur outil obsolète ou impasse financière."},
    {"Tranche (/100)": "De 48 à 64,9 / 100", "Orientation Cible": "Vigilance / À restructurer", "Lecture": "Potentiel réel mais points de blocage à lever. Plafond à 59/100 en cas de Red Flag."},
    {"Tranche (/100)": "À partir de 65 / 100", "Orientation Cible": "Positif (ou Positif sous condition)", "Lecture": "Fondamentaux de marché, outil productif, structuration financière et IA validés."},
    {"Tranche (/100)": "90 / 100 et plus", "Orientation Cible": "Référence Sectorielle (Top 10 %)", "Lecture": "Acteur leader résilient combinant avantage comparatif fort, outil à niveau et anticipation IA."},
]

TABLE_SEUILS_FILIERE = [
    {"Tranche (/100)": "Moins de 48 / 100", "Doctrine Filière": "Filière non mûre (soutien ingénierie/subvention)", "Lecture": "Modèles économiques non stabilisés : privilégier l'amorçage public avant le capital."},
    {"Tranche (/100)": "De 48 à 64,9 / 100", "Doctrine Filière": "Filière en structuration (intervention sélective)", "Lecture": "Intervention ciblée sur les modèles les plus robustes via quasi-fonds propres encadrés."},
    {"Tranche (/100)": "À partir de 65 / 100", "Doctrine Filière": "Filière prioritaire (thèse d'investissement validée)", "Lecture": "Profondeur de marché, modèles réplicables et besoin de haut de bilan clairement objectivés."},
    {"Tranche (/100)": "85 / 100 et plus", "Doctrine Filière": "Filière stratégique à fort effet de levier", "Lecture": "Forte réplicabilité territoriale et effet d'entraînement élevé en pari-passu."},
]

TABLE_FORMULES_CALCUL = [
    {
        "Bloc": "1. Marché (TAM / SAM)",
        "Indicateur": "TAM zone & SAM adressable",
        "Formule exacte": "TAM = Marché national × Poids PIB/démog. région × k_échelle (0,25 / 0,45 / 1,00) ; SAM = TAM × k_créneau (8 % / 20 % / 38 % / 65 %)",
        "Règle / Seuil": "PdM cible = CA visé / SAM. Malus réalisme : -8 pt si PdM > 25 %, -18 pt si PdM > 35 % (neutralisé en cas de projet de renouvellement d'outil).",
    },
    {
        "Bloc": "2. Modèle & Outil productif",
        "Indicateur": "Usure outil & Cohérence investissement",
        "Formule exacte": "Taux d'usure = Amortissements cumulés / Immobilisations brutes ; Score Modèle = 65 % Rentabilité/Prix + 35 % État outil - Malus usure",
        "Règle / Seuil": "Red Flag 'Fuite en avant' si conquête commerciale visée avec usure >= 70 % (ou outil N1/N2) et part CAPEX renouvellement < 30 %.",
    },
    {
        "Bloc": "3. Financement (Mode Cible)",
        "Indicateur": "Gap non servi & Gearing post-opération",
        "Formule exacte": "Gap non servi = max(0, CAPEX + BFR/Immat. - Autofin./Subv. - Dette bancaire) ; Gearing = (Dette T0 + Nouvelle dette) / (FP T0 + Ticket CDC + Co-inv.)",
        "Règle / Seuil": "Plafonds prudentiels de Gearing par gabarit : 0,8x (amorçage), 1,3x (développement), 1,8x (opérateur structurant).",
    },
    {
        "Bloc": "3 bis. Financement (Mode Filière)",
        "Indicateur": "Besoin a priori (Bilanciel), Pondération & Véhicules",
        "Formule exacte": "Cap. bancaire = max(0, FP moy. × Gearing - Dette moy.) ; Besoin a priori = max(50, Projet type - Autofin./Subv. - Cap. bancaire) ; Besoin retenu = Besoin a priori × (1 + Pondération %)",
        "Règle / Seuil": "Véhicules recommandés automatiquement selon statut dominant (ESS/Privé), intensité immobilière (Foncière) et niveau de gearing/EBITDA.",
    },
    {
        "Bloc": "4. Prospective IA (3-5 ans)",
        "Indicateur": "ETP exposés, Budgets & Maturité IA",
        "Formule exacte": "ETP exposés = ETP × min(0,95, (p_admin + 0,75 × p_coeur) × m_scénario) ; Budget IA = ETP exposés × (coût formation + coût équipement) ; Mode Filière : Niveau IA dérivé du taux d'adoption (%)",
        "Règle / Seuil": "Taux adoption filière -> <10% (20 pts), 10-19% (40 pts), 20-34% (60 pts), 35-54% (80 pts), >=55% (95 pts). Bonus +10 pts si cadre IA souveraine/AI Act.",
    },
    {
        "Bloc": "5. Scoring & Verrou",
        "Indicateur": "Note globale pondérée (/100)",
        "Formule exacte": "Score final = Somme(w_i × Axe_i) - (10 × nb Red Flags) - min(10, 2 × nb Vigilances) - (4 si sources non vérifiées)",
        "Règle / Seuil": "Seuil Positif >= 65/100. Verrou de sécurité : note plafonnée à 59/100 dès qu'un Red Flag bloquant est détecté.",
    },
]

TABLE_SOURCES_STATISTIQUES = [
    {
        "Bloc de données": "Recensement d'acteurs (Étape B)",
        "Sources publiques de référence": "API Recherche d'Entreprises (État / DINUM) : Base Sirene INSEE, Registre ESS, Liste Qualiopi & SIAE",
        "Statut méthodologique & Clause de transparence": "Donnée officielle en temps réel. En cas de limitation temporaire d'API (HTTP 429), le panel de repli est marqué [Profil type INSEE] et doit être complété par un export terrain/Sirene en mission réelle.",
    },
    {
        "Bloc de données": "Clés de répartition régionale",
        "Sources publiques de référence": "INSEE — Comptes régionaux (PIB régional & démographie, 18 régions Métropole et DROM)",
        "Statut méthodologique & Clause de transparence": "Clé macro-économique officielle pour territorialiser les tailles de marché nationales.",
    },
    {
        "Bloc de données": "Ratios sectoriels & Bilan moyen (Source n° 2)",
        "Sources publiques de référence": "Banque de France (FIBEN), INSEE (Ésane), DARES (IAE/Formation), DREES (Médico-social), France Compétences, CNAF, ESS France, France Tiers-Lieux, Atout France",
        "Statut méthodologique & Clause de transparence": "Ordres de grandeur médians de cadrage servant au calcul a priori du besoin non servi, pondérable selon le benchmark terrain.",
    },
    {
        "Bloc de données": "Exposition des métiers & Coûts IA (Partie haute)",
        "Sources publiques de référence": "OIT (Generative AI and Jobs), DARES & France Stratégie (exposition des métiers à l'IA générative), barèmes OPCO",
        "Statut méthodologique & Clause de transparence": "Hypothèses paramétriques de simulation sur 3 scénarios (Prudent, Central, Accéléré), intégralement modifiables et documentées dans l'Excel ouvert.",
    },
    {
        "Bloc de données": "Taux d'adoption IA par filière (Maturité Mode 2)",
        "Sources publiques de référence": "INSEE (Enquête TIC Entreprises), Baromètre France Num & Bpifrance Le Lab",
        "Statut méthodologique & Clause de transparence": "Objectivation du niveau de maturité IA de la filière en Mode 2, ajustable par l'analyste selon les retours du benchmark.",
    },
]

LEXIQUE_SECTORIEL: List[Tuple[str, str, str]] = [
    (
        "Mode 1 (Entité Cible) vs Mode 2 (Étude Stratégique de Filière)",
        "Le Mode 1 (BDC 1 & 2 / Conseil privé) audite une structure précise avant prise de participation ou financement (CA, tarifs, outil productif, Top 3 clients, gearing). Le Mode 2 (BDC 3) analyse une filière entière sans cible unique pour bâtir une thèse d'investissement (modèles types, equity gap agrégé en M€, prospective emplois IA).",
        "À retenir : les deux modes partagent les mêmes bases statistiques françaises mais adaptent intégralement leurs indicateurs et leurs livrables.",
    ),
    (
        "Recommandation automatique des véhicules financiers (Mode 2)",
        "Croise le statut juridique dominant du secteur (ESS/associatif/SCIC vs sociétés commerciales), l'intensité immobilière (dissociation Murs/Exploitation en Foncière) et la capacité d'endettement (gearing / EBITDA) pour préconiser les instruments adaptés.",
        "À retenir : la recommandation automatique est explicite et peut être affinée et commentée librement par l'analyste.",
    ),
    (
        "Objectivation de la maturité IA par taux d'adoption (Mode 2)",
        "En Mode Filière, la maturité IA est dérivée du taux d'adoption réel observé dans le secteur (enquêtes INSEE TIC, France Num, Bpifrance Le Lab) et complétée par le cadre de souveraineté / AI Act.",
        "À retenir : les sources d'exposition (OIT / DARES / France Stratégie) et d'adoption (INSEE TIC / France Num) figurent dans tous les comptes rendus.",
    ),
    (
        "Besoin moyen non servi a priori (Approche bilancielle) & Pondération Benchmark",
        "En Mode 2, l'outil estime d'abord un besoin non servi a priori à partir du bilan moyen sectoriel (Projet type - Autofinancement/Subventions - Capacité bancaire résiduelle liée au gearing), puis vous appliquez un coefficient de pondération (-50 % à +50 %) issu de votre benchmark terrain.",
        "À retenir : cette double étape rend le chiffrage de l'Equity Gap traçable et défendable devant le comité d'engagement.",
    ),
]


# =============================================================================
# STYLE & BANDEAU BLEU SÉRIE ARCHÉTYPE
# =============================================================================
def inject_archetype_styles() -> None:
    st.markdown(
        """
        <style>
          .arch-banner {
            background: linear-gradient(135deg, #172554 0%, #1e3a8a 60%, #1d4ed8 100%);
            color: #ffffff;
            padding: 20px 26px;
            border-radius: 12px;
            border-left: 6px solid #f59e0b;
            box-shadow: 0 4px 14px rgba(15, 23, 42, 0.12);
            margin-bottom: 18px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 18px;
            flex-wrap: wrap;
          }
          .arch-kicker {
            font-size: 11px;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: #fde68a;
            margin-bottom: 4px;
          }
          .arch-title {
            font-size: 24px;
            font-weight: 800;
            color: #ffffff;
            margin: 0 0 6px 0;
            line-height: 1.2;
          }
          .arch-sub {
            font-size: 13px;
            color: #dbeafe;
            margin: 0;
            line-height: 1.45;
          }
          .arch-kpi-box {
            background: rgba(255, 255, 255, 0.10);
            border: 1px solid rgba(191, 219, 254, 0.30);
            border-radius: 10px;
            padding: 12px 18px;
            text-align: right;
            min-width: 265px;
          }
          .arch-score {
            font-size: 26px;
            font-weight: 800;
            color: #ffffff;
            line-height: 1.1;
          }
          .arch-delta {
            font-size: 12px;
            color: #bfdbfe;
            margin-top: 3px;
          }
          .arch-badge {
            display: inline-block;
            margin-top: 6px;
            padding: 3px 10px;
            border-radius: 999px;
            font-size: 11.5px;
            font-weight: 700;
            background: #ecfdf5;
            color: #065f46;
          }
          .arch-badge-warn {
            background: #fffbeb;
            color: #92400e;
          }
          .arch-badge-ko {
            background: #fef2f2;
            color: #991b1b;
          }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_archetype_banner(
    titre: str,
    sous_titre: str,
    score: Optional[float] = None,
    info_ligne: Optional[str] = None,
    statut: Optional[str] = None,
) -> None:
    t_esc = html.escape(titre)
    st_esc = html.escape(sous_titre)
    kicker_esc = html.escape(f"{SURTITRE_SERIE} — {NOM_SOLUTION.upper()}")

    right_html = ""
    if score is not None and statut is not None:
        st_clean = html.escape(statut)
        badge_cls = "arch-badge"
        if "Vigilance" in statut or "condition" in statut or "structuration" in statut:
            badge_cls = "arch-badge arch-badge-warn"
        elif "Défavorable" in statut or "critique" in statut or "non mûre" in statut:
            badge_cls = "arch-badge arch-badge-ko"
        info_esc = html.escape(info_ligne or "")
        right_html = (
            f"<div class='arch-kpi-box'>"
            f"<div class='arch-score'>{score:.1f} <span style='font-size:15px;font-weight:600;color:#bfdbfe;'>/ 100</span></div>"
            f"<div class='arch-delta'>{info_esc}</div>"
            f"<div class='{badge_cls}'>{st_clean}</div>"
            f"</div>"
        )

    st.markdown(
        f"<div class='arch-banner'>"
        f"<div style='flex:1;min-width:280px;'>"
        f"<div class='arch-kicker'>{kicker_esc}</div>"
        f"<div class='arch-title'>{t_esc}</div>"
        f"<div class='arch-sub'>{st_esc}</div>"
        f"</div>"
        f"{right_html}"
        f"</div>",
        unsafe_allow_html=True,
    )


# =============================================================================
# UTILITAIRES, RECOMMANDATION VÉHICULES, OPEN DATA & SUPABASE
# =============================================================================
def s_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None:
            return default
        f = float(val)
        return default if pd.isna(f) else f
    except Exception:
        return default


def s_int(val: Any, default: int = 1) -> int:
    try:
        if val is None:
            return default
        return int(float(val))
    except Exception:
        return default


def get_secret_or_env(key: str) -> str:
    try:
        if key in st.secrets and st.secrets[key]:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return os.environ.get(key, "").strip()


@st.cache_resource
def init_supabase_client() -> Optional[Any]:
    url = get_secret_or_env("SUPABASE_URL")
    key = get_secret_or_env("SUPABASE_KEY")
    if not url or not key or create_client is None:
        return None
    try:
        return create_client(url, key)
    except Exception:
        return None


def palier_pts(cle: str, idx: int) -> float:
    lst = PALIERS_SECTORIELS[cle]
    i_c = max(0, min(len(lst) - 1, int(idx)))
    return float(lst[i_c][1])


def maturite_ia_depuis_adoption(taux_pct: float) -> Tuple[int, str, float]:
    if taux_pct < 10.0:
        return 0, "Niveau 1 — Adoption embryonnaire (< 10 %)", 20.0
    if taux_pct < 20.0:
        return 1, "Niveau 2 — Adoption émergente (10 à 19 %)", 40.0
    if taux_pct < 35.0:
        return 2, "Niveau 3 — Adoption intermédiaire (20 à 34 %)", 60.0
    if taux_pct < 55.0:
        return 3, "Niveau 4 — Adoption avancée (35 à 54 %)", 80.0
    return 4, "Niveau 5 — Adoption généralisée (>= 55 %)", 95.0


def recommander_vehicules_filiere(
    famille: str,
    s_meta: Dict[str, Any],
    gearing_soutenable_x: float,
) -> Tuple[List[str], str]:
    """Détermine automatiquement les véhicules financiers recommandés pour une filière et explique la règle."""
    recos: List[str] = []
    raisons: List[str] = []
    est_ess = "ESS" in famille
    immo = bool(s_meta.get("intensite_immo", False))
    ebitda = float(s_meta.get("ebitda_median_pct", 8.0))

    if immo:
        recos.append(VEHICULES_FILIERE[2])
        raisons.append("Forte intensité immobilière : dissociation Murs (Foncière) / Exploitation pour éviter d'alourdir le bilan des opérateurs.")

    if est_ess:
        recos.append(VEHICULES_FILIERE[1])
        raisons.append("Prédominance de statuts associatifs et coopératifs (SCIC/SCOP) : les titres associatifs et participatifs renforcent le haut de bilan sans diluer la gouvernance.")
        if not immo or ebitda >= 7.0:
            recos.append(VEHICULES_FILIERE[0])
            raisons.append("Fonds propres en pari-passu adaptés aux filiales commerciales (SAS ESUS) et réseaux en changement d'échelle.")
    else:
        recos.append(VEHICULES_FILIERE[0])
        raisons.append("Statuts capitalistiques (SAS/SA/SPV) permettant une entrée au capital en pari-passu avec perspective de liquidité.")
        if ebitda >= 9.0 and gearing_soutenable_x >= 0.8:
            recos.append(VEHICULES_FILIERE[3])
            raisons.append(f"Rentabilité brute médiane solide ({ebitda:.1f} %) et gearing soutenable ({gearing_soutenable_x:.2f}x) autorisant un complément en prêts subordonnés / CCA.")
        else:
            recos.append(VEHICULES_FILIERE[1])
            raisons.append("Quasi-fonds propres (OC / titres participatifs) recommandés pour sécuriser le haut de bilan sans surendetter la structure.")

    # Dédoublonnage en gardant l'ordre
    recos_uniques = list(dict.fromkeys(recos))
    return recos_uniques, " ".join(raisons)


def normaliser_poids(raw_p: Dict[str, Any], defaut_p: Dict[str, float]) -> Dict[str, float]:
    cles = ["marche", "modele", "pipeline", "financement", "ia"]
    vals = [max(0.0, s_float(raw_p.get(k), defaut_p[k])) for k in cles]
    somme = sum(vals)
    if somme <= 0.0:
        return dict(defaut_p)
    return {k: round(vals[i] / somme, 4) for i, k in enumerate(cles)}


TRANCHES_EFFECTIFS_INSEE = {
    "00": "0 salarié",
    "01": "1 à 2 sal.",
    "02": "3 à 5 sal.",
    "03": "6 à 9 sal.",
    "11": "10 à 19 sal.",
    "12": "20 à 49 sal.",
    "21": "50 à 99 sal.",
    "22": "100 à 199 sal.",
    "31": "200 à 249 sal.",
    "32": "250 à 499 sal.",
    "41": "500 à 999 sal.",
    "42": "1 000+ sal.",
}


def generer_panel_secours_sectoriel(
    secteur: str,
    code_naf: str,
    departement: str,
    region: str,
    filtre_ess: bool,
) -> Tuple[List[Dict[str, Any]], int]:
    dep_txt = departement.strip() or "00"
    poids_reg = POIDS_REGIONS_INSEE.get(region, 0.05)
    est_total = max(6, int(round(380 * poids_reg * (0.45 if dep_txt != "00" else 1.0))))
    est_form = "Oui" if "85." in code_naf or "Formation" in secteur else "Non"
    est_siae = "Oui" if "Inclusion" in secteur else "Non"
    ess_val = "Oui" if filtre_ess or "ESS" in secteur or "Inclusion" in secteur else "Mixte"

    profils = [
        ("Opérateur Régional Référent — " + secteur.split(" (")[0], "50 à 99 sal.", ess_val),
        ("Structure Territoriale Établie #1", "20 à 49 sal.", ess_val),
        ("Pôle Coopératif / Associatif Local", "10 à 19 sal.", "Oui"),
        ("Opérateur Spécialisé Bassin d'Emploi", "10 à 19 sal.", ess_val),
        ("Structure de Proximité #2", "6 à 9 sal.", ess_val),
    ]
    lignes = []
    for idx_p, (nom_p, eff_p, ess_p) in enumerate(profils, start=1):
        lignes.append({
            "Dénomination": f"[Profil type INSEE] {nom_p}",
            "SIREN": f"Simulé-{dep_txt}{idx_p:02d}",
            "Code NAF": code_naf,
            "Commune": f"Dépt. {dep_txt} ({region})",
            "Effectif INSEE": eff_p,
            "ESS": ess_p,
            "Organisme Formation": est_form,
            "Qualiopi": est_form,
            "SIAE / Insertion": est_siae,
        })
    return lignes, est_total


@st.cache_data(ttl=3600, show_spinner=False)
def requete_api_entreprises_cachee(
    code_naf: str,
    departement: str,
    mot_cle: str,
    filtre_ess: bool,
    nb_max: int = 20,
) -> Tuple[List[Dict[str, Any]], int, str]:
    params: Dict[str, Any] = {
        "etat_administratif": "A",
        "per_page": min(25, max(5, int(nb_max))),
        "page": 1,
    }
    naf_clean = str(code_naf).strip().upper()
    if naf_clean:
        params["activite_principale"] = naf_clean
    dep_clean = str(departement).strip()
    if dep_clean:
        params["departement"] = dep_clean
    if mot_cle.strip():
        params["q"] = mot_cle.strip()
    if filtre_ess:
        params["est_ess"] = "true"

    url = "https://recherche-entreprises.api.gouv.fr/search?" + urllib.parse.urlencode(params)
    derniere_err = ""
    for tentative in range(3):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 ArchetypeSectoriel-Analytics/2.6", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            total_trouve = int(data.get("total_results", 0))
            results = data.get("results", [])
            lignes: List[Dict[str, Any]] = []
            for item in results:
                siege = item.get("siege", {}) or {}
                compl = item.get("complements", {}) or {}
                tr_code = str(item.get("tranche_effectif_salarie") or "")
                lignes.append({
                    "Dénomination": str(item.get("nom_complet") or "N/R"),
                    "SIREN": str(item.get("siren") or ""),
                    "Code NAF": str(item.get("activite_principale") or ""),
                    "Commune": f"{siege.get('code_postal', '')} {siege.get('libelle_commune', '')}".strip(),
                    "Effectif INSEE": TRANCHES_EFFECTIFS_INSEE.get(tr_code, "Non renseigné"),
                    "ESS": "Oui" if compl.get("est_ess") else "Non",
                    "Organisme Formation": "Oui" if compl.get("est_organisme_formation") else "Non",
                    "Qualiopi": "Oui" if compl.get("est_qualiopi") else "Non",
                    "SIAE / Insertion": "Oui" if compl.get("est_siae") else "Non",
                })
            return lignes, total_trouve, ""
        except urllib.error.HTTPError as he:
            derniere_err = f"HTTP {he.code}"
            if he.code == 429 and tentative < 2:
                time.sleep(1.2 * (tentative + 1))
                continue
            break
        except Exception as exc:
            derniere_err = str(exc)
            break
    return [], 0, derniere_err


def calculer_tam_sam_auto(secteur_meta: Dict[str, Any], region: str, cle_zone: str, cle_creneau: str) -> Tuple[float, float]:
    marche_nat = float(secteur_meta.get("marche_national_me", 10000.0))
    poids_reg = float(POIDS_REGIONS_INSEE.get(region, 0.05))
    coef_zone = float(ECHELLES_ZONE_GEO.get(cle_zone, (0.45, ""))[0])
    coef_creneau = float(CRENEAUX_OFFRE_SAM.get(cle_creneau, (0.20, ""))[0])
    tam_me = round(max(1.0, marche_nat * poids_reg * coef_zone), 1)
    sam_me = round(max(0.3, tam_me * coef_creneau), 1)
    return tam_me, sam_me


def est_mode_filiere(d: Dict[str, Any]) -> bool:
    return str(d.get("perimetre_etude", "")).startswith("2.")


def sanitize_etude(raw: Dict[str, Any], idx: int = 1) -> Dict[str, Any]:
    d = dict(raw) if isinstance(raw, dict) else {}
    d["id"] = str(d.get("id", f"sect-{idx}"))
    d["nom_etude"] = str(d.get("nom_etude", f"Étude sectorielle {idx}"))

    if d.get("perimetre_etude") not in PERIMETRES_ETUDE:
        d["perimetre_etude"] = PERIMETRES_ETUDE[0]

    familles = list(SECTEURS_REFERENTIEL.keys())
    if d.get("famille_cible") not in familles:
        d["famille_cible"] = familles[0]
    sec_map = SECTEURS_REFERENTIEL[d["famille_cible"]]
    secteurs = list(sec_map.keys())
    if d.get("secteur") not in secteurs:
        d["secteur"] = secteurs[0]
    s_meta = sec_map[d["secteur"]]

    if d.get("type_mission") not in TYPES_MISSION:
        d["type_mission"] = TYPES_MISSION[2] if est_mode_filiere(d) else TYPES_MISSION[1]

    tailles = list(GABARITS_CIBLE.keys())
    if d.get("gabarit") not in tailles:
        d["gabarit"] = tailles[1]

    if d.get("region") not in REGIONS_FRANCE:
        d["region"] = "Bretagne"

    zones_k = list(ECHELLES_ZONE_GEO.keys())
    if d.get("echelle_zone") not in zones_k:
        d["echelle_zone"] = zones_k[2] if est_mode_filiere(d) else zones_k[1]
    cren_k = list(CRENEAUX_OFFRE_SAM.keys())
    if d.get("creneau_sam") not in cren_k:
        d["creneau_sam"] = cren_k[2] if est_mode_filiere(d) else cren_k[1]

    d.setdefault("departement_code", "35")
    d.setdefault("zone_chalandise", "Bretagne (35/22/29/56)")
    d.setdefault("code_naf", s_meta["naf_defaut"])
    d["horizon_ans"] = max(3, min(10, s_int(d.get("horizon_ans"), 5)))
    d["preuves_terrain_ok"] = bool(d.get("preuves_terrain_ok", True))

    d["poids_personnalises"] = bool(d.get("poids_personnalises", False))
    d["poids_custom"] = normaliser_poids(d.get("poids_custom", {}), s_meta["poids"])
    d.setdefault("motif_poids_custom", "")

    tam_def, sam_def = calculer_tam_sam_auto(s_meta, d["region"], d["echelle_zone"], d["creneau_sam"])
    d["tam_zone_me"] = s_float(d.get("tam_zone_me"), tam_def)
    d["sam_adressable_me"] = s_float(d.get("sam_adressable_me"), sam_def)
    d["croissance_marche_locale_pct"] = s_float(d.get("croissance_marche_locale_pct"), float(s_meta["croissance_marche_an_pct"]))
    d["nb_concurrents_directs"] = max(0, s_int(d.get("nb_concurrents_directs"), 12))
    if not isinstance(d.get("echantillon_acteurs"), list):
        d["echantillon_acteurs"] = []
    d["total_open_data_zone"] = s_int(d.get("total_open_data_zone"), 0)
    d.setdefault("commentaire_marche", "")

    # Mode 1 (Cible)
    d["ca_actuel_ke"] = s_float(d.get("ca_actuel_ke"), 1250.0)
    d["ca_cible_horizon_ke"] = s_float(d.get("ca_cible_horizon_ke"), 2100.0)
    tar_med = float(s_meta["tarif_median_fr"])
    d["tarif_concurrent_ref"] = s_float(d.get("tarif_concurrent_ref"), tar_med)
    d["tarif_client_unitaire"] = s_float(d.get("tarif_client_unitaire"), tar_med)
    d["palier_diff_idx"] = max(0, min(4, s_int(d.get("palier_diff_idx"), 3)))

    if d.get("nature_investissement") not in NATURES_INVESTISSEMENT:
        d["nature_investissement"] = NATURES_INVESTISSEMENT[0]
    d["taux_usure_outil_pct"] = s_float(d.get("taux_usure_outil_pct"), 58.0)
    d["part_capex_renouvellement_pct"] = s_float(d.get("part_capex_renouvellement_pct"), 35.0)
    d["palier_outil_idx"] = max(0, min(4, s_int(d.get("palier_outil_idx"), 2)))
    d["ebitda_cible_pct"] = s_float(d.get("ebitda_cible_pct"), float(s_meta["ebitda_median_pct"]) + 1.0)
    d["part_revenus_recurrents_pct"] = s_float(d.get("part_revenus_recurrents_pct"), float(s_meta["recurrence_mediane_pct"]))
    d["concentration_top3_pct"] = s_float(d.get("concentration_top3_pct"), float(s_meta["concentration_top3_median_pct"]) - 4.0)
    d["palier_pipeline_idx"] = max(0, min(4, s_int(d.get("palier_pipeline_idx"), 3)))

    d["besoin_capex_corporel_ke"] = s_float(d.get("besoin_capex_corporel_ke"), 420.0)
    d["besoin_bfr_immat_montee_ke"] = s_float(d.get("besoin_bfr_immat_montee_ke"), 330.0)
    d["apport_autofin_subv_ke"] = s_float(d.get("apport_autofin_subv_ke"), 150.0)
    d["fonds_propres_existants_ke"] = s_float(d.get("fonds_propres_existants_ke"), 240.0)
    d["dette_existante_ke"] = s_float(d.get("dette_existante_ke"), 140.0)
    d["dette_bancaire_accordee_ke"] = s_float(d.get("dette_bancaire_accordee_ke"), 180.0)
    d["ticket_cdc_envisage_ke"] = s_float(d.get("ticket_cdc_envisage_ke"), 250.0)
    d["co_investisseur_pari_passu_ke"] = s_float(d.get("co_investisseur_pari_passu_ke"), 250.0)
    d.setdefault("commentaire_financement", "")

    # Mode 2 (Filière)
    d["palier_maturite_filiere_idx"] = max(0, min(4, s_int(d.get("palier_maturite_filiere_idx"), 3)))
    d["nb_structures_financables_filiere"] = max(1, s_int(d.get("nb_structures_financables_filiere"), 35))
    d["part_cible_cdc_filiere_pct"] = s_float(d.get("part_cible_cdc_filiere_pct"), 35.0)
    d["gearing_soutenable_filiere_x"] = s_float(d.get("gearing_soutenable_filiere_x"), float(s_meta["gearing_median_x"]))

    d["filiere_projet_type_ke"] = s_float(d.get("filiere_projet_type_ke"), float(s_meta["projet_type_ke"]))
    d["filiere_autofin_subv_ke"] = s_float(d.get("filiere_autofin_subv_ke"), float(s_meta["autofin_subv_type_ke"]))
    d["filiere_fp_moyen_ke"] = s_float(d.get("filiere_fp_moyen_ke"), float(s_meta["fp_moyen_ke"]))
    d["filiere_dette_moyenne_ke"] = s_float(d.get("filiere_dette_moyenne_ke"), float(s_meta["dette_moyenne_ke"]))
    d["filiere_ponderation_bench_pct"] = s_float(d.get("filiere_ponderation_bench_pct"), 0.0)
    d.setdefault("motif_ponderation_bench", "")

    veh_auto, _ = recommander_vehicules_filiere(d["famille_cible"], s_meta, d["gearing_soutenable_filiere_x"])
    if not isinstance(d.get("vehicules_recommandes"), list) or not d["vehicules_recommandes"]:
        d["vehicules_recommandes"] = veh_auto
    d.setdefault("commentaire_vehicules", "")

    etp_fil_def = max(200, int(round(s_meta.get("etp_national_filiere", 100000) * POIDS_REGIONS_INSEE.get(d["region"], 0.05))))
    d["etp_totaux_filiere"] = max(10, s_int(d.get("etp_totaux_filiere"), etp_fil_def))

    # IA
    d["etp_totaux"] = s_float(d.get("etp_totaux"), 32.0)
    d["masse_salariale_ke_an"] = s_float(d.get("masse_salariale_ke_an"), 1150.0)
    d["part_etp_admin_support_pct"] = s_float(d.get("part_etp_admin_support_pct"), float(s_meta["exposition_ia_admin_pct"]))
    d["part_etp_coeur_transformable_pct"] = s_float(d.get("part_etp_coeur_transformable_pct"), float(s_meta["exposition_ia_coeur_pct"]))
    d["taux_adoption_ia_filiere_pct"] = s_float(d.get("taux_adoption_ia_filiere_pct"), float(s_meta["taux_adoption_ia_filiere_pct"]))
    scen_keys = list(SCENARIOS_IA.keys())
    if d.get("scenario_ia") not in scen_keys:
        d["scenario_ia"] = scen_keys[1]
    d["palier_ia_idx"] = max(0, min(4, s_int(d.get("palier_ia_idx"), 2)))
    d["ia_souveraine_conformite_ok"] = bool(d.get("ia_souveraine_conformite_ok", True))
    d.setdefault("commentaire_ia", "")

    d.setdefault("diagnostic_editable", "")
    d.setdefault("recommandations_editables", "")
    d.setdefault("avis_editable", "")
    return d


def default_etudes_sectorielles() -> List[Dict[str, Any]]:
    fams = list(SECTEURS_REFERENTIEL.keys())
    tailles = list(GABARITS_CIBLE.keys())
    raw_list = [
        {
            "id": "sect-filiere-formation",
            "nom_etude": "[FILIÈRE BDC 3] Formation Professionnelle & Métiers Industriels — Hauts-de-France",
            "perimetre_etude": PERIMETRES_ETUDE[1],
            "famille_cible": fams[0],
            "secteur": "Formation professionnelle & Compétences",
            "type_mission": TYPES_MISSION[2],
            "gabarit": tailles[1],
            "region": "Hauts-de-France",
            "departement_code": "59",
            "zone_chalandise": "Région Hauts-de-France (59/62/80/60/02)",
            "code_naf": "85.59A",
            "tam_zone_me": 1824.0,
            "sam_adressable_me": 365.0,
            "palier_maturite_filiere_idx": 3,
            "nb_structures_financables_filiere": 40,
            "part_cible_cdc_filiere_pct": 35.0,
            "gearing_soutenable_filiere_x": 0.85,
            "filiere_ponderation_bench_pct": 0.0,
            "etp_totaux_filiere": 14800,
            "taux_adoption_ia_filiere_pct": 32.0,
            "commentaire_marche": "Forte tension sur les compétences industrielles décarbonées ; consolidation en cours des petits organismes.",
            "commentaire_financement": "Déficit structurel de haut de bilan pour les plateaux techniques et la digitalisation pédagogique (non financés par les banques).",
            "commentaire_ia": "Transformation profonde de l'ingénierie pédagogique : nécessité d'un plan régional de reskilling des formateurs.",
        },
        {
            "id": "sect-cible-siae",
            "nom_etude": "[CIBLE BDC 2] Plateforme Territoriale Réemploi Bâtiment & SIAE",
            "perimetre_etude": PERIMETRES_ETUDE[0],
            "famille_cible": fams[0],
            "secteur": "Inclusion dans l'emploi (SIAE, EA, ESAT, STPA)",
            "type_mission": TYPES_MISSION[1],
            "gabarit": tailles[0],
            "region": "Nouvelle-Aquitaine",
            "departement_code": "33",
            "zone_chalandise": "Métropole Bordelaise & Gironde (33)",
            "code_naf": "88.99B",
            "tam_zone_me": 196.0,
            "sam_adressable_me": 39.2,
            "ca_actuel_ke": 680.0,
            "ca_cible_horizon_ke": 1350.0,
            "nb_concurrents_directs": 5,
            "tarif_concurrent_ref": 24.0,
            "tarif_client_unitaire": 22.0,
            "palier_diff_idx": 3,
            "nature_investissement": NATURES_INVESTISSEMENT[0],
            "taux_usure_outil_pct": 48.0,
            "part_capex_renouvellement_pct": 25.0,
            "palier_outil_idx": 3,
            "ebitda_cible_pct": 6.5,
            "part_revenus_recurrents_pct": 68.0,
            "concentration_top3_pct": 34.0,
            "palier_pipeline_idx": 3,
            "besoin_capex_corporel_ke": 320.0,
            "besoin_bfr_immat_montee_ke": 260.0,
            "apport_autofin_subv_ke": 130.0,
            "fonds_propres_existants_ke": 110.0,
            "dette_existante_ke": 50.0,
            "dette_bancaire_accordee_ke": 100.0,
            "ticket_cdc_envisage_ke": 200.0,
            "co_investisseur_pari_passu_ke": 150.0,
            "etp_totaux": 24.0,
            "masse_salariale_ke_an": 690.0,
            "palier_ia_idx": 2,
        },
        {
            "id": "sect-cible-pme",
            "nom_etude": "[CIBLE PRIVÉE] SAS Ouest Automatisation (Modernisation Outil)",
            "perimetre_etude": PERIMETRES_ETUDE[0],
            "famille_cible": fams[1],
            "secteur": "Industrie, Production, Agroalimentaire & Logistique",
            "type_mission": TYPES_MISSION[3],
            "gabarit": tailles[1],
            "region": "Pays de la Loire",
            "departement_code": "44",
            "zone_chalandise": "Grand Ouest (44, 35, 49, 85)",
            "code_naf": "25.11Z",
            "tam_zone_me": 1638.0,
            "sam_adressable_me": 327.0,
            "ca_actuel_ke": 4200.0,
            "ca_cible_horizon_ke": 6000.0,
            "nb_concurrents_directs": 14,
            "tarif_concurrent_ref": 68.0,
            "tarif_client_unitaire": 71.0,
            "palier_diff_idx": 3,
            "nature_investissement": NATURES_INVESTISSEMENT[1],
            "taux_usure_outil_pct": 74.0,
            "part_capex_renouvellement_pct": 75.0,
            "palier_outil_idx": 2,
            "ebitda_cible_pct": 11.2,
            "part_revenus_recurrents_pct": 54.0,
            "concentration_top3_pct": 31.0,
            "palier_pipeline_idx": 3,
            "besoin_capex_corporel_ke": 900.0,
            "besoin_bfr_immat_montee_ke": 350.0,
            "apport_autofin_subv_ke": 350.0,
            "fonds_propres_existants_ke": 1100.0,
            "dette_existante_ke": 600.0,
            "dette_bancaire_accordee_ke": 650.0,
            "ticket_cdc_envisage_ke": 0.0,
            "co_investisseur_pari_passu_ke": 250.0,
            "etp_totaux": 48.0,
            "masse_salariale_ke_an": 2250.0,
            "palier_ia_idx": 3,
        },
    ]
    return [sanitize_etude(x, i + 1) for i, x in enumerate(raw_list)]


def load_sect_from_supabase(client: Any) -> Optional[List[Dict[str, Any]]]:
    if client is None:
        return None
    try:
        resp = client.table("archetype_sectoriel").select("*").execute()
        rows = getattr(resp, "data", None)
        if not rows:
            return None
        res: List[Dict[str, Any]] = []
        for idx, r in enumerate(rows):
            p = r.get("payload")
            if isinstance(p, dict) and p.get("nom_etude"):
                p["id"] = str(r.get("id", p.get("id", f"sect-{idx+1}")))
                res.append(sanitize_etude(p, idx + 1))
        return res if res else None
    except Exception:
        return None


def save_sect_to_supabase(client: Any, d: Dict[str, Any], b: Dict[str, Any]) -> bool:
    if client is None:
        return False
    row = {
        "nom_etude": d["nom_etude"],
        "famille_cible": d["famille_cible"],
        "secteur": d["secteur"],
        "score_pondere": b["score_final"],
        "statut_evaluation": b["statut"],
        "payload": d,
        "avis_retenu": b["avis_retenu"],
        "updated_at": datetime.utcnow().isoformat(),
    }
    try:
        client.table("archetype_sectoriel").upsert(row, on_conflict="nom_etude").execute()
        return True
    except Exception:
        return False


# =============================================================================
# DOUBLE MOTEUR D'ÉVALUATION : MODE 1 (CIBLE) VS MODE 2 (FILIÈRE)
# =============================================================================
def evaluer_etude_sectorielle(d: Dict[str, Any]) -> Dict[str, Any]:
    s_meta = SECTEURS_REFERENTIEL[d["famille_cible"]][d["secteur"]]
    g_meta = GABARITS_CIBLE[d["gabarit"]]
    poids_def = s_meta["poids"]
    poids = normaliser_poids(d.get("poids_custom", {}), poids_def) if bool(d.get("poids_personnalises", False)) else dict(poids_def)
    mode_fil = est_mode_filiere(d)
    mediane_vals = s_meta["mediane_scores"]
    etalon_vals = s_meta["etalon_scores"]
    horizon = max(3, s_int(d["horizon_ans"], 5))

    score_median_pairs = round(
        poids["marche"] * mediane_vals[0]
        + poids["modele"] * mediane_vals[1]
        + poids["pipeline"] * mediane_vals[2]
        + poids["financement"] * mediane_vals[3]
        + poids["ia"] * mediane_vals[4],
        1,
    )

    poids_resume = (
        f"{int(round(poids['marche']*100))}% Marché, {int(round(poids['modele']*100))}% Modèle, "
        f"{int(round(poids['pipeline']*100))}% Stabilité/Pipeline, {int(round(poids['financement']*100))}% Financement, {int(round(poids['ia']*100))}% IA"
    )
    sc_ia = SCENARIOS_IA[d["scenario_ia"]]
    part_adm = s_float(d["part_etp_admin_support_pct"]) / 100.0
    part_coeur = s_float(d["part_etp_coeur_transformable_pct"]) / 100.0
    gain_prod_pondere_pct = round(
        (part_adm * float(sc_ia["gain_prod_admin_pct"]) + part_coeur * float(sc_ia["gain_prod_coeur_pct"]))
        * float(sc_ia["mult_adoption"]),
        1,
    )

    src_ia_exp = s_meta["source_ia_exposition"]
    src_ia_adp = s_meta["source_ia_adoption"]
    bonus_souv = 10.0 if d["ia_souveraine_conformite_ok"] else -12.0

    c_mar = str(d.get("commentaire_marche") or "").strip() or "RAS"
    c_fin = str(d.get("commentaire_financement") or "").strip() or "RAS"
    c_ia = str(d.get("commentaire_ia") or "").strip() or "RAS"

    # BRANCHE 2 : MOTEUR ÉTUDE STRATÉGIQUE DE FILIÈRE (BDC 3 — MACRO)
    if mode_fil:
        croiss_m = s_float(d["croissance_marche_locale_pct"])
        pts_mat_fil = palier_pts("maturite_filiere", d["palier_maturite_filiere_idx"])
        nb_str = max(1, s_int(d["nb_structures_financables_filiere"], 30))
        gear_fil = s_float(d["gearing_soutenable_filiere_x"], float(s_meta["gearing_median_x"]))

        veh_auto, motif_veh_auto = recommander_vehicules_filiere(d["famille_cible"], s_meta, gear_fil)
        c_veh = str(d.get("commentaire_vehicules") or "").strip()

        taux_adp_ia = s_float(d["taux_adoption_ia_filiere_pct"], float(s_meta["taux_adoption_ia_filiere_pct"]))
        _, lbl_mat_ia_fil, pts_mat_ia_fil = maturite_ia_depuis_adoption(taux_adp_ia)
        axe_ia = round(min(95.0, max(20.0, 0.80 * pts_mat_ia_fil + 10.0 + bonus_souv)), 1)

        proj_t = max(50.0, s_float(d["filiere_projet_type_ke"], float(s_meta["projet_type_ke"])))
        autof_t = max(0.0, s_float(d["filiere_autofin_subv_ke"], float(s_meta["autofin_subv_type_ke"])))
        fp_m = max(0.0, s_float(d["filiere_fp_moyen_ke"], float(s_meta["fp_moyen_ke"])))
        det_m = max(0.0, s_float(d["filiere_dette_moyenne_ke"], float(s_meta["dette_moyenne_ke"])))
        cap_banque_res_ke = round(max(0.0, fp_m * gear_fil - det_m), 1)
        besoin_apriori_ke = round(max(50.0, proj_t - autof_t - cap_banque_res_ke), 1)

        pond_bench_pct = s_float(d["filiere_ponderation_bench_pct"], 0.0)
        gap_unit_ke = round(max(50.0, besoin_apriori_ke * (1.0 + pond_bench_pct / 100.0)), 1)

        equity_gap_filiere_me = round((nb_str * gap_unit_ke) / 1000.0, 2)
        part_cdc_pct = s_float(d["part_cible_cdc_filiere_pct"], 35.0)
        enveloppe_cdc_me = round(equity_gap_filiere_me * (part_cdc_pct / 100.0), 2)
        enveloppe_coinv_me = round(equity_gap_filiere_me - enveloppe_cdc_me, 2)

        etp_fil = max(10, s_int(d["etp_totaux_filiere"], 5000))
        etp_exposes_ia = round(etp_fil * min(0.95, (part_adm + part_coeur * 0.75) * float(sc_ia["mult_adoption"])), 0)
        pct_etp_exposes = round((etp_exposes_ia / float(etp_fil)) * 100.0, 1)
        budget_form_ia_me = round((etp_exposes_ia * float(s_meta["cout_form_ia_etp_ke"])) / 1000.0, 2)
        budget_equip_ia_me = round((etp_exposes_ia * float(s_meta["cout_equip_ia_etp_ke"])) / 1000.0, 2)
        investissement_total_ia_me = round(budget_form_ia_me + budget_equip_ia_me, 2)

        tableau_scenarios_ia = []
        for nom_sc, meta_sc in SCENARIOS_IA.items():
            etp_sc = int(round(etp_fil * min(0.95, (part_adm + part_coeur * 0.75) * float(meta_sc["mult_adoption"])), 0))
            gp_sc = round((part_adm * float(meta_sc["gain_prod_admin_pct"]) + part_coeur * float(meta_sc["gain_prod_coeur_pct"])) * float(meta_sc["mult_adoption"]), 1)
            b_me_sc = round((etp_sc * (float(s_meta["cout_form_ia_etp_ke"]) + float(s_meta["cout_equip_ia_etp_ke"]))) / 1000.0, 2)
            tableau_scenarios_ia.append({
                "Scénario prospectif IA (3-5 ans)": nom_sc,
                "ETP filière à accompagner": etp_sc,
                "Budget Formation + Outillage (M€)": b_me_sc,
                "Capacité opérationnelle dégagée (%)": f"+{gp_sc:.1f} %",
            })

        axe_marche = round(min(95.0, max(25.0, 58.0 + croiss_m * 4.2 + (8.0 if d["sam_adressable_me"] >= 20.0 else 0.0))), 1)
        axe_modele = round(min(95.0, max(20.0, pts_mat_fil)), 1)
        axe_pipeline = round(min(95.0, max(25.0, 0.55 * float(s_meta["recurrence_mediane_pct"]) + 38.0)), 1)
        axe_financement = round(min(95.0, max(25.0, 55.0 + (18.0 if equity_gap_filiere_me >= 5.0 else 6.0) + (12.0 if len(d["vehicules_recommandes"]) >= 2 else 0.0))), 1)

        score_brut = round(
            poids["marche"] * axe_marche
            + poids["modele"] * axe_modele
            + poids["pipeline"] * axe_pipeline
            + poids["financement"] * axe_financement
            + poids["ia"] * axe_ia,
            1,
        )

        red_flags: List[str] = []
        vigilances: List[str] = []
        if d["palier_maturite_filiere_idx"] == 0:
            red_flags.append("Filière trop émergente : aucun modèle économique stabilisé pour une intervention en capital.")
        if equity_gap_filiere_me < 2.0:
            vigilances.append(f"Profondeur d'equity gap limitée ({equity_gap_filiere_me:.1f} M€) sur le périmètre géographique retenu.")
        if not d["ia_souveraine_conformite_ok"]:
            vigilances.append("Cadre de souveraineté IA et AI Act à intégrer dans les critères de financement de la filière.")

        ret_rf = round(len(red_flags) * 10.0, 1)
        ret_vig = round(min(10.0, len(vigilances) * 2.0), 1)
        ret_prv = 0.0 if d["preuves_terrain_ok"] else 4.0
        total_ret = round(ret_rf + ret_vig + ret_prv, 1)

        plafond_actif = len(red_flags) > 0
        score_final = min(59.0, round(max(0.0, min(100.0, score_brut - total_ret)), 1)) if plafond_actif else round(max(0.0, min(100.0, score_brut - total_ret)), 1)
        ecart_seuil = round(score_final - SEUIL_POSITIF, 1)
        ecart_pairs = round(score_final - score_median_pairs, 1)

        if score_final >= 85.0 and len(red_flags) == 0:
            statut = "Filière stratégique à fort effet de levier"
        elif score_final >= SEUIL_POSITIF and len(red_flags) == 0:
            statut = "Filière prioritaire (thèse validée)"
        elif score_final >= 48.0:
            statut = "Filière en structuration (sélective)"
        else:
            statut = "Filière non mûre (ingénierie/subvention)"

        axes_5 = [
            {"Axe stratégique": f"1. Dynamique & Profondeur de la Filière ({int(round(poids['marche']*100))} %)", "Indicateurs clés": f"TAM {d['tam_zone_me']:.0f} M€, SAM {d['sam_adressable_me']:.0f} M€, croissance +{croiss_m:.1f}%/an", "Dossier (/100)": axe_marche, "Médiane pairs (/100)": mediane_vals[0], "Top 10% (/100)": etalon_vals[0], "Écart vs Pairs": f"{axe_marche - mediane_vals[0]:+.1f} pt"},
            {"Axe stratégique": f"2. Maturité & Réplicabilité des Modèles ({int(round(poids['modele']*100))} %)", "Indicateurs clés": f"Palier maturité N{d['palier_maturite_filiere_idx']+1}, {len(s_meta['modeles_types'])} archétypes benchmarkés", "Dossier (/100)": axe_modele, "Médiane pairs (/100)": mediane_vals[1], "Top 10% (/100)": etalon_vals[1], "Écart vs Pairs": f"{axe_modele - mediane_vals[1]:+.1f} pt"},
            {"Axe stratégique": f"3. Résilience & Stabilité des Financements ({int(round(poids['pipeline']*100))} %)", "Indicateurs clés": f"Récurrence sectorielle {s_meta['recurrence_mediane_pct']:.0f}%, EBITDA médian {s_meta['ebitda_median_pct']}%", "Dossier (/100)": axe_pipeline, "Médiane pairs (/100)": mediane_vals[2], "Top 10% (/100)": etalon_vals[2], "Écart vs Pairs": f"{axe_pipeline - mediane_vals[2]:+.1f} pt"},
            {"Axe stratégique": f"4. Profondeur de l'Equity Gap & Véhicules ({int(round(poids['financement']*100))} %)", "Indicateurs clés": f"Equity gap {equity_gap_filiere_me:.1f} M€ (a priori {besoin_apriori_ke:.0f} k€ {pond_bench_pct:+.0f}% bench.)", "Dossier (/100)": axe_financement, "Médiane pairs (/100)": mediane_vals[3], "Top 10% (/100)": etalon_vals[3], "Écart vs Pairs": f"{axe_financement - mediane_vals[3]:+.1f} pt"},
            {"Axe stratégique": f"5. Transition Emplois & Compétences IA ({int(round(poids['ia']*100))} %)", "Indicateurs clés": f"Adoption IA {taux_adp_ia:.0f}%, {int(etp_exposes_ia)} ETP exposés, budget {investissement_total_ia_me:.1f} M€", "Dossier (/100)": axe_ia, "Médiane pairs (/100)": mediane_vals[4], "Top 10% (/100)": etalon_vals[4], "Écart vs Pairs": f"{axe_ia - mediane_vals[4]:+.1f} pt"},
        ]

        rows_proj = []
        for y in range(0, horizon + 1):
            per = "T0" if y == 0 else f"T+{y}"
            sam_y = round(d["sam_adressable_me"] * ((1.0 + croiss_m / 100.0) ** y), 1)
            dep_eq_y = round(enveloppe_cdc_me * (y / float(horizon)), 2)
            rows_proj.append({
                "Période": per,
                "Marché adressable filière — SAM (M€)": sam_y,
                "Déploiement cumulé enveloppe CDC (M€)": dep_eq_y,
            })
        df_proj = pd.DataFrame(rows_proj)

        conditions_liste = [
            {"libelle": f"Score d'attractivité & maturité de la filière >= {SEUIL_POSITIF:.0f}/100", "validee": score_final >= SEUIL_POSITIF, "detail": f"{score_final:.1f}/100 ({ecart_seuil:+.1f} pt vs seuil)"},
            {"libelle": "Existence de modèles économiques réplicables (Palier >= Niveau 3)", "validee": d["palier_maturite_filiere_idx"] >= 2, "detail": f"Palier N{d['palier_maturite_filiere_idx']+1} ({len(s_meta['modeles_types'])} archétypes)"},
            {"libelle": "Profondeur d'Equity Gap justifiant une thèse d'investissement (>= 2 M€)", "validee": equity_gap_filiere_me >= 2.0, "detail": f"Equity gap agrégé : {equity_gap_filiere_me:.1f} M€ (part CDC estimée : {enveloppe_cdc_me:.1f} M€)"},
            {"libelle": "Sources statistiques vérifiées & cadre IA souveraine intégré", "validee": d["preuves_terrain_ok"] and d["ia_souveraine_conformite_ok"], "detail": f"Adoption IA : {taux_adp_ia:.0f} % | Budget IA : {investissement_total_ia_me:.1f} M€"},
        ]

        explication_note = f"Doctrine filière ({poids_resume}) -> score brut {score_brut:.1f}/100 - retenues {total_ret:.1f} pt = {score_final:.1f}/100."
        veh_txt = " ; ".join(d["vehicules_recommandes"])
        note_veh_txt = f" — Précision analyste : {c_veh}" if c_veh else ""
        synthese_retenir = (
            f"• THÈSE DE FILIÈRE : « {d['nom_etude']} » ({d['secteur']} • {d['region']}) représente un marché adressable (SAM) de {d['sam_adressable_me']:.0f} M€ en croissance de +{croiss_m:.1f} %/an (sources : {s_meta['source_stat']}).\n"
            f"• EQUITY GAP AGRÉGÉ (BILANCIEL + BENCHMARK) : Besoin non servi a priori calculé à {besoin_apriori_ke:.0f} k€/structure (pondération benchmark : {pond_bench_pct:+.0f} % -> {gap_unit_ke:.0f} k€ retenus). Sur {nb_str} structures finançables, l'Equity Gap atteint {equity_gap_filiere_me:.1f} M€ (enveloppe CDC : {enveloppe_cdc_me:.1f} M€ + {enveloppe_coinv_me:.1f} M€ co-investisseurs).\n"
            f"• PROSPECTIVE EMPLOIS & MATURITÉ IA : Taux d'adoption observé de {taux_adp_ia:.0f} % ({lbl_mat_ia_fil} — sources : {src_ia_adp}). Sur {etp_fil} ETP, {int(etp_exposes_ia)} ETP ({pct_etp_exposes:.0f} %) exposés (sources : {src_ia_exp}), budget de {investissement_total_ia_me:.1f} M€.\n"
            f"• DOCTRINE & VÉHICULES : « {statut} » ({score_final:.1f}/100) — Véhicules retenus : {veh_txt}{note_veh_txt}."
        )

        motif_b = str(d.get("motif_ponderation_bench") or "").strip()
        ligne_b = f" ({motif_b})" if motif_b else ""
        diag_defaut = (
            f"- Périmètre filière : {d['secteur']} sur {d['zone_chalandise']} ({d['region']}). Sources marché/bilans : {s_meta['source_stat']}.\n"
            f"- Dynamique & Modèles : TAM {d['tam_zone_me']:.0f} M€, SAM {d['sam_adressable_me']:.0f} M€, maturité Palier N{d['palier_maturite_filiere_idx']+1}. Note marché : {c_mar}\n"
            f"- Besoins de financement non servis : approche bilancielle a priori = {besoin_apriori_ke:.0f} k€ (cap. bancaire {cap_banque_res_ke:.0f} k€), pondération benchmark {pond_bench_pct:+.0f}%{ligne_b} -> {gap_unit_ke:.0f} k€ × {nb_str} structures = {equity_gap_filiere_me:.1f} M€ (part CDC : {enveloppe_cdc_me:.1f} M€). Note financement : {c_fin}\n"
            f"- Véhicules financiers : {veh_txt} (Logique auto : {motif_veh_auto}){note_veh_txt}.\n"
            f"- Impact & Maturité IA ({d['scenario_ia']}) : taux d'adoption {taux_adp_ia:.0f} % ({src_ia_adp}) ; {int(etp_exposes_ia)} ETP exposés ({src_ia_exp}), besoin global de {investissement_total_ia_me:.1f} M€. Note IA : {c_ia}"
        )
        recos_defaut = (
            f"- [Ciblage des modèles] Concentrer l'investissement sur les modèles hybrides réplicables et les montages dissociés (murs/exploitation).\n"
            f"- [Déploiement d'enveloppe & Véhicules] Calibrer une enveloppe de {enveloppe_cdc_me:.1f} M€ en pari-passu via : {veh_txt}{note_veh_txt}.\n"
            f"- [Accompagnement IA] Conditionner les interventions à un volet formation/équipement IA souverain (enveloppe filière estimée à {investissement_total_ia_me:.1f} M€)."
        )
        vig_str = " ; ".join(vigilances) if vigilances else "Aucun point critique."
        avis_defaut = (
            f"{NOM_SOLUTION} — NOTE DE DOCTRINE D'INVESTISSEMENT SECTORIELLE (FILIÈRE)\n"
            f"Filière : {d['nom_etude']} ({d['region']})\n"
            f"Orientation doctrine : « {statut} » — Score filière : {score_final:.1f}/100.\n"
            f"Règle d'évaluation : {explication_note}\n"
            f"Sources : Marché/Bilans ({s_meta['source_stat']}) | Exposition IA ({src_ia_exp}) | Adoption IA ({src_ia_adp}).\n\n"
            f"1. Panorama filière, equity gap, véhicules & prospective IA :\n{diag_defaut}\n\n"
            f"2. Points de vigilance macro : {vig_str}\n\n"
            f"3. Recommandations de doctrine & véhicules d'intervention :\n{recos_defaut}\n\n"
            f"{MENTION_IDENTITE}"
        )

        return {
            "mode_filiere": True,
            "s_meta": s_meta,
            "g_meta": g_meta,
            "poids_actifs": poids,
            "poids_resume": poids_resume,
            "score_median_pairs": score_median_pairs,
            "ecart_pairs": ecart_pairs,
            "vehicules_auto": veh_auto,
            "motif_vehicules_auto": motif_veh_auto,
            "lbl_mat_ia_fil": lbl_mat_ia_fil,
            "cap_banque_res_ke": cap_banque_res_ke,
            "besoin_apriori_ke": besoin_apriori_ke,
            "gap_unit_retenu_ke": gap_unit_ke,
            "equity_gap_filiere_me": equity_gap_filiere_me,
            "enveloppe_cdc_me": enveloppe_cdc_me,
            "enveloppe_coinv_me": enveloppe_coinv_me,
            "gearing_soutenable_filiere_x": gear_fil,
            "etp_exposes_ia": etp_exposes_ia,
            "pct_etp_exposes": pct_etp_exposes,
            "gain_prod_pondere_pct": gain_prod_pondere_pct,
            "budget_form_ia_me": budget_form_ia_me,
            "budget_equip_ia_me": budget_equip_ia_me,
            "investissement_total_ia_me": investissement_total_ia_me,
            "tableau_scenarios_ia": tableau_scenarios_ia,
            "score_final": score_final,
            "ecart_seuil": ecart_seuil,
            "plafond_actif": plafond_actif,
            "statut": statut,
            "explication_note": explication_note,
            "synthese_retenir": synthese_retenir,
            "axes_5": axes_5,
            "conditions_liste": conditions_liste,
            "red_flags": red_flags,
            "vigilances": vigilances,
            "df_proj": df_proj,
            "diag_defaut": diag_defaut,
            "recos_defaut": recos_defaut,
            "avis_defaut": avis_defaut,
            "avis_retenu": str(d.get("avis_editable") or "").strip() or avis_defaut,
        }

    # BRANCHE 1 : MOTEUR INSTRUCTION D'UNE ENTITÉ CIBLE (BDC 1-2 / CONSEIL)
    pts_mat_ia = palier_pts("maturite_ia", d["palier_ia_idx"])
    axe_ia = round(min(95.0, max(20.0, 0.80 * pts_mat_ia + 10.0 + bonus_souv)), 1)

    nat_inv = str(d.get("nature_investissement", NATURES_INVESTISSEMENT[0]))
    est_renouvellement = "Renouvellement" in nat_inv
    est_conquete = "Développement / Conquête" in nat_inv

    ref_tarif = max(0.01, s_float(d.get("tarif_concurrent_ref"), float(s_meta["tarif_median_fr"])))
    cli_tarif = max(0.0, s_float(d.get("tarif_client_unitaire"), ref_tarif))
    ecart_prix = round(((cli_tarif - ref_tarif) / ref_tarif) * 100.0, 1)

    sam_ke = max(100.0, s_float(d["sam_adressable_me"]) * 1000.0)
    ca_t0 = max(0.0, s_float(d["ca_actuel_ke"]))
    ca_cible = max(ca_t0, s_float(d["ca_cible_horizon_ke"]))
    pdm_cible_pct = round((ca_cible / sam_ke) * 100.0, 2)
    tcac_cible_pct = round((((ca_cible / max(50.0, ca_t0)) ** (1.0 / float(horizon))) - 1.0) * 100.0, 1) if ca_t0 > 0 else 0.0

    pts_diff = palier_pts("diff_concurrentielle", d["palier_diff_idx"])
    croiss_m = s_float(d["croissance_marche_locale_pct"])
    bonus_dyn = min(15.0, max(-10.0, croiss_m * 2.2))
    malus_pdm = 0.0 if est_renouvellement else (18.0 if pdm_cible_pct > 35.0 else (8.0 if pdm_cible_pct > 25.0 else 0.0))
    axe_marche = round(min(95.0, max(20.0, 0.70 * pts_diff + 22.0 + bonus_dyn - malus_pdm)), 1)

    ebitda_cib = s_float(d["ebitda_cible_pct"])
    ebitda_med = float(s_meta["ebitda_median_pct"])
    ratio_ebitda = min(1.35, max(0.2, ebitda_cib / max(1.0, ebitda_med)))
    bonus_prix = 6.0 if -12.0 <= ecart_prix <= 10.0 else -6.0
    pts_outil = palier_pts("etat_outil_productif", d["palier_outil_idx"])
    usure_pct = s_float(d["taux_usure_outil_pct"], 55.0)
    malus_usure = 0.0 if est_renouvellement else (10.0 if usure_pct > 75.0 else (4.0 if usure_pct > 65.0 else 0.0))
    if est_renouvellement:
        pts_outil = min(95.0, pts_outil + 12.0)
    axe_modele = round(min(95.0, max(20.0, 0.65 * (22.0 + ratio_ebitda * 48.0 + bonus_prix) + 0.35 * pts_outil - malus_usure)), 1)

    pts_pipe = palier_pts("solidite_pipeline", d["palier_pipeline_idx"])
    rec_pct = s_float(d["part_revenus_recurrents_pct"])
    conc_top3 = s_float(d["concentration_top3_pct"])
    seuil_conc = float(g_meta["concentration_alerte_pct"])
    malus_conc = 16.0 if conc_top3 > (seuil_conc + 15.0) else (8.0 if conc_top3 > seuil_conc else 0.0)
    axe_pipeline = round(min(95.0, max(20.0, 0.55 * pts_pipe + 0.45 * rec_pct + 8.0 - malus_conc)), 1)

    besoin_brut_ke = round(max(0.0, s_float(d["besoin_capex_corporel_ke"])) + max(0.0, s_float(d["besoin_bfr_immat_montee_ke"])), 1)
    apport_interne_ke = round(max(0.0, s_float(d["apport_autofin_subv_ke"])), 1)
    besoin_net_externe_ke = round(max(0.0, besoin_brut_ke - apport_interne_ke), 1)
    fp_init = max(0.0, s_float(d["fonds_propres_existants_ke"]))
    dette_init = max(0.0, s_float(d["dette_existante_ke"]))
    dette_banque_new = max(0.0, s_float(d["dette_bancaire_accordee_ke"]))
    gearing_med = float(s_meta["gearing_median_x"])
    gearing_max = float(g_meta["gearing_max_tolere"])
    gap_non_servi_ke = round(max(0.0, besoin_net_externe_ke - dette_banque_new), 1)
    ticket_cdc = max(0.0, s_float(d["ticket_cdc_envisage_ke"]))
    ticket_coinv = max(0.0, s_float(d["co_investisseur_pari_passu_ke"]))
    total_haut_bilan_mobilise_ke = round(ticket_cdc + ticket_coinv, 1)
    impasse_residuelle_ke = round(max(0.0, gap_non_servi_ke - total_haut_bilan_mobilise_ke), 1)
    gearing_sans_haut_bilan_x = round((dette_init + besoin_net_externe_ke) / max(10.0, fp_init), 2)
    gearing_apres_op_x = round((dette_init + dette_banque_new) / max(10.0, fp_init + total_haut_bilan_mobilise_ke), 2)

    couverture_pct = 100.0 if gap_non_servi_ke <= 0 else min(100.0, round((total_haut_bilan_mobilise_ke / gap_non_servi_ke) * 100.0, 1))
    axe_financement = round(min(95.0, max(20.0, 25.0 + 0.58 * couverture_pct + (12.0 if gearing_apres_op_x <= gearing_max else -12.0))), 1)

    etp_tot = max(1.0, s_float(d["etp_totaux"]))
    ms_ke = max(10.0, s_float(d["masse_salariale_ke_an"]))
    etp_exposes_ia = round(etp_tot * min(0.95, (part_adm + part_coeur * 0.75) * float(sc_ia["mult_adoption"])), 1)
    pct_etp_exposes = round((etp_exposes_ia / etp_tot) * 100.0, 1)
    equivalent_etp_redeployable = round(etp_tot * (gain_prod_pondere_pct / 100.0), 1)
    valeur_capacite_redeployable_ke_an = round(ms_ke * (gain_prod_pondere_pct / 100.0), 1)
    budget_form_ia_ke = round(etp_exposes_ia * float(s_meta["cout_form_ia_etp_ke"]), 1)
    budget_equip_ia_ke = round(etp_exposes_ia * float(s_meta["cout_equip_ia_etp_ke"]), 1)
    investissement_total_ia_ke = round(budget_form_ia_ke + budget_equip_ia_ke, 1)

    tableau_scenarios_ia = []
    for nom_sc, meta_sc in SCENARIOS_IA.items():
        etp_sc = round(etp_tot * min(0.95, (part_adm + part_coeur * 0.75) * float(meta_sc["mult_adoption"])), 1)
        gp_sc = round((part_adm * float(meta_sc["gain_prod_admin_pct"]) + part_coeur * float(meta_sc["gain_prod_coeur_pct"])) * float(meta_sc["mult_adoption"]), 1)
        b_tot_sc = round(etp_sc * (float(s_meta["cout_form_ia_etp_ke"]) + float(s_meta["cout_equip_ia_etp_ke"])), 1)
        val_sc = round(ms_ke * (gp_sc / 100.0), 1)
        tableau_scenarios_ia.append({
            "Scénario prospectif IA (3-5 ans)": nom_sc,
            "ETP à accompagner / former": etp_sc,
            "Budget Formation + Outillage (k€)": b_tot_sc,
            "Capacité redéployable (%)": f"+{gp_sc:.1f} %",
            "Valeur capacité (k€/an)": val_sc,
        })

    red_flags = []
    vigilances = []
    part_renouv = s_float(d["part_capex_renouvellement_pct"])
    if est_conquete and (usure_pct >= 70.0 or d["palier_outil_idx"] <= 1) and part_renouv < 30.0:
        red_flags.append(
            f"Fuite en avant commerciale sur outil obsolète : conquête visée avec usure à {usure_pct:.0f} % et seulement {part_renouv:.0f} % de CAPEX renouvellement."
        )
    if impasse_residuelle_ke > max(30.0, besoin_brut_ke * 0.10):
        red_flags.append(f"Impasse de financement non couverte ({impasse_residuelle_ke:.0f} k€ manquants).")
    if ebitda_cib <= 0.0:
        red_flags.append(f"Modèle d'exploitation déficitaire (EBITDA cible {ebitda_cib:.1f} %).")
    if not est_renouvellement and pdm_cible_pct > 45.0:
        red_flags.append(f"Part de marché cible irréaliste ({pdm_cible_pct:.1f} % du SAM).")

    if conc_top3 > seuil_conc:
        vigilances.append(f"Concentration clients élevée : Top 3 à {conc_top3:.0f} % (alerte > {seuil_conc:.0f} %).")
    if gearing_apres_op_x > gearing_max:
        vigilances.append(f"Gearing post-opération tendu ({gearing_apres_op_x:.2f}x > max {gearing_max:.2f}x).")
    if not d["ia_souveraine_conformite_ok"]:
        vigilances.append("Gouvernance IA souveraine / AI Act à formaliser.")

    score_brut = round(
        poids["marche"] * axe_marche
        + poids["modele"] * axe_modele
        + poids["pipeline"] * axe_pipeline
        + poids["financement"] * axe_financement
        + poids["ia"] * axe_ia,
        1,
    )
    total_ret = round(len(red_flags) * 10.0 + min(10.0, len(vigilances) * 2.0) + (0.0 if d["preuves_terrain_ok"] else 4.0), 1)
    plafond_actif = len(red_flags) > 0
    score_final = min(59.0, round(max(0.0, min(100.0, score_brut - total_ret)), 1)) if plafond_actif else round(max(0.0, min(100.0, score_brut - total_ret)), 1)
    ecart_seuil = round(score_final - SEUIL_POSITIF, 1)
    ecart_pairs = round(score_final - score_median_pairs, 1)

    axes_5 = [
        {"Axe stratégique": f"1. Profondeur de Marché & Différenciation ({int(round(poids['marche']*100))} %)", "Indicateurs clés": f"SAM {d['sam_adressable_me']:.1f} M€, PdM cible {pdm_cible_pct:.1f}%, Palier N{d['palier_diff_idx']+1}", "Dossier (/100)": axe_marche, "Médiane pairs (/100)": mediane_vals[0], "Top 10% (/100)": etalon_vals[0], "Écart vs Pairs": f"{axe_marche - mediane_vals[0]:+.1f} pt"},
        {"Axe stratégique": f"2. Modèle Économique & Appareil Productif ({int(round(poids['modele']*100))} %)", "Indicateurs clés": f"EBITDA {ebitda_cib:.1f}%, usure outil {usure_pct:.0f}% (renouv. {part_renouv:.0f}%)", "Dossier (/100)": axe_modele, "Médiane pairs (/100)": mediane_vals[1], "Top 10% (/100)": etalon_vals[1], "Écart vs Pairs": f"{axe_modele - mediane_vals[1]:+.1f} pt"},
        {"Axe stratégique": f"3. Sécurisation Pipeline & Clients ({int(round(poids['pipeline']*100))} %)", "Indicateurs clés": f"Récurrence {rec_pct:.0f}%, Top 3 clients {conc_top3:.0f}%", "Dossier (/100)": axe_pipeline, "Médiane pairs (/100)": mediane_vals[2], "Top 10% (/100)": etalon_vals[2], "Écart vs Pairs": f"{axe_pipeline - mediane_vals[2]:+.1f} pt"},
        {"Axe stratégique": f"4. Couverture du Gap Financier & Gearing ({int(round(poids['financement']*100))} %)", "Indicateurs clés": f"Gap non servi {gap_non_servi_ke:.0f} k€, Gearing {gearing_apres_op_x:.2f}x", "Dossier (/100)": axe_financement, "Médiane pairs (/100)": mediane_vals[3], "Top 10% (/100)": etalon_vals[3], "Écart vs Pairs": f"{axe_financement - mediane_vals[3]:+.1f} pt"},
        {"Axe stratégique": f"5. Adaptation Métiers & Prospective IA ({int(round(poids['ia']*100))} %)", "Indicateurs clés": f"{etp_exposes_ia:.1f} ETP accompagnés, budget IA {investissement_total_ia_ke:.0f} k€", "Dossier (/100)": axe_ia, "Médiane pairs (/100)": mediane_vals[4], "Top 10% (/100)": etalon_vals[4], "Écart vs Pairs": f"{axe_ia - mediane_vals[4]:+.1f} pt"},
    ]

    comparatif_pairs = [
        {"Ratio de marché": f"Tarif ({s_meta['unite_tarif']})", "Cible": f"{cli_tarif:.1f} ({ecart_prix:+.1f}%)", "Médiane France": f"{ref_tarif:.1f}", "Lecture": "Compétitif" if ecart_prix <= 0 else "Premium"},
        {"Ratio de marché": "Marge d'EBITDA cible", "Cible": f"{ebitda_cib:.1f} %", "Médiane France": f"{ebitda_med:.1f} %", "Lecture": "Supérieure aux pairs" if ebitda_cib >= ebitda_med else "Sous la médiane"},
        {"Ratio de marché": "Revenus récurrents", "Cible": f"{rec_pct:.0f} %", "Médiane France": f"{s_meta['recurrence_mediane_pct']:.0f} %", "Lecture": "Bonne visibilité" if rec_pct >= s_meta["recurrence_mediane_pct"] else "À sécuriser"},
        {"Ratio de marché": "Gearing post-opération", "Cible": f"{gearing_apres_op_x:.2f}x", "Médiane France": f"{gearing_med:.2f}x (max {gearing_max:.2f}x)", "Lecture": "Équilibré" if gearing_apres_op_x <= gearing_max else "Tendu"},
    ]

    conditions_liste = [
        {"libelle": f"Score global d'instruction cible >= {SEUIL_POSITIF:.0f}/100", "validee": score_final >= SEUIL_POSITIF, "detail": f"{score_final:.1f}/100 ({ecart_pairs:+.1f} pt vs pairs)"},
        {"libelle": "Bouclage intégral du besoin non servi (0 impasse)", "validee": impasse_residuelle_ke <= 30.0 and len(red_flags) == 0, "detail": f"Gap : {gap_non_servi_ke:.0f} k€ | Haut de bilan : {total_haut_bilan_mobilise_ke:.0f} k€"},
        {"libelle": "Cohérence finalité investissement / état outil / marché", "validee": (est_renouvellement or pdm_cible_pct <= 35.0) and ebitda_cib > 0.0 and not (est_conquete and usure_pct >= 70.0 and part_renouv < 30.0), "detail": f"{nat_inv.split(' (')[0]} • Usure : {usure_pct:.0f}%"},
        {"libelle": "Anticipation IA & sources vérifiées", "validee": d["preuves_terrain_ok"] and d["ia_souveraine_conformite_ok"], "detail": f"Budget IA : {investissement_total_ia_ke:.0f} k€"},
    ]

    if all(c["validee"] for c in conditions_liste) and len(vigilances) <= 1:
        statut = "Positif (Cible & plan validés)"
    elif score_final >= SEUIL_POSITIF and len(red_flags) == 0:
        statut = "Positif sous condition"
    elif score_final >= 48.0:
        statut = "Vigilance / À restructurer"
    else:
        statut = "Défavorable / Risque critique"

    rows_proj = []
    for y in range(0, horizon + 1):
        per = "T0" if y == 0 else f"T+{y}"
        rows_proj.append({
            "Période": per,
            "CA projeté cible (k€)": round(ca_t0 * ((1.0 + tcac_cible_pct / 100.0) ** y), 0),
            "Trajectoire croissance marché (k€)": round(ca_t0 * ((1.0 + croiss_m / 100.0) ** y), 0),
            "Gain capacité IA (k€/an)": round(valeur_capacite_redeployable_ke_an * min(1.0, y / 3.0), 1),
        })
    df_proj = pd.DataFrame(rows_proj)

    explication_note = f"Instruction cible ({poids_resume}) -> socle brut {score_brut:.1f}/100 - retenues {total_ret:.1f} pt = {score_final:.1f}/100."
    synthese_retenir = (
        f"• CIBLE & FINALITÉ : « {d['nom_etude']} » ({d['secteur']} • {d['region']}) — Finalité : {nat_inv} (usure outil : {usure_pct:.0f} %, part renouvellement : {part_renouv:.0f} %).\n"
        f"• MARCHÉ & MODÈLE : CA {ca_t0:.0f} -> {ca_cible:.0f} k€ à {horizon} ans (PdM {pdm_cible_pct:.2f} % du SAM de {d['sam_adressable_me']:.1f} M€), EBITDA {ebitda_cib:.1f} %, tarif {cli_tarif:.1f} ({ecart_prix:+.1f} %) — sources : {s_meta['source_stat']}.\n"
        f"• FINANCEMENT & GEARING : Gap non servi de {gap_non_servi_ke:.0f} k€ couvert par {total_haut_bilan_mobilise_ke:.0f} k€ de haut de bilan (gearing ramené de {gearing_sans_haut_bilan_x:.2f}x à {gearing_apres_op_x:.2f}x).\n"
        f"• PROSPECTIVE IA : {etp_exposes_ia:.1f} ETP accompagnés (sources : {src_ia_exp}), budget {investissement_total_ia_ke:.0f} k€, gain +{gain_prod_pondere_pct:.1f} % -> Avis « {statut} » ({score_final:.1f}/100)."
    )
    diag_defaut = (
        f"- Cible : {d['nom_etude']} ({d['secteur']}, {d['region']}). Finalité : {nat_inv}, usure outil {usure_pct:.0f} %.\n"
        f"- Marché & Prix : SAM {d['sam_adressable_me']:.1f} M€, PdM cible {pdm_cible_pct:.2f} %, écart prix {ecart_prix:+.1f} % (sources : {s_meta['source_stat']}). Note : {c_mar}\n"
        f"- Financement : besoin brut {besoin_brut_ke:.0f} k€, gap non servi {gap_non_servi_ke:.0f} k€, gearing post-opération {gearing_apres_op_x:.2f}x. Note : {c_fin}\n"
        f"- IA : {etp_exposes_ia:.1f} ETP exposés (sources : {src_ia_exp}), enveloppe {investissement_total_ia_ke:.0f} k€. Note : {c_ia}"
    )
    recos_defaut = (
        f"- [Outil & Modèle] Sécuriser la cohérence entre {nat_inv} et l'état de l'outil (usure {usure_pct:.0f} %).\n"
        f"- [Tour de table] Boucler le gap non servi ({gap_non_servi_ke:.0f} k€) en pari-passu pour maintenir un gearing <= {gearing_max:.2f}x.\n"
        f"- [IA] Déployer {budget_form_ia_ke:.0f} k€ de formation et {budget_equip_ia_ke:.0f} k€ d'outillage IA souverain."
    )
    rf_str = " ; ".join(red_flags) if red_flags else "Aucun."
    vig_str = " ; ".join(vigilances) if vigilances else "Aucune."
    avis_defaut = (
        f"{NOM_SOLUTION} — NOTE D'AVIS SUR ENTITÉ CIBLE (PRÉ-INVESTISSEMENT)\n"
        f"Cible : {d['nom_etude']} ({d['region']})\n"
        f"Orientation : « {statut} » — Score : {score_final:.1f}/100 ({ecart_seuil:+.1f} pt vs seuil 65).\n"
        f"Règle de calcul : {explication_note}\n"
        f"Sources : Marché/Bilans ({s_meta['source_stat']}) | Exposition IA ({src_ia_exp}).\n\n"
        f"1. Diagnostic :\n{diag_defaut}\n\n"
        f"2. Red Flags : {rf_str}\n"
        f"3. Vigilances : {vig_str}\n\n"
        f"4. Recommandations :\n{recos_defaut}\n\n"
        f"{MENTION_IDENTITE}"
    )

    return {
        "mode_filiere": False,
        "s_meta": s_meta,
        "g_meta": g_meta,
        "poids_actifs": poids,
        "poids_resume": poids_resume,
        "ecart_prix": ecart_prix,
        "score_median_pairs": score_median_pairs,
        "ecart_pairs": ecart_pairs,
        "pdm_cible_pct": pdm_cible_pct,
        "tcac_cible_pct": tcac_cible_pct,
        "besoin_brut_ke": besoin_brut_ke,
        "besoin_net_externe_ke": besoin_net_externe_ke,
        "gap_non_servi_ke": gap_non_servi_ke,
        "total_haut_bilan_mobilise_ke": total_haut_bilan_mobilise_ke,
        "impasse_residuelle_ke": impasse_residuelle_ke,
        "gearing_sans_haut_bilan_x": gearing_sans_haut_bilan_x,
        "gearing_apres_op_x": gearing_apres_op_x,
        "etp_exposes_ia": etp_exposes_ia,
        "pct_etp_exposes": pct_etp_exposes,
        "gain_prod_pondere_pct": gain_prod_pondere_pct,
        "equivalent_etp_redeployable": equivalent_etp_redeployable,
        "valeur_capacite_redeployable_ke_an": valeur_capacite_redeployable_ke_an,
        "budget_form_ia_ke": budget_form_ia_ke,
        "budget_equip_ia_ke": budget_equip_ia_ke,
        "investissement_total_ia_ke": investissement_total_ia_ke,
        "tableau_scenarios_ia": tableau_scenarios_ia,
        "score_final": score_final,
        "ecart_seuil": ecart_seuil,
        "plafond_actif": plafond_actif,
        "statut": statut,
        "explication_note": explication_note,
        "synthese_retenir": synthese_retenir,
        "axes_5": axes_5,
        "comparatif_pairs": comparatif_pairs,
        "conditions_liste": conditions_liste,
        "red_flags": red_flags,
        "vigilances": vigilances,
        "df_proj": df_proj,
        "diag_defaut": diag_defaut,
        "recos_defaut": recos_defaut,
        "avis_defaut": avis_defaut,
        "avis_retenu": str(d.get("avis_editable") or "").strip() or avis_defaut,
    }


def build_df_formules_et_sources(d: Dict[str, Any], b: Dict[str, Any]) -> pd.DataFrame:
    lignes: List[Dict[str, str]] = []
    for f in TABLE_FORMULES_CALCUL:
        lignes.append({
            "Type": "Formule de calcul",
            "Domaine / Bloc": f"{f['Bloc']} — {f['Indicateur']}",
            "Formule exacte ou Source publique": f["Formule exacte"],
            "Règle prudentielle / Statut méthodologique": f["Règle / Seuil"],
        })
    for s in TABLE_SOURCES_STATISTIQUES:
        lignes.append({
            "Type": "Source statistique",
            "Domaine / Bloc": s["Bloc de données"],
            "Formule exacte ou Source publique": s["Sources publiques de référence"],
            "Règle prudentielle / Statut méthodologique": s["Statut méthodologique & Clause de transparence"],
        })
    sm = b["s_meta"]
    lignes.append({
        "Type": "Paramétrage dossier",
        "Domaine / Bloc": f"Secteur actif : {d['secteur']}",
        "Formule exacte ou Source publique": f"Marché/Bilans : {sm['source_stat']} | Exposition IA : {sm['source_ia_exposition']} | Adoption IA : {sm['source_ia_adoption']}",
        "Règle prudentielle / Statut méthodologique": d.get("motif_poids_custom") if d.get("poids_personnalises") else sm["justification_poids"],
    })
    return pd.DataFrame(lignes)


def build_excel_sectoriel(d: Dict[str, Any], b: Dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    if b["mode_filiere"]:
        df_synth = pd.DataFrame([{
            "Étude de Filière": d["nom_etude"],
            "Secteur": d["secteur"],
            "Région": d["region"],
            "SAM Filière (M€)": d["sam_adressable_me"],
            "Structures finançables": d["nb_structures_financables_filiere"],
            "Besoin a priori bilanciel (k€)": b["besoin_apriori_ke"],
            "Pondération benchmark (%)": d["filiere_ponderation_bench_pct"],
            "Besoin retenu / structure (k€)": b["gap_unit_retenu_ke"],
            "Equity Gap agrégé (M€)": b["equity_gap_filiere_me"],
            "Enveloppe CDC estimée (M€)": b["enveloppe_cdc_me"],
            "Véhicules financiers": " ; ".join(d["vehicules_recommandes"]),
            "Commentaire véhicules": d.get("commentaire_vehicules", ""),
            "Gearing soutenable (x)": b["gearing_soutenable_filiere_x"],
            "Taux adoption IA filière (%)": d["taux_adoption_ia_filiere_pct"],
            "ETP filière exposés IA": b["etp_exposes_ia"],
            "Budget IA filière (M€)": b["investissement_total_ia_me"],
            "Score Filière (/100)": b["score_final"],
            "Doctrine": b["statut"],
        }])
    else:
        df_synth = pd.DataFrame([{
            "Entité Cible": d["nom_etude"],
            "Secteur": d["secteur"],
            "Région": d["region"],
            "Finalité investissement": d["nature_investissement"],
            "Usure outil (%)": d["taux_usure_outil_pct"],
            "Part renouvellement (%)": d["part_capex_renouvellement_pct"],
            "PdM cible (%)": b["pdm_cible_pct"],
            "Gap non servi (k€)": b["gap_non_servi_ke"],
            "Gearing post-op (x)": b["gearing_apres_op_x"],
            "Budget IA cible (k€)": b["investissement_total_ia_ke"],
            "Score Cible (/100)": b["score_final"],
            "Avis": b["statut"],
        }])

    df_open = pd.DataFrame(d["echantillon_acteurs"]) if d["echantillon_acteurs"] else pd.DataFrame([{"Info": "Aucun échantillon Open Data"}])
    df_fs = build_df_formules_et_sources(d, b)

    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df_synth.to_excel(writer, sheet_name="Synthese", index=False)
        pd.DataFrame(b["axes_5"]).to_excel(writer, sheet_name="5_Axes", index=False)
        pd.DataFrame(b["s_meta"]["modeles_types"]).to_excel(writer, sheet_name="Modeles_Existants", index=False)
        pd.DataFrame(b["tableau_scenarios_ia"]).to_excel(writer, sheet_name="Prospective_IA", index=False)
        b["df_proj"].to_excel(writer, sheet_name="Trajectoire", index=False)
        df_open.to_excel(writer, sheet_name="OpenData_Acteurs", index=False)
        df_fs.to_excel(writer, sheet_name="Formules_et_Sources", index=False)
    buf.seek(0)
    return buf.getvalue()


def build_tbi_sectoriel_html(d: Dict[str, Any], b: Dict[str, Any]) -> str:
    nom = html.escape(d["nom_etude"])
    sect_h = html.escape(d["secteur"])
    zone_h = html.escape(f"{d['region']} — {d['zone_chalandise']}")
    titre_doc = "NOTE DE DOCTRINE SECTORIELLE (FILIÈRE)" if b["mode_filiere"] else "NOTE D'INSTRUCTION SUR ENTITÉ CIBLE"
    kpi_hdr = f"Equity Gap : {b['equity_gap_filiere_me']:.1f} M€ (CDC {b['enveloppe_cdc_me']:.1f} M€)" if b["mode_filiere"] else f"Gap non servi : {b['gap_non_servi_ke']:.0f} k€"

    lignes_axes = []
    for ax in b["axes_5"]:
        a_nom = html.escape(ax["Axe stratégique"])
        a_ind = html.escape(ax["Indicateurs clés"])
        v_do = ax["Dossier (/100)"]
        v_md = ax["Médiane pairs (/100)"]
        lignes_axes.append(f"<tr><td><strong>{a_nom}</strong><br><span class='muted'>{a_ind}</span></td><td><strong>{v_do:.1f}</strong></td><td>{v_md:.0f}</td></tr>")
    rows_axes = "".join(lignes_axes)

    lignes_form = []
    for f in TABLE_FORMULES_CALCUL:
        f_b = html.escape(f["Bloc"])
        f_e = html.escape(f["Formule exacte"])
        f_r = html.escape(f["Règle / Seuil"])
        lignes_form.append(f"<tr><td><strong>{f_b}</strong></td><td>{f_e}</td><td>{f_r}</td></tr>")
    rows_form = "".join(lignes_form)

    lignes_src = []
    for s in TABLE_SOURCES_STATISTIQUES:
        s_b = html.escape(s["Bloc de données"])
        s_r = html.escape(s["Sources publiques de référence"])
        s_c = html.escape(s["Statut méthodologique & Clause de transparence"])
        lignes_src.append(f"<tr><td><strong>{s_b}</strong></td><td>{s_r}</td><td>{s_c}</td></tr>")
    rows_src = "".join(lignes_src)

    synthese_html = html.escape(b["synthese_retenir"]).replace("\n", "<br>")
    avis_html = "<br><br>".join(html.escape(p).replace("\n", "<br>") for p in b["avis_retenu"].split("\n\n"))
    statut_hdr = html.escape(b["statut"])
    sm = b["s_meta"]
    src_sec_h = html.escape(sm["source_stat"])
    src_ia_e = html.escape(sm["source_ia_exposition"])
    src_ia_a = html.escape(sm["source_ia_adoption"])
    date_jour = date.today().isoformat()

    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><title>{titre_doc} — {nom}</title>
<style>
  @page {{ size: A4; margin: 12mm; }}
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #0f172a; margin: 0; padding: 18px; font-size: 11px; line-height: 1.4; }}
  .hdr {{ display: flex; justify-content: space-between; align-items: center; background: #1e3a8a; border-left: 6px solid #f59e0b; color: #fff; padding: 14px 18px; border-radius: 8px; margin-bottom: 12px; }}
  .box {{ border: 1px solid #cbd5e1; border-radius: 8px; padding: 10px 12px; background: #f8fafc; margin-bottom: 10px; }}
  .muted {{ color: #64748b; font-size: 9.5px; }}
  h2 {{ margin: 0 0 6px 0; font-size: 12px; color: #1e3a8a; text-transform: uppercase; border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 9.5px; background: #fff; margin-bottom: 6px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 5px; text-align: left; vertical-align: top; }}
  th {{ background: #e2e8f0; }}
</style></head><body>
  <div class="hdr">
    <div>
      <div style="font-size:10px;color:#fde68a;font-weight:700;">SÉRIE ARCHÉTYPE • {titre_doc}</div>
      <div style="font-size:18px;font-weight:800;margin:3px 0;">{nom}</div>
      <div style="color:#dbeafe;">{sect_h} • {zone_h}</div>
    </div>
    <div style="text-align:right;">
      <div style="font-size:22px;font-weight:800;">{b['score_final']:.1f} / 100</div>
      <div>{kpi_hdr}</div>
      <div style="font-weight:700;">{statut_hdr}</div>
    </div>
  </div>
  <div class="box" style="background:#eff6ff;border-color:#93c5fd;"><h2>Synthèse exécutive</h2><div>{synthese_html}</div></div>
  <div class="box" style="background:#fff;"><h2>Évaluation sur les 5 axes</h2><table><thead><tr><th>Axe</th><th>Score</th><th>Médiane</th></tr></thead><tbody>{rows_axes}</tbody></table></div>
  <div class="box" style="background:#fff;"><h2>Note complète</h2><div>{avis_html}</div></div>
  <div class="box" style="background:#fff;">
    <h2>Transparence méthodologique : Formules de calcul &amp; Sources statistiques</h2>
    <p class="muted"><strong>Sources secteur actif :</strong> Marché/Bilans : {src_sec_h} | Exposition métiers IA : {src_ia_e} | Adoption IA : {src_ia_a}.</p>
    <table><thead><tr><th>Bloc</th><th>Formule exacte</th><th>Règle prudentielle / Seuil</th></tr></thead><tbody>{rows_form}</tbody></table>
    <table><thead><tr><th>Données</th><th>Sources publiques</th><th>Statut &amp; Clause de transparence</th></tr></thead><tbody>{rows_src}</tbody></table>
  </div>
  <div style="font-size:9.5px;color:#64748b;margin-top:10px;">{html.escape(MENTION_IDENTITE)} — {date_jour}</div>
</body></html>"""


# =============================================================================
# INITIALISATION & BARRE LATÉRALE
# =============================================================================
inject_archetype_styles()

if "etudes_sect" not in st.session_state:
    sb_init = init_supabase_client()
    loaded = load_sect_from_supabase(sb_init)
    st.session_state.etudes_sect = loaded if loaded else default_etudes_sectorielles()

if "active_sect_id" not in st.session_state:
    st.session_state.active_sect_id = st.session_state.etudes_sect[0]["id"]

sb_client = init_supabase_client()
st.sidebar.markdown(
    "<div style='background:#1e3a8a;color:#fff;padding:12px 14px;border-radius:8px;border-left:4px solid #f59e0b;margin-bottom:10px;'>"
    "<div style='font-size:10px;color:#fde68a;font-weight:700;letter-spacing:0.06em;'>SÉRIE ARCHÉTYPE</div>"
    f"<div style='font-size:18px;font-weight:800;'>{html.escape(NOM_SOLUTION)}</div>"
    f"<div style='font-size:11.5px;color:#dbeafe;margin-top:3px;'>{html.escape(SIGNATURE_SOLUTION)}</div>"
    "</div>",
    unsafe_allow_html=True,
)
if sb_client is not None:
    st.sidebar.success("Connecté à Supabase Cloud")
else:
    st.sidebar.info("Mode Démo Local actif")

etudes_all = st.session_state.etudes_sect
labels_map = {x["id"]: x["nom_etude"] for x in etudes_all}
cur_idx = next((i for i, x in enumerate(etudes_all) if x["id"] == st.session_state.active_sect_id), 0)
sel_id = st.sidebar.selectbox("Étude active", options=[x["id"] for x in etudes_all], format_func=lambda x: labels_map.get(x, x), index=cur_idx)
st.session_state.active_sect_id = sel_id

vue_active = st.sidebar.radio(
    "Navigation",
    options=[
        "Étude Active (Double Moteur)",
        "Vue Portefeuille (Cibles & Filières)",
        "Référentiel, Formules & Sources",
    ],
)

with st.sidebar.expander("Créer une nouvelle étude"):
    with st.form("form_new_sect"):
        new_nom = st.text_input("Titre de l'étude", placeholder="Ex. [FILIÈRE] Tiers-Lieux Bretagne")
        new_per = st.selectbox("Mode d'analyse", options=PERIMETRES_ETUDE)
        new_fam = st.selectbox("Famille de secteur", options=list(SECTEURS_REFERENTIEL.keys()))
        new_reg = st.selectbox("Région", options=REGIONS_FRANCE, index=2)
        new_dep = st.text_input("Code département", value="35")
        if st.form_submit_button("Créer") and new_nom.strip():
            nid = f"sect-{len(etudes_all)+1}-{int(datetime.utcnow().timestamp())}"
            st.session_state.etudes_sect.append(sanitize_etude({
                "id": nid,
                "nom_etude": new_nom.strip(),
                "perimetre_etude": new_per,
                "famille_cible": new_fam,
                "region": new_reg,
                "departement_code": new_dep.strip() or "35",
                "zone_chalandise": f"{new_reg} ({new_dep.strip()})",
            }, len(etudes_all) + 1))
            st.session_state.active_sect_id = nid
            st.rerun()

st.sidebar.markdown("---")
st.sidebar.caption(MENTION_IDENTITE)


# =============================================================================
# VUE 3 : RÉFÉRENTIEL, FORMULES EXACTES & SOURCES
# =============================================================================
if vue_active == "Référentiel, Formules & Sources":
    render_archetype_banner(
        "Transparence des calculs, Sources statistiques & Lexique",
        "Traçabilité intégrale des formules mathématiques (zéro boîte noire), statut des sources publiques et seuils de décision.",
    )

    st.subheader("1. Transparence des modèles de calcul (Formules exactes)")
    st.info(
        "**Engagement anti-boîte noire :** toutes les formules ci-dessous sont déterministes, auditables et automatiquement "
        "exportées dans l'onglet **`Formules_et_Sources`** du classeur Excel (`.xlsx`) et en annexe du rapport A4 (`.html`)."
    )
    st.dataframe(pd.DataFrame(TABLE_FORMULES_CALCUL), use_container_width=True)

    st.subheader("2. Sources statistiques publiques & Clause de transparence")
    st.dataframe(pd.DataFrame(TABLE_SOURCES_STATISTIQUES), use_container_width=True)

    st.markdown("---")
    c_s1, c_s2 = st.columns(2)
    with c_s1:
        st.subheader("3. Seuils Mode 1 (Entité Cible)")
        st.dataframe(pd.DataFrame(TABLE_SEUILS_CIBLE), use_container_width=True)
    with c_s2:
        st.subheader("4. Seuils Mode 2 (Étude de Filière)")
        st.dataframe(pd.DataFrame(TABLE_SEUILS_FILIERE), use_container_width=True)

    st.subheader("5. Justification des pondérations & Sources par secteur")
    rows_ref = []
    for fam_k, sec_dict in SECTEURS_REFERENTIEL.items():
        for sec_k, sm in sec_dict.items():
            pw = sm["poids"]
            rows_ref.append({
                "Secteur": sec_k,
                "Poids (Ma/Mo/Pi/Fi/IA)": f"{int(pw['marche']*100)}/{int(pw['modele']*100)}/{int(pw['pipeline']*100)}/{int(pw['financement']*100)}/{int(pw['ia']*100)}%",
                "Adoption IA (%)": sm["taux_adoption_ia_filiere_pct"],
                "Sources Marché/Bilans": sm["source_stat"],
                "Sources IA (Exposition & Adoption)": f"{sm['source_ia_exposition']} | {sm['source_ia_adoption']}",
            })
    st.dataframe(pd.DataFrame(rows_ref), use_container_width=True)

    st.subheader("6. Lexique méthodologique")
    for terme, dfn, ret in LEXIQUE_SECTORIEL:
        st.markdown(f"**{terme}**  \n{dfn}  \n*{ret}*")
        st.markdown("---")


# =============================================================================
# VUE 2 : PORTEFEUILLE (SÉPARÉ EN 2 TABLEAUX HOMOGÈNES : CIBLES VS FILIÈRES)
# =============================================================================
elif vue_active == "Vue Portefeuille (Cibles & Filières)":
    render_archetype_banner(
        f"{NOM_SOLUTION} — Vue Portefeuille",
        "Comparaison homogène de vos dossiers enregistrés, séparés entre Entités Cibles (en k€) et Études de Filières (en M€).",
    )
    st.info(
        "**Mode d'emploi de la Vue Portefeuille :** cette page regroupe toutes les études présentes dans votre session "
        "(les dossiers d'exemple pré-chargés + ceux que vous créez dans la barre latérale). "
        "Les deux modes sont séparés ci-dessous car leurs unités (**k€** pour une cible unique vs **M€** pour une filière) "
        "et leurs critères de décision diffèrent."
    )

    rows_cibles = []
    rows_filieres = []
    for i, it in enumerate(st.session_state.etudes_sect):
        ds = sanitize_etude(it, i + 1)
        ev = evaluer_etude_sectorielle(ds)
        if ev["mode_filiere"]:
            rows_filieres.append({
                "Étude de Filière (BDC 3)": ds["nom_etude"],
                "Secteur": ds["secteur"],
                "Région": ds["region"],
                "SAM (M€)": ds["sam_adressable_me"],
                "Equity Gap agrégé (M€)": ev["equity_gap_filiere_me"],
                "Enveloppe CDC estimée (M€)": ev["enveloppe_cdc_me"],
                "Budget IA filière (M€)": ev["investissement_total_ia_me"],
                "Score (/100)": ev["score_final"],
                "Doctrine": ev["statut"],
            })
        else:
            rows_cibles.append({
                "Entité Cible (BDC 1-2 / Privé)": ds["nom_etude"],
                "Secteur": ds["secteur"],
                "Région": ds["region"],
                "Finalité": ds["nature_investissement"].split(" (")[0],
                "PdM cible (%)": ev["pdm_cible_pct"],
                "Gap non servi (k€)": ev["gap_non_servi_ke"],
                "Gearing post-op (x)": ev["gearing_apres_op_x"],
                "Budget IA (k€)": ev["investissement_total_ia_ke"],
                "Score (/100)": ev["score_final"],
                "Avis": ev["statut"],
            })

    st.subheader("1. Portefeuille des Entités Cibles — Mode 1 (en k€)")
    if rows_cibles:
        df_cib = pd.DataFrame(rows_cibles)
        st.dataframe(df_cib, use_container_width=True)
        st.bar_chart(df_cib.set_index("Entité Cible (BDC 1-2 / Privé)")[["Score (/100)"]])
    else:
        st.caption("Aucune étude en Mode 1 (Entité Cible) dans la session.")

    st.markdown("---")
    st.subheader("2. Portefeuille des Études de Filières — Mode 2 (en M€)")
    if rows_filieres:
        df_fil = pd.DataFrame(rows_filieres)
        st.dataframe(df_fil, use_container_width=True)
        st.bar_chart(df_fil.set_index("Étude de Filière (BDC 3)")[["Score (/100)"]])
    else:
        st.caption("Aucune étude en Mode 2 (Étude Stratégique de Filière) dans la session.")
# =============================================================================
# VUE 1 : DOUBLE MOTEUR DYNAMIQUE (4 ONGLETS ADAPTÉS AU MODE CHOISI)
# =============================================================================
else:
    idx_d = next((i for i, x in enumerate(st.session_state.etudes_sect) if x["id"] == st.session_state.active_sect_id), 0)
    d = sanitize_etude(st.session_state.etudes_sect[idx_d], idx_d + 1)
    st.session_state.etudes_sect[idx_d] = d
    b_top = evaluer_etude_sectorielle(d)
    mode_fil = b_top["mode_filiere"]

    info_ban = (
        f"Equity Gap : {b_top['equity_gap_filiere_me']:.1f} M€ • CDC : {b_top['enveloppe_cdc_me']:.1f} M€"
        if mode_fil
        else f"Médiane pairs : {b_top['score_median_pairs']:.0f}/100 • Gap : {b_top['gap_non_servi_ke']:.0f} k€"
    )
    render_archetype_banner(
        titre=d["nom_etude"],
        sous_titre=f"{'MODE FILIÈRE (BDC 3)' if mode_fil else 'MODE ENTITÉ CIBLE'} • {d['secteur']} • {d['region']} ({d['zone_chalandise']})",
        score=b_top["score_final"],
        info_ligne=info_ban,
        statut=b_top["statut"],
    )

    lbl_t2 = "2. Modèles & Equity Gap Agrégé (Filière)" if mode_fil else "2. Outil Productif, Modèles & Gearing (Cible)"
    lbl_t3 = "3. Prospective Emplois IA de la Filière" if mode_fil else "3. Plan de Transformation IA de la Cible"
    lbl_t4 = "4. Synthèse & Thèse d'Investissement Filière" if mode_fil else "4. Synthèse & Avis d'Engagement sur Cible"

    t1, t2, t3, t4 = st.tabs(["1. Cadrage, Pondérations & Marché", lbl_t2, lbl_t3, lbl_t4])

    # -------------------------------------------------------------------------
    # ONGLET 1 : CADRAGE, PONDÉRATIONS & MARCHÉ
    # -------------------------------------------------------------------------
    with t1:
        st.subheader("Étape A — Choix du mode d'analyse, Secteur & Territoire")
        new_per = st.radio(
            "Type d'audit (adapte automatiquement les 4 onglets et les livrables) :",
            PERIMETRES_ETUDE,
            index=PERIMETRES_ETUDE.index(d["perimetre_etude"]),
            horizontal=True,
            key=f"s1_per_{d['id']}",
        )
        if new_per != d["perimetre_etude"]:
            d["perimetre_etude"] = new_per
            d["diagnostic_editable"] = ""
            d["recommandations_editables"] = ""
            d["avis_editable"] = ""
            st.rerun()

        fams_k = list(SECTEURS_REFERENTIEL.keys())
        r1a, r1b = st.columns(2)
        new_f = r1a.selectbox("1. Grande famille sectorielle", fams_k, index=fams_k.index(d["famille_cible"]), key=f"s1_fam_{d['id']}")
        if new_f != d["famille_cible"]:
            d["famille_cible"] = new_f
            sec0 = list(SECTEURS_REFERENTIEL[new_f].keys())[0]
            sm0 = SECTEURS_REFERENTIEL[new_f][sec0]
            d["secteur"] = sec0
            d["code_naf"] = sm0["naf_defaut"]
            d["tarif_concurrent_ref"] = float(sm0["tarif_median_fr"])
            d["tarif_client_unitaire"] = float(sm0["tarif_median_fr"])
            d["filiere_projet_type_ke"] = float(sm0["projet_type_ke"])
            d["filiere_autofin_subv_ke"] = float(sm0["autofin_subv_type_ke"])
            d["filiere_fp_moyen_ke"] = float(sm0["fp_moyen_ke"])
            d["filiere_dette_moyenne_ke"] = float(sm0["dette_moyenne_ke"])
            d["gearing_soutenable_filiere_x"] = float(sm0["gearing_median_x"])
            d["taux_adoption_ia_filiere_pct"] = float(sm0["taux_adoption_ia_filiere_pct"])
            d["vehicules_recommandes"], _ = recommander_vehicules_filiere(new_f, sm0, float(sm0["gearing_median_x"]))
            d["poids_personnalises"] = False
            st.rerun()

        secs_k = list(SECTEURS_REFERENTIEL[d["famille_cible"]].keys())
        new_s = r1b.selectbox("2. Secteur / Filière précise", secs_k, index=secs_k.index(d["secteur"]), key=f"s1_sec_{d['id']}")
        if new_s != d["secteur"]:
            d["secteur"] = new_s
            sm_n = SECTEURS_REFERENTIEL[d["famille_cible"]][new_s]
            d["code_naf"] = sm_n["naf_defaut"]
            d["tarif_concurrent_ref"] = float(sm_n["tarif_median_fr"])
            d["tarif_client_unitaire"] = float(sm_n["tarif_median_fr"])
            d["filiere_projet_type_ke"] = float(sm_n["projet_type_ke"])
            d["filiere_autofin_subv_ke"] = float(sm_n["autofin_subv_type_ke"])
            d["filiere_fp_moyen_ke"] = float(sm_n["fp_moyen_ke"])
            d["filiere_dette_moyenne_ke"] = float(sm_n["dette_moyenne_ke"])
            d["gearing_soutenable_filiere_x"] = float(sm_n["gearing_median_x"])
            d["taux_adoption_ia_filiere_pct"] = float(sm_n["taux_adoption_ia_filiere_pct"])
            d["vehicules_recommandes"], _ = recommander_vehicules_filiere(d["famille_cible"], sm_n, float(sm_n["gearing_median_x"]))
            d["poids_personnalises"] = False
            st.rerun()

        r2a, r2b, r2c = st.columns([1.2, 0.5, 1.3])
        d["region"] = r2a.selectbox("3. Région (France entière)", REGIONS_FRANCE, index=REGIONS_FRANCE.index(d["region"]), key=f"s1_reg_{d['id']}")
        d["departement_code"] = r2b.text_input("4. Dépt.", value=str(d["departement_code"]), key=f"s1_dep_{d['id']}")
        d["zone_chalandise"] = r2c.text_input("5. Zone géographique étudiée", value=str(d["zone_chalandise"]), key=f"s1_zon_{d['id']}")

        s_meta = SECTEURS_REFERENTIEL[d["famille_cible"]][d["secteur"]]
        st.info(
            f"**Pondération active ({b_top['poids_resume']}) :** {s_meta['justification_poids']}  \n"
            f"**Repères médians France ({s_meta['source_stat']}) :** Croissance `+{s_meta['croissance_marche_an_pct']}%/an` • "
            f"EBITDA `{s_meta['ebitda_median_pct']}%` • Gearing `{s_meta['gearing_median_x']}x` • Récurrence `{s_meta['recurrence_mediane_pct']:.0f}%`."
        )

        with st.expander("Ajustement expert des pondérations (optionnel)"):
            d["poids_personnalises"] = st.checkbox("Personnaliser les coefficients de pondération", value=bool(d.get("poids_personnalises", False)), key=f"s1_pw_chk_{d['id']}")
            if d["poids_personnalises"]:
                pc = d["poids_custom"]
                p_c1, p_c2, p_c3, p_c4, p_c5 = st.columns(5)
                pc["marche"] = p_c1.slider("Marché", 5, 50, int(round(pc["marche"] * 100)), 5, key=f"pw_m_{d['id']}") / 100.0
                pc["modele"] = p_c2.slider("Modèle", 5, 50, int(round(pc["modele"] * 100)), 5, key=f"pw_mo_{d['id']}") / 100.0
                pc["pipeline"] = p_c3.slider("Stabilité", 5, 50, int(round(pc["pipeline"] * 100)), 5, key=f"pw_pi_{d['id']}") / 100.0
                pc["financement"] = p_c4.slider("Financement", 5, 50, int(round(pc["financement"] * 100)), 5, key=f"pw_fi_{d['id']}") / 100.0
                pc["ia"] = p_c5.slider("IA", 5, 50, int(round(pc["ia"] * 100)), 5, key=f"pw_ia_{d['id']}") / 100.0
                d["motif_poids_custom"] = st.text_input("Justification de l'ajustement :", value=str(d.get("motif_poids_custom", "")), key=f"pw_mot_{d['id']}")

        st.markdown("---")
        st.subheader("Étape B — Recensement des acteurs sur le territoire (Open Data INSEE + Secours)")
        od1, od2, od3, od4 = st.columns([0.8, 1.2, 0.9, 1.1])
        d["code_naf"] = od1.text_input("Code NAF", value=str(d["code_naf"]), key=f"s1_naf_{d['id']}")
        mot_cle_od = od2.text_input("Mot-clé (facultatif)", value="", key=f"s1_qod_{d['id']}")
        filtre_ess_od = od3.checkbox("Acteurs ESS uniquement", value=("ESS" in d["famille_cible"]), key=f"s1_fess_{d['id']}")
        if od4.button("Recenser les acteurs", key=f"s1_btn_od_{d['id']}"):
            lignes_od, tot_od, err_od = requete_api_entreprises_cachee(d["code_naf"], d["departement_code"], mot_cle_od, filtre_ess_od, 20)
            if not err_od:
                d["echantillon_acteurs"] = lignes_od
                d["total_open_data_zone"] = tot_od
                st.success(f"{tot_od} établissement(s) recensé(s) via l'API État.")
                st.rerun()
            else:
                lignes_sec, tot_sec = generer_panel_secours_sectoriel(d["secteur"], d["code_naf"], d["departement_code"], d["region"], filtre_ess_od)
                d["echantillon_acteurs"] = lignes_sec
                d["total_open_data_zone"] = tot_sec
                st.warning(f"API État saturée ({err_od}) : panel statistique calibré chargé (~{tot_sec} structures estimées).")
                st.rerun()
        if d["echantillon_acteurs"]:
            st.dataframe(pd.DataFrame(d["echantillon_acteurs"]), use_container_width=True)

        st.markdown("---")
        st.subheader("Étape C — Dimensionnement du Marché (TAM / SAM)" + ("" if mode_fil else " & Positionnement de la Cible"))
        as1, as2, as3 = st.columns([1.3, 1.3, 0.8])
        zones_list = list(ECHELLES_ZONE_GEO.keys())
        d["echelle_zone"] = as1.selectbox("Échelle géographique :", zones_list, index=zones_list.index(d["echelle_zone"]), key=f"s1_ez_{d['id']}")
        cren_list = list(CRENEAUX_OFFRE_SAM.keys())
        d["creneau_sam"] = as2.selectbox("Périmètre d'offre (filtre SAM) :", cren_list, index=cren_list.index(d["creneau_sam"]), key=f"s1_cr_{d['id']}")
        tam_sugg, sam_sugg = calculer_tam_sam_auto(s_meta, d["region"], d["echelle_zone"], d["creneau_sam"])
        as3.markdown(f"**Estimation auto :**  \nTAM = `{tam_sugg:.1f} M€` • SAM = `{sam_sugg:.1f} M€`")
        if as3.button("Appliquer TAM & SAM", key=f"s1_app_ts_{d['id']}"):
            d["tam_zone_me"] = tam_sugg
            d["sam_adressable_me"] = sam_sugg
            st.rerun()

        if mode_fil:
            fm1, fm2, fm3, fm4 = st.columns(4)
            d["tam_zone_me"] = fm1.number_input("Marché total filière — TAM (M€)", min_value=0.5, value=float(d["tam_zone_me"]), step=5.0, key=f"s1_tam_{d['id']}")
            d["sam_adressable_me"] = fm2.number_input("Marché adressable — SAM (M€)", min_value=0.2, value=float(d["sam_adressable_me"]), step=2.0, key=f"s1_sam_{d['id']}")
            d["croissance_marche_locale_pct"] = fm3.slider("Croissance annuelle filière (%)", -5.0, 20.0, float(d["croissance_marche_locale_pct"]), 0.5, key=f"s1_crm_{d['id']}")
            d["horizon_ans"] = fm4.number_input("Horizon de la thèse (ans)", 3, 10, int(d["horizon_ans"]), 1, key=f"s1_hor_{d['id']}")
            opts_mf = [x[0] for x in PALIERS_SECTORIELS["maturite_filiere"]]
            sel_mf = st.selectbox("Palier de maturité économique globale de la filière :", opts_mf, index=int(d["palier_maturite_filiere_idx"]), key=f"s1_pmf_{d['id']}")
            d["palier_maturite_filiere_idx"] = opts_mf.index(sel_mf)
        else:
            gabs_k = list(GABARITS_CIBLE.keys())
            d["gabarit"] = st.selectbox("Stade de maturité & Gabarit de la cible :", gabs_k, index=gabs_k.index(d["gabarit"]), key=f"s1_gab_{d['id']}")
            m1, m2, m3, m4 = st.columns(4)
            d["tam_zone_me"] = m1.number_input("TAM zone (M€)", min_value=0.5, value=float(d["tam_zone_me"]), step=2.0, key=f"s1_tam_{d['id']}")
            d["sam_adressable_me"] = m2.number_input("SAM adressable (M€)", min_value=0.2, value=float(d["sam_adressable_me"]), step=1.0, key=f"s1_sam_{d['id']}")
            d["ca_actuel_ke"] = m3.number_input("CA actuel cible T0 (k€)", min_value=0.0, value=float(d["ca_actuel_ke"]), step=100.0, key=f"s1_cat0_{d['id']}")
            d["ca_cible_horizon_ke"] = m4.number_input("CA visé cible (k€)", min_value=50.0, value=float(d["ca_cible_horizon_ke"]), step=100.0, key=f"s1_cacib_{d['id']}")

            pr1, pr2, pr3, pr4 = st.columns(4)
            d["tarif_client_unitaire"] = pr1.number_input(f"Tarif cible ({s_meta['unite_tarif'].split(' (')[0]})", min_value=0.1, value=float(d["tarif_client_unitaire"]), step=1.0, key=f"s1_tcli_{d['id']}")
            d["tarif_concurrent_ref"] = pr2.number_input("Tarif concurrents (médiane France)", min_value=0.1, value=float(d["tarif_concurrent_ref"]), step=1.0, key=f"s1_tref_{d['id']}")
            d["nb_concurrents_directs"] = pr3.number_input("Concurrents directs", 0, 500, int(d["nb_concurrents_directs"]), 1, key=f"s1_nbc_{d['id']}")
            d["horizon_ans"] = pr4.number_input("Horizon BP (ans)", 3, 10, int(d["horizon_ans"]), 1, key=f"s1_hor_{d['id']}")

            opts_diff = [x[0] for x in PALIERS_SECTORIELS["diff_concurrentielle"]]
            sel_diff = st.selectbox("Palier de différenciation concurrentielle de la cible :", opts_diff, index=int(d["palier_diff_idx"]), key=f"s1_pdiff_{d['id']}")
            d["palier_diff_idx"] = opts_diff.index(sel_diff)

        d["preuves_terrain_ok"] = st.checkbox("Données de marché sourcées et vérifiées", value=bool(d["preuves_terrain_ok"]), key=f"s1_prv_{d['id']}")
        d["commentaire_marche"] = st.text_area("Observations Marché :", value=str(d["commentaire_marche"]), height=70, key=f"s1_cm_{d['id']}")

    # -------------------------------------------------------------------------
    # ONGLET 2 : CONDITIONNEL (EQUITY GAP + VÉHICULES AUTO EN MODE 2 VS CIBLE)
    # -------------------------------------------------------------------------
    with t2:
        s_meta_2 = SECTEURS_REFERENTIEL[d["famille_cible"]][d["secteur"]]
        st.subheader(f"1. Panorama et benchmark des modèles types — {d['secteur']}")
        st.dataframe(pd.DataFrame(s_meta_2["modeles_types"]), use_container_width=True)
        st.markdown("---")

        if mode_fil:
            st.subheader("2. Simulateur d'Equity Gap agrégé — Valeur a priori (Source bilancielle) & Pondération Benchmark")
            st.caption(
                f"Calculé a priori à partir du bilan moyen sectoriel ({s_meta_2['source_stat']}), puis pondéré par votre benchmark terrain."
            )

            with st.expander("Affiner les paramètres du bilan moyen sectoriel (Source n° 2 — Top-Down)"):
                bm1, bm2, bm3, bm4 = st.columns(4)
                d["filiere_projet_type_ke"] = bm1.number_input("Coût projet type (k€)", 50.0, 20000.0, float(d["filiere_projet_type_ke"]), 50.0, key=f"s2_fpt_{d['id']}")
                d["filiere_autofin_subv_ke"] = bm2.number_input("Autofin. & subventions (k€)", 0.0, 10000.0, float(d["filiere_autofin_subv_ke"]), 25.0, key=f"s2_fas_{d['id']}")
                d["filiere_fp_moyen_ke"] = bm3.number_input("Fonds propres moyens (k€)", 0.0, 10000.0, float(d["filiere_fp_moyen_ke"]), 50.0, key=f"s2_ffp_{d['id']}")
                d["filiere_dette_moyenne_ke"] = bm4.number_input("Dette MLT moyenne (k€)", 0.0, 10000.0, float(d["filiere_dette_moyenne_ke"]), 50.0, key=f"s2_fdt_{d['id']}")

            ef1, ef2, ef3, ef4 = st.columns(4)
            d["nb_structures_financables_filiere"] = ef1.number_input("Nb de structures finançables à 3-5 ans", 1, 2000, int(d["nb_structures_financables_filiere"]), 5, key=f"s2_nbsf_{d['id']}")
            d["gearing_soutenable_filiere_x"] = ef2.number_input("Gearing soutenable filière (x)", 0.1, 3.0, float(d["gearing_soutenable_filiere_x"]), 0.1, key=f"s2_gsf_{d['id']}")
            d["filiere_ponderation_bench_pct"] = ef3.slider(
                "Pondération benchmark terrain (%)",
                -50.0,
                50.0,
                float(d["filiere_ponderation_bench_pct"]),
                5.0,
                help="Ajuste la valeur bilancielle a priori selon les constats de votre panel benchmark.",
                key=f"s2_fpon_{d['id']}",
            )
            d["part_cible_cdc_filiere_pct"] = ef4.slider("Part cible CDC en pari-passu (%)", 10.0, 50.0, float(d["part_cible_cdc_filiere_pct"]), 5.0, key=f"s2_pcdc_{d['id']}")

            d["motif_ponderation_bench"] = st.text_input(
                "Justification de la pondération benchmark (optionnel, repris dans les livrables) :",
                value=str(d.get("motif_ponderation_bench", "")),
                placeholder="Ex. +15 % car le benchmark terrain montre un BFR de montée en charge supérieur à la moyenne bilancielle…",
                key=f"s2_mpb_{d['id']}",
            )

            b_f2 = evaluer_etude_sectorielle(d)
            kf1, kf2, kf3, kf4 = st.columns(4)
            kf1.metric("Besoin a priori (Bilanciel)", f"{b_f2['besoin_apriori_ke']:.0f} k€", f"Cap. bancaire : {b_f2['cap_banque_res_ke']:.0f} k€", delta_color="off")
            kf2.metric("Besoin retenu (après bench.)", f"{b_f2['gap_unit_retenu_ke']:.0f} k€", f"Pondération : {d['filiere_ponderation_bench_pct']:+.0f} %", delta_color="off")
            kf3.metric("Equity Gap agrégé filière", f"{b_f2['equity_gap_filiere_me']:.1f} M€", f"{d['nb_structures_financables_filiere']} structures", delta_color="off")
            kf4.metric("Enveloppe potentielle CDC", f"{b_f2['enveloppe_cdc_me']:.1f} M€", f"+ {b_f2['enveloppe_coinv_me']:.1f} M€ co-inv.", delta_color="off")

            st.markdown("---")
            st.subheader("3. Recommandation automatique des véhicules financiers")
            v_col1, v_col2 = st.columns([3.2, 1.0])
            v_col1.info(
                f"**Préconisation automatique ({d['secteur']}) :** {' + '.join(b_f2['vehicules_auto'])}  \n"
                f"**Pourquoi :** {b_f2['motif_vehicules_auto']}"
            )
            if v_col2.button("Appliquer la recommandation auto", key=f"s2_btn_va_{d['id']}"):
                d["vehicules_recommandes"] = list(b_f2["vehicules_auto"])
                st.rerun()

            d["vehicules_recommandes"] = st.multiselect(
                "Véhicules financiers retenus pour cette filière (modifiables) :",
                options=VEHICULES_FILIERE,
                default=[v for v in d["vehicules_recommandes"] if v in VEHICULES_FILIERE],
                key=f"s2_veh_{d['id']}",
            )
            d["commentaire_vehicules"] = st.text_area(
                "Commentaire / Nuance sur les véhicules financiers retenus (optionnel) :",
                value=str(d.get("commentaire_vehicules", "")),
                placeholder="Ex. Privilégier les titres associatifs sur les structures loi 1901 et les actions en pari-passu sur les SAS ESUS…",
                height=68,
                key=f"s2_cveh_{d['id']}",
            )
        else:
            st.subheader("2. Nature de l'investissement, État de l'outil productif & Modèle de la cible")
            ni1, ni2, ni3 = st.columns([1.3, 1.0, 1.0])
            d["nature_investissement"] = ni1.selectbox("Finalité de l'investissement :", NATURES_INVESTISSEMENT, index=NATURES_INVESTISSEMENT.index(d["nature_investissement"]), key=f"s2_nat_{d['id']}")
            d["taux_usure_outil_pct"] = ni2.slider("Taux d'usure des immobilisations (%)", 0.0, 100.0, float(d["taux_usure_outil_pct"]), 2.0, help="Amortissements cumulés / Immobilisations brutes (> 70 % = outil vieillissant).", key=f"s2_usure_{d['id']}")
            d["part_capex_renouvellement_pct"] = ni3.slider("Part du CAPEX dédiée au renouvellement (%)", 0.0, 100.0, float(d["part_capex_renouvellement_pct"]), 5.0, key=f"s2_pren_{d['id']}")

            opts_out = [x[0] for x in PALIERS_SECTORIELS["etat_outil_productif"]]
            sel_out = st.selectbox("État opérationnel de l'outil de production actuel :", opts_out, index=int(d["palier_outil_idx"]), key=f"s2_pout_{d['id']}")
            d["palier_outil_idx"] = opts_out.index(sel_out)

            mp1, mp2, mp3 = st.columns(3)
            d["ebitda_cible_pct"] = mp1.slider(f"EBITDA cible (% — pairs : {s_meta_2['ebitda_median_pct']}%)", -10.0, 60.0, float(d["ebitda_cible_pct"]), 0.5, key=f"s2_eb_{d['id']}")
            d["part_revenus_recurrents_pct"] = mp2.slider(f"CA récurrent (% — pairs : {s_meta_2['recurrence_mediane_pct']:.0f}%)", 0.0, 100.0, float(d["part_revenus_recurrents_pct"]), 2.0, key=f"s2_rec_{d['id']}")
            d["concentration_top3_pct"] = mp3.slider(f"Top 3 clients (% — pairs : {s_meta_2['concentration_top3_median_pct']:.0f}%)", 5.0, 100.0, float(d["concentration_top3_pct"]), 1.0, key=f"s2_top3_{d['id']}")

            opts_pip = [x[0] for x in PALIERS_SECTORIELS["solidite_pipeline"]]
            sel_pip = st.selectbox("Sécurisation du pipeline :", opts_pip, index=int(d["palier_pipeline_idx"]), key=f"s2_ppip_{d['id']}")
            d["palier_pipeline_idx"] = opts_pip.index(sel_pip)

            st.markdown("---")
            st.subheader("3. Financement non servi & Gearing de la cible")
            fn1, fn2, fn3 = st.columns(3)
            with fn1:
                d["besoin_capex_corporel_ke"] = st.number_input("CAPEX corporel (k€)", min_value=0.0, value=float(d["besoin_capex_corporel_ke"]), step=50.0, key=f"s2_cap_{d['id']}")
                d["besoin_bfr_immat_montee_ke"] = st.number_input("BFR & immatériel (k€)", min_value=0.0, value=float(d["besoin_bfr_immat_montee_ke"]), step=50.0, key=f"s2_bfr_{d['id']}")
                d["apport_autofin_subv_ke"] = st.number_input("Autofinancement & subventions (k€)", min_value=0.0, value=float(d["apport_autofin_subv_ke"]), step=25.0, key=f"s2_sub_{d['id']}")
            with fn2:
                d["fonds_propres_existants_ke"] = st.number_input("Fonds propres T0 (k€)", min_value=0.0, value=float(d["fonds_propres_existants_ke"]), step=50.0, key=f"s2_fp0_{d['id']}")
                d["dette_existante_ke"] = st.number_input("Dettes MLT T0 (k€)", min_value=0.0, value=float(d["dette_existante_ke"]), step=50.0, key=f"s2_dt0_{d['id']}")
                d["dette_bancaire_accordee_ke"] = st.number_input("Nouvelle dette bancaire (k€)", min_value=0.0, value=float(d["dette_bancaire_accordee_ke"]), step=50.0, key=f"s2_dtn_{d['id']}")
            with fn3:
                d["ticket_cdc_envisage_ke"] = st.number_input("Ticket CDC envisagé (k€)", min_value=0.0, value=float(d["ticket_cdc_envisage_ke"]), step=50.0, key=f"s2_cdc_{d['id']}")
                d["co_investisseur_pari_passu_ke"] = st.number_input("Co-investisseurs pari-passu (k€)", min_value=0.0, value=float(d["co_investisseur_pari_passu_ke"]), step=50.0, key=f"s2_coi_{d['id']}")

        d["commentaire_financement"] = st.text_area("Commentaire général Financement & Modèles :", value=str(d["commentaire_financement"]), height=70, key=f"s2_cf_{d['id']}")

    # -------------------------------------------------------------------------
    # ONGLET 3 : PROSPECTIVE IA (SOURCES EXPLICITES + TAUX D'ADOPTION EN MODE 2)
    # -------------------------------------------------------------------------
    with t3:
        s_meta_3 = SECTEURS_REFERENTIEL[d["famille_cible"]][d["secteur"]]
        st.subheader("Prospective IA à 3–5 ans" + (" — Emplois & Maturité de la Filière" if mode_fil else " — Équipes de la Cible"))
        st.info(
            f"**Sources exposition métiers & coûts (partie haute) :** {s_meta_3['source_ia_exposition']}.  \n"
            f"**Sources adoption IA sectorielle :** {s_meta_3['source_ia_adoption']}."
        )

        if mode_fil:
            ia1, ia2, ia3 = st.columns(3)
            d["etp_totaux_filiere"] = ia1.number_input("Effectif total estimé de la filière sur la zone (ETP)", 10, 1000000, int(d["etp_totaux_filiere"]), 200, key=f"s3_etpf_{d['id']}")
            d["part_etp_admin_support_pct"] = ia2.slider("Part fonctions support / admin (%)", 5.0, 70.0, float(d["part_etp_admin_support_pct"]), 1.0, key=f"s3_padm_{d['id']}")
            d["part_etp_coeur_transformable_pct"] = ia3.slider("Part cœur métier outillable IA (%)", 5.0, 80.0, float(d["part_etp_coeur_transformable_pct"]), 1.0, key=f"s3_pco_{d['id']}")
        else:
            ia1, ia2, ia3, ia4 = st.columns(4)
            d["etp_totaux"] = ia1.number_input("Effectif de la cible (ETP)", min_value=1.0, value=float(d["etp_totaux"]), step=2.0, key=f"s3_etp_{d['id']}")
            d["masse_salariale_ke_an"] = ia2.number_input("Masse salariale cible (k€/an)", min_value=20.0, value=float(d["masse_salariale_ke_an"]), step=50.0, key=f"s3_ms_{d['id']}")
            d["part_etp_admin_support_pct"] = ia3.slider("Part fonctions support (%)", 5.0, 70.0, float(d["part_etp_admin_support_pct"]), 1.0, key=f"s3_padm_{d['id']}")
            d["part_etp_coeur_transformable_pct"] = ia4.slider("Part cœur métier outillable (%)", 5.0, 80.0, float(d["part_etp_coeur_transformable_pct"]), 1.0, key=f"s3_pco_{d['id']}")

        scen_list = list(SCENARIOS_IA.keys())
        d["scenario_ia"] = st.radio("Scénario prospectif à 3–5 ans :", scen_list, index=scen_list.index(d["scenario_ia"]), key=f"s3_scen_{d['id']}")

        if mode_fil:
            ad1, ad2 = st.columns([1.4, 1.2])
            d["taux_adoption_ia_filiere_pct"] = ad1.slider(
                f"Taux d'adoption IA observé dans la filière (%) — pré-rempli : {s_meta_3['taux_adoption_ia_filiere_pct']:.0f} %",
                0.0,
                90.0,
                float(d["taux_adoption_ia_filiere_pct"]),
                1.0,
                help=f"Source : {s_meta_3['source_ia_adoption']}. Détermine automatiquement le niveau de maturité IA de la filière.",
                key=f"s3_adp_{d['id']}",
            )
            _, lbl_adp, pts_adp = maturite_ia_depuis_adoption(float(d["taux_adoption_ia_filiere_pct"]))
            ad2.metric("Maturité IA déduite automatiquement", lbl_adp.split(" — ")[0], f"{lbl_adp.split(' — ')[1]} ({pts_adp:.0f} pts)", delta_color="off")
        else:
            opts_ia = [x[0] for x in PALIERS_SECTORIELS["maturite_ia"]]
            sel_ia = st.selectbox("Maturité actuelle de la cible face à l'IA (constatée en audit) :", opts_ia, index=int(d["palier_ia_idx"]), key=f"s3_pia_{d['id']}")
            d["palier_ia_idx"] = opts_ia.index(sel_ia)

        d["ia_souveraine_conformite_ok"] = st.checkbox("Cadre IA souveraine, RGPD, AI Act & supervision humaine intégré", value=bool(d["ia_souveraine_conformite_ok"]), key=f"s3_souv_{d['id']}")

        b_ia = evaluer_etude_sectorielle(d)
        if mode_fil:
            ik1, ik2, ik3 = st.columns(3)
            ik1.metric("ETP filière exposés IA", f"{int(b_ia['etp_exposes_ia'])} ETP", f"{b_ia['pct_etp_exposes']:.0f} % de la filière", delta_color="off")
            ik2.metric("Budget Formation IA filière", f"{b_ia['budget_form_ia_me']:.1f} M€", "Reskilling / Upskilling", delta_color="off")
            ik3.metric("Budget Outillage IA filière", f"{b_ia['budget_equip_ia_me']:.1f} M€", f"Total : {b_ia['investissement_total_ia_me']:.1f} M€", delta_color="off")
        else:
            ik1, ik2, ik3, ik4 = st.columns(4)
            ik1.metric("ETP cible à accompagner", f"{b_ia['etp_exposes_ia']:.1f} ETP", f"{b_ia['pct_etp_exposes']:.0f} %", delta_color="off")
            ik2.metric("Budget Formation", f"{b_ia['budget_form_ia_ke']:.1f} k€", delta_color="off")
            ik3.metric("Budget Outillage", f"{b_ia['budget_equip_ia_ke']:.1f} k€", delta_color="off")
            ik4.metric("Capacité dégagée", f"+{b_ia['gain_prod_pondere_pct']:.1f} %", f"~{b_ia['valeur_capacite_redeployable_ke_an']:.0f} k€/an", delta_color="off")

        st.dataframe(pd.DataFrame(b_ia["tableau_scenarios_ia"]), use_container_width=True)
        d["commentaire_ia"] = st.text_area("Observations IA & Compétences :", value=str(d["commentaire_ia"]), height=70, key=f"s3_cia_{d['id']}")

    # -------------------------------------------------------------------------
    # ONGLET 4 : SYNTHÈSE ENTIÈREMENT ADAPTÉE + TRANSPARENCE FORMULES & SOURCES
    # -------------------------------------------------------------------------
    with t4:
        b = evaluer_etude_sectorielle(d)

        if mode_fil:
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Score Attractivité Filière", f"{b['score_final']:.1f} / 100", f"{b['ecart_seuil']:+.1f} pt vs seuil 65")
            k2.metric("Equity Gap Agrégé Filière", f"{b['equity_gap_filiere_me']:.1f} M€", f"{b['gap_unit_retenu_ke']:.0f} k€/struct. (a priori {b['besoin_apriori_ke']:.0f})", delta_color="off")
            k3.metric("Enveloppe Potentielle CDC", f"{b['enveloppe_cdc_me']:.1f} M€", f"+ {b['enveloppe_coinv_me']:.1f} M€ co-investisseurs", delta_color="off")
            k4.metric("Besoin Adaptation IA Filière", f"{b['investissement_total_ia_me']:.1f} M€", f"Adoption {d['taux_adoption_ia_filiere_pct']:.0f}% • {int(b['etp_exposes_ia'])} ETP", delta_color="off")

            with st.expander("Transparence des calculs, Seuils & Sources (Cliquer pour afficher en comité)"):
                st.dataframe(pd.DataFrame(TABLE_SEUILS_FILIERE), use_container_width=True)
                st.caption(b["explication_note"])
                st.dataframe(pd.DataFrame(TABLE_FORMULES_CALCUL), use_container_width=True)
                st.dataframe(pd.DataFrame(TABLE_SOURCES_STATISTIQUES), use_container_width=True)

            st.success("**À retenir — Thèse d'investissement sectorielle (BDC 3) :**\n\n" + b["synthese_retenir"])

            st.markdown("---")
            st.subheader("1. Profil macro-sectoriel sur 5 axes")
            ax_l, ax_r = st.columns([1.05, 1.15])
            with ax_l:
                for ax in b["axes_5"]:
                    st.markdown(f"**{ax['Axe stratégique']}** — `{ax['Dossier (/100)']:.0f}/100`")
                    st.progress(int(min(100, max(0, round(ax["Dossier (/100)"])))))
            with ax_r:
                st.dataframe(pd.DataFrame(b["axes_5"]), use_container_width=True)

            st.markdown("---")
            df_p_idx = b["df_proj"].set_index("Période")
            g1, g2 = st.columns(2)
            with g1:
                st.subheader("Évolution du marché adressable de la filière (M€)")
                st.line_chart(df_p_idx[["Marché adressable filière — SAM (M€)"]])
            with g2:
                st.subheader("Déploiement cumulé de l'enveloppe CDC estimée (M€)")
                st.line_chart(df_p_idx[["Déploiement cumulé enveloppe CDC (M€)"]])

        else:
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Score Instruction Cible", f"{b['score_final']:.1f} / 100", f"{b['ecart_seuil']:+.1f} pt vs seuil 65")
            k2.metric("Position vs Médiane France", f"{b['ecart_pairs']:+.1f} pt", f"Médiane : {b['score_median_pairs']:.1f}/100", delta_color="off")
            k3.metric("Gap Financier Non Servi", f"{b['gap_non_servi_ke']:.0f} k€", f"Gearing post-op : {b['gearing_apres_op_x']:.2f}x", delta_color="off")
            k4.metric("Enveloppe Adaptation IA", f"{b['investissement_total_ia_ke']:.0f} k€", f"{b['etp_exposes_ia']:.1f} ETP accompagnés", delta_color="off")

            with st.expander("Transparence des calculs, Seuils & Sources (Cliquer pour afficher en comité)"):
                st.dataframe(pd.DataFrame(TABLE_SEUILS_CIBLE), use_container_width=True)
                st.caption(b["explication_note"])
                st.dataframe(pd.DataFrame(TABLE_FORMULES_CALCUL), use_container_width=True)
                st.dataframe(pd.DataFrame(TABLE_SOURCES_STATISTIQUES), use_container_width=True)

            st.success("**À retenir — Synthèse d'instruction sur cible :**\n\n" + b["synthese_retenir"])

            if b["plafond_actif"]:
                st.error("Plafonnement actif (59/100 max) : point de blocage majeur détecté (fuite en avant sur outil obsolète, impasse financière ou modèle déficitaire).")

            st.markdown("---")
            st.subheader("1. Comparaison de la cible aux ratios médians français")
            st.dataframe(pd.DataFrame(b["comparatif_pairs"]), use_container_width=True)

            st.markdown("---")
            st.subheader("2. Profil sur les 5 axes (Cible vs Médiane vs Top 10 %)")
            ax_l, ax_r = st.columns([1.05, 1.15])
            with ax_l:
                for ax in b["axes_5"]:
                    st.markdown(f"**{ax['Axe stratégique']}** — `{ax['Dossier (/100)']:.0f}/100` *(Médiane {ax['Médiane pairs (/100)']:.0f})*")
                    st.progress(int(min(100, max(0, round(ax["Dossier (/100)"])))))
            with ax_r:
                st.dataframe(pd.DataFrame(b["axes_5"]), use_container_width=True)

            st.markdown("---")
            df_p_idx = b["df_proj"].set_index("Période")
            g1, g2 = st.columns(2)
            with g1:
                st.subheader("Trajectoire CA Cible vs Croissance marché (k€)")
                st.line_chart(df_p_idx[["CA projeté cible (k€)", "Trajectoire croissance marché (k€)"]])
            with g2:
                st.subheader("Capacité dégagée par l'IA (k€/an)")
                st.line_chart(df_p_idx[["Gain capacité IA (k€/an)"]])

        st.markdown("---")
        st.subheader("Conditions de validation, Points de blocage & Vigilances")
        cc1, cc2 = st.columns(2)
        with cc1:
            for c in b["conditions_liste"]:
                st.markdown(f"- {'✅' if c['validee'] else '❌'} **{c['libelle']}** — {c['detail']}")
        with cc2:
            if b["red_flags"]:
                for rf in b["red_flags"]:
                    st.error(f"Red Flag : {rf}")
            else:
                st.success("Aucun point de blocage rédhibitoire.")
            for vg in b["vigilances"]:
                st.warning(f"Vigilance : {vg}")

        st.markdown("---")
        st.subheader("Livrables modifiables & Exports (incluant l'onglet Formules_et_Sources)")
        if not str(d.get("avis_editable") or "").strip():
            d["avis_editable"] = b["avis_defaut"]
        if st.button("Actualiser la note complète avec les derniers paramètres", key=f"s4_rg_a_{d['id']}"):
            d["avis_editable"] = b["avis_defaut"]
            st.rerun()
        d["avis_editable"] = st.text_area(
            "Note de Doctrine Sectorielle (Mode 2) / Note d'Avis sur Cible (Mode 1) :",
            value=str(d["avis_editable"]),
            height=210,
            key=f"s4_ta_a_{d['id']}",
        )

        b_exp = evaluer_etude_sectorielle(d)
        slug = d["nom_etude"].lower().replace(" ", "_")[:45]
        ex1, ex2, ex3, ex4 = st.columns(4)
        ex1.download_button("Télécharger la note (.md)", data=b_exp["avis_retenu"].encode("utf-8"), file_name=f"note_{slug}.md", mime="text/markdown")
        ex2.download_button("Tableur ouvert + Formules (.xlsx)", data=build_excel_sectoriel(d, b_exp), file_name=f"archetype_sectoriel_{slug}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        ex3.download_button("Rapport imprimable A4 (.html)", data=build_tbi_sectoriel_html(d, b_exp).encode("utf-8"), file_name=f"TBI_SECTORIEL_{slug}.html", mime="text/html")
        if ex4.button("Sauvegarder dans Supabase", key=f"s4_sb_{d['id']}"):
            if save_sect_to_supabase(sb_client, d, b_exp):
                st.success("Étude enregistrée dans Supabase (archetype_sectoriel).")
            else:
                st.warning("Supabase non configuré ou table absente : conservé en session locale.")
