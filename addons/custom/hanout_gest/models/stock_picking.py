# -*- coding: utf-8 -*-
"""Réception guidée des commandes fournisseurs d'un magasin hanout."""
from odoo import _, fields, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    """Bon de réception d'une commande fournisseur hanout."""

    _inherit = 'stock.picking'

    hanout_shop_id = fields.Many2one(
        comodel_name='hanout.shop',
        related='purchase_id.hanout_shop_id',
        string="Magasin hanout",
        store=True,
        index=True,
        readonly=True,
    )

    def action_hanout_guided_receipt(self):
        """Ouvrir l'écran de réception pour ce bon.

        L'écran remplace la page courante (pas de boîte de dialogue) : depuis
        la liste « Réceptions à traiter », le caissier saisit les quantités
        reçues puis valide, et revient à la liste.
        """
        self.ensure_one()
        if self.picking_type_code != 'incoming':
            raise UserError(_(
                "La réception guidée ne s'applique qu'aux bons de réception "
                "fournisseur.",
            ))
        if self.state in ('done', 'cancel'):
            raise UserError(_(
                "Ce bon de réception est déjà clôturé : il ne reste rien à "
                "recevoir.",
            ))
        if not self.hanout_shop_id:
            raise UserError(_(
                "Ce bon de réception n'est rattaché à aucun magasin hanout : "
                "utilisez la réception standard d'Odoo.",
            ))
        receipt = self.env['hanout.receipt'].create({'picking_id': self.id})
        return {
            'type': 'ir.actions.act_window',
            'name': _("Réception"),
            'res_model': 'hanout.receipt',
            'res_id': receipt.id,
            'view_mode': 'form',
            'target': 'current',
        }
