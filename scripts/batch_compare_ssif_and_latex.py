#!/usr/bin/env python3.11
# -*- coding: utf-8 -*-
"""
batch_compare_ssif_and_latex.py

Reads all JSON files in /tmp/SSIF (or a specified directory), queries the
Swepub Classify API v2 at both level=3 and level=5, compares the results
against the DiVA `hsv_eng` SSIF assignments, emits a publication-ready LaTeX
landscape longtable (using booktabs/siunitx with local group-minimum-digits=0),
and flags notable edge cases for potential case studies.
"""

# Use plain string concatenation rather than f-strings for the outer script templates
# so brace escaping inside generated f-strings never collides.

# Write the completely clean, self-contained batch_compare_ssif_and_latex.py
# with:
#   - single backslashes in raw strings (no doubled \\num or \\fname)
#   - real "\n".join(lines) (no literal \n)
#   - L{7.2cm} column width
#   - natural numeric sorting (t_1.json, t_2.json, ..., t_576.json)
#   - hyphen-folded normalization + hsv_swe fallback



from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

API_URL = "https://bibliometri.swepub.kb.se/api/v2/classify/"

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

# --- Shared additions for both compare_hsv_with_swepub_classify.py and batch_compare_ssif_and_latex.py ---

DIVA_LABEL_ALIASES: dict[str, int] = {
    "mathematics": 101,
    "nanotechnology": 210,
    "nano technology": 210,
    "other medical sciences": 305,
    "radiology nuclear medicine and medical imaging": 30208,
    "computer vision and learning systems": 20208,
    "teknik och teknologier": 2,
}

# Normative cross-references from SCB/UKÄ SSIF 2025 ("... aspects at XXXXX" / "Applications at XXXXX")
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

