# -*- coding: utf-8 -*-
"""Achats fournisseurs : rattachement au magasin et réception boutique."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    """Commande fournisseur destinée à un magasin hanout.

    Le champ ``hanout_shop_id`` relie la commande native Odoo à la boutique :
    la réception est alors rangée dans l'emplacement de stock du magasin (et
    non dans la réserve de l'entrepôt) pour être vendue tout de suite.
    """

    _inherit = 'purchase.order'

    hanout_shop_id = fields.Many2one(
        comodel_name='hanout.shop',
        string="Magasin hanout",
        check_company=True,
        index=True,
        default=lambda self: self._default_hanout_shop_id(),
        help="Magasin qui reçoit la marchandise. À la confirmation de la "
             "commande, le bon de réception est rangé dans l'emplacement de "
             "stock du magasin (entrepôt à une étape de réception).",
    )
    hanout_pending_picking_id = fields.Many2one(
        comodel_name='stock.picking',
        string="Réception en attente",
        compute='_compute_hanout_pending_picking_id',
        help="Bon de réception encore à traiter pour cette commande.",
    )

    @api.model
    def _default_hanout_shop_id(self):
        """Préremplir le magasin quand la société n'en a qu'un."""
        shops = self.env['hanout.shop'].search([], limit=2)
        return shops.id if len(shops) == 1 else False

    @api.depends('picking_ids.state')
    def _compute_hanout_pending_picking_id(self):
        for order in self:
            order.hanout_pending_picking_id = order.picking_ids.filtered(
                lambda picking: picking.state not in ('done', 'cancel'),
            )[:1]

    @api.onchange('hanout_shop_id')
    def _onchange_hanout_shop_id(self):
        """Utiliser le type de réception de l'entrepôt du magasin."""
        if self.hanout_shop_id.warehouse_id:
            self.picking_type_id = self.hanout_shop_id.warehouse_id.in_type_id

    def button_approve(self, force=False):
        """Ranger la réception dans le magasin à la confirmation.

        On passe par ``button_approve`` (et non ``button_confirm``) pour
        couvrir aussi les commandes à double validation : la réception est
        créée au moment de l'approbation, quel que soit le chemin.
        """
        result = super().button_approve(force=force)
        self.filtered('hanout_shop_id')._hanout_route_receipt_to_shop()
        return result

    def _hanout_route_receipt_to_shop(self):
        """Rediriger le bon de réception vers l'emplacement du magasin.

        Un entrepôt configuré en réception à deux ou trois étapes garde son
        circuit standard (qualité, entrée) : la marchandise arrive alors dans
        l'entrepôt et le réapprovisionnement du magasin reste à faire.
        """
        for order in self:
            picking = order.hanout_pending_picking_id
            if not picking:
                continue
            warehouse = order.hanout_shop_id.warehouse_id
            if warehouse and warehouse.reception_steps != 'one_step':
                continue
            location = order.hanout_shop_id._hanout_stock_location()
            if not location:
                continue
            picking.write({'location_dest_id': location.id})
            moves = picking.move_ids.filtered(
                lambda move: move.state not in ('done', 'cancel'),
            )
            moves.write({'location_dest_id': location.id})
            picking.move_line_ids.write({'location_dest_id': location.id})

    def action_hanout_guided_receipt(self):
        """Ouvrir la réception guidée du bon de réception en attente."""
        self.ensure_one()
        picking = self.hanout_pending_picking_id
        if not picking:
            raise UserError(_(
                "Cette commande n'a pas de réception en attente.",
            ))
        return picking.action_hanout_guided_receipt()
