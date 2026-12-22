"""Fabrique agences.json, la liste des agences bancaires utilisée par index.html.

Adresse, position et horaires : All The Places (CC0), sauf BNP Paribas (son propre site).
Services de chaque agence :
  - BNP Paribas, CIC, Crédit Mutuel : lus sur la fiche de l'agence ;
    CIC et Crédit Mutuel sont lus petit à petit, semaine après semaine ;
  - SG, et fiches pas encore lues : ceux de l'automate Cash Services installé
    à la même adresse (data.json) ;
  - autres banques : retrait, et dépôt de billets si publié. Le reste est inconnu (« ? »).

Les codes des services sont expliqués dans maj.py.
"""
import collections
import concurrent.futures
import datetime
import html
import json
import re
import time
import zlib

from maj import DOSSIER, LIBELLES, lire, situer

ATP = "https://data.alltheplaces.xyz/runs/latest/output/{}.geojson"
BNP = "https://agences.mabanque.bnpparibas/engineV2/?ag={}"
PAUSE = 0.4
PAUSE_FICHES = 3
FICHES_MAX = 200  # par banque et par semaine
# Collecteur All The Places -> nom affiché. BNP Paribas est traitée à part.
BANQUES = {
    "cic_fr": "CIC",
    "credit_mutuel_fr": "Crédit Mutuel",
    "societe_generale": "SG",
    "credit_agricole": "Crédit Agricole",
    "caisse_d_epargne_fr": "Caisse d’Épargne",
    "banque_populaire_fr": "Banque Populaire",
    "lcl": "LCL",
    "ccf_fr": "CCF",
    "bred_fr": "BRED",
    "credit_cooperatif": "Crédit Coopératif",
    "banque_palatine_fr": "Banque Palatine",
}
FICHES = {"cic_fr", "credit_mutuel_fr"}  # services à lire sur la fiche
JOURS = {"Lun": "Mo", "Mar": "Tu", "Mer": "We", "Jeu": "Th", "Ven": "Fr", "Sam": "Sa", "Dim": "Su"}


def coder(codes):
    return "".join(sorted(codes))


# --- CIC et Crédit Mutuel ---------------------------------------------------

def services_fiche(page):
    """Services écrits sur une fiche, comme « Dépôt valorisé de billets EUR »."""
    texte = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", html.unescape(page)))
    motifs = {
        "B": r"Retrait de billets EUR", "b": r"Dépôt (valorisé )?de billets EUR",
        "c": r"Dépôt (valorisé )?de chèques EUR", "P": r"Retrait de (rouleaux de )?monnaie EUR",
        "p": r"Dépôt (valorisé )?de monnaie EUR",
    }
    return coder(c for c, m in motifs.items() if re.search(m, texte))


def lire_fiches(banque, agences, anciens):
    """Lit quelques centaines de fiches par semaine : d'abord les inconnues, puis un roulement.

    Ces sites coupent la connexion si on lit trop vite : on va lentement et on
    s'arrête au premier refus répété. La suite se fera la semaine d'après.
    """
    semaine = datetime.date.today().isocalendar()[1]
    for a in agences:
        a["services"] = anciens.get((banque, a["id"]), a["services"])
    a_lire = [a for a in agences if "?" in a["services"]]
    a_lire += [a for a in agences if "?" not in a["services"] and zlib.crc32(a["id"].encode()) % 8 == semaine % 8]
    lues = refus = 0
    for a in a_lire[:FICHES_MAX]:
        time.sleep(PAUSE_FICHES)
        try:
            a["services"] = services_fiche(lire(a["url"]))
            lues += 1
            refus = 0
        except OSError as erreur:
            refus += 1
            if refus >= 3:
                print("  ", banque, "refuse la suite, on arrête :", erreur)
                break
    print(f"{banque} : {lues} fiches lues, {sum('?' in a['services'] for a in agences)} encore à lire")


# --- BNP Paribas ------------------------------------------------------------

def horaires_bnp(texte):
    """« Lun.: Fermé<br/> Mar.: 09:00-12:30 / 14:00-18:00 » vers le format OpenStreetMap."""
    regles = []
    for jour, suite in re.findall(r"(Lun|Mar|Mer|Jeu|Ven|Sam|Dim)\.:([^<]*)", texte or ""):
        plages = re.findall(r"\d\d:\d\d-\d\d:\d\d", suite)
        regles.append(f"{JOURS[jour]} {','.join(plages) or 'closed'}")
    return "; ".join(regles)


def services_bnp(s):
    """Traduit les indicateurs « 0 » ou « 1 » de BNP Paribas."""
    oui = lambda *noms: any(s.get(n) == "1" for n in noms)
    return coder(c for c, present in {
        "B": oui("gab"),
        "b": oui("automate_billet", "automate_depot_cheque_billet"),
        "c": oui("automate_cheque", "automate_depot_cheque_billet", "depot_cheque_borne"),
        "p": oui("automate_depot_monnaie", "depot_valorise_monnaie"),
        "P": oui("automate_retrait_monnaie", "retrait_monnaie_vrac"),
    }.items() if present)


def agences_bnp():
    codes = [a["code"] for a in json.loads(lire(BNP.format("allpoi")))["agence"]]
    print("BNP Paribas :", len(codes), "points")
    agences, echecs = [], 0
    for code in codes:
        time.sleep(PAUSE)
        try:
            a = json.loads(lire(BNP.format(code)))["agence"]
            if a["services"].get("agence") != "1":
                continue
            agences.append({
                "id": code, "gps": [float(a["longitude"]), float(a["latitude"])], "adresse": a["adresse"],
                "ville": re.sub(r"\s*\d.*", "", a["ville"]), "horaires": horaires_bnp(a["text1"]),
                "services": services_bnp(a["services"])})
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as erreur:
            echecs += 1
            if echecs <= 3:
                print("  échec BNP", code, repr(erreur)[:120])
            if echecs >= 20 and not agences:
                break
    print("BNP Paribas :", len(agences), "agences,", echecs, "échecs")
    return agences


