# -*- coding: utf-8 -*-
{
    'name': "Hanout Gestion",
    'version': '19.0.1.11.0',
    'summary': "Gestion de boutique : magasin, caisse et clôture journalière",
    'description': """
Hanout Gestion
==============

Gestion d'une boutique de proximité (hanout) sur Odoo 19 :

* magasins ``hanout.shop`` rattachés à un entrepôt et à une ou plusieurs
  caisses Point de Vente ;
* dépenses de caisse ``hanout.expense`` (achat marchandise, transport,
  électricité, salaire, etc.) saisies en cours de journée ;
* clôture de session POS enrichie : le théorique de caisse est diminué des
  dépenses du jour, l'écart de comptage affiché tient donc compte des sorties
  d'espèces réelles ;
* carnet de crédit client : plafond, solde en temps réel, écran des
  débiteurs et règlements partiels lettrés sur les créances ;
* alertes de rupture : badge sur les tuiles de la caisse et liste des
  articles épuisés ou sous leur minimum de réapprovisionnement ;
* réapprovisionnement et inventaire rapides au scan, adossés au service de
  scan ``pda_base`` (transfert interne ou ajustement d'inventaire) ;
* achats fournisseurs rattachés au magasin et réception guidée au scan :
  les articles reçus entrent directement dans le stock de la boutique, avec
  reliquat automatique si la livraison est partielle ;
* **tableau de bord gérant** : KPIs temps réel (CA, tickets, panier, marge,
  dépenses, carnet, ruptures), graphiques Chart.js (CA 7j, top produits,
  dépenses par catégorie, ventes par heure, mix paiement), filtres magasin/période ;
* **clôture Z-Report guidée** : comptage espèces par coupure (billets/pièces
  marocains), calcul auto écart, signature gérant, PDF officiel 80mm ;
* groupes « Caissier Hanout » et « Gérant Hanout ».

La vente, le catalogue, le stock et la comptabilité restent ceux d'Odoo :
ce module ne duplique aucune logique existante.
""",
    'author': "Odoo PDA",
    'website': "",
    'category': 'Sales/Point of Sale',
    'license': 'LGPL-3',
    'depends': ['point_of_sale', 'purchase_stock', 'pda_base'],
    'data': [
        'security/hanout_security.xml',
        'security/ir.model.access.csv',
        'security/hanout_rules.xml',
        'views/hanout_shop_views.xml',
        'views/res_partner_views.xml',
        'views/hanout_expense_views.xml',
        'views/hanout_stock_views.xml',
        'views/hanout_purchase_views.xml',
        'views/pos_config_views.xml',
        'views/hanout_z_report_views.xml',
        'views/pos_session_views.xml',
        'views/hanout_menus.xml',
        'views/hanout_dashboard_views.xml',
        'report/hanout_z_report_templates.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'hanout_gest/static/src/xml/hanout_receipt.xml',
            'hanout_gest/static/src/xml/hanout_thermal_receipt.xml',
            'hanout_gest/static/src/xml/hanout_control_buttons.xml',
            'hanout_gest/static/src/xml/hanout_stock_badge.xml',
            'hanout_gest/static/src/xml/hanout_line_buttons.xml',
            'hanout_gest/static/src/js/hanout_pos.js',
            'hanout_gest/static/src/js/hanout_thermal_print.js',
            'hanout_gest/static/src/scss/hanout_pos.scss',
            'hanout_gest/static/src/scss/hanout_receipt.scss',
            'hanout_gest/static/src/scss/hanout_thermal_receipt.scss',
        ],
        'web.assets_backend': [
            'hanout_gest/static/src/xml/hanout_dashboard.xml',
            'hanout_gest/static/src/xml/hanout_thermal_print.xml',
            'hanout_gest/static/src/js/hanout_dashboard.js',
            'hanout_gest/static/src/scss/hanout_dashboard.scss',
            'hanout_gest/static/src/js/hanout_thermal_print.js',
            'hanout_gest/static/src/scss/hanout_thermal_receipt.scss',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
}
