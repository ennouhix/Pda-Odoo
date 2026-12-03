# -*- coding: utf-8 -*-
"""Alertes de rupture affichées dans la caisse hanout."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ProductProduct(models.Model):
    """Ajoute l'état de stock « rupture / stock faible » du magasin.

    Le seuil est le minimum de réapprovisionnement natif d'Odoo
    (``reordering_min_qty``, somme des règles de réapprovisionnement) : un
    article sans règle n'est signalé qu'une fois son stock épuisé.
    """

    _inherit = 'product.product'

    hanout_reordering_min_qty = fields.Float(
        string="Seuil de réapprovisionnement",
        compute='_compute_hanout_low_stock',
        help="Minimum de réapprovisionnement natif d'Odoo (somme des règles "
             "de réapprovisionnement de l'article), exposé à la caisse.",
    )
    hanout_low_stock = fields.Boolean(
        string="Stock faible",
        compute='_compute_hanout_low_stock',
        search='_search_hanout_low_stock',
        help="Vrai quand l'article est épuisé ou sous son minimum de "
             "réapprovisionnement. Utilisé par les alertes de rupture et le "
             "badge des tuiles de la caisse.",
    )

    def _compute_hanout_low_stock(self):
        """Signaler les articles épuisés ou sous leur seuil de réappro."""
        for product in self:
            # Les règles de réapprovisionnement sont réservées au groupe
            # stock : on les lit en sudo pour que la caisse d'un caissier
            # reste fonctionnelle sans ce groupe.
            minimum = product.sudo().reordering_min_qty
            product.hanout_reordering_min_qty = minimum
            # Les services et les consommables n'ont pas de quant : ils
            # seraient tous signalés en rupture à zéro. L'alerte ne concerne
            # que les articles réellement suivis en stock.
            if not product.is_storable:
                product.hanout_low_stock = False
                continue
            product.hanout_low_stock = (
                product.qty_available <= 0
                or (minimum > 0 and product.qty_available <= minimum)
            )

    @api.model
    def _search_hanout_low_stock(self, operator, value):
        """Retrouver les articles en rupture pour les filtres et domaines.

        Le stock disponible n'est pas stocké : le domaine est résolu en
        Python sur le catalogue de la société. Le volume d'un hanout reste
        faible, ce balayage est acceptable.
        """
        if operator not in ('=', '!='):
            raise UserError(_(
                "Seuls les opérateurs « = » et « != » sont acceptés pour "
                "le filtre de rupture.",
            ))
        products = self.search([('is_storable', '=', True)])
        matching = products.filtered('hanout_low_stock')
        if (operator == '=') == bool(value):
            return [('id', 'in', matching.ids)]
        return [('id', 'not in', matching.ids)]

    @api.model
    def _load_pos_data_fields(self, config):
        """Charger aussi le seuil de réappro dans les données de la caisse."""
        fields_list = super()._load_pos_data_fields(config)
        if 'hanout_reordering_min_qty' not in fields_list:
            fields_list.append('hanout_reordering_min_qty')
        return fields_list

    @api.model
    def _hanout_shop_quantities(self, products, config):
        """Stock des articles à l'emplacement du magasin de la caisse.

        La caisse affiche et contrôle le stock réellement présent en
        boutique, pas le stock global (qui inclut la réserve de
        l'entrepôt) : le caissier ne doit pas vendre ce qu'il n'a pas sous
        la main.
        """
        location = (
            config.hanout_shop_id._hanout_stock_location()
            if config.hanout_shop_id
            else config.picking_type_id.default_location_src_id
        )
        if not location or not products:
            return {}
        groups = self.env['stock.quant'].sudo()._read_group(
            [
                ('product_id', 'in', products.ids),
                ('location_id', '=', location.id),
            ],
            ['product_id'],
            ['quantity:sum'],
        )
        return {product.id: quantity for product, quantity in groups}

    @api.model
    def _load_pos_data_read(self, records, config):
        """Ajouter le stock du magasin à chaque article chargé en caisse."""
        read_records = super()._load_pos_data_read(records, config)
        quantities = self._hanout_shop_quantities(records, config)
        for record in read_records:
            record['hanout_shop_qty'] = quantities.get(record['id'], 0.0)
        return read_records
