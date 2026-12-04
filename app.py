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
    page_title="Archétype Sectoriel — Études de Marché, Benchmark, Gearing & Prospective IA",
    layout="wide",
)

NOM_SOLUTION = "Archétype Sectoriel"
SURTITRE_SERIE = "SÉRIE ARCHÉTYPE • ÉTUDES DE MARCHÉ, BENCHMARK STRATÉGIQUE, FINANCEMENT & PROSPECTIVE IA"
SIGNATURE_SOLUTION = (
    "Analyser la profondeur de marché, les modèles, le besoin de financement non servi (gearing), "
    "la nature de l'investissement et l'impact de l'IA sur les métiers — France entière."
)
MENTION_IDENTITE = (
    "Archétype Sectoriel — Études de marché flash, courtes & études sectorielles stratégiques "
    "(Entreprises, Collectivités/EPL & ESS/Formation) • Données INSEE/DARES/DREES, Gearing & Prospective IA."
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
    "2. Étude Stratégique de Filière (panorama, modèles, besoins non servis & doctrine)",
]

NATURES_INVESTISSEMENT = [
    "Développement / Conquête de nouveaux marchés / Essaimage",
    "Renouvellement / Modernisation de l'appareil de production",
    "Opération mixte (Modernisation de l'outil + Développement)",
    "Croissance externe / Reprise d'activité ou d'actifs",
]

ECHELLES_ZONE_GEO: Dict[str, Tuple[float, str]] = {
    "1. Bassin de vie local / Agglomération (~25 % de la région)": (0.25, "Pertinent pour un équipement de proximité (crèche, tiers-lieu, agence locale)."),
    "2. Échelle Départementale (~45 % de la région)": (0.45, "Pertinent pour une SIAE, un organisme de formation départemental ou une PME B2B."),
    "3. Échelle Régionale complète (100 % de la région)": (1.00, "Pertinent pour un réseau multi-sites, un CFA régional ou une foncière territoriale."),
}

CRENEAUX_OFFRE_SAM: Dict[str, Tuple[float, str]] = {
    "1. Offre de niche très pointue (~8 % du marché total de la zone)": (0.08, "Ex. formation sur un seul métier rare, habitat spécifique très ciblé."),
    "2. Spécialité métier ciblée (~20 % du marché total de la zone)": (0.20, "Ex. formation BTP/industrie uniquement, SIAE spécialisée logistique/réemploi."),
    "3. Offre multi-segments large (~38 % du marché total de la zone)": (0.38, "Ex. organisme de formation multi-filières, ESN ou industriel diversifié."),
    "4. Offre généraliste couvrant la quasi-totalité du secteur (~65 %)": (0.65, "Ex. opérateur généraliste régional ou service d'intérêt général large."),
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
            "Structure jeune ou projet en création : les banques prêtent peu sans historique (gearing soutenable ~0,8x). "
            "Il faut au moins 40 % de fonds propres / quasi-fonds propres."
        ),
    },
    "2. Développement / Structure établie (0,5 à 10 M€, 15 à 150 ETP)": {
        "code": "etabli",
        "gearing_max_tolere": 1.30,
        "part_fp_minimale_pct": 30.0,
        "concentration_alerte_pct": 35.0,
        "explication": (
            "Modèle déjà prouvé qui change d'échelle ou ouvre de nouveaux sites : effet de levier bancaire mobilisable "
            "(gearing soutenable ~1,3x) sous réserve d'un socle de fonds propres / quasi-fonds propres >= 30 %."
        ),
    },
    "3. Opérateur structurant / ETI / Réseau (> 10 M€, > 150 ETP)": {
        "code": "structurant",
        "gearing_max_tolere": 1.80,
        "part_fp_minimale_pct": 25.0,
        "concentration_alerte_pct": 30.0,
        "explication": (
            "Acteur solide multi-sites disposant d'actifs ou de flux mutualisés : accès élargi au crédit bancaire long terme "
            "(gearing soutenable jusqu'à 1,8x) avec un socle propre >= 25 %."
        ),
    },
}

