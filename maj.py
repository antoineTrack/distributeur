"""Fabrique data.json, la liste des automates Cash Services utilisée par index.html.

Deux sources, reliées par le numéro d'automate :
  1. All The Places (données libres CC0) : adresse, position GPS, horaires.
  2. agences.sg.fr, une page par département : services de chaque automate,
     et automates oubliés par la première source (placés grâce à l'IGN).
     Le lien « ...-id1766812982 » de SG correspond à « 17668-12982-00 » chez Cash Services.

Codes des services : B retrait billets, b dépôt billets, c dépôt chèques,
P retrait pièces, p dépôt pièces, ? dépôt possible mais type inconnu.
"""
import datetime
import html
import json
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request

ATP = "https://data.alltheplaces.xyz/runs/latest/output/cash_services_fr.geojson"
SG = "https://agences.sg.fr"
SG_LISTE = SG + "/banque-assurance/distributeur-automate/tous-nos-distributeurs-automates"
ADRESSES = "https://data.geopf.fr/geocodage/search?limit=1&q="
DOSSIER = pathlib.Path(__file__).parent
JOURS = {"Lundi": "Mo", "Mardi": "Tu", "Mercredi": "We", "Jeudi": "Th",
         "Vendredi": "Fr", "Samedi": "Sa", "Dimanche": "Su"}
PAUSE = 2  # secondes entre deux pages, pour ne pas charger le site

LIBELLES = {
    "Retrait de billets": "B",
    "Dépôt de billets": "b",
    "Dépôt de chèque": "c",
    "Retrait de monnaie": "P",
    "Dépôt de monnaie": "p",
}


def lire(url):
    requete = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (distributeur-proche ; usage personnel)"})
    with urllib.request.urlopen(requete, timeout=60) as reponse:
        return reponse.read().decode("utf-8", "replace")


def horaires_sg(texte):
    """« Lundi : 06H00 à 22H00 » devient « Mo 06:00-22:00 » (format OpenStreetMap)."""
    regles = {}
    morceaux = re.split(r"\b(" + "|".join(JOURS) + r")\b", texte)
    for jour, suite in zip(morceaux[1::2], morceaux[2::2]):
        heures = re.findall(r"(\d{2})[Hh](\d{2})\s*(?:à|-)\s*(\d{2})[Hh](\d{2})", suite)
        if jour in regles:
            continue
        if heures:
            regles[jour] = ",".join(f"{a}:{b}-{c}:{d}" for a, b, c, d in heures)
        elif "ferm" in suite.lower():
            regles[jour] = "closed"
    return "; ".join(f"{JOURS[j]} {h}" for j, h in regles.items()) if len(regles) == 7 else ""


def automates_sg(page):
    """Renvoie {numéro: {services, adresse, code_postal, ville, horaires}} pour une page SG."""
    page = html.unescape(page).split("Powered by")[0]  # retire le pied de page
    liens = list(re.finditer(r"/distributeur-automate/[^\"'\s]*-id17668(\d{5})\b", page))
    trouves = {}
    for i, lien in enumerate(liens):
        # La fiche d'un automate va de son lien jusqu'au suivant.
        fin = liens[i + 1].start() if i + 1 < len(liens) else len(page)
        bloc = page[lien.end():fin]
        codes = {code for libelle, code in LIBELLES.items() if libelle in bloc}
        fiche = trouves.setdefault(lien[1], {"codes": set()})
        fiche["codes"] |= codes
        lignes = [re.sub(r"\s+", " ", t).strip() for t in re.sub(r"<[^>]*>", "\n", bloc).split("\n")]
        lignes = [t for t in lignes if t]
        for j, ligne in enumerate(lignes[1:], 1):
            commune = re.fullmatch(r"(\d{5}) (\D+)", ligne)
            if commune and "adresse" not in fiche:
                fiche.update(adresse=lignes[j - 1], code_postal=commune[1], ville=commune[2],
                             horaires=horaires_sg(" ".join(lignes[j + 1:])))
    return {n: {**f, "services": "".join(sorted(f["codes"]))} for n, f in trouves.items() if f["codes"]}


def departements(page):
    """Liens des pages de département présents dans une page SG."""
    return set(re.findall(r"/banque-assurance/distributeur-automate/[a-z0-9-]+-(?:\d{2}|2[aAbB])(?=[\"'])", page))


