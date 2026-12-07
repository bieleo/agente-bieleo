"""Etiquetas, taxonomía y sinónimos usados por Radar, sin hacer equivalentes sectores distintos."""
import re

from . import db

# OSM: coincidencias exactas de etiquetas (estas pueden venir separadas por ';').
OSM = {
    "Peluquería": (("shop", "hairdresser"), ("shop", "barber")),
    "Centro de estética": (("shop", "beauty"), ("shop", "nail_salon"), ("leisure", "spa")),
    "Restaurante": (("amenity", "restaurant"), ("amenity", "fast_food")),
    "Bar / cafetería": (("amenity", "bar"), ("amenity", "cafe"), ("amenity", "pub"), ("amenity", "biergarten")),
    "Gimnasio": (("leisure", "fitness_centre"), ("leisure", "fitness_studio")),
    "Dentista": (("amenity", "dentist"), ("healthcare", "dentist"), ("healthcare:speciality", "dentistry"), ("healthcare:speciality", "orthodontics")),
    "Fisioterapia": (("healthcare", "physiotherapist"), ("healthcare:speciality", "physiotherapy")),
    "Veterinario": (("amenity", "veterinary"), ("healthcare", "veterinary")),
    "Panadería": (("shop", "bakery"), ("craft", "bakery"), ("shop", "pastry")),
    "Floristería": (("shop", "florist"),),
    "Tienda de ropa": (("shop", "clothes"), ("shop", "boutique")),
    "Taller mecánico": (("shop", "car_repair"), ("craft", "car_repair"), ("shop", "tyres")),
    "Inmobiliaria": (("office", "estate_agent"),),
}

CLAVES_OSM = ("amenity", "shop", "leisure", "healthcare", "healthcare:speciality", "office", "craft", "tourism")


# Palabras explícitas de actividad en nombres y conversación, ES/CA.
# No incluye fragmentos amplios como 'dent', 'spa' incrustado, 'taller' sin calificador o 'moda'.
TRONCOS = {
    "Peluquería": "pelu|pelus|peluquer[[:alnum:]]*|perruquer[[:alnum:]]*|barber[[:alnum:]]*|hair[ -]*salon|hairdresser[[:alnum:]]*|estilist[[:alnum:]]*",
    "Centro de estética": "est[eéè]tica|est[eéè]tiques|esthetician|beauty salon|sal[oó] de bellesa|centre de bellesa|sal[oó]n de belleza|manicur[[:alnum:]]*|nail[[:alnum:]]*|spa",
    "Restaurante": "restaurant[[:alnum:]]*|taverna[[:alnum:]]*|tasca[[:alnum:]]*|braser[ií]a[[:alnum:]]*|pizzer[ií]a[[:alnum:]]*|trattoria[[:alnum:]]*",
    "Bar / cafetería": "bars?|bares|pubs?|cafeter[[:alnum:]]*|caf[eéè]s?|cervecer[[:alnum:]]*|cervesser[[:alnum:]]*",
    "Gimnasio": "gimn[aà]s[[:alnum:]]*|gym[[:alnum:]]*|fitness|crossfit|pilates|yoga",
    "Dentista": "dentist[[:alnum:]]*|odontolog[[:alnum:]]*|ortodon[[:alnum:]]*|dental[[:alnum:]]*",
    "Fisioterapia": "fisio[[:alnum:]]*|physiotherap[[:alnum:]]*|[oòó]steopat[[:alnum:]]*",
    "Veterinario": "veterin[[:alnum:]]*|cl[ií]nica animal|cl[ií]nica per a animals",
    "Panadería": "panader[[:alnum:]]*|flequ[[:alnum:]]*|forn[s]? de pa|forns?|fleca[[:alnum:]]*|pasteler[[:alnum:]]*|pastisser[[:alnum:]]*",
    "Floristería": "florister[[:alnum:]]*|florist[[:alnum:]]*|botiga de flors|tienda de flores",
    "Tienda de ropa": "botig[[:alnum:]]* de roba|tienda[s]? de ropa|boutique[s]?|roba de dona|roba d.home",
    "Taller mecánico": "taller[[:alnum:]]* mec[aàá]nic[[:alnum:]]*|taller[[:alnum:]]* de cotx[[:alnum:]]*|taller[[:alnum:]]* de co[e]?ches|mec[aàá]nic[[:alnum:]]*|pneum[aàá]tic[[:alnum:]]*|neum[aàá]tic[[:alnum:]]*|reparaci[oó] de vehicles",
    "Inmobiliaria": "inmobiliari[[:alnum:]]*|immobiliari[[:alnum:]]*|ag[eéè]nci[[:alnum:]]* immobili[aàá]ri[[:alnum:]]*|finques",
}
OSM_NOMBRES = {a: "(^|[^[:alnum:]])(" + v + ")([^[:alnum:]]|$)" for a, v in TRONCOS.items()}
NOMBRES = {a: r"\b(?:" + v.replace("[[:alnum:]]", r"[^\W_]") + r")\b" for a, v in TRONCOS.items()}
RE_NOMBRES = {a: re.compile(v, re.I) for a, v in NOMBRES.items()}