SECTEURS_REFERENTIEL: Dict[str, Dict[str, Dict[str, Any]]] = {
    "ESS, Inclusion & Formation (Périmètre Lot 6 CDC & Économie sociale)": {
        "Inclusion dans l'emploi (SIAE, EA, ESAT, STPA)": {
            "naf_defaut": "88.99B",
            "marche_national_me": 5200.0,
            "unite_tarif": "€ HT / heure de prestation B2B",
            "tarif_median_fr": 24.0,
            "source_tarif": "Repères réseaux IAE / Entreprises Adaptées (facturation prestations logistique, espaces verts, réemploi)",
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
            "exposition_ia_admin_pct": 22.0,
            "exposition_ia_coeur_pct": 18.0,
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
            "unite_tarif": "€ / heure-stagiaire",
            "tarif_median_fr": 22.0,
            "source_tarif": "Référentiel France Compétences (coûts horaires moyens OPCO / marchés publics / alternance)",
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
            "exposition_ia_admin_pct": 35.0,
            "exposition_ia_coeur_pct": 45.0,
            "cout_form_ia_etp_ke": 2.2,
            "cout_equip_ia_etp_ke": 1.6,
            "etalon_nom": "Top 10 % — CFA / École des métiers en tension hybride (IA pédagogique maîtrisée)",
            "etalon_scores": [90.0, 88.0, 85.0, 88.0, 92.0],
            "mediane_scores": [64.0, 60.0, 57.0, 58.0, 52.0],
            "modeles_types": [
                {"Modèle type": "Organisme de formation associative local", "Revenus dominants": "Commandes publiques Régions / France Travail", "Gouvernance": "Association loi 1901", "Gearing typique": "0,4x", "Réplicabilité": "Faible (appels d'offres locaux)", "Limite principale": "Forte exposition aux baisses CPF/marchés publics"},
                {"Modèle type": "CFA / École de production sectorielle", "Revenus dominants": "OPCO / Apprentissage (70%) + entreprises (30%)", "Gouvernance": "Paritaire / Branche / SCIC", "Gearing typique": "0,9x", "Réplicabilité": "Forte sur bassins industriels", "Limite principale": "CAPEX plateaux techniques élevé"},
                {"Modèle type": "EdTech / Réseau national certifiant ESUS", "Revenus dominants": "Mix B2B grands comptes + OPCO + alternance", "Gouvernance": "SAS ESS / Société à Mission", "Gearing typique": "1,1x", "Réplicabilité": "Très élevée (plateforme + campus)", "Limite principale": "Obsolescence rapide des contenus face à l'IA"},
            ],
            "source_stat": "France Compétences (comptes de la formation), DARES & Xerfi Formation",
        },
        "Tiers-lieux d'innovation sociale & Économie locale": {
            "naf_defaut": "82.11Z",
            "marche_national_me": 1600.0,
            "unite_tarif": "€ HT / mois par poste résident",
            "tarif_median_fr": 180.0,
            "source_tarif": "Baromètre France Tiers-Lieux (redevance mensuelle moyenne poste/atelier hors grandes métropoles)",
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
            "exposition_ia_admin_pct": 28.0,
            "exposition_ia_coeur_pct": 22.0,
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
            "unite_tarif": "€ / heure-enfant (coût de revient / PSU)",
            "tarif_median_fr": 9.5,
            "source_tarif": "Observatoire national de la petite enfance CNAF / DREES (coût horaire médian EAJE)",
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
            "exposition_ia_admin_pct": 25.0,
            "exposition_ia_coeur_pct": 12.0,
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
            "unite_tarif": "€ HT / m² / an (loyer économique maîtrisé)",
            "tarif_median_fr": 110.0,
            "source_tarif": "Réseau des Foncières Solidaires / IEIF (loyer annuel locaux ESS / habitat accompagné)",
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
            "exposition_ia_admin_pct": 30.0,
            "exposition_ia_coeur_pct": 15.0,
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
            "unite_tarif": "€ HT / heure atelier ou production",
            "tarif_median_fr": 68.0,
            "source_tarif": "Enquêtes coûts horaires PMI / Sous-traitance industrielle France (INSEE / UIMM)",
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
            "exposition_ia_admin_pct": 32.0,
            "exposition_ia_coeur_pct": 26.0,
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
            "unite_tarif": "€ HT / jour facturé (TJM moyen)",
            "tarif_median_fr": 650.0,
            "source_tarif": "Baromètre Numeum / Syntec Conseil & Ingénierie (TJM médian PME B2B en région/France)",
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
            "exposition_ia_admin_pct": 45.0,
            "exposition_ia_coeur_pct": 55.0,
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
            "unite_tarif": "€ / mois par résident (redevance hébergement & services)",
            "tarif_median_fr": 1450.0,
            "source_tarif": "DREES / IEIF Résidences services & habitat géré intermédiaire",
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
            "exposition_ia_admin_pct": 28.0,
            "exposition_ia_coeur_pct": 16.0,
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
            "unite_tarif": "€ HT / nuitée ou panier moyen visiteur",
            "tarif_median_fr": 95.0,
            "source_tarif": "Atout France / Insee Tourisme (prix moyen hébergement 3* / équipement loisirs régional)",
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
            "exposition_ia_admin_pct": 34.0,
            "exposition_ia_coeur_pct": 24.0,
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
    "maturite_ia": [
        ("Niveau 1 (20 pts) — Aucune réflexion IA ; usages sauvages non encadrés (risque RGPD / perte de compétitivité)", 20.0),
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

TABLE_SEUILS_SECT = [
    {"Tranche (/100)": "Moins de 48 / 100", "Orientation": "Défavorable / Risque marché ou modèle critique", "Lecture stratégique": "Marché saturé, modèle déficitaire, fuite en avant sur outil obsolète ou impasse financière."},
    {"Tranche (/100)": "De 48 à 64,9 / 100", "Orientation": "Vigilance / À restructurer", "Lecture stratégique": "Potentiel réel mais points de blocage à lever. Plafond à 59/100 en cas de Red Flag bloquant."},
    {"Tranche (/100)": "À partir de 65 / 100 (Seuil)", "Orientation": "Positif (ou Positif sous condition)", "Lecture stratégique": "Fondamentaux de marché, outil productif, structuration financière et trajectoire métiers validés."},
    {"Tranche (/100)": "90 / 100 et plus", "Orientation": "Référence Sectorielle (Top 10 %)", "Lecture stratégique": "Acteur leader résilient combinant avantage comparatif fort, outil à niveau, revenus sécurisés et anticipation IA."},
]

LEXIQUE_SECTORIEL: List[Tuple[str, str, str]] = [
    (
        "Entité Cible vs Étude Stratégique de Filière (Périmètre CDC Lot 6)",
        "Les BDC 1 & 2 (et missions de conseil/investissement) portent sur une entité précise avant entrée au capital ou financement. Le BDC 3 (étude sectorielle stratégique) analyse une filière dans son ensemble via des modèles types, le besoin de financement non servi et l'impact de l'IA sur les métiers pour éclairer la doctrine d'investissement.",
        "À retenir : l'outil s'adapte aux deux postures — audit d'un dossier individuel ou analyse structurante d'une filière.",
    ),
    (
        "Renouvellement de l'appareil de production vs Conquête de nouveaux marchés",
        "Un investissement peut viser à moderniser/remplacer un outil de production vieillissant (taux d'usure comptable = amortissements cumulés / immobilisations brutes > 70 %) ou à financer un développement commercial. Lancer une conquête de nouveaux marchés sur un outil obsolète sans budget de renouvellement crée un risque de panne, de non-qualité et d'absorption des fonds levés par l'exploitation courante.",
        "À retenir : Archétype Sectoriel détecte automatiquement cet écart et adapte l'exigence de croissance du CA lorsqu'il s'agit d'un projet de modernisation.",
    ),
    (
        "Fondement et justification des coefficients de pondération",
        "Les poids des 5 axes sont calibrés selon les caractéristiques économiques de chaque secteur (concurrence, intensité capitalistique, part de marchés/conventions, exposition de l'emploi à l'IA) et affichés lisiblement avec leur justification.",
        "À retenir : la transparence des critères évite toute contestation ; un mode expert permet d'ajuster les poids en motivant l'écart.",
    ),
    (
        "TAM / SAM / Part de marché cible & Tarification",
        "TAM = dépense totale sur le territoire ; SAM = marché réellement accessible sur le créneau d'activité ; Part de marché = CA visé / SAM. Les tarifs médians français sont pré-remplis par secteur et ajustables selon vos relevés locaux.",
        "À retenir : viser plus de 25-35 % du SAM local signale un plan commercial à challenger.",
    ),
    (
        "Gearing & Besoin de financement non servi ('Financing Gap')",
        "Le gearing (Dettes / Fonds propres) mesure le levier d'endettement. Le besoin non servi correspond à la part du projet que la banque ne finance pas (BFR de montée en charge, immatériel, plafond de levier) et que le haut de bilan (CDC, co-investisseurs en pari-passu) vient combler.",
        "À retenir : relie directement l'analyse sectorielle aux besoins en fonds propres et quasi-fonds propres.",
    ),
    (
        "Impact de l'IA sur les métiers, AI Act & Supervision humaine",
        "Simule à 3-5 ans l'évolution des fonctions support et cœur de métier, chiffre les budgets de formation et d'équipement nécessaires et intègre le cadre IA souveraine / RGPD / AI Act.",
        "À retenir : évalue autant l'effort de montée en compétences que la capacité dégagée.",
    ),
]


# =============================================================================
# STYLE & BANDEAU BLEU SÉRIE ARCHÉTYPE (LISERÉ AMBRE SECTORIEL)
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
            min-width: 260px;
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
    mediane_sect: Optional[float] = None,
    gap_ke: Optional[float] = None,
    statut: Optional[str] = None,
) -> None:
    t_esc = html.escape(titre)
    st_esc = html.escape(sous_titre)
    kicker_esc = html.escape(f"{SURTITRE_SERIE} — {NOM_SOLUTION.upper()}")

    right_html = ""
    if score is not None and statut is not None:
        st_clean = html.escape(statut)
        badge_cls = "arch-badge"
        if "Vigilance" in statut or "condition" in statut:
            badge_cls = "arch-badge arch-badge-warn"
        elif "Défavorable" in statut or "critique" in statut:
            badge_cls = "arch-badge arch-badge-ko"
        med_txt = f"Médiane pairs : {mediane_sect:.0f}/100" if mediane_sect is not None else ""
        gap_txt = f" • Gap non servi : {gap_ke:.0f} k€" if gap_ke is not None else ""
        right_html = (
            f"<div class='arch-kpi-box'>"
            f"<div class='arch-score'>{score:.1f} <span style='font-size:15px;font-weight:600;color:#bfdbfe;'>/ 100</span></div>"
            f"<div class='arch-delta'>{med_txt}{gap_txt}</div>"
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
# UTILITAIRES, OPEN DATA ANTI-429 & SUPABASE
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
                headers={"User-Agent": "Mozilla/5.0 ArchetypeSectoriel-Analytics/2.1", "Accept": "application/json"},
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
        d["type_mission"] = TYPES_MISSION[2]

    tailles = list(GABARITS_CIBLE.keys())
    if d.get("gabarit") not in tailles:
        ancien_g = str(d.get("gabarit", ""))
        if "Amorçage" in ancien_g or "Émergent" in ancien_g:
            d["gabarit"] = tailles[0]
        elif "structurant" in ancien_g or "ETI" in ancien_g:
            d["gabarit"] = tailles[2]
        else:
            d["gabarit"] = tailles[1]

    if d.get("region") not in REGIONS_FRANCE:
        d["region"] = "Bretagne"

    zones_k = list(ECHELLES_ZONE_GEO.keys())
    if d.get("echelle_zone") not in zones_k:
        d["echelle_zone"] = zones_k[1]
    cren_k = list(CRENEAUX_OFFRE_SAM.keys())
    if d.get("creneau_sam") not in cren_k:
        d["creneau_sam"] = cren_k[1]

    d.setdefault("departement_code", "35")
    d.setdefault("zone_chalandise", "Ille-et-Vilaine & Bassin rennais (35)")
    d.setdefault("code_naf", s_meta["naf_defaut"])
    d["horizon_ans"] = max(3, min(10, s_int(d.get("horizon_ans"), 5)))
    d["preuves_terrain_ok"] = bool(d.get("preuves_terrain_ok", True))

    # Pondération : automatique par défaut, personnalisable en mode expert avec motif
    d["poids_personnalises"] = bool(d.get("poids_personnalises", False))
    d["poids_custom"] = normaliser_poids(d.get("poids_custom", {}), s_meta["poids"])
    d.setdefault("motif_poids_custom", "")

    # Onglet 1 : Marché & Tarifs
    tam_def, sam_def = calculer_tam_sam_auto(s_meta, d["region"], d["echelle_zone"], d["creneau_sam"])
    d["tam_zone_me"] = s_float(d.get("tam_zone_me"), tam_def)
    d["sam_adressable_me"] = s_float(d.get("sam_adressable_me"), sam_def)
    d["ca_actuel_ke"] = s_float(d.get("ca_actuel_ke"), 1250.0)
    d["ca_cible_horizon_ke"] = s_float(d.get("ca_cible_horizon_ke"), 2100.0)
    d["croissance_marche_locale_pct"] = s_float(d.get("croissance_marche_locale_pct"), float(s_meta["croissance_marche_an_pct"]))
    d["nb_concurrents_directs"] = max(0, s_int(d.get("nb_concurrents_directs"), 8))

    tar_med = float(s_meta["tarif_median_fr"])
    d["tarif_concurrent_ref"] = s_float(d.get("tarif_concurrent_ref"), tar_med)
    if "tarif_client_unitaire" in d:
        d["tarif_client_unitaire"] = s_float(d.get("tarif_client_unitaire"), tar_med)
    else:
        ec_old = s_float(d.get("ecart_prix_concurrence_pct"), 0.0)
        d["tarif_client_unitaire"] = round(tar_med * (1.0 + ec_old / 100.0), 2)

    ref_p = max(0.01, d["tarif_concurrent_ref"])
    d["ecart_prix_concurrence_pct"] = round(((d["tarif_client_unitaire"] - ref_p) / ref_p) * 100.0, 1)
    d["palier_diff_idx"] = max(0, min(4, s_int(d.get("palier_diff_idx"), 3)))
    if not isinstance(d.get("echantillon_acteurs"), list):
        d["echantillon_acteurs"] = []
    d["total_open_data_zone"] = s_int(d.get("total_open_data_zone"), 0)
    d.setdefault("commentaire_marche", "")

    # Onglet 2 : Nature de l'investissement, Appareil productif, Pipeline & Gearing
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

    # Onglet 3 : Prospective IA sur les métiers
    d["etp_totaux"] = s_float(d.get("etp_totaux"), 32.0)
    d["masse_salariale_ke_an"] = s_float(d.get("masse_salariale_ke_an"), 1150.0)
    d["part_etp_admin_support_pct"] = s_float(d.get("part_etp_admin_support_pct"), float(s_meta["exposition_ia_admin_pct"]))
    d["part_etp_coeur_transformable_pct"] = s_float(d.get("part_etp_coeur_transformable_pct"), float(s_meta["exposition_ia_coeur_pct"]))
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
            "id": "sect-formation-ia",
            "nom_etude": "Pôle Compétences & Reconversion Industrielle (Étude Stratégique Lot 6)",
            "perimetre_etude": PERIMETRES_ETUDE[1],
            "famille_cible": fams[0],
            "secteur": "Formation professionnelle & Compétences",
            "type_mission": TYPES_MISSION[2],
            "gabarit": tailles[1],
            "region": "Hauts-de-France",
            "departement_code": "59",
            "zone_chalandise": "Bassin industriel Hauts-de-France (59/62)",
            "code_naf": "85.59A",
            "tam_zone_me": 820.0,
            "sam_adressable_me": 164.0,
            "ca_actuel_ke": 1800.0,
            "ca_cible_horizon_ke": 3100.0,
            "nb_concurrents_directs": 11,
            "tarif_concurrent_ref": 22.0,
            "tarif_client_unitaire": 21.5,
            "palier_diff_idx": 3,
            "nature_investissement": NATURES_INVESTISSEMENT[2],
            "taux_usure_outil_pct": 54.0,
            "part_capex_renouvellement_pct": 45.0,
            "palier_outil_idx": 3,
            "ebitda_cible_pct": 9.5,
            "part_revenus_recurrents_pct": 64.0,
            "concentration_top3_pct": 29.0,
            "palier_pipeline_idx": 3,
            "besoin_capex_corporel_ke": 550.0,
            "besoin_bfr_immat_montee_ke": 450.0,
            "apport_autofin_subv_ke": 200.0,
            "fonds_propres_existants_ke": 320.0,
            "dette_existante_ke": 150.0,
            "dette_bancaire_accordee_ke": 250.0,
            "ticket_cdc_envisage_ke": 300.0,
            "co_investisseur_pari_passu_ke": 300.0,
            "etp_totaux": 42.0,
            "masse_salariale_ke_an": 1680.0,
            "part_etp_admin_support_pct": 30.0,
            "part_etp_coeur_transformable_pct": 48.0,
            "palier_ia_idx": 3,
            "commentaire_marche": "Forte demande non couverte sur les métiers d'électromécanique et maintenance décarbonée.",
            "commentaire_financement": "Refus bancaire sur l'ingénierie pédagogique et le BFR de montée en charge (450 k€) -> pertinent en quasi-fonds propres.",
            "commentaire_ia": "Bascule des formateurs vers le tutorat individualisé assisté par IA souveraine.",
        },
        {
            "id": "sect-siae-reemploi",
            "nom_etude": "Plateforme Territoriale Réemploi Bâtiment & SIAE",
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
            "id": "sect-pme-indus",
            "nom_etude": "SAS Ouest Automatisation & Services (Modernisation & Développement)",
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
# MOTEUR D'ANALYSE SECTORIELLE, OUTIL PRODUCTIF, GEARING & PROSPECTIVE IA
# =============================================================================
def evaluer_etude_sectorielle(d: Dict[str, Any]) -> Dict[str, Any]:
    s_meta = SECTEURS_REFERENTIEL[d["famille_cible"]][d["secteur"]]
    g_meta = GABARITS_CIBLE[d["gabarit"]]
    poids_def = s_meta["poids"]
    poids = normaliser_poids(d.get("poids_custom", {}), poids_def) if bool(d.get("poids_personnalises", False)) else dict(poids_def)

    mediane_vals = s_meta["mediane_scores"]
    etalon_vals = s_meta["etalon_scores"]
    horizon = max(3, s_int(d["horizon_ans"], 5))
    nat_inv = str(d.get("nature_investissement", NATURES_INVESTISSEMENT[0]))
    est_renouvellement = "Renouvellement" in nat_inv
    est_conquete = "Développement / Conquête" in nat_inv

    score_median_pairs = round(
        poids["marche"] * mediane_vals[0]
        + poids["modele"] * mediane_vals[1]
        + poids["pipeline"] * mediane_vals[2]
        + poids["financement"] * mediane_vals[3]
        + poids["ia"] * mediane_vals[4],
        1,
    )

    ref_tarif = max(0.01, s_float(d.get("tarif_concurrent_ref"), float(s_meta["tarif_median_fr"])))
    cli_tarif = max(0.0, s_float(d.get("tarif_client_unitaire"), ref_tarif))
    ecart_prix = round(((cli_tarif - ref_tarif) / ref_tarif) * 100.0, 1)
    d["ecart_prix_concurrence_pct"] = ecart_prix

    # 1. Axe Marché & Positionnement concurrentiel
    sam_ke = max(100.0, s_float(d["sam_adressable_me"]) * 1000.0)
    ca_t0 = max(0.0, s_float(d["ca_actuel_ke"]))
    ca_cible = max(ca_t0, s_float(d["ca_cible_horizon_ke"]))
    pdm_actuelle_pct = round((ca_t0 / sam_ke) * 100.0, 2)
    pdm_cible_pct = round((ca_cible / sam_ke) * 100.0, 2)
    tcac_cible_pct = round((((ca_cible / max(50.0, ca_t0)) ** (1.0 / float(horizon))) - 1.0) * 100.0, 1) if ca_t0 > 0 else 0.0

    pts_diff = palier_pts("diff_concurrentielle", d["palier_diff_idx"])
    croiss_m = s_float(d["croissance_marche_locale_pct"])
    bonus_dyn = min(15.0, max(-10.0, croiss_m * 2.2))
    # Si l'investissement vise d'abord le renouvellement de l'outil, la part de marché visée est moins pénalisée
    malus_pdm_irrealiste = 0.0
    if not est_renouvellement:
        malus_pdm_irrealiste = 18.0 if pdm_cible_pct > 35.0 else (8.0 if pdm_cible_pct > 25.0 else 0.0)
    axe_marche = round(min(95.0, max(20.0, 0.70 * pts_diff + 22.0 + bonus_dyn - malus_pdm_irrealiste)), 1)

    # 2. Axe Pertinence du Modèle économique & État de l'appareil productif
    ebitda_cib = s_float(d["ebitda_cible_pct"])
    ebitda_med = float(s_meta["ebitda_median_pct"])
    ratio_ebitda = min(1.35, max(0.2, ebitda_cib / max(1.0, ebitda_med)))
    bonus_prix = 6.0 if -12.0 <= ecart_prix <= 10.0 else -6.0
    pts_outil = palier_pts("etat_outil_productif", d["palier_outil_idx"])
    usure_pct = s_float(d["taux_usure_outil_pct"], 55.0)
    malus_usure = 10.0 if usure_pct > 75.0 else (4.0 if usure_pct > 65.0 else 0.0)
    # Si renouvellement de l'outil, le projet est conçu pour corriger l'usure : on neutralise le malus d'usure de départ
    if est_renouvellement:
        malus_usure = 0.0
        pts_outil = min(95.0, pts_outil + 12.0)

    score_modele_base = 22.0 + ratio_ebitda * 48.0 + bonus_prix
    axe_modele = round(min(95.0, max(20.0, 0.65 * score_modele_base + 0.35 * pts_outil - malus_usure)), 1)

    # 3. Axe Sécurisation du Pipeline & Portefeuille clients
    pts_pipe = palier_pts("solidite_pipeline", d["palier_pipeline_idx"])
    rec_pct = s_float(d["part_revenus_recurrents_pct"])
    conc_top3 = s_float(d["concentration_top3_pct"])
    seuil_conc = float(g_meta["concentration_alerte_pct"])
    malus_conc = 16.0 if conc_top3 > (seuil_conc + 15.0) else (8.0 if conc_top3 > seuil_conc else 0.0)
    axe_pipeline = round(min(95.0, max(20.0, 0.55 * pts_pipe + 0.45 * rec_pct + 8.0 - malus_conc)), 1)

    # 4. Axe Besoin de Financement Non Servi & Gearing
    besoin_brut_ke = round(max(0.0, s_float(d["besoin_capex_corporel_ke"])) + max(0.0, s_float(d["besoin_bfr_immat_montee_ke"])), 1)
    apport_interne_ke = round(max(0.0, s_float(d["apport_autofin_subv_ke"])), 1)
    besoin_net_externe_ke = round(max(0.0, besoin_brut_ke - apport_interne_ke), 1)

    fp_init = max(0.0, s_float(d["fonds_propres_existants_ke"]))
    dette_init = max(0.0, s_float(d["dette_existante_ke"]))
    dette_banque_new = max(0.0, s_float(d["dette_bancaire_accordee_ke"]))

    gearing_med = float(s_meta["gearing_median_x"])
    gearing_max = float(g_meta["gearing_max_tolere"])
    capacite_dette_std_ke = round(max(0.0, fp_init * gearing_med - dette_init), 1)

    gap_non_servi_ke = round(max(0.0, besoin_net_externe_ke - dette_banque_new), 1)

    ticket_cdc = max(0.0, s_float(d["ticket_cdc_envisage_ke"]))
    ticket_coinv = max(0.0, s_float(d["co_investisseur_pari_passu_ke"]))
    total_haut_bilan_mobilise_ke = round(ticket_cdc + ticket_coinv, 1)
    impasse_residuelle_ke = round(max(0.0, gap_non_servi_ke - total_haut_bilan_mobilise_ke), 1)

    fp_apres_op = round(fp_init + total_haut_bilan_mobilise_ke, 1)
    dette_apres_op = round(dette_init + dette_banque_new, 1)
    gearing_avant_x = round(dette_init / max(10.0, fp_init), 2)
    gearing_sans_haut_bilan_x = round((dette_init + besoin_net_externe_ke) / max(10.0, fp_init), 2)
    gearing_apres_op_x = round(dette_apres_op / max(10.0, fp_apres_op), 2)

    couverture_pct = 100.0 if gap_non_servi_ke <= 0 else min(100.0, round((total_haut_bilan_mobilise_ke / gap_non_servi_ke) * 100.0, 1))
    bonus_levier = 12.0 if gearing_apres_op_x <= gearing_max else -12.0
    axe_financement = round(min(95.0, max(20.0, 25.0 + 0.58 * couverture_pct + bonus_levier)), 1)

    # 5. Axe Impact prospectif de l'IA sur les métiers
    sc_ia = SCENARIOS_IA[d["scenario_ia"]]
    etp_tot = max(1.0, s_float(d["etp_totaux"]))
    ms_ke = max(10.0, s_float(d["masse_salariale_ke_an"]))
    part_adm = s_float(d["part_etp_admin_support_pct"]) / 100.0
    part_coeur = s_float(d["part_etp_coeur_transformable_pct"]) / 100.0

    etp_exposes_ia = round(etp_tot * min(0.95, (part_adm + part_coeur * 0.75) * float(sc_ia["mult_adoption"])), 1)
    pct_etp_exposes = round((etp_exposes_ia / etp_tot) * 100.0, 1)

    gain_prod_pondere_pct = round(
        (part_adm * float(sc_ia["gain_prod_admin_pct"]) + part_coeur * float(sc_ia["gain_prod_coeur_pct"]))
        * float(sc_ia["mult_adoption"]),
        1,
    )
    equivalent_etp_redeployable = round(etp_tot * (gain_prod_pondere_pct / 100.0), 1)
    valeur_capacite_redeployable_ke_an = round(ms_ke * (gain_prod_pondere_pct / 100.0), 1)

    budget_form_ia_ke = round(etp_exposes_ia * float(s_meta["cout_form_ia_etp_ke"]), 1)
    budget_equip_ia_ke = round(etp_exposes_ia * float(s_meta["cout_equip_ia_etp_ke"]), 1)
    investissement_total_ia_ke = round(budget_form_ia_ke + budget_equip_ia_ke, 1)

    pts_mat_ia = palier_pts("maturite_ia", d["palier_ia_idx"])
    bonus_souv = 10.0 if d["ia_souveraine_conformite_ok"] else -12.0
    axe_ia = round(min(95.0, max(20.0, 0.80 * pts_mat_ia + 10.0 + bonus_souv)), 1)

    tableau_scenarios_ia: List[Dict[str, Any]] = []
    for nom_sc, meta_sc in SCENARIOS_IA.items():
        etp_sc = round(etp_tot * min(0.95, (part_adm + part_coeur * 0.75) * float(meta_sc["mult_adoption"])), 1)
        gp_sc = round((part_adm * float(meta_sc["gain_prod_admin_pct"]) + part_coeur * float(meta_sc["gain_prod_coeur_pct"])) * float(meta_sc["mult_adoption"]), 1)
        b_tot_sc = round(etp_sc * (float(s_meta["cout_form_ia_etp_ke"]) + float(s_meta["cout_equip_ia_etp_ke"])), 1)
        val_sc = round(ms_ke * (gp_sc / 100.0), 1)
        tableau_scenarios_ia.append({
            "Scénario prospectif IA (3-5 ans)": nom_sc,
            "ETP à accompagner / former": etp_sc,
            "Budget Formation + Outillage (k€)": b_tot_sc,
            "Temps / Capacité redéployable (%)": f"+{gp_sc:.1f} %",
            "Équivalent capacité annuelle (k€/an)": val_sc,
        })

    # Contrôles de cohérence (incluant le piège de fuite en avant sur outil obsolète)
    red_flags: List[str] = []
    vigilances: List[str] = []

    part_renouv = s_float(d["part_capex_renouvellement_pct"])
    if est_conquete and (usure_pct >= 70.0 or d["palier_outil_idx"] <= 1) and part_renouv < 30.0:
        red_flags.append(
            f"Fuite en avant commerciale sur outil obsolète : projet orienté conquête/développement alors que l'usure de l'outil atteint {usure_pct:.0f} % "
            f"(Palier N{d['palier_outil_idx']+1}) avec seulement {part_renouv:.0f} % de CAPEX dédié au renouvellement."
        )
    elif (usure_pct >= 65.0 or d["palier_outil_idx"] <= 1) and not est_renouvellement and part_renouv < 40.0:
        vigilances.append(
            f"Vigilance outil de production : usure à {usure_pct:.0f} % et part renouvellement à {part_renouv:.0f} % sur un projet non centré sur le renouvellement."
        )

    if impasse_residuelle_ke > max(30.0, besoin_brut_ke * 0.10):
        red_flags.append(
            f"Impasse de financement non couverte ({impasse_residuelle_ke:.0f} k€ manquants après dette bancaire et haut de bilan)."
        )
    if ebitda_cib <= 0.0:
        red_flags.append(f"Modèle d'exploitation déficitaire à terme (EBITDA cible {ebitda_cib:.1f} % <= 0 %).")
    if not est_renouvellement and pdm_cible_pct > 45.0:
        red_flags.append(
            f"Hypothèse commerciale irréaliste : part de marché cible ({pdm_cible_pct:.1f} % du SAM) excessive face aux {d['nb_concurrents_directs']} concurrents."
        )

    if conc_top3 > seuil_conc:
        vigilances.append(
            f"Dépendance commerciale : les 3 premiers clients/financeurs pèsent {conc_top3:.0f} % du CA (seuil d'alerte gabarit : {seuil_conc:.0f} %)."
        )
    if gearing_apres_op_x > gearing_max:
        vigilances.append(
            f"Levier d'endettement post-opération élevé : gearing de {gearing_apres_op_x:.2f}x supérieur au repère prudentiel ({gearing_max:.2f}x)."
        )
    if not est_renouvellement and tcac_cible_pct > (croiss_m + 10.0):
        vigilances.append(
            f"Croissance annuelle visée (+{tcac_cible_pct:.1f} %/an) très supérieure à la croissance naturelle du marché (+{croiss_m:.1f} %/an)."
        )
    if "CDC" in d["famille_cible"] and 0.0 < ticket_cdc < 200.0:
        vigilances.append(f"Ticket CDC envisagé ({ticket_cdc:.0f} k€) inférieur au plancher indicatif du pôle ESS (> 200 k€).")
    if ticket_cdc > 0.0 and ticket_coinv < (ticket_cdc * 0.5):
        vigilances.append("Principe pari-passu à renforcer : co-investissement privé/partenaire inférieur à l'intervention CDC.")
    if not d["ia_souveraine_conformite_ok"]:
        vigilances.append("Gouvernance IA à mettre en conformité (solutions souveraines, RGPD, AI Act et supervision humaine).")

    score_brut = round(
        poids["marche"] * axe_marche
        + poids["modele"] * axe_modele
        + poids["pipeline"] * axe_pipeline
        + poids["financement"] * axe_financement
        + poids["ia"] * axe_ia,
        1,
    )

    ret_rf = round(len(red_flags) * 10.0, 1)
    ret_vig = round(min(10.0, len(vigilances) * 2.0), 1)
    ret_prv = 0.0 if d["preuves_terrain_ok"] else 4.0
    total_ret = round(ret_rf + ret_vig + ret_prv, 1)

    plafond_actif = len(red_flags) > 0
    score_avant_plafond = round(max(0.0, min(100.0, score_brut - total_ret)), 1)
    score_final = min(59.0, score_avant_plafond) if plafond_actif else score_avant_plafond
    ecart_seuil = round(score_final - SEUIL_POSITIF, 1)
    ecart_pairs = round(score_final - score_median_pairs, 1)

    axes_5 = [
        {
            "Axe stratégique": f"1. Profondeur de Marché & Différenciation ({int(round(poids['marche']*100))} %)",
            "Indicateurs clés": f"SAM {d['sam_adressable_me']:.1f} M€, PdM cible {pdm_cible_pct:.1f}%, {d['nb_concurrents_directs']} concurrents, Palier N{d['palier_diff_idx']+1}",
            "Dossier (/100)": axe_marche,
            "Médiane pairs (/100)": mediane_vals[0],
            "Top 10% (/100)": etalon_vals[0],
            "Écart vs Pairs": f"{axe_marche - mediane_vals[0]:+.1f} pt",
        },
        {
            "Axe stratégique": f"2. Modèle Économique & Appareil Productif ({int(round(poids['modele']*100))} %)",
            "Indicateurs clés": f"EBITDA {ebitda_cib:.1f}% (pairs {ebitda_med:.1f}%), usure outil {usure_pct:.0f}% (renouv. {part_renouv:.0f}%)",
            "Dossier (/100)": axe_modele,
            "Médiane pairs (/100)": mediane_vals[1],
            "Top 10% (/100)": etalon_vals[1],
            "Écart vs Pairs": f"{axe_modele - mediane_vals[1]:+.1f} pt",
        },
        {
            "Axe stratégique": f"3. Sécurisation Pipeline & Clients ({int(round(poids['pipeline']*100))} %)",
            "Indicateurs clés": f"Récurrence {rec_pct:.0f}% (pairs {s_meta['recurrence_mediane_pct']:.0f}%), Top 3 clients {conc_top3:.0f}%",
            "Dossier (/100)": axe_pipeline,
            "Médiane pairs (/100)": mediane_vals[2],
            "Top 10% (/100)": etalon_vals[2],
            "Écart vs Pairs": f"{axe_pipeline - mediane_vals[2]:+.1f} pt",
        },
        {
            "Axe stratégique": f"4. Couverture du Gap Financier & Gearing ({int(round(poids['financement']*100))} %)",
            "Indicateurs clés": f"Gap non servi {gap_non_servi_ke:.0f} k€, couverture {couverture_pct:.0f}%, Gearing {gearing_apres_op_x:.2f}x",
            "Dossier (/100)": axe_financement,
            "Médiane pairs (/100)": mediane_vals[3],
            "Top 10% (/100)": etalon_vals[3],
            "Écart vs Pairs": f"{axe_financement - mediane_vals[3]:+.1f} pt",
        },
        {
            "Axe stratégique": f"5. Adaptation Métiers & Prospective IA ({int(round(poids['ia']*100))} %)",
            "Indicateurs clés": f"{etp_exposes_ia:.1f} ETP accompagnés ({pct_etp_exposes:.0f}%), budget IA {investissement_total_ia_ke:.0f} k€",
            "Dossier (/100)": axe_ia,
            "Médiane pairs (/100)": mediane_vals[4],
            "Top 10% (/100)": etalon_vals[4],
            "Écart vs Pairs": f"{axe_ia - mediane_vals[4]:+.1f} pt",
        },
    ]

    comparatif_pairs = [
        {
            "Ratio / Indicateur de marché": f"Tarif unitaire ({s_meta['unite_tarif']})",
            "Cible analysée": f"{cli_tarif:.1f} ({ecart_prix:+.1f} % vs marché)",
            "Médiane sectorielle France": f"{ref_tarif:.1f}",
            "Lecture analytique": "Tarif compétitif / social" if ecart_prix <= 0 else "Positionnement prix supérieur au marché",
        },
        {
            "Ratio / Indicateur de marché": "Croissance annuelle (TCAC cible vs marché)",
            "Cible analysée": f"+{tcac_cible_pct:.1f} % / an",
            "Médiane sectorielle France": f"+{s_meta['croissance_marche_an_pct']:.1f} % / an",
            "Lecture analytique": "Conquête de parts de marché" if tcac_cible_pct > s_meta["croissance_marche_an_pct"] else "Évolution prudente / en ligne",
        },
        {
            "Ratio / Indicateur de marché": "Marge d'EBITDA normative à maturité",
            "Cible analysée": f"{ebitda_cib:.1f} %",
            "Médiane sectorielle France": f"{ebitda_med:.1f} %",
            "Lecture analytique": "Rentabilité supérieure aux pairs" if ebitda_cib >= ebitda_med else "Marge inférieure à la médiane",
        },
        {
            "Ratio / Indicateur de marché": "Part de revenus récurrents / contractualisés",
            "Cible analysée": f"{rec_pct:.0f} %",
            "Médiane sectorielle France": f"{s_meta['recurrence_mediane_pct']:.0f} %",
            "Lecture analytique": "Visibilité supérieure aux pairs" if rec_pct >= s_meta["recurrence_mediane_pct"] else "Visibilité plus courte que les pairs",
        },
        {
            "Ratio / Indicateur de marché": "Concentration du Top 3 clients / financeurs",
            "Cible analysée": f"{conc_top3:.0f} %",
            "Médiane sectorielle France": f"{s_meta['concentration_top3_median_pct']:.0f} %",
            "Lecture analytique": "Portefeuille diversifié" if conc_top3 <= seuil_conc else "Risque de concentration à diluer",
        },
        {
            "Ratio / Indicateur de marché": "Levier d'endettement (Gearing Dettes / FP)",
            "Cible analysée": f"{gearing_apres_op_x:.2f}x (sans haut bilan : {gearing_sans_haut_bilan_x:.2f}x)",
            "Médiane sectorielle France": f"{gearing_med:.2f}x (max toléré : {gearing_max:.2f}x)",
            "Lecture analytique": "Structure financière équilibrée" if gearing_apres_op_x <= gearing_max else "Endettement tendu",
        },
    ]

    conditions_liste = [
        {
            "libelle": f"Score global de solidité sectorielle >= {SEUIL_POSITIF:.0f}/100",
            "validee": score_final >= SEUIL_POSITIF,
            "detail": f"{score_final:.1f}/100 ({ecart_pairs:+.1f} pt vs médiane sectorielle {score_median_pairs:.1f}/100)",
        },
        {
            "libelle": "Bouclage intégral du besoin de financement non servi (0 impasse résiduelle)",
            "validee": impasse_residuelle_ke <= 30.0 and len(red_flags) == 0,
            "detail": f"Gap non servi : {gap_non_servi_ke:.0f} k€ | Haut de bilan mobilisé : {total_haut_bilan_mobilise_ke:.0f} k€",
        },
        {
            "libelle": "Cohérence entre nature de l'investissement, outil productif & marché",
            "validee": (est_renouvellement or pdm_cible_pct <= 35.0) and ebitda_cib > 0.0 and not (est_conquete and usure_pct >= 70.0 and part_renouv < 30.0),
            "detail": f"Nature : {nat_inv.split(' (')[0]} • Usure outil : {usure_pct:.0f}% • EBITDA : {ebitda_cib:.1f}%",
        },
        {
            "libelle": "Anticipation de la transformation IA & données de marché sourcées",
            "validee": d["preuves_terrain_ok"] and d["ia_souveraine_conformite_ok"],
            "detail": f"Budget adaptation IA : {investissement_total_ia_ke:.0f} k€ | Sources vérifiées : {'Oui' if d['preuves_terrain_ok'] else 'À compléter'}",
        },
    ]

    if all(c["validee"] for c in conditions_liste) and len(vigilances) <= 1:
        statut = "Positif (Positionnement & modèle validés)"
    elif score_final >= SEUIL_POSITIF and len(red_flags) == 0:
        statut = "Positif sous condition (ajustements structuration)"
    elif score_final >= 48.0:
        statut = "Vigilance / Modèle ou tour de table à revoir"
    else:
        statut = "Défavorable / Risque marché critique"

    rows_proj = []
    for y in range(0, horizon + 1):
        per = "T0" if y == 0 else f"T+{y}"
        ca_y = round(ca_t0 * ((1.0 + tcac_cible_pct / 100.0) ** y), 0)
        ca_marche_y = round(ca_t0 * ((1.0 + croiss_m / 100.0) ** y), 0)
        frac_ia = min(1.0, y / 3.0)
        gain_ia_ke_y = round(valeur_capacite_redeployable_ke_an * frac_ia, 1)
        rows_proj.append({
            "Période": per,
            "CA projeté cible (k€)": ca_y,
            "Trajectoire croissance marché (k€)": ca_marche_y,
            "Gain capacité opérationnelle IA (k€/an)": gain_ia_ke_y,
        })
    df_proj = pd.DataFrame(rows_proj)

    poids_resume = (
        f"{int(round(poids['marche']*100))}% Marché, {int(round(poids['modele']*100))}% Modèle/Outil, "
        f"{int(round(poids['pipeline']*100))}% Pipeline, {int(round(poids['financement']*100))}% Financement, {int(round(poids['ia']*100))}% IA"
    )
    mode_poids_txt = "personnalisée" if d.get("poids_personnalises") else "sectorielle de référence"
    explication_note = (
        f"Pondération {mode_poids_txt} ({poids_resume}) -> socle brut {score_brut:.1f}/100 "
        f"- retenues risques ({total_ret:.1f} pt : Red Flags -{ret_rf:.1f}, Vigilances -{ret_vig:.1f}, Sources -{ret_prv:.1f})"
        + (" -> PLAFONNÉ À 59/100 pour point de blocage majeur." if plafond_actif else f" = {score_final:.1f}/100.")
    )

    per_court = d["perimetre_etude"].split(". ")[1].split(" (")[0]
    synthese_retenir = (
        f"• PÉRIMÈTRE & NATURE D'INVESTISSEMENT : « {d['nom_etude']} » ({per_court} • {d['secteur']} • {d['region']}). Finalité : {nat_inv} (usure outil constatée : {usure_pct:.0f} %, part renouvellement : {part_renouv:.0f} %).\n"
        f"• MARCHÉ & MODÈLE VS PAIRS : CA {ca_t0:.0f} -> {ca_cible:.0f} k€ à {horizon} ans (PdM cible {pdm_cible_pct:.2f} % du SAM de {d['sam_adressable_me']:.1f} M€) ; EBITDA cible {ebitda_cib:.1f} % (médiane France : {ebitda_med:.1f} %) ; tarif {cli_tarif:.1f} vs {ref_tarif:.1f} ({ecart_prix:+.1f} %).\n"
        f"• BESOIN DE FINANCEMENT NON SERVI (GEARING) : Sur {besoin_brut_ke:.0f} k€ de besoin brut, le gap non servi par la banque atteint {gap_non_servi_ke:.0f} k€ (gearing sans haut de bilan : {gearing_sans_haut_bilan_x:.2f}x vs {gearing_med:.2f}x de médiane). L'apport haut de bilan ({total_haut_bilan_mobilise_ke:.0f} k€ dont {ticket_cdc:.0f} k€ CDC) ramène le gearing à {gearing_apres_op_x:.2f}x.\n"
        f"• TRANSFORMATION IA DES MÉTIERS : {etp_exposes_ia:.1f} ETP ({pct_etp_exposes:.0f} %) concernés à 3-5 ans, budget formation + outillage de {investissement_total_ia_ke:.0f} k€, gain de capacité estimé à +{gain_prod_pondere_pct:.1f} % (~{equivalent_etp_redeployable:.1f} ETP) -> Avis « {statut} » ({score_final:.1f}/100)."
    )

    c_mar = str(d.get("commentaire_marche") or "").strip() or "RAS"
    c_fin = str(d.get("commentaire_financement") or "").strip() or "RAS"
    c_ia = str(d.get("commentaire_ia") or "").strip() or "RAS"
    motif_p = str(d.get("motif_poids_custom") or "").strip()
    ligne_poids = f"Motif pondération personnalisée : {motif_p}" if (d.get("poids_personnalises") and motif_p) else f"Justification pondération sectorielle : {s_meta['justification_poids']}"

    diag_defaut = (
        f"- Cadrage : {d['perimetre_etude']} | {d['type_mission']} | {d['secteur']} (NAF {d['code_naf']}) sur {d['zone_chalandise']}.\n"
        f"- {ligne_poids}\n"
        f"- Marché & Outil productif : TAM {d['tam_zone_me']:.1f} M€, SAM {d['sam_adressable_me']:.1f} M€, PdM cible {pdm_cible_pct:.2f} %, finalité '{nat_inv}', usure outil {usure_pct:.0f} % (renouvellement {part_renouv:.0f} %). Note marché : {c_mar}\n"
        f"- Financement non servi & Gearing : besoin brut {besoin_brut_ke:.0f} k€, gap non servi {gap_non_servi_ke:.0f} k€, gearing post-opération {gearing_apres_op_x:.2f}x. Note financement : {c_fin}\n"
        f"- Impact IA ({d['scenario_ia']}) : {etp_exposes_ia:.1f} ETP accompagnés, budget {investissement_total_ia_ke:.0f} k€, capacité dégagée +{gain_prod_pondere_pct:.1f} %. Note IA : {c_ia}"
    )

    recos_defaut = (
        f"- [Cohérence investissement & outil] Vérifier l'adéquation entre la finalité ({nat_inv}), l'état de l'outil productif (usure {usure_pct:.0f} %) et la part de CAPEX consacrée au renouvellement ({part_renouv:.0f} %).\n"
        f"- [Structuration financière] Couvrir le gap non servi ({gap_non_servi_ke:.0f} k€) via fonds propres / quasi-fonds propres en pari-passu pour maintenir un gearing <= {gearing_max:.2f}x.\n"
        f"- [Feuille de route IA & Compétences] Déployer {budget_form_ia_ke:.0f} k€ de formation et {budget_equip_ia_ke:.0f} k€ d'outillage IA souverain (AI Act + supervision humaine)."
    )

    diag_ret = str(d.get("diagnostic_editable") or "").strip() or diag_defaut
    recos_ret = str(d.get("recommandations_editables") or "").strip() or recos_defaut
    rf_txt = " ; ".join(red_flags) if red_flags else "Aucun point de blocage rédhibitoire."
    vig_txt = " ; ".join(vigilances) if vigilances else "Aucune vigilance majeure."

    avis_defaut = (
        f"{NOM_SOLUTION} — NOTE DE SYNTHÈSE STRATÉGIQUE, MARCHÉ, FINANCEMENT & IA\n"
        f"Étude : {d['nom_etude']} — {d['secteur']} ({d['region']})\n"
        f"Orientation : « {statut} » — Score sectoriel : {score_final:.1f}/100 ({ecart_seuil:+.1f} pt vs seuil 65 ; {ecart_pairs:+.1f} pt vs médiane pairs).\n"
        f"Règle d'évaluation : {explication_note}\n\n"
        f"1. Diagnostic complet :\n{diag_ret}\n\n"
        f"2. Points de blocage (Red Flags) : {rf_txt}\n"
        f"3. Points de vigilance : {vig_txt}\n\n"
        f"4. Recommandations :\n{recos_ret}\n\n"
        f"{MENTION_IDENTITE}"
    )
    avis_ret = str(d.get("avis_editable") or "").strip() or avis_defaut

    return {
        "s_meta": s_meta,
        "g_meta": g_meta,
        "poids_actifs": poids,
        "poids_resume": poids_resume,
        "ecart_prix": ecart_prix,
        "score_median_pairs": score_median_pairs,
        "ecart_pairs": ecart_pairs,
        "pdm_actuelle_pct": pdm_actuelle_pct,
        "pdm_cible_pct": pdm_cible_pct,
        "tcac_cible_pct": tcac_cible_pct,
        "besoin_brut_ke": besoin_brut_ke,
        "besoin_net_externe_ke": besoin_net_externe_ke,
        "capacite_dette_std_ke": capacite_dette_std_ke,
        "gap_non_servi_ke": gap_non_servi_ke,
        "total_haut_bilan_mobilise_ke": total_haut_bilan_mobilise_ke,
        "impasse_residuelle_ke": impasse_residuelle_ke,
        "gearing_avant_x": gearing_avant_x,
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
        "avis_retenu": avis_ret,
    }


def build_excel_sectoriel(d: Dict[str, Any], b: Dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    df_synth = pd.DataFrame([{
        "Étude / Cible": d["nom_etude"],
        "Périmètre": d["perimetre_etude"],
        "Type de mission": d["type_mission"],
        "Secteur": d["secteur"],
        "Région": d["region"],
        "Nature investissement": d["nature_investissement"],
        "Usure outil productif (%)": d["taux_usure_outil_pct"],
        "Part renouvellement CAPEX (%)": d["part_capex_renouvellement_pct"],
        "SAM adressable (M€)": d["sam_adressable_me"],
        "Part de marché cible (%)": b["pdm_cible_pct"],
        "Gap financier non servi (k€)": b["gap_non_servi_ke"],
        "Gearing post-opération (x)": b["gearing_apres_op_x"],
        "Budget IA (k€)": b["investissement_total_ia_ke"],
        "Pondérations appliquées": b["poids_resume"],
        "Score Sectoriel (/100)": b["score_final"],
        "Médiane Pairs (/100)": b["score_median_pairs"],
        "Orientation": b["statut"],
    }])
    df_poids = pd.DataFrame([{
        "Secteur": d["secteur"],
        "Marché (%)": int(round(b["poids_actifs"]["marche"] * 100)),
        "Modèle & Outil (%)": int(round(b["poids_actifs"]["modele"] * 100)),
        "Pipeline (%)": int(round(b["poids_actifs"]["pipeline"] * 100)),
        "Financement (%)": int(round(b["poids_actifs"]["financement"] * 100)),
        "IA (%)": int(round(b["poids_actifs"]["ia"] * 100)),
        "Justification des poids": d.get("motif_poids_custom") if d.get("poids_personnalises") else b["s_meta"]["justification_poids"],
    }])
    df_open = pd.DataFrame(d["echantillon_acteurs"]) if d["echantillon_acteurs"] else pd.DataFrame([{"Info": "Aucun échantillon Open Data chargé"}])
    df_mod = pd.DataFrame(b["s_meta"]["modeles_types"])
    df_lex = pd.DataFrame([{"Concept": t, "Définition": dfn, "Point clé": ret} for t, dfn, ret in LEXIQUE_SECTORIEL])

    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df_synth.to_excel(writer, sheet_name="Synthese_Strategique", index=False)
        pd.DataFrame(b["axes_5"]).to_excel(writer, sheet_name="5_Axes_Evaluation", index=False)
        df_poids.to_excel(writer, sheet_name="Justification_Ponderations", index=False)
        pd.DataFrame(b["comparatif_pairs"]).to_excel(writer, sheet_name="Benchmark_Ratios_France", index=False)
        df_mod.to_excel(writer, sheet_name="Panorama_Modeles_Existants", index=False)
        pd.DataFrame(b["tableau_scenarios_ia"]).to_excel(writer, sheet_name="Scenarios_Prospective_IA", index=False)
        b["df_proj"].to_excel(writer, sheet_name="Trajectoire_CA_et_IA", index=False)
        df_open.to_excel(writer, sheet_name="Acteurs_Captes_OpenData", index=False)
        df_lex.to_excel(writer, sheet_name="Methodologie_Lexique", index=False)
    buf.seek(0)
    return buf.getvalue()


def build_tbi_sectoriel_html(d: Dict[str, Any], b: Dict[str, Any]) -> str:
    nom = html.escape(d["nom_etude"])
    sect_h = html.escape(d["secteur"])
    zone_h = html.escape(f"{d['region']} — {d['zone_chalandise']}")
    nat_h = html.escape(d["nature_investissement"])

    lignes_axes = []
    for ax in b["axes_5"]:
        a_nom = html.escape(ax["Axe stratégique"])
        a_ind = html.escape(ax["Indicateurs clés"])
        a_ec = html.escape(ax["Écart vs Pairs"])
        v_do = ax["Dossier (/100)"]
        v_md = ax["Médiane pairs (/100)"]
        v_tp = ax["Top 10% (/100)"]
        lignes_axes.append(
            "<tr>"
            f"<td><strong>{a_nom}</strong><br><span class='muted'>{a_ind}</span></td>"
            f"<td><strong>{v_do:.1f}</strong></td>"
            f"<td>{v_md:.0f} ({a_ec})</td>"
            f"<td>{v_tp:.0f}</td>"
            "</tr>"
        )
    rows_axes = "".join(lignes_axes)

    lignes_mod = []
    for m in b["s_meta"]["modeles_types"]:
        m_t = html.escape(m["Modèle type"])
        m_r = html.escape(m["Revenus dominants"])
        m_g = html.escape(m["Gearing typique"])
        m_rep = html.escape(m["Réplicabilité"])
        m_lim = html.escape(m["Limite principale"])
        lignes_mod.append(f"<tr><td><strong>{m_t}</strong></td><td>{m_r}</td><td>{m_g}</td><td>{m_rep}</td><td>{m_lim}</td></tr>")
    rows_mod = "".join(lignes_mod)

    lignes_ia = []
    for sc in b["tableau_scenarios_ia"]:
        s_n = html.escape(sc["Scénario prospectif IA (3-5 ans)"])
        s_e = sc["ETP à accompagner / former"]
        s_b = sc["Budget Formation + Outillage (k€)"]
        s_p = html.escape(sc["Temps / Capacité redéployable (%)"])
        s_v = sc["Équivalent capacité annuelle (k€/an)"]
        lignes_ia.append(f"<tr><td><strong>{s_n}</strong></td><td>{s_e:.1f}</td><td>{s_b:.1f} k€</td><td>{s_p}</td><td>{s_v:.0f} k€/an</td></tr>")
    rows_ia = "".join(lignes_ia)

    synthese_html = html.escape(b["synthese_retenir"]).replace("\n", "<br>")
    avis_html = "<br><br>".join(html.escape(p).replace("\n", "<br>") for p in b["avis_retenu"].split("\n\n"))
    surtitre_hdr = html.escape(NOM_SOLUTION.upper())
    statut_hdr = html.escape(b["statut"])
    just_poids_h = html.escape(b["s_meta"]["justification_poids"])
    mention_ftr = html.escape(MENTION_IDENTITE)
    date_jour = date.today().isoformat()

    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><title>Rapport Sectoriel — {nom}</title>
<style>
  @page {{ size: A4; margin: 12mm; }}
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #0f172a; margin: 0; padding: 18px; font-size: 11px; line-height: 1.4; }}
  .hdr {{ display: flex; justify-content: space-between; align-items: center; background: #1e3a8a; border-left: 6px solid #f59e0b; color: #fff; padding: 14px 18px; border-radius: 8px; margin-bottom: 12px; }}
  .box {{ border: 1px solid #cbd5e1; border-radius: 8px; padding: 10px 12px; background: #f8fafc; margin-bottom: 10px; }}
  .muted {{ color: #64748b; font-size: 9.5px; }}
  h2 {{ margin: 0 0 6px 0; font-size: 12px; color: #1e3a8a; text-transform: uppercase; border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 10px; background: #fff; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 5px; text-align: left; vertical-align: top; }}
  th {{ background: #e2e8f0; }}
</style></head><body>
  <div class="hdr">
    <div>
      <div style="font-size:10px;color:#fde68a;font-weight:700;text-transform:uppercase;">SÉRIE ARCHÉTYPE • {surtitre_hdr} — RAPPORT STRATÉGIQUE</div>
      <div style="font-size:18px;font-weight:800;margin:3px 0;">{nom}</div>
      <div style="color:#dbeafe;">{sect_h} • {zone_h} • Finalité : {nat_h}</div>
    </div>
    <div style="text-align:right;">
      <div style="font-size:22px;font-weight:800;">{b['score_final']:.1f} / 100</div>
      <div>Médiane pairs : {b['score_median_pairs']:.1f} • Gap non servi : {b['gap_non_servi_ke']:.0f} k€</div>
      <div style="font-weight:700;">{statut_hdr}</div>
    </div>
  </div>
  <div class="box" style="background:#eff6ff;border-color:#93c5fd;">
    <h2>À retenir — Synthèse exécutive</h2>
    <div>{synthese_html}</div>
  </div>
  <div class="box">
    <h2>Fondement des coefficients de pondération</h2>
    <div>{just_poids_h} ({html.escape(b['poids_resume'])})</div>
  </div>
  <div class="box" style="background:#fff;">
    <h2>Évaluation stratégique sur 5 axes (Dossier vs Médiane des pairs vs Top 10 %)</h2>
    <table><thead><tr><th>Axe &amp; Indicateurs</th><th>Dossier</th><th>Médiane pairs</th><th>Top 10%</th></tr></thead><tbody>{rows_axes}</tbody></table>
  </div>
  <div class="box" style="background:#fff;">
    <h2>Benchmark des modèles économiques existants du secteur</h2>
    <table><thead><tr><th>Modèle type</th><th>Revenus</th><th>Gearing</th><th>Réplicabilité</th><th>Limite</th></tr></thead><tbody>{rows_mod}</tbody></table>
  </div>
  <div class="box" style="background:#fff;">
    <h2>Scénarios prospectifs d'impact de l'IA sur les métiers (3-5 ans)</h2>
    <table><thead><tr><th>Scénario</th><th>ETP formés</th><th>Budget IA</th><th>Capacité dégagée</th><th>Valeur équivalente</th></tr></thead><tbody>{rows_ia}</tbody></table>
  </div>
  <div class="box" style="background:#fff;"><h2>Note d'analyse &amp; recommandations</h2><div>{avis_html}</div></div>
  <div style="font-size:9.5px;color:#64748b;margin-top:10px;">{mention_ftr} — Généré le {date_jour}</div>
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
nom_sb = html.escape(NOM_SOLUTION)
sig_sb = html.escape(SIGNATURE_SOLUTION)
st.sidebar.markdown(
    "<div style='background:#1e3a8a;color:#fff;padding:12px 14px;border-radius:8px;border-left:4px solid #f59e0b;margin-bottom:10px;'>"
    "<div style='font-size:10px;color:#fde68a;font-weight:700;letter-spacing:0.06em;'>SÉRIE ARCHÉTYPE</div>"
    f"<div style='font-size:18px;font-weight:800;'>{nom_sb}</div>"
    f"<div style='font-size:11.5px;color:#dbeafe;margin-top:3px;'>{sig_sb}</div>"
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
        "Étude de Marché, Gearing & IA",
        "Vue Portefeuille (Comparatif multi-études)",
        "Référentiel Sectoriel, Barèmes & Lexique",
    ],
)

with st.sidebar.expander("Créer une nouvelle étude (France entière)"):
    with st.form("form_new_sect"):
        new_nom = st.text_input("Titre de l'étude / Projet", placeholder="Ex. Étude Foncière Tiers-Lieu Bretagne")
        new_per = st.selectbox("Périmètre de la mission", options=PERIMETRES_ETUDE)
        new_fam = st.selectbox("Famille de secteur", options=list(SECTEURS_REFERENTIEL.keys()))
        new_reg = st.selectbox("Région", options=REGIONS_FRANCE, index=2)
        new_dep = st.text_input("Code département (ex. 35, 69, 31)", value="35")
        if st.form_submit_button("Créer l'étude") and new_nom.strip():
            nid = f"sect-{len(etudes_all)+1}-{int(datetime.utcnow().timestamp())}"
            st.session_state.etudes_sect.append(sanitize_etude({
                "id": nid,
                "nom_etude": new_nom.strip(),
                "perimetre_etude": new_per,
                "famille_cible": new_fam,
                "region": new_reg,
                "departement_code": new_dep.strip() or "35",
                "zone_chalandise": f"{new_reg} (Dépt. {new_dep.strip()})",
            }, len(etudes_all) + 1))
            st.session_state.active_sect_id = nid
            st.rerun()

with st.sidebar.expander("Mode d'emploi en 4 étapes"):
    st.markdown(
        "**Onglet 1 (Marché & Poids) :** choisissez le périmètre (cible ou filière), le secteur, la justification des poids, l'assistant TAM/SAM et les tarifs.\n\n"
        "**Onglet 2 (Outil & Gearing) :** précisez la nature de l'investissement, l'état de l'outil productif, le pipeline et le gap financier non servi.\n\n"
        "**Onglet 3 (Métiers & IA) :** simulez l'impact à 3-5 ans sur les postes, la formation et l'outillage.\n\n"
        "**Onglet 4 (Livrables) :** consultez la synthèse et téléchargez l'Excel ouvert (`.xlsx`) et le rapport A4."
    )

st.sidebar.markdown("---")
st.sidebar.caption(MENTION_IDENTITE)


# =============================================================================
# VUE 3 : RÉFÉRENTIEL SECTORIEL NATIONAL, BARÈMES & LEXIQUE
# =============================================================================
if vue_active == "Référentiel Sectoriel, Barèmes & Lexique":
    render_archetype_banner(
        "Référentiel statistique national, Barèmes & Lexique",
        "Tailles de marché nationales, fondement des pondérations, ratios financiers français et définitions.",
    )

    st.subheader("1. Échelle de décision du Score Sectoriel (/ 100)")
    st.dataframe(pd.DataFrame(TABLE_SEUILS_SECT), use_container_width=True)

    st.subheader("2. Base de référence sectorielle & Justification des pondérations")
    rows_ref = []
    for fam_k, sec_dict in SECTEURS_REFERENTIEL.items():
        for sec_k, sm in sec_dict.items():
            pw = sm["poids"]
            rows_ref.append({
                "Secteur": sec_k,
                "Poids (Ma/Mo/Pi/Fi/IA)": f"{int(pw['marche']*100)}/{int(pw['modele']*100)}/{int(pw['pipeline']*100)}/{int(pw['financement']*100)}/{int(pw['ia']*100)}%",
                "Justification des poids": sm["justification_poids"],
                "EBITDA médian (%)": sm["ebitda_median_pct"],
                "Gearing médian (x)": sm["gearing_median_x"],
                "Sources": sm["source_stat"],
            })
    st.dataframe(pd.DataFrame(rows_ref), use_container_width=True)

    st.subheader("3. Grilles objectivées à 5 paliers (20 à 95 points)")
    rows_pal = []
    titres_p = {
        "diff_concurrentielle": "Avantage comparatif & Différenciation",
        "etat_outil_productif": "État opérationnel de l'appareil de production",
        "solidite_pipeline": "Sécurisation du Pipeline & Portefeuille",
        "maturite_ia": "Maturité de gouvernance & déploiement IA",
    }
    for kp, tp in titres_p.items():
        for desc, pts in PALIERS_SECTORIELS[kp]:
            rows_pal.append({"Dimension": tp, "Critère objectif": desc, "Points (/100)": pts})
    st.dataframe(pd.DataFrame(rows_pal), use_container_width=True)

    st.subheader("4. Lexique pédagogique (Périmètre, Outil productif, Finance & IA)")
    for terme, dfn, ret in LEXIQUE_SECTORIEL:
        st.markdown(f"**{terme}**  \n{dfn}  \n*{ret}*")
        st.markdown("---")


# =============================================================================
# VUE 2 : PORTEFEUILLE MULTI-ÉTUDES
# =============================================================================
elif vue_active == "Vue Portefeuille (Comparatif multi-études)":
    render_archetype_banner(
        f"{NOM_SOLUTION} — Vue Portefeuille (Comparatif multi-études)",
        "Comparez côte à côte vos études et cibles (nature d'investissement, part de marché, gap non servi, gearing, budget IA).",
    )
    rows_pf = []
    for i, it in enumerate(st.session_state.etudes_sect):
        ds = sanitize_etude(it, i + 1)
        ev = evaluer_etude_sectorielle(ds)
        rows_pf.append({
            "Étude / Cible": ds["nom_etude"],
            "Périmètre": ds["perimetre_etude"].split(". ")[1].split(" (")[0],
            "Finalité": ds["nature_investissement"].split(" (")[0],
            "Usure outil (%)": ds["taux_usure_outil_pct"],
            "PdM cible (%)": ev["pdm_cible_pct"],
            "Gap non servi (k€)": ev["gap_non_servi_ke"],
            "Gearing après op. (x)": ev["gearing_apres_op_x"],
            "Score (/100)": ev["score_final"],
            "Médiane Pairs (/100)": ev["score_median_pairs"],
            "Orientation": ev["statut"],
        })
    df_pf = pd.DataFrame(rows_pf)
    st.dataframe(df_pf, use_container_width=True)
    if not df_pf.empty:
        st.bar_chart(df_pf.set_index("Étude / Cible")[["Score (/100)", "Médiane Pairs (/100)"]])


# =============================================================================
# VUE 1 : ÉTUDE DE MARCHÉ, OUTIL/MODÈLE, GEARING & PROSPECTIVE IA
# =============================================================================
else:
    idx_d = next((i for i, x in enumerate(st.session_state.etudes_sect) if x["id"] == st.session_state.active_sect_id), 0)
    d = sanitize_etude(st.session_state.etudes_sect[idx_d], idx_d + 1)
    st.session_state.etudes_sect[idx_d] = d
    b_top = evaluer_etude_sectorielle(d)

    miss_court = d["type_mission"].split(" :")[0]
    sous_titre_d = f"{miss_court} • {d['secteur']} (NAF {d['code_naf']}) • {d['region']} — {d['zone_chalandise']}"
    render_archetype_banner(
        titre=d["nom_etude"],
        sous_titre=sous_titre_d,
        score=b_top["score_final"],
        mediane_sect=b_top["score_median_pairs"],
        gap_ke=b_top["gap_non_servi_ke"],
        statut=b_top["statut"],
    )

    t1, t2, t3, t4 = st.tabs([
        "1. Cadrage, Pondérations & Marché",
        "2. Outil Productif, Modèles & Gearing",
        "3. Prospective IA sur les Métiers (3-5 ans)",
        "4. Synthèse Stratégique & Livrables",
    ])

    # -------------------------------------------------------------------------
    # ONGLET 1 : CADRAGE (CIBLE VS FILIÈRE), FONDEMENT DES POIDS & MARCHÉ
    # -------------------------------------------------------------------------
    with t1:
        with st.expander(" Guide pratique de cet onglet — Périmètre d'étude, pondérations et marché", expanded=False):
            st.markdown(
                "- **Entité Cible vs Filière :** précisez si vous analysez un dossier précis avant prise de participation ou une étude sectorielle de filière (panorama, modèles, besoins non servis et IA).\n"
                "- **Justification des poids :** chaque secteur a une clé de pondération expliquée par sa structure économique. Vous pouvez l'afficher en détail ou l'ajuster dans le tiroir dédié en motivant votre choix."
            )

        st.subheader("Étape A — Cadrage du périmètre, Secteur, Gabarit & Territoire")
        d["perimetre_etude"] = st.radio(
            "0. Nature de la mission (cible d'investissement vs étude de filière) :",
            PERIMETRES_ETUDE,
            index=PERIMETRES_ETUDE.index(d["perimetre_etude"]),
            horizontal=True,
            key=f"s1_per_{d['id']}",
        )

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
            d["poids_personnalises"] = False
            st.rerun()

        secs_k = list(SECTEURS_REFERENTIEL[d["famille_cible"]].keys())
        new_s = r1b.selectbox("2. Secteur / Filière précise étudiée", secs_k, index=secs_k.index(d["secteur"]), key=f"s1_sec_{d['id']}")
        if new_s != d["secteur"]:
            d["secteur"] = new_s
            sm_n = SECTEURS_REFERENTIEL[d["famille_cible"]][new_s]
            d["code_naf"] = sm_n["naf_defaut"]
            d["tarif_concurrent_ref"] = float(sm_n["tarif_median_fr"])
            d["tarif_client_unitaire"] = float(sm_n["tarif_median_fr"])
            d["poids_personnalises"] = False
            st.rerun()

        r2a, r2b = st.columns(2)
        d["type_mission"] = r2a.selectbox("3. Format de l'étude", TYPES_MISSION, index=TYPES_MISSION.index(d["type_mission"]), key=f"s1_tm_{d['id']}")
        gabs_k = list(GABARITS_CIBLE.keys())
        d["gabarit"] = r2b.selectbox("4. Stade de maturité & Gabarit de référence", gabs_k, index=gabs_k.index(d["gabarit"]), key=f"s1_gab_{d['id']}")

        r3a, r3b, r3c = st.columns([1.1, 0.6, 1.5])
        d["region"] = r3a.selectbox("5. Région (France entière)", REGIONS_FRANCE, index=REGIONS_FRANCE.index(d["region"]), key=f"s1_reg_{d['id']}")
        d["departement_code"] = r3b.text_input("6. N° Département", value=str(d["departement_code"]), key=f"s1_dep_{d['id']}")
        d["zone_chalandise"] = r3c.text_input("7. Libellé précis de la zone de chalandise", value=str(d["zone_chalandise"]), key=f"s1_zon_{d['id']}")

        s_meta = SECTEURS_REFERENTIEL[d["famille_cible"]][d["secteur"]]
        g_meta_ui = GABARITS_CIBLE[d["gabarit"]]
        b_poids_chk = evaluer_etude_sectorielle(d)

        st.info(
            f"**Règle financière liée au gabarit :** {g_meta_ui['explication']}  \n"
            f"**Pondération active ({b_poids_chk['poids_resume']}) :** {s_meta['justification_poids']}  \n"
            f"**Repères médians France ({s_meta['source_stat']}) :** Croissance `+{s_meta['croissance_marche_an_pct']}%/an` • "
            f"EBITDA `{s_meta['ebitda_median_pct']}%` • Gearing `{s_meta['gearing_median_x']}x` • Récurrence `{s_meta['recurrence_mediane_pct']:.0f}%`."
        )

        with st.expander("Fondement des coefficients de pondération & Option d'ajustement expert"):
            st.markdown(
                "| Axe | Critère structurel qui détermine son poids | Source d'objectivation |\n"
                "| :--- | :--- | :--- |\n"
                "| **1. Marché** | Exposition à la concurrence locale & élasticité de la demande | INSEE / observatoires filières |\n"
                "| **2. Modèle & Outil** | Sensibilité aux marges, coûts d'exploitation et état de l'outil productif | Banque de France FIBEN / ANC |\n"
                "| **3. Pipeline** | Part des contrats pluriannuels, conventions ou récurrence clients | Commande publique / OPCO / DREES |\n"
                "| **4. Financement** | Besoin en fonds propres/quasi-FP, BFR et capacité d'endettement (*gearing*) | Ratios financiers sectoriels |\n"
                "| **5. IA & Métiers** | Exposition des postes et compétences aux outils d'IA à 3-5 ans | DARES / référentiels métiers |"
            )
            d["poids_personnalises"] = st.checkbox(
                "Personnaliser manuellement les coefficients de pondération (recalculés sur base 100 %)",
                value=bool(d.get("poids_personnalises", False)),
                key=f"s1_pw_chk_{d['id']}",
            )
            if d["poids_personnalises"]:
                pc = d["poids_custom"]
                p_c1, p_c2, p_c3, p_c4, p_c5 = st.columns(5)
                pc["marche"] = p_c1.slider("Marché", 5, 50, int(round(pc["marche"] * 100)), 5, key=f"pw_m_{d['id']}") / 100.0
                pc["modele"] = p_c2.slider("Modèle/Outil", 5, 50, int(round(pc["modele"] * 100)), 5, key=f"pw_mo_{d['id']}") / 100.0
                pc["pipeline"] = p_c3.slider("Pipeline", 5, 50, int(round(pc["pipeline"] * 100)), 5, key=f"pw_pi_{d['id']}") / 100.0
                pc["financement"] = p_c4.slider("Financement", 5, 50, int(round(pc["financement"] * 100)), 5, key=f"pw_fi_{d['id']}") / 100.0
                pc["ia"] = p_c5.slider("IA", 5, 50, int(round(pc["ia"] * 100)), 5, key=f"pw_ia_{d['id']}") / 100.0
                d["motif_poids_custom"] = st.text_input(
                    "Justification de la pondération personnalisée (tracée dans les livrables) :",
                    value=str(d.get("motif_poids_custom", "")),
                    placeholder="Ex. Enjeu dominant sur le financement de la modernisation d'atelier (25 %) et l'IA pédagogique (25 %)…",
                    key=f"pw_mot_{d['id']}",
                )

        st.markdown("---")
        st.subheader("Étape B — Recensement des acteurs sur le département (Open Data INSEE + Secours intégré)")
        od1, od2, od3, od4 = st.columns([0.8, 1.2, 0.9, 1.1])
        d["code_naf"] = od1.text_input("Code NAF (ex. 85.59A)", value=str(d["code_naf"]), key=f"s1_naf_{d['id']}")
        mot_cle_od = od2.text_input("Filtre mot-clé (facultatif)", value="", placeholder="Ex. réemploi, soudure, crèche…", key=f"s1_qod_{d['id']}")
        filtre_ess_od = od3.checkbox("Acteurs ESS uniquement", value=("ESS" in d["famille_cible"]), key=f"s1_fess_{d['id']}")
        if od4.button("Recenser les acteurs de la zone", key=f"s1_btn_od_{d['id']}"):
            lignes_od, tot_od, err_od = requete_api_entreprises_cachee(d["code_naf"], d["departement_code"], mot_cle_od, filtre_ess_od, 20)
            if not err_od:
                d["echantillon_acteurs"] = lignes_od
                d["total_open_data_zone"] = tot_od
                if tot_od > 0:
                    d["nb_concurrents_directs"] = max(2, min(120, int(round(tot_od * 0.25))))
                st.success(f"Connexion directe INSEE réussie : {tot_od} établissement(s) actif(s) trouvé(s) sur le département.")
                st.rerun()
            else:
                lignes_sec, tot_sec = generer_panel_secours_sectoriel(d["secteur"], d["code_naf"], d["departement_code"], d["region"], filtre_ess_od)
                d["echantillon_acteurs"] = lignes_sec
                d["total_open_data_zone"] = tot_sec
                d["nb_concurrents_directs"] = max(3, min(60, int(round(tot_sec * 0.25))))
                st.warning(
                    f"L'API publique de l'État limite momentanément les requêtes depuis l'IP partagée Streamlit ({err_od}). "
                    f"Un panel statistique sectoriel calibré sur la région {d['region']} (~{tot_sec} établissements estimés) a été chargé."
                )
                st.rerun()

        if d["echantillon_acteurs"]:
            st.caption(f"Volume repéré sur la zone : **{d['total_open_data_zone']} structures** — Aperçu du panel (exporté dans l'Excel) :")
            st.dataframe(pd.DataFrame(d["echantillon_acteurs"]), use_container_width=True)

        with st.expander("Option : importer votre propre relevé concurrentiel (.csv ou .xlsx)"):
            up_comp = st.file_uploader("Charger un fichier de concurrents relevés sur le terrain", type=["csv", "xlsx"], key=f"s1_up_{d['id']}")
            if up_comp is not None:
                try:
                    df_up = pd.read_excel(up_comp) if str(up_comp.name).endswith(".xlsx") else pd.read_csv(up_comp, sep=None, engine="python")
                    d["echantillon_acteurs"] = df_up.head(30).to_dict(orient="records")
                    st.success(f"Relevé terrain importé ({len(d['echantillon_acteurs'])} lignes).")
                except Exception as exc:
                    st.error(f"Erreur de lecture : {exc}")

        st.markdown("---")
        st.subheader("Étape C — Dimensionnement du Marché (Assistant TAM / SAM) & Tarification")
        st.caption(
            f"Marché national de la filière *{d['secteur']}* : **{s_meta['marche_national_me']:.0f} M€/an** • "
            f"Poids économique INSEE de *{d['region']}* : **{POIDS_REGIONS_INSEE[d['region']]*100:.1f} %**."
        )
        as1, as2, as3 = st.columns([1.3, 1.3, 0.8])
        zones_list = list(ECHELLES_ZONE_GEO.keys())
        d["echelle_zone"] = as1.selectbox("Rayon géographique réel du projet :", zones_list, index=zones_list.index(d["echelle_zone"]), key=f"s1_ez_{d['id']}")
        cren_list = list(CRENEAUX_OFFRE_SAM.keys())
        d["creneau_sam"] = as2.selectbox("Largeur du créneau d'activité (filtre SAM) :", cren_list, index=cren_list.index(d["creneau_sam"]), key=f"s1_cr_{d['id']}")

        tam_sugg, sam_sugg = calculer_tam_sam_auto(s_meta, d["region"], d["echelle_zone"], d["creneau_sam"])
        as3.markdown(f"**Estimation auto :**  \nTAM = `{tam_sugg:.1f} M€`  \nSAM = `{sam_sugg:.1f} M€`")
        if as3.button("Appliquer TAM & SAM", key=f"s1_app_ts_{d['id']}"):
            d["tam_zone_me"] = tam_sugg
            d["sam_adressable_me"] = sam_sugg
            st.rerun()

        m1, m2, m3, m4 = st.columns(4)
        d["tam_zone_me"] = m1.number_input("Marché total zone — TAM (M€)", min_value=0.5, value=float(d["tam_zone_me"]), step=2.0, key=f"s1_tam_{d['id']}")
        d["sam_adressable_me"] = m2.number_input("Marché adressable — SAM (M€)", min_value=0.2, value=float(d["sam_adressable_me"]), step=1.0, key=f"s1_sam_{d['id']}")
        d["ca_actuel_ke"] = m3.number_input("CA / Produits actuels T0 (k€)", min_value=0.0, value=float(d["ca_actuel_ke"]), step=100.0, key=f"s1_cat0_{d['id']}")
        d["ca_cible_horizon_ke"] = m4.number_input("CA visé à terme (k€)", min_value=50.0, value=float(d["ca_cible_horizon_ke"]), step=100.0, key=f"s1_cacib_{d['id']}")

        st.markdown("##### Comparaison tarifaire (barème national pré-rempli modifiable) & Concurrence")
        st.caption(f"Unité métier : **{s_meta['unite_tarif']}** — *{s_meta['source_tarif']}*")
        pr1, pr2, pr3, pr4 = st.columns(4)
        d["tarif_client_unitaire"] = pr1.number_input("Tarif cible / client", min_value=0.1, value=float(d["tarif_client_unitaire"]), step=1.0, key=f"s1_tcli_{d['id']}")
        d["tarif_concurrent_ref"] = pr2.number_input("Tarif concurrents (réf. France)", min_value=0.1, value=float(d["tarif_concurrent_ref"]), step=1.0, key=f"s1_tref_{d['id']}")
        d["nb_concurrents_directs"] = pr3.number_input("Concurrents directs locaux", 0, 500, int(d["nb_concurrents_directs"]), 1, key=f"s1_nbc_{d['id']}")
        d["horizon_ans"] = pr4.number_input("Horizon plan (années)", 3, 10, int(d["horizon_ans"]), 1, key=f"s1_hor_{d['id']}")

        ec_live = round(((d["tarif_client_unitaire"] - d["tarif_concurrent_ref"]) / max(0.01, d["tarif_concurrent_ref"])) * 100.0, 1)
        pdm_live = round((d["ca_cible_horizon_ke"] / max(100.0, d["sam_adressable_me"] * 1000.0)) * 100.0, 2)
        k_m1, k_m2, k_m3 = st.columns(3)
        k_m1.metric("Écart tarifaire vs concurrence", f"{ec_live:+.1f} %", "Tarif compétitif / social" if ec_live <= 0 else "Tarif supérieur", delta_color="off")
        k_m2.metric("Part de marché visée (CA cible / SAM)", f"{pdm_live:.2f} %", "Réaliste (<= 25 %)" if pdm_live <= 25.0 else "Élevée / ambitieuse", delta_color="off")
        lbl_cr = f"Croissance annuelle du marché (% — France : +{s_meta['croissance_marche_an_pct']}%)"
        d["croissance_marche_locale_pct"] = k_m3.slider(lbl_cr, -5.0, 20.0, float(d["croissance_marche_locale_pct"]), 0.5, key=f"s1_crm_{d['id']}")

        opts_diff = [x[0] for x in PALIERS_SECTORIELS["diff_concurrentielle"]]
        sel_diff = st.selectbox("Palier objectif de différenciation face aux concurrents :", opts_diff, index=int(d["palier_diff_idx"]), key=f"s1_pdiff_{d['id']}")
        d["palier_diff_idx"] = opts_diff.index(sel_diff)
        d["preuves_terrain_ok"] = st.checkbox("Données vérifiées (bilans, relevés tarifaires ou sources publiques documentées)", value=bool(d["preuves_terrain_ok"]), key=f"s1_prv_{d['id']}")
        d["commentaire_marche"] = st.text_area("Commentaire Marché & Concurrence :", value=str(d["commentaire_marche"]), height=70, key=f"s1_cm_{d['id']}")

    # -------------------------------------------------------------------------
    # ONGLET 2 : NATURE INVESTISSEMENT, OUTIL PRODUCTIF, MODÈLES & GEARING
    # -------------------------------------------------------------------------
    with t2:
        with st.expander(" Guide pratique — Nature de l'investissement, usure de l'outil & 'Financing Gap'", expanded=False):
            st.markdown(
                "- **Nature de l'investissement & Outil productif :** indiquez si l'opération finance le **renouvellement/modernisation** de l'appareil de production ou un **plan de développement / conquête de nouveaux marchés**, ainsi que le **taux d'usure** des immobilisations (`Amortissements cumulés / Immobilisations brutes`). Si l'outil est vieillissant (`>= 70 %`) et que le projet cherche avant tout à conquérir de nouveaux marchés sans renouveler l'outil, l'alerte de **fuite en avant** s'active.\n"
                "- **Besoin de financement non servi & Gearing :** compare ce que la banque accepte de prêter aux besoins totaux pour isoler le montant à couvrir en haut de bilan (fonds propres / quasi-fonds propres)."
            )

        s_meta_2 = SECTEURS_REFERENTIEL[d["famille_cible"]][d["secteur"]]
        st.subheader(f"1. Benchmark des modèles existants dans la filière — {d['secteur']}")
        st.dataframe(pd.DataFrame(s_meta_2["modeles_types"]), use_container_width=True)

        st.markdown("---")
        st.subheader("2. Nature de l'investissement, État de l'appareil productif & Modèle économique")
        ni1, ni2, ni3 = st.columns([1.3, 1.0, 1.0])
        d["nature_investissement"] = ni1.selectbox(
            "Finalité dominante de l'investissement / prise de participation :",
            NATURES_INVESTISSEMENT,
            index=NATURES_INVESTISSEMENT.index(d["nature_investissement"]),
            key=f"s2_nat_{d['id']}",
        )
        d["taux_usure_outil_pct"] = ni2.slider(
            "Taux d'usure des immobilisations (%)",
            0.0,
            100.0,
            float(d["taux_usure_outil_pct"]),
            2.0,
            help="Amortissements cumulés / Immobilisations brutes. Au-delà de 70 %, l'outil de production est nettement vieillissant.",
            key=f"s2_usure_{d['id']}",
        )
        d["part_capex_renouvellement_pct"] = ni3.slider(
            "Part du CAPEX dédiée au renouvellement (%)",
            0.0,
            100.0,
            float(d["part_capex_renouvellement_pct"]),
            5.0,
            help="Part de l'enveloppe d'investissement servant à remplacer ou moderniser l'outil existant plutôt qu'à créer des capacités nouvelles.",
            key=f"s2_pren_{d['id']}",
        )

        opts_out = [x[0] for x in PALIERS_SECTORIELS["etat_outil_productif"]]
        sel_out = st.selectbox("Palier objectif d'état opérationnel de l'outil de production actuel :", opts_out, index=int(d["palier_outil_idx"]), key=f"s2_pout_{d['id']}")
        d["palier_outil_idx"] = opts_out.index(sel_out)

        mp1, mp2, mp3 = st.columns(3)
        lbl_eb = f"Marge d'EBITDA visée (% du CA — pairs : {s_meta_2['ebitda_median_pct']}%)"
        d["ebitda_cible_pct"] = mp1.slider(lbl_eb, -10.0, 60.0, float(d["ebitda_cible_pct"]), 0.5, key=f"s2_eb_{d['id']}")
        lbl_rec = f"CA récurrent / sécurisé (% — pairs : {s_meta_2['recurrence_mediane_pct']:.0f}%)"
        d["part_revenus_recurrents_pct"] = mp2.slider(lbl_rec, 0.0, 100.0, float(d["part_revenus_recurrents_pct"]), 2.0, key=f"s2_rec_{d['id']}")
        lbl_top3 = f"Poids du Top 3 clients/financeurs (% — pairs : {s_meta_2['concentration_top3_median_pct']:.0f}%)"
        d["concentration_top3_pct"] = mp3.slider(lbl_top3, 5.0, 100.0, float(d["concentration_top3_pct"]), 1.0, key=f"s2_top3_{d['id']}")

        opts_pip = [x[0] for x in PALIERS_SECTORIELS["solidite_pipeline"]]
        sel_pip = st.selectbox("Palier objectif de sécurisation du pipeline / carnet de commandes :", opts_pip, index=int(d["palier_pipeline_idx"]), key=f"s2_ppip_{d['id']}")
        d["palier_pipeline_idx"] = opts_pip.index(sel_pip)

        st.markdown("---")
        st.subheader("3. Besoin de Financement Non Servi ('Financing Gap') & Gearing")
        fn1, fn2, fn3 = st.columns(3)
        with fn1:
            st.markdown("**A. Besoins du plan**")
            d["besoin_capex_corporel_ke"] = st.number_input("CAPEX corporel / travaux / machines (k€)", min_value=0.0, value=float(d["besoin_capex_corporel_ke"]), step=50.0, key=f"s2_cap_{d['id']}")
            d["besoin_bfr_immat_montee_ke"] = st.number_input("BFR montée en charge & immatériel (k€)", min_value=0.0, value=float(d["besoin_bfr_immat_montee_ke"]), step=50.0, key=f"s2_bfr_{d['id']}")
            d["apport_autofin_subv_ke"] = st.number_input("Autofinancement & subventions acquises (k€)", min_value=0.0, value=float(d["apport_autofin_subv_ke"]), step=25.0, key=f"s2_sub_{d['id']}")
        with fn2:
            st.markdown("**B. Bilan actuel & Dette bancaire**")
            d["fonds_propres_existants_ke"] = st.number_input("Fonds propres / associatifs T0 (k€)", min_value=0.0, value=float(d["fonds_propres_existants_ke"]), step=50.0, key=f"s2_fp0_{d['id']}")
            d["dette_existante_ke"] = st.number_input("Dettes bancaires MLT T0 (k€)", min_value=0.0, value=float(d["dette_existante_ke"]), step=50.0, key=f"s2_dt0_{d['id']}")
            d["dette_bancaire_accordee_ke"] = st.number_input("Nouvelle dette bancaire mobilisable (k€)", min_value=0.0, value=float(d["dette_bancaire_accordee_ke"]), step=50.0, key=f"s2_dtn_{d['id']}")
        with fn3:
            st.markdown("**C. Haut de Bilan (FP / Quasi-FP)**")
            d["ticket_cdc_envisage_ke"] = st.number_input("Ticket CDC / Banque des Territoires (k€)", min_value=0.0, value=float(d["ticket_cdc_envisage_ke"]), step=50.0, key=f"s2_cdc_{d['id']}")
            d["co_investisseur_pari_passu_ke"] = st.number_input("Co-investisseurs / associés / partenaires (k€)", min_value=0.0, value=float(d["co_investisseur_pari_passu_ke"]), step=50.0, key=f"s2_coi_{d['id']}")

        b_f = evaluer_etude_sectorielle(d)
        gf1, gf2, gf3, gf4 = st.columns(4)
        gf1.metric("Besoin externe net", f"{b_f['besoin_net_externe_ke']:.0f} k€", f"Sur {b_f['besoin_brut_ke']:.0f} k€ bruts", delta_color="off")
        gf2.metric("Gap non servi par les banques", f"{b_f['gap_non_servi_ke']:.0f} k€", f"Haut de bilan : {b_f['total_haut_bilan_mobilise_ke']:.0f} k€", delta_color="off")
        gf3.metric("Gearing après opération", f"{b_f['gearing_apres_op_x']:.2f} x", f"Max toléré : {b_f['g_meta']['gearing_max_tolere']:.2f}x", delta_color="off")
        gf4.metric("Impasse résiduelle", f"{b_f['impasse_residuelle_ke']:.0f} k€", "Bouclé" if b_f["impasse_residuelle_ke"] <= 0 else "Manque à trouver", delta_color="off")

        d["commentaire_financement"] = st.text_area("Commentaire Outil productif, Financement & Gearing :", value=str(d["commentaire_financement"]), height=70, key=f"s2_cf_{d['id']}")

    # -------------------------------------------------------------------------
    # ONGLET 3 : IMPACT PROSPECTIF DE L'IA SUR LES MÉTIERS (3-5 ANS)
    # -------------------------------------------------------------------------
    with t3:
        with st.expander(" Guide pratique — Simulation prospective de l'IA sur les métiers", expanded=False):
            st.markdown(
                "Estime à horizon 3-5 ans le nombre d'ETP dont le poste évolue (fonctions support/admin et cœur de métier outillable), "
                "les budgets de formation et d'équipement nécessaires et la capacité opérationnelle redéployable."
            )

        st.subheader("Simulation prospective à 3–5 ans de l'impact de l'IA sur les métiers et compétences")
        ia1, ia2, ia3, ia4 = st.columns(4)
        d["etp_totaux"] = ia1.number_input("Effectif total étudié (ETP)", min_value=1.0, value=float(d["etp_totaux"]), step=2.0, key=f"s3_etp_{d['id']}")
        d["masse_salariale_ke_an"] = ia2.number_input("Masse salariale annuelle chargée (k€)", min_value=20.0, value=float(d["masse_salariale_ke_an"]), step=50.0, key=f"s3_ms_{d['id']}")
        d["part_etp_admin_support_pct"] = ia3.slider("Part fonctions support / admin (%)", 5.0, 70.0, float(d["part_etp_admin_support_pct"]), 1.0, key=f"s3_padm_{d['id']}")
        d["part_etp_coeur_transformable_pct"] = ia4.slider("Part cœur métier outillable IA (%)", 5.0, 80.0, float(d["part_etp_coeur_transformable_pct"]), 1.0, key=f"s3_pco_{d['id']}")

        scen_list = list(SCENARIOS_IA.keys())
        d["scenario_ia"] = st.radio("Scénario prospectif à 3–5 ans :", scen_list, index=scen_list.index(d["scenario_ia"]), key=f"s3_scen_{d['id']}")
        st.info(f"**Hypothèse du scénario :** {SCENARIOS_IA[d['scenario_ia']]['desc']}")

        opts_ia = [x[0] for x in PALIERS_SECTORIELS["maturite_ia"]]
        sel_ia = st.selectbox("Palier objectif de maturité actuelle face à l'IA :", opts_ia, index=int(d["palier_ia_idx"]), key=f"s3_pia_{d['id']}")
        d["palier_ia_idx"] = opts_ia.index(sel_ia)
        d["ia_souveraine_conformite_ok"] = st.checkbox(
            "Recours privilégié à des briques d'IA souveraines / européennes conformes RGPD & AI Act avec supervision humaine",
            value=bool(d["ia_souveraine_conformite_ok"]),
            key=f"s3_souv_{d['id']}",
        )

        b_ia = evaluer_etude_sectorielle(d)
        ik1, ik2, ik3, ik4 = st.columns(4)
        ik1.metric("Salariés dont le métier évolue", f"{b_ia['etp_exposes_ia']:.1f} ETP", f"{b_ia['pct_etp_exposes']:.0f} % de l'équipe", delta_color="off")
        ik2.metric("Budget Formation IA à prévoir", f"{b_ia['budget_form_ia_ke']:.1f} k€", "Montée en compétences", delta_color="off")
        ik3.metric("Budget Outillage & Licences IA", f"{b_ia['budget_equip_ia_ke']:.1f} k€", "Outillage sécurisé", delta_color="off")
        ik4.metric("Gain de temps / capacité métier", f"+{b_ia['gain_prod_pondere_pct']:.1f} %", f"~{b_ia['equivalent_etp_redeployable']:.1f} ETP ({b_ia['valeur_capacite_redeployable_ke_an']:.0f} k€/an)", delta_color="off")

        st.markdown("#### Comparaison des 3 scénarios prospectifs IA")
        st.dataframe(pd.DataFrame(b_ia["tableau_scenarios_ia"]), use_container_width=True)
        d["commentaire_ia"] = st.text_area("Commentaire Métiers, Compétences, Opportunités & Risques IA :", value=str(d["commentaire_ia"]), height=70, key=f"s3_cia_{d['id']}")

    # -------------------------------------------------------------------------
    # ONGLET 4 : SYNTHÈSE STRATÉGIQUE, BENCHMARK PAIRS & LIVRABLES OUVERTS
    # -------------------------------------------------------------------------
    with t4:
        b = evaluer_etude_sectorielle(d)

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Score Sectoriel Global", f"{b['score_final']:.1f} / 100", f"{b['ecart_seuil']:+.1f} pt vs seuil 65")
        k2.metric("Position vs Médiane France", f"{b['ecart_pairs']:+.1f} pt", f"Médiane secteur : {b['score_median_pairs']:.1f}/100", delta_color="off")
        k3.metric("Gap Financier Non Servi", f"{b['gap_non_servi_ke']:.0f} k€", f"Gearing après op. : {b['gearing_apres_op_x']:.2f}x", delta_color="off")
        k4.metric("Enveloppe Adaptation IA", f"{b['investissement_total_ia_ke']:.0f} k€", f"Pour {b['etp_exposes_ia']:.1f} ETP accompagnés", delta_color="off")

        with st.expander(" Aide à la lecture — Grille d'interprétation du Score Sectoriel (/100) et formule", expanded=False):
            st.dataframe(pd.DataFrame(TABLE_SEUILS_SECT), use_container_width=True)
            st.caption(f"**Détail du calcul :** {b['explication_note']}")

        st.success("**À retenir — Synthèse exécutive :**\n\n" + b["synthese_retenir"])

        if b["plafond_actif"]:
            st.error("Plafonnement actif (59/100 max) : au moins un point de blocage majeur (fuite en avant sur outil obsolète, impasse financière, EBITDA négatif ou part de marché excessive) a été détecté.")

        st.markdown("---")
        st.subheader("1. Positionnement de la cible face aux ratios médians français du secteur")
        st.caption(f"Sources statistiques : *{b['s_meta']['source_stat']}* • Repère Top 10 % : **{b['s_meta']['etalon_nom']}**.")
        st.dataframe(pd.DataFrame(b["comparatif_pairs"]), use_container_width=True)

        st.markdown("---")
        st.subheader("2. Profil sur les 5 axes stratégiques (Dossier vs Médiane des pairs vs Top 10 %)")
        ax_l, ax_r = st.columns([1.05, 1.15])
        with ax_l:
            for ax in b["axes_5"]:
                lbl_a = ax["Axe stratégique"]
                v_d = ax["Dossier (/100)"]
                v_m = ax["Médiane pairs (/100)"]
                v_t = ax["Top 10% (/100)"]
                ec_p = ax["Écart vs Pairs"]
                st.markdown(f"**{lbl_a}**  \n**Dossier : `{v_d:.0f}/100`** • *Médiane pairs : `{v_m:.0f}` ({ec_p})* • *Top 10% : `{v_t:.0f}`*")
                st.progress(int(min(100, max(0, round(v_d)))))
        with ax_r:
            st.dataframe(pd.DataFrame(b["axes_5"]), use_container_width=True)

        st.markdown("---")
        df_p_idx = b["df_proj"].set_index("Période")
        g1, g2 = st.columns(2)
        with g1:
            st.subheader("Trajectoire CA visé vs Croissance naturelle du marché (k€)")
            st.line_chart(df_p_idx[["CA projeté cible (k€)", "Trajectoire croissance marché (k€)"]])
        with g2:
            st.subheader("Montée en charge de la capacité dégagée par l'IA (k€/an)")
            st.line_chart(df_p_idx[["Gain capacité opérationnelle IA (k€/an)"]])

        st.markdown("---")
        st.subheader("3. Conditions de validation, Points de blocage (Red Flags) & Vigilances")
        cc1, cc2 = st.columns(2)
        with cc1:
            for c in b["conditions_liste"]:
                ico = "✅" if c["validee"] else "❌"
                c_lib = c["libelle"]
                c_det = c["detail"]
                st.markdown(f"- {ico} **{c_lib}** — {c_det}")
        with cc2:
            if b["red_flags"]:
                for rf in b["red_flags"]:
                    st.error(f"Point de blocage (Red Flag) : {rf}")
            else:
                st.success("Aucun point de blocage rédhibitoire identifié.")
            for vg in b["vigilances"]:
                st.warning(f"Point de vigilance : {vg}")

        st.markdown("---")
        st.subheader("4. Conclusions modifiables & Livrables (Tableur ouvert Excel `.xlsx` & Rapport A4 `.html`)")
        if not str(d.get("diagnostic_editable") or "").strip():
            d["diagnostic_editable"] = b["diag_defaut"]
        if st.button("Actualiser l'analyse avec les dernières saisies", key=f"s4_rg_d_{d['id']}"):
            d["diagnostic_editable"] = b["diag_defaut"]
            st.rerun()
        d["diagnostic_editable"] = st.text_area("1. Synthèse Marché, Outil/Modèles, Financement & IA", value=str(d["diagnostic_editable"]), height=155, key=f"s4_ta_d_{d['id']}")

        if not str(d.get("recommandations_editables") or "").strip():
            d["recommandations_editables"] = b["recos_defaut"]
        if st.button("Actualiser les recommandations stratégiques", key=f"s4_rg_r_{d['id']}"):
            d["recommandations_editables"] = b["recos_defaut"]
            st.rerun()
        d["recommandations_editables"] = st.text_area("2. Recommandations positionnement, outil, structuration & IA", value=str(d["recommandations_editables"]), height=115, key=f"s4_ta_r_{d['id']}")

        b_fin = evaluer_etude_sectorielle(d)
        if not str(d.get("avis_editable") or "").strip():
            d["avis_editable"] = b_fin["avis_defaut"]
        if st.button("Actualiser la note stratégique complète", key=f"s4_rg_a_{d['id']}"):
            d["avis_editable"] = b_fin["avis_defaut"]
            st.rerun()
        d["avis_editable"] = st.text_area("3. Note complète pour comité d'investissement / direction", value=str(d["avis_editable"]), height=195, key=f"s4_ta_a_{d['id']}")

        b_exp = evaluer_etude_sectorielle(d)
        slug = d["nom_etude"].lower().replace(" ", "_")[:45]
        ex1, ex2, ex3, ex4 = st.columns(4)
        ex1.download_button("Télécharger la note (.md)", data=b_exp["avis_retenu"].encode("utf-8"), file_name=f"etude_sectorielle_{slug}.md", mime="text/markdown")
        ex2.download_button("Tableur ouvert Lot 6 (.xlsx)", data=build_excel_sectoriel(d, b_exp), file_name=f"archetype_sectoriel_{slug}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        ex3.download_button("Rapport imprimable A4 (.html)", data=build_tbi_sectoriel_html(d, b_exp).encode("utf-8"), file_name=f"TBI_SECTORIEL_{slug}.html", mime="text/html")
        if ex4.button("Sauvegarder dans Supabase", key=f"s4_sb_{d['id']}"):
            if save_sect_to_supabase(sb_client, d, b_exp):
                st.success("Étude enregistrée dans Supabase (archetype_sectoriel).")
            else:
                st.warning("Supabase non configuré ou table absente : conservé en session locale.")