def tous_les_automates_sg(reference):
    try:
        liste = lire(SG_LISTE)
    except OSError as erreur:
        print("SG inaccessible :", erreur)
        return {}
    # La liste de SG est incomplète : on y ajoute les départements limitrophes
    # cités sur chaque page, de proche en proche.
    a_lire = departements(liste)
    vus, fiches = set(), {}
    while a_lire:
        chemin = a_lire.pop()
        vus.add(chemin)
        time.sleep(PAUSE)
        try:
            page = lire(SG + chemin)
        except OSError as erreur:
            print("  échec", chemin, erreur)
            continue
        fiches.update(automates_sg(page))
        a_lire |= departements(page) - vus
    print(len(vus), "départements lus chez SG")
    # Contrôle : on compare à un échantillon relevé à la main.
    communs = [n for n in reference if n in fiches]
    justes = sum(fiches[n]["services"] == reference[n] for n in communs)
    print(f"{len(fiches)} automates détaillés, dont {sum('adresse' in f for f in fiches.values())} avec adresse et {sum(bool(f.get('horaires')) for f in fiches.values())} avec horaires, contrôle {justes}/{len(communs)}")
    if len(communs) < 50 or justes < 0.8 * len(communs):
        print("Contrôle raté : la page SG a sûrement changé, page ignorée.")
        return {}
    return fiches


def situer(adresse, ville, code_postal):
    """Cherche la position d'une adresse sans GPS auprès de la Géoplateforme (IGN)."""
    try:
        time.sleep(0.05)
        q = urllib.parse.quote(f"{adresse} {code_postal} {ville}") + (f"&postcode={code_postal}" if code_postal else "")
        lieux = json.loads(lire(ADRESSES + q))["features"]
    except (OSError, ValueError, KeyError):
        return None
    if lieux and lieux[0]["properties"]["score"] > 0.6:
        return lieux[0]["geometry"]["coordinates"]
    return None


def main():
    reference = json.loads((DOSSIER / "services.json").read_text("utf-8"))
    sortie = DOSSIER / "data.json"
    anciens = {}
    if sortie.exists():
        anciens = {a[0]: a for a in json.loads(sortie.read_text("utf-8"))["automates"]}
    connus = {n: a[6] for n, a in anciens.items() if "?" not in a[6]}

    fiches = tous_les_automates_sg(reference)
    services = {**reference, **connus, **{n: f["services"] for n, f in fiches.items()}}

    # Liste commune : numéro -> (gps, adresse, code postal, ville, horaires, services par défaut)
    lieux = {n: (None, f["adresse"], f["code_postal"], f["ville"], f["horaires"], "")
             for n, f in fiches.items() if "adresse" in f}
    for lieu in json.loads(lire(ATP))["features"]:
        p = lieu["properties"]
        numero = re.search(r"17668-(\d{5})-", p["ref"])
        if numero:
            horaires = p.get("opening_hours") or fiches.get(numero[1], {}).get("horaires", "")
            lieux[numero[1]] = (
                lieu["geometry"] and lieu["geometry"]["coordinates"],
                p.get("addr:street_address", ""), p.get("addr:postcode", ""), p.get("addr:city", ""),
                horaires, "B?" if p.get("cash_in") == "yes" else "B")

    automates, perdus = [], 0
    for numero, (gps, adresse, code_postal, ville, horaires, defaut) in sorted(lieux.items()):
        ancien = anciens.get(numero)
        if not gps and ancien and ancien[3] == adresse:
            gps = [ancien[2], ancien[1]]  # déjà située la dernière fois
        gps = gps or situer(adresse, ville, code_postal)
        if not gps:
            perdus += 1
            continue
        automates.append([numero, round(gps[1], 6), round(gps[0], 6), adresse, ville,
                          horaires, services.get(numero, defaut)])

    print(len(automates), "automates,", perdus, "sans position,",
          sum("?" in a[6] for a in automates), "au dépôt non détaillé")
    if len(automates) < 1000:
        sys.exit("Trop peu d'automates : on garde l'ancien fichier.")
    donnees = {"maj": datetime.date.today().isoformat(), "automates": automates}
    sortie.write_text(json.dumps(donnees, ensure_ascii=False, separators=(",", ":")), "utf-8")


if __name__ == "__main__":
    main()
