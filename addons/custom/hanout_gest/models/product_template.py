# -*- coding: utf-8 -*-
"""Stock du magasin sur les tuiles produits de la caisse hanout."""
from odoo import api, models


class ProductTemplate(models.Model):
    """Expose le stock du magasin sur l'article affiché en caisse.

    Les tuiles du Point de Vente portent des gabarits d'articles
    (``product.template``) : sans ce champ, la caisse ne connaît pas le stock
    réel de la boutique et ne peut ni l'afficher ni bloquer la vente.
    """

    _inherit = 'product.template'

    @api.model
    def _load_pos_data_read(self, records, config):
        """Ajouter le stock du magasin (somme des variantes) aux gabarits."""
        read_records = super()._load_pos_data_read(records, config)
        quantities = self.env['product.product']._hanout_shop_quantities(
            records.product_variant_ids, config,
        )
        # Le seuil natif est réservé au groupe stock : lecture en sudo pour
        # que la caisse d'un caissier reste fonctionnelle sans ce groupe.
        minimums = dict(zip(records.ids, records.sudo().mapped('reordering_min_qty')))
        by_template = {
            template.id: sum(
                quantities.get(variant.id, 0.0)
                for variant in template.product_variant_ids
            )
            for template in records
        }
        for record in read_records:
            template_id = record['id']
            record['hanout_shop_qty'] = by_template.get(template_id, 0.0)
            record['hanout_reordering_min_qty'] = minimums.get(template_id, 0.0)
        return read_records
