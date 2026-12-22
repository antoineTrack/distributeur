"""Fabrique data.json, la liste des automates Cash Services utilisée par index.html.

Deux sources, reliées par le numéro d'automate :
  1. All The Places (données libres CC0) : adresse, position GPS, horaires.
  2. agences.sg.fr, une page par département : services de chaque automate.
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


def services_sg(page):
    """Renvoie {numéro d'automate: codes} pour une page de département."""
    page = html.unescape(page).split("Powered by")[0]  # retire le pied de page
    liens = list(re.finditer(r"/distributeur-automate/[^\"'\s]*-id17668(\d{5})\b", page))
    trouves = {}
    for i, lien in enumerate(liens):
        # Les services d'un automate sont écrits entre son lien et le suivant.
        fin = liens[i + 1].start() if i + 1 < len(liens) else len(page)
        bloc = page[lien.end():fin]
        codes = {code for libelle, code in LIBELLES.items() if libelle in bloc}
        trouves[lien[1]] = trouves.get(lien[1], set()) | codes
    return {numero: "".join(sorted(codes)) for numero, codes in trouves.items() if codes}


def tous_les_services(reference):
    try:
        liste = lire(SG_LISTE)
    except OSError as erreur:
        print("SG inaccessible :", erreur)
        return {}
    departements = sorted(set(re.findall(r"/banque-assurance/distributeur-automate/[a-z0-9-]+-(?:\d{2}|2[aAbB])(?=[\"'])", liste)))
    print(len(departements), "départements chez SG")
    services = {}
    for chemin in departements:
        time.sleep(PAUSE)
        try:
            services.update(services_sg(lire(SG + chemin)))
        except OSError as erreur:
            print("  échec", chemin, erreur)
    # Contrôle : on compare à un échantillon relevé à la main.
    communs = [n for n in reference if n in services]
    justes = sum(services[n] == reference[n] for n in communs)
    print(f"{len(services)} automates détaillés, contrôle {justes}/{len(communs)}")
    if len(communs) < 50 or justes < 0.8 * len(communs):
        print("Contrôle raté : la page SG a sûrement changé, services ignorés.")
        return {}
    return services


def situer(adresse, ville, code_postal):
    """Cherche la position d'une adresse sans GPS auprès de la Géoplateforme (IGN)."""
    try:
        time.sleep(0.1)
        q = urllib.parse.quote(f"{adresse} {code_postal} {ville}")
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
        anciens = {a[0]: a[6] for a in json.loads(sortie.read_text("utf-8"))["automates"] if "?" not in a[6]}

    lieux = json.loads(lire(ATP))["features"]
    services = {**reference, **anciens, **tous_les_services(reference)}

    automates, perdus = [], 0
    for lieu in lieux:
        p = lieu["properties"]
        numero = re.search(r"17668-(\d{5})-", p["ref"])
        if not numero:
            continue
        numero = numero[1]
        adresse, ville = p.get("addr:street_address", ""), p.get("addr:city", "")
        gps = lieu["geometry"]["coordinates"] if lieu["geometry"] else situer(adresse, ville, p.get("addr:postcode", ""))
        if not gps:
            perdus += 1
            continue
        inconnu = "B?" if p.get("cash_in") == "yes" else "B"
        automates.append([numero, round(gps[1], 6), round(gps[0], 6), adresse, ville,
                          p.get("opening_hours", ""), services.get(numero, inconnu)])

    print(len(automates), "automates,", perdus, "sans position,",
          sum("?" in a[6] for a in automates), "au dépôt non détaillé")
    if len(automates) < 1000:
        sys.exit("Trop peu d'automates : on garde l'ancien fichier.")
    donnees = {"maj": datetime.date.today().isoformat(), "automates": automates}
    sortie.write_text(json.dumps(donnees, ensure_ascii=False, separators=(",", ":")), "utf-8")


if __name__ == "__main__":
    main()
