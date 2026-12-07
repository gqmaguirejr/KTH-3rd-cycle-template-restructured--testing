#!/usr/bin/env python3.11
# -*- coding: utf-8 -*-
"""
compare_hsv_with_swepub_classify.py

Reads a DiVA JSON file (e.g., t_112.json) OR a fordiva JSON file (e.g., fordiva.json
containing `"National Subject Categories"`), maps the author's SSIF/HSV subject
assignments (supporting numeric codes, English/Swedish labels, hyphen/parenthesis/plural
normalization, legacy aliases, and `hsv_swe` fallback) to numeric SSIF codes (1-, 3-,
and 5-digit), queries both the Swepub Classify API v2
(`https://bibliometri.swepub.kb.se/api/v2/classify/`) and Linköping University's
subject classifier (`https://ep.liu.se/subject-classifier/getData.aspx?issn=`),
and compares the recorded assignments against both classifiers at 3-digit and 5-digit
levels (including SCB/UKÄ 2025 cross-reference-aware matching and scope-note
diagnostics).
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API_URL = "https://bibliometri.swepub.kb.se/api/v2/classify/"
LIU_CLASSIFIER_URL = "https://ep.liu.se/subject-classifier/getData.aspx"

SSIF_CODE_TO_STRINGS: dict[int, dict[str, str]] = {
    1: {"eng": "Natural sciences", "swe": "Naturvetenskap"},
    101: {"eng": "Mathematical sciences", "swe": "Matematik"},
    10101: {"eng": "Mathematical Analysis", "swe": "Matematisk analys"},
    10102: {"eng": "Geometry", "swe": "Geometri"},
    10103: {"eng": "Algebra and Logic", "swe": "Algebra och logik"},
    10104: {"eng": "Discrete Mathematics", "swe": "Diskret matematik"},
    10105: {"eng": "Computational Mathematics", "swe": "Beräkningsmatematik"},
    10106: {"eng": "Probability Theory and Statistics", "swe": "Sannolikhetsteori och statistik"},
    10199: {"eng": "Other Mathematics", "swe": "Annan matematik"},
    102: {"eng": "Computer and Information Sciences", "swe": "Data- och informationsvetenskap (Datateknik)"},
    10201: {"eng": "Computer Sciences", "swe": "Datavetenskap (datalogi)"},
    10202: {"eng": "Information Systems", "swe": "Systemvetenskap, informationssystem och informatik"},
    10203: {"eng": "Bioinformatics (Computational Biology)", "swe": "Bioinformatik (beräkningsbiologi)"},
    10204: {"eng": "Human Computer Interaction", "swe": "Människa-datorinteraktion (interaktionsdesign)"},
    10205: {"eng": "Software Engineering", "swe": "Programvaruteknik"},
    10206: {"eng": "Computer Engineering", "swe": "Datorteknik"},
    10207: {"eng": "Computer graphics and computer vision", "swe": "Datorgrafik och datorseende"},
    10208: {"eng": "Natural Language Processing", "swe": "Språkbehandling och datorlingvistik"},
    10210: {"eng": "Artificial Intelligence", "swe": "Artificiell intelligens"},
    10211: {"eng": "Security, Privacy and Cryptography", "swe": "Säkerhet, integritet och kryptologi"},
    10212: {"eng": "Algorithms", "swe": "Algoritmer"},
    10213: {"eng": "Formal Methods", "swe": "Formella metoder"},
    10214: {"eng": "Networked, Parallel and Distributed Computing", "swe": "Nätverks-, parallell- och distribuerad beräkning"},
    10299: {"eng": "Other Computer and Information Science", "swe": "Annan data- och informationsvetenskap"},
    103: {"eng": "Physical Sciences", "swe": "Fysik"},
    10301: {"eng": "Subatomic Physics", "swe": "Subatomär fysik"},
    10302: {"eng": "Atom and Molecular Physics and Optics", "swe": "Atom- och molekylfysik och optik"},
    10303: {"eng": "Fusion, Plasma and Space Physics", "swe": "Fusion, plasma och rymdfysik"},
    10304: {"eng": "Condensed Matter Physics", "swe": "Den kondenserade materiens fysik"},
    10305: {"eng": "Astronomy, Astrophysics, and Cosmology", "swe": "Astronomi, astrofysik och kosmologi"},
    10307: {"eng": "Biophysics", "swe": "Biofysik"},
    10308: {"eng": "Statistical physics and complex systems", "swe": "Statistisk fysik och komplexa system"},
    10399: {"eng": "Other Physics Topics", "swe": "Annan fysik"},
    104: {"eng": "Chemical Sciences", "swe": "Kemi"},
    10401: {"eng": "Analytical Chemistry", "swe": "Analytisk kemi"},
    10402: {"eng": "Physical Chemistry", "swe": "Fysikalisk kemi"},
    10403: {"eng": "Materials Chemistry", "swe": "Materialkemi"},
    10404: {"eng": "Inorganic Chemistry", "swe": "Oorganisk kemi"},
    10405: {"eng": "Organic Chemistry", "swe": "Organisk kemi"},
    10406: {"eng": "Polymer Chemistry", "swe": "Polymerkemi"},
    10407: {"eng": "Theoretical Chemistry", "swe": "Teoretisk kemi"},
    10408: {"eng": "Biochemistry", "swe": "Biokemi"},
    10499: {"eng": "Other Chemistry Topics", "swe": "Annan kemi"},
    105: {"eng": "Earth and Related Environmental Sciences", "swe": "Geovetenskap och relaterad miljövetenskap"},
    10501: {"eng": "Climate Science", "swe": "Klimatvetenskap"},
    10502: {"eng": "Environmental Sciences", "swe": "Miljövetenskap"},
    10503: {"eng": "Multidisciplinary Geosciences", "swe": "Multidisciplinär geovetenskap"},
    10504: {"eng": "Geology", "swe": "Geologi"},
    10505: {"eng": "Geophysics", "swe": "Geofysik"},
    10506: {"eng": "Geochemistry", "swe": "Geokemi"},
    10507: {"eng": "Physical Geography", "swe": "Naturgeografi"},
    10508: {"eng": "Meteorology and Atmospheric Sciences", "swe": "Meteorologi och atmosfärsvetenskap"},
    10509: {"eng": "Oceanography, Hydrology and Water Resources", "swe": "Oceanografi, hydrologi och vattenresurser"},
    10510: {"eng": "Palaeontology and Palaeoecology", "swe": "Paleontologi och paleoekologi"},
    10599: {"eng": "Other Earth Sciences", "swe": "Annan geovetenskap"},
    106: {"eng": "Biological Sciences", "swe": "Biologi"},
    10601: {"eng": "Structural Biology", "swe": "Strukturbiologi"},
    10604: {"eng": "Cell Biology", "swe": "Cellbiologi"},
    10605: {"eng": "Immunology", "swe": "Immunologi"},
    10606: {"eng": "Microbiology", "swe": "Mikrobiologi"},
    10607: {"eng": "Botany", "swe": "Botanik"},
    10608: {"eng": "Zoology", "swe": "Zoologi"},
    10609: {"eng": "Genetics and Genomics", "swe": "Genetik och genomik"},
    10610: {"eng": "Bioinformatics and Computational Biology", "swe": "Bioinformatik och beräkningsbiologi"},
    10611: {"eng": "Ecology", "swe": "Ekologi"},
    10612: {"eng": "Biological Systematics", "swe": "Biologisk systematik"},
    10613: {"eng": "Behavioural Sciences Biology", "swe": "Etologi"},
    10614: {"eng": "Developmental Biology", "swe": "Utvecklingsbiologi"},
    10615: {"eng": "Evolutionary Biology", "swe": "Evolutionsbiologi"},
    10616: {"eng": "Molecular Biology", "swe": "Molekylärbiologi"},
    10699: {"eng": "Other Biological Topics", "swe": "Annan biologi"},
    107: {"eng": "Other Natural Sciences", "swe": "Annan naturvetenskap"},
    10799: {"eng": "Other Natural Sciences", "swe": "Annan naturvetenskap"},
    2: {"eng": "Engineering and Technology", "swe": "Teknik"},
    201: {"eng": "Civil Engineering", "swe": "Samhällsbyggnadsteknik"},
    20101: {"eng": "Architectural Engineering", "swe": "Arkitekturteknik"},
    20102: {"eng": "Construction Management", "swe": "Byggprocess och förvaltning"},
    20103: {"eng": "Building Technologies", "swe": "Husbyggnad"},
    20104: {"eng": "Infrastructure Engineering", "swe": "Infrastrukturteknik"},
    20105: {"eng": "Transport Systems and Logistics", "swe": "Transportteknik och logistik"},
    20106: {"eng": "Geotechnical Engineering and Engineering Geology", "swe": "Geoteknik och teknisk geologi"},
    20107: {"eng": "Water Engineering", "swe": "Vattenteknik"},
    20109: {"eng": "Structural Engineering", "swe": "Byggkonstruktion"},
    20110: {"eng": "Building materials", "swe": "Byggnadsmaterial"},
    20199: {"eng": "Other Civil Engineering", "swe": "Annan samhällsbyggnadsteknik"},
    202: {"eng": "Electrical Engineering, Electronic Engineering, Information Engineering", "swe": "Elektroteknik och elektronik"},
    20201: {"eng": "Robotics and automation", "swe": "Robotik och automation"},
    20202: {"eng": "Control Engineering", "swe": "Reglerteknik"},
    20203: {"eng": "Communication Systems", "swe": "Kommunikationssystem"},
    20204: {"eng": "Telecommunications", "swe": "Telekommunikation"},
    20205: {"eng": "Signal Processing", "swe": "Signalbehandling"},
    20206: {"eng": "Computer Systems", "swe": "Datorsystem"},
    20207: {"eng": "Embedded Systems", "swe": "Inbäddad systemteknik"},
    20208: {"eng": "Computer Vision and learning System", "swe": "Datorseende och lärande system"},
    20209: {"eng": "Power Systems and Components", "swe": "Elkraftsystem och -komponenter"},
    20299: {"eng": "Other Electrical Engineering, Electronic Engineering, Information Engineering", "swe": "Annan elektroteknik och elektronik"},
    203: {"eng": "Mechanical Engineering", "swe": "Maskinteknik"},
    20301: {"eng": "Applied Mechanics", "swe": "Teknisk mekanik"},
    20302: {"eng": "Vehicle and Aerospace Engineering", "swe": "Farkost och rymdteknik"},
    20304: {"eng": "Energy Engineering", "swe": "Energiteknik"},
    20305: {"eng": "Reliability and Maintenance", "swe": "Tillförlitlighets- och kvalitetsteknik"},
    20306: {"eng": "Fluid Mechanics", "swe": "Strömningsmekanik"},
    20307: {"eng": "Production Engineering, Human Work Science and Ergonomics", "swe": "Produktionsteknik, arbetsvetenskap och ergonomi"},
    20309: {"eng": "Solid and Structural Mechanics", "swe": "Solid- och strukturmekanik"},
    20310: {"eng": "Industrial engineering and management", "swe": "Industriell ekonomi"},
    20399: {"eng": "Other Mechanical Engineering", "swe": "Annan maskinteknik"},
    204: {"eng": "Chemical Engineering", "swe": "Kemiteknik"},
    20402: {"eng": "Surface- and Corrosion Engineering", "swe": "Yt- och korrosionsteknik"},
    20403: {"eng": "Polymer Technologies", "swe": "Polymerteknologi"},
    20405: {"eng": "Catalytic Processes", "swe": "Katalytiska processer"},
    20406: {"eng": "Separation Processes", "swe": "Separationsprocesser"},
    20407: {"eng": "Circular Food Process Technologies", "swe": "Livsmedelsprocessteknik"},
    20499: {"eng": "Other Chemical Engineering", "swe": "Annan kemiteknik"},
    205: {"eng": "Materials Engineering", "swe": "Materialteknik"},
    20501: {"eng": "Ceramics and Powder Metallurgical Materials", "swe": "Keramiska och pulvermetallurgiska material"},
    20502: {"eng": "Composite Science and Engineering", "swe": "Kompositmaterial och kompositteknik"},
    20503: {"eng": "Paper, Pulp and Fiber Technology", "swe": "Pappers-, massa- och fiberteknik"},
    20504: {"eng": "Textile, Rubber and Polymeric Materials", "swe": "Textil-, gummi- och polymermaterial"},
    20505: {"eng": "Manufacturing, Surface and Joining Technology", "swe": "Bearbetnings-, yt- och fogningsteknik"},
    20506: {"eng": "Metallurgy and Metallic Materials", "swe": "Metallurgi och metalliska material"},
    20599: {"eng": "Other Materials Engineering", "swe": "Annan materialteknik"},
    206: {"eng": "Medical Engineering", "swe": "Medicinteknik"},
    20601: {"eng": "Medical Laboratory Technologies", "swe": "Medicinsk laboratorieteknik"},
    20602: {"eng": "Medical Materials", "swe": "Medicinsk materialteknik"},
    20603: {"eng": "Medical Imaging", "swe": "Medicinsk bildvetenskap"},
    20604: {"eng": "Medical Instrumentation", "swe": "Medicinsk instrumentering"},
    20605: {"eng": "Medical Modelling and Simulation", "swe": "Medicinsk modellering och simulering"},
    20606: {"eng": "Medical Informatics Engineering", "swe": "Medicinteknisk informatik"},
    20699: {"eng": "Other Medical Engineering", "swe": "Annan medicinteknik"},
    207: {"eng": "Environmental Engineering", "swe": "Naturresursteknik"},
    20702: {"eng": "Energy Systems", "swe": "Energisystem"},
    20703: {"eng": "Earth Observation", "swe": "Jordobservationsteknik"},
    20704: {"eng": "Mineral and Mine Engineering", "swe": "Mineral- och gruvteknik"},
    20705: {"eng": "Marine Engineering", "swe": "Marinteknik"},
    20707: {"eng": "Environmental Management", "swe": "Miljöteknik och miljöledning"},
    20799: {"eng": "Other Environmental Engineering", "swe": "Annan naturresursteknik"},
    208: {"eng": "Environmental Biotechnology", "swe": "Miljöbioteknik"},
    20801: {"eng": "Bioremediation", "swe": "Biosanering"},
    20802: {"eng": "Diagnostic Biotechnology", "swe": "Diagnostisk bioteknologi"},
    20803: {"eng": "Water Treatment", "swe": "Vattenbehandlingsbioteknik"},
    20899: {"eng": "Other Environmental Biotechnology", "swe": "Annan miljöbioteknik"},
    209: {"eng": "Industrial Biotechnology", "swe": "Industriell bioteknik"},
    20901: {"eng": "Bioprocess Technology", "swe": "Bioprocessteknik"},
    20902: {"eng": "Biochemicals", "swe": "Biokemikalier"},
    20903: {"eng": "Bio Materials", "swe": "Biomaterial"},
    20904: {"eng": "Bioenergy", "swe": "Bioenergi"},
    20905: {"eng": "Pharmaceutical and Medical Biotechnology", "swe": "Läkemedel- och medicinsk processbioteknik"},
    20906: {"eng": "Biocatalysis and Enzyme Technology", "swe": "Biokatalys och enzymteknik"},
    20909: {"eng": "Food Biotechnology", "swe": "Livsmedelsbioteknik"},
    20999: {"eng": "Other Industrial Biotechnology", "swe": "Annan industriell bioteknik"},
    210: {"eng": "Nano-technology", "swe": "Nanoteknik"},
    21002: {"eng": "Nanotechnology for Electronic Applications", "swe": "Nanoteknisk elektronik"},
    21003: {"eng": "Nanotechnology for Material Science", "swe": "Nanoteknisk materialvetenskap"},
    21004: {"eng": "Nanotechnology for Energy Applications", "swe": "Nanotekniska energitillämpningar"},
    21005: {"eng": "Nanotechnology for/in Life Science and Medicine", "swe": "Nanotekniska livsvetenskaper och medicin"},
    21099: {"eng": "Other Nanotechnology", "swe": "Annan nanoteknik"},
    211: {"eng": "Other Engineering and Technologies", "swe": "Annan teknik"},
    21199: {"eng": "Other Engineering and Technologies", "swe": "Annan teknik"},
    3: {"eng": "Medical and Health Sciences", "swe": "Medicin och hälsovetenskap"},
    301: {"eng": "Basic Medicine", "swe": "Medicinska och farmaceutiska grundvetenskaper"},
    30101: {"eng": "Pharmaceutical Sciences", "swe": "Farmaceutiska vetenskaper"},
    30102: {"eng": "Pharmacology and Toxicology", "swe": "Farmakologi och toxikologi"},
    30103: {"eng": "Medicinal Chemistry", "swe": "Läkemedelskemi"},
    30104: {"eng": "Social and Clinical Pharmacy", "swe": "Samhällsfarmaci och klinisk farmaci"},
    30105: {"eng": "Neurosciences", "swe": "Neurovetenskaper"},
    30106: {"eng": "Physiology and Anatomy", "swe": "Fysiologi och anatomi"},
    30107: {"eng": "Medical Genetics and Genomics", "swe": "Medicinsk genetik och genomik"},
    30108: {"eng": "Cell and Molecular Biology", "swe": "Cell- och molekylärbiologi"},
    30109: {"eng": "Microbiology in the Medical Area", "swe": "Mikrobiologi inom det medicinska området"},
    30110: {"eng": "Immunology in the Medical Area", "swe": "Immunologi inom det medicinska området"},
    30111: {"eng": "Medical Life Sciences", "swe": "Medicinska biovetenskaper"},
    30112: {"eng": "Basic Cancer Research", "swe": "Basal cancerforskning"},
    30113: {"eng": "Medical Bioinformatics and Systems Biology", "swe": "Medicinsk bioinformatik och systembiologi"},
    30114: {"eng": "Evolution and Developmental Genetics", "swe": "Evolution och utvecklingsgenetik"},
    30115: {"eng": "Medical Epigenetics and Epigenomics", "swe": "Medicinsk epigenetik och epigenomik"},
    30116: {"eng": "Epidemiology", "swe": "Epidemiologi"},
    30117: {"eng": "Medical Informatics", "swe": "Medicinsk informatik"},
    30118: {"eng": "Medical Biostatistics", "swe": "Medicinsk biostatistik"},
    30199: {"eng": "Other Basic Medicine", "swe": "Andra medicinska och farmaceutiska grundvetenskaper"},
    302: {"eng": "Clinical Medicine", "swe": "Klinisk medicin"},
    30201: {"eng": "Anesthesiology and Intensive Care", "swe": "Anestesi och intensivvård"},
    30202: {"eng": "Hematology", "swe": "Hematologi"},
    30203: {"eng": "Cancer and Oncology", "swe": "Cancer och onkologi"},
    30204: {"eng": "Dermatology and Venereal Diseases", "swe": "Dermatologi och venereologi"},
    30205: {"eng": "Endocrinology and Diabetes", "swe": "Endokrinologi och diabetes"},
    30206: {"eng": "Cardiology and Cardiovascular Disease", "swe": "Kardiologi och kardiovaskulära sjukdomar"},
    30207: {"eng": "Neurology", "swe": "Neurologi"},
    30208: {"eng": "Radiology and Medical Imaging", "swe": "Radiologi och bildbehandling"},
    30209: {"eng": "Infectious Medicine", "swe": "Infektionsmedicin"},
    30211: {"eng": "Orthopaedics", "swe": "Ortopedi"},
    30212: {"eng": "Surgery", "swe": "Kirurgi"},
    30213: {"eng": "Gastroenterology and Hepatology", "swe": "Gastroenterologi och hepatologi"},
    30215: {"eng": "Psychiatry", "swe": "Psykiatri"},
    30216: {"eng": "Odontology", "swe": "Odontologi"},
    30217: {"eng": "Ophthalmology", "swe": "Oftalmologi"},
    30218: {"eng": "Oto-rhino-laryngology", "swe": "Oto-rhino-laryngologi"},
    30219: {"eng": "Respiratory Medicine and Allergy", "swe": "Lungmedicin och allergi"},
    30220: {"eng": "Gynaecology, Obstetrics and Reproductive Medicine", "swe": "Gynekologi, obstetrik och reproduktionsmedicin"},
    30221: {"eng": "Pediatrics", "swe": "Pediatrik"},
    30222: {"eng": "Geriatrics", "swe": "Geriatrik"},
    30223: {"eng": "Clinical Laboratory Medicine", "swe": "Klinisk laboratoriemedicin"},
    30224: {"eng": "General Medicine", "swe": "Allmänmedicin"},
    30225: {"eng": "Rheumatology", "swe": "Reumatologi"},
    30226: {"eng": "Autoimmunity and Inflammation", "swe": "Autoimmunitet och inflammation"},
    30227: {"eng": "Internal Medicine", "swe": "Internmedicin"},
    30228: {"eng": "Urology", "swe": "Urologi"},
    30229: {"eng": "Nephrology", "swe": "Njurmedicin"},
    30230: {"eng": "Childbirth and Maternity care", "swe": "Förlossnings- och mödravård"},
    30299: {"eng": "Other Clinical Medicine", "swe": "Annan klinisk medicin"},
    303: {"eng": "Health Sciences", "swe": "Hälsovetenskap"},
    30301: {"eng": "Health Care Service and Management, Health Policy and Services and Health Economy", "swe": "Hälso- och sjukvårdsorganisation, hälsopolitik och hälsoekonomi"},
    30303: {"eng": "Occupational Health and Environmental Health", "swe": "Arbetsmedicin och miljömedicin"},
    30304: {"eng": "Nutrition and Dietetics", "swe": "Näringslära och dietkunskap"},
    30305: {"eng": "Nursing", "swe": "Omvårdnad"},
    30306: {"eng": "Occupational Therapy", "swe": "Arbetsterapi"},
    30307: {"eng": "Physiotherapy", "swe": "Fysioterapi"},
    30308: {"eng": "Sport and Fitness Sciences", "swe": "Idrottsvetenskap och fitness"},
    30309: {"eng": "Drug Abuse and Addiction", "swe": "Beroendelära och missbruk"},
    30310: {"eng": "Medical Ethics", "swe": "Medicinsk etik"},
    30311: {"eng": "Public Health, Global Health and Social Medicine", "swe": "Folkhälsovetenskap, global hälsa och socialmedicin"},
    30312: {"eng": "Palliative Medicine and Palliative Care", "swe": "Palliativ medicin och palliativ vård"},
    30313: {"eng": "Oral Health", "swe": "Oral hälsa"},
    30314: {"eng": "Rehabilitation Medicine", "swe": "Rehabiliteringsmedicin"},
    30399: {"eng": "Other Health Sciences", "swe": "Annan hälsovetenskap"},
    304: {"eng": "Medical Biotechnology", "swe": "Medicinsk bioteknologi"},
    30401: {"eng": "Medical Biotechnology (Focus on Cell Biology (incl. Stem Cell Biology), Molecular Biology, Microbiology, Biochemistry or Biopharmacy)", "swe": "Medicinsk bioteknologi (Inriktn. mot cellbiologi (inkl. stamcellsbiologi), molekylärbiologi, mikrobiologi, biokemi eller biofarmaci)"},
    30402: {"eng": "Biomedical Laboratory Science/Technology", "swe": "Biomedicinsk laboratorievetenskap/teknologi"},
    30403: {"eng": "Biomaterials Science", "swe": "Biomaterialvetenskap"},
    30499: {"eng": "Other Medical Biotechnology", "swe": "Annan medicinsk bioteknologi"},
    305: {"eng": "Other Medical and Health Sciences", "swe": "Annan medicin och hälsovetenskap"},
    30501: {"eng": "Forensic Science", "swe": "Rättsmedicin"},
    30502: {"eng": "Gerontology, specialising in Medical and Health Sciences", "swe": "Gerontologi, medicinsk/hälsovetenskaplig inriktning"},
    30599: {"eng": "Other Medical and Health Sciences not elsewhere specified", "swe": "Övrig annan medicin och hälsovetenskap"},
    4: {"eng": "Agricultural and Veterinary sciences", "swe": "Lantbruksvetenskap och veterinärmedicin"},
    401: {"eng": "Agriculture, Forestry and Fisheries", "swe": "Jordbruk, skogsbruk och fiske"},
    40101: {"eng": "Agricultural Science", "swe": "Jordbruksvetenskap"},
    40102: {"eng": "Horticulture", "swe": "Trädgårdsvetenskap/hortikultur"},
    40103: {"eng": "Food Science", "swe": "Livsmedelsvetenskap"},
    40104: {"eng": "Forest Science", "swe": "Skogsvetenskap"},
    40105: {"eng": "Wood Science", "swe": "Trävetenskap"},
    40106: {"eng": "Soil Science", "swe": "Markvetenskap"},
    40107: {"eng": "Fish and Aquacultural Science", "swe": "Fisk- och akvakulturforskning"},
    402: {"eng": "Animal and Dairy Science", "swe": "Husdjursvetenskap"},
    40201: {"eng": "Animal and Dairy Science", "swe": "Husdjursvetenskap"},
    403: {"eng": "Veterinary Science", "swe": "Veterinärmedicin"},
    40301: {"eng": "Medical Bioscience", "swe": "Medicinsk biovetenskap"},
    40302: {"eng": "Pathobiology", "swe": "Patobiologi"},
    40303: {"eng": "Clinical Science", "swe": "Klinisk vetenskap"},
    40399: {"eng": "Other Veterinary Science", "swe": "Annan veterinärmedicin"},
    404: {"eng": "Agricultural Biotechnology", "swe": "Bioteknologi med applikationer på växter och djur"},
    40401: {"eng": "Plant Biotechnology", "swe": "Växtbioteknologi"},
    40402: {"eng": "Genetics and Breeding in Agricultural Sciences", "swe": "Genetik och förädling inom lantbruksvetenskap"},
    405: {"eng": "Other Agricultural Sciences", "swe": "Annan lantbruksvetenskap"},
    40502: {"eng": "Fish and Wildlife Management", "swe": "Vilt- och fiskeförvaltning"},
    40504: {"eng": "Environmental Sciences and Nature Conservation", "swe": "Miljö- och naturvårdsvetenskap"},
    40505: {"eng": "Landscape Architecture", "swe": "Landskapsarkitektur"},
    40506: {"eng": "Agricultural Economics and Management and Rural development", "swe": "Jordbruksekonomi och landsbygdsutveckling"},
    40507: {"eng": "Environmental Economics and Management", "swe": "Miljöekonomi och förvaltning"},
    40599: {"eng": "Other Agricultural Sciences not elsewhere specified", "swe": "Övrig annan lantbruksvetenskap"},
    5: {"eng": "Social Sciences", "swe": "Samhällsvetenskap"},
    501: {"eng": "Psychology", "swe": "Psykologi"},
    50101: {"eng": "Psychology (Excluding Applied Psychology)", "swe": "Psykologi (Exklusive tillämpad psykologi)"},
    50102: {"eng": "Applied Psychology", "swe": "Tillämpad psykologi"},
    502: {"eng": "Economics and Business", "swe": "Ekonomi och näringsliv"},
    50201: {"eng": "Economics", "swe": "Nationalekonomi"},
    50202: {"eng": "Business Administration", "swe": "Företagsekonomi"},
    50203: {"eng": "Economic History", "swe": "Ekonomisk historia"},
    503: {"eng": "Educational Sciences", "swe": "Utbildningsvetenskap"},
    50301: {"eng": "Pedagogy", "swe": "Pedagogik"},
    50302: {"eng": "Didactics", "swe": "Didaktik"},
    50304: {"eng": "Educational Work", "swe": "Pedagogiskt arbete"},
    50399: {"eng": "Other Educational Sciences", "swe": "Annan utbildningsvetenskaplig forskning"},
    504: {"eng": "Sociology", "swe": "Sociologi"},
    50401: {"eng": "Sociology (Excluding Social Work, Social Anthropology, Demography and Criminology)", "swe": "Sociologi (Exklusive socialt arbete, socialantropologi, demografi och kriminologi)"},
    50402: {"eng": "Social Work", "swe": "Socialt arbete"},
    50404: {"eng": "Social Anthropology", "swe": "Socialantropologi"},
    50405: {"eng": "Demography", "swe": "Demografi"},
    50406: {"eng": "Criminology", "swe": "Kriminologi"},
    505: {"eng": "Law", "swe": "Juridik"},
    50501: {"eng": "Law", "swe": "Juridik"},
    50503: {"eng": "Other Legal Research", "swe": "Annan rättsvetenskaplig forskning"},
    506: {"eng": "Political Science", "swe": "Statsvetenskap"},
    50601: {"eng": "Political Science (Excluding Peace and Conflict Studies)", "swe": "Statsvetenskap (Exklusive freds- och konfliktforskning)"},
    50604: {"eng": "Peace and Conflict Studies", "swe": "Freds- och konfliktforskning"},
    507: {"eng": "Social and Economic Geography", "swe": "Social och ekonomisk geografi"},
    50701: {"eng": "Human Geography", "swe": "Kulturgeografi"},
    50702: {"eng": "Economic Geography", "swe": "Ekonomisk geografi"},
    50703: {"eng": "Other Geographic Studies", "swe": "Andra geografiska studier"},
    508: {"eng": "Media and Communications", "swe": "Medie-, kommunikations-, och informationsvetenskaper"},
    50801: {"eng": "Media and Communication Studies", "swe": "Medie- och kommunikationsvetenskap"},
    50804: {"eng": "Information Systems, Social aspects", "swe": "Systemvetenskap, informationssystem och informatik med samhällsvetenskaplig inriktning"},
    50805: {"eng": "Information Studies", "swe": "Biblioteks-och informationsvetenskap"},
    509: {"eng": "Other Social Sciences", "swe": "Annan samhällsvetenskap"},
    50902: {"eng": "Gender Studies", "swe": "Genusstudier"},
    50903: {"eng": "Work Sciences", "swe": "Arbetslivsstudier"},
    50904: {"eng": "International Migration and Ethnic Relations", "swe": "Internationell migration och etniska relationer (IMER)"},
    50905: {"eng": "Public Administration Studies", "swe": "Studier av offentlig förvaltning"},
    50906: {"eng": "Development Studies", "swe": "Utvecklingsstudier"},
    50907: {"eng": "Statistics in Social Sciences", "swe": "Statistik inom samhällsvetenskap"},
    50908: {"eng": "Health and Diet Studies in Social Sciences", "swe": "Samhällsvetenskapliga hälso- och koststudier"},
    50909: {"eng": "Environmental Studies in Social Sciences", "swe": "Miljövetenskapliga studier inom samhällsvetenskap"},
    50910: {"eng": "Child and Youth Studies", "swe": "Barn- och ungdomsvetenskap"},
    50911: {"eng": "War, Crisis, and Security Studies", "swe": "Krigs-, kris-, säkerhetsvetenskaper"},
    50912: {"eng": "Science and Technology Studies", "swe": "Teknik och samhälle"},
    50999: {"eng": "Other Social Sciences not elsewhere specified", "swe": "Övrig annan samhällsvetenskap"},
    6: {"eng": "Humanities and the Arts", "swe": "Humaniora och konst"},
    601: {"eng": "History and Archaeology", "swe": "Historia och arkeologi"},
    60101: {"eng": "History", "swe": "Historia"},
    60102: {"eng": "Technology and Environmental History", "swe": "Teknik- och miljöhistoria"},
    60103: {"eng": "Archaeology", "swe": "Arkeologi"},
    60104: {"eng": "History of Science and Ideas", "swe": "Idé- och lärdomshistoria"},
    60105: {"eng": "Classical Archaeology and Ancient History", "swe": "Antikvetenskap"},
    602: {"eng": "Languages and Literature", "swe": "Språk och litteratur"},
    60201: {"eng": "Comparative Language Studies and Linguistics", "swe": "Jämförande språkvetenskap och allmän lingvistik"},
    60202: {"eng": "Studies of Specific Languages", "swe": "Studier av enskilda språk"},
    60203: {"eng": "General Literary studies", "swe": "Litteraturvetenskap"},
    60204: {"eng": "Studies of Specific Literatures", "swe": "Litteraturstudier"},
    60205: {"eng": "Philology", "swe": "Filologi"},
    60206: {"eng": "Translation Studies", "swe": "Översättningsvetenskap"},
    60207: {"eng": "Rhetoric", "swe": "Retorik"},
    603: {"eng": "Philosophy, Ethics and Religion", "swe": "Filosofi, etik och religion"},
    60301: {"eng": "Philosophy", "swe": "Filosofi"},
    60302: {"eng": "Ethics", "swe": "Etik"},
    60303: {"eng": "Religious Studies", "swe": "Religionsvetenskap"},
    60304: {"eng": "History of Religions", "swe": "Religionshistoria"},
    60306: {"eng": "Aesthetics", "swe": "Estetik"},
    604: {"eng": "Arts", "swe": "Konst"},
    60407: {"eng": "Art History", "swe": "Konstvetenskap"},
    60408: {"eng": "Musicology", "swe": "Musikvetenskap"},
    60409: {"eng": "Performing Art Studies", "swe": "Teatervetenskap"},
    60410: {"eng": "Film Studies", "swe": "Filmvetenskap"},
    60411: {"eng": "Visual Arts", "swe": "Fri Konst"},
    60412: {"eng": "Music", "swe": "Musik"},
    60413: {"eng": "Literary Composition", "swe": "Litterär gestaltning"},
    60414: {"eng": "Performing Arts", "swe": "Scenkonst"},
    60415: {"eng": "Architecture", "swe": "Arkitektur"},
    60416: {"eng": "Design", "swe": "Design"},
    60417: {"eng": "Film", "swe": "Film"},
    60418: {"eng": "Crafts", "swe": "Konsthantverk"},
    60419: {"eng": "Photography", "swe": "Fotografi"},
    605: {"eng": "Other Humanities", "swe": "Annan humaniora och konst"},
    60502: {"eng": "Cultural Studies", "swe": "Kulturstudier"},
    60503: {"eng": "Ethnology", "swe": "Etnologi"},
    60504: {"eng": "Interdisciplinary Studies in Humanities and Arts", "swe": "Tvärdisciplinära studier i humaniora och konst"},
    60599: {"eng": "Other Humanities not elsewhere specified", "swe": "Övrig annan humaniora"},
}

SSIF_RETIRED_CODES: dict[int, dict[str, Any]] = {
    10209: {
        "eng": "Computer Vision and Robotics (Autonomous Systems)",
        "swe": "Datorseende och robotik (autonoma system)",
        "retired": True,
        "replaced_by": [10207, 20201, 20208],
    },
    10306: {
        "eng": "Acoustics",
        "swe": "Akustik",
        "retired": True,
        "replaced_by": [10399, 20301],
    },
    10602: {
        "eng": "Biochemistry and Molecular Biology",
        "swe": "Biokemi och molekylärbiologi",
        "retired": True,
        "replaced_by": [10408, 10616],
    },
    10603: {
        "eng": "Pharmaceutical Sciences",
        "swe": "Farmaceutiska vetenskaper",
        "retired": True,
        "replaced_by": [30101],
    },
    20108: {
        "eng": "Municipal Engineering",
        "swe": "Kommunalteknik",
        "retired": True,
        "replaced_by": [20104, 20107],
    },
    20303: {
        "eng": "Machine Design",
        "swe": "Maskinkonstruktion",
        "retired": True,
        "replaced_by": [20307, 20309, 20399],
    },
    20308: {
        "eng": "Wood Technology",
        "swe": "Träteknologi",
        "retired": True,
        "replaced_by": [20503, 40105],
    },
    20401: {
        "eng": "Chemical Process Engineering",
        "swe": "Kemisk processteknik",
        "retired": True,
        "replaced_by": [20405, 20406, 20499],
    },
    20404: {
        "eng": "Corrosion Engineering",
        "swe": "Korrosionsteknik",
        "retired": True,
        "replaced_by": [20402],
    },
    20701: {
        "eng": "Environmental and Conservation Sciences",
        "swe": "Miljö- och naturvårdsvetenskap",
        "retired": True,
        "replaced_by": [10502, 20707, 40504],
    },
    20706: {
        "eng": "Geotechnical Engineering and Engineering Geology",
        "swe": "Geoteknik och teknisk geologi",
        "retired": True,
        "replaced_by": [20106],
    },
    20907: {
        "eng": "Biomaterials",
        "swe": "Biomaterial",
        "retired": True,
        "replaced_by": [20903, 30403],
    },
    20908: {
        "eng": "Bionanotechnology",
        "swe": "Bionanoteknik",
        "retired": True,
        "replaced_by": [21005, 20999],
    },
    21001: {
        "eng": "Nano-technology",
        "swe": "Nanoteknik",
        "retired": True,
        "replaced_by": [210, 21002, 21003, 21004, 21005, 21099],
    },
    30210: {
        "eng": "Otorhinolaryngology",
        "swe": "Oto-rhino-laryngologi",
        "retired": True,
        "replaced_by": [30218],
    },
    30214: {
        "eng": "Obstetrics, Gynecology and Reproductive Medicine",
        "swe": "Obstetrik, gynekologi och reproduktionsmedicin",
        "retired": True,
        "replaced_by": [30220],
    },
    30302: {
        "eng": "Social Medicine",
        "swe": "Socialmedicin",
        "retired": True,
        "replaced_by": [30311],
    },
    40501: {
        "eng": "Agricultural Economics and Management",
        "swe": "Jordbruksekonomi och förvaltning",
        "retired": True,
        "replaced_by": [40506],
    },
    40503: {
        "eng": "Rural Development",
        "swe": "Landsbygdsutveckling",
        "retired": True,
        "replaced_by": [40506],
    },
    50303: {
        "eng": "Subject Didactics",
        "swe": "Ämnesdidaktik",
        "retired": True,
        "replaced_by": [50302],
    },
    50403: {
        "eng": "Social Psychology",
        "swe": "Socialpsykologi",
        "retired": True,
        "replaced_by": [50101, 50401],
    },
    50502: {
        "eng": "Criminology",
        "swe": "Kriminologi",
        "retired": True,
        "replaced_by": [50406],
    },
    50602: {
        "eng": "Public Administration Studies",
        "swe": "Studier av offentlig förvaltning",
        "retired": True,
        "replaced_by": [50905],
    },
    50603: {
        "eng": "International Relations",
        "swe": "Internationella relationer",
        "retired": True,
        "replaced_by": [50601, 50604],
    },
    50802: {
        "eng": "Journalism",
        "swe": "Journalistik",
        "retired": True,
        "replaced_by": [50801],
    },
    50803: {
        "eng": "Information Systems, Social aspects",
        "swe": "Systemvetenskap, informationssystem och informatik med samhällsvetenskaplig inriktning",
        "retired": True,
        "replaced_by": [50804],
    },
    50901: {
        "eng": "Gender Studies",
        "swe": "Genusstudier",
        "retired": True,
        "replaced_by": [50902],
    },
    60305: {
        "eng": "Ethics",
        "swe": "Etik",
        "retired": True,
        "replaced_by": [60302],
    },
    60401: {
        "eng": "Art History",
        "swe": "Konstvetenskap",
        "retired": True,
        "replaced_by": [60407],
    },
    60402: {
        "eng": "Musicology",
        "swe": "Musikvetenskap",
        "retired": True,
        "replaced_by": [60408],
    },
    60403: {
        "eng": "Performing Art Studies",
        "swe": "Teatervetenskap",
        "retired": True,
        "replaced_by": [60409],
    },
    60404: {
        "eng": "Film Studies",
        "swe": "Filmvetenskap",
        "retired": True,
        "replaced_by": [60410],
    },
    60405: {
        "eng": "Architecture",
        "swe": "Arkitektur",
        "retired": True,
        "replaced_by": [60415],
    },
    60406: {
        "eng": "Design",
        "swe": "Design",
        "retired": True,
        "replaced_by": [60416],
    },
    60501: {
        "eng": "Cultural Studies",
        "swe": "Kulturstudier",
        "retired": True,
        "replaced_by": [60502],
    },
}

DIVA_LABEL_ALIASES: dict[str, int] = {
    "mathematics": 101,
    "nanotechnology": 210,
    "nano technology": 210,
    "other medical sciences": 305,
    "radiology nuclear medicine and medical imaging": 30208,
    "computer vision and learning systems": 20208,
    "teknik och teknologier": 2,
}

SSIF_CROSS_REFERENCES: dict[int, set[int]] = {
    10106: {30118, 50907},
    30118: {10106},
    50907: {10106},
    10202: {50804},
    10204: {50804},
    50804: {10202, 10204},
    10203: {10610, 30113},
    10610: {10203, 30113},
    30113: {10203, 10610},
    10207: {20208},
    20208: {10207},
    10405: {30103},
    30103: {10405},
    10502: {40504, 50909},
    40504: {10502, 50909},
    50909: {10502, 40504},
    10504: {20106},
    20106: {10504},
    10505: {20703},
    20703: {10505},
}

SSIF_SCOPE_NOTES: dict[int, dict[str, list[str]]] = {
    10301: {
        "eng": ["Particle and Field Physics", "Astroparticle Physics", "Nuclear Physics", "Accelerator Physics"],
        "swe": ["fält- och partikelfysik", "astropartikelfysik", "kärnfysik", "acceleratorfysik"],
    },
    10302: {
        "eng": ["Chemical Physics", "Quantum Optics"],
        "swe": ["kemisk fysik", "kvantoptik"],
    },
    10304: {
        "eng": ["Materials Physics", "Nano Physics"],
        "swe": ["materialfysik", "nanofysik"],
    },
    10402: {
        "eng": ["Surface- and Colloid Chemistry"],
        "swe": ["yt- och kolloidkemi"],
    },
    10405: {
        "eng": ["Medicinal Chemistry"],
        "swe": ["läkemedelskemi"],
    },
    10407: {
        "eng": ["Computational Chemistry"],
        "swe": ["beräkningskemi"],
    },
    10599: {
        "eng": ["Geographical Information Science"],
        "swe": ["geografisk informationsvetenskap"],
    },
}


def _norm_label(text: str, strip_parens: bool = True) -> str:
    s = text.strip().lower()
    if strip_parens:
        s = re.sub(r"\s*\([^)]*\)", "", s)
    s = re.sub(r"[\-\u2010-\u2015\u2212]", "", s)
    s = re.sub(r"[,/]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\bsystems\b", "system", s)
    return s


def build_label_lookup() -> dict[str, int]:
    lookup: dict[str, int] = {}
    for code, langs in SSIF_CODE_TO_STRINGS.items():
        for lang_key in ("eng", "swe"):
            label = langs.get(lang_key)
            if label:
                lookup[_norm_label(label, strip_parens=False)] = code
                lookup[_norm_label(label, strip_parens=True)] = code
    for alias, code in DIVA_LABEL_ALIASES.items():
        lookup[_norm_label(alias, strip_parens=False)] = code
        lookup[_norm_label(alias, strip_parens=True)] = code
    for code, info in SSIF_RETIRED_CODES.items():
        for lang_key in ("eng", "swe"):
            label = info.get(lang_key)
            if label:
                k_full = _norm_label(label, strip_parens=False)
                k_stripped = _norm_label(label, strip_parens=True)
                lookup.setdefault(k_full, code)
                lookup.setdefault(k_stripped, code)
    return lookup


def build_all_candidates_lookup() -> dict[str, list[int]]:
    cand: dict[str, list[int]] = {}
    for source in (SSIF_CODE_TO_STRINGS, SSIF_RETIRED_CODES):
        for code, info in source.items():
            for lang_key in ("eng", "swe"):
                label = info.get(lang_key)
                if label:
                    for k in (_norm_label(label, strip_parens=False), _norm_label(label, strip_parens=True)):
                        lst = cand.setdefault(k, [])
                        if code not in lst:
                            lst.append(code)
    for alias, code in DIVA_LABEL_ALIASES.items():
        for k in (_norm_label(alias, strip_parens=False), _norm_label(alias, strip_parens=True)):
            lst = cand.setdefault(k, [])
            if code not in lst:
                lst.insert(0, code)
    return cand


LABEL_TO_CODE = build_label_lookup()
LABEL_TO_ALL_CODES = build_all_candidates_lookup()


def _flatten_subject_items(raw_val: Any) -> list[str]:
    if raw_val is None:
        return []
    if isinstance(raw_val, (int, float)):
        return [str(int(raw_val))]
    if isinstance(raw_val, str):
        s = raw_val.strip()
        if not s:
            return []
        if re.fullmatch(r"\s*\d{1,5}(?:\s*[,;\n]+\s*\d{1,5})+\s*", s):
            return [p.strip() for p in re.split(r"[,;\n]+", s) if p.strip()]
        if ";" in s or "\n" in s:
            return [p.strip() for p in re.split(r"[;\n]+", s) if p.strip()]
        return [s]
    if isinstance(raw_val, list):
        out: list[str] = []
        for item in raw_val:
            out.extend(_flatten_subject_items(item))
        return out
    if isinstance(raw_val, dict):
        if "code" in raw_val and raw_val["code"]:
            return [str(raw_val["code"]).strip()]
        for k in ("eng", "en", "English", "swe", "sv", "Swedish", "label", "name", "value"):
            if k in raw_val and raw_val[k]:
                return _flatten_subject_items(raw_val[k])
        out = []
        for v in raw_val.values():
            out.extend(_flatten_subject_items(v))
        return out
    return [str(raw_val).strip()]


def extract_author_ssif_inputs(rec: dict[str, Any]) -> tuple[list[str], list[str], str]:
    if "National Subject Categories" in rec and rec["National Subject Categories"] is not None:
        nsc = rec["National Subject Categories"]
        if isinstance(nsc, dict) and any(k in nsc for k in ("eng", "en", "swe", "sv")):
            eng_part = _flatten_subject_items(nsc.get("eng") or nsc.get("en"))
            swe_part = _flatten_subject_items(nsc.get("swe") or nsc.get("sv"))
            if eng_part:
                return eng_part, swe_part, "National Subject Categories"
            return swe_part, [], "National Subject Categories"
        items = _flatten_subject_items(nsc)
        return items, [], "National Subject Categories"

    hsv_eng = _flatten_subject_items(rec.get("hsv_eng"))
    hsv_swe = _flatten_subject_items(rec.get("hsv_swe"))
    if hsv_eng or hsv_swe:
        return hsv_eng, hsv_swe, "hsv_eng"

    return [], [], "none"


def map_diva_ssif_labels(
    primary_labels: list[str] | None,
    fallback_swe_labels: list[str] | None = None,
) -> tuple[list[int], list[str], list[str]]:
    codes: list[int] = []
    unmatched: list[str] = []
    swe_fallbacks: list[str] = []

    eng_list = [str(x).strip() for x in (primary_labels or []) if x and str(x).strip()]
    swe_list = [str(x).strip() for x in (fallback_swe_labels or []) if x and str(x).strip()]

    for idx, s in enumerate(eng_list):
        m = re.match(r"^(\d{1,5})\b", s) or re.search(r"\((\d{1,5})\)\s*$", s)
        if m:
            codes.append(int(m.group(1)))
            continue
        code = LABEL_TO_CODE.get(_norm_label(s, strip_parens=False)) or LABEL_TO_CODE.get(
            _norm_label(s, strip_parens=True)
        )
        if code is not None:
            codes.append(code)
            continue

        resolved = False
        if idx < len(swe_list):
            swe_s = swe_list[idx]
            swe_code = LABEL_TO_CODE.get(_norm_label(swe_s, strip_parens=False)) or LABEL_TO_CODE.get(
                _norm_label(swe_s, strip_parens=True)
            )
            if swe_code is not None:
                codes.append(swe_code)
                swe_fallbacks.append(f"{s} -> {swe_s} ({swe_code})")
                resolved = True

        if not resolved:
            unmatched.append(s)

    if swe_list and (unmatched or not eng_list):
        still_unmatched: list[str] = []
        swe_codes_available: list[tuple[str, int]] = []
        for swe_s in swe_list:
            m = re.match(r"^(\d{1,5})\b", swe_s) or re.search(r"\((\d{1,5})\)\s*$", swe_s)
            if m:
                swe_codes_available.append((swe_s, int(m.group(1))))
            else:
                c = LABEL_TO_CODE.get(_norm_label(swe_s, strip_parens=False)) or LABEL_TO_CODE.get(
                    _norm_label(swe_s, strip_parens=True)
                )
                if c is not None:
                    swe_codes_available.append((swe_s, c))

        if not eng_list:
            for swe_s, c in swe_codes_available:
                codes.append(c)
                swe_fallbacks.append(f"<empty primary> -> {swe_s} ({c})")
        else:
            existing_set = set(codes)
            unmapped_swe = [(swe_s, c) for swe_s, c in swe_codes_available if c not in existing_set]
            for s in unmatched:
                if len(unmapped_swe) == 1:
                    swe_s, c = unmapped_swe.pop(0)
                    codes.append(c)
                    existing_set.add(c)
                    swe_fallbacks.append(f"{s} -> {swe_s} ({c})")
                else:
                    still_unmatched.append(s)
            for swe_s, c in unmapped_swe:
                if c not in existing_set:
                    codes.append(c)
                    existing_set.add(c)
                    swe_fallbacks.append(f"<extra swe> -> {swe_s} ({c})")
            unmatched = still_unmatched

    present_l3 = {c for c in codes if 100 <= c < 1000}
    if present_l3:
        reconciled: list[int] = []
        for s in eng_list:
            c = LABEL_TO_CODE.get(_norm_label(s, strip_parens=False)) or LABEL_TO_CODE.get(
                _norm_label(s, strip_parens=True)
            )
            if c is not None and c >= 10000 and (c // 100) not in present_l3:
                cands = (
                    LABEL_TO_ALL_CODES.get(_norm_label(s, strip_parens=False))
                    or LABEL_TO_ALL_CODES.get(_norm_label(s, strip_parens=True))
                    or []
                )
                alt = next((cand_c for cand_c in cands if cand_c >= 10000 and (cand_c // 100) in present_l3), None)
                if alt is not None:
                    reconciled.append(alt)
                    continue
        if reconciled:
            codes = [
                c
                for c in codes
                if not (
                    c >= 10000
                    and (c // 100) not in present_l3
                    and any(
                        alt in (LABEL_TO_ALL_CODES.get(_norm_label(SSIF_CODE_TO_STRINGS.get(c, {}).get("eng", "")), []))
                        for alt in reconciled
                    )
                )
            ] + reconciled

    return sorted(set(codes)), unmatched, swe_fallbacks


def load_records(path: Path) -> list[dict[str, Any]]:
    raw = path.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    idx, n = 0, len(raw)
    records: list[dict[str, Any]] = []
    while idx < n:
        while idx < n and raw[idx].isspace():
            idx += 1
        if idx >= n:
            break
        obj, idx = decoder.raw_decode(raw, idx)
        if isinstance(obj, list):
            records.extend(obj)
        elif isinstance(obj, dict):
            records.append(obj)
    return records


def extract_record_id(rec: dict[str, Any]) -> str:
    for key in ("divaID", "id", "ID", "pid", "PID", "fordivaID", "uuid"):
        if rec.get(key):
            return str(rec[key]).strip()
    return "<unknown>"


def extract_title(rec: dict[str, Any]) -> str:
    title_obj = rec.get("Title") if "Title" in rec else rec.get("title")
    if isinstance(title_obj, dict):
        main_t = (
            title_obj.get("Main title")
            or title_obj.get("main_title")
            or title_obj.get("eng")
            or title_obj.get("en")
            or ""
        ).strip()
        sub_t = (title_obj.get("Subtitle") or title_obj.get("subtitle") or "").strip()
        return f"{main_t}: {sub_t}" if (main_t and sub_t) else main_t
    if isinstance(title_obj, str):
        return title_obj.strip()
    return ""


def extract_abstract(rec: dict[str, Any], prefer_lang: str = "eng") -> str:
    for field in ("abstracts", "Abstracts", "abstract", "Abstract"):
        abstracts = rec.get(field)
        if isinstance(abstracts, dict):
            if abstracts.get(prefer_lang):
                return str(abstracts[prefer_lang]).strip()
            for val in abstracts.values():
                if val:
                    return str(val).strip()
        if isinstance(abstracts, str) and abstracts.strip():
            return abstracts.strip()
    if rec.get(prefer_lang):
        return str(rec[prefer_lang]).strip()
    return ""


def extract_keywords(rec: dict[str, Any], prefer_lang: str = "eng") -> str:
    for field in ("keywords", "Keywords"):
        kw = rec.get(field)
        if isinstance(kw, dict):
            if kw.get(prefer_lang):
                val = kw[prefer_lang]
                return ", ".join(str(x).strip() for x in val) if isinstance(val, list) else str(val).strip()
            for val in kw.values():
                if val:
                    return ", ".join(str(x).strip() for x in val) if isinstance(val, list) else str(val).strip()
        if isinstance(kw, list):
            return ", ".join(str(x).strip() for x in kw if x)
        if isinstance(kw, str) and kw.strip():
            return kw.strip()
    return ""


def query_swepub_classify(
    title: str,
    abstract: str,
    keywords: str,
    level: int = 5,
    classes: int = 5,
    timeout: float = 30.0,
) -> dict[str, Any]:
    payload = {
        "title": title,
        "abstract": abstract,
        "keywords": keywords,
        "level": level,
        "classes": classes,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        API_URL,
        data=data,
        headers={
            "accept": "application/json",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return {"status": f"http_error_{e.code}", "error": body, "suggestions": []}
    except urllib.error.URLError as e:
        return {"status": "url_error", "error": str(e.reason), "suggestions": []}


def build_liu_text(title: str, abstract: str, keywords: str) -> str:
    cleaned_abs = re.sub(r"<[^>]+>", " ", abstract or "")
    cleaned_abs = re.sub(r"\s+", " ", cleaned_abs).strip()
    parts = [p.strip() for p in (title, keywords, cleaned_abs) if p and p.strip()]
    return "\n\n".join(parts)


def query_liu_classifier(
    title: str,
    abstract: str,
    keywords: str,
    issn: str = "",
    timeout: float = 30.0,
) -> dict[str, Any]:
    text = build_liu_text(title, abstract, keywords)
    if not text:
        return {"status": "empty_input", "subjects": []}
    query_str = urllib.parse.urlencode({"issn": issn})
    url = f"{LIU_CLASSIFIER_URL}?{query_str}"
    body = f"text={urllib.parse.quote(text, safe='')}".encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
            if isinstance(parsed, dict):
                parsed.setdefault("status", "ok")
                return parsed
            return {"status": "unexpected_json", "subjects": []}
    except urllib.error.HTTPError as e:
        body_err = e.read().decode("utf-8", errors="replace")
        return {"status": f"http_error_{e.code}", "error": body_err, "subjects": []}
    except urllib.error.URLError as e:
        return {"status": "url_error", "error": str(e.reason), "subjects": []}
    except json.JSONDecodeError:
        return {"status": "json_decode_error", "subjects": []}


def _parse_comma_float(val: Any) -> float:
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(str(val).strip().replace(",", "."))
    except ValueError:
        return 0.0


def parse_liu_scores(resp: dict[str, Any], level: int = 5) -> dict[int, float]:
    scores: dict[int, float] = {}
    for subj in resp.get("subjects") or []:
        if not isinstance(subj, dict) or subj.get("code") is None:
            continue
        digits = re.sub(r"\D", "", str(subj["code"]))
        if not digits:
            continue
        code_int = int(digits)
        sc = _parse_comma_float(subj.get("score"))
        mapped = codes_at_level([code_int], level) if level in (3, 5) else {code_int}
        for c in mapped:
            if c not in scores or sc > scores[c]:
                scores[c] = sc
    return dict(sorted(scores.items(), key=lambda kv: (-kv[1], kv[0])))


def codes_at_level(codes: list[int], level: int) -> set[int]:
    result: set[int] = set()
    for c in codes:
        s = str(c)
        if len(s) == level:
            result.add(c)
        elif len(s) > level:
            result.add(int(s[:level]))
    return result


def fmt_code(code: int) -> str:
    if code in SSIF_CODE_TO_STRINGS:
        return f"{code} ({SSIF_CODE_TO_STRINGS[code]['eng']})"
    if code in SSIF_RETIRED_CODES:
        return f"{code} ({SSIF_RETIRED_CODES[code]['eng']} [RETIRED])"
    return f"{code} (Unknown)"


def detect_retired_codes(codes: set[int] | list[int]) -> list[dict[str, Any]]:
    flagged: list[dict[str, Any]] = []
    for c in sorted(set(codes)):
        if c in SSIF_RETIRED_CODES:
            info = SSIF_RETIRED_CODES[c]
            flagged.append(
                {
                    "code": c,
                    "eng": info["eng"],
                    "swe": info["swe"],
                    "retired": True,
                    "replaced_by": info["replaced_by"],
                }
            )
    return flagged


def find_xref_matches(gold_5: set[int], pred_5: set[int]) -> list[tuple[int, int]]:
    matches: list[tuple[int, int]] = []
    for g in sorted(gold_5):
        xrefs = SSIF_CROSS_REFERENCES.get(g, set())
        for p in sorted(pred_5 - gold_5):
            if p in xrefs:
                matches.append((g, p))
    return matches


def compare_record(
    rec: dict[str, Any],
    classes: int = 5,
    delay: float = 0.0,
    liu_issn: str = "",
) -> dict[str, Any]:
    record_id = extract_record_id(rec)
    title = extract_title(rec)
    abstract = extract_abstract(rec, prefer_lang="eng")
    keywords = extract_keywords(rec, prefer_lang="eng")
    primary_labels, fallback_swe_labels, source_field = extract_author_ssif_inputs(rec)

    gold_all_codes, unmatched_labels, swe_fallbacks = map_diva_ssif_labels(
        primary_labels, fallback_swe_labels
    )
    gold_5 = codes_at_level(gold_all_codes, 5)
    gold_3 = codes_at_level(gold_all_codes, 3)
    gold_1 = codes_at_level(gold_all_codes, 1)

    resp_5 = query_swepub_classify(title, abstract, keywords, level=5, classes=classes)
    if delay > 0:
        time.sleep(delay)
    resp_3 = query_swepub_classify(title, abstract, keywords, level=3, classes=classes)
    if delay > 0:
        time.sleep(delay)
    resp_liu = query_liu_classifier(title, abstract, keywords, issn=liu_issn)

    sugg_5 = resp_5.get("suggestions") or []
    sugg_3 = resp_3.get("suggestions") or []

    pred_5 = {int(s["code"]): float(s.get("_score", 0.0)) for s in sugg_5 if s.get("code")}
    pred_3_direct = {int(s["code"]): float(s.get("_score", 0.0)) for s in sugg_3 if s.get("code")}

    liu_5 = parse_liu_scores(resp_liu, level=5)
    liu_3 = parse_liu_scores(resp_liu, level=3)

    pred_3_from_5: set[int] = set()
    for s in sugg_5:
        broader = s.get("broader")
        if isinstance(broader, dict) and broader.get("code"):
            pred_3_from_5.add(int(broader["code"]))

    xref_5 = find_xref_matches(gold_5, set(pred_5.keys()))
    retired_author = detect_retired_codes(gold_all_codes)
    retired_api = detect_retired_codes(set(pred_5.keys()) | set(pred_3_direct.keys()) | set(liu_5.keys()))
    scope_hints = {
        c: SSIF_SCOPE_NOTES[c]["eng"]
        for c in sorted(set(pred_5.keys()) | set(liu_5.keys()) | gold_5)
        if c in SSIF_SCOPE_NOTES
    }

    return {
        "divaID": record_id,
        "title": title,
        "source_field": source_field,
        "author_ssif_raw": primary_labels,
        "hsv_eng": rec.get("hsv_eng") or [],
        "hsv_swe": rec.get("hsv_swe") or [],
        "swe_fallbacks": swe_fallbacks,
        "unmatched_labels": unmatched_labels,
        "retired_author": retired_author,
        "retired_api": retired_api,
        "gold_1": sorted(gold_1),
        "gold_3": sorted(gold_3),
        "gold_5": sorted(gold_5),
        "api_status_5": resp_5.get("status"),
        "api_status_3": resp_3.get("status"),
        "liu_status": resp_liu.get("status"),
        "pred_5": pred_5,
        "pred_3_direct": pred_3_direct,
        "pred_3_from_5": sorted(pred_3_from_5),
        "liu_5": liu_5,
        "liu_3": liu_3,
        "overlap_5": sorted(gold_5 & set(pred_5.keys())),
        "missing_5": sorted(gold_5 - set(pred_5.keys())),
        "extra_5": sorted(set(pred_5.keys()) - gold_5),
        "liu_overlap_5": sorted(gold_5 & set(liu_5.keys())),
        "liu_missing_5": sorted(gold_5 - set(liu_5.keys())),
        "liu_extra_5": sorted(set(liu_5.keys()) - gold_5),
        "swepub_liu_overlap_5": sorted(set(pred_5.keys()) & set(liu_5.keys())),
        "xref_5": xref_5,
        "scope_hints": scope_hints,
        "overlap_3": sorted(gold_3 & set(pred_3_direct.keys())),
        "missing_3": sorted(gold_3 - set(pred_3_direct.keys())),
        "extra_3": sorted(set(pred_3_direct.keys()) - gold_3),
        "liu_overlap_3": sorted(gold_3 & set(liu_3.keys())),
        "liu_missing_3": sorted(gold_3 - set(liu_3.keys())),
        "liu_extra_3": sorted(set(liu_3.keys()) - gold_3),
        "swepub_liu_overlap_3": sorted(set(pred_3_direct.keys()) & set(liu_3.keys())),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Compare author SSIF assignments in DiVA JSON (`hsv_eng`/`hsv_swe`) or "
            "fordiva JSON (`National Subject Categories`) against Swepub Classify and LiU classifiers."
        )
    )
    parser.add_argument("json_file", type=Path, help="Input JSON file (e.g., t_112.json or fordiva.json)")
    parser.add_argument("--classes", type=int, default=5, help="Max Swepub suggestions (default: 5)")
    parser.add_argument("--delay", type=float, default=0.2, help="Delay in seconds between requests (default: 0.2)")
    parser.add_argument("--liu-issn", type=str, default="", help="Optional ISSN for LiU classifier")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional path to write JSON results")
    args = parser.parse_args()

    records = load_records(args.json_file)
    print(f"Loaded {len(records)} record(s) from {args.json_file}\n")

    results: list[dict[str, Any]] = []
    tot_tp5 = tot_fp5 = tot_fn5 = 0
    tot_tp3 = tot_fp3 = tot_fn3 = 0
    tot_liu_tp5 = tot_liu_fp5 = tot_liu_fn5 = 0
    tot_liu_tp3 = tot_liu_fp3 = tot_liu_fn3 = 0
    tot_xref5 = 0

    for idx, rec in enumerate(records):
        if idx > 0 and args.delay > 0:
            time.sleep(args.delay)
        res = compare_record(rec, classes=args.classes, delay=args.delay, liu_issn=args.liu_issn)
        results.append(res)

        tot_tp5 += len(res["overlap_5"])
        tot_fp5 += len(res["extra_5"])
        tot_fn5 += len(res["missing_5"])
        tot_xref5 += len(res["xref_5"])

        tot_tp3 += len(res["overlap_3"])
        tot_fp3 += len(res["extra_3"])
        tot_fn3 += len(res["missing_3"])

        tot_liu_tp5 += len(res["liu_overlap_5"])
        tot_liu_fp5 += len(res["liu_extra_5"])
        tot_liu_fn5 += len(res["liu_missing_5"])

        tot_liu_tp3 += len(res["liu_overlap_3"])
        tot_liu_fp3 += len(res["liu_extra_3"])
        tot_liu_fn3 += len(res["liu_missing_3"])

        print("=" * 84)
        print(f"Record   : {res['divaID']} — {res['title']}")
        print(f"Source   : {res['source_field']} -> {res['author_ssif_raw']}")
        if res["swe_fallbacks"]:
            print(f"Fallback : {res['swe_fallbacks']}")
        if res["unmatched_labels"]:
            print(f"Unmapped : {res['unmatched_labels']}")

        print("\n[3-Digit SSIF Comparison]")
        print("  Author (SSIF)  :", [fmt_code(c) for c in res["gold_3"]])
        print("  Swepub API (L3):", [f"{fmt_code(c)} [score={sc:.2f}]" for c, sc in res["pred_3_direct"].items()])
        print("  LiU (L3)       :", [f"{fmt_code(c)} [score={sc:.4f}]" for c, sc in res["liu_3"].items()])
        print("  Swepub TP/FP/FN:", [fmt_code(c) for c in res["overlap_3"]], [fmt_code(c) for c in res["extra_3"]], [fmt_code(c) for c in res["missing_3"]])
        print("  LiU TP/FP/FN   :", [fmt_code(c) for c in res["liu_overlap_3"]], [fmt_code(c) for c in res["liu_extra_3"]], [fmt_code(c) for c in res["liu_missing_3"]])
        print("  Swepub ∩ LiU   :", [fmt_code(c) for c in res["swepub_liu_overlap_3"]])

        print("\n[5-Digit SSIF Comparison]")
        print("  Author (SSIF)  :", [fmt_code(c) for c in res["gold_5"]])
        print("  Swepub API (L5):", [f"{fmt_code(c)} [score={sc:.2f}]" for c, sc in res["pred_5"].items()])
        print("  LiU (L5)       :", [f"{fmt_code(c)} [score={sc:.4f}]" for c, sc in res["liu_5"].items()])
        print("  Swepub TP/FP/FN:", [fmt_code(c) for c in res["overlap_5"]], [fmt_code(c) for c in res["extra_5"]], [fmt_code(c) for c in res["missing_5"]])
        print("  LiU TP/FP/FN   :", [fmt_code(c) for c in res["liu_overlap_5"]], [fmt_code(c) for c in res["liu_extra_5"]], [fmt_code(c) for c in res["liu_missing_5"]])
        print("  Swepub ∩ LiU   :", [fmt_code(c) for c in res["swepub_liu_overlap_5"]])

    def prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
        p = tp / (tp + fp) if (tp + fp) else 0.0
        r = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * p * r / (p + r) if (p + r) else 0.0
        return 100 * p, 100 * r, 100 * f1

    p3, r3, f1_3 = prf(tot_tp3, tot_fp3, tot_fn3)
    p5, r5, f1_5 = prf(tot_tp5, tot_fp5, tot_fn5)
    lp3, lr3, lf1_3 = prf(tot_liu_tp3, tot_liu_fp3, tot_liu_fn3)
    lp5, lr5, lf1_5 = prf(tot_liu_tp5, tot_liu_fp5, tot_liu_fn5)

    print("\n" + "=" * 84)
    print(f"Summary across {len(results)} record(s):")
    print(f"  Swepub L3 Micro P / R / F1 : {p3:5.1f}% / {r3:5.1f}% / {f1_3:5.1f}% (TP={tot_tp3}, FP={tot_fp3}, FN={tot_fn3})")
    print(f"  Swepub L5 Micro P / R / F1 : {p5:5.1f}% / {r5:5.1f}% / {f1_5:5.1f}% (TP={tot_tp5}, FP={tot_fp5}, FN={tot_fn5})")
    print(f"  LiU    L3 Micro P / R / F1 : {lp3:5.1f}% / {lr3:5.1f}% / {lf1_3:5.1f}% (TP={tot_liu_tp3}, FP={tot_liu_fp3}, FN={tot_liu_fn3})")
    print(f"  LiU    L5 Micro P / R / F1 : {lp5:5.1f}% / {lr5:5.1f}% / {lf1_5:5.1f}% (TP={tot_liu_tp5}, FP={tot_liu_fp5}, FN={tot_liu_fn5})")

    if args.json_out:
        args.json_out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nSaved detailed results to {args.json_out}")


if __name__ == "__main__":
    main()