# --- All The Places ---------------------------------------------------------

def agences_atp(collecteur):
    agences, vus, sans_gps = [], set(), 0
    for lieu in json.loads(lire(ATP.format(collecteur)))["features"]:
        p = lieu["properties"]
        ref = str(p.get("ref", ""))
        if p.get("amenity") != "bank" or p.get("addr:country", "FR") != "FR" or ref in vus:
            continue
        if p.get("branch", "").startswith("Relais CA"):  # commerces partenaires, pas des agences
            continue
        vus.add(ref)
        adresse = p.get("addr:street_address") or p.get("addr:full") or ""
        ville = p.get("addr:city", "")
        gps = lieu["geometry"] and lieu["geometry"]["coordinates"]
        if not gps:
            gps = situer(adresse, ville, p.get("addr:postcode", ""))
        if not gps:
            sans_gps += 1
            continue
        services = {"?"}
        if p.get("atm") == "yes":
            services.add("B")
        if p.get("cash_in") == "yes":
            services.add("b")
        agences.append({"id": ref.rstrip("/").split("/")[-1], "url": p.get("website") or ref, "gps": gps,
                        "adresse": adresse, "ville": ville, "horaires": p.get("opening_hours", ""),
                        "services": coder(services)})
    print(f"{BANQUES[collecteur]} : {len(agences)} agences, {sans_gps} sans position")
    return agences


# --- Rapprochement avec les automates Cash Services ---------------------------

def index_automates():
    grille = collections.defaultdict(list)
    for a in json.loads((DOSSIER / "data.json").read_text("utf-8"))["automates"]:
        grille[round(a[1], 2), round(a[2], 2)].append(a)
    return grille


def automate_sur_place(grille, lat, lon, metres=60):
    """Services des automates Cash Services à moins de 60 m, ou None."""
    trouves = set()
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            for a in grille.get((round(round(lat, 2) + i / 100, 2), round(round(lon, 2) + j / 100, 2)), []):
                if ((a[1] - lat) * 111000) ** 2 + ((a[2] - lon) * 78000) ** 2 < metres ** 2 and "?" not in a[6]:
                    trouves |= set(a[6])
    return coder(trouves) if trouves else None


def controler(nom, agences, grille):
    """Compare les services annoncés par la banque à ceux de l'automate voisin."""
    couples = [(a["services"], automate_sur_place(grille, a["gps"][1], a["gps"][0])) for a in agences]
    couples = [(x, y) for x, y in couples if y and "?" not in x]
    detail = " ".join(f"{c}:{sum((c in x) == (c in y) for x, y in couples)}" for c in LIBELLES.values())
    print(f"contrôle {nom} : {len(couples)} comparées, accords {detail}")


def main():
    sortie = DOSSIER / "agences.json"
    anciennes = collections.defaultdict(list)
    if sortie.exists():
        d = json.loads(sortie.read_text("utf-8"))
        for ligne in d["agences"]:
            anciennes[d["banques"][ligne[0]]].append(ligne)
    services_connus = {(b, l[1]): l[7] for b, lignes in anciennes.items() for l in lignes}

    def collecter(collecteur):
        if collecteur == "bnp":
            return "BNP Paribas", agences_bnp()
        nom, agences = BANQUES[collecteur], agences_atp(collecteur)
        if collecteur in FICHES:
            lire_fiches(nom, agences, services_connus)
        return nom, agences

    grille = index_automates()
    resultat = {}
    # Chaque banque a son propre site : on peut les lire en parallèle.
    with concurrent.futures.ThreadPoolExecutor(5) as equipe:
        taches = {equipe.submit(collecter, c): c for c in ["bnp", *BANQUES]}
        for tache in concurrent.futures.as_completed(taches):
            try:
                nom, agences = tache.result()
                resultat[nom] = agences
            except Exception as erreur:  # une banque en panne ne bloque pas les autres
                print("ÉCHEC", taches[tache], repr(erreur)[:200])

    for nom in ("BNP Paribas", "CIC", "Crédit Mutuel"):
        controler(nom, resultat.get(nom, []), grille)
    # Service inconnu : on prend celui de l'automate Cash Services à la même adresse.
    for nom in ("CIC", "Crédit Mutuel", "SG"):
        for a in resultat.get(nom, []):
            sur_place = automate_sur_place(grille, a["gps"][1], a["gps"][0])
            if "?" in a["services"] and sur_place:
                a["services"] = sur_place

    banques, lignes = ["BNP Paribas", *BANQUES.values()], []
    for i, nom in enumerate(banques):
        nouvelles = [[i, a["id"], round(a["gps"][1], 5), round(a["gps"][0], 5), a["adresse"], a["ville"],
                      a["horaires"], a["services"]] for a in resultat.get(nom, [])]
        # Si une collecte rate, on garde la liste de la fois précédente.
        if len(nouvelles) < 0.7 * len(anciennes[nom]):
            print(nom, ": collecte incomplète, ancienne liste gardée")
            nouvelles = [[i, *l[1:]] for l in anciennes[nom]]
        lignes += nouvelles
        print(f"= {nom} : {len(nouvelles)}", dict(collections.Counter(l[7] for l in nouvelles).most_common(6)))
    donnees = {"maj": datetime.date.today().isoformat(), "banques": banques, "agences": lignes}
    sortie.write_text(json.dumps(donnees, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print(len(lignes), "agences au total")


if __name__ == "__main__":
    main()
