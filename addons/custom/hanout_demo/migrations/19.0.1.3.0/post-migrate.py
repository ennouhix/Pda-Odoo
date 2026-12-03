# -*- coding: utf-8 -*-
"""Migration 19.0.1.3.0 : catalogue de hanout réel pour la démonstration.

Le fichier de données est en ``noupdate="1"`` et le catalogue complet est
créé par ``post_init_hook`` à l'installation : sur une base où le module est
déjà installé, cette migration charge le même catalogue (articles, stock,
seuils, clients). Le chargement est idempotent.
"""
from odoo.addons.hanout_demo.hooks import seed_hanout_catalog


def migrate(cr, version):
    if not version:
        return

    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    seed_hanout_catalog(env)
