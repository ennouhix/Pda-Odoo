# -*- coding: utf-8 -*-
"""Migration 19.0.1.1.0 : articles de démo suivis en stock.

Les articles du catalogue de démo étaient créés comme consommables
(``is_storable = False``) : le réapprovisionnement et l'inventaire rapides
les refusaient, faute de quant à ajuster. Le fichier de données est en
``noupdate="1"``, donc la correction ne s'applique pas aux bases déjà
installées : cette migration reprend les articles existants.
"""
import logging

_logger = logging.getLogger(__name__)

DEMO_PRODUCTS = (
    'product_eau',
    'product_pain',
    'product_lait',
    'product_the',
    'product_sucre',
    'product_cafe',
    'product_oeufs',
    'product_savon',
)


def migrate(cr, version):
    if not version:
        return

    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    products = env['product.template']
    for xmlid in DEMO_PRODUCTS:
        template = env.ref('hanout_demo.%s' % xmlid, raise_if_not_found=False)
        if template and not template.is_storable:
            products |= template
    if products:
        products.write({'is_storable': True})
        _logger.info(
            "Hanout demo : %s article(s) du catalogue désormais suivis en stock.",
            len(products),
        )
