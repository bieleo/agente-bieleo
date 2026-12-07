"""Los 73 barrios de Barcelona agrupados por distrito, para el desplegable del radar."""
import re

DISTRITOS = {
    "Ciutat Vella": ["el Raval", "el Gòtic", "la Barceloneta", "Sant Pere, Santa Caterina i la Ribera"],
    "Eixample": ["el Fort Pienc", "la Sagrada Família", "la Dreta de l'Eixample", "l'Antiga Esquerra de l'Eixample", "la Nova Esquerra de l'Eixample", "Sant Antoni"],
    "Sants-Montjuïc": ["el Poble-sec", "la Marina del Prat Vermell", "la Marina de Port", "la Font de la Guatlla", "Hostafrancs", "la Bordeta", "Sants-Badal", "Sants"],
    "Les Corts": ["les Corts", "la Maternitat i Sant Ramon", "Pedralbes"],
    "Sarrià-Sant Gervasi": ["Vallvidrera, el Tibidabo i les Planes", "Sarrià", "les Tres Torres", "Sant Gervasi-la Bonanova", "Sant Gervasi-Galvany", "el Putxet i el Farró"],
    "Gràcia": ["Vallcarca i els Penitents", "el Coll", "la Salut", "la Vila de Gràcia", "el Camp d'en Grassot i Gràcia Nova"],
    "Horta-Guinardó": ["el Baix Guinardó", "Can Baró", "el Guinardó", "la Font d'en Fargues", "el Carmel", "la Teixonera", "Sant Genís dels Agudells", "Montbau", "la Vall d'Hebron", "la Clota", "Horta"],
    "Nou Barris": ["Vilapicina i la Torre Llobeta", "Porta", "el Turó de la Peira", "Can Peguera", "la Guineueta", "Canyelles", "les Roquetes", "Verdun", "la Prosperitat", "la Trinitat Nova", "Torre Baró", "Ciutat Meridiana", "Vallbona"],
    "Sant Andreu": ["la Trinitat Vella", "Baró de Viver", "el Bon Pastor", "Sant Andreu", "la Sagrera", "el Congrés i els Indians", "Navas"],
    "Sant Martí": ["el Camp de l'Arpa del Clot", "el Clot", "el Parc i la Llacuna del Poblenou", "la Vila Olímpica del Poblenou", "el Poblenou", "Diagonal Mar i el Front Marítim del Poblenou", "el Besòs i el Maresme", "Provençals del Poblenou", "Sant Martí de Provençals", "la Verneda i la Pau"],
}
PREFIJO_DISTRITO = "Distrito: "
_ART = re.compile(r"^(el|la|els|les|l')\s*", re.I)


def opciones():
    return [{"distrito": d, "barrios": b} for d, b in DISTRITOS.items()]


def variantes(zona):
    """Nombres alternativos para buscar la zona (los nombres oficiales largos a veces no coinciden en OpenStreetMap)."""
    z = zona[len(PREFIJO_DISTRITO):] if zona.startswith(PREFIJO_DISTRITO) else zona
    out = [z, _ART.sub("", z)]
    for seg in re.split(r",| i |/|-", z):
        out.append(_ART.sub("", seg.strip()))
    vistos = []
    for v in out:
        if v and v not in vistos:
            vistos.append(v)
    return vistos[:4]
