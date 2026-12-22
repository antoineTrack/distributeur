# Distributeur le plus proche

Trouve l'automate Cash Services le plus proche selon l'opération à faire :
retrait de billets, dépôt de billets, de chèques ou de pièces, retrait de pièces.

**Site : https://antoinetrack.github.io/distributeur/**

## Les fichiers

- `index.html` : le site (GPS, recherche, flèche, itinéraire).
- `maj.py` : fabrique `data.json`, la liste des automates.
- `services.json` : échantillon relevé à la main, qui sert à contrôler la collecte.
- `.github/workflows/maj.yml` : lance `maj.py` chaque lundi et publie le site.

## Les sources

- Positions et horaires : [All The Places](https://www.alltheplaces.xyz/) (CC0)
- Services de chaque automate : [agences.sg.fr](https://agences.sg.fr/)
- Adresses et trajets : [Géoplateforme IGN](https://geoservices.ign.fr/)

Outil personnel, sans lien avec Cash Services ni ses banques.