def detectar_actividad(texto):
    w = db.words(texto or "")
    exacta = next((a for a in OSM if db.words(a) == w), None)
    if exacta:
        return exacta
    resultados = []
    for a, regla in RE_NOMBRES.items():
        m = regla.search(w)
        if m:
            resultados.append((m.start(), -len(m.group()), a))
    return min(resultados)[2] if resultados else None


# Overture: categorías exactas observadas o explícitas; evitar substring como 'bar'
# (barber), 'dental' (laboratorio/mecánica) o 'restaurant' (equipamiento mayorista).
DETALLADAS = {
    "Peluquería": "hair_salon barber_shop hairdresser hair_care barber hair_stylist hair_extensions",
    "Centro de estética": "beauty_salon nail_salon esthetician laser_hair_removal hair_removal skin_care_and_makeup waxing threading_service eyelash_service permanent_makeup tanning_salon spray_tanning spa day_spa beauty_service skin_care",
    "Restaurante": "restaurant fast_food_restaurant tapas_bar brasserie steakhouse pancake_house",
    "Bar / cafetería": "bar cafe coffee_shop pub tapas_bar cafeteria smoothie_juice_bar hotel_bar internet_cafe",
    "Gimnasio": "gym fitness_center health_club fitness_trainer fitness_studio boxing_gym pilates_studio yoga_studio boot_camp cycle_studio crossfit_gym",
    "Dentista": "dentist dental_clinic general_dentistry cosmetic_dentistry pediatric_dentistry dental_hygiene orthodontics endodontics periodontics prosthodontics",
    "Fisioterapia": "physical_therapy physiotherapy physiotherapist physical_therapy_clinic",
    "Veterinario": "veterinarian veterinary veterinary_care veterinary_clinic veterinary_hospital",
    "Panadería": "bakery pastry_shop bread_store patisserie",
    "Floristería": "florist flower_shop",
    "Tienda de ropa": "clothing_store womens_clothing_store mens_clothing_store childrens_clothing_store designer_clothing second_hand_clothing_store plus_size_clothing_store traditional_clothing fur_clothing boutique",
    "Taller mecánico": "auto_repair automotive_repair car_repair mechanic auto_mechanic auto_repair_shop automotive_repair_shop tire_dealer_and_repair tire_shop auto_body_shop mobile_dent_repair auto_maintenance",
    "Inmobiliaria": "real_estate_agent real_estate_broker apartment_agent commercial_real_estate real_estate_agency",
}
DETALLADAS = {a: frozenset(v.split()) for a, v in DETALLADAS.items()}

GRUPOS = {
    "Restaurante": ("restaurant", "fast_food_restaurant"),
    "Bar / cafetería": ("bar", "cafe", "smoothie_juice_bar"),
    "Gimnasio": ("gym", "fitness_studio"),
    "Dentista": ("dental_clinic",),
}
GENERICAS = {
    "Peluquería": ("personal_or_beauty_service",),
    "Centro de estética": ("personal_or_beauty_service", "wellness_service"),
    "Restaurante": ("casual_eatery",),
    "Bar / cafetería": ("casual_eatery",),
    "Gimnasio": ("sport_or_fitness_facility",),
    "Fisioterapia": ("physical_medicine_and_rehabilitation",),
    "Veterinario": ("animal_or_pet_service",),
    "Panadería": ("casual_eatery", "food_and_drink_store"),
    "Floristería": ("flowers_and_gifts_store",),
    "Tienda de ropa": ("fashion_and_apparel_store",),
    "Taller mecánico": ("automotive_service", "vehicle_service"),
    "Inmobiliaria": ("real_estate_service",),
}


def genericas(actividad):
    return ("", "place", "local_business", *GENERICAS.get(actividad, ()))


def tipo_overture(actividad, detalle, grupo, nombre):
    detalle, grupo = detalle or "", grupo or ""
    if detalle in DETALLADAS[actividad] or grupo in GRUPOS.get(actividad, ()):
        return "categoría"
    if detalle in genericas(actividad) and RE_NOMBRES[actividad].search(nombre or ""):
        return "nombre"
    return ""
