# -*- coding: utf-8 -*-
"""Migration 19.0.1.2.0 : stock du magasin séparé de l'entrepôt.

Sur une base déjà installée, le magasin de démo n'avait pas d'emplacement de
stock : la réappro prenait sa source et sa destination dans ``WH/Stock`` et
échouait (« emplacements identiques »). Le fichier de données est en
``noupdate="1"`` : la nouvelle configuration ne s'applique donc pas aux
enregistrements existants, cette migration la reprend.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    location = env.ref(
        'hanout_demo.stock_location_hanout_casa', raise_if_not_found=False,
    )
    if not location:
        return

    shop = env.ref('hanout_demo.shop_hanout_casa', raise_if_not_found=False)
    if shop and not shop.stock_location_id:
        shop.stock_location_id = location
        _logger.info(
            "Hanout demo : emplacement de stock du magasin %s défini sur %s.",
            shop.display_name, location.complete_name,
        )

    picking_type = env.ref(
        'hanout_demo.picking_type_hanout_casa', raise_if_not_found=False,
    )
    config = env.ref('hanout_demo.pos_config_hanout_casa', raise_if_not_found=False)
    if picking_type and config:
        warehouse_stock = config.company_id and env['stock.warehouse'].search(
            [('company_id', '=', config.company_id.id)], limit=1,
        ).lot_stock_id
        source = config.picking_type_id.default_location_src_id
        if config.picking_type_id != picking_type and (
            not source or source == warehouse_stock
        ):
            config.picking_type_id = picking_type
            _logger.info(
                "Hanout demo : la caisse %s vend désormais depuis %s.",
                config.name, location.complete_name,
            )
