# Hanout Demo

Données de test pour la caisse **Hanout Gestion** (Odoo 19). À n'installer que
sur une base de développement : le module crée des comptes avec des mots de
passe connus.

## Contenu

| Élément | Détail |
| --- | --- |
| Comptes | `hanout.caissier` / `hanout.caissier` (Caissier Hanout), `hanout.gerant` / `hanout.gerant` (Gérant Hanout) |
| Magasin | *Hanout Casablanca* (code `HCS`), téléphone et adresse renseignés pour le ticket, stock dans `WH/Hanout Casablanca` |
| Caisse | *Caisse Hanout Casablanca*, mode hanout simplifié, paiement rapide en espèces (`Espèces`), vend depuis `WH/Hanout Casablanca` |
| Catalogue | 7 catégories POS (*Boissons*, *Épicerie*, *Produits frais*, *Hygiène*, *Entretien*, *Snacks*, *Bazar*) et 61 articles suivis en stock, avec prix en DH, codes-barres et code article |
| Stock | Quantités réalistes en boutique (`WH/Hanout Casablanca`) et en réserve (`WH/Stock`), dont des ruptures (*Papier toilette*, *Piles*) et des stocks faibles, pour tester badges et blocage de vente |
| Seuils | Une règle de réapprovisionnement par article (min. 6, max. 30) : les tuiles passent en « Stock faible » sous le seuil |
| Clients carnet | *Fatima* (500 DH), *Hassan* (200 DH), *Aïcha* (300 DH), en plus du client carnet historique |
| Achats | Fournisseur *Grossiste Atlas*, demande d'achat *Réassort semaine* (eau, lait, thé) à confirmer pour tester la réception guidée |
| Dépenses | *Livraison boissons* (80) et *Facture d'électricité* (150) |

## Installation

```bash
docker compose run --rm odoo odoo -d hanout_dev -i hanout_demo --stop-after-init
```

Sur une base où le module est déjà installé, la mise à jour applique les
migrations (articles stockables, emplacement de stock du magasin) :

```bash
docker compose run --rm odoo odoo -d hanout_dev -u hanout_demo --stop-after-init
```

Les données XML sont créées en `noupdate="1"` : une mise à jour du module ne
les écrase pas, et la désinstallation supprime ce que le module a créé. Le
catalogue complémentaire (articles, stock, seuils, clients) est chargé par
`post_init_hook` à l'installation et par la migration `19.0.1.3.0` sur une
base déjà installée ; il est idempotent (recherche par code article ou
identifiant externe) et remet le stock aux quantités de démonstration.

## Stock du magasin

Le magasin possède son propre emplacement interne, `WH/Hanout Casablanca`,
séparé de `WH/Stock` :

- **Réappro & inventaire** prend la marchandise dans `WH/Stock` (« Depuis
  l'entrepôt ») et la range dans `WH/Hanout Casablanca` (« Emplacement du
  magasin ») ;
- la caisse Point de Vente vend depuis ce même emplacement, pour que les
  ventes décrémentent le stock réellement présent en boutique.

Pour un autre magasin, créer un emplacement interne dédié, le renseigner
dans le champ **Emplacement du magasin** du magasin hanout, et choisir un
type d'opération Point de Vente dont la source est cet emplacement.

## Utilisation

1. Se connecter avec `hanout.caissier`.
2. **Hanout > Caisse > Ouvrir la caisse**, puis **Open Register**.
3. Encaisser quelques articles, constater le ticket hanout (nom, adresse et
   téléphone du magasin, « Merci de votre visite ! »).
4. **Hanout > Caisse > Dépenses** : les deux dépenses d'exemple réduisent le
   théorique de caisse à la clôture.
5. Avec `hanout.gerant`, **Hanout > Achats > Commandes fournisseurs** :
   confirmer la demande *Réassort semaine*. Puis, avec le caissier,
   **Hanout > Achats > Réceptions à traiter > Réception guidée** : scanner
   l'eau, le lait et le thé (ou les choisir dans **Saisie manuelle**),
   valider, et constater l'entrée en stock de la boutique.
