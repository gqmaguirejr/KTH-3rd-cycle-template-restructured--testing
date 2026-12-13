#!/usr/bin/env python3.11
# -*- coding: utf-8 -*-
"""
sdg_classifier_dual_language.py

Audits and classifies research text against the UN SDGs using Elsevier V4,
UN DESA keyword sets, and dual-language auxiliary engineering terms (English and Swedish).
Also employs terms extracted by generate_swedish_sdg_dictionary.py

Supports:
  - Dual-language JSON ingestion (extracting primary & alternative titles,
    subtitles, keywords, and abstracts for 'eng' and 'swe').
  - Standalone PDF or text file ingestion.
  - In-text explicit SDG mention parsing.
  - In-place updating of JSON files with verified SDGs.

Note that the transformer model SDGdetector, performs poorly on technical documents as it was not trained on this kind of data.

OSDG https://github.com/osdg-ai/osdg-tool available at https://www.osdg.ai/ does much better than SDGdetector, but still not as specific as sdg_classifier_dual_language.py. However, according to its web page: "OSDG currently supports 15 languages: English, Arabic, Danish, Dutch, Finnish, French, German, Italian, Korean, Polish, Portuguese, Russian, Spanish, Swedish, and Turkish." See the paper at https://arxiv.org/abs/2211.11252

See also https://aurora-universities.eu/research/open-science/dashboard/deliverables/
There is a list of related efforts at https://aurora-universities.eu/research/open-science/dashboard/faq/

Note that OpenAlex has their own ML based SDG classifier, see https://help.openalex.org/data/sdgs/
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import unicodedata

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

import Elsevier_Data_Repository_V4_SDG_terms as sdg_dict

try:
    from uoa_additional_terms import UOA_ADDITIONAL_SDG_TERMS
except ImportError:
    UOA_ADDITIONAL_SDG_TERMS = {}

# ligature. LaTeX commonly does it for ff, fi, fl, ffi, ffl, ...
ligature_table= {'\ufb00': 'ff', # 'ﬀ'
                  '\ufb03': 'f‌f‌i', # 'ﬃ'
                  '\ufb04': 'ffl', # 'ﬄ'
                  '\ufb01': 'fi', # 'ﬁ'
                  '\ufb02': 'fl', # 'ﬂ'
                  '\ua732': 'AA', # 'Ꜳ'
                  '\ua733': 'aa', # 'ꜳ'
                  '\ua733': 'aa', # 'ꜳ'
                  '\u00c6': 'AE', # 'Æ'
                  '\u00e6': 'ae', # 'æ'
                  '\uab31': 'aə', # 'ꬱ'
                  '\ua734': 'AO', # 'Ꜵ'
                  '\ua735': 'ao', # 'ꜵ'
                  '\ua736': 'AU', # 'Ꜷ'
                  '\ua737': 'au', # 'ꜷ'
                  '\ua738': 'AV', # 'Ꜹ'
                  '\ua739': 'av', # 'ꜹ'
                  '\ua73a': 'AV', # 'Ꜻ'  - note the bar
                  '\ua73b': 'av', # 'ꜻ'  - note the bar
                  '\ua73c': 'AY', # 'Ꜽ'
                  '\ua76a': 'ET', # 'Ꝫ'
                  '\ua76b': 'et', # 'ꝫ'
                  '\uab41': 'əø', # 'ꭁ'
                  '\u01F6': 'Hv', # 'Ƕ'
                  '\u0195': 'hu', # 'ƕ'
                  '\u2114': 'lb', # '℔'
                  '\u1efa': 'IL', # 'Ỻ'
                  '\u0152': 'OE', # 'Œ'
                  '\u0153': 'oe', # 'œ'
                  '\ua74e': 'OO', # 'Ꝏ'
                  '\ua74f': 'oo', # 'ꝏ'
                  '\uab62': 'ɔe', # 'ꭢ'
                  '\u1e9e': 'fs', # 'ẞ'
                  '\u00df': 'fz', # 'ß'
                  '\ufb06': 'st', # 'ﬆ'
                  '\ufb05': 'ſt', # 'ﬅ'  -- long ST
                  '\ua728': 'Tz', # 'Ꜩ'
                  '\ua729': 'tz', # 'ꜩ'
                  '\u1d6b': 'ue', # 'ᵫ'
                  '\uab63': 'uo', # 'ꭣ'
                  #'\u0057': 'UU', # 'W'
                  #'\u0077': 'uu', # 'w'
                  '\ua760': 'VY', # 'Ꝡ'
                  '\ua761': 'vy', # 'ꝡ'
                  # 
                  '\u0238': 'db', # 'ȸ'
                  '\u02a3': 'dz', # 'ʣ'
                  '\u1b66': 'dʐ', # 'ꭦ'
                  '\u02a5': 'dʑ', # 'ʥ'
                  '\u02a4': 'dʒ', # 'ʤ'
                  '\u02a9': 'fŋ', # 'ʩ'
                  '\u02aa': 'ls', # 'ʪ'
                  '\u02ab': 'lz', # 'ʫ'
                  '\u026e': 'lʒ', # 'ɮ'
                  '\u0239': 'qp', # 'ȹ'
                  '\u02a8': 'tɕ', # 'ʨ'
                  '\u02a6': 'ts', # 'ʦ'
                  '\uab67': 'tʂ', # 'ꭧ'
                  '\u02a7': 'tʃ', # 'ʧ'
                  '\uab50': 'ui', # 'ꭐ'
                  '\uab51': 'ui', # 'ꭑ' -- turned ui
                  '\u026f': 'uu', # 'ɯ'
                  # digraphs with single code points
                  '\u01f1': 'DZ', # 'Ǳ'
                  '\u01f2': 'Dz', # 'ǲ'
                  '\u01f3': 'dz', # 'ǳ'
                  '\u01c4': 'DŽ', # 'Ǆ'
                  '\u01c5': 'Dž', # 'ǅ'
                  '\u01c6': 'dž', # 'ǆ'
                  '\u0132': 'IJ', # 'Ĳ'
                  '\u0133': 'ij', # 'ĳ'
                  '\u01c7': 'LJ', # 'Ǉ'
                  '\u01c8': 'Lj', # 'ǈ'
                  '\u01c9': 'lj', # 'ǉ'
                  '\u01ca': 'NJ', # 'Ǌ'
                  '\u01cb': 'Nj', # 'ǋ'
                  '\u01cc': 'nj', # 'ǌ'
                  '\u1d7a': 'th', # 'ᵺ'
                  }

def replace_ligature(s: str) -> str:
    global args
    # check for ligature and replace them with separate characters
    if not s:
        return s
    
    for l in ligature_table:
        if s.find(l) >= 0:
            if args.verbose:
                print("found ligature {0} replacing with {1}".format(l, ligature_table[l]))  
            s=s.replace(l, ligature_table[l])
    #
    return s

# Generic meta-terms that falsely inflate SDG scores across unrelated abstracts
GENERIC_SDG_META_TERMS = {
    "sdg", "sdgs", "sustainable development", "sustainable development goals",
    "sustainable development goals (sdgs)", "development goals", "agenda 2030",
    "the concept of sustainable development", "concept of sustainable development",
    "a sustainable development",
    # Swedish Terms
    "hållbar utveckling", "globala målen", "agenda2030"
}

HYPHEN_TO_ASCII = str.maketrans({
    "\u2010": "-",   # HYPHEN
    "\u2011": "-",   # NON-BREAKING HYPHEN (e.g., tracheostomy‑dependent)
    "\u2012": "-",   # FIGURE DASH
    "\ufe63": "-",   # SMALL HYPHEN-MINUS
    "\uff0d": "-",   # FULLWIDTH HYPHEN-MINUS
    "\u00ad": "",    # SOFT HYPHEN
    "\u2014": " ",   # EM DASH
    "\u2015": " ",   # HORIZONTAL BAR
})

# Define dedicated case-sensitive acronyms
ACRONYMS_SDG_TERMS: dict[int, list[str]] = {
    3: [
        # Clinical & Diagnostics
        "ECG", "ECGI", "EMG", "MRI", "CT", "PET-CT", "PET/CT",
        # Therapeutics, Biomaterials & Genetics
        "LNP", "mRNA", "2PP", "RUMS", "DNA", "RNA", "PZT", "PZT-5H",
        # Public Health & Protection
        "GBV",
        "NVH", "S&R",
        "SCI", "iSCI",
    ],
    4: [
        # Educational Acronyms
        "STEM", "STEAM", "VET",
        # Engineering Education & Pedagogical Models (Target 4.3 & 4.4)
        "CBL", "SDT", "WIA", "WIAs"

    ],
    6: [
        "CLEW", "CLEWs",
        "ABVA", "VA",
        "PINN", "PINNs",  # Physics-informed neural networks & AI infrastructure
        "RMG",
    ],
    7: [
        # Solar & Clean Generation
        "PV", "PVT", "CCS", "BECCS", "SNG",
        # Storage & Grid Infrastructure
        "BESS", "LIB", "LIBs", "SIB", "SIBs", "GSHP", "GSHPs", "LCOE",
        "HP", "HPs", "ASHP", 
        # Energy Modeling Frameworks
        "OSeMOSYS", "ESOMs", "CLEWs",
        # Grid Electrification & Vehicle-Grid Integration (Target 7.1 & 7.2)
        "V2G", "EV", "EVs", "BEV", "BEVs",
        # Concentrated Solar, Thermal Storage & Power Cycles (Target 7.2, 9.4, 13.2)
        "CSP", "TES", "sCO2", "P2H2P", "DNI",

        "EPC",

        "LFR", "SMR", "SMRs", "LBE", "Gen-IV", "GenIV", "AFA",

        "SB", "SBs", "PIPS",

        "RVACS", "USBO",

        "PWR", "PWRs",

        "SAF", # Sustainable Aviation Fuel
    ],
    9: [
        # Connectivity, AI & Computation
        "5G", "6G", "AI", "ML", "DL", "FL", "XAI", "XRL", "IoT",
        "MIMO", "RIS", "ssRIS", "SMS", "SCA", "FPPSCA", "OFDM", "RAN", "O-RAN",
        "RU", "RUs", "DU", "DUs", "CU", "CUs", "UE", "UEs",
        "O-RU", "O-RUs", "O-DU", "O-DUs", "O-CU", "O-CUs",
        "O-CU-CP", "O-CU-UP", "RIC", "SMO", "SLA",
        # Hardware, Robotics & Navigation
        "MEMS", "PCB", "MOSFET", "MOSFETs", "SiC", "AGV",
        "INS", "DVL",
        # Systems, Design & Digital Engineering
        "CPS", "BIM", "STEP", "AP242",
        "SANS",  # Small-Angle Neutron Scattering
        # Aerial Robotics & Urban Air Mobility (Target 9.1 & 9.5)
        "UAM", "UAV", "UAVs",
        # Industrial Decarbonization & Clean Facility Retrofit (Target 9.4)
        "BECCS", "DACCS", "CCS", "CRCF",

        # Additive Manufacturing & Advanced Characterization (Target 9.5)
        "AM", "XRD", "PBF", "PBF-EB", "PBF-LB",

        "EAF", "DRI", "H-DRI", "NG-DRI",

        # Fluid Dynamics & Acoustic Engineering (Target 9.5)
        "RANS", "URANS", "LES", "SWL", "BPF",

        # Electric & Freight Transport (Target 9.1 & 11.2)
        "EV", "EVs", "BEV", "BEVs", "HDV", "HDVs", "CLD", "CLDs",

        # Concentrated Solar, Thermal Storage & Power Cycles (Target 7.2, 9.4, 13.2)
        "CSP", "TES", "sCO2", "P2H2P", "DNI",

        # Field Robotics, Remote Sensing & Perception (Target 9.5)
        "LIDAR", "LiDAR", "IMU",

        "GIS",

        "BV", # BV (Biowaste Valorization)

        "SCV", "SCM", "RFID",

        "ABVA", "VA",

        "MCDA", "MCDM", "TRL",

        "DEM", "UGM", "UGMs", "OGM",

        "CNOSSOS-EU", "CNOSSOS",

        "LME", "LBE", "SSRT", "AFA",

        "NVH", "S&R",

        "PINN", "PINNs", # Physics-informed neural networks & AI infrastructure

        "SB", "SBs", "PIPS", "CFRP",

        "MRV", # Magnetic Resonance Velocimetry

        "RVACS", "USBO",

        "TAC", "D-TAC", # Track Access Charges
        "TRV", # abbreviation for Trafikverket

        "LHC", "CERN",

        "EVRP",

        # Light-water & boiling-water reactor engineering infrastructure (moved from SDG 7 FP list)
        "BWR", "BWRs", "LWR", "LWRs",
    ],
    10: [
        "iSCI",
        ],
    11: [
        # Public & Active Transit
        "BRT", "LRT", "TOD", "MaaS", "ITS",
        # Connected & Autonomous Transport (Target 11.2)
        "CAV", "CAVs",
        # Spatial Analysis & Built Environment
        "GIS",
        # Smart City Operations
        "ICCC", "ICCCs", "SPV", "SPVs",

        "EPC",

        "ABVA", "VA",

        "CNOSSOS-EU", "CNOSSOS",

        "NVH",

        "BEV", "EVRP",
    ],
    12: [
        # Metallurgy & Decarbonized Materials
        "EAF", "DRI", "H-DRI",
        # Circular Economy & Supply Chains
        "CMS", "CSC", "CSCs", "EoL", "XPS", "XPSs",
        # Material Characterization
        "FTIR", "TGA",

        "BV", # BV (Biowaste Valorization)

        "SCV", "SCM", "DPP",  # Digital Product Passport

        "UGM", "UGMs", "OGM",

        "FTIR", "AFM-IR", "nano-FTIR",

        # Life-cycle assessment acronym (moved from SDG 13 FP list)
        "LCA",
    ],
    13: [
        # Climate Metrics & Policy
        "GHG", "CDR", "NDC",
        # Heavy Industry Transition & Carbon Removal
        "H-DRI", "BECCS", "CCS", "DACCS", "CRCF",

        # Concentrated Solar, Thermal Storage & Power Cycles (Target 7.2, 9.4, 13.2)
        "CSP", "TES", "sCO2", "P2H2P", "DNI",

        "GWP", "F-gas",

        "CLEW", "CLEWs",
    ],
    14: [
        # Marine & Underwater Technology
        "AUV", "AUVs", "ROV", "ROVs", "DVL", "SONAR"
    ],
    17: [
        # Country classifications & Global North-South Cooperation
        "LMIC", "LMICs", "ODA",
        # Open Modeling & Inter-institutional Frameworks
        "CLEWs",
    ],
}

# Dual-Language Auxiliary Terms (English & Swedish)
AUXILIARY_SDG_TERMS = {
    1: [ # SDG 1 (No Poverty)
        # Mined high-yield poverty & low-income additions
        "poor", "poorer", "low-income", "income",
        "dålig", "fattig", "fattiga", "låginkomst",

        # Energy & Household Poverty
        "energy poverty", "household poverty", "energy coaching",
        "mobility coaching",

        # Land Tenure Rights, Access to Land & Deprivation (Target 1.4)
        "legal access to the land", "legal access to land",
        "adverse possession", "deprivation", "land tenure",

        "property rights",
        
        # Swedish Terms
        "äganderätt",
        
        "laglig tillgång till marken", "laglig rätt till marken",
        "besittningsrätt", "markrättigheter",
        "mobilitetscoachning", "personlig mobilitets-coachning",
        "energifattigdom", "hushållsfattigdom", "energicoachning",
        "fattigdom", "globalt mål 1 - ingen fattigdom", # "hållbar utveckling",
        "avskaffa fattigdom", "extrem fattigdom", "multidimensionell fattigdom",
        "relativ fattigdom", "sociala trygghetssystem", "grundläggande service",
        "ekonomiska resurser", "mikrofinansiering", "social trygghet", "fattigdomsminskning",
        "utsatta grupper", "ekonomisk utsatthet"
    ],
    2: [ # SDG 2 (Zero Hunger)
        # Mined high-yield agriculture & food additions
        "agriculture", "agricultural", "food", "food products",
        "nutritional", "crop", "crops",
        "jordbruket", "jordbruk", "livsmedel", "grödor",

        # Food systems & bio-based coatings / agriculture
        "food systems governance", "local food systems", "food supply systems",
        "food supply chain", "food security", "chitosan", "antimicrobial coatings",

        # Swedish Terms
        # Swedish Smallholder & Agricultural Investment Terms (Target 2.3 & 2.a)
        "småbrukare", "jordbruksmark", "jordbruksinvesteringar",
        "livsmedelspriser", "bymark",

        "livsmedelssystem", "matsystem", "livsmedelsförsörjning", "livsmedelsstyrning",
        "matsystemsstyrning", "livsmedelskedja",
        "avskaffa hunger", "tryggad livsmedelsförsörjning", "god näringsstatus",
        "hållbart jordbruk", "jordbrukets produktivitet", "småskaliga livsmedelsproducenter",
        "motståndskraftiga jordbruksmetoder", "genetisk mångfald", "livsmedelsmarknader",
        "livsmedelsstrategin", "matsvinn", "underernäring", "lokalproducerad mat"
    ],
    3: [ # SDG 3 (Good Health & Well-Being)
        # Mined clinical, injury & public health additions
        "cervical", "injury", "injuries", "public health",
        "folkhälsa", "skada", "skador",

        # Clinical & Cardiovascular
        "cardiac arrest", "cardiac", "electrocardiogram",
        "arrhythmia", "healthcare", "health care", "clinical adoption",
        "clinical", "clinicians", "medical imaging", "biomedical",
        "cardiovascular", "heart disease", "patient monitoring",
        "hospitalized patients", "vital signs", "e-health", "mhealth",
        # Biomechanics, Assistive Technology & Rehabilitation
        "prosthesis", "prostheses", "prosthetic", "prosthetic foot",
        "prosthetics", "prosthetic users", "transtibial", "transfemoral",
        "amputee", "amputees", "amputation", "orthosis", "orthoses",
        "orthotics", "biomechanics", "biomechanical", "gait",
        "gait analysis", "motion capture", "rehabilitation",
        "assistive technology", "assistive devices", "force plate",
        "force plates", "heel strike",
        # Targeted Drug Delivery, Neuromuscular & Vision
        "myopia", "microneedle", "microneedles", "drug delivery",
        "electromyography", "motor unit", "motor units", "radiation therapy",
        "radiotherapy", "spinal cord injury", "corticomuscular coherence",
        "wellbeing", "outdoor recreation",
        # --- Existing Clinical & Health Terms ---
        "health", "patient", "patients", "medicine",
        "disease", "diseases", "medical treatment", "cancer treatment", "therapy",
        # --- Built Environment, Housing & Mental Well-Being (Target 3.4) ---
        "well-being", "wellbeing", "mental health", "quality of life",
        "social cohesion", "loneliness", "involuntary loneliness",
        "healthy public spaces", "restorative environment", "nature connectedness",
        # --- Environmental Health: Noise, Air Quality & Particulates (Target 3.9) ---
        "traffic noise", "road traffic noise", "environmental noise", "noise annoyance",
        "particulate emissions", "particulate matter", "air quality", "air pollution",
        # --- MedTech, Biomaterials & Drug Delivery (Target 3.b) ---
        "drug delivery", "transdermal delivery", "deep lung delivery", "therapeutic delivery",
        "medical imaging", "orthovolt therapy", "active implants", "micro-implant",
        "implantable", "microneedles", "biomedical engineering", "biologics",
        # --- Health Systems & Climate Resilience (Target 3.8 & 3.d) ---
        "health systems", "healthcare services", "healthcare access", "access to healthcare",
        "health adaptation", "access to care", "care provision",
        # Environmental Acoustics & Noise Annoyance (Target 3.9)
        "acoustic annoyance", "noise annoyance",
        "inhabitants exposed to noise", "aircraft noise",
        # Biometrics, Psychophysiology & Road Safety (Target 3.6 & 3.4)
        "biometrics", "biometric data", "psychophysiology",
        "heart activity", "brain activity", "cognitive load",
        "risk perception", "road safety", "road users",
        "smartwatch", "smartwatches",

        # Road Transport Emissions & Environmental Health (Target 3.9)
        "global emissions", "tailpipe emissions", "decarbonising the sector",
        "decarbonising", "transport emissions",

        # Vehicle Tonal Noise & Acoustic Compliance (Target 3.9)
        "tonal noise", "acoustic legislation", "sound pressure levels",
        "sound power level",

        # Road Traffic Noise Pollution & Population Exposure (Target 3.9)
        "road traffic noise", "population exposure to noise", "noise exposure",
        "environmental acoustics", "noise mitigation",

        # Psychoacoustics, Annoying Sounds & Interior Comfort (Target 3.4 & 3.9)
        "annoying sound", "annoying sounds", "disturbing sounds", "disturbing sound",
        "interior noise", "interior vibration", "interior vibrations",
        "sound and vibration perception", "interior comfort",
        "vibrational interior comfort", "acoustic comfort",

        # Neurorehabilitation, Gait Analysis & Health Informatics (Target 3.4 & 3.8)
        "gait analysis", "pathological gait", "personalized rehabilitation",
        "individualized rehabilitation", "health informatics",
        "neuromusculoskeletal modeling", "sensorimotor impairment",

        "noise reduction systems",

        # Target 3.4: Radiotherapy & Oncology
        "adaptive radiation therapy", "lung cancer", "organs-at-risk", "dosimetric",

        # Target 3.4 & 3.8: Musculoskeletal Biomechanics & Ergonomic Injury Prevention
        "musculoskeletal", "joint loading", "injury mechanisms",

        # Environmental Noise Health Outcomes (Target 3.9)
        "sleep disturbance", "burden of disease", "noise events",
        "environmental noise directive",

        # Ophthalmology, Optometry & Vision Health (Target 3.4 & 3.8)
        "myopia control", "nearsightedness", "orthokeratology", "retina",
        "ocular diseases", "sight-threatening",
        "myopic", "myopes", "non-myopes", "emmetropia", "emmetropes",
        "contact lenses", "ophthalmology",

        "neuromodulation", "medical device",

        "biomarkers", "interstitial fluid",

        "oncology", "lymphoma", "breast cancer", "radiological",

        "mobile health", "self-management",

        "immunotherapy", "multiple myeloma",
        
        "prebiotic", "dietary fibre",

        "gene therapy", "gene therapies", "genetic diseases",

        "injury prevention", "home care", "homecare",

        "personalized medicine", "drug discovery",

        "Alzheimer's disease",

        "tracheostomy","intensive care", "adverse events",

        "head injuries", "head impacts", "in vivo",

        "menstruation", "menstrual",

        "thyroidectomy",

        "physical activity", "sedentary lifestyle", "sedentary lifestyles",

        "natural killer cell", "natural killer cells",


        # Swedish Terms
        "naturliga mördarceller", "nk-celler",
        "fysisk aktivitet", "stillasittande",

        "tyroidektomi",
        
        "menstruationscykel", "menstruationscykler",

        "trakeostomi", "intensivvård",

        "psykisk ohälsa", "psykosocial ohälsa", "utmattningssyndrom", "sjukfrånvaro",

        "Alzheimers sjukdom", "hjärn-mrt", "hjärntumör",
        
        "personlig medicin", "läkemedelsutveckling",
        
        "traumatisk hjärnskada", "traumatiska hjärnskador", "hjärnskada", "hjärnskador",
        
        "hjälpmedel", "skadeprevention",

        "hemtjänst", "hemtjänsten", "hälsoriskfaktorer", "personlig omvårdnad",

        "genterapi", "genterapier", "genetiska sjukdomar",
        
        "prebiotika", "prebiotiska", "kostfiber", "kostfibrer",
        
        "immunoterapi", "multipelt myelom",

        "protes", "protesfot", "underbensprotes", "protesbärare", "kraftplattor", "hälisättning",

        "hjärt-kärlsjukdomar", "kardiovaskulära sjukdomar", "egenvård", "mobilapplikationer",

        "onkologi", "lymfom", "bröstcancer", "radiologiska",

        "biomarkörer", "interstitiell vätska",

        "neuromodulering",

        "närsynthet", "ögonsjukdomar", "ortokeratologi",
        "näthinnan", "hornhinneförändringar", "synfältet",
        "myopin", "myopisk", "myoper", "icke-myoper", "icke-myoperna",
        "myopikontroll", "myopikontrollglasögon", "myopikontrolleffekt",
        "närsynthetsprogression", "närsynthetsutveckling",
        "emmetropi", "kontaktlinser", "hornhinnan",

        "sömnstörning", "sömnproblem", "bullerhändelser",
        
        "biomekanik", "biomekanisk", "biomekaniska",
        "muskuloskeletala", "ledbelastning", "skadeorsaker",

        "strålbehandling", "adaptiv strålbehandling", "tumör", "tumören",
        "lungcancer", "riskorgan", "dosplanering", "partikelstrålning",
        
        "ljuddämpningssystem",

        "gånganalys", "patologisk gång", "personlig rehabilitering",
        "individualiserade rehabiliteringsprogram", "hälsoinformatik",
        "neuromuskuloskeletal modellering",

        "störande ljud", "störande buller", "interiörbuller", "interiörvibrationer",
        "akustisk komfort", "upplevd komfort",

        "vägtrafikbuller", "bullerexponering", "befolkningens bullerexponering",
        "miljöakustik", "bullerbedömning",

        "globala utsläpp", "avgasutsläpp", "transportutsläpp",
        "utsläppsminskning",

        "tonalt ljud", "tonbrus", "akustiklagstiftning",
        "ljudtrycksnivåer", "ljudintensitetsnivåer",

        "biometrisk data", "biometriska data", "psykofysiologi",
        "hjärtaktivitet", "hjärnaktivitet", "kognitiv belastning",
        "riskuppfattning", "trafiksäkerhet", "trafikanter",
        "smartklockor", "smartklocka",

        "akustisk störning", "bullerstörning", "bullerstörningar",
        "bullerexponering",
        "hälso- och sjukvård", "sjukvårdssystem", "sjukvård", "vårdtillgång",
        "läkemedelstillförsel", "läkemedelsfrisättning", "medicinteknik", "medicinsk teknik",
        "medicinsk avbildning", "mikronålar", "läkemedel", "biologiska läkemedel",
        "mikroimplantat",
        "trafikbuller", "vägtrafikbuller", "miljöbuller", "bullerexponering",
        "partikelutsläpp", "luftkvalitet", "luftföroreningar",
        "välbefinnande", "psykiskt välbefinnande", "fysiskt välbefinnande", "välmående",
        "psykisk hälsa", "folkhälsa", "livskvalitet", "ensamhet", "ofrivillig ensamhet",
        "hälso- och sjukvård", "medicinsk teknik", "läkemedelstillförsel",
        "mikronålar", "hjärtstopp", "ryggmärgsskada", "gånganalys",
        "rehabilitering", "elektromyografi", "strålbehandling",
        "globalt mål 3 - hälsa och välbefinnande", "hälsovård",
        # "hållbar utveckling",
        "sjukvård",
        "hälsa och välbefinnande", "folkhälsa", "mödradödlighet",
        "barnadödlighet", "smittsamma sjukdomar", "icke-smittsamma sjukdomar",
        "psykisk hälsa", "missbruk", "trafikolyckor", "sexuell och reproduktiv hälsa",
        "allmän hälso- och sjukvård", "kemikalieexponering", "luftföroreningar och hälsa",
        "medicinteknik", "hjälpmedelsteknik", "välbefinnande", "friluftsliv", "naturkontakt"
    ],
    4: [ # SDG 4 (Quality Education)
        # Pedagogy & Educational Research
        "challenge-based learning", "teacher education", "teacher students",
        "digital competence", "pedagogical practice", "sloyd", "global competence",
        "education fiction", "digital response systems",
        "educational facilities", "classroom", "classrooms",
        # Teacher Professional Development & Assessment (Target 4.c & 4.1)
        "teacher training", "in-service teachers", "teacher competence",
        "knowledge assessment", "formative assessment", "comparative judgment",
        "peer learning", "stem education",

        # Engineering Pedagogy & STEM Education Equity (Target 4.3 & 4.5)
        "engineering education", "technical higher education", "technical university",

        # Challenge-Based Learning, Outreach & Authentic Learning (Target 4.3 & 4.4)
        "challenge-based learning", "stem outreach", "authentic learning",
        "work industry-related activities", "student engagement",
        "engineering education", "pedagogy", "pedagogies",

        # Higher Education Digitalization & Assessment Practices (Target 4.3 & 4.4)
        "digital assessment", "digital assessment practices", "assessment practice",
        "student-centred approach", "student-centered approach", "pedagogical development",

        # African higher education & university capacity
        "african universities", # "university",

        "reading comprehension",

        # Swedish Terms
        "läsförståelse",

        "afrikanska universitet", # "universitet",
        
        "digital bedömning", "digitala bedömningspraktiker", "bedömningspraktik",
        "bedömningspraktiker", "digitala hjälpmedel", "tekniska högskolor",
        "tekniskt lärosäte", "utbildningsutveckling", "studentcentrerat förhållningssätt",

        "challenge-based learning", "stem-outreach", "autentiskt lärande",
        "arbetslivsrelaterade aktiviteter", "studentengagemang",
        "ingenjörsutbildning", "forskarutbildning", "föruniversitär",

        "ingenjörsutbildning", "teknisk högre utbildning", "tekniskt universitet",
        "lärare", "lärares", "lärarnas", "elevsvar", "kunskapsbedömning",
        "bedömarkompetens", "kompetensutveckling", "kollegialt lärande",
        "likvärdig bedömning", "likvärdighet", "ämnesdidaktik", "ämnesdidaktiska",
        "teknikämnet", "skolverket", "årskurs", "skolinspektionen",
        "lärarutbildning", "lärarstudenter", "digital kompetens", "pedagogisk praktik",
        "slöjd", "utbildningsfiktion", "utmaningsbaserat lärande", "bedömning i skolan",
        "globalt mål 4 - god utbildning för alla", "utbildning",
        "god utbildning", "likvärdig utbildning", "inkluderande utbildning",
        "förskoleverksamhet", "grundskola", "gymnasieskola", "högre utbildning",
        "yrkesutbildning", "livslångt lärande", "läs- och skrivkunnighet",
        "didaktik", "klassrum", "skola", "skolor", "elever", "grundskoleelever",
    ],
    5: [ # SDG 5 (Gender Equality)
        # Mined core gender additions
        "women", "gender", "female",
        "kvinnor", "kön", "genus",

        # Diversity & Governance
        "corporate governance", "homosocial", "homosociality", "gender diversity",
        "gender equality", "female executives", "daughter effect",

        # Workplace Culture, STEM/Tech Gender Balance (Target 5.5)
        "male-dominated", "androcentric", "gender equality practices",
        "gendered power relations", "homosocial cultures",

        # Core Gender Equality & Anti-Discrimination (Targets 5.1 & 5.c)
        "gender gap", "gender bias", "gender discrimination", "gender disparity",
        "sexism", "women's rights",

        # Gender-Based Violence & Safety (Target 5.2)
        "gender-based violence", "domestic violence", "intimate partner violence",
        "sexual harassment", "violence against women",

        # Unpaid Care & Domestic Work (Target 5.4)
        "unpaid care", "parental leave", "work-life balance",

        # Women's Leadership, STEM & Economic Participation (Targets 5.5 & 5.b)
        "female leadership", "women in leadership", "women in stem",
        "female representation", "glass ceiling",

        # Swedish gender-based violence, sexual offenses & women's safety/mobility
        "gender-related violence", "gender-related crime", "women's mobility", "young girls",

        # Honor-based violence
        "honor-based violence", "honour-based violence",

        "gender identity", "heteronormativity",

        # Swedish Terms
        "könsidentitet", "genusteori",  "heteronormativitet",

        "hedersrelaterat våld",

        "genusrelaterat våld", "genusrelaterade brott", "sexualbrott", "kvinnors rörlighet",
        "unga flickor",

        "kvinnligt ledarskap", "kvinnlig representation", "glastak",

        "obetalt hemarbete", "föräldraledighet",

        "könsrelaterat våld", "våld i nära relationer", "mäns våld mot kvinnor", "sexuella trakasserier",
        
        "jämställdhetsintegrering", "könsroller", "könsdiskriminering", "könsfördelning",
        "könsgap", "kvinnors rättigheter",

        "mansdominerad", "mansdominerade", "androcentriska",
        "jämställdhetspraktiker", "könade maktrelationer", "ojämställdhet",
        "bolagsstyrning", "könsmässig mångfald",
        "jämställdhetsfond", "kvinnlig representation",
        "jämställdhet", "diskriminering av kvinnor", "våld mot kvinnor",
        "obetalt hem- och omsorgsarbete", "fullt deltagande i ledarskap",
        "reproduktiv hälsa", "lika rätt till ekonomiska resurser",
        "homosocialitet",
        "jämställdhetsintegrering", "styrelsesammansättning",
        "kvinnors deltagande i beslutsfattande", "jämställt beslutsfattande"

    ],
    6: [ # SDG 6 (Clean Water and Sanitation)
        # Water & Wastewater
        "groundwater intelligence", "greywater reuse", "rainwater harvesting",
        "water distribution networks", "wastewater treatment",

        # Water-Energy Nexus & Industrial Water Consumption (Target 6.4)
        "water impact", "water consumption", "water impacts",

        # Wastewater Facilities, Biological Treatment & Nitrogen Removal (Target 6.3)
        "wastewater treatment plant", "biological treatment process",
        "nitrogen removal", "sewage system", "wastewater temperature",

        # Groundwater Intelligence, Aquifer Mass-Balance & Tech Water Footprint (Target 6.4, 6.5)
        "groundwater intelligence", "water intelligence", "water-stressed",
        "local water risk", "circular water use", "aquifer mass-balance",
        "groundwater dependence", "sustainable water management",
        "physics-informed neural-network", "safe-aquifer",

        # Water Distribution Systems & Contamination Tracking (Target 6.1 & 6.3)
        "water distribution network", "contamination tracking",
        "contaminant flows", "contamination source",

        # Stormwater & Runoff Water Quality Treatment (Target 6.3)
        "road runoff", "run-off treatment", "sedimentation reservoir",
        "dissolved pollutants",

        # Swedish Terms
        "vattenförsörjning", "vattenförluster", "läcklokalisering",

        "dagvatten", "vägavrinning", "sedimentering", "reningssystem",
        "vattenprover",

        "vattenledningsnät", "vattenledningslaboratorium",
        "föroreningsspårning", "föroreningsflöden", "föroreningskälla",

        # Wastewater Process Optimization & High-Solids Flows (Target 6.3)
        "rening av avloppsvatten",
        
        "vattenintelligens", "grundvattenintelligens", "vattenstressade",
        "lokal vattenrisk", "cirkulär vattenanvändning", "grundvattenberoende",
        "hållbar vattenförvaltning", "säkra akviferer", "grundvattenstress",

        "spillvatten", "reningsverk", "reningsverket", "reningsprocess",
        "reningsprocessen", "biologisk rening", "biologiska reningsprocessen",
        "kväverening", "reningsresultat", "avloppsanläggningar",
        "va-huvudman", "va-huvudmannen", "va-huvudmännen",

        "vattenpåverkan", "vattenanvändning", "vattenförbrukning",
        "grundvatten", "gråvatten", "dagvattenhantering", "avloppsrening",
        "vattenförsörjning", "diväteoxid", "globalt mål 6 - rent vatten och sanitet",
        "rent vatten och sanitet", "sanitet",
        "dricksvatten", "sanitet och hygien", "vattenkvalitet",
        "vattenförorening", "avloppsvatten", "vatteneffektivitet","integrerad vattenresursförvaltning",
        "vattenskydd", "avsaltning",
       
    ],
    7: [ # SDG 7 (Affordable & Clean Energy)
        # Clean Energy, Grid & Heat Recovery
        "district heating", "excess heat", "heat recovery",
        "concentrating solar power", "smart meter", "smart meters",
        "demand flexibility", "energy transition", "lead-cooled reactor",
        "nuclear fuel", "electric power engineering", "supercritical co2",
        "energy storage", "battery", "batteries",
        "sodium-ion battery", "lithium-ion battery",
        "anode materials", "structural battery", 

        # --- Additions for Energy-Resilient & Efficient Production (Target 7.3) ---
        "rms creation", "energy-efficient manufacturing",

        # Energy Communities, Justice & Grid Flexibility (Target 7.1 & 7.2)
        "energy community", "energy communities", "energy justice",
        "flexibility capital", "just transition", "electricity grid",
        "smart grid", "smart grids",

        "photovoltaic-thermal", "pvt collector", "pvt collectors",
        "borehole regeneration", "ground source heat pump",

        # Transport Electrification & Grid Infrastructure (Target 7.2)
        "electrification", "freight electrification", "electric trucks",
        "charging infrastructure", "charging providers", "electricity suppliers",
        "electricity supply",

        # Waste Heat Recovery, Commercial Heat Pumps & Refrigeration Efficiency (Target 7.3)
        "heat recovery", "waste heat recovery", "surplus heat",
        "commercial refrigeration", "refrigeration system", "refrigeration systems",
        "air conditioning", "energy transition", "heat pumps",

        # Thermal Grids, Sector Coupling & Energy System Modelling (Target 7.3)
        "district heating systems", "district heating system",
        "excess heat recovery", "industrial excess heat", "urban excess heat",
        "thermal storage", "electric boilers", "energy system optimisation",
        "energy system optimization", "exergy analysis",

        # Bio-based Heating & Fossil Substitution (Target 7.2)
        "bio-oil", "tall oil pitch", "fast pyrolysis", "fossil oil",
        "power generation", "tradeoff between power generation",

        # Generation IV Nuclear, Fast Reactors & Heavy Liquid Metal Coolants (Target 7.a)
        "generation iv", "generation iv nuclear", "fast nuclear reactors",
        "fast reactors", "liquid metal cooled", "liquid lead",
        "lead-bismuth eutectic", "high-temperature energy applications",
        "heat-transfer medium", "nuclear reactor", "nuclear reactors",

        # Structural Batteries & Multifunctional Energy Storage (Target 7.2 & 7.a)
        "structural batteries", "structural battery", "structural electrolyte",
        "bicontinuous electrolytes", "energy density and mechanical performance",

        # Lead-Cooled Fast Reactors, Passive Safety & Nuclear Fuel (Target 7.a)
        "lead-cooled fast reactor", "next-generation reactor", "passively safe",
        "nuclear fuel", "actinide", "cladding integrity", "core design",

        # Transport Energy Consumption & Battery-Electric Fleets (Target 7.2 & 7.3)
        "energy consumption", "battery-electric", "battery-electric vehicle",
        "energy-minimal", "energy-informed",

        # SDG 7 (Target 7.2: Clean electricity & biofuels in maritime transit)
        "green electricity", "fossil-free operations", "fossil-free alternatives",

        # Advanced Nuclear Fuels, SMRs & Fast-Spectrum Systems (Target 7.a)
        "small modular reactor", "small modular reactors",
        "uranium mononitride", "advanced nuclear fuel",
        "fast-spectrum systems", "nuclear energy systems",

        # Reactor Physics, Pressurized Water Reactors & Fuel Depletion (Target 7.a)
        "pressurized water reactor", "pressurized water reactors",
        "reactor physics", "fuel pellets", "fuel depletion",
        "nodal calculations", "lattice calculations",

        # Target 7.2 & 7.3: Sustainable Aviation Fuels & Energy Efficiency
        "sustainable aviation fuel", "energy efficiency", "total energy use",

        # Target 7.3: Energy Conservation / Saving
        "save energy", "energy savings", "energy saving",

        "liquid hydrogen",

        # Hyphenated energy-efficiency compounds
        "energy-efficient", "energy efficient", "energy-efficient lighting", "led lighting",

        "biofuel", "biofuels", "renewable fuels",

        "electrocatalysis", "electrocatalysts", "energy conversion",
        
        "wind farm", "wind farms",

        "nuclear energy",

        "drop-in fuels", "HVO", "hydrogenated vegetable oil", 

        "water-gas shift", "water–gas shift", "water gas shift",

        # Swedish Terms
        "kärnfusion", "tokamak",

        "vatten-gas-skift", "vatten-gas-skiftreaktion", "vatten-gas-skiftreaktioner", "vattengasskift",
        
        "biomassaförgasning", "smältkarbonatbränslecell", "bränslecell",
        "energilagring", "energisektor", "energisäkerhet",

        "elbilsladdning", "smart laddning", "laststyrning",

        "drop-in-bränslen", "hydrerad vegetabilisk olja",
        "kärnenergi",
        
        "landbaserad vindkraft", "vindkraftsplanering", "vindkraftspotential", "utjämnad energikostnad",
        
        "elektrokatalys", "elektrokatalysatorer", "vattenspjälkning", "energiomvandling",

        "spillvärmeåtervinning",
        
        "bränsleceller", "vätgas",

        # Swedish biofuels & renewable fuels
        "biobränsle", "biobränslen", "biobränsleavdrag", "förnybara bränslen",

        "energieffektiv belysning",
        
        "hållbar flygfotogen", "flygfotogen", "flytande väte",

        # Target 7.3: Energy Conservation / Saving
        "spara energi",

        "vindkraftsparker", "vindkraftens",

        # Swedish Power Systems, Electricity Markets & Nuclear Energy (Target 7.1, 7.2 & 7.a)
        "kärnkraft", "elsystem", "elkraftssystem", "elmarknad", "elpriser",
        "elektriska energisystem", "kraftsystemstyrning", "rotationsenergi",
        "spänningsreglering",

        "elflyg", "energieffektivitet", "hållbart bränsle", "flygbränsle",

        "tryckvattenreaktor", "tryckvattenreaktorer",
        "reaktorfysik", "bränslekutsar", "bränsleutbränning",

        "små modulära reaktorer", "uranmononitrid",
        "avancerat kärnbränsle", "snabba reaktorsystem",
        "kärnenergisystem",


        "fossilfri", "högmiljöprestanda", "hög miljöprestanda",
        
        "energiförbrukning", "energianvändning", "batterielektriska",
        "batterielektrisk",

        "blykyld snabbreaktor", "nästa generations reaktor", "passivt säker",
        "kärnbränsle", "kapslingsintegriteten", "härddesign", "friklassning",

        "strukturella batterier", "strukturellt batteri", "strukturell elektrolyt",
        "energitäthet och mekanisk prestanda",

        "generation iv", "generation iv kärnkraft", "generation iv kärnkraftsreaktorer",
        "kärnkraftsreaktor", "kärnkraftsreaktorer", "snabb reaktor", "snabba reaktorer",
        "smält bly", "bly-vismut", "bly-vismut eutektisk",
        "värmetransportmedium", "högtemperatur-energiapplikationer",

        "bioolja", "tallbeck", "snabbpyrolys", "fossil olja",
        "elproduktion",

        "fjärrvärmesystem", "fjärrvärmenät", "återvinning av överskottsvärme",
        "industriell överskottsvärme", "urban överskottsvärme", "elpannor",
        "termisk lagring", "energisystemmodellering", "exergianalys",

        "värmeåtervinning", "överskottsvärme", "kylsystem",
        "kommersiell kyla", "luftkonditionering", "energiomställning",
        "värmepumpar", "värmepump", "energideklarationer",

        "elektrifiering", "laddinfrastruktur", "e-lastbilar",
        "eldrivna tunga lastbilar", "laddoperatörer", "elsystemet",
        "elbolag",

        "solhybridkollektor", "solhybridkollektorer", "bergvärmepump",
        "bergvärmepumpar", "borrhålsregenerering",
        "energigemenskap", "energigemenskaper", "energirättvisa",
        "flexibilitetskapital", "rättvis omställning", "smarta elnät",
        "smarta elmätare",

        # Swedish Energy Efficiency & Low-Energy Compounds (Target 7.3)
        "energisnål", "energisnåla", "energisnålt",
        "energisparande", "energianvändning", "energieffektivisering",
        "lågenergi", "energieffektiva produkter",
        "fjärrvärme", "spillvärme", "värmeåtervinning", "smarta mätare",
        "efterfrågeflexibilitet", "energiomställning", "blykyld reaktor",
        "kärnbränsle", "elkraftteknik",
        "hållbar energi", "förnybar energi", "energieffektivisering",
        "ren energiteknik", "fossilfria bränslen", "smarta elnät",
        "solceller", "vindkraft", "värmepumpar", "energylagring",
        "batteri", "batterier", "natriumjonbatterier", "litiumjonbatterier",
        "strukturella batterier",

    ],
    8: [ # SDG 8 (Decent Work and Economic Growth)
        # Mined high-yield labor, productivity & workplace additions
        "labor", "labour", "productivity", "workplace", "employees",
        "arbetskraft", "arbetsplats", "sysselsättning",

        # Workplace Safety & Manufacturing
        "safety culture", "safety practices", "construction sector",
        "collaborative product development", "assembly features",
        "social entrepreneurship", "social enterprises",

        # Sustainable Finance, Capital Allocation & Financial Sector (Target 8.10)
        "sustainable finance", "financial sector", "investment flows",
        "redirect investments", "redirecting investments", "green projects",
        "financing the climate transition",

        # Driver Ergonomics, Cognitive Load & Operator Safety (Target 8.8)
        "cognitive load", "human-machine interaction", "human-computer interaction",
        "remotely controlled vehicle", "driver information",

        # Resource Efficiency & Industrial Decoupling (Target 8.4)
        "recover metals", "metal recovery",
        "underutilized", "resource efficiency",

        # Capital Intensity, Project Bankability & Cost Competitiveness (Target 8.2)
        "cost competitiveness", "capital intensity", "bankability",
        "techno-economic analysis", "techno-economic optimization",

        # Financial Sector, Banking & Private Investment (Target 8.10)
        "sustainable finance regulations", "financial regulation",
        "private sector financing", "green investment",

        # Labor Ergonomics, Manual Labor Automation & Productivity (Target 8.2 & 8.8)
        "manual labor", "manual labour", "boost productivity", "improving efficiency",
        "workplace productivity", "harsh working conditions",

        # Swedish labor crime, informal work, collective bargaining & productivity
        "human trafficking", "undeclared work", "informal employment", "collective bargaining",
        "labor rights", "labour rights", "workplace crime", "labour exploitation", "labor exploitation",

        # Sustainable finance & private-sector investment
        "private sector finance", "sustainable finance",

        "work-related", "fall accidents",

        "psychosocial safety climate", "psychological safety", "employee voice",

        # Swedish Terms
        "psykosocialt säkerhetsklimat",

        "arbetsrelaterade", "fallolyckor",

        "ergonomics", "ergonomi", "work environment",


        "arbetsförhållanden", "goda arbetsförhållanden", "arbetsbelastning",
        "arbetsmiljö", "sjukskrivningar", "personalomsättning",

        "hållbar finansiering",
        
        "fackföreningar", "arbetsgivar-organisationer", "arbetsgivarorganisationer",

        "arbetslivskriminalitet", "människohandel", "svartarbete", "kollektivavtal",
        "arbetsmarknadens parter", "löneutveckling", "produktivitet", "byggbranschen",
        "osund konkurrens",

        "besöksnäringen",

        "manuellt arbete", "öka produktiviteten", "ökar produktiviteten",
        "öka effektiviteten", "arbetsmiljö i skogsbruket",

        "hållbarhetsregelverk", "hållbarhetsregelverken",
        "finansmarknadsreglering", "privat sektors finansiering",
        "investeringar för klimatomställning", "bank", "fond",

        "kostnadskonkurrenskraft", "kapitalkostnader", "finansierbarhet",
        "tekno-ekonomisk", "tekno-ekonomisk analys", "tekno-ekonomisk optimering",

        "återvinna metaller",
        "metallåtervinning", "resurseffektivitet",

        "kognitiv belastning", "människa-maskininteraktion",
        "människa-datorinteraktion", "fjärrstyrt fordon", "förarinformation",

        "hållbar finansiering", "finansiella sektorn", "finanssektorn",
        "investeringsflöden", "omfördela investeringar", "gröna projekt",

        "entreprenörskap", "socialt företagande", "idéburna verksamheter",
        "kooperativa företag", "sociala företag",
        "säkerhetskultur", "säkerhetspraktiker", "byggsektorn",
        "arbetsplatskultur", "monteringsegenskaper", "tillverkningsteknik",
        "anständiga arbetsvillkor", "ekonomisk tillväxt", "resurseffektivitet i konsumtion och produktion",
        "full sysselsättning", "ungdomsarbetslöshet", "tvångsarbete",
        "trygg arbetsmiljö", "arbetstagares rättigheter",
        "arbetsplatsolyckor", "produktionssystem", "monteringsprocesser", "arbetsmiljö"
    ],
    9: [ # SDG 9 (Industry, Innovation and Infrastructure)
        # Mined high-yield industry, software & innovation additions (scoped compounds)
        "industry", "industrialization", "industrialisation", "manufacturing industry",
        "software", "infrastructure", "innovation",
        "tillverkningsindustri", "industrisektorn", "programvara", "mjukvara", "infrastruktur",

        # Boiling-water & light-water reactor engineering (moved from SDG 7 FP list)
        "boiling water reactor", "boiling water reactors",
        "light water reactor", "light water reactors",
        "kokvattenreaktor", "kokvattenreaktorer",
        "lättvattenreaktor", "lättvattenreaktorer",

        # AI / Software / Digital Infrastructure
        "artificial intelligence", "machine learning", "deep learning",
        "federated learning", "neural network", "neural networks",
        "distributed computing", "edge computing", "edge devices",
        "internet of things", "sensor network", "telecommunications",
        "cloud computing", "data infrastructure", "anomaly detection",
        # Electrical & Hardware Engineering
        "power converter", "power converters", "traction inverter",
        "inverter", "inverters", "power electronics", "gate driver",
        "gate drivers", "silicon carbide",
        "semiconductor", "semiconductors", "soft switching",
        "printed circuit board", "hardware prototype",
        "circuit design",
        # Infrastructure, Transport, Robotics & Materials
        "rail freight", "rail infrastructure", "track access charges",
        "cell-free massive mimo", "reconfigurable intelligent surface",
        "articulated robot", "unbound granular materials", "asphalt binder",
        "additive manufacturing", "metasurface", "metasurfaces",
        "quantum sensor", "quantum sensors",
        "magnetometer", "magnetometers", "magnetometer array",
        "inertial navigation", "inertial navigation system",
        "autonomous vehicle", "autonomous vehicles",
        "autonomous underwater vehicle", "autonomous underwater vehicles",
        "radio access network", "manufacturing systems",
        "quantum sensing", "atomic magnetometer",
        "inertial sensor", "sensor fusion",
        "doppler velocity log",
        "road infrastructure", "asphalt concrete",
        "pavement engineering", "bitumen",
        "freight volume", "freight volumes",
        "passenger volume", "passenger volumes",
        "automated guided vehicle",
        # Open-RAN & Cellular Disaggregation (Target 9.c)
        "open ran", "open-ran",
        "radio unit", "radio units",
        "distributed unit", "distributed units",
        "centralized unit", "centralized units",
        "ran intelligent controller", "near-rt ric", "non-rt ric",
        "functional split", "functional splits", "wireless fronthaul",
        "optical fronthaul",
        # Automated Manufacturing & Assembly Systems (Target 9.2 & 9.5)
        "automated assembly", "assembly systems", "product development",
        "concept detailing", "manufacturing process", "manufacturing systems",
        "specialized equipment", "feeders, grippers, and fixtures",
        "product information model", "step ap242",

        # Enterprise Finance & Capital Supply (Target 9.3)
        "access to financial services", "affordable credit", "access to finance",
        "venture debt", "growth capital",

        # Turbomachinery, Aerodynamics & Computational Mechanics
        "aeroelastic", "aeroelasticity", "transonic", "compressor cascade",
        "turbomachinery", "aeroengine", "aeroengines", "aerodynamic damping",
        "axial compressor", "flutter onset",

        # Advanced Materials Engineering & Metallurgy
        "stainless steel", "stainless steels", "duplex stainless steel",
        "phase separation", "phase transformation", "neutron scattering",
        "neutron diffraction", "intermetallic", "intermetallics",

        # Aerial Transport Infrastructure, Logistics & Drones (Target 9.1 & 9.5)
        "drone", "drones", "drone industry", "drone transport",
        "drone services", "urban air mobility", "unmanned aerial vehicle",
        "transport of goods", "simulation platform", "flight routes",

        # Industrial Robotics, Kinematics & Calibration (Target 9.2 & 9.5)
        "articulated robot", "articulated robots",
        "industrial robot", "industrial robots", "industrial robotics",
        "robotic system", "robotic systems", "end-effector", "end-effectors",
        "robot accuracy", "robot calibration", "stiffness model", "joint stiffness",
        "high-precision", "high precision", "contact applications",

        # Carbon Capture Plant Infrastructure & Engineering (Target 9.4)
        "capture facility", "capture facilities", "capture technology",
        "capture technologies", "pressurized capture", "physical design",
        "technoeconomic", "techno-economic", "beccs facilities",

        # Rail Systems Engineering & Infrastructure Asset Management (Target 9.1)
        "systems engineering", "rail infrastructure", "rail main lines",
        "model-based systems engineering", "asset management",
        "railway infrastructure", "tracks and yards",
        # Rail Infrastructure Capacity, Redundancy & Maintenance (Target 9.1)
        "rail freight", "freight trains", "freight transport",
        "track fees", "track charges", "rail network", "railway network",
        "triangular tracks", "maintenance backlog", "intermodal transport",


        # Advanced Additive Manufacturing & Characterization (Target 9.5)
        "powder bed fusion", "electron beam powder bed fusion",
        "laser powder bed fusion", "synchrotron", "synchrotron techniques",
        "synchrotron x-ray", "melt pool", "rapid solidification",
        "alloy design", "hot work tool steel",

        # Clean Metallurgy, Hydrogen Processing & Upscaling (Target 9.4 & 9.5)
        "hydrogen reduction", "solid-state hydrogen reduction",
        "metal production", "alloy production", "alloy powders",
        "powder metallurgy", "upscaling", "tube furnace",
        "horizontal tube furnace", "chemical homogeneity",

        # Powertrain Engineering, Compressors & Turbomachinery (Target 9.4 & 9.5)
        "centrifugal compressor", "centrifugal compressors", "heavy-duty truck",
        "heavy-duty trucks", "truck powertrain", "truck powertrains",
        "turbocharger", "turbochargers", "aero-acoustics", "aeroacoustics",
        "blade design", "impeller", "impellers", "volute", "volutes",

        # Heavy Industry Process Pilot & Furnace Infrastructure (Target 9.4)
        "industrial pilot", "pilot-scale", "pilot trials",
        "electric arc furnace", "shaft furnace",

        # Field Robotics, Heavy Mobile Machinery & Off-Road Automation (Target 9.4 & 9.5)
        "autonomous systems", "forest machinery", "path planning",
        "unstructured terrain", "off-road", "terrain-vehicle interaction",
        "field robotics", "intelligent machinery",

        # Water & Wastewater Infrastructure (Target 9.1 & 9.4)
        "wastewater treatment", "wastewater treatment plant",
        "municipal water", "water infrastructure", "sanitation infrastructure",

        # Open Science, Research Infrastructure & Open Source (Target 9.5)
        "open science", "open source", "open-source software",
        "open-source",

        # Smart Supply Chains, Industrial IoT & Factory Logistics (Target 9.2 & 9.4)
        "supply chain visibility", "supply chain management", "extended supply chain",
        "extended supply chains", "intelligent supply chains", "intelligent supply chain",
        "manufacturing companies", "real-time visibility", "technological integration",
        "incoming goods",

        # Utility Infrastructure, Process Modeling & Plant Sizing (Target 9.1 & 9.4)
        "process modeling", "process modelling", "thermodynamic modeling",
        "thermodynamic modelling", "infrastructure investment", "facility dimensioning",

        # Building Utility Infrastructure, Living Labs & Decision Support (Target 9.1 & 9.4)
        "water and wastewater infrastructure", "wastewater infrastructure",
        "water utilities", "pilot installations", "living lab",
        "decision-support framework", "multi-criteria decision analysis",
        "evaporative cooling", "numerical modelling", "numerically modelled",

        # Pavement Engineering, Unbound Granular Materials & Aggregate Mechanics (Target 9.1 & 9.5)
        "unbound granular material", "unbound granular materials",
        "asphalt pavement layers", "asphalt pavement", "pavement layers",
        "pavement performance", "pavement design", "pavement structural design",
        "road materials", "road construction", "discrete element method",
        "aggregate fracture",

        # Acoustic Sensing, Traffic Monitoring Hardware & Sensor Networks (Target 9.1 & 9.5)
        "acoustic sensing", "noise sensors", "noise sensor", "traffic sensor",
        "traffic sensors", "multifunctional sensors", "roadside noise sensors",
        "traffic monitoring", "intelligent traffic management", "traffic flow estimation",
        "environmental acoustics",

        # High-Temperature Structural Alloys & Liquid Metal Degradation (Target 9.5)
        "alumina-forming steels", "alumina-forming austenitic",
        "alumina-forming austenitic steel", "liquid metal embrittlement",
        "liquid metal corrosion", "erosion-corrosion", "slow strain rate testing",
        "ferritic steel", "martensitic steel",

        # Rail Vehicle Engineering, Component Testing & Noise Abatement (Target 9.1 & 9.5)
        "rail vehicles", "rail vehicle", "rail vehicle design",
        "train interiors", "train interior", "shaker rigs", "shaker rig",
        "squeak and rattle", "vibration testing", "source isolation",
        "interior noise and vibration", "interior noise", "operating vehicles",

        # Resilient Water Infrastructure, AI Telemetry & Data Center Footprints (Target 9.1 & 9.5)
        "resilient infrastructure", "water intelligence", "digital infrastructure",
        "groundwater intelligence", "monitoring-system design", "data centres",
        "physics-informed neural-network", "physics-informed neural network",

        # Structural Batteries, Multifunctional Composites & Advanced Electrolytes (Target 9.5)
        "structural batteries", "structural battery", "structural electrolyte",
        "structural electrolytes", "structural electrodes", "structural electrode",
        "bicontinuous electrolytes", "bicontinuous polymer-liquid electrolytes",
        "multifunctional materials", "carbon fibers", "carbon fiber",
        "polymerization-induced phase separation", "fiber-matrix adhesion",
        "laminated structural batteries",

        # Experimental & Computational Fluid Mechanics, Rheology & Industrial Flows (Target 9.4 & 9.5)
        "magnetic resonance velocimetry",
        "turbulent flows", "turbulent pipe flows", "non-newtonian fluids",
        "non-newtonian", "rheological models", "particle-laden",
        "paper industry", "flow phenomena",

        # Bio-based Coatings, Nanocomposites & Corrosion Engineering (Target 9.4 & 9.5)
        "nanocomposites", "nanocomposite", "nanoparticles", "nanoparticle",
        "corrosion prevention", "corrosion resistance", "anticorrosive coatings",
        "anti-corrosion", "antifouling", "biopolymer", "biomaterial",
        "surface coatings", "functional coatings",

        # Digital Fabrication, Structural Optimization & Computational Design (Target 9.4 & 9.5)
        "fabrication methods", "digital fabrication", "structural efficiency",
        "computational design", "design processes", "design process",
        "analysis and simulation",

        # Railway Track Infrastructure, Rolling-Stock Wear & Access Charges (Target 9.1 & 9.4)
        "railway", "railways", "track access charges", "differentiated track access charges",
        "track-friendly vehicles", "rail damage", "track maintenance",
        "axle load", "average axle load",

        # Large-Scale Scientific Research Infrastructure & Particle Physics (Target 9.5)
        "large hadron collider", "particle physics", "high-energy physics",
        "detector calibration", "charged particle tracks",

        # SDG 9 (Target 9.2 & 9.4: resilient industrial manufacturing and retrofit/upgrade capabilities
        "reconfigurable manufacturing systems", "reconfigurable manufacturing system",
        "design for assembly", "modular product architecture", "manufacturing resilience",

        # Railway Network Demand, Forecasting & Infrastructure Investment (Target 9.1)
        "railroad", "railroads", "rail passenger demand", "passenger demand",
        "investments in the railway network", "guided transport",

        # Duct Acoustics, Aeroacoustics & Engine Noise Reduction Hardware (Target 9.4 & 9.5)
        "duct acoustics", "perforated plates", "perforated plate",
        "transfer impedance", "noise reduction systems", "aircraft liners",
        "jet engines", "mufflers", "grazing flow", "scattering matrix",

        # Advanced Nuclear Materials & Irradiation Characterization (Target 9.5)
        "uranium mononitride", "small modular reactors",
        "nuclear energy systems", "irradiation damage", "ion implantation",

        # Scientific Machine Learning & Surrogate Modeling (Target 9.5)
        "surrogate models", "surrogate model", "uncertainty quantification",
        "deep neural networks", "recurrent neural networks",

        # Target 9.5: Scientific Research, AI/RL & Computational Engineering
        "reinforcement learning", "deep reinforcement learning",
        "multi-agent reinforcement learning", "fluid mechanics",
        "active flow control", "drag reduction",
        "numerical simulations", "high-performance computers",

        # Target 9.5
        "finite element models", "finite element model", "structural dynamics",

        # Target 9.5
        "multiphase flows", "multiphase flow", "computer simulations",
        "rheology", "paper pulp processing", "industrial processes",

        # Geotechnical & Transport Infrastructure Engineering (Target 9.1)
        "tunnel projects", "tunnel project", "geotechnical risks", "georisks",
        "construction projects",

        # Industrial R&D, Automotive Engineering & Virtual Prototyping (Target 9.5)
        "vehicle manufacturers", "vehicle dynamics", "driving simulator",
        "driving simulators", "computer-aided engineering",

        # Targets 9.1 & 9.5: Railway Electrification & Simulation
        "electric railways", "pantograph-catenary", "overhead contact line",
        "finite element modelling",

        # Road & Pavement Infrastructure Engineering (Target 9.1 & 9.5)
        "flexible pavements", "subgrade", "subgrades", "resilient modulus",

        # Target 9.1 on regional/transborder and sustainable transit infrastructure
        "mobility hub", "mobility hubs", "intermodality",

        "rolling stock", "railway procurement",

        "dam safety", "hydraulic structure", "hydraulic structures", "spillway", "spillways", "cavitation",
        "shotcrete", "rock support",

        # Structural engineering, precast concrete & non-destructive testing
        "precast concrete", "non-destructive testing", "semi-destructive testing", "full-scale testing",
        "structural capacity", "structural survey", "technical standards", "eurocodes",

        # Digital transformation & PropTech
        "digital transformation", "digitalization", "proptech", "smart buildings",

        "hollow core slabs", "sandwich panels",

        # Concrete dams, structural reliability & design codes
        "concrete dam", "concrete dams", "model code", "structural reliability", "partial safety factor",

        # High-speed rail, bridge engineering & structural optimization
        "high-speed railway", "railway bridge", "railway bridges",
        "structural optimisation", "structural optimization", "structural health monitoring",

        "technological advancements",

        "bioprocessing", "continuous manufacturing", 

        "3d-printed", "microfabrication",

        "reaction efficiency", "industrially applicable",

        "metal–organic frameworks", "metal-organic frameworks", "covalent organic frameworks",

        "graph database",

        "corrosion", "material degradation",

        "kraft pulping", "kraft pulp", "kraft mills", "unit operation",

        "biotechnology", "automated system", "production system",

        "biocatalysis", "biocatalytic", "enzyme catalysis", "scaled-up",

        "atomic force microscopy",

        "human-robot collaboration", "human-robot interaction",
    
        "cybersecurity",

        "wireless", "wireless waveforms", "wired or wireless", "communication systems", "modern communication systems",

        "electrolyser", "electrolyzer", "steel plant",

        "industrial heat",

        "MIMO-system",

        "network digital twin", "digital twin",

        "blockchain", "smart contract", "large language model",

        "beamforming",
        "silicon micromachining",


        # Swedish Terms
        "kiselmikromekanik", "strålformning",

        "smarta kontrakt", "stora språkmodeller",
        
        "trådlösa", "federerad inlärning", "digital nätverkstvilling", "digital tvilling",

        "MIMO-kommunikationsnätverk",

        "industrivärme", "processvärme",

        "elektrolysör", "elektrolysörer", "stålverk", "stålverket", "ljusbågsugn",

        "cybersäkerhet",

        "numerisk modellering",
        
        "atomkraftsmikroskopi",
        
        "biokatalys", "biokatalytisk", "enzymkatalys", "pappers- och massaindustrin",

        "bioteknik", "automatiserade system", "produktionssystem",
        
        "sulfatmassaframställning", "kraftmassafabriker", "enhetsoperation",
        
        "korrosion", "materialdegradering",
        
        "grafdatabas", "datainfrastruktur",
        
        "metallorganiska ramverk", "kovalenta organiska ramverk",
        
        "reaktionseffektivitet", "industriellt tillämpbar",

        "3d-printning", "3d-printade", 

        "bioprocessering", "kontinuerlig produktion",

        "teknikmognad", "transportsystemet",

        "kombitrafik", "kontaktledningen", "ellastbil", # "terminaler",


        # Swedish university innovation policy
        "innovationspolicy", "innovationspolitik", "innovationsprojekt",

        "höghastighetsjärnväg", "strukturoptimering", "samverkansbroar", "brokonstruktionens",
        
        "adaptiv styrning", "modellprediktiv styrning", "byggnadens styrsystem",

        "betongdammar", "betongdammars", "stabilitetsberäkning", "partialkoefficient",

        "digital transformation", "digitalisering", "affärsmodellsinnovation",
        
        "prefabricerad betong", "oförstörande provning", "fullskaleprovning", "bärförmåga",
        "tekniska standarder", "eurokoder",

        "bergförstärkning",
        
        "dammsäkerhet", "hydraulisk struktur", "utskov", "kavitation",
        
        "nattåg", "nattågen", "sovvagn", "sovvagnar", "liggvagn", "liggvagnar",
        "personvagnar", "lok och vagnar", "rullande materiel",

        "mobilitetshubb", "mobilitetshubbar", "intermodalitet",

        # Swedish Civil & Tunnel Infrastructure Engineering (Target 9.1 & 9.5)
        "trafiktunnlar", "sprutbetong", "bergrum", "bärförmåga",

        # Target 9.1: regional and transborder infrastructure
        "vattenvägen",

        # Target 9.1: rail infrastructure maintenance
        "banarbetet",

        "fordonstillverkare", "fordonsdynamik", "körsimulator",
        "körsimulatorer", "datorstödd teknik",

        "järnvägsfordon",

        "transportinfrastruktur", "tunnelprojekt", "bergtunnelprojekt",
        "georisk", "georisker", "byggprojekt",

        "flerfasflöden", "reologi", "pappersmassa",
        "industriella processer", "datorberäkningar", "datorsimuleringar",

        "finita elementmodeller", "finita elementmetoden", "strukturdynamik",
        "numeriska simuleringar",

        "förstärkningsinlärning", "djup förstärkningsinlärning",
        "fluidmekanik", "strömningsmekaniken", "aktiv flödeskontroll",
        "strömningskontroll", "dragreduktion", "numerisk simulering",
        "högpresterande datorer",

        "surrogatmodeller", "osäkerhetskvantifiering",

        "uranmononitrid", "små modulära reaktorer",
        "kärnenergisystem", "strålskador", "jonimplantering",

        "kanalakustik", "perforerade plattor", "perforerad platta",
        "perforerade plåtar", "ljuddämpningssystem", "flygplansmotorer",
        "förbränningsmotorer", "turbofläktmotorer", "transferimpedans",

        "järnvägsinvesteringar", "efterfrågan på tågresor", "spårbunden trafik",

        "omkonfigurerbara tillverkningssystem",

        "partikelfysik", "högenergifysik",

        "järnväg", "järnvägsinfrastruktur", "banavgifter", "spårslitage",
        "banunderhåll", "axeltryck", "spårvänliga fordon", "trafikverket",

        "tillverkningsmetoder", "digital tillverkning", "strukturell effektivitet",
        "designprocesser", "analys och simulering",

        "nanokompositer", "nanokomposit", "nanopartiklar", "korrosionsskydd",
        "korrosionsresistens", "korrosionsskyddande beläggningar", "biopolymer",
        "biomaterial", "antimikrobiella beläggningar",

        "magnetresonansvelocimetri", "turbulenta flöden", "icke-newtonska vätskor",
        "reologiska modeller", "pappersindustrin", "strömningsdynamik",

        "strukturella batterier", "strukturellt batteri", "strukturell elektrolyt",
        "strukturella elektrolyter", "strukturella elektroder", "strukturell elektrod",
        "bikontinuerlig elektrolyter", "multifunktionella material",
        "kolfibrer", "kolfiber", "polymerisationsinducerad fasseparation",
        "laminerade strukturella batterier",

        "resilient infrastruktur", "digital infrastruktur", "vattenintelligens",
        "grundvattenintelligens", "datacenter", "monitoreringssystem",
        "fysikinformerad neural nätverksmodell",

        "spårfordon", "tåginredning", "skakrigg", "skakriggar",
        "skrammel och gnissel", "vibrationstestning", "källisolering",
        "interiörbuller",

        "aluminiumoxidbildande stål", "flytande metallförsprödning",
        "flytande metallkorrosion", "erosionskorrosion",
        "ferritiskt stål", "martensitiskt stål",

        "akustisk avkänning", "ljudnivåmätare", "bullersensorer", "bullersensor",
        "trafiksensorer", "trafiksensor", "trafikövervakning", "trafikflödesberäkning",
        "intelligent trafikledning", "miljöakustik",

        "obundet granulärt material", "obundna granulära material",
        "asfaltbeläggningslager", "vägbeläggning", "vägbeläggningens prestanda",
        "vägbyggnad", "vägutformning", "diskreta elementmetoden",
        "aggregatbrott", "ballastmaterial",

        "vatten- och avloppssystem", "vatten- och avloppssystemen",
        "va-bolag", "pilotanläggningar", "pilotanläggning",
        "beslutsstödsramverk", "flerkriteriebeslutsanalys",
        "flerkriterieanalys", "resiliens och flexibilitet",
        "evaporativ kylning",

        "processmodellering", "termodynamisk modellering", "utbyggnadsplanering",
        "vatten- och avloppsanläggningar", "avloppsanläggning", "reningsverk",
        "dimensionering och drift", "investeringar i organisationens historia",

        "synlighet i försörjningskedjor", "försörjningskedjor", "försörjningskedja",
        "utökade försörjningskedjor", "intelligenta försörjningskedjor",
        "tillverkande företag", "realtidsvisibilitet", "inkommande gods",
        "teknisk integration", "interorganisatoriskt samarbete",

        "öppen vetenskap", "öppen källkod",
        
        "avloppsrening", "avloppsreningsverk", "vatteninfrastruktur",
        "kommunalt vatten",

        "autonoma system", "skogsmaskiner", "skogsmaskin", "vägplanering",
        "ostrukturerad terräng", "intelligenta maskiner", "markberedning",

        "industriell pilot", "pilotskalig", "pilotförsök",
        "ljusbågsugn", "schaktugn",

        "centrifugalkompressor", "centrifugalkompressorer", "tunga lastbilar",
        "lastbilar", "turboladdare", "aeroakustik", "bladdesign",
        "pumphjul", "volut", "turbomaskiner",

        "vätereduktion", "vätgasreduktion", "solid-state vätereduktion",
        "metallproduktion", "legeringsframställning", "legeringsproduktion",
        "legeringspulver", "pulvermetallurgi", "uppskalning",
        "rörugn", "kemisk homogenitet",

        "godsjärnväg", "godstransport", "godstransporter",
        "banavgifter", "underhållsskuld", "triangelspår",
        "järnvägsnätet", "järnvägslogistik", "trafikverket",

        "pulverbäddsfusion", "synkrotron", "synkrotrontekniker",
        "synkrotronljus", "smältpool", "legeringsdesign", "verktygsstål",
        "systemteknik", "järnvägsinfrastruktur", "tillgångsförvaltning",
        "spåranläggning", "bangårdar", "modellbaserad systemteknik",
        "artikulär robot", "artikulära robotar", "industrirobotik",
        "robotsystem", "sluteffektor", "sluteffektorn", "sluteffektorns",
        "robotkalibrering", "ledstyvhet", "ledstyvhetsmodell",
        "kvasistatisk", "kvasistatiska", "högprecision",

        "drönare", "drönarindustri", "drönartransporter", "drönartjänster",
        "luftburen mobilitet", "obemannade luftfartyg", "godstransport",
        "godstransporter", "simuleringsplattform", "flygrutter",

        "rostfritt stål", "rostfria stål", "duplexa rostfria stål",
        "fasseparation", "fasomvandling", "neutronspridning",
        "neutrondiffraktion", "intermetalliska faser",

        "aeroelasticitet", "flygmotorer", "kompressorblad", "skovelerosion",
        "transsonisk", "strömningsberäkning",
        "kapitalförsörjning", "tillgång till finansiering", "öka tillgången till finansiering",
        "företagsfinansiering", "såddkapital", "tillväxtkapital",
        "automatiserad montering", "monteringsprocess", "tillverkningsprocess",
        "tillverkningssystem", "produktionsutveckling", "informationsmodellering",
        "väginfrastruktur", "asfaltbeläggning", "vägbyggnad",
        "kvantsensorer", "tröghetssensor", "sensorfusion",
        "5g-nät", "lokala 5g-nät", "privata 5g-nät",
        "artificiell intelligens", "maskininlärning", "djupinlärning",
        "sakernas internet", "telekommunikation", "molninfrastruktur",
        "kraftelektronik", "halvledare", "godståg", "järnvägsinfrastruktur",
        "banavgifter", "cellfri massiv mimo", "metaytor", "metayta",
        "additiv tillverkning", "asfaltbindemedel",
        "hållbar industri", "innovationer och infrastruktur", "motståndskraftig infrastruktur",
        "inkluderande industrialisering", "småföretagens tillgång till finansiering",
        "uppgradera industriell infrastruktur", "ren teknik och miljöanpassade processer",
        "vetenskaplig forskning och teknisk kapacitet", "informations- och kommunikationsteknik",
        "tillgång till internet", "cyberfysiska system",
        "tågtrafik", "persontåg", "snabbtåg",
        "kvantsensor", "tröghetsnavigering", "autonoma undervattensfarkoster",
        "godsvolym", "godsvolymer",
        "resandevolym", "resandevolymer",
        "passagerarvolym", "passagerarvolymer",
        # Swedish 5G / Telecom variants (with and without hyphens, inflections)
        "5g nät", "5g-nät", "5g nätet", "5g-nätet", "5g näten", "5g-näten",
        "lokala 5g nät", "lokala 5g-nät", "privata 5g nät", "privata 5g-nät",
        "privat 5g nät", "privat 5g-nät", "lokalt 5g nät", "lokalt 5g-nät",
        
        # Industrial Automation & Factory Robotics (Target 9.2 & Target 9.5)
        "industrirobot", "industrirobotar",
        "produktionslina", "produktionslinor", "processtyrning", "industriell användning",
        "industriellt bruk", "systemintegratör", "systemintegratören",

        "koldioxidinfångning", "avskiljningsanläggning", "avskiljningsanläggningar",
        "infångningsteknik", "anläggningsdesign",

    ],
    10: [ # SDG 10 (Reduced Inequalities)
        # Mined high-yield inclusion & anti-discrimination additions
        "inclusion", "exclusion", "discrimination", "discriminative", "discriminate",
        "migration", "inkludering", "exkludering", "diskriminering",

        # Inclusion & Equity (scoped equity compounds instead of bare 'equity')
        "health equity", "social equity",
        "assistive technology", "prosthetic users", "physical rehabilitation",
        "mobility inequality", "gender disparities in leadership",
        # Global Mobility & Migration (Target 10.7 & Target 10.b)
        "international student mobility", "student mobility",
        "brain drain", "frustrated return", "transnational mobility",
        "knowledge transfer to developing countries",
        # Energy Equity & Vulnerability (Target 10.2 & 10.3)
        "energy justice", "just transition", "vulnerable consumers",

        # Organizational Diversity & Equity Practices (Target 10.2 & 10.3)
        "diversity work", "reproduce inequality", "power structures",
        "underlying hierarchies",

        # Disability Inclusion, Physical Impairments & Non-Normative Modeling (Target 10.2)
        "individuals with impairments", "individuals with disabilities",
        "people with disabilities", "sensorimotor impairment",
        "neurological impairments", "without disability",
        "assumptions of normalcy", "spinal cord injury",

        # SDG 10 (Target 10.2 & 10.3: reducing socio-economic and spatial inequalities in access to services)
        "transport equity", "distributional fairness",

        # Environmental Justice & Equitable Urban Exposure (Target 10.2 & 10.3)
        "fairer cities", "population-centric", "heterogeneous exposure",

        "work visas", "student visas", "visa requirements", "visa policy",

        # Target 10.2: Inclusion of Persons with Disabilities
        "visual impairments",

        # Target 10.2 / 10.3: Workplace Inclusion, Diversity & Anti-Discrimination
        "diversity management", "inclusive recruitment", "diversity and inclusion",
        "minority", "tokenism", "microaggressions",

        # Inclusion of children/youth
        "children's rights", "child rights",

        # Indigenous rights & social exclusion/inclusion
        "indigenous", "exclusion and inclusion", "dispossessed",

        # Segregation, social isolation & equality
        "segregation", "social isolation", "gated communities",

        "transgender", "non-binary", "sexual and gender minorities",
        
        # Swedish Terms
        "transpersoner", "mikroaggressioner",

        "segregation", "social isolering", "jämlikhet", "grindsamhällen",
        
        "urfolk", "urfolkshistoriska", "exkludering",
        
        "barns rättigheter", "barnrättsperspektiv",

        # Target 10.2: Inclusion of Persons with Disabilities
        "synnedsättning",

        "rättvisare", "rättvisare städer", "befolkningscentrerad",
        
        "fördelningsrättvisa", "transporträttvisa",
        "funktionsnedsättning", "funktionsnedsättningar",
        "individer med funktionsnedsättningar", "sensorimotorisk funktionsnedsättning",
        "neurologiska funktionsnedsättningar", "ryggmärgsskada",

        "mångfaldsarbete", "reproducera ojämställdhet", "maktstrukturer",
        "underliggande hierarkier",
        "energirättvisa", "rättvis omställning",
        "studentmobilitet", "internationell studentmobilitet",
        "kompetensflykt", "transnationell rörlighet",
        "hjälpmedelsteknik", "fysisk rehabilitering",
        "minskad ojämlikhet", "inkomsttillväxt för de fattigaste", "social och ekonomisk inkludering",
        "lika möjligheter", "diskriminerande lagstiftning", "finansmarknadsreglering",
        "migration och rörlighet", "säker migration",
        "tillgänglighet för personer med funktionsnedsättning",
        "funktionsvariation"
    ],
    11: [ # SDG 11 (Sustainable Cities and Communities)
        # Mined architecture, buildings & urban space additions
        "architecture", "architectural", "building", "buildings", "city",
        "concrete", 
        "arkitektur", "arkitektonisk", "byggnad", "stad", "betong", "broar",

        # Urban Infrastructure, Mobility, Acoustics & Housing
        "urban mobility", "public transport", "on-demand public transport",
        "cycling", "green space", "urban green", "shared housing",
        "traffic noise", "environmental acoustics", "climate-neutral cities",
        "wheelchair accessibility", "smart cities", "ground-borne vibration",
        "sustainable housing", "passenger rail",
        "bicycle", "bicycling", "cyclist", "cyclists", "route choice",
        # English Terms (Urban Public Transit & Micromobility)
        "tram", "trams", "tramway", "tramways", "light rail", "light rail transit",
        "subway", "subways", "metro system", "metro systems", "underground rail",
        "bike sharing", "bike-sharing", "bikeshare", "bicycle sharing", "shared micromobility",
        "commuter train", "commuter trains", "commuter rail", "suburban rail",
        # --- NEW ADDITIONS FOR DISASTER RESILIENCE & EMERGENCY COMMUNICATIONS (Target 11.5 & 11.b) ---
        "connectivity during disasters", "emergency communications", "disaster connectivity",
        "disaster resilience", "resilient infrastructure", "critical societal infrastructure",
        "network resiliency", "resilient network design", "disaster management",
        
        # --- NEW ADDITIONS FOR DENSE INDOOR BUILT ENVIRONMENTS (Target 11.1 & 11.c) ---
        "indoor dense spaces", "indoor dense space", "indoor deployment scenarios",
        "built environment", "dense indoor spaces", "dense urban spaces",

        # Built Environment & Construction Practices (Target 11.c)
        "construction sector", "construction sites", "building safety",

        "circular construction", "deconstruction", "building deconstruction",
        "reusable building components", "reclaimed concrete", "donor building",

        # Urban Safety, Crime Prevention & Housing Management (Target 11.1 & 11.7)
        "place management", "housing management", "perceived safety",
        "situational crime prevention", "residential areas", "crime prevention through environmental design",
        "multi-family housing", "cooperative housing",

        # Intelligent & Connected Mobility Systems (Target 11.2)
        "connected and autonomous vehicles", "autonomous vehicles",
        "autonomous mobility", "intelligent transport systems",
        "cooperative intelligent transport systems",

        # Rail Transit Systems & Infrastructure (Target 11.2)
        "rail infrastructure", "railway infrastructure", "rail main lines",
        "freight transport", "freight rail", "rail freight",
        "combined transport", "modal shift", "rail network",
        "punctuality", "train traffic",

        # Micromobility & Active Road Users (Target 11.2)
        "electric scooters", "electric scooter", "travel patterns",
        "travel diaries", "road users",

        # Urban Building Electrification & Dense Housing (Target 11.1 & 11.c)
        "dense urban areas", "dense urban", "multi-family buildings",
        "multi-family building", "electrification of heating",
        "heating electrification", "building owners",

        # Sustainable Freight Logistics & Fleet Transitions (Target 11.2)
        "road freight transport", "freight transport", "freight system",
        "electric trucks", "sustainable transport", "port hinterland",

        # Clean Grid & Settlement Energy Security (Target 11.a)
        "electricity grid", "decarbonizing the electricity grid",

        # Parking Policies, Car Sharing & Shared Micromobility (Target 11.2 & 11.3)
        "flexible parking standards", "parking standards", "car sharing",
        "carpool", "carpooling", "shared mobility", "bike pool",
        "sustainable urban development", "mobility services",

        # Target 11.2 & 11.a: Regional transport links & urban-rural freight logistics
        "regional transport", "regional logistics", "intermodal freight",
        "freight transport logistics", "transport logistics", "city logistics",

        # Target 11.2 & 11.3: Spatial planning & transit routing
        "spatial navigation", "spatial planning", "transport network planning",
        "route planning", "network-level path planning",

        # Autonomous Navigation, Path Planning & Route Safety (Target 11.2)
        "path planning", "roll-out path planning", "autonomous navigation",
        "navigation technologies", "obstacle-filled",

        # Commercial Building Efficiency, Real Estate Energy Sharing & EPCs (Target 11.c)
        "commercial buildings", "building owners", "neighboring buildings",
        "district heating", "space heating demand", "surplus heat",

        # Urban District Energy Grids & Spatial Infrastructure Planning (Target 11.c & 11.a)
        "district heating systems", "district heating system",
        "urban excess heat", "network optimisation", "network optimization",
        "spatial feasibility", "resilient and low-carbon",

        # Municipal Solid Waste & Urban Bio-waste Management (Target 11.6)
        "municipal solid waste", "kommunalt avfall", "biowaste", "food waste prevention",
        "decentralized anaerobic digestion",


        # Urban Climate Action & Municipal Sustainability Planning (Target 11.b)
        "urban sustainability", "climate action plan", "urban climate action",
        "urban climate actions", "metropolitan area", "surrounding regions",

        # Building Energy Regulations & Municipal Utilities (Target 11.c)
        "energy performance of buildings", "building energy performance",
        "municipal utilities", "central heating plants",

        # Building Water-Energy Nexus & Integrated Facilities (Target 11.c)
        "building water-energy nexus", "water systems in the built environment",
        "greywater reuse", "rainwater harvesting", "property owners",
        "residential buildings",

        # Smart City Traffic Telematics & Noise Routing (Target 11.2 & 11.6)
        "vehicle routing", "noise mitigation strategies", "city-wide noise assessments",
        "noise sensors", "roadside noise sensors", "intelligent traffic management",

        # Public Rail Transit Attractiveness & Modal Shift (Target 11.2)
        "intercity trains", "intercity train", "rail vehicle passengers",
        "passenger comfort", "comfortable train journeys", "modal shift to rail",
        "modes of transportation",

        # Electric Vehicle Battery Lightweighting & Range Extension (Target 11.2)
        "electric vehicles", "electric vehicle", "heavy battery packs",
        "shift toward electric vehicles",

        # Architectural Practice, Computational Design & Building Performance (Target 11.3 & 11.c)
        "practice of architecture", "architectural design", "building design",
        "building architecture", "urban architecture", "computational design",
        "informed design", "performance-driven design", "microclimate",
        "daylight", "structural efficiency",

        # Autonomous Urban Transit, Fleet Routing & Co-Modal Logistics (Target 11.2)
        "sustainable urban transportation", "urban transportation",
        "urban road networks", "autonomous vehicles", "driverless",
        "freight distribution", "passenger transportation",

        # Public Transit Service Frequency, Interchanges & Modal Shift (Target 11.2)
        "urban transport", "bus service", "frequency of service",
        "guided transport", "passenger demand",

        "noise reduction systems",

        # SDG 11 (Target 11.2: providing equitable access to safe, affordable, and sustainable transport systems for all),
        "transport equity", "distributional fairness",

        # Waterborne Public Transit, Ferries & Maritime Commuting (Target 11.2)
        "public transport on water", "ferry traffic", "ferries",
        "passenger transport", "electric hybrid ferry",

        # Civil Infrastructure, Tunneling & Construction Projects (Target 11.2 & 11.c)
        "transport infrastructure", "construction projects", "construction project",
        "tunnel projects", "tunnel project",

        # Target 11.c: Sustainable Buildings & Renovation
        "renovation of buildings", "renovation projects", "building stock",

        # Target 11.2: passenger rail and public transport services
        "passenger rail",

        # Target 11.2: Accessible Transport Systems
        "night train",

        "electric railways",

        # Municipal Street Networks & Urban Infrastructure Management (Target 11.2 & 11.3)
        "street network", "municipalities",

        "mobility hub", "mobility hubs", "intermodality", "intermodal", "winter cities", "winter city",
        "waiting time",

        # Safe pedestrian environments & urban light pollution
        "light pollution", "outdoor lighting", "street lighting", "pedestrian safety",


        "physical planning", "detailed development plan", "detailed development plans",
        "places for play", "playgrounds",
        
        "night trains", "sleeper train", "sleeper trains",

        # Smart buildings & real estate sector
        "smart buildings", "smart building", "real estate", "commercial real estate",

        "donor buildings",

        # Target 11.4: Cultural & built heritage conservation
        "cultural heritage", "built heritage", "architectural conservation",
        "historic preservation", "history of conservation", "historic buildings",
        "architectural heritage",

        # Built-environment / timber-construction terms
        "timber construction", "architectural structure", "building element", "building elements",

        # Swedish shared-mobility & car-dependency terms
        "car dependency", "passenger transport",

        # Swedish public-space safety, housing shortage & rapid urban growth
        "public spaces", "housing shortage", "rapid population growth", "municipal services",

        "urban planners",

        # Informal settlements & urban upgrading
        "informality", "informal settlements", "slum upgrading", "multisectoral upgrading",
        "urban upgrading",

        "regional planning", 

        "car-sharing", "ridesharing", "modal shift",

        "property management", "facility management",

        "carbon-neutral cities", "carbon neutral cities",

        "railway bridge", "railway bridges",
        "highway bridge", "pedestrian bridge", "footbridge", "viaduct",
        "concrete",

        # Swedish Terms
        "betong", "broar",
        "gångbro", "järnvägsbro",
        "klimatneutrala städer",

        "bostadsarkitektur",

        "stadsbyggnadspraktik",
        "stadsformsmodell", "stadsformsmodeller",
        "planeringspraktik", "planeringspraktiken",
        "stadsbyggnad", "stadsanalys", "rumslig analys",

        "samhällsplanering", "regional planering",

        "rumslig planering", "inkluderande planeringsprocesser",
        # Swedish Architectural Conservation & Cultural Heritage
        "konserveringsarbeten", "konservering", "byggnadsvård", "kulturmiljövård", "musealt",
        "fysisk planering", "fysiska planeringsprocessen",
        
        "bildelning", "samåkning", 

        "regionala planeringen", "stadsbyggande", "stadsrummet", "trafikplanering",

        "informella bosättningar", "stadsförnyelse",
        
        "stadsplanerare", "urbana områden",
        
        "arkitekturhistorisk", "arkitekturhistoriska", "konsekvensanalys", "kulturmiljöanalys",

        "offentliga rum", "offentliga rummet", "brist på bostäder", "bostadsförsörjning",
        "befolkningstillväxt", "kommunalservice", "otrygghet",

        "privatbilism", "delade mobilitetstjänster", "hållbara transporter",

        "byggnadselement", "träkonstruktion",
        
        "kulturfastighet", "kulturfastighetsutredningen",

        "kulturarv", "kulturhistorisk", "kulturhistoriska", "kulturmiljö",
        "restaureringshistoria", "restaureringsideologi", "arkitekturhistoria",
        
        "smarta byggnader", "fastighetssektorn", "fastighetsbolag",
        
        # Swedish urban & spatial planning
        "ljusföroreningar", "utomhusbelysning", "gatubelysning", "fotgängarsäkerhet",

        "urbana värmeöeffekter", "urbana värmemönster", "värmebelastning",
        "urban morfologi", "trädskikt",

        "nattåg", "nattågen", "nattåget", "sovvagn", "sovvagnar", "sovvagnarna",
        "liggvagn", "liggvagnar", "personvagnar",

        "fysisk planering", "fysiska planeringen", "kommunal planering", "detaljplan", "detaljplaner",
        "detaljplanerna", "planläggning", "planbeskrivningar", "plan- och bygglagen",
        "platser för lek", "lekplatser",

        "mobilitetshubb", "mobilitetshubbar", "intermodalitet", "intermodal",
        "vinterstäder", "vinterstad",


        # Municipal Street Networks & Urban Infrastructure Management (Target 11.2 & 11.3)
        "gatunät", "kommuner",
        # Target 11.2: sustainable transport systems
        "vattenvägen",

        # Target 11.2: passenger rail and public transport services
        "persontrafik på järnväg", "nattågstrafik",

        "renovering av byggnader", "renoveringsprojekt", "nybyggnad",
        "byggnader", "beståndsnivå",
        
        "transportinfrastruktur", "byggprojekt", "tunnelprojekt",
        "bergtunnelprojekt", "anläggningsprojekt",

        "kollektivtrafik på vatten", "färjetrafik", "färjor",
        
        "fördelningsrättvisa", "transporträttvisa",

        "ljuddämpningssystem",
        
        "stadstrafik", "busstrafik", "tur täthet", "turtäthet",
        
        "hållbara stadstransporter", "stadstransporter", "urbana vägnät",
        "självkörande fordon", "persontransporter", "samlastning",

        "arkitekturpraktik", "arkitektonisk design", "byggnadsdesign",
        "stadsarkitektur", "beräkningsbaserad design", "mikroklimat",
        "dagsljus", "strukturell effektivitet",

        "elfordon", "batteripaket", "övergången till elfordon",
        
        "intercitytåg", "tågresenärer", "passagerarkomfort", "bekväma tågresor",
        "överflyttning till järnväg",

        "fordonsruttplanering", "intelligent trafikledning", "ljudnivåmätare",
        "bullersensorer", "trafikövervakning",

        "vatten- och energinexus i byggnader", "gråvattenåtervinning",
        "regnvatteninsamling", "bostadshus", "fastighetsägare",

        "energiprestanda", "energikraven på byggnader", "energikrav",
        "värmeåtervinningsanläggningar", "medlemskommuner", "flerfamiljshus",

        "urban hållbarhet", "klimathandlingsplan", "urbana klimatåtgärder",
        "stadsregion", "storstadsområde",

        "kommunalt fast avfall", "bioavfall", "mat- och trädgårdsavfall",
        "avfallshanteringssystem", "decentraliserad rötning",

        "fjärrvärmesystem", "fjärrvärmenät", "urban överskottsvärme",
        "rumslig genomförbarhet", "kostnadsoptimering av nät",

        "kommersiella byggnader", "närliggande byggnader",
        "fjärrvärme", "värmebehov", "överskottsvärme", "energideklarationer",

        "vägplanering", "autonom navigation", "autonoma operationer",
        "navigering i svår terräng",

        "rumslig planering", "transportnätsplanering", "ruttplanering",
        
        "regional transport", "regionala transporter", "godstransportlogistik",
        "transportlogistik", "stadslogistik",
        
        "flexibla parkeringstal", "parkeringstal", "bilpool", "bilpooler",
        "cykelpool", "cykelpooler", "delad mobilitet", "mobilitetstjänster",
        "hållbar stadstrafik", "hållbar stadsutveckling",
        "bostadsrättsförening", "bostadsrättsföreningar",

        "elsystemet", "avkarbonisera elsystemet",
        "godstransporter på väg", "godstransporter", "godstransportsystem",
        "e-lastbilar", "hållbar transportsektor", "hållbart godstransportsystem",

        "täta urbana områden", "flerbostadshus", "elektrifiering av uppvärmning",
        "energibrunnar",
        "godstransport", "godståg", "godsjärnväg",
        "tågtrafik", "järnvägsnätet", "kombitransporter", "omlastning",
        "punktlighet", "spårbunden godstrafik",
        "elsparkcykel", "elsparkcyklar", "resmönster",
        "resedagböcker", "trafikanter",
        "järnvägsinfrastruktur", "spårbunden trafik",
        "uppkopplade och autonoma fordon", "autonoma fordon",
        "autonom mobilitet", "intelligenta transportsystem",
        "hållbara transportsystem",
        "platsförvaltning", "platsförvaltare", "bostadsförvaltning", "bostadsförvaltare",
        "fastighetsförvaltare", "fastighetsförvaltning",
        "bostadsområde", "bostadsområden", "upplevd trygghet", "trygghet",
        "brottsförebyggande", "brottsprevention", "bostadsrätter", "allmännyttan",
        "allmännyttiga", "störningshantering",
        "cirkulärt byggande", "återbruk i byggsektorn", "demontering",
        "byggsektorn", "byggarbetsplatser", "byggarbetsplats",
        "pendeltåg", "pendeltågen", "pendeltågstrafik", "pendeltågsstation",
        "spårvagn", "spårvagnar", "spårväg", "spårvägar", "lättbana",
        "tunnelbana", "tunnelbanan", "tunnelbanetrafik", "tunnelbanestation",
        "cykeldelning", "delade cyklar", "lånecykel", "lånecyklar", "lånecykelsystem",
        "mikromobilitet",
        "tillgänglighet i stadsmiljö", "rullstolstillgänglighet",
        "cykling", "cyklist", "cyklister", "cykelinfrastruktur", "cykelväg",
        "urban mobilitet", "kollektivtrafik", "delningsbostäder", "delat boende",
        "grönområden", "stadsplanering", "trafikbuller", "miljöakustik",
        "klimatneutrala städer", "smarta städer", "markvibrationer",
        "hållbara städer och samhällen", "trygga bostäder",
        "inkluderande stadsplanering", "kultur- och naturarv", "katastrofriskreducering",
        "miljöpåverkan från städer", "luftkvalitet i städer", "kommunal avfallshantering",
        "gröna områden och allmänna platser", "stads- och regionplanering",
        "bebyggelse", "bosättning", "globalt mål 11 - hållbara städer och samhällen",
        "samhällsbyggnad", "samhällsbyggnadsprocessen",
        "fastighetsteknik", "fastighetsvetenskap",
        "fastighetsrätt", "delningsboende", "kollektivt boende",
        "persontåg", "tågtrafikutbud", "resandeprognoser",
        "bostäder",
        # New Swedish disaster & built-environment terms
        "kritisk samhällsinfrastruktur", "samhällsinfrastruktur",
        "täta inomhusmiljöer", "tät inomhusmiljö", "byggd miljö",
        "uppkoppling under katastrofer", "nätverksrobusthet", "resilienta nät",
        "katastrofberedskap", "kriskommunikation"

    ],
    12: [ # SDG 12 (Responsible Consumption and Production)
        # Mined life-cycle & water-reuse additions
        "life cycle", "life cycle assessment", "life cycle cost", "life cycle management",
        "reclaimed water", "water reuse", "livscykelanalys", "livscykelanalyser",
        "livscykelkostnad", "återanvänt vatten",

        # Circular Economy & Materials
        "circular economy", "circular supply chain", "circular manufacturing",
        "biowaste valorization", "hard carbon", "sodium-ion battery",
        "catalytic graphitization", "bio-based carbon", "remanufacturing",
        "steelmaking", "ironmaking", "sustainable lifestyles", "end-of-life",
        "slag", "refractory", "refractories",
        # Renewable Feedstocks & Bio-based Production (Target 12.2 & 12.5)
        "renewable feedstock", "renewable feedstocks", "biomass pyrolysis",
        "bio-oil", "biochar", "syngas", "syngas production", "pyrolysis volatiles",
        # Lean Production & Industrial Waste Elimination (Target 12.5 & 12.6)
        "lean management", "corporate lean", "operational excellence",
        "lean production", "production waste", "waste elimination",
        "implementation waste", "operations management system",

        "material passports", "reclaimed elements", "component reuse", "digital twins for circularity",
        "lifecycle", "life-cycle", "lifecycle-resilient", "lifecycle goals",
        "resource investments", "resource investment",

        # Material Longevity, Degradation Mitigation & Service Life (Target 12.2)
        "service life", "delay embrittlement", "embrittlement",
        "corrosive environments",
        "material decomposition", "thermal decomposition", "chemical decomposition",

        # Production Efficiency & Material Handling (Target 12.2 & 12.5)
        "material handling", "resource requirements", "resource requirement",
        "positioning error", "error reductions",

        # Circular Metallurgy & Recyclable Materials (Target 12.5)
        "recycling-friendly materials", "recycling-friendly",
        "recyclable materials", "material recycling",

        # Clean Metallurgy, Hydrogen Reduction & Smelting (Target 12.2 & 12.4)
        "hydrogen-based reduction", "direct reduced iron", "hematite pellets",
        "shaft furnace", "refining process", "crude steel",

        # By-Product Valorization, Spent Catalyst Recovery & Circular Materials (Target 12.4 & 12.5)
        "industrial by-products", "industrial by-product", "spent catalyst",
        "spent catalysts", "recover metals", "metal recovery",
        "circular materials economy", "materials economy",

        # Clean Steelmaking, Electric Arc Furnace & Slag Valorization (Target 12.4 & 12.5)
        "electric arc furnace", "direct reduced iron", "iron ore pellets",
        "iron ore pellet", "tumbling strength", "compression strength",
        "slag foaming", "bulk slag",

        # Storage Media Alternatives & Molten Salts (Target 12.2)
        "storage media", "molten-salt",
        "molten salt", "heat transfer fluids",

        # Regulatory Frameworks & Sustainability Reporting (Target 12.6)
        "sustainability regulations", "sustainable finance framework",

        # Sustainable Resource Management & Forestry Equipment (Target 12.2)
        "sustainable forestry", "site preparation", "environmental impacts",

        # Biowaste Valorization, Biorefineries & Methane Pledge (Target 12.3, 12.4, 12.5)
        "biowaste valorization", "biowaste", "biorefineries", "biorefinery",
        "anaerobic digestion", "global methane pledge", "feedstock in biorefineries",
        "biowaste prevention",

        # Bio-waste Pyrolysis & By-product Fuels (Target 12.2 & 12.5)
        "fast pyrolysis", "tall oil pitch", "pyrolysis of food waste",

        # Supply Chain Traceability, Due Diligence & Disclosures (Target 12.6)
        "supply chain visibility", "extended supply chain", "extended supply chains",
        "traceability in supply chains", "supply chain due diligence",

        # Marginal Aggregates, Demolition Brick Recycling & Virgin Ballast Reduction (Target 12.2 & 12.5)
        "marginal aggregates", "marginal-quality aggregates", "crushed brick",
        "reduce the demand for high-quality aggregates", "recycled aggregates",

        # Green Chemistry, Biopolymers & Chemical Substitution (Target 12.4 & 12.5)
        "green solvents", "biopolymer", "biodegradable", "epoxy resin",
        "food packaging",

        # Radioactive Waste Minimization & Radiological Clearance (Target 12.4)
        "final repository", "radiological control",

        # Deconstruction, salvage & reuse
        "reusability", "refurbishment", "salvaged elements",
        "designed for disassembly", "design for disassembly", "deconstruction",
        "reused elements", "compressive strength",

        "service-life",

        "material loss", "minimise material loss", "minimize material loss", "timber construction", "mass customisation", "mass customization",

        # Sharing economy & sustainable business models
        "sustainable business model", "sustainable business models", "sharing economy",
        "transport-efficient",
        
        # Structural material minimization
        "material efficiency", "mass minimisation", "mass minimization",

        # Post-harvest food loss & food preservation
        "post-harvest spoilage", "food loss", "food spoilage",

        "material and energy flow analysis", 

        "biomass valorization", "bio-based materials",

        "cellulose-based materials", "cellulose fibers", "renewable sources", "fossil-based products",

        "cellulose nanocrystals", "nanocellulose", "lignocellulosic biomass", "biobased polymer", "bio-based polymer", "surfactant-free",

        "polyethylene terephthalate", "food contact materials", "non-intentionally added substances",

        "chemical consumption", "process closure",
        
        "electrosynthesis", "organic electrosynthesis",

        "valorization", "ecotoxicity", "biobased plastics",

        "precast concrete reuse", "concrete reuse",

        "material optimisation", "material optimization", "reused precast concrete", "precast concrete reuse",


        # Swedish Terms
        "överkonsumtion", "överkonsumtionen",

        "materialeffektivitet", "materialoptimering", "återanvända prefabricerade betongelement",
        "återanvänd betong",
        
        "biopolymerer", "lignocellulose", "lignocellulosa",
        
        "återanvändande", "återtillverkning",

        "ekotoxicitet", "biobaserade plaster",
        
        "matförluster", "sidoströmmar", "valorisation", "valorisering",
        
        "elektrosyntes", "organisk elektrosyntes",

        "kemikalieförbrukning", "lutåtervinning",
        
        "återvunnen plast", "polyetentereftalat",
        
        "cellulosa-nanokristaller", "nanocellulosa", "lignocellulosisk biomassa", "biobaserade polymerkompositer", "tensidfria",

        "cellulosabaserade material", "cellulosafibrer", "förnybara råvaror", "fossilbaserade produkter",
        
        "biobaserade material", "jordbruksgrödor",
        
        "hållbar konsumtion", "hållbar produktion", "konsumtionsmönster", "hållbara konsumtionsmönster",
        "värderingsskiften",

        "cirkulär ekonomi", "material- och energiflödesanalys", "avfallshantering",
        
        "matsvinn", "livsmedelsresurs",
        
        "minimera massan",
        
        "hållbara affärsmodeller", "delningsekonomi", "transporteffektivt",

        "materialspill", "träbyggande", "massanpassning",
        
        "återanvändbarhet", "återbruk", "demontering", "demonterbarhet",

        "slutförvaring", "friklassning",

        "gröna lösningsmedel", "biologisk nedbrytbarhet",
        "epoxihartser", "livsmedelsförpackningar",

        "aggregat av lägre kvalitet", "material av lägre kvalitet",
        "krossat tegel", "nybrutna ballastmaterial", "minska behovet av nybrutna ballastmaterial",
        "återvunnen ballast",

        "synlighet i försörjningskedjor", "utökade försörjningskedjor",
        "spårbarhet i leverantörskedjan",

        "snabbpyrolys", "tallbeck", "pyrolys av matavfall",
        "bioavfallsvärdering", "värdeförädling av bioavfall",
        "bioraffinaderier", "bioraffinaderi", "rötning",
        "globala metanlöftet", "förebygga bioavfall",

        "hållbart skogsbruk", "markberedning", "minska miljöpåverkan",
        "ekologisk påverkan",

        "hållbarhetsregelverk", "hållbarhetsregelverken",
        "hållbarhetsmål",

        "smältsalt", "smältsalter",
        "smältsaltsbaserade", "värmebärarmedier",

        "ljusbågsugn", "direktreducerat järn", "järnmalmspellets",
        "tumlingsstyrka", "tryckhållfasthet", "slaggskumning",
        "masugnsprocessen",

        "industriella biprodukter", "industriell biprodukt", "restprodukter",
        "restprodukt", "förbrukade katalysatorer", "återvinna metaller",
        "metallåtervinning", "cirkulär materialekonomi",

        "vätgasbaserad reduktion", "hematitpellets",
        "schaktugn", "raffineringsprocess", "råstål",

        "lättare att återvinna", "återvinningsbara material",
        "materialåtervinning",
        "materialhantering", "resurskrav", "positioneringsfel", "felminskningar",
        "livslängd", "fördröja försprödning", "försprödning",
        "korrosiva miljöer",
        "livscykel", "livscykelresistent", "livscykelresistenta", "livscykelmål",
        "resursinvestering", "resursinvesteringar",
        "materialpass", "komponentåterbruk",
        "lean management", "operationell excellens", "produktionssystem",
        "slöseri", "resursoptimering",
        "förnybar råvara", "förnybara råvaror", "biomassa", "syntesgas", "pyrolysolja",
        "slagg", "infodring", "eldfast material",
        "ståltillverkning", "hållbara livsstilar",
        "cirkulära leveranskedjor", "cirkulär tillverkning",
        "biokol", "natriumjonbatterier", "återvinning", "återanvändning",
        "biografit", "lignin",
        "hållbar konsumtion och produktion", "hållbar förvaltning av naturresurser", "minska matsvinnet",
        "kemikaliehantering", "avfallsminskning",
        "hållbarhetstänkande i företag",
        "hållbarhetsredovisning", "hållbar offentlig upphandling",
        "biomassa"
    ],
    13: [ #SDG 13 (Climate Action)
        # Mined climate additions (with 'indoor climate' / 'inomhusklimat' guarded in CUSTOM_TERM_REGEX)
        "climate", "climates", "klimat",

        # Climate Mitigation & Clean Processing
        "carbon dioxide removal", "carbon removal", "sustainable aviation fuel",
        "climate criteria", "fossil-free steelmaking", "h-dri", "climate policy",
        "carbon footprint", "low-carbon",
        "ghg emissions",
        "fossil fuel substitution", "fossil replacement", "reduce fossil",
        "fossil-free materials", "fossil bitumen", "decarbonised materials",
        "climate crisis", "climate action", "climate neutrality",
        "climate-neutral", "climate-neutrality", "climate awareness",
        "climate communication",
        "low-carbon pathway", "low-carbon production", "low-carbon manufacturing",
        "low carbon footprint", "environmental footprint",
        "engine efficiency", "aeroengines efficiency", "propulsion efficiency",
        "fuel burn reduction", "power-to-weight ratio",

        # Carbon Removal Certification & Accounting (Target 13.2)
        "carbon removal certification", "carbon removal certification framework",
        "carbon removal", "carbon dioxide removal", "direct air capture",
        "ghg emissions", "lca emissions", "double accounting",

        # Climate Finance & Policy Frameworks (Target 13.a)
        "climate finance", "financing the climate transition", "climate transition",
        "climate policy council", "sustainable activities",

        # Decarbonized Iron & Steel Production (Target 13.2)
        "fossil-free steelmaking", "hydrogen reduction", "hydrogen-based reduction",
        "anthropogenic carbon dioxide emissions",

        # Decarbonization & Clean Heating Transitions (Target 13.2)
        "electrification of heating", "heating electrification",
        "meeting climate targets", "climate targets",

        # Industrial Decarbonization via Hydrogen Reduction (Target 13.2)
        "hydrogen direct reduced iron", "blast furnace process",
        "blast furnace", "hydrogen-based reduction",

        # Grid Decarbonization & Low-Carbon Energy Systems (Target 13.2)
        "decarbonizing the electricity grid", "decarbonizing",
        "low-carbon electricity systems", "low-carbon electricity",
        "dispatchable solar",

        # Climate Finance & Investment (Target 13.a)
        "financing the climate transition", "investments for climate transition",

        # Reforestation & Automated Afforestation (Target 13.2)
        "plant regeneration", "afforestation", "reforestation",

        # F-Gas Phaseout, Low-GWP Refrigerants & Cooling Decarbonization (Target 13.2)
        "fluorinated carbon refrigerants", "fluorinated refrigerants",
        "global warming potential", "low-gwp", "f-gas", "refrigerant",
        "direct carbon emissions", "decarbonization of the heating",
        "climate targets",

        # Thermal Decarbonization & Clean Heat Supply (Target 13.2)
        "decarbonising heat supply", "decarbonizing heat supply",
        "low-carbon district heating",

        # Building Energy Standards & External Carbon Sourcing (Target 13.2)
        "building energy performance", "energy requirements on buildings",
        "external carbon source",

        # Architectural Climate Impact & Environmental Analysis (Target 13.2)
        "climate impact", "environmental analysis",

        # SDG 13 (Target 13.2: Fossil-free transition)
        "fossil-free", "transition from fossil fuels",

        # Target 13.2: Swedish Climate-Criteria Procurement & Carbon Equivalents
        "carbon dioxide equivalents", "aviation fuel",

        "embodied greenhouse gas emissions", "embodied emissions",
        
        "planetary boundaries", "planetary limits",

        "emissions trading", "carbon tax", "climate declaration",

        "climate goals", "climate finance", "sustainability regulation",

        "zero-emission technology",

        "wildfire", "wildfires",

        "traffic emissions",

        "green transition",

        "carbon-neutral", "carbon neutral",

        # Swedish Terms
        "klimatneutral",

        "grön omställning",

        "trafikutsläpp", "vägtrafikutsläpp",

        "skogsbränder",

        "co2-avskiljning", "koldioxidinfångning",
        
        "nollemissionsteknik",

        "klimatfinansiering", "hållbarhetsreglering",

        # Swedish climate policy & emissions trading
        "globala uppvärmningen", "handel med utsläppsrätter", "koldioxidskatt",
        
        "urban heat island", "urbana värmeöeffekter",

        "planetens gränser",

        "inbyggd klimatpåverkan", "klimatberäkningar", "klimatkrav",

        "klimatkriterier", "klimatkriterium", "klimatpåverkan",
        "klimatnytta", "utsläpp av växthusgaser", "koldioxidekvivalenter",
        "koldioxidvärdering", "kondensstrimmor",

        "fossilfri",

        "miljöanalys",
        
        "energiprestanda", "energikraven på byggnader", "extern kolkälla",
        "kolkälla",

        "utfasningen av fossila bränslen i värmeförsörjningen",
        "koldioxidsnåla fjärrvärmesystem",

        "fluorerade köldmedier", "köldmedium", "köldmedier",
        "växthusgaser", "f-gas förordning", "f-gas", "klimatmål",
        "koldioxidutsläpp",

        "återbeskogning", "plantering i skogsbruk", "markberedning",
        
        "finansiering och investeringar för klimatomställning",
        "investeringar för klimatomställning", "klimatomställning",

        "avkarbonisera elsystemet", "avkarbonisera",
        "koldioxidsnåla energisystem", "koldioxidsnål solel",
        "planerbar solel",

        "vätgasreducerade järnmalmspellets", "masugnsprocessen",
        "masugn", "vätgasreduktion",

        "elektrifiering av uppvärmning", "uppnå klimatmålen", "klimatmålen",
        "fossilfri ståltillverkning", "vätgasreduktion", "vätgasbaserad reduktion",
        "klimatfinansiering", "finansiera klimatomställningen", "klimatomställning",
        "klimatpolitiska rådet", "hållbara aktiviteter",
        "ramverk för certifiering av koldioxidupptag", "koldioxidupptag",
        "direkt luftinfångning",
        "energieffektivisering i flygmotorer", "minska bränsleförbrukning",
        "koldioxidsnål", "minska koldioxidavtryck",
        "klimatkris",
        "klimatneutralitet", "klimatneutrala",
        "fossilt bitumen", "minska fossila", "fossilfritt material", "fossiloberoende",
        "koldioxidavtryck",
        "koldioxidinfångning", "fossilfritt stål", "klimatåtgärder",
        "klimatdeklaration", "växthusgasutsläpp",
        "globalt mål 13 - bekämpa klimatförändringen", "klimatförändring",
        "bekämpa klimatförändringarna", "klimatanpassning",
        "motståndskraft mot klimatrelaterade faror", "klimatpolitik",
        "klimatstrategier", "kunskap och kapacitet om klimatförändringar",
        "negativa utsläpp"
    ],
    14: [ # SDG 14 (Life Below Water)
        # Mined marine, coastal & ocean additions
        "sea", "ocean", "oceanic", "waters", "coast", "coastal", "fish", "arctic", "atlantic",
        "hav", "havet", "kust", "fisk", "fartyg", "fartygen",

        "underwater acoustics", 
        "autonomous underwater vehicle", "autonomous underwater vehicles",
        "multibeam sonar",
        "marine technology", "ocean observation", "oceanographic",
        "underwater vehicle", "underwater vehicles",
        "subsea", "subsea technology",
        "underwater positioning", "marine robotics",
        "kelp forest", "kelp forests", "mangrove forest", "mangrove forests",
        "mangrove", "mangroves",

        # Marine Antifouling, Biofouling & Non-Toxic Marine Coatings (Target 14.1)
        "marine antifouling", "antifouling", "biofouling", "marine corrosion",

        # Marine biomass & seaweed aquacultur
        "seaweed", "macroalgae", "kelp", "aquaculture",

        "seafood", "blue food",

        # Swedish Terms
        "sjömat", "blå mat", "algodling",

        "tång", "brunalger", "makroalger", "vattenbruk",

        "marina resurser", "marina ekosystemet", "blå ekonomin", "plastföroreningar",
        "marin antifouling", "marin korrosion",

        "kelpskog", "kelpskogar", "kelpskogen", "kelpskogarna",
        "tångskog", "tångskogar", "tångskogen", "tångskogarna",
        "mangroveskog", "mangroveskogar", "mangroveskogen", "mangroveskogarna",
        "mangrove", "mangrover",

        "undervattensrobotik", "undervattenspositionering",
        "undervattensfarkoster",
        "biodiversitet", "biologisk mångfald", "biologiska mångfalden", "ekosystem", "globalt mål 14 - hav och marina resurser",
        "hav och marina resurser", "marina föroreningar", "marint skräp",
        "eutrofiering", "marina och kustnära ekosystem", "havsförsurning",
        "hållbart fiske", "överfiske", "kust- och havsområden",
        "havsrättskonventionen", "blå ekonomi", "undervattensakustik",
        "undervattensteknik", "havsobservation", "marinteknik",
        ],
    15: [ # SDG 15 (Life on Land)
        # Mined soils, forests & conservation additions (with guards on 'conservation' & 'forest')
        "soil", "soils", "forest", "forests", "species", "conservation", "ecological", "compost",
        "jordmån", "skogsmark", "skog", "skogar", "arter", "naturvård",

        # Forest Regeneration & Sustainable Forestry (Target 15.2)
        "sustainable forestry", "forest machinery", "site preparation",
        "plant regeneration",

        # Ecological light pollution & dark-sky conservation
        "light pollution", "artificial light at night", "dark sky", "dark skies", "harm to wildlife", "wildlife protection",


        "wildfire", "wildfires",
        "burn severity", "burn severities", "burned area", "burned areas",
        "forest fire", "forest fires",

        # Swedish Terms
        "bränt område", "brända områden",
        "skogsbränder",
        
        "ljusföroreningar", "ljusförorening", "artificiellt ljus", "mörkerEkologi", "djurliv",

        "hållbart skogsbruk", "skogsmaskiner", "skogsmaskin",
        "markberedning", "skogsföryngring", "plantering",

        "biodiversitet", "biologisk mångfald", "biologiska mångfalden", "ekosystem", "globalt mål 15 - ekosystem och biologisk mångfald",
        "ekosystem och biologisk mångfald", "landbaserade ekosystem", "sötvattensekosystem",
        "avskogning", "återplantering av skog", "markförstöring",
        "skyddade arter", "tjuvjakt", "invasiva främmande arter", "skogsbruksmetoder", "våtmarker"
        ],

    16: [ # SDG 16 (Peace, Justice, and Strong Institutions)
        # Mined law, justice & rights additions
        "law", "legal", "justice", "rights", "reforms",
        "juridik", "juridisk", "rättigheter",

        # Governance, Transparency & Media Monitoring
        "open science", "transparent policymaking", "media monitoring",
        "intersectional invisibility", "open data governance",

        # Target 16.6 / 16.10: Accountable Institutions & Journalism/Media Pluralism
        "journalists", "newsroom", "newsrooms", "accountability",
        "media organizations", "democratic necessity", "institutional branding",

        "power relations", "governance", "depoliticisation", "policy mobility", "planning practice", 

        "ecological justice", "social justice", "environmental justice",
        "conflicts between social, economic, and ecological justice",
        "hegemonic", "counter-hegemonic", "hegemony",
        "institutional reconfiguration", "institutional reconfigurations", "institutional context", "institutional contexts",
        "urban governance", "local capacity", "public policy", "policy translation",

        "martial law", "property rights", "land administration", "cadastral",
        "rule of law", "legal framework", "legal frameworks", "legal harmonization",
        "comparative law", "institutional resilience", "institutional coordination",
        "institutional adaptability", "social stability",

        # Human rights, children's rights & statutory law
        "convention on the rights of the child", "children's rights", "child rights",
        "best interests of the child", "public administration", "legislation", "jurisprudential",

        # Cartels, tax evasion, trafficking & public procurement integrity
        "human trafficking", "cartel", "cartels", "bid rigging", "tax evasion", "public procurement",

        # Swedish crime, organized crime, fear of crime & procurement vetting
        "fear of crime", "organized crime", "organised crime", "sexual offenses", "sexual offences",
        "background checks",

        # Indigenous land governance, decolonization & reconciliation
        "decolonization", "reconciliation", "settler colonialism", "indigenous lands",
        "spatial governance",

        # Rule of law & police accountability
        "police brutality", "police violence",

        # Swedish Terms
        "deltagande planering", "medborgardeltagande", "brukarmedverkan",

        "polisvåld",

        "dekolonisering", "försoning", "bosättarkolonialism", "samiska marker", "rumslig styrning",

        "svart ekonomi", "kriminella ekonomin",

        "brott", "brottslighet", "rädsla för brott", "organiserad brottslighet", "sexualbrott",
        "bakgrundskontroller", "illegala aktiviteter", "illegal marknad",
        
        "människohandel", "kartellbildning", "skatteundandragande", "arbetslivskriminalitet",
        "offentlig upphandling", "osund konkurrens",

        "barnkonventionen", "barns rättigheter", "barnrättsperspektiv", "barnets bästa",
        "offentlig verksamhet", "lagstiftning", "lagstiftaren", "svensk rätt", "svensk lag",
        "rättsvetenskaplig", "rättstillämpare",

        "krigstillstånd", "väpnad konflikt", "äganderätt", "markförvaltning",
        "kadastersystem", "rättslig analys", "komparativ rätt", "rättslig harmonisering",
        "institutionell samordning", "institutionell anpassningsförmåga", "social stabilitet",
        
        "ekologisk rättvisa", "social rättvisa", "miljörättvisa",
        "hegemonisk", "hegemoniska", "mothegemoniska",
        "institutionella",
        "lokal kapacitet", "offentlig förvaltning", "policyöversättning",
        "maktrelationer", "avpolitisering", "policymobilitet", "planeringspraktik",

        "samhällsstyrning", "offentlig styrning", "samordnad styrning", "politisk styrning",

        "öppen vetenskap", "transparens i styrning", "mediebevakning",
        "fred", "globalt mål 16 - fredliga och inkluderande samhällen", "rättvisa",
        "fredliga och inkluderande samhällen", "minska våld", "övergrepp och våld mot barn",
        "rättssäkerhet", "lika tillgång till rättvisa", "olagliga finansiella flöden",
        "korruption och mutor", "effektiva och transparenta institutioner", "ansvarsskyldighet",
        "representativt beslutsfattande", "allmän tillgång till information",
    ],
    17: [ # SDG 17 (Partnerships for the Goals)
        # Mined cooperation & partnership additions (qualified against generic 'international journal/conference')
        "cooperation", "partnership", "partnerships",
        "international cooperation", "international partnership", "international partnerships",
        "partnerskap", "internationellt samarbete", "internationellt partnerskap",

        # Global Partnerships & Science Diplomacy
        "transnational education", "development-focused scholarships",

        # Capacity Building & Open Tools Transfer (Target 17.6 & 17.9)
        "capacity building", "open-source tools", "open source tools",
        "open data practices", "developing countries", "low- and middle-income countries",
        "low- and midde- income countries",  # handle abstract spelling variant
        "implementation of the paris agreement", "paris agreement",

        # Academic Partnerships, Science Cooperation & Diplomacy (Target 17.6 & 17.16)
        "internationalisation", "internationalization",
        "academic internationalisation", "academic internationalization",
        "science diplomacy", "research security", "bilateral research",
        "bilateral research funding", "international student recruitment",
        "global partnerships", "global partnership", "hybrid governance",

        # Multi-Stakeholder Collaboration, Transdisciplinarity & Silo Elimination (Target 17.14 & 17.16)
        "transdisciplinary collaboration", "interdisciplinary and transdisciplinary",
        "transdisciplinary", "operate in silos", "siloed",
        "cross-sectoral collaboration", "multi-actor collaboration",

        # Academic Partnerships & University Exchanges (Target 17.16)
        "academic partnership", "academic exchange", "university exchange",
        
        # Inter-organizational Data Sharing & Integration (Target 17.16)
        "interorganisational collaboration", "inter-organisational collaboration",
        "cross-functional collaboration",

        # Bilateral Cooperation, Cross-Sectoral Evidence & Knowledge-to-Action (Target 17.6 & 17.16)
        "bilateral collaboration", "sweden–india collaboration", "sweden-india collaboration",
        "knowledge-to-action", "knowledge-to-action pathway", "multi-stakeholder partnership",
        "linking research, public authorities",

        "cross-departmental collaboration",


        # Swedish Terms
         "avdelningsöverskridande samarbete", "datadelning",
        
        "samarbete mellan sverige och indien", "kunskap-till-handling",
        "kunskap-till-handling-process", "tvärsektoriell samverkan",

        "interorganisatoriskt samarbete", "tvärfunktionellt samarbete",
        "akademiskt partnerskap", "akademiskt utbyte", "universitetsutbyte",
        "transdisciplinärt samarbete", "tvärvetenskapligt och transdisciplinärt",
        "transdisciplinärt", "samarbete mellan olika aktörer", "arbeta i silos",
        "verkar i silos",

        "akademisk internationalisering", "internationalisering",
        "vetenskapsdiplomati", "forskningsdiplomati", "forskningssäkerhet",
        "bilateral forskningsfinansiering", "bilateral forskning",
        "internationell studentrekrytering",
        "skuldlättnad", "tekniköverföring", "multilaterala handelssystemet",
        "makroekonomisk stabilitet", "samstämmighet i politiken", "globala partnerskap",
        "tillförlitliga data och statistik",
        "kapacitetsuppbyggnad", "öppen källkod", "öppna data",
        "låg- och medelinkomstländer", "utvecklingsländer",
        "genomförande av parisavtalet", "parisavtalet",
        "globalt mål 17 - genomförande och globalt partnerskap", "samarbete",
        "genomförande och globalt partnerskap", "inhemsk resursmobilisering", "utvecklingsbistånd",
        "policykoordination", "internationell koordination",
    ]
}

# ---------------------------------------------------------------------------
# Load and Pre-compile STRINGS Co-occurrence Rules
# ---------------------------------------------------------------------------
# The STRINGS project (Science, Technology, Research and Innovations for the Global Goals) is a global research initiative led by the Science Policy Research Unit (SPRU) at the University of Sussex, UCL STEaPP, and the UNDP to map and align science and innovation with the UN Sustainable Development Goals (SDGs).
# Confraria, Ciarli, Colonna, and Noyons, “The STRINGS queries to identify documents related to the SDGs (+ country-SDG data)”. Zenodo, Jan. 08, 2024. doi: 10.5281/zenodo.10470841.
# Creative Commons Attribution 4.0 International
# https://zenodo.org/records/10470841/files/STRINGS_SDG_queries_FINAL.xlsx?download=1
# The spreadsheet is compiled with compile_strings_queries.py
STRINGS_RULES_FILE = Path("STRINGS_rules.json")
COMPILED_STRINGS_RULES: dict[int, list[dict]] = {}

if STRINGS_RULES_FILE.is_file():
    with open(STRINGS_RULES_FILE, "r", encoding="utf-8") as f:
        _raw_rules = json.load(f)
        for _g_str, _rule_list in _raw_rules.items():
            _g = int(_g_str)
            COMPILED_STRINGS_RULES[_g] = []
            for _r in _rule_list:
                # Combine OR terms in each clause into a single regex: (?:pat1|pat2|...)
                compiled_clauses = [
                    re.compile("|".join(clause), flags=re.IGNORECASE)
                    for clause in _r["clauses"]
                    if clause
                ]
                if compiled_clauses:
                    COMPILED_STRINGS_RULES[_g].append({
                        "raw": _r["raw"],
                        "clauses": compiled_clauses
                    })

def clean_text_artifacts(text: str) -> str:
    """Removes HTML and TeX artifacts and normalizes whitespace. Preserves case."""
    if not text:
        return ""
    # Strip HTML tags
    t = re.sub(r"<[^>]+>", " ", text)

    # t = unicodedata.normalize("NFC", text)
    t = t.translate(HYPHEN_TO_ASCII)
    # En-dash between letters acts as compound hyphen (e.g., water–gas, Human–Technology–Organization);
    # elsewhere (e.g., numeric ranges or parenthetical dashes) treat as separator space.
    t = re.sub(r"(?<=[a-zA-ZåäöÅÄÖ])\u2013(?=[a-zA-ZåäöÅÄÖ])", "-", t)
    t = t.replace("\u2013", " ")
    
    # Strip TeX comments
    t = re.sub(r"(?<!\\)%.*?\n", "\n", t)
    t = t.replace(r"\%", "%")
    # Strip TeX macros
    t = re.sub(r"\\[a-zA-Z]+(\[[^\]]*\])?(\{([^}]*)\})?", r" \3 ", t)
    t = re.sub(r"[{}]", " ", t)
    t = t.replace("---", " ").replace("--", " ")

    # Replace slashes with spaces to unglue compound alternatives (e.g. A/B -> A B)
    t = t.replace("/", " ")

    t = re.sub(r'([,.;:?!])([a-zA-ZåäöÅÄÖ])', r'\1 \2', t)
    return " ".join(t.split())  # <-- Removed .lower()

def extract_explicit_sdg_mentions(text: str) -> set[int]:
    """Captures explicitly cited SDGs (e.g., 'SDG 3, 9, 11', 'SDGs 8 and 12', 'Mål 9')."""
    explicit_goals = set()
    tokens = text.split()
    i = 0
    while i < len(tokens):
        raw_tok = tokens[i].strip("()[]{}:;.\"").lower()
        if raw_tok in ("sdg", "sdgs", "goal", "goals", "mål", "delmål"):
            j = i + 1
            while j < len(tokens):
                t = tokens[j].strip("()[]{};.\"").lower()
                if t in ("and", "&", "or", ",", "och"):
                    j += 1
                    continue
                found_digits = re.findall(r"\b\d+\b", t)
                if found_digits:
                    for d in found_digits:
                        val = int(d)
                        if 1 <= val <= 17:
                            explicit_goals.add(val)
                    j += 1
                else:
                    break
            i = j
        else:
            i += 1
    return explicit_goals

SDG1_EXCLUDED_TERMS = {
}

SDG2_EXCLUDED_TERMS = {
    "absoluta",
}

# Pruned high-FP terms for SDG 3 (92-100% FP share in Swemetrics audit)
SDG3_EXCLUDED_TERMS = {
    "treatment",
    "disturbances",
    "störningar",
}

SDG4_EXCLUDED_TERMS = {
}

SDG5_EXCLUDED_TERMS = {
}

SDG6_EXCLUDED_TERMS = {
    "water reactor",
    "water reactors",
    "boiling water reactor",
    "boiling water reactors",
    "light water",
    "light water reactor",
    "light water reactors",
}

# Generic ICT & nuclear light/boiling water reactor tokens pruned from SDG 7 (87-100% FP share)
SDG7_EXCLUDED_TERMS = {
    "internet of things",
    "internet of things (iot)",
    "iot",
    "boiling water reactor",
    "boiling water reactors",
    "light water reactor",
    "light water reactors",
    "kokvattenreaktor",
    "kokvattenreaktorer",
    "lättvattenreaktor",
    "lättvattenreaktorer",
}

# Pruned high-FP circular-economy/by-product terms from SDG 8 (93-100% FP share; belong in SDG 12)
SDG8_EXCLUDED_TERMS = {
    "by-product",
    "by-products",
    "circular economy",
    "techno-economic",
}

# Pruned generic numerical simulation / LCA terms from SDG 9 (88-95% FP share)
SDG9_EXCLUDED_TERMS = {
    "finite element",
    "finite element method",
    "finita element",
    "lca",
}

# Pruned high-FP terms from SDG 10 (94-100% FP share)
SDG10_EXCLUDED_TERMS = {
    "visas",
    "equity",
    "tillgänglighet",
    "poverty",
    "public housing",
}

# Pruned waste/recycling terms from SDG 11 (93-100% FP share; belong in SDG 12 unless municipal-qualified)
SDG11_EXCLUDED_TERMS = {
    "waste",
    "recycling",
    "waste management",
}

# Pruned energy-efficiency & fluid-viscosity terms from SDG 12 (82-100% FP share; belong in SDG 7)
SDG12_EXCLUDED_TERMS = {
    "energy efficiency",
    "energy savings",
    "energy saving",
    "energy efficient",
    "energy-efficient",
    "thermal energy storage",
    "viscosity",
}

# Pruned LCA terms from SDG 13 (94-100% FP share; belong in SDG 12)
SDG13_EXCLUDED_TERMS = {
    "life cycle assessment",
    "livscykelanalys",
    "livscykelanalyser",
}

# Add tokens to exclude from SDG 14 when they lack marine context
SDG14_EXCLUDED_TERMS = {
    "navigation", "sensor fusion", "perception", "trajectory", "control technologies",
    "forest",  # Prevents kelp/mangrove forest fragments from matching terrestrial forestry
}

SDG15_EXCLUDED_TERMS = {
    "natural convection",
    "natural killer",
    "natural killer cell",
    "natural killer cells",
    "killer cell",
    "killer cells",
}


# Pruned bare 'institution' / 'institutionell' from SDG 16 (90-100% FP share due to affiliation/financial headers)
SDG16_EXCLUDED_TERMS = {
    "institution",
    "institutionell",
    "markov decision",
    "markov decision process",
    "markov decision processes",
    "degrees of freedom",
}


CUSTOM_TERM_REGEX = {
    (1, "dependent children"): r"(?<!-)\bdependent children\b",
    (2, "domestication"): r"\bdomestication\b(?!\s+of\s+technolog)",
    (3, "health"): r"(?<!structural\s)\bhealth\b(?!\s+monitoring)",
    (5, "women"): r"(?<!men and )(?<!men & )\bwomen\b(?! and men)(?! & men)",
    (5, "kvinnor"): r"(?<!män och )(?<!män & )\bkvinnor\b(?! och män)(?! & män)",
    (3, "myopia"): r"(?<!\w)myopia(?!\w)",
    (3, "myopic"): r"(?<!\w)myopic(?!\w)",
    (3, "myopes"): r"(?<!\w)myopes(?!\w)",
    (3, "emmetropia"): r"(?<!\w)emmetropia(?!\w)",
    (3, "myopin"): r"(?<!\w)myopin(?!\w)",
    (3, "myopisk"): r"(?<!\w)myopisk(?!\w)",
    (3, "myoper"): r"(?<!\w)myoper(?!\w)",
    (3, "myopikontroll"): r"(?<!\w)myopikontroll(?!\w)",
    (3, "närsynthet"): r"(?<!\w)närsynthet(?!\w)",
    (3, "ortokeratologi"): r"(?<!\w)ortokeratologi(?!\w)",
    (3, "näthinnan"): r"(?<!\w)näthinnan(?!\w)",
    (3, "hornhinnan"): r"(?<!\w)hornhinnan(?!\w)",
    (3, "synfältet"): r"(?<!\w)synfältet(?!\w)",
    (3, "ögonsjukdomar"): r"(?<!\w)ögonsjukdomar(?!\w)",
    (4, "language"): r"\blanguage\b(?!\s+(?:model|models|modeling|modelling|processing|recognition|technology|technologies)\b)",
    (6, "water"): r"(?<!boiling\s)(?<!light\s)(?<!heavy\s)(?<!pressurized\s)\bwater\b(?!\s+reactors?\b)",
    (6, "vatten"): r"(?<![-\w])vatten(?!(?:-[a-zåäöA-ZÅÄÖ0-9]|\w))",
    (7, "energy"): r"(?<!high-)(?<!high\s)(?<!transverse\s)(?<!kinetic\s)(?<!binding\s)(?<!ionization\s)(?<!photon\s)\benergy\b",
    (7, "power"): r"(?<!optical\s)(?<!laser\s)(?<!stopping\s)\bpower\b",
    (9, "georisk"): r"(?<!\w)georisk(?!\w)",
    (9, "körsimulator"): r"(?<!\w)körsimulator(?!\w)",
    (11, "georisk"): r"(?<!\w)georisk(?!\w)",
    (11, "cyclist"): r"(?<!\w)cyclist(?!\w)",
    (11, "cyklist"): r"(?<!\w)cyklist(?!\w)",
    (11, "cyklister"): r"(?<!\w)cyklister(?!\w)",
    (11, "concrete"): (
        r"\bconcrete\b(?!\s+(?:example|examples|case|cases|step|steps|way|ways|"
        r"form|forms|action|actions|proposal|proposals|plan|plans|measure|measures|"
        r"solution|solutions|evidence|result|results)\b)"
    ),
    # Guard climate terms against building-physics 'indoor climate' / 'inomhusklimat'
    (13, "climate"): r"(?<!indoor\s)(?<!micro)(?<!micro-)\bclimate\b",
    (13, "climates"): r"(?<!indoor\s)\bclimates\b",
    (13, "klimat"): r"(?<!inomhus)(?<!mikro)\bklimat\b",
    # Guard conservation & forest against physics 'conservation laws' and ML 'random forest(s)'
    (15, "conservation"): r"\bconservation\b(?!\s+laws?\b)",
    (15, "forest"): r"(?<!random\s)\bforest\b",
    (15, "forests"): r"(?<!random\s)\bforests\b",
    (15, "natural"): r"\bnatural\b(?!\s+(?:convection|killer)\b)",
    (15, "natura"): r"\bnatura(?!l)\w*\b",
    (16, "decision making"): r"(?<!markov\s)\bdecision[- ]making\b",
    (16, "decision-making"): r"(?<!markov\s)\bdecision[- ]making\b",
    (16, "decision"): r"(?<!markov\s)\bdecision\b",
    (17, "samarbete"): r"\bsamarbete\b(?!\s+mellan\s+människa\s+och\s+robot)",
}

def build_dual_language_term_index() -> dict[int, list[str]]:
    """Builds the comprehensive SDG keyword index across English, Swedish, and extensions."""
    mapping = {}
    for i in range(1, 18):
        var_name = f"sdg{i}_terms"
        raw_terms = list(getattr(sdg_dict, var_name, []))

        # 1. Merge dual-language auxiliary terms
        if i in AUXILIARY_SDG_TERMS:
            raw_terms.extend(AUXILIARY_SDG_TERMS[i])

        # 2. Merge Auckland extensions if available
        if i in UOA_ADDITIONAL_SDG_TERMS:
            raw_terms.extend(UOA_ADDITIONAL_SDG_TERMS[i])

        cleaned_terms = set()
        for t in raw_terms:
            t_clean = t.strip().lower().rstrip(",.;:")
            t_clean = re.sub(r"^(and|the|och|att)\s+", "", t_clean).strip()
            if not t_clean or t_clean in GENERIC_SDG_META_TERMS:
                continue

            if i == 1 and t_clean in SDG1_EXCLUDED_TERMS:
                continue
            if i == 2 and t_clean in SDG2_EXCLUDED_TERMS:
                continue
            if i == 3 and t_clean in SDG3_EXCLUDED_TERMS:
                continue
            if i == 4 and t_clean in SDG4_EXCLUDED_TERMS:
                continue
            if i == 5 and t_clean in SDG5_EXCLUDED_TERMS:
                continue
            if i == 6 and t_clean in SDG6_EXCLUDED_TERMS:
                continue
            if i == 7 and t_clean in SDG7_EXCLUDED_TERMS:
                continue
            if i == 8 and t_clean in SDG8_EXCLUDED_TERMS:
                continue
            if i == 9 and t_clean in SDG9_EXCLUDED_TERMS:
                continue
            if i == 10 and t_clean in SDG10_EXCLUDED_TERMS:
                continue
            if i == 11 and t_clean in SDG11_EXCLUDED_TERMS:
                continue
            if i == 12 and t_clean in SDG12_EXCLUDED_TERMS:
                continue
            if i == 13 and t_clean in SDG13_EXCLUDED_TERMS:
                continue
            if i == 14 and t_clean in SDG14_EXCLUDED_TERMS:
                continue
            if i == 15 and t_clean in SDG15_EXCLUDED_TERMS:
                continue
            if i == 16 and t_clean in SDG16_EXCLUDED_TERMS:
                continue

            cleaned_terms.add(t_clean)

        mapping[i] = sorted(list(cleaned_terms), key=len, reverse=True)
    return mapping


import json
import re
from pathlib import Path

DEFAULT_EXACT_VALUES = {
    "This is the title in the language of the thesis",
    "A subtitle in the language of the thesis",
    "Detta är den svenska översättningen av titeln",
    "Detta är den svenska översättningen av undertiteln",
    "KeywordA, KeywordB, KeywordC",
    "NyckelordA, NyckelordB, NyckelordC",
    "Skriv in din svenska sammanfattning eller abstrakt här!",
    "{Enter your abstract here and remove this line!}",
}

_NORMALIZED_EXACT_DEFAULTS = {
    re.sub(r"\s+", " ", s).strip() for s in DEFAULT_EXACT_VALUES
}


def _is_template_placeholder(text: str, max_offset: int = 25) -> bool:
    norm = re.sub(r"\s+", " ", text).strip()
    if not norm:
        return True
    return any(0 <= norm.find(default) <= max_offset for default in _NORMALIZED_EXACT_DEFAULTS)


def _collect_non_default_texts(value, out: list[str], max_offset: int = 25) -> None:
    if isinstance(value, str):
        if not _is_template_placeholder(value, max_offset=max_offset):
            out.append(value.strip())
    elif isinstance(value, dict):
        for v in value.values():
            _collect_non_default_texts(v, out, max_offset=max_offset)
    elif isinstance(value, list):
        for item in value:
            _collect_non_default_texts(item, out, max_offset=max_offset)


def extract_from_dual_language_json(json_path: Path, max_offset: int = 25) -> tuple[str, dict]:
    """
    Extracts non-placeholder textual content across primary and alternative
    titles, subtitles, keywords, and abstracts.
    """
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    corpus_parts: list[str] = []

    for key in ("Title", "Alternative title", "Subtitle", "subtitle"):
        if key in data:
            _collect_non_default_texts(data.get(key), corpus_parts, max_offset=max_offset)

    keywords_obj = data.get("keywords")
    if isinstance(keywords_obj, dict):
        for lang in ("eng", "swe"):
            if lang in keywords_obj:
                _collect_non_default_texts(keywords_obj.get(lang), corpus_parts, max_offset=max_offset)
    elif keywords_obj is not None:
        _collect_non_default_texts(keywords_obj, corpus_parts, max_offset=max_offset)

    abstracts_obj = data.get("abstracts")
    if isinstance(abstracts_obj, dict):
        for lang in ("eng", "swe"):
            if lang in abstracts_obj:
                _collect_non_default_texts(abstracts_obj.get(lang), corpus_parts, max_offset=max_offset)
    else:
        for lang in ("eng", "swe"):
            if lang in data:
                _collect_non_default_texts(data.get(lang), corpus_parts, max_offset=max_offset)

    raw_corpus = ". ".join(p for p in corpus_parts if p)
    cleaned_corpus = clean_text_artifacts(raw_corpus)
    return cleaned_corpus, data

def extract_from_pdf(pdf_path: Path) -> str:
    """Extracts text from PDF while removing references."""
    if fitz is None:
        raise RuntimeError(
            "PyMuPDF ('fitz') is required for PDF parsing. Install with: pip install pymupdf"
        )
    doc = fitz.open(str(pdf_path))
    pages = [doc[i].get_text("text") for i in range(len(doc))]
    full_text = "\n".join(pages)
    full_text = re.sub(r"(\w+)-\n(\w+)", r"\1\2", full_text)

    bib_marker = re.search(
        r"\n(References|Bibliography|Litteraturförteckning|Referenser)\s*\n",
        full_text,
        flags=re.IGNORECASE,
    )
    if bib_marker:
        full_text = full_text[: bib_marker.start()]

    return clean_text_artifacts(full_text)


def evaluate_strings_rules(text: str) -> tuple[dict[int, int], dict[int, list[tuple[str, int]]]]:
    """Evaluates multi-term co-occurrence rules from STRINGS_SDG_queries_FINAL.xlsx.
    
    A rule matches if ALL its clauses (AND blocks) find at least one match (OR blocks).
    """
    rule_counts = {i: 0 for i in range(1, 18)}
    matched_rules = {i: [] for i in range(1, 18)}

    if not COMPILED_STRINGS_RULES:
        return rule_counts, matched_rules

    for sdg_num, rules in COMPILED_STRINGS_RULES.items():
        hits = 0
        rule_matches = []
        for r in rules:
            # Check if all AND clauses are satisfied in the text
            if all(clause_pat.search(text) for clause_pat in r["clauses"]):
                hits += 1
                rule_matches.append((r["raw"], 1))

        if hits > 0:
            rule_counts[sdg_num] = hits
            matched_rules[sdg_num] = rule_matches

    return rule_counts, matched_rules

# Terms for SDG 8 that are too broad on their own unless paired with at least
# one substantive decent-work, labor-rights, or macroeconomic rule/term.
SDG8_BROAD_AUX_TERMS = {
    "workplace",
    "workplaces",
    "arbetskraft",
    "productivity",
    "produktivitet",
    "employment",
    "sysselsättning",
    "human-computer interaction",
    "människa-datorinteraktion",
}

# Mathematical / information-theoretic contexts that disqualify bare "inequality/inequalities" for SDG 10
MATH_INEQUALITY_RE = re.compile(
    r"\b(?:cauchy|schwarz|jensen|bell|triangle|variational|linear\s+matrix|"
    r"chebyshev|markov|hölder|holder|minkowski|nash|martingale|concentration|"
    r"isoperimetric|sobolev|poincaré|poincare|grönwall|gronwall|lmi)\b.{0,30}"
    r"\binequalit(?:y|ies)\b",
    re.IGNORECASE,
)

def _extract_phrase_text(entry: object) -> str:
    """Extract the matched term/phrase string whether entry is a str or a tuple/list."""
    if isinstance(entry, (tuple, list)):
        return str(entry[0])
    return str(entry)


def _extract_entry_weight(entry: object) -> int:
    """Extract the numeric hit count/weight from a tuple entry (defaulting to 1)."""
    if isinstance(entry, (tuple, list)) and len(entry) >= 2 and isinstance(entry[1], int):
        return entry[1]
    return 1


def refine_sdg8_and_sdg10(
    counts: dict[int, int],
    matched_phrases: dict[int, list],
    full_text: str,
) -> tuple[dict[int, int], dict[int, list]]:
    """
    Suppress false-positive bleed on SDG 8 (broad organizational/HCI/workforce terms)
    and SDG 10 (mathematical inequalities) and return updated (counts, matched_phrases).
    """
    # 1. SDG 8: require at least one substantive term/rule if any hits exist
    if counts.get(8, 0) > 0 and matched_phrases.get(8):
        unique_8 = {_extract_phrase_text(p).strip().lower() for p in matched_phrases[8]}
        if unique_8 and unique_8.issubset(SDG8_BROAD_AUX_TERMS):
            counts[8] = 0
            matched_phrases[8] = []

    # 2. SDG 10: strip hits from bare "inequality/inequalities" when math-inequality context appears
    if counts.get(10, 0) > 0 and matched_phrases.get(10) and MATH_INEQUALITY_RE.search(full_text):
        kept = []
        removed = 0
        for entry in matched_phrases[10]:
            phrase = _extract_phrase_text(entry).strip()
            if re.fullmatch(r"inequalit(?:y|ies)", phrase, re.IGNORECASE):
                removed += _extract_entry_weight(entry)
            else:
                kept.append(entry)
        if removed > 0:
            matched_phrases[10] = kept
            counts[10] = max(0, counts[10] - removed)

    return counts, matched_phrases

def scan_text_for_sdgs(
    text: str,
) -> tuple[dict[int, int], dict[int, list[tuple[str, int]]], set[int]]:
    sdg_terms = build_dual_language_term_index()
    counts: dict[int, int] = {i: 0 for i in range(1, 18)}
    matched_phrases: dict[int, list[tuple[str, int]]] = {i: [] for i in range(1, 18)}

    # Normalize and replace compatibility characters (e.g., ligatures like 'ﬁ' -> 'fi') before matching
    text = unicodedata.normalize("NFC", text)
    text = replace_ligature(text)

    # Track 1: Case-Sensitive Acronym Matching
    for sdg_num, acronyms in ACRONYMS_SDG_TERMS.items():
        acronym_counter = Counter()
        for acr in acronyms:
            pattern = rf"\b{re.escape(acr)}\b"
            matches = len(re.findall(pattern, text))
            if matches > 0:
                acronym_counter[acr] += matches

        counts[sdg_num] += sum(acronym_counter.values())
        matched_phrases[sdg_num].extend(acronym_counter.most_common(10))

    # Track 2: Case-Insensitive General Phrase Matching
    lower_text = f" {text.lower()} "
    for sdg_num, terms in sdg_terms.items():
        counter = Counter()
        for phrase in terms:
            if len(phrase) < 3:
                continue

            if (sdg_num, phrase) in CUSTOM_TERM_REGEX:
                pattern = CUSTOM_TERM_REGEX[(sdg_num, phrase)]
            else:
                escaped = re.escape(phrase.lower())
                # Allow single-word Swedish roots (length >= 6) to match compound headwords
                # e.g., 'livscykel' matches 'livscykelresistenta'
                if " " not in phrase and len(phrase) >= 6:
                    pattern = rf"(?<!\w){escaped}"
                else:
                    pattern = rf"(?<!\w){escaped}(?!\w)"

            matches = len(re.findall(pattern, lower_text))
            if matches > 0:
                counter[phrase] += matches

        counts[sdg_num] += sum(counter.values())
        matched_phrases[sdg_num].extend(counter.most_common(10))

    # Track 3: STRINGS co-occurrence rules
    strings_counts, strings_matched = evaluate_strings_rules(lower_text)
    for g in range(1, 18):
        counts[g] += strings_counts[g]
        matched_phrases[g].extend(strings_matched[g])

    # Post-Track 3 lexical disambiguation for SDG 8 and SDG 10
    counts, matched_phrases = refine_sdg8_and_sdg10(counts, matched_phrases, text)

    # Track 4: Explicit author declarations
    explicit_mentions = extract_explicit_sdg_mentions(text)

    return counts, matched_phrases, explicit_mentions

def main():
    global args
    parser = argparse.ArgumentParser(
        description="Dual-Language SDG Classifier (English & Swedish)."
    )
    parser.add_argument(
        "input_file",
        type=Path,
        help="Path to JSON file, PDF, or text file",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=3,
        help="Maximum candidate SDGs to infer from keywords (default: 3)",
    )
    parser.add_argument(
        "--min-hits",
        type=int,
        default=2,
        help="Minimum keyword occurrences required to consider an SDG (default: 2)",
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="If input is JSON, write recommended SDGs directly back to the file",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print top matched phrases per SDG",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results as raw JSON",
    )

    args = parser.parse_args()

    if not args.input_file.is_file():
        sys.exit(f"Error: File '{args.input_file}' not found.")

    doc_data = None
    is_json = False

    if args.input_file.suffix.lower() == ".pdf":
        text = extract_from_pdf(args.input_file)
    else:
        # Check if the content is valid JSON regardless of file extension
        try:
            with open(args.input_file, "r", encoding="utf-8") as f:
                raw_content = f.read()
                doc_data = json.loads(raw_content)
                is_json = True
        except (json.JSONDecodeError, UnicodeDecodeError):
            is_json = False

        if is_json:
            text, doc_data = extract_from_dual_language_json(args.input_file)
        else:
            text = clean_text_artifacts(args.input_file.read_text(encoding="utf-8"))

    counts, matched_phrases, explicit_mentions = scan_text_for_sdgs(text)
    vector = [counts[i] for i in range(1, 18)]

    # Read pre-existing metadata declarations if present in JSON
    file_assigned_sdgs = set()
    if is_json and doc_data and "SDGs" in doc_data:
        raw_sdgs = str(doc_data["SDGs"])
        found = re.findall(r"\b(1[0-7]|[1-9])\b", raw_sdgs)
        file_assigned_sdgs = {int(x) for x in found}

    ranked = sorted(counts.items(), key=lambda x: x[1], reverse=True)
    top_by_keyword = [g for g, c in ranked if c >= args.min_hits][: args.top_k]

    # Precedence hierarchy: In-text explicit > Pre-existing file metadata > Top keywords
    if explicit_mentions:
        combined_goals = sorted(list(explicit_mentions))
        selection_reason = "Scoped to author's explicit in-text declarations."
    elif file_assigned_sdgs:
        combined_goals = sorted(list(file_assigned_sdgs))
        selection_reason = "Scoped to pre-assigned SDGs in metadata."
    else:
        combined_goals = sorted(top_by_keyword)
        selection_reason = f"Top {args.top_k} inferred keywords (min hits >= {args.min_hits})."

    top_candidates = [f"SDG {g}" for g in combined_goals]
    suggestion_str = ", ".join(top_candidates) if top_candidates else "None"

    if args.json:
        out = {
            "file": args.input_file.name,
            "sdg_vector": vector,
            "explicit_mentions": sorted(list(explicit_mentions)),
            "metadata_assigned_sdgs": sorted(list(file_assigned_sdgs)),
            "inferred_by_keywords": sorted(top_by_keyword),
            "ranked_matches": {f"SDG {g}": c for g, c in ranked if c > 0},
            "recommended": top_candidates,
        }
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return

    # CLI Report
    print("=" * 65)
    print(f"==> Dual-Language SDG Classification Report: {args.input_file.name}")
    print(f"Match Vector (SDG 1 - 17):\n{vector}\n")

    if is_json and doc_data:
        curr = doc_data.get("SDGs", "")
        print(f"Assigned value in JSON: \"{curr}\"")
        print()

    if explicit_mentions:
        print("Explicit In-Text Goal Declarations:")
        for g in sorted(explicit_mentions):
            print(f"  [*] SDG {g:2d} (keyword occurrences: {counts[g]})")
        print()

    print("Top Keyword Matching Goals:")
    has_hits = False
    for rank, (goal, hits) in enumerate(ranked, 1):
        if hits == 0:
            continue
        has_hits = True
        flag = " [Explicitly cited]" if goal in explicit_mentions else ""
        print(f"  [{rank:2d}] SDG {goal:2d} : {hits:4d} hit(s){flag}")
        if args.verbose:
            for phrase, count in matched_phrases[goal][:5]:
                print(f"       * \"{phrase}\": {count}")

    if not has_hits:
        print("  (No significant keyword matches found)")

    print("-" * 65)
    print(f"Note: {selection_reason}")
    print(f"Suggested 'SDGs' value: \"{suggestion_str}\"")

    if is_json and args.update:
        if top_candidates:
            # Store numeric string matching fordiva/DiVA format
            doc_data["SDGs"] = ", ".join(str(g) for g in combined_goals)
            with open(args.input_file, "w", encoding="utf-8") as f:
                json.dump(doc_data, f, indent=2, ensure_ascii=False)
            print(f"\n✔ Successfully updated '{args.input_file.name}' with: \"{doc_data['SDGs']}\"")
        else:
            print("\n[!] No significant SDG terms found; file not updated.")
    print("=" * 65)


if __name__ == "__main__":
    main()