# Selected "Här ingår / Including" scope notes from SCB/UKÄ SSIF 2025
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
    """Normalize whitespace, case, hyphens/dashes, punctuation, and optional
    parenthetical qualifiers so SCB/UKÄ 2025 and DiVA export strings align."""
    s = text.strip().lower()
    if strip_parens:
        s = re.sub(r"\s*\([^)]*\)", "", s)
    # Fold ASCII hyphen-minus and Unicode dashes (U+2010..U+2015, U+2212)
    s = re.sub(r"[\-\u2010-\u2015\u2212]", "", s)
    # Remove commas/slashes that vary in legacy labels
    s = re.sub(r"[,/]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    # Normalize singular/plural 'system(s)' (e.g., 20208 'learning System' vs 'Learning Systems')
    s = re.sub(r"\bsystems\b", "system", s)
    return s


def build_label_lookup() -> dict[str, int]:
    """Build normalized lookup from English/Swedish SSIF labels (both with and
    without parenthetical qualifiers) plus explicit DiVA legacy aliases."""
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
    return lookup

LABEL_TO_CODE = build_label_lookup()

def find_xref_matches(gold_5: set[int], pred_5: set[int]) -> list[tuple[int, int]]:
    """Return pairs (gold_code, pred_code) linked by an explicit SCB/UKÄ 2025
    normative cross-reference when pred_code is not an exact match."""
    matches: list[tuple[int, int]] = []
    for g in sorted(gold_5):
        xrefs = SSIF_CROSS_REFERENCES.get(g, set())
        for p in sorted(pred_5 - gold_5):
            if p in xrefs:
                matches.append((g, p))
    return matches

def map_diva_ssif_labels(
    hsv_eng: list[str] | None,
    hsv_swe: list[str] | None = None,
) -> tuple[list[int], list[str], list[str]]:
    """Map English HSV/SSIF strings (with hyphen-folded normalization and fallback
    to `hsv_swe`) to numeric SSIF codes.

    Returns:
        (matched_codes, unmatched_eng_labels, fallback_swe_resolutions)
    """
    codes: list[int] = []
    unmatched: list[str] = []
    swe_fallbacks: list[str] = []

    eng_list = [str(x).strip() for x in (hsv_eng or []) if x and str(x).strip()]
    swe_list = [str(x).strip() for x in (hsv_swe or []) if x and str(x).strip()]

    # First pass: map all hsv_eng entries (supporting optional leading numeric codes + hyphen folding)
    for idx, s in enumerate(eng_list):
        m = re.match(r"^(\d{1,5})\b", s)
        if m:
            codes.append(int(m.group(1)))
            continue
        code = LABEL_TO_CODE.get(_norm_label(s))
        if code is not None:
            codes.append(code)
            continue

        # Positional fallback to hsv_swe[idx] if aligned in length
        resolved = False
        if idx < len(swe_list):
            swe_s = swe_list[idx]
            swe_code = LABEL_TO_CODE.get(_norm_label(swe_s))
            if swe_code is not None:
                codes.append(swe_code)
                swe_fallbacks.append(f"{s} -> {swe_s} ({swe_code})")
                resolved = True

        if not resolved:
            unmatched.append(s)

    # Second pass: resolve any remaining unmatched entries or unrepresented hsv_swe entries
    if swe_list and (unmatched or not eng_list):
        still_unmatched: list[str] = []
        swe_codes_available: list[tuple[str, int]] = []
        for swe_s in swe_list:
            m = re.match(r"^(\d{1,5})\b", swe_s)
            if m:
                swe_codes_available.append((swe_s, int(m.group(1))))
            else:
                c = LABEL_TO_CODE.get(_norm_label(swe_s))
                if c is not None:
                    swe_codes_available.append((swe_s, c))

        if not eng_list:
            for swe_s, c in swe_codes_available:
                codes.append(c)
                swe_fallbacks.append(f"<empty hsv_eng> -> {swe_s} ({c})")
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
                    swe_fallbacks.append(f"<extra hsv_swe> -> {swe_s} ({c})")
            unmatched = still_unmatched

    return sorted(set(codes)), unmatched, swe_fallbacks


def natural_sort_key(filename: str) -> list[Any]:
    """Sort filenames numerically by embedded integers (e.g., t_1.json, t_2.json, ..., t_10.json)."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", filename)]


def load_records_from_file(path: Path) -> list[dict[str, Any]]:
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


def extract_title(rec: dict[str, Any]) -> str:
    title_obj = rec.get("Title", {})
    if isinstance(title_obj, dict):
        main_t = (title_obj.get("Main title") or "").strip()
        sub_t = (title_obj.get("Subtitle") or "").strip()
        return f"{main_t}: {sub_t}" if (main_t and sub_t) else main_t
    if isinstance(title_obj, str):
        return title_obj.strip()
    return ""


def extract_field_by_lang(rec: dict[str, Any], field: str, prefer_lang: str = "eng") -> str:
    val = rec.get(field)
    if isinstance(val, dict):
        if val.get(prefer_lang):
            return str(val[prefer_lang]).strip()
        for v in val.values():
            if v:
                return str(v).strip()
    if isinstance(val, str):
        return val.strip()
    if field == "abstracts" and rec.get(prefer_lang):
        return str(rec[prefer_lang]).strip()
    return ""


def codes_at_level(codes: list[int], level: int) -> set[int]:
    result: set[int] = set()
    for c in codes:
        s = str(c)
        if len(s) == level:
            result.add(c)
        elif len(s) > level:
            result.add(int(s[:level]))
    return result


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
        headers={"accept": "application/json", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"status": f"http_error_{e.code}", "suggestions": []}
    except urllib.error.URLError:
        return {"status": "url_error", "suggestions": []}


def latex_escape(text: str) -> str:
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(ch, ch) for ch in text)


def format_code_list_latex(codes: list[int], scores: dict[int, float] | None = None) -> str:
    if not codes:
        return r"\textit{none}"
    parts: list[str] = []
    for c in codes:
        if scores is not None and c in scores:
            parts.append(rf"\num{{{c}}} (\num{{{scores[c]:.2f}}})")
        else:
            parts.append(rf"\num{{{c}}}")
    return ", ".join(parts)


def classify_case_study_tags(row: dict[str, Any]) -> list[str]:
    """Identify interesting failure/divergence modes for case-study selection."""
    tags: list[str] = []
    g3, p3 = set(row["gold_3"]), set(row["pred_3"].keys())
    g5, p5 = set(row["gold_5"]), set(row["pred_5"].keys())

    if not g3 and not g5:
        tags.append("Missing DiVA SSIF labels")
    if g3 and not p3:
        tags.append("Complete L3 abstention")
    if g3 and (g3 & p3) and g5 and not p5:
        tags.append("L3 match with L5 abstention")
    if g5 and p5 and not (g5 & p5):
        p5_parents_3 = {int(str(c)[:3]) for c in p5}
        p5_parents_1 = {int(str(c)[:1]) for c in p5}
        g5_parents_1 = {int(str(c)[:1]) for c in g5}
        if not (p5_parents_1 & g5_parents_1):
            tags.append("Cross-domain 1-digit jump at L5")
        elif not (p5_parents_3 & g3):
            tags.append("Cross-branch 3-digit shift at L5")
        else:
            tags.append("Sibling L5 mismatch within same L3 group")
    if g5 and (g5 & p5) and len(p5 - g5) >= 1:
        tags.append("L5 recall=100% with extra neighbor codes")
    if g3 and not (g3 & p3) and p3:
        tags.append("Complete L3 disagreement")
    if len(row["hsv_eng"]) > len(set(row["hsv_eng"])):
        tags.append("Duplicate ancestor entries in hsv_eng")
    if row.get("swe_fallbacks"):
        tags.append(f"Resolved via hsv_swe fallback: {', '.join(row['swe_fallbacks'])}")
    if row["unmatched_labels"]:
        tags.append(f"Unmapped label(s): {', '.join(row['unmatched_labels'])}")
    return tags

def generate_latex_table(rows: list[dict[str, Any]], caption: str, label: str) -> str:
    sorted_rows = sorted(rows, key=lambda r: natural_sort_key(r["file"]))
    lines: list[str] = [
        r"\begingroup",
        r"\sisetup{group-minimum-digits=0}",
        r"\begin{landscape}",
        r"  \scriptsize",
        r"  \begin{longtable}{@{}l l L{2.4cm} L{5.0cm} L{2.4cm} L{7.2cm}@{}}",
        rf"    \caption{{{caption}}}",
        rf"    \label{{{label}}} \\",
        r"    \toprule",
        r"    \textbf{File} & \textbf{DiVA ID} & \textbf{DiVA L3} & \textbf{Swepub L3 (score)} & \textbf{DiVA L5} & \textbf{Swepub L5 (score)} \\",
        r"    \midrule",
        r"    \endfirsthead",
        r"",
        r"    \multicolumn{6}{@{}l}{\tablename\ \thetable{} -- \textit{Continued from previous page}} \\",
        r"    \toprule",
        r"    \textbf{File} & \textbf{DiVA ID} & \textbf{DiVA L3} & \textbf{Swepub L3 (score)} & \textbf{DiVA L5} & \textbf{Swepub L5 (score)} \\",
        r"    \midrule",
        r"    \endhead",
        r"",
        r"    \midrule",
        r"    \multicolumn{6}{r@{}}{\textit{Continued on next page}} \\",
        r"    \endfoot",
        r"",
        r"    \bottomrule",
        r"    \endlastfoot",
    ]
    for r in sorted_rows:
        fname = latex_escape(r["file"])
        did = latex_escape(r["divaID"])
        d3 = format_code_list_latex(r["gold_3"])
        s3 = format_code_list_latex(list(r["pred_3"].keys()), r["pred_3"])
        d5 = format_code_list_latex(r["gold_5"])
        s5 = format_code_list_latex(list(r["pred_5"].keys()), r["pred_5"])
        lines.append(
            f"    \\fname{{{fname}}} & \\texttt{{{did}}} & {d3} & {s3} & {d5} & {s5} \\\\"
        )
    lines.extend(
        [
            r"  \end{longtable}",
            r"\end{landscape}",
            r"\endgroup",
        ]
    )
    return "\n".join(lines)

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Batch-compare DiVA hsv_eng (with hyphen normalization and hsv_swe fallback) SSIFs in a directory against Swepub Classify API and output LaTeX."
    )
    parser.add_argument(
        "input_dir",
        nargs="?",
        type=Path,
        default=Path("/tmp/SSIF"),
        help="Directory containing JSON files (default: /tmp/SSIF)",
    )
    parser.add_argument("--classes", type=int, default=5, help="Max suggestions per query (default: 5)")
    parser.add_argument("--delay", type=float, default=0.15, help="Delay in seconds between API calls (default: 0.15)")
    parser.add_argument(
        "--tex-out",
        type=Path,
        default=Path("ssif_swepub_comparison_table.tex"),
        help="Output LaTeX table file (default: ssif_swepub_comparison_table.tex)",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=Path("ssif_swepub_comparison_results.json"),
        help="Output JSON details file (default: ssif_swepub_comparison_results.json)",
    )
    args = parser.parse_args()

    json_files = sorted(args.input_dir.glob("*.json"), key=lambda p: natural_sort_key(p.name))
    if not json_files:
        raise SystemExit(f"No .json files found in {args.input_dir}")

    print(f"Found {len(json_files)} JSON file(s) in {args.input_dir}\n")

    rows: list[dict[str, Any]] = []
    tot_tp3 = tot_fp3 = tot_fn3 = 0
    tot_tp5 = tot_fp5 = tot_fn5 = 0

    for fpath in json_files:
        records = load_records_from_file(fpath)
        for rec in records:
            diva_id = rec.get("divaID", "<unknown>")
            title = extract_title(rec)
            abstract = extract_field_by_lang(rec, "abstracts", prefer_lang="eng")
            keywords = extract_field_by_lang(rec, "keywords", prefer_lang="eng")
            hsv_eng = rec.get("hsv_eng") or []
            hsv_swe = rec.get("hsv_swe") or []

            gold_all, unmatched, swe_fallbacks = map_diva_ssif_labels(hsv_eng, hsv_swe)
            gold_3 = sorted(codes_at_level(gold_all, 3))
            gold_5 = sorted(codes_at_level(gold_all, 5))

            resp_3 = query_swepub_classify(title, abstract, keywords, level=3, classes=args.classes)
            if args.delay > 0:
                time.sleep(args.delay)
            resp_5 = query_swepub_classify(title, abstract, keywords, level=5, classes=args.classes)
            if args.delay > 0:
                time.sleep(args.delay)

            pred_3 = {
                int(s["code"]): float(s.get("_score", 0.0))
                for s in (resp_3.get("suggestions") or [])
                if s.get("code")
            }
            pred_5 = {
                int(s["code"]): float(s.get("_score", 0.0))
                for s in (resp_5.get("suggestions") or [])
                if s.get("code")
            }

            g3_set, p3_set = set(gold_3), set(pred_3.keys())
            g5_set, p5_set = set(gold_5), set(pred_5.keys())

            tot_tp3 += len(g3_set & p3_set)
            tot_fp3 += len(p3_set - g3_set)
            tot_fn3 += len(g3_set - p3_set)

            tot_tp5 += len(g5_set & p5_set)
            tot_fp5 += len(p5_set - g5_set)
            tot_fn5 += len(g5_set - p5_set)

            row = {
                "file": fpath.name,
                "divaID": diva_id,
                "title": title,
                "hsv_eng": hsv_eng,
                "hsv_swe": hsv_swe,
                "swe_fallbacks": swe_fallbacks,
                "unmatched_labels": unmatched,
                "gold_3": gold_3,
                "pred_3": pred_3,
                "gold_5": gold_5,
                "pred_5": pred_5,
            }
            row["case_study_tags"] = classify_case_study_tags(row)
            rows.append(row)
            print(
                f"{fpath.name:12s} | {diva_id:14s} | "
                f"L3: {gold_3} vs {list(pred_3.keys())} | "
                f"L5: {gold_5} vs {list(pred_5.keys())}"
            )

    def prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
        p = tp / (tp + fp) if (tp + fp) else 0.0
        r = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * p * r / (p + r) if (p + r) else 0.0
        return 100 * p, 100 * r, 100 * f1

    p3, r3, f1_3 = prf(tot_tp3, tot_fp3, tot_fn3)
    p5, r5, f1_5 = prf(tot_tp5, tot_fp5, tot_fn5)

    print("\n" + "=" * 84)
    print(f"Aggregate Summary across {len(rows)} record(s):")
    print(f"  3-Digit Micro P / R / F1 : {p3:5.1f}% / {r3:5.1f}% / {f1_3:5.1f}% (TP={tot_tp3}, FP={tot_fp3}, FN={tot_fn3})")
    print(f"  5-Digit Micro P / R / F1 : {p5:5.1f}% / {r5:5.1f}% / {f1_5:5.1f}% (TP={tot_tp5}, FP={tot_fp5}, FN={tot_fn5})")

    print("\n" + "=" * 84)
    print("Candidate Case Studies:")
    for r in rows:
        interesting = [
            t for t in r["case_study_tags"] if not t.startswith("Duplicate ancestor")
        ]
        if interesting:
            print(f"  * {r['file']} ({r['divaID']}): {r['title']}")
            print(f"      Flags  : {'; '.join(interesting)}")
            print(
                f"      L3     : DiVA={r['gold_3']} | Swepub={r['pred_3']}\n"
                f"      L5     : DiVA={r['gold_5']} | Swepub={r['pred_5']}"
            )

    tex = generate_latex_table(
        rows,
        caption=r"Comparison of \gls{DiVA} \texttt{hsv\_eng} \gls{SSIF} assignments and Swepub Classify \gls{API} suggestions at 3-digit and 5-digit levels",
        label="tab:ssif_swepub_comparison",
    )
    args.tex_out.write_text(tex + "\n", encoding="utf-8")
    args.json_out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote LaTeX table to {args.tex_out}")
    print(f"Wrote detailed JSON to {args.json_out}")


if __name__ == "__main__":
    main()
